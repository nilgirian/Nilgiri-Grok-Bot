# Design draft: lower-token SinGrokBot office hours

**Status:** draft for Frederick's review only. Written 3 December 2026, PT (America/Los_Angeles). Do not build, deploy, or change the routine until he approves.

**Repo (2026-12-03):** drivers and session logs now live in the private repository nilgirian/Nilgiri-Grok-Bot. New logs go to `logs/YYYY-MM-DD_HHMM-PT.md` in that repo, not `logs/singrokbot/` in Neo-Nilgiri. Path mentions below are from the original draft.

**Idea (Frederick, via Nilgiri Bot):** a small no-AI script keeps SinGrokBot logged in and writes the full session log. It wakes a Grok Bot routine over a webhook only when a player tells SinGrokBot, says its name on gossip or say, reports a bug, or a player with a pending follow-up comes online. The routine answers and goes back to sleep. The script handles arrival, farewell, encamp, quit, and the log commit to `main` under `logs/singrokbot/`.

**Docs note:** `/home/box/agent-data/managed-skills/skills/routines/reference/listeners.md` is not on the box today. Webhook shape, signing, and `eventFilter` notes below come from the current `routines` SKILL.md and the webhook implementation those tools use. Scheduled-routine wake windows (`earlyMinutes` / `lateMinutes`) do not apply to webhooks.

---


## Amendment (Frederick, 3 December 2026, 2:57 AM PT)

These decisions supersede the matching sections below. The draft is otherwise left as written that morning.

- **No MUD-side hook and no Neo-Nilgiri game-code changes** for SinGrokBot. Decision 8 is dropped. Detection is regex on normal game output only.
- **Session logs commit to the private repo `nilgirian/Nilgiri-Grok-Bot`**, branch `main`, path `logs/YYYY-MM-DD_HHMM-PT.md`, still one file, byte for byte. If that repo or branch is missing, keep the log locally and report the failure. Never fall back to Neo-Nilgiri. The live working tree is a clone of that repo.
- **No persistent watchdog**, systemd user service, or cron job. The keeper runs only during sittings. The schedule starts `run.sh --hours 3`, waits 60–90 seconds, and checks `run.sh --status`. If the keeper dies mid-session it reports `kind=keeper_error` and stops, rather than restarting forever.

## 1. Where the script runs

The box is the right place. That is already where `sg-*` logs in (pinned host in `tools/ssh_config`; password on stdin only). `/home/box/agent-data/singrokbot/` survived the mid-session box resets in November; apt packages did not.

**Box resets are a real failure mode.** On 20 Nov and 28 Nov (~12:24 PM PT) the box came back without `screen` and `expect`. Recovery needed `Acquire::EnableSrvRecords "false"` in `/etc/apt/apt.conf.d/99disable-srv`, then a signed reinstall, then a reconnect with the original deadline. 28 Nov lost about 13 minutes of game traffic.

**Recommendation:** a long-running **Python 3** keeper, not `screen`/`expect`. Vendor any extra library (pexpect or paramiko) under `/home/box/agent-data/singrokbot/` so a reset does not depend on apt. Keep the current `run/in`, `run/out.log`, and `run/ts.log` layout so `sg-logpack` redaction can stay as-is. `screen`/`expect` remain a fallback, with the apt SRV fix applied automatically only if that fallback is used.

**Survival:** persist the deadline, login time, and segment paths under `/home/box/agent-data/singrokbot/` (not `/workspace`, and not only `tools/run/`, which `sg-stop` deletes). A later decision dropped the systemd/cron watchdog: the keeper runs only during a sitting, and a mid-session death is reported rather than restarted forever. The weekend start still comes from the existing handoff or schedule routine. The keeper, not a model, does login, office check / temple route, keepalive `look` (~7 minutes), reconnect, farewell, `encamp`, menu exit, and the log commit.

---

## 2. How the script detects a trigger

