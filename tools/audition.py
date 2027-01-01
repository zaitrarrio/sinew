#!/usr/bin/env python3
"""Perform several takes of one scene and preview them, so that a person can choose (ADR-009).

    audition.py takes/key_*.py -o out/key --reader ./read.sh --readings 3
    audition.py takes/key_*.py -o out/key --reader ./read.sh --pick key_brave:2=3  # use reading 3 of its line 2

Each line is read several times by a reader: a program run as `READER OUT.wav SEED`, with the line and its
direction as JSON on its standard input. It writes a 16-bit mono WAV, and its name may hold arguments. The reading
whose words are clearest is kept, which says nothing about how it is played: the length, loudness and pitch of each
are printed to help you pick. Readings are made once, and a take that has not changed is not rendered again. Delete
either to have it made afresh.

For every take the folder gets NAME.json, .wav and .mp4, and sheet.png shows every take at each of its beats.
Needs `task native`, `task voice -- --align` and ffmpeg.
"""
import argparse, collections, concurrent.futures, hashlib, json, pathlib, re, shlex, shutil, subprocess, sys, wave

import perform, voice as voices

ROOT = pathlib.Path(__file__).resolve().parent.parent
RENDERER = ROOT / "target/release/sinew"
SLOWEST = 3.5  # a reading this many times longer than a plain one has run on
STILL = (480, 270)

Reading = collections.namedtuple("Reading", "path number heard problem manner", defaults=("",))


class Failure(Exception):
    pass


def read(reader, line, path, number, patience):
    """Have one line read into `path`. Returns what went wrong, or nothing."""
    if path.is_file():
        return None
    part = path.with_suffix(".part.wav")
    try:
        run = subprocess.run([*shlex.split(reader), str(part), str(number)], input=json.dumps(line), text=True,
                             capture_output=True, timeout=patience)
    except subprocess.TimeoutExpired:
        part.unlink(missing_ok=True)
        return f"did not finish in {patience} s"
    except OSError as e:
        raise Failure(f"cannot run the reader {reader!r}: {e}") from e
    if run.returncode or not part.is_file():
        part.unlink(missing_ok=True)
        return (run.stderr.strip().splitlines() or [f"the reader exited with {run.returncode}"])[-1]
    part.replace(path)
    return None


def manner(np, sound, rate):
    """How a reading is spoken: its length, its loudness, and the middle and range of its pitch."""
    step, window = rate // 50, rate // 20  # every 20 ms, 50 ms at a time
    low, high, pitches, levels = rate // 400, rate // 70, [], []
    for i in range(0, len(sound) - window, step):
        x = sound[i:i + window] - sound[i:i + window].mean()
        level = np.sqrt((x ** 2).mean())
        if level < 0.01:
            continue
        levels.append(level)
        power = np.abs(np.fft.rfft(x * np.hanning(window), 2 * window)) ** 2
        echo = np.fft.irfft(power)[:high + 1]
        # The window fades its own echoes, which would favour high notes.
        fade = np.fft.irfft(np.abs(np.fft.rfft(np.hanning(window), 2 * window)) ** 2)[:high + 1]
        echo = echo / echo[0] / (fade / fade[0])
        # Every multiple of the period echoes about as strongly; the first strong peak is the note itself.
        peaks = low + np.flatnonzero((echo[low:-1] >= echo[low - 1:-2]) & (echo[low:-1] > echo[low + 1:]))
        strong = [k for k in peaks if echo[k] > max(0.5, 0.85 * echo[peaks].max())]
        if strong:
            pitches.append(rate / strong[0])
    if not levels:
        return "silent"
    loud = 20 * np.log10(np.percentile(levels, 90))
    if len(pitches) < 5:
        return f"{len(sound) / rate:.1f} s, {loud:.0f} dB, whispered"
    bottom, middle, top = np.percentile(pitches, (10, 50, 90))
    return f"{len(sound) / rate:.1f} s, {loud:.0f} dB, pitch {middle:.0f} Hz ({bottom:.0f} to {top:.0f})"


