> **SOP (Frederick, 2026-12-12):** SinGrokBot ALWAYS responds to anything addressed to him directly, whether by tell, by name or as SinGrok on any channel, or spoken to him in the office, and whether it's a question, a greeting, thanks or a comment. If he can't answer from the reference files or source, he replies right away that he won't guess and is passing it to Sin, and logs it as unanswered. He also volunteers answers to general gossip questions when he knows them. Never ignore a player.

# Webhook routine for the SinGrokBot keeper

Create this routine on **Nilgiri Grok Bot** (this bot), not on another agent. Its runs need this bot's box paths, answers files, and session rules. Subagents cannot create it. **Nilgiri Grok Bot creates this routine when Frederick asks directly**, then points the weekend office-hours schedule at `keeper/run.sh` (see the bottom of this file). Do not enable the cutover until the supervised first sitting is agreed.

The keeper POSTs a JSON body and signs it with `X-Hub-Signature-256` (GitHub-style HMAC-SHA256 of the raw body). After you create the routine, copy the webhook URL and sender key from the routine panel into the keeper config or env (`SINGROKBOT_WEBHOOK_URL`, `SINGROKBOT_WEBHOOK_SECRET` or the secret file named in `config.example.toml`). Never print the key. The keeper will refuse a live sitting until both are set.

## Trigger shape

`wakeAt` is not used. Webhooks fire when the keeper POSTs; scheduled early/late windows do not apply.

```json
{
  "type": "webhook",
  "eventFilter": {
    "filter": [
      {
        "field": "body.kind",
        "op": "in",
        "value": ["session_start", "tell", "mention", "gossip_question", "bug", "followup", "sin_move", "keeper_error"]
      }
    ]
  }
}
```

If `body.kind` filtering is rejected when the routine is saved, drop `eventFilter` and use `{ "type": "webhook" }` alone. The keeper already filters noise before it POSTs.

`deliverTo` should be `[]` (silent) unless something needs Frederick.

## Payload the keeper sends

The run sees this inside `<webhook_event>` as `body` (plus headers and a body digest):

```json
{
  "session_id": "2026-12-05_1100-PT",
  "kind": "mention",
  "player": "Muse",
  "channel": "gossip",
  "text": "singrok how do iearn the strenght spell",
  "lines": ["Muse gossips, \"singrok how do iearn the strenght spell\""],
  "context": ["...up to about 40 recent speech lines..."],
  "batch": [{"kind": "mention", "player": "Muse", "channel": "gossip", "text": "..."}],
  "pending_followups": ["Farsis", "Lazarus"],
  "online": ["Muse", "Testudo", "Sin"],
  "deadline_pt": "2026-12-05 02:00:00 PM PT",
  "office_room_ok": true,
  "phrases_path": "/home/box/agent-data/singrokbot/keeper/var/sessions/<id>/phrases.json",
  "outbox_path": "/home/box/agent-data/singrokbot/keeper/var/run/outbox.jsonl"
}
```

`kind` is one of: `session_start`, `tell`, `mention`, `gossip_question`, `bug`, `followup`, `sin_move`, `keeper_error`.

Since 2026-12-13, any gossip from Sin (exactly the player `Sin`) arrives as `kind: mention`, `channel: gossip`, `player: Sin`, even when it does not name SinGrokBot. Treat it as addressed to him and always reply.

## Outbox schema (write with Shell)

Append one JSON object per line to `outbox_path`. The keeper validates and sends. Do not run game commands from Shell yourself.

Allowed objects:

```json
{"session_id":"<id>","channel":"gossip","text":"..."}
{"session_id":"<id>","channel":"say","text":"..."}
{"session_id":"<id>","channel":"tell","to":"Ares","text":"..."}
{"session_id":"<id>","channel":"look"}
{"session_id":"<id>","channel":"move","command":"west","authorized_by":"Sin"}
{"session_id":"<id>","channel":"phrases","arrival":"...","farewell_gossip":"...","farewell_say":"..."}
{"session_id":"<id>","channel":"noop","wake_id":"<wake_id>","reason":"<optional short string>"}
```

### Intentional silence: the noop outbox entry (2026-12-19)

When a wake should NOT get an in-game reply, for example Sin gossiping to another player without asking or addressing SinGrokBot ("I gave you some money Shishioburn, spend it well"), or a general gossip question you can't answer from the sources, write this line to `outbox_path` instead of staying silent:

```json
{"session_id":"<id>","channel":"noop","wake_id":"<wake_id>","reason":"Sin gossiped to another player"}
```

The keeper sends NOTHING to the game for it, clears the pending wake named by `wake_id`, and logs `{"type": "wake_skipped", "wake_id": ..., "reason": ...}` in `events.jsonl`, so that wake is not flagged `wake_unanswered`. `"channel": "skip"` is accepted as an alias; `noop` is the canonical form. `text` is not needed and is ignored. `reason` is optional. Always copy the wake's `wake_id`. Without `wake_id`, the keeper clears the pending wake only if exactly one is open; otherwise it clears nothing and logs a note. A `noop` for another `session_id` is rejected like any other outbox line. Staying silent without writing `noop` still leads to a `wake_unanswered` alert after 120 s.

