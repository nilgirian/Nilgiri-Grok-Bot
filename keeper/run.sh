#!/bin/bash
# SinGrokBot keeper entrypoint. Runs only for a sitting; no persistent watchdog.
# Live sitting:  ./run.sh --hours 3
# With phrases written before start (skips the session_start wake if valid):
#                ./run.sh --hours 3 --phrases /path/to/phrases.json
#                (or write keeper/var/phrases-next.json and run ./run.sh --hours 3)
# Health line:   ./run.sh --status
# Offline only:  ./run.sh --dry-parse
#                ./run.sh --check-outbox
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$ROOT/src:$ROOT/vendor${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUNBUFFERED=1
exec python3 -m singrokbot_keeper "$@"