Game output formats are stable enough to match with regex. They are fixed English strings in Neo-Nilgiri (`Mobile.gossip`, `Mobile.say`, `Mobile.tell`, `S.tellVic`). Color codes and the prompt prefix (`<30h 100m 97v>`) may sit in front; today's `sg-next` already allows an optional `<...>` prefix. Say, ask, and exclaim are the same command: a trailing `?` becomes "asks", `!` becomes "exclaims".

Examples, quoted only from published logs:

| Kind | Published example |
|---|---|
| Gossip (other) | `Muse gossips, "singrok how do iearn the strenght spell"` |
| Gossip (self — ignore) | `You gossip, "Muse: strength is a mage spell..."` |
| Say / ask | `Testudo asks, "SinGrokBot, did you hear my first question about the two fidos?"` |
| Tell in | `Sin tells you, "let Camelia know that bread is free at the baker"` |
| Tell out (ignore) | `You tell Ares, "Hi Ares, SinGrokBot here with follow-ups..."` |
| Servant (ignore) | `The Nilgiri Servant tells you, "The Implementors of Nilgiri would greatly appreciate your daily votes..."` |
| Who | header `Nilgirians in the Forgotten World`, rows like `[El  8] Muse the Lady Page`, footer `Visible players: 8` |
| Self login | `You login SinGrokBot into the game.` / `You reconnect SinGrokBot into the game.` |

Illustrative matchers, to be tested offline against published logs:

```text
SPEECH:  ^(?:<[^>]*>\s*)?([A-Z][\w' -]{0,40}?) (gossips|says|asks|exclaims|tells you), "(.*)"\s*$
SELF:    ^(?:<[^>]*>\s*)?You (gossip|say|ask|exclaim|tell)\b
MENTION: \b(sin[\s-]*grok(?:bot)?|singrok(?:bot)?)\b    # case-insensitive; no '?' required
LOGIN:   ^\[([A-Z][\w' -]{0,40}?) has entered the game\.\]$
```

**Name matching must not depend on a question mark.** On 29 Nov the live filter missed Camelia gossip with no `?`, including `Camelia gossips, "i also can't sell fido corpses to the morgue"` and `Camelia gossips, "how do i bury a corpse"`. Published mentions already include `singrok`, `singrokbot`, and `SinGrokBot`, with or without `?`.

**False positives to filter:** own echoes; Nilgiri Servant vote tells; the bot's own row in `who` (the name will appear); keepalive `look` and auction/vote lines; other people talking *about* the bot (`Testudo gossips, "Correction, Camelia - SinGrokBot has it right..."` — prefer a mention at the start of the line, or `singrok[,:]` / `SinGrokBot,`); Testudo's multi-line questions (four or five `says`/`asks` in a few seconds — batch them); `Something gossips, "..."` unless the text clearly addresses the bot. Never treat SinMuseBot as the login character, and do not start a wake just because SinMuseBot spoke.

**Follow-ups:** do not rely on login notices. In source, `"Name has entered the game."` goes only to mutual friends, wrapped as `[Name has entered the game.]`. None of those lines appear in the 21, 28, or 29 Nov published logs. Poll `who` every 60–90 seconds, compare visible names to the pending list in the answers files, and wake once per player per session when they first appear. Log each delivery as today.

**Bug reports:** a precise detector is hard. For v1, wake when a line that already addresses the bot also has words such as `bug`, `broken`, or `doesn't work`. Catalog every such report as **unverified**. Some junk will still wake the routine, as with "maybe this board is broken" on 29 Nov.

**Debounce and rate limits:** after the first hit, collect 20–30 seconds of further lines, then send one webhook with the batch and a short context window (about the last 30–40 speech lines). Cap wakes (for example 8 per 10 minutes) and queue extras. If a wake is already running, append to a pending file instead of starting a second run.

**Gap vs today's rules:** office hours currently also answer general open questions on gossip, even when the bot is not named. Camelia's `why can't i eat a beastly fido` had no name and would be missed by the trigger list as stated. See open questions.

---

