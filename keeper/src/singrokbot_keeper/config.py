"""Load keeper config. Secrets are paths or env names, never printed."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import paths


@dataclass
class Config:
    webhook_url: str = ""
    webhook_secret_file: str = str(paths.SECRETS_DIR / "singrokbot-webhook-secret.txt")
    webhook_secret_env: str = "SINGROKBOT_WEBHOOK_SECRET"
    ssh_password_file: str = str(paths.SECRETS_DIR / "singrokbot-ssh-password.txt")
    ssh_password_env: str = "SINGROKBOT_SSH_PASSWORD"
    game_password_file: str = str(paths.GAME_PASSWORD_FILE)
    hours: float = 3.0
    debounce_seconds: float = 25.0
    sin_debounce_seconds: float = 0.0
    who_poll_seconds: float = 75.0
    keepalive_seconds: float = 420.0
    max_wakes_per_10_min: int = 8
    phrases_wait_seconds: float = 120.0
    # A webhook wake for a player message with no valid outbox reply within this many
    # seconds is flagged (wake_unanswered + one keeper_error POST). 0 disables.
    reply_timeout_seconds: float = 120.0
    # The sandbox box is sometimes frozen (paused) as a whole, so the keeper, ssh and the
    # game link all stop. Since 2026-12-19 a pause no longer posts a keeper_error 'box_paused'
    # webhook (it is recoverable); this setting is kept only so old config files still load.
    pause_alert_seconds: float = 120.0
    outbox_poll_seconds: float = 0.25
    dry_parse_dir: str = str(paths.PUBLISHED_LOG_CACHE)
    require_webhook_for_live: bool = True
    # Test-only: no webhook POSTs, no gossip/say, no publish. Set by --quiet-test.
    quiet_test: bool = False
    log_repo: str = paths.DEFAULT_LOG_REPO
    log_branch: str = paths.DEFAULT_LOG_BRANCH
    log_dir: str = paths.DEFAULT_LOG_DIR

    @property
    def webhook_url_resolved(self) -> str:
        return (os.environ.get("SINGROKBOT_WEBHOOK_URL") or self.webhook_url or "").strip()

    def webhook_configured(self) -> bool:
        return bool(self.webhook_url_resolved) and self._secret_available()

    def _secret_available(self) -> bool:
        if os.environ.get(self.webhook_secret_env):
            return True
        p = Path(self.webhook_secret_file)
        return p.is_file() and p.stat().st_size > 0

    def webhook_secret(self) -> str | None:
        """Return the secret, or None. Caller must not log or print the value."""
        env = os.environ.get(self.webhook_secret_env)
        if env:
            return env
        p = Path(self.webhook_secret_file)
        if p.is_file():
            return p.read_text(encoding="utf-8").strip("\n")
        return None

    def ssh_password(self) -> str | None:
        env = os.environ.get(self.ssh_password_env)
        if env:
            return env
        p = Path(self.ssh_password_file)
        if p.is_file():
            return p.read_text(encoding="utf-8").strip("\n")
        return None


    def log_repo_resolved(self) -> str:
        return (os.environ.get("SINGROKBOT_LOG_REPO") or self.log_repo or paths.DEFAULT_LOG_REPO).strip()

    def log_branch_resolved(self) -> str:
        return (os.environ.get("SINGROKBOT_LOG_BRANCH") or self.log_branch or paths.DEFAULT_LOG_BRANCH).strip()

    def log_dir_resolved(self) -> str:
        return (os.environ.get("SINGROKBOT_LOG_DIR") or self.log_dir or paths.DEFAULT_LOG_DIR).strip().strip("/")


def load(path: Path | None = None) -> Config:
    path = path or paths.CONFIG_PATH
    data: dict = {}
    if path.is_file():
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    known = {f.name for f in Config.__dataclass_fields__.values()}  # type: ignore[attr-defined]
    return Config(**{k: v for k, v in data.items() if k in known})
