---
name: write-take
description: Write Sinew takes (takes/*.py) that perform a scene - turn a character, a situation and lines into directed acting, then audition and revise it. Use when asked for a performance, an audition, acting, a talking character or a new take.
---

# Writing a take

A take is a short Python program: `from perform import Take`, and a function `take(voice)` that returns its `Take`.
Read `takes/key_brave.py`, `key_stung.py` and `key_still.py` first: one scene and the same words, played three ways.
`takes/keep_the_key.py` plays it with the whole body.

## 1. Decide before writing code

Put the answers in the take's docstring.

- **Wants:** what the character is trying to get from the other person, in this scene, as a verb: to keep them here, to
  be forgiven, to win. Never "to express sadness".
- **Hides:** what they would hate the other person to see. This is `feel`. What they show instead is `mask`.
- **Turns:** the one word or silence after which nothing is the same. Build everything else around it.
- **Who they speak to**, and what that person does or says in the gaps. Each answer needs a `listen`.

For auditions, change these answers and keep the words. Takes that differ only in strength are one take.

## 2. Write it

| Call | Use |
|---|---|
| `t.beat("They are moving away")` | names each change, in the character's terms. Use the same beats in every audition |
| `t.feel(name, amount, over)` | what is true. neutral, warm, joy, wry, sad, anger, fear, surprise, disgust, thinking |
| `t.mask(name, amount, over)`, `t.unmask(over)` | what they show instead. It leaks at the brow and chin by itself |
| `t.look(yaw, pitch)` | degrees; `0, 0` is the other person. Left and up are positive |
| `t.head(twist, lean, bend, over)` | degrees, on top of what gaze does. Each call replaces the last, so name every angle you keep |
| `t.say(line, breath, direct, effort, cue=lambda: ...)` | speaks. `*word*` is stressed; `{cue}` runs a direction as the next word starts |
| `t.listen(s)`, `t.hold(s)` | takes in the other person; waits |
| `t.react(name, amount)` | swallow, flinch, almost_speak, tremble, gasp, scoff, clench, close_eyes, nod, shake, shrug, sigh |
| `t.stare(s)` | no blinking from now on for that long |
| `t.camera(orbit, elevation, distance)` | a key it glides to, or with `cut=True` cuts to; 45 is close, 60 shows the shoulders |

`feel`, `mask`, `look`, `head`, `react` and `stare` start now and overlap what follows. Only `say`, `listen` and `hold` take time.

- **React before speaking.** News lands in the face first: `beat`, `react`, `hold`, and only then the line.
- **Play against the line.** "I'm happy for you" needs something else under it, or there is nothing to watch.
- **Change on a word, not between lines.** The turn belongs in a `{cue}`. Give the face `over` 0.3 to 0.6 seconds to get there.
- **Looking away is an event.** People look away to think or hide, and back to see how it was taken. Return to `0, 0`.
- **Use less.** One reaction a beat, one or two stressed words a line. A stare or a held silence beats a third gesture.
- **Keep the last moment.** Hold at least a second after the last line, with something still going on in it.
- Amounts near 1 are clear, 0.3 to 0.6 is a hint, above 1.3 is a cry.

### With the whole body

Use `Take(voice, body=True)` when the scene is about distance, an object, or what the hands give away. A talking face
needs only the head, which fills the frame and renders faster.

| Call | Use |
|---|---|
| `t.arm("R", place, amount, over)` | rest, palm, offer, reach, stop, chest, open; `"L"`, `"R"` or `"LR"` |
| `t.hand("R", shape, amount, over)` | loose, open, cradle, closed, point |
| `t.step(forward, left)` | one step in cm, 10 to 35. Toward someone is asking, away is being hit |
| `t.pose(weight=0.5, spine_bend=6)` | any channel of `sinew channels`, for what has no name |
| `t.camera(..., on="waist")` | face, chest, waist, body or a point. 400 on body is head to foot, 200 on waist, 150 on chest |
| `Take(..., holds={"R": "key"})` | a key in the palm. `closed` hides it, `open` shows it |
| `Take(..., body="man")` | a fit man of 180 cm instead of the average person. Named framings follow; raise points in cm by 5 |

- **The body goes first.** The hand closes or the weight goes back, and then the face or the word follows.
- **Give an object a life.** Seen, closed on, offered, kept. It says what the character will not.
- **Hands are usually still.** One clear move a beat. `feel`, breath and stressed words already move the rest.
- **Cut to what matters:** the hand when it closes, the face when it hears. Cut on a move, and keep each shot over a second.
- To look at a hand in `palm`, `look(-14, -26).head(twist=-8, bend=17)`, with the signs turned for the left.
- What is set before the first `hold` or `say` is how they stand when the scene opens.

`direct` is for the voice: a sentence or two on how the line sounds and where it changes. Describe the sound
("bright, then thin"), not only the feeling. Sounds go in the line in brackets, such as `[Sigh]`, if the reader has them.
Keep a line to one breath. A new intention is a new line.

## 3. Check it by reading

```sh
python3 tools/perform.py takes/NAME.py --score --voice espeak
```

Read the score as an editor: is anything still for over two seconds without a reason? Do several things start at once and
blur? Does the turn land on its word? Real readings run slower than this voice, most of all whispers.

## 4. Audition

```sh
python3 tools/audition.py takes/NAME_*.py -o out/NAME --reader READER --readings 3
```

Look at `sheet.png`: one row a take, one picture a beat. Cover the titles. If you cannot tell two rows apart, or a face does
not show its beat, rewrite that take. `NAME.txt` has the score with the real timing.

The tool keeps the clearest reading, which may not be the one that follows the direction. It prints the length, loudness
and pitch of each: a numb line wants a low and narrow pitch, a whisper the lowest dB, an outburst the widest range. Change
a reading with `--pick TAKE:LINE=READING`. You cannot hear the voice, so never say how it sounds. Ask the person to
listen, and let them choose the take.

Render in full quality, or with `task finish`, only what they chose. `finish` costs money: ask first.
