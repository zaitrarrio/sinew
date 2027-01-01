# ADR-008: Perform to recorded lines

**Status:** Accepted · **Date:** 2027-01-01 · Extends ADR-007

## Context
Kokoro reads every line in the same calm voice. Drama needs an actor, or a voice model that takes direction, such as
Ming-3.0-tts-0.5B (MIT), and neither reports when each phoneme is spoken.

## Decision
`--voice recorded:FOLDER` takes one WAV per line, in name order, and finds the phonemes in it.

- **Kokoro says the line too.** That gives every phoneme and its time in Kokoro's version. An aligner finds the same
  sounds in both versions, and each time is carried over between the two nearest sounds. Kokoro's audio is discarded.
- **The aligner is wav2vec2 trained on espeak's phonemes** (`wav2vec2-lv-60-espeak-cv-ft`, Apache-2.0, 318 MB in int8,
  on the CPU). It marks where a sound is heard, not where it starts, which is why it is used on both versions.
- **Silence over 150 ms is a pause.** A shorter one can be the closure of a p, t or k.
- **Other sound is breath.** A sigh or laugh outside the words opens the mouth a little.
- **A line is refused when under half of its phonemes are heard:** the wrong file, or a voice that dropped words.
- **The take is the script.** `say(..., direct="...")` and sounds in brackets go to `--script` and never to a voice.
  `effort` scales how far the mouth opens, but not closures.
- **`finish.py --sound --speech`** gives H3 the voice as the clip's own soundtrack and quotes the words in its prompt. H3
  speaks the lines again and may pause longer between them, so the take's recording is moved phrase by phrase to
  fit before it goes on the result. H3's own version is kept beside it. ADR-006 has the measurements.

## Consequences
- Against lines whose true times are known, half of the phonemes start within 5 ms and 90% within 20 ms (test P10,
  another Kokoro voice at 0.85 speed). Very fast speech is worse: at 1.3 speed half are within 30 ms.
- On twelve directed Ming recordings (whispers, a shout, sighs), sibilants are heard 10 ms from where they are placed.
- Both are inside one video frame (42 ms).
- Recordings are not in the repository, so a take performed to them cannot be rebuilt from it alone.
