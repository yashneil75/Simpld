#!/usr/bin/env bash
# Sign the engines and the Python backend that go into the app, before Tauri bundles and signs
# the app around them. Only for a Developer ID (APPLE_SIGNING_IDENTITY): notarization wants every
# program signed with it. Without one they keep the ad-hoc signatures they were built with.
set -euo pipefail

identity=${APPLE_SIGNING_IDENTITY:?}
entitlements=$(cd "$(dirname "$0")/.." && pwd)/src-tauri/Entitlements.plist
for folder in "$@"; do
  while IFS= read -r -d '' file; do
    kind=$(file -b "$file")
    case "$kind" in
      *Mach-O*executable*) codesign --force --timestamp --options runtime --entitlements "$entitlements" --sign "$identity" "$file" ;;
      *Mach-O*) codesign --force --timestamp --options runtime --sign "$identity" "$file" ;;
    esac
  done < <(find "$folder" -type f -print0)
done
