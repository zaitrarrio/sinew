# ADR-009: Acting inside a take

**Status:** Accepted · **Date:** 2027-01-01 · Extends ADR-007

## Context
A take could only change its mind between lines, show one feeling at a time and hold still. Acting needs a face
that falls on one word, a smile that fails to cover something, and a person who takes in what they hear. Takes are
mostly written by language models, so each of these has to be one plain call.

## Decision
| Call | What it does |
|---|---|
| `say("No, {drop}it's fine.", drop=lambda: t.look(-12, -14))` | runs directions as that word starts, or as the line ends |
| `mask("warm")`, `unmask()` | shows one feeling over the one underneath |
| `react("swallow")` | a short involuntary action, over whatever else happens |
| `listen(1.5)`, `stare(3)` | attends to someone unseen; keeps the eyes from blinking |
| `beat("She already knows")` | names a moment, for people and for `audition.py`. It changes nothing in the picture |

- **A mask leaks.** People can pose the mouth at will, but hardly the inner brow, the brow furrow, the chin or the
  muscle around the eye (Ekman and Friesen's "reliable" muscles). So the hidden feeling keeps most of its strength
  there and little elsewhere, and a masking smile does not reach the eyes. The shares are set by eye.
- **Cues use the time of a word, which every voice already reports** for stressed words, recordings included.
- **Directions in a cue cannot move time.** `say`, `hold` and `listen` inside one are refused.
- **Reactions are a table of keys**, like the feelings, and give way to speech at the lips.
- **Existing takes compile to the same scene**, byte for byte.

`tools/audition.py` performs several takes of one scene and previews them side by side. Each line is read several times by
a *reader*: any program that turns a line and its direction into a WAV. The clearest reading is kept unless a person
picks another. What makes a performance good is not scored: no measure we have says so.

`.claude/skills/write-take` tells a model how to write one: first what the character wants, hides and discovers,
then code.

## Alternatives considered
- **Keys with times in seconds:** exact, but every new reading moves the words, so takes would need re-timing.
- **A model that picks the best take:** it can see stills but hears nothing, and was never compared with people's choices.

## Consequences
- The same take can be read by another actor and its looks still land on the right words.
- There are no tears, throat or tongue in Sinew's own render. `finish` can ask for tears in its prompt.
