"""Commit exactly one published log file, then verify byte for byte.

The default target is nilgirian/Nilgiri-Grok-Bot. If that repo or branch is
missing, the local log is kept and this raises; it never falls back to
Neo-Nilgiri.
"""

from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

from .paths import DEFAULT_LOG_BRANCH, DEFAULT_LOG_DIR, DEFAULT_LOG_REPO


class PublishError(RuntimeError):
    pass


def _api(args: list[str], stdin: bytes | None = None) -> subprocess.CompletedProcess:
    # Request bodies go on stdin (--input -), never on argv: a large base64 log on the
    # command line failed with OSError [Errno 7] "Argument list too long" (2026-12-12).
    return subprocess.run(["gh", "api", *args], check=False, capture_output=True, input=stdin)


def repo_available(repo: str) -> tuple[bool, str]:
    """Read-only existence check. Returns (ok, note). Never prints secrets."""
    r = _api([f"repos/{repo}"])
    if r.returncode == 0:
        try:
            info = json.loads(r.stdout.decode())
            private = "private" if info.get("private") else "public"
            return True, f"{repo} exists ({private}, default_branch={info.get('default_branch') or '?'})"
        except json.JSONDecodeError:
            return True, f"{repo} exists"
    err = r.stderr.decode("utf-8", "replace")
    if "404" in err or b'"status":"404"' in r.stdout or b'"Not Found"' in r.stdout:
        return False, f"{repo} was not found (HTTP 404)"
    return False, f"{repo} is not readable (gh api exit {r.returncode})"


def branch_available(repo: str, branch: str) -> tuple[bool, str]:
    r = _api([f"repos/{repo}/branches/{branch}"])
    if r.returncode == 0:
        return True, f"branch {branch} exists"
    return False, f"branch {branch} is missing on {repo}"


def existing_sha(repo: str, directory: str, filename: str, branch: str) -> str | None:
    r = _api([f"repos/{repo}/contents/{directory}/{filename}?ref={branch}"])
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout.decode()).get("sha")
    except json.JSONDecodeError:
        return None


def publish(
    log_path: Path,
    filename: str,
    message: str,
    *,
    repo: str = DEFAULT_LOG_REPO,
    branch: str = DEFAULT_LOG_BRANCH,
    directory: str = DEFAULT_LOG_DIR,
) -> str:
    ok, note = repo_available(repo)
    if not ok:
        raise PublishError(f"{note}; log kept locally; not falling back to another repo")
    ok, note = branch_available(repo, branch)
    if not ok:
        raise PublishError(f"{note}; log kept locally; not falling back to another repo or branch")
    body = log_path.read_bytes()
    content = base64.b64encode(body).decode("ascii")
    payload: dict = {"message": message, "content": content, "branch": branch}
    sha = existing_sha(repo, directory, filename, branch)
    if sha:
        payload["sha"] = sha
    r = _api(
        ["-X", "PUT", f"repos/{repo}/contents/{directory}/{filename}", "--input", "-"],
        stdin=json.dumps(payload).encode("utf-8"),
    )
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace")
        raise PublishError(f"gh api PUT failed (exit {r.returncode}): {err[:500]}")
    try:
        info = json.loads(r.stdout.decode())
    except json.JSONDecodeError as e:
        raise PublishError("gh api PUT returned non-JSON") from e
    commit = (info.get("commit") or {}).get("sha") or "unknown"
    got = _api([f"repos/{repo}/contents/{directory}/{filename}?ref={branch}"])
    if got.returncode != 0:
        raise PublishError("published, but could not re-fetch the file to verify")
    obj = json.loads(got.stdout.decode())
    remote = base64.b64decode(obj["content"])
    if remote != body:
        raise PublishError("verification failed: remote bytes differ from the local log")
    return commit


def url_for(
    filename: str,
    *,
    repo: str = DEFAULT_LOG_REPO,
    branch: str = DEFAULT_LOG_BRANCH,
    directory: str = DEFAULT_LOG_DIR,
) -> str:
    if branch == "main":
        return f"https://github.com/{repo}/blob/main/{directory}/{filename}"
    return f"https://github.com/{repo}/blob/{branch}/{directory}/{filename}"
