# ADR-007: Compile directed lines into scenes

**Status:** Accepted · **Date:** 2027-01-01

## Context
Sinew exposes muscles, head, gaze and blinks, but a person has to write every key by hand. Code2video needs
the step above: say a line, feel something, look away, and get a performance. Speech is the hard part, because
lips that miss a p, b or m are noticed at once.

## Decision
`tools/perform.py` compiles a *take*, a short Python program, into an ordinary scene file and a matching WAV.
Nothing in the renderer, the live paths or the scene format changes.

| Layer | Source | Drives |
|---|---|---|
| Speech | phoneme times from the voice | jaw and lips, blended so that neighbouring sounds pull on each other |
| Feeling | `feel()`, after the FACS prototypes | brows, cheeks, lids; weaker at the mouth while talking |
| Emphasis | `*starred*` words | brow flash and nod |
| Gaze | `look()` | eyes at once, head late and part of the way |
| Life | the seed | blinks, breath, sway, small eye movements, slight asymmetry |

- **The voice sets the timing.** A voice returns audio and the start and end of every phoneme. Nothing is
  aligned afterwards, so lips cannot drift from the sound.
- **Kokoro-82M is the default voice** (Apache-2.0, 24 kHz, runs on a CPU). Its ONNX export reports a duration per
  phoneme. `tools/voice.py` downloads a pinned revision and checks its SHA-256.
- **espeak-ng** turns text into phonemes for Kokoro, and is itself a robotic voice that needs no download. It is
  GPL-3.0, so Sinew loads the copy the user installed and never ships it.
- **Kokoro's durations run late.** The sound comes two frames (50 ms) before they say, and the last phoneme
  before a pause is credited with the silence. `voice.py` corrects both; test P7 holds it.
- **Keys anticipate the muscles.** Sinew's muscles need 15 ms to contract and 50 ms to let go (ADR-002), slower than
  speech. The compiler asks for more, sooner, so that the face follows the intended curve.
- **Lips close with the jaw.** `orbicularis_oris_closing` drives MHR's `lipsToward` shapes, which offset an open
  jaw. ADR-002 now limits them to the jaw's opening, and the compiler closes the jaw itself.

## Alternatives considered
- **A Rust crate beside the core:** would serve live avatars too, but the gains are still being tuned by eye and a
  script is quicker to change. Port it when live speech is needed.
- **Audio-driven face models:** learned motion, but they output shapes or video instead of muscles, and the
  result cannot be directed or edited.
- **Forced alignment of any recording:** rejected as the default, because a voice that reports its own times is exact.
  Added on 2027-01-01 for recorded lines; see ADR-008.

## Consequences
- A take is a program. Run only takes you trust.
- On 83 p, b and m sounds in two Kokoro voices, the lips met on a video frame every time (rim gap 0.50 cm or less;
  0.45 is the face at rest). espeak-ng speaks faster and missed 3 of 43, by 0.2 mm.
- The mouth shapes and feelings are set by eye, like the muscle gains in ADR-002. There is no tongue control, so
  th, t, d, n and l look alike.
- English only for now.
- Live avatars cannot use this yet: it needs the whole line before it starts.