## 3. How replies get back

A webhook wake starts a **fresh** routine run. That run almost certainly has `Shell` on the box (ordinary Grok Bot tools; webhook setup text already refers to Shell on the box). This is not a measured inventory of a live routine run, so the first supervised session should confirm it.

**Recommended path, if Shell is present:** the run writes one JSON line to an outbox the keeper already has open, for example `/home/box/agent-data/singrokbot/tools/run/outbox.jsonl`. The script polls that file (or a FIFO) every 200–300 ms, safety-checks the line, and sends it with the same `in`-file mechanism as `sg-send` / `sg-say`.

**If a run has no Shell:** do not invent a public callback or a third-party inbox. Stop and tell Frederick.

**Safety, enforced in the script, not only in the prompt:**

- Channel allowlist: `tell`, `gossip`, or `say` only, plus a **Sin-only** movement/`look` path (see §5). No other commands.
- Length cap: 230 characters per line, at most 6 lines (same as `sg-say`).
- Reject anything that looks like a command: leading `quit`, `encamp`, `environment`, `%`, or immortal-style tokens. Only the script may `encamp` and choose menu `0`, and only at deadline.
- Redact and never log the login secret. Log only approved outgoing text.

---

## 4. Webhook routine shape

Trigger: `{ "type": "webhook" }`. After save, the URL and sender key come from the routine panel. The bot never sees the key and must never print it. Keep the key in the existing secrets area on the box, same rule as the game password.

Signing: JSON body, plus `X-Hub-Signature-256`, Standard Webhooks, or `Authorization: Bearer`. The run is woken with a `<webhook_event>` block containing `headers`, `body`, optional `context`, `body_digest`, and `timestamp_ms`.

Suggested body the script POSTs:

```json
{
  "session_id": "2026-11-29_1114-PT",
  "kind": "mention",
  "player": "Muse",
  "channel": "gossip",
  "text": "singrok how do iearn the strenght spell",
  "lines": ["Muse gossips, \"singrok how do iearn the strenght spell\""],
  "context": ["...previous 30 speech lines..."],
  "pending_followups": ["Farsis", "Lazarus"],
  "online": ["Muse", "Testudo"],
  "deadline_pt": "2026-11-29 14:14:43 PT",
  "office_room_ok": true
}
```

`kind` is one of `tell`, `mention`, `bug`, `followup` (and, if Frederick wants it, `gossip_question`).

**`eventFilter` is optional.** Webhook filters can match `body`, `context`, `headers`, `bodyDigest`, `page`, and `timestampMs`. The script should already drop noise before it POSTs, so a filter is useful mainly to ignore health checks, e.g. `{ "filter": [{ "field": "body.kind", "op": "in", "value": ["tell", "mention", "bug", "followup"] }] }`. Leave it off if that path is not worth the risk.

**Prompt sketch (intent, not a frozen tool recipe):** You are SinGrokBot on duty. A keeper script is already logged in. Read the `<webhook_event>` body. On every run, reload the session rules from `/home/box/agent-data/singrokbot/SESSION-PROMPT.md` and the current answers and bug-outcome files under `/home/box/shared/nilgiri-player-reference/` — you start fresh. Answer only when those sources, or a read-only look at the Neo-Nilgiri tree, clearly support it; say briefly when unsure; never invent facts; never reveal immortal-only information. Exact numbers only to Sin, Motorola, Russ, and Mandessa, and only after this payload's `online` list confirms they are on; never to Testudo. Write replies only to the outbox, as `tell`, `gossip`, or `say`. Do not log in, do not touch SinMuseBot, do not commit, do not use immortal commands. Catalog possible bugs as unverified. If this is a follow-up delivery, tell the player and record it in a small delivery log the script will merge. Then stop. Send a short outcome to Nilgiri Bot only when a bug was filed, a question could not be answered, or the outbox write failed; otherwise no message.

Keep the saved prompt short and have the run open the files. Do not paste `player-reference.md` (~1.4 MB) into the prompt. That cold-start reread is a real per-wake cost (see §8).

