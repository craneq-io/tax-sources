#!/bin/sh
# M3 gate (manual / container pod): verify pinned IRS Rev. Proc. 2025-32 with Poppler and live OLRC XML.
set -eu

if [ "${CRANEQ_POD_GATE:-0}" != "1" ]; then
  echo "CRANEQ-SKELETON: M3 requires native container pod with Poppler and CRANEQ_RP_25_32_PDF (set CRANEQ_POD_GATE=1)" >&2
  exit 1
fi

cd "$(dirname "$0")/../.."
[ -n "${CRANEQ_RP_25_32_PDF:-}" ] || { echo "M3: set CRANEQ_RP_25_32_PDF to the byte-pinned Rev. Proc. 2025-32 PDF" >&2; exit 1; }
command -v pdfinfo >/dev/null 2>&1 || { echo "M3: pdfinfo (Poppler) required in container pod" >&2; exit 1; }
command -v pdftotext >/dev/null 2>&1 || { echo "M3: pdftotext (Poppler) required in container pod" >&2; exit 1; }

python3 -m unittest tests/test_ingest.py -v
echo "M3: met"
