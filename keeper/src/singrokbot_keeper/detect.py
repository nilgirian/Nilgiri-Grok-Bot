"""Trigger detection from game (or published-log) output lines."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

PROMPT_TS = r"(?:<[^>]*>\s*)?(?:\[\d{2}:\d{2}:\d{2}\]\s*)?"

SPEECH = re.compile(
    r"^" + PROMPT_TS + r"""
    (?P<who>[A-Z][\w' -]{0,40}?)
    \s+(?P<verb>gossips|says|asks|exclaims|whispers|tells\ you|says\ to\ you|asks\ you|whispers\ to\ you|yells|shouts)
    [^"]{0,40}?"(?P<txt>.*)"\s*$
    """,
    re.VERBOSE,
)

SELF = re.compile(
    r"^" + PROMPT_TS + r"You (gossip|say|ask|exclaim|tell|whisper|yell|shout)\b"
)

MENTION = re.compile(r"\b(?:sin[\s-]*grok(?:bot)?|singrok(?:bot)?)\b", re.I)
DIRECT_ADDRESS = re.compile(
    r"^\s*(?:hey,?\s+|hi,?\s+|ok,?\s+)?(?:sin[\s-]*grok(?:bot)?|singrok(?:bot)?)\s*[,:]",
    re.I,
)
# Name as the addressee, not a later mention of the bot in passing.
ADDRESSED = re.compile(
    r"^\s*(?:(?:hey|hi|hello|ok|okay|please|um|so|well)\s+,?\s*)*"
    r"(?:sin[\s-]*grok(?:bot)?|singrok(?:bot)?)\b",
    re.I,
)
ADDRESSED_CLAUSE = re.compile(
    r"\b(?:ask(?:ing)?|question for)\s+(?:sin[\s-]*grok(?:bot)?|singrok(?:bot)?)\b",
    re.I,
)
SERVANT = re.compile(r"^" + PROMPT_TS + r"The Nilgiri Servant\b", re.I)
NOISE = re.compile(r"\b(?:vote|auction)\b", re.I)
BUG_WORDS = re.compile(
    r"\b(?:bugs?|bugged|broken|glitch(?:es|ed)?|doesn't work|does not work|do not work|not working|this board is broken)\b",
    re.I,
)
QUESTION_MARK = re.compile(r"\?")
# Modal verbs need a subject-like word so "could write" / "would be" stay chatter.
QUESTION_START = re.compile(
    r"^\s*(?:please\s+)?"
    r"(?:why|how|what|when|where|who|whom|which|"
    r"(?:can|could|would|should|will|won't|can't)(?:\s+(?:i|you|we|he|she|it|they|anyone|anybody|someone|somebody|one|a|an|the|my|your|this|that)|\s*\?)|"
    r"is|are|do|does|did|am|may|isn't|aren't|"
    r"anyone|anybody|anything|help)\b",
    re.I,
)

# Login notices are friends-only; we still parse them if they appear.
FRIEND_LOGIN = re.compile(r"^" + PROMPT_TS + r"\[(?P<who>[A-Z][\w' -]{0,40}?) has entered the game\.\]\s*$")

SELF_NAMES = {"you", "singrokbot"}


@dataclass
class Speech:
    who: str
    verb: str
    text: str
    line: str
    self_echo: bool = False


@dataclass
class Trigger:
    kind: str  # tell, mention, gossip_question, bug, sin_move, friend_login
    player: str
    channel: str  # tell, gossip, say, other
    text: str
    line: str
    tags: list[str] = field(default_factory=list)

    def addressed(self) -> bool:
        return self.kind in {"tell", "mention", "sin_move"} or bool(
            MENTION.search(self.text) or DIRECT_ADDRESS.search(self.text)
        )


def _channel(verb: str) -> str:
    if verb in {"gossips"}:
        return "gossip"
    if verb in {"tells you"}:
        return "tell"
    if verb in {"whispers", "whispers to you"}:
        return "say"
    return "say"


def parse_speech(line: str) -> Speech | None:
    raw = line.replace("\r", "").strip()
    if not raw:
        return None
    if SELF.match(raw):
        m = re.match(
            r"^" + PROMPT_TS + r'You (?P<verb>gossip|say|ask|exclaim|tell|whisper|yell|shout)s?\b[^"]{0,40}"(?P<txt>.*)"\s*$',
            raw,
        )
        text = m.group("txt") if m else ""
        verb = m.group("verb") if m else "say"
        return Speech(who="You", verb=verb, text=text, line=raw, self_echo=True)
    if SERVANT.match(raw):
        return None
    m = SPEECH.match(raw)
    if not m:
        return None
    who = m.group("who").strip()
    if who.lower() in SELF_NAMES:
        return Speech(who=who, verb=m.group("verb"), text=m.group("txt"), line=raw, self_echo=True)
    if NOISE.search(raw) and who.lower() in {"auction", "vote"}:
        return None
    return Speech(who=who, verb=m.group("verb"), text=m.group("txt"), line=raw, self_echo=False)


def is_gossip_question(text: str) -> bool:
    t = text.strip()
    if not t:
        return False
    if QUESTION_START.search(t):
        return True
    if QUESTION_MARK.search(t):
        # A bare "?" on a two-word remark ("on norritt?") is usually chatter, not a question for the office.
        words = re.findall(r"[A-Za-z']+", t)
        return len(words) >= 3
    return False


# Sin gossip chatter filter (Frederick, 2026-12-19): tiny casual reactions from Sin on gossip
# ("ya", "ya me too", "ok", "lol", "thanks") no longer wake the bot. Questions, lines that name
# the bot, commands/instructions and substantive lines (4+ words) still wake.
SIN_CHATTER_MAX_WORDS = 3
SIN_COMMAND_VERBS = frozenset({
    "stop", "quit", "reload", "encamp", "restart", "check", "tell", "say", "gossip", "look",
    "follow", "stay", "leave", "come", "go", "walk", "move", "head", "return", "wait", "answer",
    "reply", "respond", "help", "please", "north", "south", "east", "west", "up", "down",
    "open", "close", "log", "note", "report", "file", "read", "explain", "show", "list",
    "remember", "ignore", "continue", "resume", "pause", "start", "end", "finish", "send",
    "post", "announce", "ask", "tell",
})
BOT_WORD = re.compile(r"\bbots?\b", re.I)


def _words(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9']+", text)


def is_sin_gossip_chatter(text: str) -> bool:
    """True if Sin's gossip line is a tiny casual reaction that should not wake the bot.

    Never chatter: a question (contains '?', or starts like a question), a line that names or
    addresses the bot (SinGrok, SinGrokBot, bot), a bug report, a command/instruction (starts
    with a command verb), or a substantive line of 4+ words.
    """
    t = (text or "").strip()
    if not t:
        return True
    if "?" in t or QUESTION_START.search(t):
        return False
    if MENTION.search(t) or BOT_WORD.search(t) or ADDRESSED.search(t) or DIRECT_ADDRESS.search(t):
        return False
    if BUG_WORDS.search(t):
        return False
    words = _words(t)
    if not words:
        return True
    if words[0].lower() in SIN_COMMAND_VERBS or (len(words) > 1 and words[0].lower() == "please"
                                                  and words[1].lower() in SIN_COMMAND_VERBS):
        return False
    return len(words) <= SIN_CHATTER_MAX_WORDS


def classify_line(line: str, *, sin_names: set[str] | None = None) -> Trigger | None:
    """Return a trigger if this line should wake (or be handled as Sin movement)."""
    sin_names = {n.lower() for n in (sin_names or {"sin"})}
    raw = line.replace("\r", "").strip()
    if not raw:
        return None
    fl = FRIEND_LOGIN.match(raw)
    if fl:
        return Trigger(
            kind="friend_login",
            player=fl.group("who"),
            channel="other",
            text=raw,
            line=raw,
        )
    sp = parse_speech(raw)
    if sp is None or sp.self_echo:
        return None
    channel = _channel(sp.verb)
    tags: list[str] = []
    # Any mention of the bot's name, anywhere in the line, counts as addressed
    # ("thanks SinGrokBot", "what do you think, SinGrok?"). Frederick, 2026-12-12.
    mentioned = bool(
        MENTION.search(sp.text)
        or ADDRESSED.search(sp.text)
        or DIRECT_ADDRESS.search(sp.text)
        or ADDRESSED_CLAUSE.search(sp.text)
    )
    bug = bool(BUG_WORDS.search(sp.text))
    if bug:
        tags.append("bug")

    from .sin_move import is_sin_movement

    if sp.who.lower() in sin_names and is_sin_movement(sp.text):
        return Trigger(kind="sin_move", player=sp.who, channel=channel, text=sp.text, line=raw, tags=tags)

    if channel == "tell":
        kind = "bug" if bug else "tell"
        return Trigger(kind=kind, player=sp.who, channel="tell", text=sp.text, line=raw, tags=tags)

    # Any gossip from Sin (exactly "Sin") counts as addressed to SinGrokBot, even without
    # his name (Frederick, 2026-12-13). SinMuseBot and SinGrokBot do not match.
    sin_gossip = channel == "gossip" and sp.who.strip().lower() == "sin"

    if sin_gossip and not mentioned and not bug and is_sin_gossip_chatter(sp.text):
        # Tiny casual reaction from Sin ("ya", "ok", "lol"): no wake (Frederick, 2026-12-19).
        return None

    if mentioned or sin_gossip:
        kind = "bug" if bug else "mention"
        if sin_gossip and not mentioned:
            tags.append("sin_gossip")
        return Trigger(kind=kind, player=sp.who, channel=channel, text=sp.text, line=raw, tags=tags)

    # Mentions *about* the bot later in someone else's sentence still match MENTION.
    # Those are handled above. Passing remarks without the name do not mention.

    if channel == "gossip" and is_gossip_question(sp.text):
        kind = "bug" if bug else "gossip_question"
        return Trigger(kind=kind, player=sp.who, channel="gossip", text=sp.text, line=raw, tags=tags)

    # A question spoken in the room (say/ask/exclaim) without the name still wakes the bot:
    # treat it as a mention so it always gets a reply. Frederick, 2026-12-12.
    if channel == "say" and is_gossip_question(sp.text):
        kind = "bug" if bug else "mention"
        return Trigger(kind=kind, player=sp.who, channel=channel, text=sp.text, line=raw, tags=tags)

    if bug and channel in {"gossip", "say"} and mentioned:
        return Trigger(kind="bug", player=sp.who, channel=channel, text=sp.text, line=raw, tags=tags)

    return None


def classify_lines(lines: list[str], *, sin_names: set[str] | None = None) -> list[Trigger]:
    out: list[Trigger] = []
    for line in lines:
        t = classify_line(line, sin_names=sin_names)
        if t:
            out.append(t)
    return out


def continuation(line: str, recent_until: dict[str, float], now: float) -> Trigger | None:
    """If we recently woke on this player, treat their next speech as a follow-through."""
    sp = parse_speech(line)
    if sp is None or sp.self_echo:
        return None
    until = recent_until.get(sp.who.lower())
    if until is None or now > until:
        return None
    channel = _channel(sp.verb)
    # A tiny casual reaction from Sin on gossip does not wake, even right after an earlier wake.
    if channel == "gossip" and sp.who.strip().lower() == "sin" and is_sin_gossip_chatter(sp.text):
        return None
    kind = "tell" if channel == "tell" else ("gossip_question" if channel == "gossip" else "mention")
    tags = ["continuation"]
    if BUG_WORDS.search(sp.text):
        tags.append("bug")
        kind = "bug"
    return Trigger(kind=kind, player=sp.who, channel=channel, text=sp.text, line=line.strip(), tags=tags)
