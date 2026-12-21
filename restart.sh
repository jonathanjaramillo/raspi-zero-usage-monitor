#!/usr/bin/env bash
# Sync code to the Pi and restart the dashboard service. Logs: ./logs.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
"$HERE/sync.sh"
ssh pi 'sudo systemctl restart usage-monitor && systemctl is-active usage-monitor'
