#!/bin/sh
# CraneQ tax-sources local / container-pod proof gate.
# Zero hosted CI workflows; zero host toolchain installs (AGENTS.md).
set -eu
export PYTHONDONTWRITEBYTECODE=1

cd "$(dirname "$0")/.."

echo "==> [ci] 1. workflow hygiene (no hosted CI workflows or runners)"
for forbidden in .github/workflows .github/actions .gitlab-ci.yml .circleci .travis.yml azure-pipelines.yml Jenkinsfile .buildkite; do
  if [ -e "$forbidden" ] || [ -L "$forbidden" ]; then
    echo "FAIL: forbidden hosted CI path exists: $forbidden (AGENTS.md)" >&2
    exit 1
  fi
done

echo "==> [ci] 2. shell and Python syntax checks"
sh -n hack/ci.sh hack/acceptance/*.sh
python3 - <<'PY'
import ast, pathlib
for root in ("scripts", "tests"):
    base = pathlib.Path(root)
    if base.is_dir():
        for p in sorted(base.rglob("*.py")):
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p), feature_version=(3, 8))
PY

echo "==> [ci] 3. full unit test suite"
python3 -m unittest discover -s tests -v

echo "==> [ci] 4. acceptance manifest dispatch (hack/acceptance/phases.json)"
python3 - <<'PY'
import json, os, pathlib, re, subprocess, sys

pod_gate = os.environ.get("CRANEQ_POD_GATE", "0") == "1"
manifest = json.loads(pathlib.Path("hack/acceptance/phases.json").read_text(encoding="utf-8"))
gate_re = re.compile(r"^hack/acceptance/[A-Za-z0-9._-]+\.sh$")
for entry in manifest["gates"]:
    phase = entry["phase"]
    gate = entry["gate"]
    if not gate_re.fullmatch(gate):
        print(f"FAIL: invalid acceptance gate path for {phase}: {gate}", file=sys.stderr)
        sys.exit(1)
    if not pathlib.Path(gate).is_file():
        print(f"FAIL: acceptance gate script missing for {phase}: {gate}", file=sys.stderr)
        sys.exit(1)
    skeleton = bool(entry.get("skeleton"))
    manual = bool(entry.get("manual"))
    if skeleton and not pod_gate:
        env = {**os.environ, "CRANEQ_POD_GATE": "0"}
        res = subprocess.run(["sh", gate], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        if res.returncode == 0:
            print(f"FAIL: skeleton gate {phase} ({gate}) unexpectedly passed", file=sys.stderr)
            sys.exit(1)
        if "CRANEQ-SKELETON:" not in res.stdout:
            print(f"FAIL: skeleton gate {phase} ({gate}) failed without CRANEQ-SKELETON marker", file=sys.stderr)
            sys.exit(1)
        kind = "manual pod skeleton" if manual else "skeleton"
        print(f"  [{phase}] {kind} stays red ({gate})")
        continue
    if manual and not pod_gate:
        print(f"  [{phase}] manual pod gate ({gate}) -> pending pod (set CRANEQ_POD_GATE=1 to run)")
        continue
    print(f"  [{phase}] running {gate}...")
    res = subprocess.run(["sh", gate])
    if res.returncode != 0:
        print(f"FAIL: gate {phase} ({gate}) exited {res.returncode}", file=sys.stderr)
        sys.exit(res.returncode)
    print(f"  [{phase}] PASS ({gate})")
PY

echo "==> [ci] 5. DCO sign-off check on branch commits"
python3 - <<'PY'
import os, subprocess, sys

def git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

base = os.environ.get("CRANEQ_DCO_BASE")
if not base:
    for candidate in ("origin/main", "main"):
        if git_ok("rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"):
            base = candidate
            break
if not base:
    print("FAIL: cannot resolve DCO base ref (expected main, origin/main, or CRANEQ_DCO_BASE)", file=sys.stderr)
    sys.exit(1)

fmt = "%H%x00%an <%ae>%x00%(trailers:key=Signed-off-by,valueonly=true,separator=%x1f)%x1e"
proc = subprocess.run(
    ["git", "log", "--no-merges", f"--format={fmt}", f"{base}..HEAD"],
    capture_output=True,
    text=True,
    check=True,
)
bad = []
checked = 0
for rec in proc.stdout.split("\x1e"):
    rec = rec.strip("\n")
    if not rec:
        continue
    parts = rec.split("\x00")
    if len(parts) != 3:
        bad.append(f"malformed git log record: {rec!r}")
        continue
    sha, author, raw_trailers = parts
    checked += 1
    trailers = [t.strip() for t in raw_trailers.split("\x1f") if t.strip()]
    if author not in trailers:
        bad.append(f"{sha[:12]} author={author!r} signed-off-by={trailers!r}")

if bad:
    print(f"FAIL: commits missing author-matching Signed-off-by trailer ({base}..HEAD):", file=sys.stderr)
    for line in bad:
        print(f"  {line}", file=sys.stderr)
    sys.exit(1)
print(f"  all {checked} branch commit(s) in {base}..HEAD carry author-matching Signed-off-by trailer")
PY

echo "==> [ci] GREEN"