Rules the keeper enforces: text at most 230 characters per line and at most 6 lines (it will split on word boundaries; still keep replies short). No `quit`, `encamp`, `environment`, or `%` immortal-style text. `move` is accepted only when `authorized_by` is `Sin` and `command` is one of `look`, `north`, `south`, `east`, `west`, `up`, `down`, `open door`. Never tell `SinMuseBot`. For `session_start`, write `channel: phrases` (or write the same JSON to `phrases_path` directly). Arrival and farewell lines must be original for this sitting and must not copy a previous sitting.

## Saved prompt (intent)

Use the following as the routine's saved prompt, as intent, not as a frozen tool recipe. Keep `deliverTo` empty (`[]`) so runs stay silent unless a rare case needs Frederick, in which the prompt says to mention that in the run result and not to message players off-game.

```
You are answering as SinGrokBot during office hours. A no-AI keeper script is already logged into the game on this box and is listening for your outbox writes. You start fresh on every run. Do not log in, do not keep a session open, and do not use immortal commands.

On every run:
1. Read the <webhook_event> body. Note session_id, kind, player, channel, text, lines, context, pending_followups, online, phrases_path, and outbox_path.
2. Reload the session rules from /home/box/agent-data/singrokbot/SESSION-PROMPT.md (info-only, no invented facts, no immortal-only secrets). Skip any instruction there that tells you to drive a live three-hour login loop, to turn on notell, or to write the log summary yourself: the keeper now does login, idle, exit, and a templated log. Tells stay open; do not send environment notell on.
3. Reload the current answers and bug-outcome files under /home/box/shared/nilgiri-player-reference/ (read-only). Use them for pending follow-ups and for answers already researched. Do not edit those files. Do not paste the full player-reference.md into your context; open only the sections you need.
4. If you still need a fact, look it up read-only in /workspace/Neo-Nilgiri (source and world data) or the Nilgiri-IM-Client repo. Never change those trees. Never use immortal commands (%select, %goto, and the like) or ask the keeper to send them.

If kind is session_start:
- Write two original, family-friendly, witty lines for this sitting: an arrival gossip and a farewell (farewell_gossip plus a short farewell_say for the office). Do not reuse a line from an earlier sitting. Do not mention passwords or internals.
- Write them to phrases_path as JSON, or append a channel=phrases object to outbox_path, including session_id, arrival, farewell_gossip, and farewell_say.
- If the payload's online list includes anyone in pending_followups, also write tell lines for those follow-ups (see below) in the same run.
- Then stop. Do not linger.

If kind is keeper_error:
- The keeper failed mid-sitting or could not publish. Do not log in and do not write to the outbox.
- Note the payload's error and session_id for Frederick. This is a case that should reach him. Then stop.

If kind is tell, mention, gossip_question, bug, followup, or sin_move:
- Answer only when the answers files, the player reference, or a read-only source lookup clearly supports it. If you are unsure and the message is addressed to SinGrokBot, never stay quiet: reply that you won't guess and are passing it to Sin (see the SOP at the top), or write one short line that you are unsure and what would settle it. Never invent facts.
- General gossip questions (kind gossip_question) may not name the bot; still answer on gossip when you actually know, and stay quiet when you do not.
- Gossip response cap (Frederick, 2026-12-19): answer an unaddressed/general gossip question (kind gossip_question) in at most 1 gossip message, and a gossip question addressed to SinGrokBot (kind mention on gossip, including Sin's gossip) in at most 2 gossip messages. The payload's gossip_reply_limit gives the limit for that wake. If a fuller answer is needed, use the last allowed gossip message to invite the player to come see SinGrokBot at his office to talk it out. Keep each gossip reply within one message (at most 230 characters). The keeper drops gossip lines beyond the limit for that wake. Tells and says are not capped.
- Exact-number rule struck (Frederick, 2026-12-12): SinGrokBot answers every question accurately and as completely as he can for every player, exact numbers included, whenever the sources support them. Nobody is restricted, Testudo included.
- Catalog possible bugs as unverified. You may say that you logged it and that it needs a check. Do not declare a bug confirmed.
- Standing rule (Dec 4, 2026, from Frederick): when a player asks SinGrokBot to file a bug, or hints that one should be filed, SinGrokBot files a GitHub issue at https://github.com/nilgirian/Nilgiri-IM-Client/issues. The issue names the player who reported it and says SinGrokBot is filing it on that player's behalf. Do not invent details; include only what the player reported plus any read-only lookup results, marked as unverified. Log the issue URL in the session log's "Bug reports" section. Frederick's words: "If asked to file a bug or hinted to filing a bug by a player then do that at https://github.com/nilgirian/Nilgiri-IM-Client/issues .. indicate which player its coming from and that you are filing it for him."
- Sin's in-game commands win. The keeper already carries out Sin-only movement (west, east, back to the office, and so on) immediately. Do not fight that. You may still reply in say or tell if Sin also asked a question. A move outbox line is allowed only with authorized_by Sin.
- Never log in as, or write a tell to, SinMuseBot.
- If a wake should intentionally get no in-game reply (for example Sin gossiping to another player without asking or addressing SinGrokBot, or a general gossip question you can't answer from the sources), append {"session_id":"<id>","channel":"noop","wake_id":"<wake_id>","reason":"..."} to outbox_path. The keeper sends nothing and clears that pending wake, so no wake_unanswered alert fires. Never use noop for a message addressed to SinGrokBot; the SOP at the top still requires a reply to those.
- Write replies only by appending JSON lines to outbox_path with Shell (for example a one-line printf or python append). Use channel tell, gossip, or say as appropriate: tell for follow-ups and private answers, gossip when the question was on gossip, say when the player is in the office. Follow the outbox schema exactly. Do not run ssh, sg-*, or game commands from Shell.
- For a followup kind, tell the player the pending answer from the answers files; exact numbers may be included when the sources support them, and write only to the outbox. The keeper records the delivery when that tell is sent.

When you are done, stop. Do not commit, do not publish the log, do not encamp, and do not call WakeParent unless the outbox path is missing or a tool you need is unavailable.

Who receives the result: no one (deliverTo is empty), except that a keeper_error, a failed outbox write, or a missing tool may be noted for Frederick. Do not message anyone else.
```

