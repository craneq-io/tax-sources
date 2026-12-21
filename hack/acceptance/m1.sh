#!/bin/sh
# M1 gate: Title 26 USLM XML intake adapter tests + CLI formatting-invariance vs statutory-edit check.
set -eu
export PYTHONDONTWRITEBYTECODE=1

cd "$(dirname "$0")/../.."
work=$(mktemp -d "${TMPDIR:-/tmp}/craneq-m1.XXXXXX")
cleanup() { rm -rf "$work"; }
trap cleanup EXIT INT TERM

python3 -m unittest tests/test_uslm.py -v

cat > "$work/v1.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<uscDoc xmlns="http://xml.house.gov/schemas/uslm/1.0" identifier="/us/usc/t26">
  <meta>
    <dc:title xmlns:dc="http://purl.org/dc/elements/1.1/">Title 26</dc:title>
    <docNumber>26</docNumber>
    <docPublicationName>Online@118-274</docPublicationName>
    <dcterms:created xmlns:dcterms="http://purl.org/dc/terms/">2025-01-06T00:00:00</dcterms:created>
  </meta>
  <main>
    <section identifier="/us/usc/t26/s63" id="id-a">
      <num value="63">§ 63.</num>
      <heading>Taxable income defined</heading>
      <subsection identifier="/us/usc/t26/s63/c" id="id-b">
        <num value="c">(c)</num>
        <content>Basic standard deduction is 14600.</content>
      </subsection>
    </section>
  </main>
</uscDoc>
XML

cat > "$work/v1_reformatted.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<uscDoc xmlns="http://xml.house.gov/schemas/uslm/1.0" identifier="/us/usc/t26">
  <meta>
    <dc:title xmlns:dc="http://purl.org/dc/elements/1.1/">Title 26</dc:title>
    <docNumber>26</docNumber>
    <docPublicationName>Online@118-274</docPublicationName>
    <dcterms:created xmlns:dcterms="http://purl.org/dc/terms/">2025-01-06T00:00:00</dcterms:created>
  </meta>
  <main>
    <section identifier="/us/usc/t26/s63" id="id-renamed">
      <num value="63">§ 63.</num>
      <heading>Taxable   income   defined</heading>
      <subsection identifier="/us/usc/t26/s63/c" id="id-renamed-2">
        <num value="c">(c)</num>
        <content>Basic   standard deduction   is 14600.</content>
      </subsection>
    </section>
  </main>
</uscDoc>
XML

cat > "$work/v2_amended.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<uscDoc xmlns="http://xml.house.gov/schemas/uslm/1.0" identifier="/us/usc/t26">
  <meta>
    <dc:title xmlns:dc="http://purl.org/dc/elements/1.1/">Title 26</dc:title>
    <docNumber>26</docNumber>
    <docPublicationName>Online@119-21</docPublicationName>
    <dcterms:created xmlns:dcterms="http://purl.org/dc/terms/">2025-07-04T00:00:00</dcterms:created>
  </meta>
  <main>
    <section identifier="/us/usc/t26/s63" id="id-v2">
      <num value="63">§ 63.</num>
      <heading>Taxable income defined</heading>
      <subsection identifier="/us/usc/t26/s63/c" id="id-v2-c">
        <num value="c">(c)</num>
        <content>Basic standard deduction is 15750.</content>
      </subsection>
    </section>
  </main>
</uscDoc>
XML

python3 scripts/uslm.py inspect "$work/v1.xml" --section 63 > "$work/v1.json"
python3 scripts/uslm.py verify "$work/v1.json" --file "$work/v1.xml" >/dev/null

python3 scripts/uslm.py diff "$work/v1.xml" "$work/v1_reformatted.xml" --section 63 | python3 -c '
import json, sys
d = json.load(sys.stdin)
summary = d["summary"]
if d["changed_sections"] != [] or d["changed_subdivisions"] != []:
    print(f"FAIL: pure formatting produced changes: {d}", file=sys.stderr)
    sys.exit(1)
if summary["sections_unchanged"] != 1 or summary["sections_statute_changed"] != 0:
    print(f"FAIL: unexpected formatting diff summary: {summary}", file=sys.stderr)
    sys.exit(1)
print("[m1] pure formatting diff -> 0 changed sections/subdivisions verified")
'

python3 scripts/uslm.py diff "$work/v1.xml" "$work/v2_amended.xml" --section 63 | python3 -c '
import json, sys
d = json.load(sys.stdin)
summary = d["summary"]
if summary["sections_statute_changed"] != 1 or summary["subdivisions_direct_changed"] != 1:
    print(f"FAIL: unexpected amendment diff summary: {summary}", file=sys.stderr)
    sys.exit(1)
subs = {s["identifier"]: s for s in d["changed_subdivisions"]}
if subs.get("/us/usc/t26/s63/c", {}).get("direct_change") is not True:
    print(f"FAIL: expected direct_change=True on /us/usc/t26/s63/c: {subs}", file=sys.stderr)
    sys.exit(1)
print("[m1] statutory amendment diff -> direct_change=True on /us/usc/t26/s63/c verified")
'

echo "M1: met"
