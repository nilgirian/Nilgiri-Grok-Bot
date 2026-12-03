Frederick dropped this on Dec 3, 2026, 2:57 AM PT: no Debug hook, and no Neo-Nilgiri game code changes for SinGrokBot. The keeper uses regex on normal game output only.

The original spec below is kept only as a record of what was considered and then rejected.

---

# MUD-side hook for SinGrokBot (spec only)

For Nilgiri Debug Bot (`ca472bdd-89f2-43a6-9c99-4f6b4bee88ff`). This is a specification, not an implementation. Implement it as a **PR to `main` of nilgirian/Neo-Nilgiri that Frederick merges**. Deploying it needs Frederick's authorized restart. The keeper already works on regex against ordinary game output and must keep doing so if this hook is absent.

Checked against the box checkout of Neo-Nilgiri (read-only) on 3 December 2026. The formats below are the current Java strings; do not change those player-visible lines unless the PR says so.

## Purpose

Give SinGrokBot a structured, parseable event stream for the same things the keeper already detects from prose: tells, room say/ask/exclaim, gossip, logins of interest, and `who` changes. The hook is **targeted only at the SinGrokBot character**. No other player should see it. It is read-only from the game's point of view: it emits information already visible to SinGrokBot in normal play, and it must not include immortal-only data.

## Why a hook still helps

Regex on English output works (see `detect.py` and `run.sh --dry-parse`). A hook would still be better at:

- Skipping prompt prefixes (`<30h 100m 97v>`) and leftover color codes.
- Delivering a login event for every relevant player, not only mutual friends. Today `Player.entry` (`src/net/nilgiri/mud/data/player/Player.java`, around the `has entered the game.` + `notifyFriends` path) sends `[Name has entered the game.]` only to mutual friends, so the keeper polls `who` instead.
- Marking a line as addressed to SinGrokBot without guessing from the name spelling (`singrok`, `SinGrokBot`, etc.).
- Distinguishing a player tell from `The Nilgiri Servant tells you, "..."` (`Player.java` vote notice; `S.tellVic` in `src/net/nilgiri/mud/data/text/S.java`).

None of that is required to ship the keeper.

## Suggested format

A single extra line written only to SinGrokBot's descriptor, easy to ignore in the published transcript and easy to match:

```text
[SGB_EVENT] {"v":1,"kind":"tell","player":"Muse","channel":"tell","text":"...","ts_ms":...}
```

Prefix `\[SGB_EVENT\]` (exactly those characters) so the keeper can prefer it, and so it is obvious in a log if it ever leaks. `kind` is one of: `tell`, `say`, `gossip`, `login`, `logout`, `who`. For `who`, `text` may be omitted and `online` is a list of visible names as `cmdWho` would show a mortal SinGrokBot (`Informative.cmdWho` / `showWho` in `src/net/nilgiri/mud/command/Informative.java`).

Emit from, or immediately after, the existing send paths — do not invent a second gossip implementation:

| Event | Source to hook | Player-visible string today |
|---|---|---|
| Gossip | `Mobile.gossip` in `src/net/nilgiri/mud/Mobile.java` (`" gossips, \""`) | `Name gossips, "..."` / `You gossip, "..."` |
| Say / ask / exclaim | `Mobile.say` in `Mobile.java` (verb chosen from trailing `?` / `!`) | `Name says, "..."` / `asks` / `exclaims` |
| Tell | `Mobile.tell` + `S.tellVic` (`"$n tells you, \"%s\""`); skip the tell if it was blocked by NOTELL | `Name tells you, "..."` |
| Login / logout | `Player.entry` / leave paths that call `notifyFriends` | `[Name has entered the game.]` (friends only, today) |
| Who | optional: emit after `Informative.cmdWho` when the viewer is SinGrokBot | `Visible players: N` and `[El  8] Muse the Lady Page` |

Do not emit the hook for SinGrokBot's own echoes (`You gossip`, `You tell`, `You say`).

## Security limits (required)

- **Gated to the SinGrokBot character** by exact character name (or a flag/id Frederick sets). No other mortal or immortal should receive `[SGB_EVENT]` lines in ordinary play. If an immortal snoops SinGrokBot, the hook may appear in the snoop as it would on SinGrokBot's own screen; do not add extra immortal information.
- **Read-only.** The hook must not grant commands, rooms, or data SinGrokBot cannot already see. No vnums, no database dumps, no wizinvis names, no snoop lists, no immortal channel text, no `stat` output, no unpublished quest or reset internals.
- **`who` / `login` visibility must match a mortal `who`.** `cmdWho` already hides some names (`canKnow`, `nolink`, unknown-player counts). The hook must not list a player SinGrokBot would not see on `who`.
- **NOTELL.** Today `Communication.cmdTell` (`src/net/nilgiri/mud/command/Communication.java`) blocks a tell when the target has `DescriptorEnvironment.NOTELL` set and the sender is not immortal (`immortality() == null`). Frederick decided not to turn NOTELL on for office hours, so mortal tells should reach both the normal tell line and the hook. If NOTELL is later turned on, the hook must not leak a mortal tell that the code blocked. Immortal tells may still appear, as they do now.
- **No secrets.** Never include passwords, hashes, connection addresses, or descriptor internals.
- **Fail closed.** If the viewer is not SinGrokBot, emit nothing.

## How the keeper will use it

`detect.py` will, later, prefer a line matching `^\[SGB_EVENT\]\s*(\{.*\})\s*$` and map `kind` onto the existing wake types (`tell`, `mention` / `say`, `gossip_question` or `gossip`, `followup` via `login` + the pending list, `who` for the follow-up poll). Until the hook is deployed, or if no such line appears, the keeper keeps using the regexes against ordinary output. Polling `who` every 60–90 seconds stays in place until `login` events from this hook are confirmed to be complete for visible players.

## Out of scope

- A JSON TCP port or a second network service. A line on the existing SSH session is enough.
- Changing player-visible English.
- Any work on the game password, the `nilgiri@` account, or production restarts without Frederick.

## Acceptance

A PR that adds the emitter behind a clearly named gate, with tests that (1) a non-SinGrokBot player never sees `[SGB_EVENT]`, (2) hook payloads contain only fields listed above, and (3) a blocked mortal tell under NOTELL does not emit a tell event. After merge, wait for Frederick's authorized restart before expecting it in production.
