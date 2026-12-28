#!/usr/bin/env bash
# Sign the engines and the Python backend that go into the app, before Tauri bundles and signs
# the app around them. With a Developer ID (APPLE_SIGNING_IDENTITY) every program is signed, as
# notarization wants. With "-" they keep the ad-hoc signatures they were built with.
#
# Either way Python's framework becomes one plain file. PyInstaller makes _internal/Python a link into
# the framework, Tauri copies links as separate files, and a framework's signature is only good inside it.
set -euo pipefail

identity=${APPLE_SIGNING_IDENTITY:?}
entitlements=$(cd "$(dirname "$0")/.." && pwd)/src-tauri/Entitlements.plist
options=(--force --timestamp --options runtime)
for folder in "$@"; do
  while IFS= read -r -d '' framework; do
    library=$(dirname "$framework")/Python
    [ -L "$library" ] || { echo "Expected a link at $library"; exit 1; }
    plain=$(mktemp)
    cp "$framework"/Versions/Current/Python "$plain" 2>/dev/null || cp "$library" "$plain"
    rm -rf "$library" "$framework"
    mv "$plain" "$library"
    chmod 755 "$library"
    codesign --force --sign - "$library"
    codesign --verify --strict --verbose=2 "$library"
  done < <(find "$folder" -type d -name Python.framework -prune -print0)
  [ "$identity" = - ] || while IFS= read -r -d '' file; do
    kind=$(file -b "$file")
    case "$kind" in
      *Mach-O*executable*) codesign "${options[@]}" --entitlements "$entitlements" --sign "$identity" "$file" ;;
      *Mach-O*) codesign "${options[@]}" --sign "$identity" "$file" ;;
    esac
  done < <(find "$folder" -type f -print0)
done
