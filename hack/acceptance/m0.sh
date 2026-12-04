#!/bin/sh
# M0 gate: federal registry integrity + GovInfo verifier and archival intake tests.
set -eu
export PYTHONDONTWRITEBYTECODE=1

cd "$(dirname "$0")/../.."

python3 - <<'PY'
import json, pathlib, sys

reg_path = pathlib.Path("registry/us-federal.json")
data = json.loads(reg_path.read_text(encoding="utf-8"))
if data.get("schema_version") != 1:
    print(f"FAIL: unexpected registry schema_version: {data.get('schema_version')!r}", file=sys.stderr)
    sys.exit(1)
series = data.get("series", [])
if len(series) < 6:
    print(f"FAIL: expected >= 6 series, got {len(series)}", file=sys.stderr)
    sys.exit(1)
missing = []
for s in series:
    for rel in s.get("evidence_files", []):
        if not pathlib.Path(rel).is_file():
            missing.append(rel)
if missing:
    print(f"FAIL: missing referenced registry files: {missing}", file=sys.stderr)
    sys.exit(1)
print(f"[m0] registry verified ({len(series)} series, all referenced evidence files present)")
PY

python3 -m unittest tests/test_govinfo.py tests/test_ingest.py -v
echo "M0: met"
