> **Exact numbers (Frederick, 2026-12-12):** SinGrokBot answers every question accurately and as completely as he can for every player, exact numbers included, whenever the sources support them. Nobody is restricted, Testudo included.

> **RETIRED 2026-12-12:** Office hours run ONLY on the keeper (keeper/run.sh, webhook on). Never use the old executor-mode sg-* tools, now moved to tools/retired-executor/, not even as a fallback. If the keeper breaks, fix or debug it.

# Nilgiri-Grok-Bot

Private repository for **SinGrokBot**, the info-only office-hours character on Nilgiri the Forgotten World. It answers questions about how to play and about the Nilgiri code. It does not play the game.

This repo holds the drivers that log SinGrokBot in, the no-AI keeper that can run a sitting, design notes, session notes, and the published office-hours session logs. Game-server code stays in [nilgirian/Neo-Nilgiri](https://github.com/nilgirian/Neo-Nilgiri).

## Layout

| Path | Role |
|------|------|
| `tools/` | `sg-*` login and session scripts used by the original office-hours executor |
| `keeper/` | No-AI keeper: stays logged in, wakes a webhook routine only when a player event needs an answer, writes and publishes the session log |
| `design/` | Design draft for the lower-token keeper |
| `SESSION-PROMPT.md` | Session rules the executor and the webhook routine reload |
| `notes.md` | Quick reference used during sittings |
| `session-notes/` | Per-session working notes |
| `redacted/` | Intermediate redacted transcripts of logs already published under `logs/` |
| `logs/` | Published session logs, one file per sitting, named `YYYY-MM-DD_HHMM-PT.md` (start time, Pacific Time) |

## Working copy

The live working tree on the Grok Bot box is `/home/box/agent-data/singrokbot/`. It is a clone of this repository. After a box reset, `git pull` in that directory and, if needed, restore bundled deps with `pip install -t keeper/vendor -r keeper/requirements.txt`.

## Secrets stay outside the repo

Passwords, webhook URLs and secrets, `keeper/config.toml`, `.env` files, keys, and tokens are not in this repository. On the box they live under `/home/box/agent-data/secrets-shared/` or in environment variables (`SINGROKBOT_SSH_PASSWORD`, `SINGROKBOT_WEBHOOK_URL`, `SINGROKBOT_WEBHOOK_SECRET`). The game password is passed on stdin or read from a file that is never committed. See `keeper/config.example.toml`.

Raw session captures (`segments/`, `tools/run*`, `keeper/var/`) and bundled `keeper/vendor/` are also gitignored.

## Publishing logs

New session logs go straight to `main` at `logs/YYYY-MM-DD_HHMM-PT.md`, with no branch and no PR. Redact the password and omit the raw login exchange before publishing. Driver and keeper changes in this repo also go to `main`. Game-server changes in Neo-Nilgiri still go through a PR.
