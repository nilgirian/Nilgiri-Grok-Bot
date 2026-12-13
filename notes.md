# SinGrokBot quick reference (answer from this first; open code only if needed)
Game-server checkout on my box: /workspace/Neo-Nilgiri (git pull before a session). Drivers, keeper, and session logs: /home/box/agent-data/singrokbot (clone of the private repo nilgirian/Nilgiri-Grok-Bot). Session tools: /home/box/agent-data/singrokbot/tools (box, plain Shell; logins from box IP). Box reaches the game via tools/ssh_config (45.33.58.137, pinned host key).

## Docs index (read these before grepping the source)
- docs/ARCHITECTURE.md: Architecture notes
- docs/BUILD-AND-DEPS.md: Build, dependencies, and Ant targets
- docs/COMBAT.md: Combat and `FightEvent`
- docs/ECONOMY_AUDIT.md: Economy / item duplication audit & guards
- docs/EVENTS.md: Event queue (`Eventable`)
- docs/HIT-AND-DAMAGE.md: To-hit and damage (`Mobile`)
- docs/LOGIN-AND-NETWORK.md: Login path: socket → playing
- docs/MATRIX-AND-XP.md: Combat matrix and experience
- docs/PERSISTENCE.md: Persistence and saves
- docs/RUNTIME-LIB-AND-WWW.md: Runtime `lib/` and `www/` assets
- docs/SKILLS-AND-PRACTICES.md: Skills tree and practices
- docs/SPECPROCS.md: SpecProcs (special procedures)
- docs/SPELLS.md: Spells and casting
- docs/ZONES.md: Zones and resets
- docs/world-compaction.md: Offline compaction of the world DB (`running/db/world.mv.db`)

## Skills / practice (answer already verified in code)
- `practice` lists skills; `practice <skill>` shows learnability, prerequisite tree, and the stat-based cap (Player.practice, command/Informative.java cmdPractice).
- Improving a skill needs a teacher ("You need a teacher in order to practice anything") and spends practice sessions (gained on advancement).
- Skills form a tree compiled from lib/skills.dat (docs/SKILLS-AND-PRACTICES.md); prerequisites must be practiced first; the five-stat spread decides practice costs and caps.
- Crafts: a master `teach <skill>` to an apprentice, who then uses `learn` (Informative.cmdTeach / cmdLearn).
- Player practice state is stored in the H2 players DB (Pracs / PracsDB).

## Where things live
- Commands table: src/net/nilgiri/mud/attributes/Command.java (name, handler class, minimum position). Handlers in src/net/nilgiri/mud/command/.
- Skills enum (generated): src/net/nilgiri/mud/attributes/Skills.java. Player: src/net/nilgiri/mud/data/player/Player.java. Strings: data/text/S.java.
- Live data (players DB, world DB) is on the live server, not in the repo; ask Ops Bot via Nilgiri Bot for lookups.

## Commands in the game (from Command.java)
accuse advance aid alias apply apprentice approve areas assign assist at attributes auction backstab badname balance bamf bash battlecry beep befriend bless bolt buy cast charge clad close commands communicate consider corpseget create credits curse damn date db debug deposit dismount down dowse drag drink drop east eat emote encamp enter environment envisage equipment evade examine exits expunge eyebrow fill find flee float focus follow fondle force forgive freeze gamelock gc get give glance gossip goto grab grant group guard heal help hide hilite hit hold hover hp hug identify ignore index info initiate inventory invisible kick kill kiss klick lead learn leave level light list litter load locate lock look mail mailer math matrix monitor motd mount mutter naturalize nibble north offer open order origin palm pathfinder pay peace peer pick plog point post pour practice pray prepare property purge put pwreset quaff quest qui quit rally rank read recite refresh remove rent rescue rest restore retrieve return ruffle save say sayto score script search send set shake shout show shutdown silence sip sit slay sleep sneak snoop socials south speak spells spin spy stand stare stat steal store sweep switch take tame tap taste taunt teach tell terminate time track transfer turn unclad unfriend unignore unlock up uptime use users value visible wake wall wear weather west where whisper who wield withdraw wizard wizhelp wizinvis wizlist write yell zone 