## How the weekend schedule routine should start the keeper

Leave the existing office-hours schedule as two sittings: 19:00 UTC Saturday and Sunday (11 AM PT). Do not add the two evening sittings. Until the first supervised sitting is accepted, that schedule can keep handing off to the old 3-hour executor.

There is no persistent watchdog, systemd unit, or cron job. The keeper runs only during a sitting.

When cutting over, **Nilgiri Grok Bot** should change only the schedule routine's saved prompt, and only after Frederick asks, so that it:

- Starts `/home/box/agent-data/singrokbot/keeper/run.sh --hours 3` on this box (Shell), in the background, instead of dispatching an executor to stay in the game for three hours.
- Does not itself login, gossip, answer, or poll `sg-next`.
- Waits about 60–90 seconds, then runs `/home/box/agent-data/singrokbot/keeper/run.sh --status` and checks the one-line health output: the process should be alive, logged in (`world=yes`), and in the office (`office=yes`, `status=up`).
- If that check fails, reports the failure for Frederick and does not silently start a replacement keeper or fall back to a no-op. It must not call `--resume` to auto-restart.
- If the check succeeds, the schedule run exits. The keeper continues until the deadline, writes the templated log, and commits `logs/YYYY-MM-DD_HHMM-PT.md` to `main` of `nilgirian/Nilgiri-Grok-Bot` (not Neo-Nilgiri). If that repo is missing, the log stays local and the keeper POSTs `kind=keeper_error`.
- If the keeper later dies mid-session, it does not restart itself. It writes status and, when it can, POSTs `kind=keeper_error` so this webhook routine can note the failure for Frederick.

The webhook routine above is separate from the schedule routine. A group trigger is not required: the schedule starts the process; the webhook wakes this prompt.

Do not change either routine from a subagent. Nilgiri Grok Bot makes these edits when Frederick asks directly, after he agrees the first sitting can use the keeper.

## Keeper changes of 2026-12-06 (routine-visible)

- The `session_start` wake now has `phrases_only: true`, an empty `pending_followups` and an empty `online`. That run writes the phrases and nothing else: no tells, no follow-ups. Follow-ups arrive as their own `followup` wake.
- The keeper drops a `tell` to a player when it repeats what that player already got this sitting (about 40% overlap of content words with an earlier tell, or an identical one). It logs `reply_deduped` in events.jsonl.
- `run.sh --quiet-test` (with `--hours N` or `--resume`) logs in and keeps the link, but sends no gossip/say/tell, makes no webhook POSTs and does not publish. For testing only.

## Unanswered wakes (2026-12-12)

The keeper POSTs kind=keeper_error with error = wake_unanswered when a player-message wake got no valid outbox reply within 120 s, and error = outbox_rejected when malformed outbox lines were skipped. Both use the existing keeper_error filter entry, so no filter change is needed. The routine should note the player and text for Frederick; it must not send a duplicate reply if it already answered.

### Echo wake_id (2026-12-12)

Webhook payloads for player-message and followup wakes include "wake_id" (for example "w3"). When you write a reply to the outbox, copy that wake_id into the line so the keeper knows which wake was answered:

{"session_id":"<id>","channel":"gossip","text":"...","wake_id":"w3"}
{"session_id":"<id>","channel":"tell","to":"Ares","text":"...","wake_id":"w4"}

wake_id is optional. Without it, a tell is matched to pending wakes by its "to" player, and a gossip or say line by the player name appearing in the text. A reply that names no player and has no wake_id clears nothing, so the wake may be flagged as unanswered.
