#!/bin/sh
# M2 gate: tided.toml federal monitoring manifest + idempotent release triage CLI.
set -eu

cd "$(dirname "$0")/../.."
work=$(mktemp -d)
cleanup() { rm -rf "$work"; }
trap cleanup EXIT INT TERM

python3 -m unittest tests/test_triage.py -v

# If a local tided binary is supplied via CRANEQ_TIDED_BIN, verify tided parses tided.toml cleanly.
if [ -n "${CRANEQ_TIDED_BIN:-}" ]; then
  [ -x "$CRANEQ_TIDED_BIN" ] || { echo "M2: CRANEQ_TIDED_BIN is not executable: $CRANEQ_TIDED_BIN" >&2; exit 1; }
  TIDED_HOME="$work/tided-home" "$CRANEQ_TIDED_BIN" status -json >/dev/null
  echo "[m2] live tided binary verified against tided.toml ($CRANEQ_TIDED_BIN)"
fi

echo "M2: met"
