#!/usr/bin/env python3
"""Voices for perform.py: speech with the time of every phoneme (ADR-007).

    voice.py            # download Kokoro into .cache/kokoro and check it

A voice has a sample `rate` and a method `say(text, starred) -> Speech`, where `starred` lists the
(start, end) character ranges to stress. Kokoro needs numpy and onnxruntime; both voices need espeak-ng.
"""
import argparse, ctypes as C, ctypes.util, hashlib, json, math, pathlib, re, sys, unicodedata
import urllib.error, urllib.request
from typing import NamedTuple

CACHE = pathlib.Path(__file__).resolve().parent.parent / ".cache/kokoro"
MODEL = ("https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX-timestamped/resolve/"
         "dd4401a9add81ac692d20e240d22ec9dda82cc29/")
FILES = {  # name: SHA-256
    "onnx/model.onnx": "651ea8291843a92276a4a003581a215cb07d15e47dde6fcfb1b768f9a1682054",
    "tokenizer.json": "77a02c8e164413299b4b4c403b14f8e0e1c1b727db4d46a09d6327b861060a34",
    "voices/am_michael.bin": "1d1f21dd8da39c30705cd4c75d039d265e9bc4a2a93ed09bc9e1b1225eb95ba1",
    "voices/af_heart.bin": "d583ccff3cdca2f7fae535cb998ac07e9fcb90f09737b9a41fa2734ec44a8f0b",
}


class Failure(Exception):
    pass


class Speech(NamedTuple):
    pcm: bytes  # 16-bit mono
    phones: list  # (start, end, IPA symbol) in seconds; gaps between them are silence
    stresses: list  # when each starred word starts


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

    def phonemes(self, text):
        """IPA for a piece of text, with ^ joining the letters of one sound."""
        buffer = C.create_string_buffer(text.encode())
        rest, out, utf8 = C.c_void_p(C.addressof(buffer)), [], 1
        while rest.value:
            out.append(self.lib.espeak_TextToPhonemes(C.byref(rest), utf8, self.IPA | self.TIE).decode())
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
        try:
            import numpy, onnxruntime
        except ImportError as e:
            raise Failure(f"Kokoro needs {e.name}; run `task voice`, or use --voice espeak") from e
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
        level = np.sqrt((sound[:len(sound) // block * block].reshape(-1, block) ** 2).mean(1))
        loud = np.flatnonzero(level > max(0.004, level.max() * 0.02))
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

        # Keep a little air around the line; Kokoro pads it with up to half a second.
        first = max(0, min(int(phones[0][0]), int(loud[0])) - 6)
        last = min(len(level), int(loud[-1]) + 16)
        at = lambda i: max(0.0, float(i - first) * block / self.rate)
        pcm = (np.clip(sound[first * block:last * block], -1, 1) * 32767).astype("<i2").tobytes()
        return Speech(pcm, [(at(a), at(b), c) for a, b, c in phones], [at(starts[i]) for i in begins])


def load(spec):
    """A voice from its command-line name: `kokoro`, `kokoro:af_heart` or `espeak`."""
    kind, _, name = spec.partition(":")
    if kind == "kokoro":
        return Kokoro(name) if name else Kokoro()
    if spec == "espeak":
        return Espeak()
    raise Failure(f"unknown voice {spec}; try kokoro, kokoro:af_heart or espeak")


def fetch(folder=CACHE):
    for name, want in FILES.items():
        path = folder / name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == want:
            continue
        print(f"downloading {name}", flush=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        part, seen = path.with_name(path.name + ".part"), hashlib.sha256()
        try:
            with urllib.request.urlopen(MODEL + name, timeout=60) as r, part.open("wb") as f:
                while chunk := r.read(1 << 20):
                    seen.update(chunk)
                    f.write(chunk)
        except (urllib.error.URLError, TimeoutError) as e:
            raise Failure(f"cannot download {name}: {e}") from e
        if seen.hexdigest() != want:
            part.unlink()
            raise Failure(f"{name} does not match its checksum and was not kept")
        part.replace(path)
    print(f"Kokoro is ready in {folder}")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    try:
        fetch()
    except Failure as e:
        sys.exit(f"error: {e}")
