# ADR-006: Finish video with H3 reference-to-video, through fastvideo-rs on RunPod

**Status:** Accepted; `shaded` gives live action that follows the performance. A photograph is honoured with the image fix of fastvideo-rs PR 311 · **Date:** 2026-12-27 · Supersedes ADR-005

## Context
ADR-005 chose Wan2.1-Fun Control in upstream FastVideo. The target is now fastvideo-rs on RunPod. At commit
2abe67b its Fun Control preset builds a 16-channel model, while the published checkpoint takes 48 channels
(noise, control, reference), so that path needs an engine port before it can run.
The same repository already serves H3 Ref2VA, which accepts video references.

## Decision
`tools/finish.py` renders the performance as a 24 fps clip and sends it to `fv-serve` as Video 1, with an
optional photograph as Picture 1, on `minimax/h3-turbo/reference-to-video`.

- The pod comes from fastvideo-rs's own `runpod-pod.sh`: RTX PRO 6000, EU weights volume, $2.70/hr cap
  (RunPod quoted $2.69 on 2026-12-27), balance floor, 43-minute limit: at most $1.94 a run. The script
  deletes it on success, failure and interrupt.
- All local work happens before the pod is rented.
- The motion clip has 17n + 5 frames, 124 for 5 s. fastvideo-rs trims references to that grid, so 120 frames
  would lose the last 13.
- The motion clip is sent at 832x480 whatever the output size. fastvideo-rs bounds reference video per frame,
  not per clip, so a large reference would inflate the text encoder's input (its docs/ports/h3-ref2v.md 8.4).

## Consequences
- H3 follows the clip as a reference. Timing and expression should carry over, but nothing locks them per frame.
- fastvideo-rs was validated on a GPU with image references only. The first run here is also the first with video.
- H3 returns audio. Replace the soundtrack; for a take that speaks, see the fifth run.
- If expressions drift, the next step is per-frame control: port the 48-channel Fun Control input to fastvideo-rs.

## First GPU run (2027-01-01)
`scenes/hello.json`, 480P, turbo, seed 7, video reference only. Pod 5 min 39 s, about $0.25; the job took 125 s.

- **Motion carried over.** Face-tracked against the motion clip over 124 frames: correlation 0.999 for head turn,
  smile and jaw, 0.975 for blinks, at a constant one-frame (42 ms) lead. Head turn is within 0.5 degrees on average.
- **The look did not change.** The output is a near copy of the render (about 29 dB PSNR): the same face, shirt,
  skin and light. The prompt's "none of its rendered look" and "knit sweater" had no effect.
- Per-frame control is therefore not the next problem; separating performance from appearance is.

## Separating performance from appearance (2027-01-01)
- The prompt now follows MiniMax's reference-prompt format (`VIDEO_PROMPT_WRITING_GUIDE_ref_en.md`): `<Video 1>` is
  framing and timing, the acting is an `attribute_transfer`, and the person is a separate subject.
- `--try` picks what H3 is given and can be repeated, so one pod compares several: `shaded`, `photo` (shaded plus a
  photograph), `normal` (the surface-normal pass, which has no skin, light or cloth to copy) and `normal-photo`.
- The normal pass has blank eyes, so it cannot carry gaze. If `normal` wins, the guide pass needs irises.
- A variant that fails does not stop the others, and each result is saved as it arrives.

Second GPU run (2027-01-01): three variants on one pod, 480P, turbo, seed 7. 9 min 56 s, about $0.45, 119 to 126 s a clip.
Correlation is at the best lag against the motion clip, one seed each.

| Variant | Head turn | Smile | Jaw | Blinks | Gaze | Look |
|---|---|---|---|---|---|---|
| `shaded` | 0.995 | 0.999 | 0.996 | 0.954 | 0.963 | live action: real skin, stubble, ribbed sweater; render's light and framing kept |
| `normal` | 0.997 | 0.998 | 0.988 | 0.918 | 0.743 | live action in an invented room; dark, painted-looking brows |
| `photo` | 0.996 | 0.966 | 0.967 | 0.851 | 0.946 | photograph ignored: render's hair and brows, framing far too tight |

- The prompt format was the fix. `shaded` is the default and the same clip that came back as a 3D copy before.
- `photo` is not usable: the shaded clip's own face and hair win over the picture.

Third GPU run (2027-01-01): the photograph with hairless guides (`render --bare`), padded to the video's shape. 480P, turbo,
seed 7, 7 min 56 s, about $0.36.

| Variant | Head turn | Smile | Jaw | Blinks | Gaze | Look |
|---|---|---|---|---|---|---|
| `photo` | 0.996 | 0.999 | 0.993 | 0.974 | 0.948 | live action, framing right, but a different man with a full head of hair |
| `normal-photo` | 0.998 | 0.999 | 0.985 | 0.949 | 0.335 | live action, bald like the guide, still a different man; gaze lost despite drawn irises |

