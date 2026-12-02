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
[ -n "${CRANEQ_OLRC_USC26_XML:-}" ] || { echo "M3: set CRANEQ_OLRC_USC26_XML to an official House OLRC Title 26 USLM XML file" >&2; exit 1; }
[ -f "$CRANEQ_OLRC_USC26_XML" ] || { echo "M3: CRANEQ_OLRC_USC26_XML not found: $CRANEQ_OLRC_USC26_XML" >&2; exit 1; }
command -v pdfinfo >/dev/null 2>&1 || { echo "M3: pdfinfo (Poppler) required in container pod" >&2; exit 1; }
command -v pdftotext >/dev/null 2>&1 || { echo "M3: pdftotext (Poppler) required in container pod" >&2; exit 1; }

work=$(mktemp -d "${TMPDIR:-/tmp}/craneq-m3.XXXXXX")
cleanup() { rm -rf "$work"; }
trap cleanup EXIT INT TERM

python3 -m unittest tests/test_ingest.py -v
python3 scripts/uslm.py inspect "$CRANEQ_OLRC_USC26_XML" --section 63 --section 7703 > "$work/olrc-manifest.json"
python3 scripts/uslm.py verify "$work/olrc-manifest.json" --file "$CRANEQ_OLRC_USC26_XML"
echo "M3: met"
