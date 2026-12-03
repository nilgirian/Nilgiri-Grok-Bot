"""HMAC-signed webhook POST. Never logs the secret or the full Authorization value."""

from __future__ import annotations

import hashlib
import hmac
import json
import urllib.error
import urllib.request
from typing import Any

from .config import Config


def sign_github(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def post_event(cfg: Config, payload: dict[str, Any], timeout: float = 20.0) -> tuple[bool, str]:
    """POST JSON to the routine webhook. Returns (ok, status_note). Never includes the secret."""
    url = cfg.webhook_url_resolved
    if not url:
        return False, "webhook url is not configured"
    secret = cfg.webhook_secret()
    if not secret:
        return False, "webhook secret is not configured"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    signature = sign_github(secret, body)
    # Drop the secret from this frame as soon as the signature exists.
    del secret
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "SinGrokBot-keeper/0.1",
            "X-Hub-Signature-256": signature,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return True, f"http {resp.status}"
    except urllib.error.HTTPError as e:
        return False, f"http {e.code}"
    except urllib.error.URLError as e:
        return False, f"url error: {type(e.reason).__name__ if e.reason else 'URLError'}"
    except TimeoutError:
        return False, "timeout"