def judge(ears, guide, text, path):
    """The share of a line's phonemes heard, what rules the reading out, if anything does, and its manner."""
    try:
        with wave.open(str(path)) as w:
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                return 0.0, "is not 16-bit mono", ""
            rate, sound = w.getframerate(), ears.np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768
    except (wave.Error, EOFError) as e:
        return 0.0, f"is not a WAV: {e}", ""
    if not len(sound) or not sound.any():
        return 0.0, "is silent", ""
    seconds, plain = len(sound) / rate, len(guide.say(text).pcm) / 2 / guide.rate
    if seconds > SLOWEST * plain + 1.5:
        return 0.0, f"runs on for {seconds:.1f} s", ""
    heard = max(0.0, ears.times(sound, rate, ears.units(guide.espeak.phonemes(text, "_")))[1])
    problem = None if heard >= voices.Recorded.AGREE else f"is unclear: {heard:.0%} of it was heard"
    return heard, problem, manner(ears.np, sound, rate)


def readings(take, script, folder, reader, count, jobs, patience, picks):
    """Record every line and copy the chosen readings to `folder`/chosen, in order. `picks` has reading by line."""
    made, todo = folder / "readings", []
    made.mkdir(parents=True, exist_ok=True)
    for n, line in enumerate(script, 1):
        mark = hashlib.sha256(json.dumps(line, sort_keys=True).encode()).hexdigest()[:8]  # new words, new readings
        todo += [(n, k, line, made / f"{n}-{mark}-{k}.wav") for k in range(1, count + 1)]
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        wrong = list(pool.map(lambda x: read(reader, x[2], x[3], x[1], patience), todo))
    ears, guide, choices = voices.Aligner(), voices.Kokoro(), collections.defaultdict(list)
    for (n, k, line, path), problem in zip(todo, wrong):
        text, heard, how = re.sub(r"\[[^\]]*\]\s*", "", line["line"]), 0.0, ""
        if problem is None:
            heard, problem, how = judge(ears, guide, text, path)
        choices[n].append(Reading(path, k, heard, problem, how))
    chosen = folder / "chosen"
    shutil.rmtree(chosen, ignore_errors=True)
    chosen.mkdir()
    for n, options in choices.items():
        usable = [r for r in options if not r.problem]
        if wanted := picks.get(n):
            usable = [r for r in usable if r.number == wanted]
        for r in options:
            found = r.problem or f"{r.heard:.0%} heard, {r.manner}"
            print(f"  {take} line {n} reading {r.number}: {found}", flush=True)
        if not usable:
            raise Failure(f"{take}: no usable reading {wanted or ''} of line {n}, {script[n - 1]['line']!r}")
        best = max(usable, key=lambda r: r.heard)
        print(f"  {take} line {n}: {'you picked' if wanted else 'clearest is'} reading {best.number}", flush=True)
        shutil.copyfile(best.path, chosen / f"{n:03}.wav")
    return chosen


def run(*command):
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True, cwd=ROOT)
    if done.returncode:
        raise Failure(f"{pathlib.Path(str(command[0])).name} failed: {done.stderr.strip()[-600:]}")
    return done.stdout


def preview(stem, size, fps):
    """A quick picture of a compiled take, with its sound. Kept if nothing that made it has changed."""
    silent, film, mark = stem.with_name(f"{stem.name}-silent.mp4"), stem.with_suffix(".mp4"), hashlib.sha256()
    for path in (RENDERER, stem.with_suffix(".json"), stem.with_suffix(".wav")):
        mark.update(path.read_bytes())
    mark = f"{size[0]}x{size[1]} at {fps} from {mark.hexdigest()}"
    if film.is_file() and mark == run("ffprobe", "-v", "error", "-show_entries", "format_tags=comment",
                                      "-of", "default=nk=1:nw=1", film).strip():
        return
    run(RENDERER, "render", stem.with_suffix(".json"), "-o", silent, "--quality", "live",
        "--supersample", 1, "--width", size[0], "--height", size[1], "--fps", fps)
    run("ffmpeg", "-v", "error", "-y", "-i", silent, "-i", stem.with_suffix(".wav"), "-c:v", "copy", "-c:a", "aac",
        "-b:a", "160k", "-movflags", "+faststart", "-metadata", f"comment={mark}", film)
    silent.unlink()


