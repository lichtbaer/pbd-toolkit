#!/usr/bin/env bash
# Generate once, then compare identical OLE2 bytes in disposable parser envs.
# Usage: test_msg_parsers.sh generate|compare <corpus directory> [python version]
set -euo pipefail
mode=$1
corpus=$(realpath -m "$2")
python_version=${3:-3.12}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# Keep the non-parser dependency baseline identical while resolving each parser
# in a fresh environment. Never change the production pin or uv.lock.
uv export --frozen --extra dev --format requirements-txt --no-hashes --no-emit-project \
  > "$work/locked.txt"
sed '/^extract-msg==/d' "$work/locked.txt" > "$work/baseline.txt"

install_parser() {
  parser_version=$1
  parser_env="$work/parser-$parser_version"
  uv venv --python "$python_version" "$parser_env"
  uv pip install --python "$parser_env/bin/python" \
    -r "$work/baseline.txt" "extract-msg==$parser_version"
}

if [ "$mode" = generate ]; then
  mkdir -p "$corpus"
  install_parser 0.58.3
  PBD_MSG_FIXTURES_DIR="$corpus" "$parser_env/bin/python" -c \
    'import os; from pathlib import Path; from tests.test_msg_fixed_fixtures import build_corpus; build_corpus(Path(os.environ["PBD_MSG_FIXTURES_DIR"]))'
  (cd "$corpus" && sha256sum -- *.msg > SHA256SUMS)
elif [ "$mode" = compare ]; then
  failed=0
  for parser_version in 0.58.3 0.59.0 0.60.0 0.60.1; do
    echo "::group::Python $python_version / extract-msg $parser_version"
    install_parser "$parser_version"
    (cd "$corpus" && sha256sum --check SHA256SUMS)
    PBD_MSG_FIXTURES_DIR="$corpus" "$parser_env/bin/python" -m pytest -q \
      tests/test_msg_fixed_fixtures.py || failed=1
    echo "::endgroup::"
  done
  exit "$failed"
else
  echo "Expected generate or compare" >&2
  exit 2
fi
