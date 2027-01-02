# Sinew

One procedural human, driven by facial muscles, for two jobs: **code2video** and **live avatars**.
A single Rust core computes the face and hair. The same code renders video files, runs in the
browser with WebGPU, and streams from a server GPU. Rendered scenes can show the whole, dressed person; live
avatars cover head and shoulders.

## Quick start

Needs Rust 1.95+, Node 22+, pnpm, ffmpeg, [go-task](https://taskfile.dev) and a Vulkan, Metal or DX12 GPU.

```sh
task setup      # tools, dependencies, .env
task render     # out/hello.mp4
task dev        # web client on http://localhost:5173, server on :8080
```

`task --list` shows the rest. `task up GPU=1` runs the server in Docker on an NVIDIA host.

## Writing a scene

A scene is JSON: keys are `[seconds, value]`, eased between. See [scenes/hello.json](scenes/hello.json).

```json
{
  "version": 1, "fps": 30, "duration": 3,
  "blinks": [0.6],
  "muscles": { "zygomaticus_major": [[0.5, 0], [1.2, 0.8]], "corrugator_L": [[1.5, 0], [1.8, 0.5]] },
  "head": { "twist": [[0, -10], [3, 10]] },
  "hair": { "top": 7, "sides": 3, "curl": 0.5, "color": [0.05, 0.024, 0.012] }
}
```

- A paired muscle without `_L` or `_R` moves both sides. A misspelt name lists the closest matches.
- Angles are degrees, lengths cm, wind cm/s. `identity` takes up to 45 MHR shape weights.
- fps must divide 120, because the simulation ticks 120 times a second.

`task proxies` writes depth, normal and part-ID videos to guide a video model.

### The whole body

Add a `body` block, even an empty one, and the scene shows a whole person standing on a floor. See
[scenes/standing.json](scenes/standing.json).

```json
"camera": [[0, 20, 4, 400]], "aim": [[0, 0, 90, 0]],
"body": {
  "weight": [[1, 0], [2, 1]],
  "breath": [[0, 0], [1.5, 1], [4, 0]],
  "arm_forward_R": [[2, 2], [3, 34]], "elbow_bend_R": [[2, 16], [3, 88]]
}
```

- `target/release/sinew channels` lists every channel with its unit, rest value and limits. Unkeyed ones stay at rest,
  which is a relaxed stance. As with muscles, a name without `_L` or `_R` means both sides; a track for one side wins.
- Feet stay where `foot_out`, `foot_forward` and `foot_up` put them while `weight` and `pelvis_*` move the hips.
  Set `leg_free` to 1 to pose a leg by its joints.
- `aim` is the point the camera looks at and turns about, in cm: x toward the character's left, y up from the floor,
  z forward. Without it the camera stays on the face. 400 cm with an aim at y 90 shows head to foot.
- `head` still turns the neck and head, on top of whatever the spine does.
- `"holds": {"R": "key"}`, beside `body`, puts a house key in the right palm for the whole scene. See
  [scenes/holding.json](scenes/holding.json).
- `"build": {"shoulders": 3.5, "thighs": 3}`, beside `body`, makes those bones that many cm wider or longer than the
  average person's. Parts are shoulders, hips, torso, neck, upper_arms, forearms, thighs, shins and hands. `identity` shapes
  the flesh. [scenes/man.json](scenes/man.json) is a man of 180 cm; see [ADR-012](docs/decisions/ADR-012-builds.md).

## Directing a performance

Writing keys by hand is slow. A *take* is a short Python program that says what happens, and `tools/perform.py`
compiles it into a scene with speech, lip-sync, expressions, gaze, blinks and breath.

```python
from perform import Take

def take(voice):
    t = Take(voice, seed=11)
    t.look(-15, -6).feel("thinking").hold(0.7)
    t.look(0, 0).feel("warm").say("*Nobody* wrote this smile.")
    return t.feel("joy").hold(1)
```

```sh
task voice                          # once: downloads the Kokoro voice. Needs espeak-ng installed
task perform TAKE=takes/smile.py    # out/smile.mp4, with sound
```

- `say` speaks and takes as long as the line does. Stars mark stressed words. `hold` waits.
- `feel` takes neutral, warm, joy, wry, sad, anger, fear, surprise, disgust or thinking, and an amount.
- `look`, `head` and `camera` are in degrees. They start at once and overlap whatever comes next.
- The same take, voice and seed give the same scene on the same machine.
- A take runs as a program, so only run takes you trust.

`-- --voice kokoro:af_heart` picks the other voice; `-- --voice espeak` needs no download. The scene in `out/` is an
ordinary one, so `proxies` and `finish` accept it. See [ADR-007](docs/decisions/ADR-007-performance-compiler.md).

### Acting

`feel` is what is true; `mask` is what the character shows instead, and it leaks at the brow and chin. A cue in braces
runs a direction on a word:

```python
t.feel("sad", 1.4).mask("joy", 0.75)
t.say("That's *great*. I'm {crack}happy for you.", crack=lambda: t.unmask().look(-9, -13))
t.react("swallow").listen(1.5)
```

- `react` takes swallow, flinch, almost_speak, tremble, gasp, scoff, clench, close_eyes, nod, shake, shrug
  or sigh.
- `listen` attends to someone unseen. `stare` holds off blinks. `beat` names a moment.
- `python3 tools/perform.py TAKE --score` prints what happens when.

To choose between ways of playing a scene, write a take of each and audition them:

```sh
task audition TAKES="takes/key_*.py" -- -o out/key --reader ./read.sh   # needs `task voice -- --align`
```

That gives a video of every take, and `sheet.png` with each one at every beat. The reader is your own program:
`read.sh OUT.wav SEED`, with `{"line": ..., "direct": ...}` on its standard input. Every line is read three times and the
clearest kept; `--pick key_brave:2=3` takes another. Without a reader Kokoro speaks, and does not act.

`.claude/skills/write-take` teaches Claude Code to write takes: describe a character and a situation and ask for an
audition. See [ADR-009](docs/decisions/ADR-009-acting.md).

### With the whole body

`Take(voice, body=True)` casts the whole person. Breath, sway and the beat of stressed words come by themselves, and
`feel` changes how they stand. `body="man"` casts a fit man of 180 cm instead of the average person, who is an average of men
and women; named framings move to his height.

```python
t = Take(voice, body=True, holds={"R": "key"})
t.camera(distance=400, on="body").arm("R", "palm").look(-14, -26).hold(1.5)
t.look(0, 0).react("shrug").say("Keep it.")
t.step(forward=16).arm("R", "offer").camera(5, 9, 215, on="waist", cut=True).hold(1)
```

- `arm` takes `"L"`, `"R"` or `"LR"` and a place: rest, palm, offer, reach, stop, chest or open.
- `hand` shapes the fingers: loose, open, cradle, closed or point.
- `step` takes one step in cm. `pose(weight=0.6, spine_bend=8)` sets any channel by name.
- `react` also takes shrug and sigh. An arm that is doing something keeps doing it.
- `camera(on=...)` frames the face, chest, waist, body or a point, and `cut=True` cuts instead of gliding.

[takes/keep_the_key.py](takes/keep_the_key.py) plays a whole scene this way. See
[ADR-011](docs/decisions/ADR-011-body-in-takes.md).

### Recorded lines

Kokoro reads; it does not act. An actor, or a voice model that takes direction, can supply the lines instead:

```python
t.feel("anger").say("The *hard* part was never the *face*!", effort=1.5,
                    direct="A sudden outburst of anger and grief. He shouts, his voice cracking with pain.")
t.feel("sad", 1.6).say("[Sigh] It was *meaning* it.", effort=0.9, direct="Utterly broken, a trembling whisper.")
```

```sh
task voice -- --align                                # once: also downloads the model that times recordings
python3 tools/perform.py takes/drama.py --script     # every line with its direction, as JSON
task perform TAKE=takes/drama.py -- --voice recorded:lines    # lines/1.wav, lines/2.wav, ... in order
```

For live action, give `finish` the sound and the words too. H3 speaks them again, and the recording is fitted to its lips:

```sh
task finish SCENE=out/drama.json PROMPT="A man of thirty alone in a dark room" -- --seconds 12 --sound out/drama.wav \
  --speech "<Subject 1> (S1) whispers, hurt, <d>[English] Nobody wrote this smile.</d> He cries out, <d>[English] ...</d>"
```

Recordings are 16-bit mono WAVs, one a line. A sound in brackets is for whoever records the line; sighs and laughs
are found in the recording and open the mouth. `effort` opens it further for a shout. Use only voices you may use.
See [ADR-008](docs/decisions/ADR-008-recorded-lines.md).

## Live-action output with fastvideo-rs

Sinew renders the performance; H3 reference-to-video re-creates it as live action on a RunPod GPU.
Set `RUNPOD_API_KEY` and `FV_REPO` in `.env`, then:

```sh
task finish PROMPT="Photograph of a young man in a dark knit sweater, warm side light, 85mm" -- --look face.jpg
```

It renders first, shows the maximum cost, asks, rents one RTX PRO 6000, writes `out/hello-h3/final.mp4` and
deletes the pod. `--try shaded --try normal` compares guides on one pod and writes `final-<name>.mp4` for each.
`--look` gives the
person's likeness with fastvideo-rs images from `tools-v0.1.112` (2027-01-01) on; the launcher takes the newest build
unless `FV_SERVE_IMAGE` pins one. `--resolution 480P` is the cheap first try. To use a server that is already running, call
`tools/finish.py` with `--base`.

For a whole person, add `--aspect 9:16`. H3 is told about the body and what is held, and a scene that cuts needs one `--shot`
for each shot, saying what happens in it. `--prepare-only` renders the clip and writes the prompt without renting anything. See [ADR-006](docs/decisions/ADR-006-h3-runpod.md).

## Live control

Browser and server avatars take the same patch; anything left out keeps its value:

```json
{ "muscles": { "digastric": 0.4 }, "head": [12, 0, -5], "gaze": [8, 0], "wind": [200, 0, 0] }
```

Over the WebSocket at `/stream`, send `{"type":"hello","token":"..."}` first, then
`{"type":"control","patch":{...}}`. Each binary reply is a flag byte (1 for a key frame) and an H.264 access unit.

## Layout

| Path | What it is |
|---|---|
| `crates/core` | Muscles, rig, hair, held things and timing. Deterministic, no GPU |
| `crates/render` | wgpu renderer and WGSL shaders |
| `crates/cli` | `sinew render`, `fingerprint`, `bench`, `channels` |
| `crates/stream` | WebSocket server and encoder |
| `crates/web`, `web` | WASM bindings and the TypeScript client |
| `tools/convert.py`, `tools/dress.py` | Build the head and body assets from MHR, and the clothes |
| `tools/perform.py`, `tools/posture.py`, `tools/voice.py`, `takes` | Performance compiler, what it knows of the body, its voices and example takes |
| `docs` | Decisions and the test plans ([head](docs/TDD-001-head-slice.md), [performance](docs/TDD-002-performance.md), [body](docs/TDD-003-body.md)) |

## Known limits

- Muscles blend sculpted shapes. There is no simulated tissue, so skin does not slide or wrinkle dynamically.
- Muscle gains were set by eye, not fitted to captured faces.
- Clothes follow the skin and do not fold or swing. Hands can pass through the body.
- A held thing stays in its hand for the whole scene: it cannot be put down or passed on. There is no walk cycle.
- Hair strands collide with the head but not with each other, and do not store twist.
- The browser version needs WebGPU. The server version needs WebCodecs and a low-loss network.
- Lip-sync is for rendered takes, in English, without a tongue. Live avatars have no lip-sync or face tracking yet;
  both would feed the live control patch.
