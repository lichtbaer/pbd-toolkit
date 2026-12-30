#!/usr/bin/env bash
# Test an installed wheel: usage: test_wheel.sh <wheel> <bin directory of its environment>
# Run it outside the checkout, where Python would import the source tree.
set -euo pipefail
wheel=$1
bin=$2
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() {
  echo "FAILED: $1" >&2
  exit 1
}

# Exactly one top-level package.
packages=$("$bin/python" -m zipfile -l "$wheel" | awk 'NR > 1 {print $1}' |
  cut -d/ -f1 | grep -v '\.dist-info$' | sort -u)
[ "$packages" = "pbd_toolkit" ] || fail "top-level packages: $packages"

# The version of the wheel, not the fallback of an uninstalled source tree.
version=$(basename "$wheel" | cut -d- -f2)
[ "$("$bin/pbd-toolkit" --version)" = "pbd-toolkit $version" ] || fail "--version"

LANGUAGE=de "$bin/pbd-toolkit" scan --help > "$work/help.de"
grep -qF "Reguläre Ausdrücke" "$work/help.de" || fail "German scan help"
LANGUAGE=en "$bin/pbd-toolkit" scan --help > "$work/help.en"
grep -qF "Use regular" "$work/help.en" || fail "English scan help"

mkdir "$work/data"
echo "IBAN DE89370400440532013000" > "$work/data/sample.txt"

# scan <language> <text that only the catalog of this language contains>
scan() {
  LANGUAGE=$1 "$bin/pbd-toolkit" scan "$work/data" --regex \
    --output-dir "$work/$1" > "$work/$1.log" 2>&1 || {
    cat "$work/$1.log"
    fail "scan with LANGUAGE=$1"
  }
  grep -qF "$2" "$work/$1.log" || {
    cat "$work/$1.log"
    fail "'$2' is missing in the output with LANGUAGE=$1"
  }
  grep -q "DE89370400440532013000.*REGEX_IBAN" "$work/$1"/*_findings.csv ||
    fail "the IBAN was not found with LANGUAGE=$1"
}
scan de "Empfohlene Maßnahmen"
scan en "Recommended actions"

echo "OK: $(basename "$wheel")"
