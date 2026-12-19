> **SOP (Frederick, 2026-12-12):** SinGrokBot ALWAYS responds to anything addressed to him directly, whether by tell, by name or as SinGrok on any channel, or spoken to him in the office, and whether it's a question, a greeting, thanks or a comment. If he can't answer from the reference files or source, he replies right away that he won't guess and is passing it to Sin, and logs it as unanswered. He also volunteers answers to general gossip questions when he knows them. Never ignore a player.

> **Exact numbers (Frederick, 2026-12-12):** SinGrokBot answers every question accurately and as completely as he can for every player, exact numbers included, whenever the sources support them. Nobody is restricted, Testudo included.

# SinGrokBot office-hours keeper

A no-AI script that keeps SinGrokBot logged in, writes the session log, and wakes a Grok Bot webhook routine only when a player event needs an answer. Built 3 December 2026 from Frederick's approved design, then updated the same morning (2:57 AM PT) after his follow-up: no game-code hook, logs go to `nilgirian/Nilgiri-Grok-Bot`, and the keeper runs only during sittings.

This tree does **not** start a sitting by itself. There is no persistent watchdog, systemd unit, or cron entry.

The live working tree on the box is a clone of private repo `nilgirian/Nilgiri-Grok-Bot`. Secrets, `vendor/`, and run state stay gitignored.

## Start a sitting

```bash
/home/box/agent-data/singrokbot/keeper/run.sh --hours 3
```

The office-hours schedule routine should start that, wait about 60–90 seconds, then run `./run.sh --status` and confirm the process is alive, logged in, and in the office. After that the schedule run exits. Do not enable that cutover until the supervised first sitting is agreed. **Nilgiri Grok Bot** creates the webhook routine when Frederick asks directly.

Other commands:

```bash
./run.sh --status          # one-line health, no secrets (exit 1 if dead or error)
./run.sh --dry-parse       # regexes over published logs (no login)
./run.sh --check-outbox    # outbox unit checks (fake JSON only)
```

`--resume` exists only for a manual recovery after a human looks at a failure. The schedule must not call it to auto-restart a dead sitting. If the keeper dies mid-session it writes status, POSTs `kind=keeper_error` when it can, and stops.

## What this does not do yet (open items)

1. **Webhook URL and secret.** `config.example.toml` has placeholders. Copy it to `config.toml` or set `SINGROKBOT_WEBHOOK_URL` and `SINGROKBOT_WEBHOOK_SECRET`. The secret file path is `/home/box/agent-data/secrets-shared/singrokbot-webhook-secret.txt` (file does not exist yet). A live start refuses to run until both are set. Nilgiri Grok Bot creates the routine when Frederick asks directly; then store the URL and secret here without printing them.
2. **SSH password env/file.** Set `SINGROKBOT_SSH_PASSWORD` or the file named in the example config. The game password is still read from the same file the `sg-*` tools use, on stdin/file only, and is never logged.
3. **Log repo.** Session logs commit to private repo `nilgirian/Nilgiri-Grok-Bot`, branch `main`, path `logs/YYYY-MM-DD_HHMM-PT.md` (overridable in config or `SINGROKBOT_LOG_REPO` / `SINGROKBOT_LOG_BRANCH` / `SINGROKBOT_LOG_DIR`). If the repo or branch is missing at commit time, the log is kept locally and the failure is reported. The keeper never falls back to Neo-Nilgiri.

## Layout

- `src/singrokbot_keeper/` — Python package
- `vendor/` — pexpect / ptyprocess, installed with `pip --target` so a box reset does not need apt
- `var/` — runtime state, logs, outbox, `var/state/status.json` (not for publication)
- `testdata/` — `--dry-parse` reads published logs from this repo's `logs/` directory (a local `published-logs/` cache is gitignored)
- `ROUTINE.md` — webhook trigger and prompt; Nilgiri Grok Bot installs this when Frederick asks
- `SUPERVISED-FIRST-SITTING.md` — first sitting plan
- `DEBUG-HOOK-SPEC.dropped.md` — record of a MUD-side hook Frederick declined (3 Dec 2026)

Detection is regex on normal game output only. The keeper never sends `environment notell on`. It logs in as `SinGrokBot` only, reuses `tools/ssh_config`, and commits at most one log file, byte for byte, to the configured log repo.

## Liveness and recovery (2026-12-06)

- `who` is the link probe: the game must answer with its own `Visible players: N` footer (our own keystroke echo does not count). Two misses in a row (about 30 s) count as a dead link and trigger a reconnect, even if ssh still looks alive.
- ssh runs with `ServerAliveInterval=15 ServerAliveCountMax=3`, so a dead TCP path ends the ssh process instead of hanging forever.
- `out.log` is appended across `--resume`; the reader now starts after what is already in the file, so stale prompts are never matched.
- Both passwords are redacted from `out.log` and `ts.log` as they are written.
- Unit tests: `PYTHONPATH=keeper/src python3 -m unittest discover -s keeper/tests`.

