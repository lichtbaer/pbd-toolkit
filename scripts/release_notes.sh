#!/usr/bin/env bash
# Print the section of one version in CHANGELOG.md: release_notes.sh <version>
set -euo pipefail
cd "$(dirname "$0")/.."
notes=$(awk -v heading="## [$1]" '
  /^## / { inside = (index($0, heading) == 1); next }
  inside' CHANGELOG.md)
if ! grep -q '[^[:space:]]' <<< "$notes"; then
  echo "CHANGELOG.md has no text for version $1" >&2
  exit 1
fi
printf '%s\n' "$notes"