## FAQ (verified in past sessions; say these directly)
- Magic missile (SpellMagicMissile.java, SpellDB.java): cannot miss; needs a fighting victim; (1+level)/2 missiles, max 5; each 1d4+1, magic attack class; seeded cost 10 mana, no delay. (Numbers: Sin/Motorola/Russ/Mandessa only.)
- Skills/practice: see "Skills / practice" above (practice list, teacher needed, tree from lib/skills.dat, stats set caps).
- In-game SQL: immortal `db world|player|data|logs` (or `db clear`) picks a connection, prompt becomes [worldDB] etc.; then type select/show/explain, the game prefixes SELECT/SHOW/EXPLAIN and dumps via DB.dump (Informative.cmd_Select).
- MSSP: Mud Server Status Protocol. At the color prompt, `MSSP-REQUEST` logs the client (Log.mssp), dumps Main.mssp() (NAME, PLAYERS, UPTIME… built by Main.makeMSSP), disconnects. Immortals: `debug mssp`. Change it by editing Main.makeMSSP + rebuild/restart; makeUpdaters/UpdatersEvent refresh the cache. No in-game setter.
- Find object by CID: `locate item <name>` is by name only; `retrieve <item-cid>` takes a numeric CID; `approve` can take a CID; internal PlenumDB.takeItem(cid). No mortal find-by-CID. Sin wants `find <cid>` that also checks rent (flagged to Debug Bot).
- Peaceful Grove: code only says east of the city, animal-populated, a bard further east speaks of mind and land (MobileSimpleScript.java). Room/mob lists, counts, difficulty need the live world DB → ask Ops after logout.
- Ranking (Player.writeRankFile, Player.rank, Player.Rank; Informative.cmdRank; in-game `help rank`): the ranking is NOT based on level. Each ranked mortal gets a score from 0 to 10,000 in five traits, each scaled against the best ranked player in that trait (the leader gets 10,000): Explorer = rooms visited plus time played, weighted equally (time played is scaled against the longest-playing ranked mortal; rooms visited is scaled against the highest room count of any character, immortals included, so for mortals the rooms half is usually small and time played mostly decides Explorer; the sum is then rescaled so the top explorer gets 10,000); Hunter = creatures killed minus your own deaths; Killer = player kills minus player deaths (can be negative); Scholar = practice points you taught to apprentices as a master (`teach`); Trader = items you listed at auction plus 3x the auctions of yours that sold. Total = the five scores added together (max 50,000); players are ordered by total, ties broken by Scholar, then Explorer, Trader, Hunter, Killer, name. Only mortals (below immortal) with a minimum play time are ranked; the help says "at least a week's worth of playing time", but the code compares RANK_TIME with time_played stored in milliseconds, so in practice the cutoff is about 10 minutes. The list is rebuilt when the game starts and about every 8 hours (SaveEvent), not live. `rank` shows your spot with the two players above and below you (also shown at login); `rank <player>` and `rank <player> explorer|hunter|killer|scholar|trader` show that player's neighborhood on the overall or trait list; full list at http://nilgiri.net/rank/. A low-level player can rank high by being near the top in one trait, usually Explorer, and a high Explorer score mostly reflects time logged in, not how much of the world you've seen. Example: on Dec 12, 2026 Quenyarhun (level 1) was #6 with Explorer 9,722, Hunter 12, total 1,622. Pending answer: Quenyarhun asked on Dec 12 "SinGrokBot why is my ranking so high" and was told SinGrokBot would follow up.
- Wizhelp gaps: Sin wants wizhelp for db and all immortal commands, sectioned (flagged after logout).
