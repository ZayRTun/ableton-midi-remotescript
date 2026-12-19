#!/usr/bin/env bash
# Build the small CoreMIDI child helper used by F1Bridge (macOS, arm64 default).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT="${1:-$SCRIPT_DIR/f1bridge-midi-helper}"
if ! command -v swiftc >/dev/null 2>&1; then
    echo "swiftc (Xcode Command Line Tools) is required to build the F1Bridge helper." >&2
    exit 1
fi
swiftc -O -framework CoreMIDI -framework Foundation \
    "$SCRIPT_DIR/helper/f1bridge_midi_helper.swift" -o "$OUTPUT"
echo "Built $OUTPUT"
