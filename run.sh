#!/usr/bin/env bash
# Sync, then run a script on the Pi (in ~/dev/venv) with a TTY so Ctrl-C reaches Python.
#   ./run.sh [script.py] [args...]     (default: dashboard.py)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
"$HERE/sync.sh"
SCRIPT="${1:-dashboard.py}"; shift || true
# Only one process can own the panel: stop the service (./restart.sh brings it back).
ssh pi 'sudo systemctl stop usage-monitor 2>/dev/null' || true
# Also kill stray manual runs. Separate ssh call: pkill -f would match
# its own command line if the launch command were in the same one.
ssh pi 'P="[v]env/bin/python -u|[p]ython3 -u demo"; pkill -f "$P"; for i in $(seq 15); do pgrep -f "$P" >/dev/null || break; sleep 1; done' || true
ssh -t pi "cd ~/dev/usage_monitor && exec ~/dev/venv/bin/python -u $SCRIPT $*"
