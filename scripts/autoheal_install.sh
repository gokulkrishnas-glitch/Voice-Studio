#!/usr/bin/env bash
# Install (or remove with "uninstall") the macOS background job that runs
# scripts/autoheal.sh every 2 minutes. Log: ~/Library/Logs/voicestudio-autoheal.log
set -euo pipefail
label="com.voicestudio.autoheal"
plist="$HOME/Library/LaunchAgents/$label.plist"
repo="$(cd "$(dirname "$0")/.." && pwd)"
if [[ "${1:-}" == "uninstall" ]]; then
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  rm -f "$plist"
  echo "Auto-heal removed."
  exit 0
fi
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$repo/scripts/autoheal.sh</string></array>
  <key>StartInterval</key><integer>120</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/voicestudio-autoheal.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/voicestudio-autoheal.log</string>
</dict>
</plist>
PLIST
launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$plist"
echo "Auto-heal installed: checks every 2 minutes. Remove with: scripts/autoheal_install.sh uninstall"
