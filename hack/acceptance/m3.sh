#!/bin/sh
# M3 gate (manual / container pod): verify pinned IRS Rev. Proc. 2025-32 with Poppler and live OLRC XML.
set -eu
export PYTHONDONTWRITEBYTECODE=1

if [ "${CRANEQ_POD_GATE:-0}" != "1" ]; then
  echo "CRANEQ-SKELETON: M3 requires native container pod with Poppler, CRANEQ_RP_25_32_PDF, and CRANEQ_OLRC_USC26_XML (set CRANEQ_POD_GATE=1)" >&2
  exit 1
fi

cd "$(dirname "$0")/../.."
[ -n "${CRANEQ_RP_25_32_PDF:-}" ] || { echo "M3: set CRANEQ_RP_25_32_PDF to the byte-pinned Rev. Proc. 2025-32 PDF" >&2; exit 1; }
[ -f "$CRANEQ_RP_25_32_PDF" ] || { echo "M3: CRANEQ_RP_25_32_PDF not found: $CRANEQ_RP_25_32_PDF" >&2; exit 1; }
[ -n "${CRANEQ_OLRC_USC26_XML:-}" ] || { echo "M3: set CRANEQ_OLRC_USC26_XML to an official House OLRC Title 26 USLM XML file" >&2; exit 1; }
[ -f "$CRANEQ_OLRC_USC26_XML" ] || { echo "M3: CRANEQ_OLRC_USC26_XML not found: $CRANEQ_OLRC_USC26_XML" >&2; exit 1; }
command -v pdfinfo >/dev/null 2>&1 || { echo "M3: pdfinfo (Poppler) required in container pod" >&2; exit 1; }
command -v pdftotext >/dev/null 2>&1 || { echo "M3: pdftotext (Poppler) required in container pod" >&2; exit 1; }

work=$(mktemp -d "${TMPDIR:-/tmp}/craneq-m3.XXXXXX")
cleanup() { rm -rf "$work"; }
trap cleanup EXIT INT TERM

python3 scripts/uslm.py inspect "$CRANEQ_OLRC_USC26_XML" --section 63 --section 7703 > "$work/olrc-manifest.json"
python3 scripts/uslm.py verify "$work/olrc-manifest.json" --file "$CRANEQ_OLRC_USC26_XML"
python3 - "$work/olrc-manifest.json" "$work" <<'PY'
import hashlib, json, pathlib, sys

manifest_path = pathlib.Path(sys.argv[1])
work = pathlib.Path(sys.argv[2])
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
secs = {s["identifier"]: s for s in manifest.get("sections", [])}
required = ("/us/usc/t26/s63", "/us/usc/t26/s7703")
missing = [sec_id for sec_id in required if sec_id not in secs]
if missing:
    print(f"M3: OLRC XML missing required sections: {', '.join(missing)}", file=sys.stderr)
    sys.exit(1)
empty_subs = [sec_id for sec_id in required if not secs[sec_id].get("subdivisions")]
if empty_subs:
    print(f"M3: OLRC XML sections missing subdivisions: {', '.join(empty_subs)}", file=sys.stderr)
    sys.exit(1)

links_tsv = "https://uscode.house.gov/download/usc26.xml\tTitle 26 XML release\n"
links_bytes = links_tsv.encode("utf-8")
status = [{
    "project": "craneq-tax-sources",
    "name": "olrc-uscode-downloads",
    "source": "https://uscode.house.gov/download/download.shtml",
    "uri": "tided://craneq-tax-sources/olrc-uscode-downloads/index",
    "shape": "links",
    "versions": 1,
    "fresh_as_of": "2026-12-01T00:00:00Z",
    "changed_since": "2026-12-01T00:00:00Z",
    "stale": False,
    "content_sha256": hashlib.sha256(links_bytes).hexdigest(),
    "bytes": len(links_bytes),
    "errors": [],
}]
(work / "status.json").write_text(json.dumps(status), encoding="utf-8")
(work / "links.tsv").write_bytes(links_bytes)
PY

python3 scripts/triage.py \
  --status-file "$work/status.json" \
  --links-file "$work/links.tsv" \
  --candidate-xml "$CRANEQ_OLRC_USC26_XML" \
  --section 63 --section 7703 \
  --manifests-dir "$work/empty-manifests" \
  --proposals-dir "$work/proposals" > "$work/triage-out.json"
python3 - "$work/triage-out.json" <<'PY'
import json, pathlib, sys
out = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
if out.get("action") != "proposal_created":
    print(f"M3: unexpected triage action: {out.get('action')!r}", file=sys.stderr)
    sys.exit(1)
if out.get("proposal", {}).get("applicability_review") != "pending":
    print("M3: triage proposal missing pending applicability_review", file=sys.stderr)
    sys.exit(1)
PY

python3 -m unittest tests/test_ingest.py -v
echo "M3: met"
