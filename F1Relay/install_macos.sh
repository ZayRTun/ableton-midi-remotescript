#!/usr/bin/env bash
# Build and install F1Relay as a user LaunchAgent on macOS.
# Optional environment overrides:
#   F1_RELAY_SOURCE  substring of the source IAC endpoint (default: "Bus 1")
#   F1_RELAY_DEST    substring of the destination IAC endpoint (default: "from_python")
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_SELECTOR="${F1_RELAY_SOURCE:-Bus 1}"
DEST_SELECTOR="${F1_RELAY_DEST:-from_python}"
INSTALL_DIR="$HOME/Library/Application Support/F1Relay"
BIN="$INSTALL_DIR/f1-midi-relay"
PLIST="$HOME/Library/LaunchAgents/com.zayrtun.f1-midi-relay.plist"
LOG_DIR="$HOME/Library/Logs"
LOG="$LOG_DIR/f1-midi-relay.log"
DOMAIN="gui/$(id -u)"
LABEL="com.zayrtun.f1-midi-relay"

mkdir -p "$INSTALL_DIR" "$HOME/Library/LaunchAgents" "$LOG_DIR"

if ! command -v swiftc >/dev/null 2>&1; then
    echo "F1Relay install requires swiftc (Xcode Command Line Tools)." >&2
    exit 1
fi

swiftc -O -framework CoreMIDI -framework Foundation \
    "$SCRIPT_DIR/f1_midi_relay.swift" -o "$BIN"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$BIN</string>
        <string>$SOURCE_SELECTOR</string>
        <string>$DEST_SELECTOR</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ProcessType</key>
    <string>Background</string>
    <key>StandardOutPath</key>
    <string>$LOG</string>
    <key>StandardErrorPath</key>
    <string>$LOG</string>
</dict>
</plist>
EOF

launchctl bootout "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
launchctl bootstrap "$DOMAIN" "$PLIST"
launchctl enable "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
launchctl kickstart -k "$DOMAIN/$LABEL" >/dev/null 2>&1 || true
echo "F1Relay installed and started ($SOURCE_SELECTOR -> $DEST_SELECTOR)."
echo "Log: $LOG"
