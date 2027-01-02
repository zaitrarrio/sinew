# TDD-002: Performance compiler

Pairs with ADR-007 to ADR-009, ADR-011 and ADR-012. Tests are written before the code they cover.

| # | Requirement | Test | Pass limit |
|---|---|---|---|
| P1 | Lips meet on p, b and m | jaw opening on a video frame inside each one, between open vowels | under 0.05 |
| P2 | Vowels open the mouth | widest jaw opening inside each open vowel, between closed lips | over 0.3 |
| P3 | Sinew accepts the output | compiled scene through the `sinew` parser and one second of simulation | no error |
| P4 | Takes repeat | compile twice; build twice from one seed | identical |
| P5 | A one-sided feeling does not disturb a later two-sided one | left and right smile after `wry` then `joy` | within 20% |
| P6 | Sound and picture last equally long | WAV against scene duration | 1 sample |
| P7 | Kokoro's phonemes match its sound | lag between predicted and heard sibilants, on two voices | 20 ms |
| P8 | Mistakes are reported | unknown feeling, unmatched star, missing voice files | named in the message |
| P9 | Lips never pass through each other | rim gap with `orbicularis_oris_closing` at every jaw opening (Rust, T2) | no smaller than at rest, less 1 mm |
| P10 | Phonemes are found in a recording | start times in another voice's lines, whose true times are known | half within 25 ms, 90% within a video frame (42 ms) |
| P11 | A cue lands on its word | time of a look set on a word, a stressed word and a line's end | 1 curve sample (17 ms) |
| P12 | A mask hides the mouth and not the brow | strength of `sad` under `warm`, and after `unmask` | mouth under 40%, inner brow over 70%, then all of it |
| P13 | Reactions pass and do not open the lips | every reaction alone, and through p, b and m | back to zero; as P1 |
| P14 | Listening is not freezing; staring does not blink | gaze and brow through `listen`; blinks through `stare` | moves within every 1.5 s; none |
| P15 | Auditions keep the clearest reading | a reader that garbles, runs on or fails on some seeds | the clear one; named in the message |
| P16 | Directions reach the body | every arm place, hand shape, reaction and feeling in a whole-body take, through `sinew` | accepted; inside every channel's limits |
| P17 | Steps do not slide | each foot's place on the floor while it is down, through steps in four directions | 1 mm |
| P18 | `look(0, 0)` holds the other person | head plus trunk angles through bends, twists and every feeling | as without the trunk, 0.5 degrees |
| P19 | A mask does not hide the stance | `sad` under `warm` against `sad` alone | face as P12; stance over 70% |
| P20 | A busy arm stays busy | an offered hand through a shrug | 2 degrees; shoulders still rise |
| P21 | The body never freezes | breath, weight and arms in every 2 s of a hold | moves |
| P22 | The body leaves the face alone | muscles, blinks and gaze of one take with and without the body; the take compiled twice | identical; no new keys without it |
| P23 | A cut is a cut | camera and aim 2 ms before one and at it | the old shot; the new one |
| P24 | A take can cast a build | `body="man"` through `sinew`; named framings against the average person's; every other track | accepted; higher by the bones below them; identical |

P1 and P2 measure the muscles after Sinew's own response time, not the keys: a muscle needs 50 ms to let go, so keys
that look closed can leave the lips apart.

P1 to P6, P8, P11 to P14 and P16 to P24 use a stand-in voice and need nothing installed. P7, P10 and P15 are skipped without
`task voice -- --align`.

Out of scope: tongue, other languages, live speech.
