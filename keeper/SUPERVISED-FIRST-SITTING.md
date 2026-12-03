# Supervised first sitting

Plan for the first use of the keeper, alongside or in place of a normal Saturday session, with Frederick or Nilgiri Bot watching. The old 3-hour executor mode stays available until this sitting is accepted.

## Proposed date

The next scheduled sitting is **Saturday, 5 December 2026, 11:00 AM PT** (19:00 UTC), three hours, deadline 2:00 PM PT. This is a proposal only. Do not change the office-hours routine or cron until Frederick or Nilgiri Bot sets the date and the go/no-go checks pass.

## Before the sitting (go / no-go)

All of the following must be true, or stay on the old executor:

- [ ] Offline checks still pass on the box: `run.sh --dry-parse` and `run.sh --check-outbox`.
- [ ] Webhook routine exists on Nilgiri Grok Bot, with the prompt and trigger in `ROUTINE.md`.
- [ ] `SINGROKBOT_WEBHOOK_URL` and the webhook secret are set on the box (file or env). A live start will refuse to run without them.
- [ ] `SINGROKBOT_SSH_PASSWORD` (or the ssh password file) is set. The game password file the `sg-*` tools use is present. Neither secret is printed in chat or in a log.
- [ ] A short outbox write can be done in a dry way (already covered by `--check-outbox`). Optional: a webhook *ping* from the box that does not log in to the MUD, only to confirm HTTP 2xx. Skip this if it would leak the secret in shell history; prefer an env-based one-off that is not recorded.
- [ ] Frederick or Nilgiri Bot is available to watch the first hour (or to be fetched if something fails).
- [ ] Rollback steps below have been read.

If any box is still mid-reset, or usage is on hold, do not start the keeper.

## How to run it

Preferred for the first sitting: **keeper in front, old mode as rollback**, not both logged in as SinGrokBot at once (the game has one character).

1. Nilgiri Bot does **not** dispatch the 3-hour executor.
2. Someone starts `/home/box/agent-data/singrokbot/keeper/run.sh --hours 3` on the box (the schedule routine can do this once it has been updated; until then, start it by hand).
3. After 60–90 seconds, run `./run.sh --status` and confirm `status=up`, `alive=yes`, `world=yes`, `office=yes`. Confirm world entry in `var/run/out.log` (do not print `ts.log` raw, and do not print login lines). Confirm an arrival gossip went out (generated line or the neutral fallback).
4. Watch the first real player event: debounce, webhook wake, outbox reply, latency.
5. At the deadline, confirm farewell, encamp, menu 0, connection closed, templated log, and a `main` commit of only `logs/YYYY-MM-DD_HHMM-PT.md` to `nilgirian/Nilgiri-Grok-Bot` (not Neo-Nilgiri). If that repo is not ready, confirm the log was kept locally and `keeper_error` was posted.

Shadow mode (regex only, no login) is already the `--dry-parse` path and can be re-run on the new published log after the sitting.

## What to measure

- **Latency:** time from the player's last line in a batch to the first in-game reply (target discussion: 30–90 seconds, including the 25 s debounce).
- **Tokens per wake:** from the routine-run usage, not guessed. Note whether `session_start` plus each player wake stay in the ranges estimated in the design draft (about 15–25k for a simple wake, 40–80k with a source lookup). Those ranges were estimates.
- **Misses:** questions the keeper did not wake on, including gossip with no name and no `?`. Compare against the published transcript.
- **False wakes:** chatter that triggered `gossip_question` or `mention` and should not have (for example a short "on norritt?").
- **Follow-ups:** whether a pending player on `who` produced one `followup` wake and a tell.
- **Sin movement:** if Sin gives a movement order, it should run immediately, not after debounce.
- **Drops:** any box reset or ssh drop should reconnect with the original deadline and not require a new 3-hour executor.
- **Publish:** one file, byte-for-byte, password absent, login exchange omitted.

Record these in the sitting notes, not by pasting raw transcripts into chat.

## Rollback to the old 3-hour executor

If the keeper cannot log in, cannot wake, sends bad output, or Frederick wants it stopped:

1. Stop the keeper process (SIGINT, or close its ssh). If it is mid-session, prefer sending the usual farewell / encamp / menu 0 if the connection is still up; otherwise a drop will leave the character linkdead or at the menu — then use the old tools only as far as needed to exit cleanly, without printing the password.
2. There is no watchdog. Do not run `--resume` to auto-restart. After the transcript has been copied into `var/sessions/<id>/`, you may clear `var/state/current.json`.
3. Nilgiri Bot (or Frederick) starts the **existing** office-hours path: the 3-hour executor using the unchanged `sg-*` tools and `SESSION-PROMPT.md`. Those files were not edited by this build.
4. If the keeper did not publish, keep the local log and, once `nilgirian/Nilgiri-Grok-Bot` exists, commit only that one redacted file there. Do not publish to Neo-Nilgiri. Finish a partial log by hand from the saved transcript (still redacted) rather than committing secrets.

The old mode is not retired on the first try.

## When the old mode is retired

After **one clean supervised sitting** and a follow-up sitting that needs no emergency rollback, Frederick can retire the 3-hour executor for weekend mornings. Until then:

- Leave the office-hours schedule routine pointing at the old handoff, or point it at `run.sh --hours 3` plus a 60–90 s `--status` check only for the agreed supervised date. Nilgiri Grok Bot makes that change when Frederick asks.
- Keep the `sg-*` tools and `SESSION-PROMPT.md` as they are.
- Do not add a systemd unit or cron watchdog. If the keeper dies mid-session, it should report `keeper_error` rather than restart forever.

A usage hold still wins: do not start the keeper, and stop it early if a hold is declared mid-session (same early-exit path as 21 Nov, with a templated log and a commit).
