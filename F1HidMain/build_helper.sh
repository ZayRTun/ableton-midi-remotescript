#!/usr/bin/env bash
# Build the Rust native HID helper used by F1HidMain (macOS).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT="${1:-$SCRIPT_DIR/f1-hid-helper}"
if ! command -v cargo >/dev/null 2>&1; then
    echo "cargo (Rust toolchain) is required to build the F1HidMain helper." >&2
    exit 1
fi
cargo build --release --manifest-path "$SCRIPT_DIR/helper/Cargo.toml"
cp "$SCRIPT_DIR/helper/target/release/f1-hid-helper" "$OUTPUT"
chmod +x "$OUTPUT"
echo "Built $OUTPUT"