## Unanswered wakes and rejected outbox lines (2026-12-12)

- After a webhook wake for a player message (tell, mention, gossip_question, bug, followup), the keeper waits reply_timeout_seconds (default 120, in config.toml; 0 disables) for a valid gossip, say or tell outbox line.
- If none arrives, it logs a wake_unanswered event, appends the player, channel and text to var/sessions/<id>/unanswered.md, and POSTs one kind=keeper_error (reason wake_unanswered) so the existing routine filter delivers it. No new webhook kind.
- A reply that arrives after the flag is still sent normally (identical-text dedupe still applies) and is logged as wake_answered_late. It is never sent twice.
- Malformed outbox lines (outbox_rejected) POST one keeper_error (reason outbox_rejected) per burst, at most once per 60 s.
- The published log's "Bug reports" section now also includes the lines of var/sessions/<id>/bugs.md (player and issue URL as written there).

### Reply matching (tightened 2026-12-12)

A valid reply clears only the wake(s) it answers, not every pending wake.
- Each player-message wake (and followup wake) gets a short wake_id (w1, w2, ...) that is included in the webhook payload as "wake_id".
- An outbox line may carry an optional "wake_id"; it then clears exactly that pending wake.
- Without wake_id: a tell clears pending wakes whose player equals its "to" (case-insensitive). A gossip or say line clears pending wakes whose player name appears in the text as a whole word (case-insensitive). A batched wake matches any player in its batch.
- A line that matches no pending wake clears nothing. There is no ack_all.

## Box freezes (2026-12-13)
The sandbox box can be frozen as a whole for 5-33 minutes (sand-host logs "box pause detected"). The keeper, its ssh child and the game link all stop, so the character ends up linkdead and the clock jumps. The keeper logs a stall and a box_pause event (link_alive true/false), shifts pending-wake timers by the freeze length so they are not called unanswered, probes once for 8 s and reconnects at once if the link is dead. Since 2026-12-19 a freeze no longer posts a keeper_error box_paused webhook, because the keeper recovers on its own; it is still recorded as a box_pause event in events.jsonl and under "Drops and reconnects" in the session log (a survived link is noted as "link survived"). Error webhooks are kept for real failures such as a failed login, an unrecoverable error or a failed publish. pause_alert_seconds is ignored and kept only so old config files still load. A freeze during a who probe restarts that probe's wait instead of counting a miss. The keeper cannot prevent a freeze; keep the box awake (an active agent run or open shell call) during a sitting.

## Resume phrases and Sin gossip (2026-12-13)

- `--resume` reloads this sitting's `var/sessions/<id>/phrases.json` without the phrase-history check, and the farewell reloads it again before it goes out. The sitting's own lines were added to the history at session start, so the old reload treated them as reused and swapped in the plain fallback farewell. The fallback is used only when the file is missing or invalid. Resume still never re-sends the arrival line.
- Any gossip from Sin (exactly the player `Sin`, not `SinMuseBot` or `SinGrokBot`) wakes the bot as kind `mention` on channel gossip, even when it doesn't name SinGrokBot. SinGrokBot's own gossip never triggers. Since 2026-12-19, tiny casual Sin gossip of 1-3 words that is not a question, does not name the bot and is not a command (for example "ya", "ya me too", "ok", "lol", "thanks") does not wake the bot, including as a continuation right after an earlier wake. Questions (a ? or a question start), lines naming SinGrok/SinGrokBot/bot, bug reports, commands (stop, quit, reload, encamp, check, come, ...) and lines of 4+ words ("weird.. it doesn't show") still wake. Sin's tells are never filtered.

## Phrases written before start (2026-12-19)

To save the separate session_start routine run, write this sitting's arrival and farewell lines before starting the keeper:

    cat > /home/box/agent-data/singrokbot/keeper/var/phrases-next.json <<'JSON'
    {"arrival": "...", "farewell_gossip": "...", "farewell_say": "..."}
    JSON
    /home/box/agent-data/singrokbot/keeper/run.sh --hours 3

Or keep the file anywhere and pass it: ./run.sh --hours 3 --phrases /path/to/phrases.json. farewell_say is optional (defaults to farewell_gossip). The file is valid if it is a JSON object with non-empty arrival and farewell_gossip, each line is one line of at most 220 characters, no line looks like a game command, and no line appears in var/phrase-history.txt. A valid file is copied to var/sessions/<id>/phrases.json, the lines are recorded in the phrase history, the arrival is gossiped once as usual, and no session_start wake is posted (events.jsonl gets phrases_preloaded). If the file is missing or invalid, the keeper posts the session_start wake as before (events.jsonl gets phrases_preload_rejected with the reason when a file was tried). The default var/phrases-next.json is moved aside after start (phrases-next.used-<session>.json or phrases-next.rejected-<session>.json) so a later sitting never reuses it; an explicit --phrases file is left alone. --resume ignores pre-written phrases.
