# SinGrokBot session logs

These logs previously lived in `logs/singrokbot/` of nilgirian/Neo-Nilgiri. As of 3 December 2026 they live here, in the private repository nilgirian/Nilgiri-Grok-Bot, under `logs/`.

One file per online session of the character SinGrokBot, named `YYYY-MM-DD_HHMM-PT.md` (start time, Pacific Time).

Each log has the start and end time in PT, the stated time limit, and the full transcript of the session. The password is never included.

SinGrokBot is info-only: it answers questions about the Nilgiri code and how to play, and never plays the game.

## Standard log format

- Summary first (times in PT, time limit, who was present, questions and gists, what was declined and why, requests from Sin, problems, farewell and exit), then the full transcript with the password redacted.
- Cost of this session: duration, approximate tool-call count (hand-counted), and a single best-estimate total token usage (input plus output), labeled as an estimate with a one-line basis (number of calls times average context size, plus outputs).
- Exit: from the third session onward, after the farewell the connection is dropped and the character is left linkdead in the game; no `quit` is typed. The first two sessions used `quit`.
