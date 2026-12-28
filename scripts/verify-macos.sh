#!/usr/bin/env bash
# Check a built DMG the way a Mac will: the app's seal must be whole and every program in it
# signed, or macOS calls the download "damaged". Usage: scripts/verify-macos.sh Simpld.dmg
set -euo pipefail

dmg=$1
mount=$(mktemp -d)
hdiutil attach "$dmg" -nobrowse -readonly -mountpoint "$mount" >/dev/null
trap 'hdiutil detach "$mount" -force >/dev/null || true' EXIT
app="$mount/Simpld.app"

codesign --verify --deep --strict --verbose=2 "$app"
[ -f "$app/Contents/_CodeSignature/CodeResources" ] || { echo "The app's files are not sealed."; exit 1; }

bad=0
while IFS= read -r -d '' file; do
  if file -b "$file" | grep -q 'Mach-O'; then
    codesign --verify --strict "$file" || { echo "Not signed: ${file#"$app"/}"; bad=1; }
  fi
done < <(find "$app/Contents" -type f -print0)
[ "$bad" = 0 ] || exit 1

codesign --display --verbose=2 "$app" 2>&1 | grep -E 'Signature|Authority|TeamIdentifier' || true
if [ "${NOTARIZED:-}" = 1 ]; then
  xcrun stapler validate "$app"
  spctl --assess --type execute --verbose=2 "$app"
else
  echo "Ad-hoc signed, not notarized: people allow it once in System Settings > Privacy & Security."
fi