- The framing fault is fixed. The photograph's likeness is still not honoured, so the guide's hair was not the cause.
- The photograph does reach the DiT: both runs denoise in 68 s against 62 s without one.
- fastvideo-rs lays out a video reference's text differently from h3-rs, which follows FastVideo. It writes every
  timestamp, then one vision block for the whole clip (`h3/presentation.rs`); h3-rs writes each timestamp before its own
  block (`h3-text/src/present.rs`). This is a defect, but not yet shown to be why the likeness is lost.

Fourth GPU run (2027-01-01): the third run again, same inputs and seed, on a fastvideo-rs image with
[PR 311](https://github.com/zaitrarrio/fastvideo-rs/pull/311). The earlier image also shipped binaries from 2026-12-17, so
the two differ by more than that fix. 10 min 40 s, about $0.48.

| Variant | Head turn | Smile | Jaw | Blinks | Gaze | Look |
|---|---|---|---|---|---|---|
| `photo` | 0.997 | 0.994 | 0.971 | 0.940 | 0.814 | the photographed person; keeps the guide's dark backdrop and plain top |
| `normal-photo` | 0.997 | 0.999 | 0.987 | 0.953 | 0.823 | the photographed person, in an invented outdoor setting with natural light |

- The likeness was lost in fastvideo-rs, not in H3: its image encoder scrambled every reference picture. The video
  timestamps found after the third run were one of five defects there.
- Gaze is the weakest signal. `photo` fell from 0.948 to 0.814 and `normal-photo` rose from 0.335 to 0.823.
- PR 311 is in fastvideo-rs images from `tools-v0.1.112` on. `tools/finish.py` sets no image, and the launcher then
  boots `:cuda`, the newest `main` build (not `stable`), so `--look` needs no `FV_SERVE_IMAGE`. That build has not
  been run on a GPU; the fourth run used one from the PR's branch.

Fifth GPU run (2027-01-01): speech. `takes/drama.py` with directed Ming-3.0-tts recordings, 12.25 s, 480P, turbo, seed 7,
`shaded`, on `:cuda` (sha256:17ad3fda, the first GPU run of that build here). Pod 19 min 8 s, about $0.86; 450 s and 433 s a
clip, of which about 300 s is denoising. One seed each.

| Given to H3 | What came back |
|---|---|
| clip with its soundtrack, and the words in the prompt | all four lines spoken, in a close copy of the voice; tears, a shout |
| the same clip silent, "does not speak" | the same acting, 0.6 to 0.8 s early from line 2 on, so out of sync with the recording |

- **H3 keeps the timing inside a phrase and may stretch the pauses.** Lines 1 and 2 came back at the same instant (within
  20 ms at most sounds). It then held a pause 0.95 s longer, and lines 3 and 4 followed 0.95 and 0.83 s late.
- **The whole performance moves with the voice.** Once that is allowed for, correlation with the clip is 0.90 and 0.89 for the
  lips (lines 1 and 2, then 3 and 4), 0.97 for head turn, 0.98 for tilt and 0.94 to 0.96 for raised brows. Blinks (0.58, 0.66)
  and gaze (0.77, 0.47) are weak.
- **The picture runs early:** the lips by 1.25 to 1.5 frames here, and by one frame in the first run.
- `finish.py` therefore finds each phrase of the recording in H3's sound, moves it there and a frame earlier, and puts that on
  the picture. The lips then met on all 7 p, b and m sounds, as they do in Sinew's own render; with H3's sound, on 5.
- The silent clip left the guide's timing although 5 s clips had not. Length is a likely cause, but was not tested. Without
  speech in H3's sound, nothing shows `finish.py` how far to move the recording.

## Whole people, upright frames and cuts (2027-01-02, not yet run on a GPU)
Takes now have a body, hold things and cut between shots (ADR-011), and the prompt spoke of one head in one shot.

- `--aspect 9:16` sends a 480x832 clip and asks for an upright video. 16:9 stays the default.
- `finish.py` reads the scene. With a `body`, `<Subject 2>` covers stance, steps, arms, hands and fingers. What `holds` names is a
  subject of its own, kept in size and place, with a real surface.
- Cuts are camera keys that follow each other at once. MiniMax's format gives each shot its own text and the later ones their
  time, `[Shot 2] At 00:01.500, the shot cuts to ...`, so a clip with cuts needs one `--shot` for each, with any words in the
  shot where they are spoken. The time is that of the first frame of the new shot.
- Prompts for scenes without these are the same as before, to the letter.
- The prompt is written beside the clip, so that it can be read before a GPU is rented.
