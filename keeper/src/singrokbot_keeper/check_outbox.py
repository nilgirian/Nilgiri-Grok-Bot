"""Offline unit checks for outbox validation. Uses fake JSON only."""

from __future__ import annotations

from .outbox import OutboxError, parse_line, split_text


CASES: list[tuple[str, str, bool, str]] = [
    ("gossip ok", '{"channel":"gossip","text":"Muse: strength is a mage spell.","session_id":"x"}', True, ""),
    ("say ok", '{"channel":"say","text":"If the mob leaves first, you are paid then."}', True, ""),
    ("tell ok", '{"channel":"tell","to":"Ares","text":"Hi Ares, follow-up on the ring."}', True, ""),
    ("tell missing target", '{"channel":"tell","text":"hello"}', False, "to"),
    ("look ok", '{"channel":"look"}', True, ""),
    ("move sin west", '{"channel":"move","command":"west","authorized_by":"Sin"}', True, ""),
    ("move not sin", '{"channel":"move","command":"west","authorized_by":"Testudo"}', False, "authorized_by"),
    ("move goto", '{"channel":"move","command":"goto 70","authorized_by":"Sin"}', False, "allowlist"),
    ("quit in text", '{"channel":"say","text":"quit"}', False, "command"),
    ("encamp in text", '{"channel":"gossip","text":"encamp now"}', False, "command"),
    ("immortal percent", '{"channel":"say","text":"%select * from player"}', False, "command"),
    ("bad channel", '{"channel":"emote","text":"waves"}', False, "allowed"),
    ("not json", "hello", False, "JSON"),
    ("phrases ok", '{"channel":"phrases","arrival":"The lamp is lit and the desk is clear.","farewell_gossip":"The lamp is down; see you next sitting.","farewell_say":"Office hours are over. Thanks!"}', True, ""),
    ("tell SinMuseBot", '{"channel":"tell","to":"SinMuseBot","text":"hi"}', False, "not allowed"),
]


def run() -> tuple[int, int, list[str]]:
    failed = []
    passed = 0
    for name, raw, should_ok, hint in CASES:
        try:
            item = parse_line(raw, session_id="x")
            ok = True
            detail = item.channel
            if should_ok:
                # Touch game_lines to ensure split/move works.
                item.game_lines()
        except OutboxError as e:
            ok = False
            detail = str(e)
        if ok != should_ok:
            failed.append(f"FAIL {name}: expected ok={should_ok}, got ok={ok} ({detail})")
        elif not should_ok and hint.lower() not in detail.lower():
            failed.append(f"FAIL {name}: error {detail!r} did not mention {hint!r}")
        else:
            passed += 1
    # split_text unit check
    parts = split_text(" ".join(["word"] * 10), limit=20, parts=6)
    if not (2 <= len(parts) <= 6) or any(len(x) > 20 for x in parts):
        failed.append(f"FAIL split_text {parts!r}")
    else:
        passed += 1
    try:
        split_text("x" * 2000, limit=230, parts=6)
        failed.append("FAIL split_text should reject overlong text")
    except OutboxError:
        passed += 1
    return passed, len(failed), failed
