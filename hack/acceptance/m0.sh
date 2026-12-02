#!/bin/sh
# M0 gate: federal registry integrity + GovInfo verifier and archival intake tests.
set -eu
export PYTHONDONTWRITEBYTECODE=1

cd "$(dirname "$0")/../.."

python3 - <<'PY'
import json, pathlib

reg_path = pathlib.Path("registry/us-federal.json")
data = json.loads(reg_path.read_text(encoding="utf-8"))
assert data.get("schema_version") == 1, data
series = data.get("series", [])
assert len(series) >= 6, f"expected >= 6 series, got {len(series)}"
missing = []
for s in series:
    for rel in s.get("evidence_files", []):
        if not pathlib.Path(rel).is_file():
            missing.append(rel)
assert not missing, f"missing referenced registry files: {missing}"
print(f"[m0] registry verified ({len(series)} series, all referenced evidence files present)")
PY

python3 -m unittest tests/test_govinfo.py tests/test_ingest.py -v
echo "M0: met"
