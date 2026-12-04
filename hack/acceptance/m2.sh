#!/bin/sh
# M2 gate: tided.toml federal monitoring manifest + idempotent release triage CLI.
set -eu
export PYTHONDONTWRITEBYTECODE=1

cd "$(dirname "$0")/../.."

if [ -n "${CRANEQ_TIDED_BIN:-}" ]; then
  [ -x "$CRANEQ_TIDED_BIN" ] || { echo "M2: CRANEQ_TIDED_BIN is not executable: $CRANEQ_TIDED_BIN" >&2; exit 1; }
fi

# Runs full triage + tided.toml suite (including live 8-module tided status check when CRANEQ_TIDED_BIN is set).
python3 -m unittest tests/test_triage.py -v

if [ -n "${CRANEQ_TIDED_BIN:-}" ]; then
  echo "[m2] live tided binary verified against all 8 tided.toml modules ($CRANEQ_TIDED_BIN)"
fi

echo "M2: met"
