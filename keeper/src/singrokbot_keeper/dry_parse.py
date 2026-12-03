"""Run trigger regexes over published session logs. Never opens raw ts.log."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .detect import classify_line, continuation, parse_speech
from .paths import PUBLISHED_LOG_CACHE, REPO_PUBLISHED_LOGS

FENCE = re.compile(r"^```(?:text)?\s*$")


def transcript_lines(text: str) -> list[str]:
    """Yield only fenced transcript lines, skipping the redacted login notice."""
    lines = text.splitlines()
    out: list[str] = []
    in_fence = False
    for line in lines:
        if FENCE.match(line.strip()):
            in_fence = not in_fence
            continue
        if not in_fence:
            continue
        if "LOGIN EXCHANGE REDACTED" in line or "PASSWORD" in line.upper() and "REDACTED" in line.upper():
            continue
        out.append(line)
    return out


def iter_log_files(dirs: list[Path]) -> list[Path]:
    seen: set[str] = set()
    files: list[Path] = []
    def add(p: Path) -> None:
        if p.name.lower() == "readme.md" or p.suffix.lower() != ".md":
            return
        if p.name in seen:
            return
        seen.add(p.name)
        files.append(p)
    for d in dirs:
        if d.is_file():
            add(d)
        elif d.is_dir():
            for p in sorted(d.glob("*.md")):
                add(p)
    return files


def default_dirs() -> list[Path]:
    return [PUBLISHED_LOG_CACHE, REPO_PUBLISHED_LOGS]


def run(dirs: list[Path] | None = None) -> dict:
    files = iter_log_files(dirs or default_dirs())
    kinds: Counter[str] = Counter()
    by_file: list[dict] = []
    samples: dict[str, list[str]] = {}
    speech = 0
    self_echo = 0
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = transcript_lines(text)
        file_kinds: Counter[str] = Counter()
        file_hits = []
        import re as _re
        ts_re = _re.compile(r"\[(\d{2}):(\d{2}):(\d{2})\]")
        now = 0
        recent_until: dict[str, float] = {}
        sticky = 480.0
        for line in lines:
            mts = ts_re.search(line)
            if mts:
                now = int(mts.group(1)) * 3600 + int(mts.group(2)) * 60 + int(mts.group(3))
            sp = parse_speech(line)
            if sp:
                speech += 1
                if sp.self_echo:
                    self_echo += 1
            t = classify_line(line) or continuation(line, recent_until, float(now))
            if not t:
                continue
            if t.kind in {"tell", "mention", "bug", "sin_move"} or t.addressed():
                recent_until[t.player.lower()] = float(now) + sticky
            kind_key = t.kind + ("+cont" if "continuation" in t.tags else "")
            kinds[kind_key] += 1
            file_kinds[kind_key] += 1
            file_hits.append(t)
            bucket = samples.setdefault(kind_key, [])
            if len(bucket) < 8:
                bucket.append(f"{path.name}: {t.player}: {t.text[:140]}")
        by_file.append({"file": path.name, "counts": dict(file_kinds), "hits": len(file_hits)})
    return {
        "files": len(files),
        "filenames": [p.name for p in files],
        "speech_lines": speech,
        "self_echo_lines": self_echo,
        "kinds": dict(kinds),
        "total_wakes": sum(kinds.values()),
        "by_file": by_file,
        "samples": samples,
    }


def format_report(result: dict) -> str:
    lines = [
        f"Published logs parsed: {result['files']}",
        f"Speech lines (including self-echo): {result['speech_lines']}",
        f"Self-echo lines ignored: {result['self_echo_lines']}",
        f"Trigger hits: {result['total_wakes']}",
        "By kind:",
    ]
    for k, n in sorted(result["kinds"].items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"  {k}: {n}")
    lines.append("Samples (up to 8 per kind):")
    for kind, samples in sorted(result["samples"].items()):
        lines.append(f"  [{kind}]")
        for s in samples:
            lines.append(f"    - {s}")
    # Highlight later sittings used in the design draft.
    lines.append("Per-file hits for recent sittings:")
    for row in result["by_file"]:
        if row["file"].startswith(("2026-11-21", "2026-11-28", "2026-11-29", "2026-11-20")):
            lines.append(f"  {row['file']}: {row['counts']} (total {row['hits']})")
    return "\n".join(lines)
