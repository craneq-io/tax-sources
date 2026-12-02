#!/bin/sh
# CraneQ tax-sources local / container-pod proof gate.
# Zero hosted GitHub Actions workflows; zero host toolchain installs (AGENTS.md).
set -eu
export PYTHONDONTWRITEBYTECODE=1

cd "$(dirname "$0")/.."

echo "==> [ci] 1. workflow hygiene (no hosted GitHub Actions workflows)"
if [ -d .github/workflows ]; then
  echo "FAIL: .github/workflows/ must not exist (AGENTS.md)" >&2
  exit 1
fi

echo "==> [ci] 2. shell and Python syntax checks"
sh -n hack/ci.sh hack/acceptance/*.sh
python3 - <<'PY'
import ast, pathlib
for pat in ("scripts/*.py", "tests/*.py"):
    for p in sorted(pathlib.Path(".").glob(pat)):
        ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
PY

echo "==> [ci] 3. full unit test suite"
python3 -m unittest discover -s tests -v

echo "==> [ci] 4. acceptance manifest dispatch (hack/acceptance/phases.json)"
python3 - <<'PY'
import json, os, pathlib, subprocess, sys

pod_gate = os.environ.get("CRANEQ_POD_GATE", "0") == "1"
manifest = json.loads(pathlib.Path("hack/acceptance/phases.json").read_text(encoding="utf-8"))
for entry in manifest["gates"]:
    phase = entry["phase"]
    gate = entry["gate"]
    skeleton = bool(entry.get("skeleton"))
    manual = bool(entry.get("manual"))
    if manual and not pod_gate:
        print(f"  [{phase}] manual pod gate ({gate}) -> pending pod (set CRANEQ_POD_GATE=1 to run)")
        continue
    if skeleton and not manual:
        res = subprocess.run(["sh", gate], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if res.returncode == 0:
            print(f"FAIL: skeleton gate {phase} ({gate}) unexpectedly passed", file=sys.stderr)
            sys.exit(1)
        print(f"  [{phase}] skeleton stays red ({gate})")
        continue
    print(f"  [{phase}] running {gate}...")
    res = subprocess.run(["sh", gate])
    if res.returncode != 0:
        print(f"FAIL: gate {phase} ({gate}) exited {res.returncode}", file=sys.stderr)
        sys.exit(res.returncode)
    print(f"  [{phase}] PASS ({gate})")
PY

echo "==> [ci] 5. DCO sign-off check on branch commits"
if git rev-parse --verify main >/dev/null 2>&1; then
  missing="$(git log --format='%H %s' --grep='^Signed-off-by:' --invert-grep main..HEAD)"
  if [ -n "$missing" ]; then
    echo "FAIL: commits missing Signed-off-by trailer:" >&2
    printf '%s\n' "$missing" >&2
    exit 1
  fi
  echo "  all branch commits carry Signed-off-by trailer"
fi

echo "==> [ci] GREEN"
