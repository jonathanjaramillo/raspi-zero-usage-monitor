#!/usr/bin/env bash
# Install (or update) a launchd agent that runs push_usage.py every minute.
# The script is copied out of iCloud Drive, which launchd jobs can't always read.
#   ./install_launchd.sh            install / update
#   ./install_launchd.sh --remove   uninstall
set -euo pipefail
LABEL="com.usage-monitor.push"
DEST="$HOME/Library/Application Support/usage-monitor"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/usage-monitor-push.log"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [[ "${1:-}" == "--remove" ]]; then
  rm -f "$PLIST"; echo "removed $LABEL"; exit 0
fi

mkdir -p "$DEST" "$HOME/Library/LaunchAgents"
cp "$(dirname "$0")/push_usage.py" "$DEST/push_usage.py"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>$DEST/push_usage.py</string>
  </array>
  <key>StartInterval</key><integer>60</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL (every 1 min). Log: $LOG"