---

## 5. How current rules carry over

- **Office (room 70, zone 99) and the temple route:** the script, on login and after reconnect, confirmed with `look`.
- **Witty arrival / farewell on gossip:** the script, from a small pre-written rotating list, or one optional model call at start and end — not on every wake.
- **Follow-ups and delivery logging:** the script watches `who`; the routine sends the tells and writes a delivery record.
- **Read-only answers, no invented facts, no immortal commands:** routine prompt plus the script's command filter.
- **Exact numbers** only to Sin, Motorola, Russ, and Mandessa, verified with `who`; none to Testudo.
- **Never log in as SinMuseBot:** the script login name stays hard-coded `SinGrokBot` (already in `sg-login`).
- **Bugs** are cataloged as unverified.
- **Password** on stdin only, never logged; redaction via `sg-logpack` before publish.
- **Publish** one log file, byte for byte, to `main` of `nilgirian/Nilgiri-Grok-Bot` at `logs/YYYY-MM-DD_HHMM-PT.md` (not Neo-Nilgiri). The log summary is filled from a template, with no end-of-session AI wake.
- **Sin's in-game commands win.** On 29 Nov Sin transferred SinGrokBot to Russ' House and later said `come west`. Honor Sin's movement and "go back to your office" immediately, not after a 30 s debounce if we can avoid it. Allow `look` and the office exits (`east` / `west`, and the saved temple route) only when the requester is Sin (and, if Frederick agrees, other implementors). This is not a general "run this command" path.

**`notell` conflict — needs a decision.** Today's rule is `environment notell on` after login, so ordinary players cannot tell SinGrokBot. The code only blocks non-immortals (`NOTELL && mob.immortality() == null`). That is why Sin's tells on 29 Nov got through, and why a mortal reply to Ares' follow-up tells would not have. If incoming player tells are meant to wake the bot, **`notell` must be left off** during office hours, or those tells never arrive. Options: (1) turn `notell` off and filter Servant / noise in the script; (2) keep it on, and wake on gossip/say names, follow-ups, and immortal tells only; (3) keep it on, and have the arrival gossip say "ask on gossip or come to the office."

---

## 6. What we lose

- Unprompted chatter and situational asides while idle.
- Fresh witty arrival and farewell lines, unless they are pre-written or generated once per session.
- Real-time awareness of the room, unless a line also matches a trigger. Sin moving the bot is the important exception and must stay handled.
- General gossip questions that never say the bot's name, unless Frederick adds that trigger.
- Faster replies. **Realistic latency: about 30–90 seconds** from the player's last line in the batch (20–30 s debounce, then the webhook and a cold routine start). A known answer in today's live loop can go out in a few seconds; a source lookup already takes longer and would be similar. If that feels too slow, drop debounce to ~10 s for tells and for lines that start with the name, and keep 20–30 s for gossip.

---

## 7. The 3-hour cap and the schedule

Idle time becomes nearly free (a process, keepalive `look`s, and `who` polls), so the cap can change. This draft does not decide it.

**Docs discrepancy:** `SESSION-PROMPT.md` still says four 3-hour sessions a weekend, at 07:00 and 19:00 UTC Saturday and Sunday. The cron that actually fires is only two sittings: 19:00 UTC Saturday and Sunday (11:00 AM PT). Evening sittings were dropped (relayed 21 Nov).

Options for Frederick:

- **A.** Keep two weekend-morning sittings, still 3 hours (status quo).
- **B.** Keep two sittings, but lengthen them (for example 4–6 hours, or 9 AM–5 PM PT), since idle cost is now small.
- **C.** Restore the written four-session weekend (late Friday/Saturday evenings plus the two mornings).
- **D.** A longer Saturday and Sunday window, ending on a fixed clock or after the room has been empty for a chosen time.

A usage hold should still be able to stop the keeper early, as on 21 Nov.

---

