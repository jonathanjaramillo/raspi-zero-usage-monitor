#!/usr/bin/env bash
# One-time, on the Pi:  sudo ~/dev/usage_monitor/deploy/install_service.sh
# Installs the systemd unit and lets rpi start/stop/restart it without a password.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"

pkill -f "[v]env/bin/python -u" || true   # stop any manual run; only one process can own the panel
for i in $(seq 15); do pgrep -f "[v]env/bin/python -u" >/dev/null || break; sleep 1; done

install -m 644 "$HERE/usage-monitor.service" /etc/systemd/system/usage-monitor.service

RULE=/etc/sudoers.d/usage-monitor
TMP=$(mktemp)
cat > "$TMP" <<'RULES'
rpi ALL=(root) NOPASSWD: /usr/bin/systemctl start usage-monitor, /usr/bin/systemctl stop usage-monitor, /usr/bin/systemctl restart usage-monitor
RULES
visudo -cf "$TMP" >/dev/null && install -m 440 "$TMP" "$RULE"
rm -f "$TMP"

systemctl daemon-reload
systemctl enable --now usage-monitor
sleep 2
systemctl --no-pager --lines=0 status usage-monitor | head -3
