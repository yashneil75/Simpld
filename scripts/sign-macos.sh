#!/usr/bin/env bash
# Sign the engines and the Python backend that go into the app, before Tauri bundles and signs
# the app around them. With a Developer ID (APPLE_SIGNING_IDENTITY) every program is signed, as
# notarization wants. With "-" they keep the ad-hoc signatures they were built with. Frameworks are
# sealed either way: PyInstaller copies only part of Python's, which breaks the seal it came with.
set -euo pipefail

identity=${APPLE_SIGNING_IDENTITY:?}
entitlements=$(cd "$(dirname "$0")/.." && pwd)/src-tauri/Entitlements.plist
options=(--force --timestamp --options runtime)
[ "$identity" != - ] || options=(--force)
for folder in "$@"; do
  [ "$identity" = - ] || while IFS= read -r -d '' file; do
    kind=$(file -b "$file")
    case "$kind" in
      *Mach-O*executable*) codesign "${options[@]}" --entitlements "$entitlements" --sign "$identity" "$file" ;;
      *Mach-O*) codesign "${options[@]}" --sign "$identity" "$file" ;;
    esac
  done < <(find "$folder" -type f -print0)
  while IFS= read -r -d '' version; do
    codesign "${options[@]}" --sign "$identity" "$version"
    codesign --verify --strict --verbose=2 "$version"
  done < <(find "$folder" -type d -path '*.framework/Versions/*' -prune -print0)
done