## 8. Token estimate (all figures are estimates, not measured)

No billing meter was available for these sessions. The numbers already in the published logs are themselves estimates from cycle counts. Later, leaner sessions (8 Nov onward) are the fair baseline; early-November logs estimated 3.5M–8M with much larger context and should not be used for the "after" comparison.

**Recent published estimates (combined input + output):**

| Session (PT) | Est. tokens | Est. cycles | Player-side work |
|---|---|---|---|
| 21 Nov, 11:09 (early exit ~2:00 PM) | ~1,050,000 | ~100 | 1 question (Muse, detect invis). |
| 28 Nov, 11:11–2:09 | ~900,000 | ~110 | 5 clusters (Muse steal; Muse strength/Temp; Ares follow-up; Ares triggers; Quenyarhun naturalize). Box reset + about 3–4 agent resumes. |
| 29 Nov, 11:14–2:11 | ~1,200,000 | ~150 | About 12–15 clusters (Muse follow-up; Testudo's three questions; Sin/Mandessa; several Camelia questions; board talk; a later Muse reminder). About 3 resumes. |

The current burn is structural: an executor calls `sg-next` on a few-minute loop for the whole sitting, plus a new executor after each interrupt. Quiet hours still cost a model turn every few minutes. 21 Nov had almost no conversation and still estimated about 1M tokens.

**After, with stated assumptions:** a short saved prompt; files read on demand (not the full player reference); about 15,000–25,000 tokens for a simple wake and about 40,000–80,000 when a source lookup is needed; an optional end-of-session summary wake of about 30,000–60,000; debounce packing Testudo-style multi-line questions into one wake.

| Kind of sitting | Est. wakes | Est. tokens after | vs recent estimate |
|---|---|---|---|
| Quiet (21 Nov shape: 1 lookup) | 1 + optional summary | ~80,000–140,000 | on the order of **85–90% less** |
| Typical (28 Nov: 5–6 clusters) | 5–6 + summary | ~300,000–450,000 | on the order of **50–70% less** |
| Busy (29 Nov: 12–15 clusters) | 12–15 + summary | ~650,000–950,000 | on the order of **20–50% less** |

A busy day still helps, but less, because each wake pays a cold start. The big saving is the disappearance of idle polling and of resume loops. If the saved prompt is padded, or if name matching is too loose, the saving shrinks. Replace these ranges with measured usage after one supervised sitting.

---

## 9. A MUD-side hook

**Dropped, 3 Dec 2026, 2:57 AM PT.** Frederick does not want any Neo-Nilgiri game code changed for SinGrokBot. There is no Debug hook. The keeper uses regex on normal game output only.

---

## 10. Phased rollout, risks, and open questions

**After approval only:** (1) run the detector offline against published logs (21 / 28 / 29 Nov and earlier) — no login; (2) shadow-mode during a real sitting, with today's executor still answering, and compare what the keeper would have sent; (3) one short supervised sitting with real webhook wakes; (4) cut over weekend mornings, with a manual revert to the current executor.

**Risks:** box reset mid-session; webhook secret mishandling; a routine run without Shell; 30–90 s latency; regex misses or over-wakes; two routine runs at once; Sin movement handled too slowly; weaker auto-written summaries; the usage-hold / early-exit path.

### Open questions for Frederick

1. **`notell`:** off during office hours, or keep it on and do without mortal tells?
2. **General gossip questions** that never say the bot's name — in or out?
3. **Schedule:** A, B, C, or D above? Should the prompt be corrected to "two morning sittings" even if the length stays 3 hours?
4. **Arrival / farewell lines:** a pre-written list, or one model call at start and end?
5. **End-of-session summary:** one routine wake to draft it, or a template the script fills?
6. Confirm that a webhook routine run has **Shell on the box** before building the outbox path.
7. Is a **Sin-only** movement/`look` allowlist acceptable?
8. ~~Any MUD-side hook through Debug Bot, or stay on regex?~~ **Decided: no hook, regex only.**