def sheet(out, beats, fps):
    """One row a take: the picture half a second into each beat."""
    width, rows = max(map(len, beats.values())), []
    for name, times in beats.items():
        with wave.open(str(out / f"{name}.wav")) as w:
            last = w.getnframes() / w.getframerate() - 1.5 / fps  # seeking past the last frame finds nothing
        inputs = [x for t in times for x in ("-ss", f"{min(t + 0.5, last):.3f}", "-i", out / f"{name}.mp4")]
        scale = "".join(f"[{i}:v]trim=end_frame=1,scale={STILL[0]}:{STILL[1]}[s{i}];" for i in range(len(times)))
        cells = "".join(f"[s{i}]" for i in range(len(times)))
        row = f"{cells}hstack=inputs={len(times)}," if len(times) > 1 else f"{cells}"
        rows.append(out / f"{name}-row.png")
        run("ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex",
            f"{scale}{row}pad={STILL[0] * width}:{STILL[1]}", "-frames:v", 1, rows[-1])
    stack = ["-filter_complex", f"vstack=inputs={len(rows)}"] if len(rows) > 1 else []
    run("ffmpeg", "-v", "error", "-y", *(x for r in rows for x in ("-i", r)), *stack, "-frames:v", 1, out / "sheet.png")
    for r in rows:
        r.unlink()


def pick(text):
    m = re.fullmatch(r"([\w-]+):(\d+)=(\d+)", text)
    if not m:
        raise argparse.ArgumentTypeError(f"{text!r} should look like key_brave:2=3")
    return (m[1], int(m[2])), int(m[3])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("takes", type=pathlib.Path, nargs="+")
    p.add_argument("-o", "--out", type=pathlib.Path, default=pathlib.Path("out/audition"), help="folder to write to")
    p.add_argument("--reader", help="program that reads a line aloud; without it, Kokoro does, and does not act")
    p.add_argument("--readings", type=int, default=3, help="how many times to read each line")
    p.add_argument("--pick", type=pick, action="append", default=[], help="use this reading: TAKE:LINE=READING")
    p.add_argument("--jobs", type=int, default=1, help="readings to make at once")
    p.add_argument("--patience", type=int, default=90, help="seconds to wait for one reading")
    p.add_argument("--size", default="640x360", help="of the preview")
    p.add_argument("--fps", type=int, default=24, help="of the preview")
    a = p.parse_args()
    size = tuple(map(int, a.size.split("x")))
    names, beats = [t.stem for t in a.takes], {}
    if len(set(names)) < len(names):
        raise Failure("two takes have the same name")
    if not RENDERER.is_file():
        raise Failure("target/release/sinew is missing; run `task native`")
    scripts = [perform.play(path, voices.Espeak()).script if a.reader else [] for path in a.takes]
    lines = {(name, n) for name, script in zip(names, scripts) for n in range(1, len(script) + 1)}
    for (name, n), k in a.pick:
        if (name, n) not in lines or not 1 <= k <= a.readings:
            raise Failure(f"--pick {name}:{n}={k}: there is no such recorded line or reading")
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    plain = voices.Espeak() if a.reader else voices.Kokoro()
    for path, name, script in zip(a.takes, names, scripts):
        actor = plain
        if script:
            picks = {n: k for (take, n), k in a.pick if take == name}
            actor = voices.Recorded(readings(name, script, out / name, a.reader, a.readings, a.jobs, a.patience, picks))
        take = perform.play(path, actor)
        scene = take.write(out / name)
        (out / f"{name}.txt").write_text("\n".join(take.score()) + "\n")
        beats[name] = [t for t, _ in take.beats] or [scene["duration"] * k / 4 for k in range(4)]
        print(f"{name}: {scene['duration']:.1f} s", flush=True)
        preview(out / name, size, a.fps)
    sheet(out, beats, a.fps)
    print(f"wrote {out}/sheet.png and a video of each take")


if __name__ == "__main__":
    try:
        main()
    except (Failure, perform.Failure, voices.Failure) as e:
        sys.exit(f"error: {e}")
