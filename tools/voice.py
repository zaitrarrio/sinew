#!/usr/bin/env python3
"""Voices for perform.py: speech with the time of every phoneme (ADR-007).

    voice.py            # download Kokoro into .cache/kokoro and check it
    voice.py --align    # also the model that times recorded speech, into .cache/align (318 MB)

A voice has a sample `rate` and a method `say(text, starred) -> Speech`, where `starred` lists the
(start, end) character ranges to stress. All need espeak-ng; all but espeak need numpy and onnxruntime.
"""
import argparse, ctypes as C, ctypes.util, hashlib, json, math, pathlib, re, sys, unicodedata
import urllib.error, urllib.request, wave
from typing import NamedTuple

CACHE = pathlib.Path(__file__).resolve().parent.parent / ".cache/kokoro"
ALIGN = CACHE.with_name("align")
MODEL = ("https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX-timestamped/resolve/"
         "dd4401a9add81ac692d20e240d22ec9dda82cc29/")
FILES = {  # name: SHA-256
    "onnx/model.onnx": "651ea8291843a92276a4a003581a215cb07d15e47dde6fcfb1b768f9a1682054",
    "tokenizer.json": "77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34",
    "voices/am_michael.bin": "1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1",
    "voices/af_heart.bin": "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b",
}
ALIGN_MODEL = ("https://huggingface.co/onnx-community/wav2vec2-lv-60-espeak-cv-ft-ONNX/resolve/"
               "c69750f5043e5e1f8a71ab95dd3b98338c280c92/")
ALIGN_FILES = {
    "onnx/model_int8.onnx": "74174710e34035bbb7f611601d016c32fc575de7a6f53b1078107dc10a84e7ae",
    "vocab.json": "d732ab2456c0c017930001dc9af0b41b3b93d25b2eb9740bf9d925508d7d87d0",
}


class Failure(Exception):
    pass


class Speech(NamedTuple):
    pcm: bytes  # 16-bit mono
    phones: list  # (start, end, IPA symbol) in seconds; gaps between them are silence
    stresses: list  # when each starred word starts


