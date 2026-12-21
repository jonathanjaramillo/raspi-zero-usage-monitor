#!/usr/bin/env bash
# Push local code to the Pi (one-way, local is source of truth).
#   ./sync.sh          sync once
#   ./sync.sh --watch  re-sync whenever a file changes (needs fswatch)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REMOTE="pi:dev/usage_monitor/"

sync_once() {
  rsync -az --delete \
    --exclude '.git/' --exclude '__pycache__/' --exclude '*.pyc' --exclude '.DS_Store' \
    --exclude '*.icloud' --exclude 'preview*.png' --exclude 'mac/' \
    "$HERE/" "$REMOTE"
  echo "synced -> $REMOTE ($(date +%H:%M:%S))"
}

sync_once
if [[ "${1:-}" == "--watch" ]]; then
  command -v fswatch >/dev/null || { echo "install fswatch: brew install fswatch"; exit 1; }
  fswatch -o -l 0.5 --exclude '/\.git/' --exclude '__pycache__' --exclude '\.pyc$' "$HERE" | while read -r _; do sync_once; done
fi
