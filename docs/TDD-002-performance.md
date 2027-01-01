# TDD-002: Performance compiler

Pairs with ADR-007. Tests are written before the code they cover.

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

P1 and P2 measure the muscles after Sinew's own response time, not the keys: a muscle needs 50 ms to let go, so keys
that look closed can leave the lips apart.

P1 to P6 and P8 use a stand-in voice and need nothing installed. P7 and P10 are skipped without
`task voice -- --align`.

Out of scope: tongue, other languages, live speech.
