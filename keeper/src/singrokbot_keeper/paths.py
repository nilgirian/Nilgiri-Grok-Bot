"""Fixed paths on the box. None of these are secrets."""

from pathlib import Path

KEEPER_ROOT = Path("/home/box/agent-data/singrokbot/keeper")
SRC_ROOT = KEEPER_ROOT / "src"
VENDOR = KEEPER_ROOT / "vendor"
VAR = KEEPER_ROOT / "var"
STATE_DIR = VAR / "state"
RUN_DIR = VAR / "run"
SESSIONS_DIR = VAR / "sessions"
PHRASE_HISTORY = VAR / "phrase-history.txt"
DELIVERIES = VAR / "deliveries.jsonl"
CONFIG_PATH = KEEPER_ROOT / "config.toml"
CONFIG_EXAMPLE = KEEPER_ROOT / "config.example.toml"

TOOLS = Path("/home/box/agent-data/singrokbot/tools")
SSH_CONFIG = TOOLS / "ssh_config"
KNOWN_HOSTS = TOOLS / "known_hosts"

SECRETS_DIR = Path("/home/box/agent-data/secrets-shared")
GAME_PASSWORD_FILE = SECRETS_DIR / "singrokbot-login.txt"

ANSWERS_DIR = Path("/home/box/shared/nilgiri-player-reference")
SESSION_PROMPT = Path("/home/box/agent-data/singrokbot/SESSION-PROMPT.md")

PUBLISHED_LOG_CACHE = Path("/home/box/agent-data/singrokbot/logs")
# Optional local cache; not required once logs/ is in this working tree.
REPO_PUBLISHED_LOGS = Path("/home/box/agent-data/singrokbot/logs")
LOCAL_PUBLISHED_LOGS = Path("/home/box/agent-data/singrokbot/logs")

# Publish target. Never fall back to Neo-Nilgiri.
DEFAULT_LOG_REPO = "nilgirian/Nilgiri-Grok-Bot"
DEFAULT_LOG_BRANCH = "main"
DEFAULT_LOG_DIR = "logs"
# Back-compat aliases used only as defaults if config is missing.
REPO = DEFAULT_LOG_REPO
LOG_REPO_DIR = DEFAULT_LOG_DIR

LOGIN_NAME = "SinGrokBot"
SSH_HOST = "player@nilgiri.net"