def loudness(np, sound, rate):
    """Which 5 ms blocks of a line are not silent, and the number of blocks."""
    block = rate // 200
    level = np.sqrt((sound[:len(sound) // block * block].reshape(-1, block) ** 2).mean(1))
    return np.flatnonzero(level > max(0.004, level.max(initial=0) * 0.02)), len(level)


def trim(loud, blocks, first):
    """The blocks to keep around a line: a little air. Synthesisers pad lines with up to half a second."""
    return max(0, min(first, int(loud[0])) - 6), min(blocks, int(loud[-1]) + 16)


def numeric():
    """numpy and onnxruntime, which only some voices need."""
    try:
        import numpy, onnxruntime
    except ImportError as e:
        raise Failure(f"this voice needs {e.name}; run `task voice`, or use --voice espeak") from e
    return numpy, onnxruntime


class Espeak:
    """espeak-ng through its C library. Robotic, but it needs no model and reports exact phoneme times."""

    PHONEMES, IPA, TIE = 1, 2, 0x80 | ord("^") << 8

    class _Event(C.Structure):
        class _Id(C.Union):
            _fields_ = [("number", C.c_int), ("name", C.c_char_p), ("string", C.c_char * 8)]

        _fields_ = [("type", C.c_int), ("message", C.c_uint), ("position", C.c_int), ("length", C.c_int),
                    ("ms", C.c_int), ("sample", C.c_int), ("user", C.c_void_p), ("id", _Id)]

    def __init__(self, language="en-us", words_per_minute=150):
        name = ctypes.util.find_library("espeak-ng") or "libespeak-ng.so.1"
        try:
            self.lib = C.CDLL(name)
        except OSError as e:
            raise Failure("espeak-ng is not installed (apt install espeak-ng, or brew install espeak-ng)") from e
        synchronous = 2
        self.rate = self.lib.espeak_Initialize(synchronous, 0, None, self.PHONEMES | self.IPA)
        if self.rate <= 0 or self.lib.espeak_SetVoiceByName(language.encode()):
            raise Failure(f"espeak-ng cannot load the voice {language}")
        speed = 1
        self.lib.espeak_SetParameter(speed, words_per_minute, 0)
        self.lib.espeak_TextToPhonemes.restype = C.c_char_p
        self.lib.espeak_TextToPhonemes.argtypes = [C.POINTER(C.c_void_p), C.c_int, C.c_int]
        kind = C.CFUNCTYPE(C.c_int, C.POINTER(C.c_short), C.c_int, C.POINTER(self._Event))
        self._callback = kind(self._take)  # kept, because the library holds only a pointer to it
        self.lib.espeak_SetSynthCallback(self._callback)

    def _take(self, samples, count, events):
        if samples and count > 0:
            self._pcm += C.string_at(samples, count * 2)
        i = 0
        while events[i].type:
            self._events.append((events[i].type, events[i].ms / 1000, events[i].position - 1, events[i].id.string))
            i += 1
        return 0

    def say(self, text, starred=()):
        self._pcm, self._events = bytearray(), []
        raw, utf8 = text.encode(), 1
        self.lib.espeak_Synth(raw, len(raw) + 1, 0, 1, 0, utf8, None, None)
        self.lib.espeak_Synchronize()
        word, phoneme = 1, 7
        marks = [(at, name.decode()) for kind, at, _, name in self._events if kind == phoneme]
        marks.append((len(self._pcm) / 2 / self.rate, ""))
        # An unnamed phoneme is a pause.
        phones = [(a, b, name) for (a, name), (b, _) in zip(marks, marks[1:]) if name and b > a]
        words = [(at, position) for kind, at, position, _ in self._events if kind == word]
        stresses = []
        for a, b in starred:
            begins = next((at for at, position in words if a <= position < b), math.inf)
            # espeak announces a word a little before its first phoneme.
            stresses += [start for start, _, _ in phones if start >= begins][:1]
        return Speech(bytes(self._pcm), phones, stresses)

    def phonemes(self, text, between=None):
        """IPA for a piece of text, with ^ joining the letters of one sound, or `between` parting the sounds."""
        mode = self.IPA | (ord(between) << 8 if between else self.TIE)
        buffer = C.create_string_buffer(text.encode())
        rest, out, utf8 = C.c_void_p(C.addressof(buffer)), [], 1
        while rest.value:
            out.append(self.lib.espeak_TextToPhonemes(C.byref(rest), utf8, mode).decode())
        return " ".join(filter(None, out))


class Kokoro:
    """Kokoro-82M on the CPU: natural speech, with a duration for every phoneme."""

    rate = 24_000
    FRAME = 600  # samples in one unit of duration
    LEAD = 2  # frames by which the sound comes before the durations say; measured, see test P7
    # espeak's American English in Kokoro's alphabet, longest first.
    ALPHABET = [("a^ɪ", "I"), ("a^ʊ", "W"), ("e^ɪ", "A"), ("o^ʊ", "O"), ("ɔ^ɪ", "Y"), ("d^ʒ", "ʤ"), ("t^ʃ", "ʧ"),
                ("ə^l", "ᵊl"), ("ɜːɹ", "ɜɹ"), ("ɜː", "ɜɹ"), ("ɪə", "iə"), ("ɚ", "əɹ"), ("ɐ", "ə"), ("r", "ɹ"),
                ("x", "k"), ("ː", ""), ("^", "")]
    SOUNDS = {"I": "aɪ", "W": "aʊ", "A": "eɪ", "O": "oʊ", "Y": "ɔɪ", "ʤ": "dʒ", "ʧ": "tʃ", "ᵊ": "ə"}
    PAUSES = ";:,.!?—…"

    def __init__(self, name="am_michael", folder=CACHE, speed=1.0):
        numpy, onnxruntime = numeric()
        if name not in (known := [pathlib.Path(f).stem for f in FILES if f.startswith("voices/")]):
            raise Failure(f"unknown Kokoro voice {name}; try {', '.join(known)}")
        for file in ("onnx/model.onnx", "tokenizer.json", f"voices/{name}.bin"):
            if not (folder / file).is_file():
                raise Failure(f"{folder / file} is missing; run `task voice`, or use --voice espeak")
        self.np, self.speed, self.espeak = numpy, speed, Espeak()
        self.ids = json.loads((folder / "tokenizer.json").read_text())["model"]["vocab"]
        self.styles = numpy.fromfile(folder / f"voices/{name}.bin", "<f4").reshape(-1, 1, 256)
        self.model = onnxruntime.InferenceSession(folder / "onnx/model.onnx", providers=["CPUExecutionProvider"])

    def _symbols(self, text, starred):
        """Kokoro's symbols for a line, and the index where each starred range begins."""
        cuts = sorted({0, len(text), *(i for r in starred for i in r)})
        symbols, begins = "", []
        for a, b in zip(cuts, cuts[1:]):
            if any(a == start for start, _ in starred):
                begins.append(len(symbols))
            # espeak drops punctuation, but Kokoro reads it for phrasing.
            for piece in re.split(rf"([{self.PAUSES}]+(?=\s|$)|[—…])", text[a:b]):
                if piece and piece[0] not in self.PAUSES:
                    sound = self.espeak.phonemes(piece) if piece.strip() else ""
                    for old, new in self.ALPHABET:
                        sound = sound.replace(old, new)
                    piece = " " * piece[0].isspace() + sound + " " * piece[-1].isspace()
                for c in piece:
                    if c in self.ids and not (c == " " and symbols[-1:] in ("", " ")):
                        symbols += c
        return symbols.rstrip(), begins

    def say(self, text, starred=()):
        np = self.np
        symbols, begins = self._symbols(text, starred)
        if not any(c.isalpha() for c in symbols):
            raise Failure(f"there is nothing to say in {text!r}")
        if len(symbols) >= len(self.styles):
            raise Failure(f"this line is too long for one breath; split it: {text[:60]}...")
        sound, lengths = self.model.run(None, {
            "input_ids": [[0, *(self.ids[c] for c in symbols), 0]], "style": self.styles[len(symbols)],
            "speed": np.array([self.speed], "f4")})
        sound, frames = sound.ravel(), np.maximum(1, np.round(lengths.ravel())).astype(int)
        if frames.sum() * self.FRAME != len(sound):
            raise Failure("Kokoro's durations do not add up to its audio; the model file is not the expected one")

        block = self.rate // 200  # 5 ms
        loud, blocks = loudness(np, sound, self.rate)
        if not len(loud):
            raise Failure(f"Kokoro returned silence for {text!r}")
        ends = (np.cumsum(frames) - self.LEAD) * self.FRAME / block
        # Spaces and stress marks lead into the next sound. Silence inside a sound is a pause after it.
        phones, starts, begin = [], [], ends[0]
        for c, end in zip(symbols, ends[1:]):
            starts.append(begin)
            if unicodedata.category(c)[0] != "L" or c in "ˈˌ":
                if c in self.PAUSES:
                    begin = end
                continue
            heard = loud[(loud >= begin) & (loud < end)]
            if len(heard):
                phones.append((begin, heard[-1] + 1, self.SOUNDS.get(c, c)))
            begin = end

        first, last = trim(loud, blocks, int(phones[0][0]))
        at = lambda i: max(0.0, float(i - first) * block / self.rate)
        pcm = (np.clip(sound[first * block:last * block], -1, 1) * 32767).astype("<i2").tobytes()
        return Speech(pcm, [(at(a), at(b), c) for a, b, c in phones], [at(starts[i]) for i in begins])


class Aligner:
    """Finds when each phoneme of a known line is heard: wav2vec2 trained on espeak's phonemes, on the CPU."""

    RATE, STEP = 16_000, 0.02  # seconds between the model's frames
    BLANK = 0

    def __init__(self, folder=ALIGN):
        self.np, onnxruntime = numeric()
        for file in ALIGN_FILES:
            if not (folder / file).is_file():
                raise Failure(f"{folder / file} is missing; run `task voice -- --align`")
        self.ids = json.loads((folder / "vocab.json").read_text())
        self.model = onnxruntime.InferenceSession(folder / "onnx/model_int8.onnx", providers=["CPUExecutionProvider"])

    def units(self, phonemes):
        """The model's tokens for espeak's phonemes."""
        out = []
        for sound in re.split(r"[ _]+", phonemes):
            sound = re.sub("[ˈˌ]", "", sound)
            out += [self.ids[sound]] if sound in self.ids else [self.ids[c] for c in sound if c in self.ids]
        return out

    def _scores(self, sound, rate):
        """The log probability of every token in every frame."""
        np = self.np
        if rate > self.RATE:  # average first, or sibilants fold back into the band the model hears
            sound = np.convolve(sound, np.ones(width := round(rate / self.RATE)) / width, "same")
        x = np.interp(np.arange(int(len(sound) * self.RATE / rate)) * rate / self.RATE, np.arange(len(sound)), sound)
        x = ((x - x.mean()) / (x.std() + 1e-7)).astype("f4")
        raw = self.model.run(None, {"input_values": x[None]})[0][0].astype("f8")
        raw -= raw.max(1, keepdims=True)
        return raw - np.log(np.exp(raw).sum(1, keepdims=True))

    def times(self, sound, rate, units):
        """When each unit is heard, in seconds, and the share of the line that was heard as written."""
        np, scores = self.np, self._scores(sound, rate)
        path = [self.BLANK]
        for unit in units:
            path += [unit, self.BLANK]
        if len(scores) < 2 * len(units):
            return None, 0.0
        best = np.full(len(path), -np.inf)
        best[:2] = scores[0, path[:2]]
        steps = np.zeros((len(scores), len(path)), "i1")
        twin = np.array([i > 2 and i % 2 == 1 and path[i] == path[i - 2] for i in range(len(path))])
        for t in range(1, len(scores)):
            stay, one = best, np.r_[-np.inf, best[:-1]]
            two = np.r_[-np.inf, -np.inf, best[:-2]]
            two[0::2], two[twin] = -np.inf, -np.inf  # a blank is never skipped into, nor between two alike
            choice = np.stack([stay, one, two])
            steps[t] = choice.argmax(0)
            best = choice.max(0) + scores[t, path]
        at, seen = len(path) - 1 - int(best[-2] > best[-1]), {}
        for t in range(len(scores) - 1, -1, -1):
            seen[at] = t  # ends as the first frame of each
            at -= int(steps[t, at])
        heard = [int(a) for a, b in zip(scores.argmax(1), [self.BLANK, *scores.argmax(1)]) if a != b and a != self.BLANK]
        return [(seen[2 * i + 1] + 0.5) * self.STEP for i in range(len(units))], 1 - edits(units, heard) / len(units)


def edits(want, got):
    """How many changes turn one sequence into the other."""
    row = list(range(len(got) + 1))
    for i, a in enumerate(want, 1):
        last, row[0] = row[0], i
        for j, b in enumerate(got, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (a != b))
    return row[-1]


class Recorded:
    """Recorded lines, by an actor or a voice that reports no times: a folder of WAVs, one a line, in name order.

    Kokoro says the same line, which gives every phoneme's time in its version. The aligner hears both, and the
    sounds it finds in each carry those times over to the recording.
    """

    PAUSE = 0.15  # seconds of silence that are a pause and not the closure of a p, t or k
    AGREE = 0.5  # the share of a line's phonemes that must be heard, or it is not that line

    def __init__(self, folder):
        self.files = sorted(pathlib.Path(folder).glob("*.wav"))
        if not self.files:
            raise Failure(f"{folder} has no .wav files")
        self.guide, self.aligner, self.next = Kokoro(), Aligner(), 0
        self.np = self.guide.np
        self.rate = self._read(self.files[0])[1]

    def _read(self, path):
        with wave.open(str(path)) as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                raise Failure(f"{path} must be 16-bit mono: ffmpeg -i {path} -ac 1 -c:a pcm_s16le out.wav")
            return self.np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768, w.getframerate()

    def say(self, text, starred=()):
        np = self.np
        if self.next == len(self.files):
            raise Failure(f"there is no recording of {text!r}: the folder has only {len(self.files)}")
        path, self.next = self.files[self.next], self.next + 1
        sound, rate = self._read(path)
        if rate != self.rate:
            raise Failure(f"{path} is {rate} Hz and {self.files[0]} is {self.rate}; they must match")
        guide = self.guide.say(text, starred)
        model = np.frombuffer(guide.pcm, "<i2") / 32768
        units = self.aligner.units(self.guide.espeak.phonemes(text, "_"))
        loud, blocks = loudness(np, sound, rate)
        theirs, heard = self.aligner.times(sound, rate, units)
        if not len(loud) or heard < self.AGREE:
            raise Failure(f"{path} does not sound like {text!r}: {max(0, heard):.0%} of its phonemes were heard")
        ours, _ = self.aligner.times(model, self.guide.rate, units)
        edge = loudness(np, model, self.guide.rate)[0]
        # The first and last sounds run to the edges of the speech. A breath or a laugh before them stays outside.
        tick, lead = 1 / 200, ours[0] - float(edge[0]) / 200
        spoken = loud[loud * tick >= theirs[0] - lead - 0.1]
        ours = [float(edge[0]) * tick, *ours, float(edge[-1] + 1) * tick]
        theirs = [max(float(spoken[0]) * tick, theirs[0] - lead), *theirs, float(loud[-1] + 1) * tick]
        move = lambda t: float(np.interp(t, np.maximum.accumulate(ours), np.maximum.accumulate(theirs)))

        quiet = [(float(a + 1) * tick, float(b) * tick) for a, b in zip(loud, loud[1:]) if (b - a) * tick > self.PAUSE]
        phones = []
        for a, b, symbol in guide.phones:
            a, b = move(a), move(b)
            for start, end in quiet:  # the actor paused where the guide did not
                if a < end and start < b:
                    a, b = (a, start) if start - a > b - end else (end, b)
            if b - a > 0.005:
                phones.append((a, b, symbol))
        first, last = trim(loud, blocks, int(phones[0][0] / tick))
        # What is heard outside the words is a breath, a sigh or a laugh. The mouth opens a little for it.
        said, others = np.zeros(blocks, bool), []
        for a, b, _ in phones:
            said[int(a / tick) - 8:int(b / tick) + 8] = True
        for i in loud[~said[loud]]:
            if others and i - others[-1][1] < 10:
                others[-1][1] = i
            else:
                others.append([i, i])
        phones += [(float(a) * tick, float(b + 1) * tick, "h") for a, b in others if (b - a) * tick > 0.12]
        at = lambda t: max(0.0, t - first * tick)
        block = rate // 200
        pcm = (sound[first * block:last * block] * 32768).astype("<i2").tobytes()
        return Speech(pcm, [(at(a), at(b), c) for a, b, c in sorted(phones)], [at(move(t)) for t in guide.stresses])


def load(spec):
    """A voice from its command-line name: `kokoro`, `kokoro:af_heart`, `espeak` or `recorded:FOLDER`."""
    kind, _, name = spec.partition(":")
    if kind == "kokoro":
        return Kokoro(name) if name else Kokoro()
    if kind == "recorded" and name:
        return Recorded(name)
    if spec == "espeak":
        return Espeak()
    raise Failure(f"unknown voice {spec}; try kokoro, kokoro:af_heart, espeak or recorded:FOLDER")


def fetch(folder=CACHE, source=MODEL, files=FILES):
    for name, want in files.items():
        path = folder / name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == want:
            continue
        print(f"downloading {name}", flush=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        part, seen = path.with_name(path.name + ".part"), hashlib.sha256()
        try:
            with urllib.request.urlopen(source + name, timeout=60) as r, part.open("wb") as f:
                while chunk := r.read(1 << 20):
                    seen.update(chunk)
                    f.write(chunk)
        except (urllib.error.URLError, TimeoutError) as e:
            raise Failure(f"cannot download {name}: {e}") from e
        if seen.hexdigest() != want:
            part.unlink()
            raise Failure(f"{name} does not match its checksum and was not kept")
        part.replace(path)
    print(f"{folder} is ready")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--align", action="store_true", help="also fetch the model that --voice recorded:FOLDER needs")
    a = p.parse_args()
    try:
        fetch()
        if a.align:
            fetch(ALIGN, ALIGN_MODEL, ALIGN_FILES)
    except Failure as e:
        sys.exit(f"error: {e}")
