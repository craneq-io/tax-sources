from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import uslm


def build_uslm(
    *,
    ns: str = "http://xml.house.gov/schemas/uslm/1.0",
    prefix: str = "",
    title: str = "26",
    doc_number: str | None = None,
    title_attr_id: str | None = None,
    pub_name: str = "Online@118-274",
    created: str | None = "2025-01-06T12:00:00",
    positive_law: str | None = "no",
    dc_type: str | None = "USCTitle",
    body_xml: str = "",
    extra_meta: str = "",
) -> bytes:
    """Construct a strictly synthetic House OLRC-shaped USLM XML document."""
    p = f"{prefix}:" if prefix else ""
    xmlns_decl = f'xmlns:{prefix}="{ns}"' if prefix else f'xmlns="{ns}"'
    doc_num = title if doc_number is None else doc_number
    inner_title_id = f"/us/usc/t{title}" if title_attr_id is None else title_attr_id

    meta_parts = [f"    <dc:title>Title {title}</dc:title>"]
    if dc_type is not None:
        meta_parts.append(f"    <dc:type>{dc_type}</dc:type>")
    if doc_num is not None:
        meta_parts.append(f"    <{p}docNumber>{doc_num}</{p}docNumber>")
    if pub_name is not None:
        meta_parts.append(f"    <{p}docPublicationName>{pub_name}</{p}docPublicationName>")
    if positive_law is not None:
        meta_parts.append(
            f'    <{p}property role="is-positive-law">{positive_law}</{p}property>'
        )
    meta_parts.append("    <dc:publisher>OLRC</dc:publisher>")
    if created is not None:
        meta_parts.append(f"    <dcterms:created>{created}</dcterms:created>")
    meta_parts.append("    <dc:creator>SyntheticConverter 1.0</dc:creator>")
    if extra_meta:
        meta_parts.append(extra_meta)

    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<{p}uscDoc {xmlns_decl}
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:dcterms="http://purl.org/dc/terms/"
    xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xsi:schemaLocation="{ns} USLM-1.0.15.xsd"
    xml:lang="en"
    identifier="/us/usc/t{title}">
  <{p}meta>
{chr(10).join(meta_parts)}
  </{p}meta>
  <{p}main>
    <{p}title identifier="{inner_title_id}">
      <{p}num value="{title}">TITLE {title}—</{p}num>
      <{p}heading>SYNTHETIC REVENUE CODE</{p}heading>
      <{p}toc>
        <{p}tocItem><{p}section identifier="/us/usc/t{title}/s9999"><{p}num>9999</{p}num></{p}section></{p}tocItem>
      </{p}toc>
      <{p}subtitle identifier="/us/usc/t{title}/stA">
        <{p}chapter identifier="/us/usc/t{title}/stA/ch1">
{body_xml}
        </{p}chapter>
      </{p}subtitle>
    </{p}title>
  </{p}main>
</{p}uscDoc>
"""
    return xml.encode("utf-8")


SYNTHETIC_EDITION_A_BODY = """
          <section identifier="/us/usc/t26/s63" id="d1e100" class="fontsize10">
            <num value="63">§ 63.</num>
            <heading>Synthetic taxable income</heading>
            <subsection identifier="/us/usc/t26/s63/a" id="d1e101">
              <num value="a">(a)</num>
              <heading>In general</heading>
              <content>Synthetic general rule referencing <ref href="/us/usc/t26/s1">section 1</ref>.</content>
            </subsection>
            <subsection identifier="/us/usc/t26/s63/c" id="d1e102">
              <num value="c">(c)</num>
              <heading>Standard deduction</heading>
              <chapeau>For purposes of this subtitle, the standard deduction is the sum of—</chapeau>
              <paragraph identifier="/us/usc/t26/s63/c/2" id="d1e103">
                <num value="2">(2)</num>
                <heading>Basic amount</heading>
                <content>Synthetic basic formula.</content>
              </paragraph>
              <paragraph identifier="/us/usc/t26/s63/c/7" id="d1e104">
                <num value="7">(7)</num>
                <heading>Special rules</heading>
                <chapeau>For taxable years in the covered window—</chapeau>
                <subparagraph identifier="/us/usc/t26/s63/c/7/A" id="d1e105">
                  <num value="A">(A)</num>
                  <heading>Base amount</heading>
                  <content>Synthetic base amount of $12,000 before <date date="2025-12-31">December 31, 2025</date>.</content>
                </subparagraph>
                <subparagraph identifier="/us/usc/t26/s63/c/7/B" id="d1e106">
                  <num value="B">(B)</num>
                  <heading>Adjustment</heading>
                  <content>Synthetic inflation index anchor.</content>
                </subparagraph>
              </paragraph>
              <continuation>subject to statutory exclusions.</continuation>
            </subsection>
            <sourceCredit>(Synthetic Pub. L. 118-001.)</sourceCredit>
            <notes>
              <note topic="amendments">
                <heading>Synthetic Amendments</heading>
                <p>Prior text quoted for history:</p>
                <quotedContent>
                  <subsection identifier="/us/usc/t26/s63/c">
                    <num value="c">(c)</num>
                    <content>Historical quoted language must not register as a live subdivision.</content>
                  </subsection>
                </quotedContent>
              </note>
            </notes>
          </section>
          <section identifier="/us/usc/t26/s1001" id="d1e200">
            <num value="1001">§ 1001.</num>
            <heading>Synthetic gain or loss</heading>
            <subsection identifier="/us/usc/t26/s1001/a" id="d1e201">
              <num value="a">(a)</num>
              <content>Excess of amount realized over adjusted basis.</content>
            </subsection>
          </section>
          <section identifier="/us/usc/t26/s7703" id="d1e300">
            <num value="7703">§ 7703.</num>
            <heading>Synthetic marital status</heading>
            <subsection identifier="/us/usc/t26/s7703/a" id="d1e301">
              <num value="a">(a)</num>
              <paragraph identifier="/us/usc/t26/s7703/a/1" id="d1e302">
                <num value="1">(1)</num>
                <content>Determined at close of taxable year.</content>
              </paragraph>
            </subsection>
            <notes>
              <note topic="editorial">
                <p>Synthetic editorial note, edition A.</p>
              </note>
            </notes>
          </section>
"""

SYNTHETIC_EDITION_B_BODY = (
    SYNTHETIC_EDITION_A_BODY
    .replace(
        'Synthetic base amount of $12,000 before <date date="2025-12-31">December 31, 2025</date>.',
        "Synthetic permanent base amount of $15,750.",
    )
    .replace("(Synthetic Pub. L. 118-001.)", "(Synthetic Pub. L. 118-001; Synthetic Pub. L. 119-021.)")
    .replace("Synthetic editorial note, edition A.", "Synthetic editorial note, edition B.")
)


class TestUSLMInspect(unittest.TestCase):
    def test_preserves_release_identifiers_and_hierarchy(self):
        raw = build_uslm(
            pub_name="Online@118-158not159",
            created="2025-01-06T12:30:45Z",
            positive_law="no",
            body_xml=SYNTHETIC_EDITION_A_BODY,
        )
        record = uslm.inspect_xml(raw)

        self.assertEqual(record["schema"], 1)
        self.assertEqual(record["format"], "uslm-xml")
        self.assertEqual(record["source_type"], "codified_statute")
        self.assertEqual(record["uslm_namespace"], "http://xml.house.gov/schemas/uslm/1.0")
        self.assertEqual(record["title"], "26")
        self.assertEqual(record["identifier"], "/us/usc/t26")
        self.assertEqual(record["doc_title"], "Title 26")
        self.assertEqual(record["doc_type"], "USCTitle")
        self.assertEqual(record["doc_publication_name"], "Online@118-158not159")
        self.assertEqual(record["release_identifier"], "118-158not159")
        self.assertEqual(record["dc_publisher"], "OLRC")
        self.assertEqual(record["dc_creator"], "SyntheticConverter 1.0")
        self.assertEqual(record["created"], "2025-01-06T12:30:45Z")
        self.assertIs(record["positive_law"], False)
        self.assertEqual(record["byte_length"], len(raw))
        self.assertEqual(record["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(record["duplicate_identifiers"], [])

        sec_ids = [s["identifier"] for s in record["sections"]]
        # TOC section 9999 and quotedContent inside <notes> must not leak.
        self.assertEqual(sec_ids, ["/us/usc/t26/s63", "/us/usc/t26/s1001", "/us/usc/t26/s7703"])

        s63 = record["sections"][0]
        self.assertEqual(s63["citation"], "26 U.S.C. § 63")
        self.assertEqual(s63["num"], "§ 63.")
        self.assertEqual(s63["heading"], "Synthetic taxable income")
        self.assertIsNotNone(s63["notes_sha256"])
        self.assertNotEqual(s63["sha256"], s63["statute_sha256"])

        sub_ids = [sub["identifier"] for sub in s63["subdivisions"]]
        self.assertEqual(
            sub_ids,
            [
                "/us/usc/t26/s63/a",
                "/us/usc/t26/s63/c",
                "/us/usc/t26/s63/c/2",
                "/us/usc/t26/s63/c/7",
                "/us/usc/t26/s63/c/7/A",
                "/us/usc/t26/s63/c/7/B",
            ],
        )
        sub_7a = next(sub for sub in s63["subdivisions"] if sub["identifier"] == "/us/usc/t26/s63/c/7/A")
        self.assertEqual(sub_7a["parent"], "/us/usc/t26/s63/c/7")
        self.assertEqual(sub_7a["kind"], "subparagraph")
        self.assertEqual(sub_7a["citation"], "26 U.S.C. § 63(c)(7)(A)")
        self.assertEqual(sub_7a["num"], "(A)")
        self.assertEqual(sub_7a["num_value"], "A")
        self.assertEqual(sub_7a["heading"], "Base amount")
        self.assertEqual(sub_7a["sha256"], sub_7a["own_sha256"])

        sub_c = next(sub for sub in s63["subdivisions"] if sub["identifier"] == "/us/usc/t26/s63/c")
        self.assertNotEqual(sub_c["sha256"], sub_c["own_sha256"])

        s1001 = record["sections"][1]
        self.assertIsNone(s1001["notes_sha256"])
        self.assertEqual(s1001["sha256"], s1001["statute_sha256"])

    def test_alphanumeric_and_deep_subdivision_citations(self):
        body = """
          <section identifier="/us/usc/t26/s1400Z-2">
            <num value="1400Z-2">§ 1400Z-2.</num>
            <heading>Synthetic opportunity zone</heading>
            <subsection identifier="/us/usc/t26/s1400Z-2/d">
              <num value="d">(d)</num>
              <paragraph identifier="/us/usc/t26/s1400Z-2/d/2">
                <num value="2">(2)</num>
                <subparagraph identifier="/us/usc/t26/s1400Z-2/d/2/D">
                  <num value="D">(D)</num>
                  <clause identifier="/us/usc/t26/s1400Z-2/d/2/D/i">
                    <num value="i">(i)</num>
                    <subclause identifier="/us/usc/t26/s1400Z-2/d/2/D/i/I">
                      <num value="I">(I)</num>
                      <item identifier="/us/usc/t26/s1400Z-2/d/2/D/i/I/aa">
                        <num value="aa">(aa)</num>
                        <content>Deepest synthetic rule.</content>
                      </item>
                    </subclause>
                  </clause>
                </subparagraph>
              </paragraph>
            </subsection>
          </section>
        """
        record = uslm.inspect_xml(build_uslm(pub_name="Annual-2024", body_xml=body))
        self.assertEqual(record["release_identifier"], "Annual-2024")
        self.assertEqual(record["sections"][0]["section"], "1400Z-2")
        self.assertEqual(record["sections"][0]["citation"], "26 U.S.C. § 1400Z-2")
        deepest = record["sections"][0]["subdivisions"][-1]
        self.assertEqual(deepest["kind"], "item")
        self.assertEqual(deepest["citation"], "26 U.S.C. § 1400Z-2(d)(2)(D)(i)(I)(aa)")

    def test_deterministic_digests_invariant_to_layout_volatile_attrs_and_prefixes(self):
        body_a = """
          <section identifier="/us/usc/t26/s1015" id="id_old_1" style="margin:0" class="indent0" pos="10">
            <num value="1015">§ 1015.</num>
            <heading>Synthetic gift basis</heading>
            <subsection identifier="/us/usc/t26/s1015/a" xml:id="old_xml_id" posCount="2">
              <num value="a">(a)</num>
              <content>Basis is carryover unless <ref href="/us/usc/t26/s1011">section 1011</ref> applies.</content>
            </subsection>
          </section>
        """
        body_b = (
            '<u:section class="indent2" id="id_new_999" identifier="/us/usc/t26/s1015" posText="p.412">'
            '<u:num value="1015">§ 1015.</u:num>'
            "<u:heading>Synthetic   gift\r\n  basis</u:heading>"
            '<!-- pagination comment -->'
            '<u:subsection id="regen_42" identifier="/us/usc/t26/s1015/a">'
            '<u:num value="a">(a)</u:num>'
            '<u:content>  Basis is <u:page identifier="/us/usc/t26/p412"/>carryover\n  unless '
            '<u:ref href="/us/usc/t26/s1011">section   1011</u:ref> applies.  </u:content>'
            "</u:subsection></u:section>"
        )
        raw_a = build_uslm(
            ns="http://xml.house.gov/schemas/uslm/1.0",
            pub_name="Online@118-274",
            body_xml=body_a,
        )
        raw_b = build_uslm(
            ns="http://xml.house.gov/schemas/uslm/2.0",
            prefix="u",
            pub_name="Online@119-120",
            body_xml=body_b,
        )
        rec_a = uslm.inspect_xml(raw_a)
        rec_b = uslm.inspect_xml(raw_b)

        self.assertNotEqual(rec_a["sha256"], rec_b["sha256"])
        self.assertEqual(rec_a["sections"][0]["sha256"], rec_b["sections"][0]["sha256"])
        self.assertEqual(rec_a["sections"][0]["statute_sha256"], rec_b["sections"][0]["statute_sha256"])
        self.assertEqual(
            rec_a["sections"][0]["subdivisions"][0]["sha256"],
            rec_b["sections"][0]["subdivisions"][0]["sha256"],
        )
        self.assertEqual(
            rec_a["sections"][0]["subdivisions"][0]["own_sha256"],
            rec_b["sections"][0]["subdivisions"][0]["own_sha256"],
        )

        diff = uslm.diff_releases(rec_a, rec_b)
        self.assertTrue(diff["raw_bytes_changed"])
        self.assertTrue(diff["release_changed"])
        self.assertEqual(diff["changed_sections"], [])
        self.assertEqual(diff["changed_subdivisions"], [])
        self.assertEqual(diff["summary"]["sections_unchanged"], 1)
        self.assertEqual(diff["summary"]["subdivisions_unchanged"], 1)

    def test_digests_sensitive_to_semantic_attributes_status_and_quoted_statutory_text(self):
        base_body = """
          <section identifier="/us/usc/t26/s1001">
            <num value="1001">§ 1001.</num>
            <subsection identifier="/us/usc/t26/s1001/a">
              <num value="a">(a)</num>
              <content>See <ref href="/us/usc/t26/s1011">section 1011</ref> and <quotedContent><paragraph><num value="1">(1)</num><content>quoted figure $100</content></paragraph></quotedContent>.</content>
            </subsection>
          </section>
        """
        base = uslm.inspect_xml(build_uslm(body_xml=base_body))
        base_sub = base["sections"][0]["subdivisions"][0]
        # Quoted paragraph inside <content>/<quotedContent> must not register as a live subdivision.
        self.assertEqual(len(base["sections"][0]["subdivisions"]), 1)

        variants = [
            ("href", base_body.replace("/us/usc/t26/s1011", "/us/usc/t26/s1012")),
            ("quoted_text", base_body.replace("$100", "$200")),
            ("status", base_body.replace('identifier="/us/usc/t26/s1001/a"', 'identifier="/us/usc/t26/s1001/a" status="repealed"')),
        ]
        for label, mutated_body in variants:
            with self.subTest(variant=label):
                mutated = uslm.inspect_xml(build_uslm(body_xml=mutated_body))
                mutated_sub = mutated["sections"][0]["subdivisions"][0]
                self.assertNotEqual(base_sub["sha256"], mutated_sub["sha256"])
                self.assertNotEqual(base_sub["own_sha256"], mutated_sub["own_sha256"])

    def test_diff_detects_non_statutory_tags_inside_quoted_content(self):
        body_a = """
          <section identifier="/us/usc/t26/s1001">
            <num value="1001">§ 1001.</num>
            <subsection identifier="/us/usc/t26/s1001/a">
              <num value="a">(a)</num>
              <content>Enacted amendment inserts <quotedContent><note topic="effective"><p>Applies to 2024.</p></note><sourceCredit>(Synthetic Pub. L. 118-001.)</sourceCredit></quotedContent>.</content>
            </subsection>
          </section>
        """
        body_b = body_a.replace("Applies to 2024.", "Applies to 2025.")
        rec_a = uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=body_a))
        rec_b = uslm.inspect_xml(build_uslm(pub_name="Online@119-120", body_xml=body_b))

        self.assertIsNone(rec_a["sections"][0]["notes_sha256"])
        self.assertIsNone(rec_b["sections"][0]["notes_sha256"])
        self.assertNotEqual(rec_a["sections"][0]["statute_sha256"], rec_b["sections"][0]["statute_sha256"])
        self.assertNotEqual(
            rec_a["sections"][0]["subdivisions"][0]["own_sha256"],
            rec_b["sections"][0]["subdivisions"][0]["own_sha256"],
        )

        diff = uslm.diff_releases(rec_a, rec_b)
        self.assertEqual(
            [(s["identifier"], s["change"], s["statute_changed"], s["notes_changed"]) for s in diff["changed_sections"]],
            [("/us/usc/t26/s1001", "modified", True, False)],
        )
        self.assertEqual(
            [(s["identifier"], s["change"], s["direct_change"]) for s in diff["changed_subdivisions"]],
            [("/us/usc/t26/s1001/a", "modified", True)],
        )

    def test_duplicate_identifiers_disambiguated_deterministically(self):
        body = """
          <section identifier="/us/usc/t26/s45">
            <num value="45">§ 45.</num>
            <subsection identifier="/us/usc/t26/s45/e">
              <num value="e">(e)</num>
              <paragraph identifier="/us/usc/t26/s45/e/1">
                <num value="1">(1)</num>
                <content>First enacted subsection (e).</content>
              </paragraph>
            </subsection>
            <subsection identifier="/us/usc/t26/s45/e">
              <num value="e">(e)</num>
              <paragraph identifier="/us/usc/t26/s45/e/1">
                <num value="1">(1)</num>
                <content>Second enacted subsection (e).</content>
              </paragraph>
            </subsection>
          </section>
        """
        rec_a = uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=body))
        self.assertEqual(rec_a["duplicate_identifiers"], ["/us/usc/t26/s45/e", "/us/usc/t26/s45/e/1"])
        subs = rec_a["sections"][0]["subdivisions"]
        self.assertEqual(
            [s["identifier"] for s in subs],
            [
                "/us/usc/t26/s45/e",
                "/us/usc/t26/s45/e/1",
                "/us/usc/t26/s45/e#2",
                "/us/usc/t26/s45/e/1#2",
            ],
        )
        self.assertEqual(subs[3]["parent"], "/us/usc/t26/s45/e#2")

        rec_b = uslm.inspect_xml(
            build_uslm(
                pub_name="Online@119-120",
                body_xml=body.replace("Second enacted subsection (e).", "Amended second subsection (e)."),
            )
        )
        diff = uslm.diff_releases(rec_a, rec_b)
        self.assertEqual(
            [(c["identifier"], c["direct_change"]) for c in diff["changed_subdivisions"]],
            [("/us/usc/t26/s45/e#2", False), ("/us/usc/t26/s45/e/1#2", True)],
        )

    def test_utf8_bom_preserves_raw_bytes_and_canonical_digests(self):
        plain = build_uslm(pub_name="Online@118-274", body_xml=SYNTHETIC_EDITION_A_BODY)
        with_bom = b"\xef\xbb\xbf" + plain
        rec_plain = uslm.inspect_xml(plain)
        rec_bom = uslm.inspect_xml(with_bom)
        self.assertEqual(rec_bom["byte_length"], len(with_bom))
        self.assertEqual(rec_bom["sha256"], hashlib.sha256(with_bom).hexdigest())
        self.assertEqual(rec_bom["sections"], rec_plain["sections"])


class TestUSLMDiffAndVerify(unittest.TestCase):
    def test_diff_distinguishes_direct_propagated_and_notes_only_changes(self):
        rec_a = uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=SYNTHETIC_EDITION_A_BODY))
        rec_b = uslm.inspect_xml(build_uslm(pub_name="Online@119-120", body_xml=SYNTHETIC_EDITION_B_BODY))
        diff = uslm.diff_releases(rec_a, rec_b)

        self.assertEqual(diff["before"]["release_identifier"], "118-274")
        self.assertEqual(diff["after"]["release_identifier"], "119-120")
        self.assertEqual(
            diff["summary"],
            {
                "sections_added": 0,
                "sections_removed": 0,
                "sections_statute_changed": 1,
                "sections_notes_only_changed": 1,
                "sections_unchanged": 1,
                "subdivisions_added": 0,
                "subdivisions_removed": 0,
                "subdivisions_modified": 3,
                "subdivisions_notes_only_changed": 0,
                "subdivisions_direct_changed": 1,
                "subdivisions_unchanged": 6,
            },
        )

        self.assertEqual(
            [(s["identifier"], s["change"], s["statute_changed"], s["notes_changed"]) for s in diff["changed_sections"]],
            [
                ("/us/usc/t26/s63", "modified", True, True),
                ("/us/usc/t26/s7703", "notes_only", False, True),
            ],
        )
        self.assertEqual(
            [(s["identifier"], s["change"], s["direct_change"]) for s in diff["changed_subdivisions"]],
            [
                ("/us/usc/t26/s63/c", "modified", False),
                ("/us/usc/t26/s63/c/7", "modified", False),
                ("/us/usc/t26/s63/c/7/A", "modified", True),
            ],
        )

    def test_diff_added_removed_reordered_and_subdivision_notes_only(self):
        body_a = """
          <section identifier="/us/usc/t26/s63">
            <num value="63">§ 63.</num>
            <subsection identifier="/us/usc/t26/s63/c">
              <num value="c">(c)</num>
              <paragraph identifier="/us/usc/t26/s63/c/1">
                <num value="1">(1)</num>
                <content>Paragraph one.</content>
                <note topic="editorial"><p>Subdivision note v1.</p></note>
              </paragraph>
              <paragraph identifier="/us/usc/t26/s63/c/2">
                <num value="2">(2)</num>
                <content>Paragraph two.</content>
              </paragraph>
            </subsection>
          </section>
          <section identifier="/us/usc/t26/s99">
            <num value="99">§ 99.</num>
            <subsection identifier="/us/usc/t26/s99/a">
              <num value="a">(a)</num>
              <content>Soon removed section.</content>
            </subsection>
          </section>
        """
        body_b = """
          <section identifier="/us/usc/t26/s63">
            <num value="63">§ 63.</num>
            <subsection identifier="/us/usc/t26/s63/c">
              <num value="c">(c)</num>
              <paragraph identifier="/us/usc/t26/s63/c/1">
                <num value="1">(1)</num>
                <content>Paragraph one.</content>
                <note topic="editorial"><p>Subdivision note v2.</p></note>
              </paragraph>
              <paragraph identifier="/us/usc/t26/s63/c/3">
                <num value="3">(3)</num>
                <content>Paragraph three added.</content>
              </paragraph>
              <continuation>Added flush continuation.</continuation>
            </subsection>
          </section>
          <section identifier="/us/usc/t26/s100">
            <num value="100">§ 100.</num>
            <subsection identifier="/us/usc/t26/s100/a">
              <num value="a">(a)</num>
              <content>Newly added section.</content>
            </subsection>
          </section>
        """
        rec_a = uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=body_a))
        rec_b = uslm.inspect_xml(build_uslm(pub_name="Online@119-120", body_xml=body_b))
        diff = uslm.diff_releases(rec_a, rec_b)

        self.assertEqual(
            [(s["identifier"], s["change"]) for s in diff["changed_sections"]],
            [
                ("/us/usc/t26/s63", "modified"),
                ("/us/usc/t26/s99", "removed"),
                ("/us/usc/t26/s100", "added"),
            ],
        )
        self.assertEqual(
            [(s["identifier"], s["change"], s["direct_change"], s["notes_changed"]) for s in diff["changed_subdivisions"]],
            [
                ("/us/usc/t26/s63/c", "modified", True, False),
                ("/us/usc/t26/s63/c/1", "notes_only", False, True),
                ("/us/usc/t26/s63/c/2", "removed", True, False),
                ("/us/usc/t26/s63/c/3", "added", True, False),
                ("/us/usc/t26/s99/a", "removed", True, False),
                ("/us/usc/t26/s100/a", "added", True, False),
            ],
        )
        self.assertEqual(diff["summary"]["sections_added"], 1)
        self.assertEqual(diff["summary"]["sections_removed"], 1)
        self.assertEqual(diff["summary"]["subdivisions_notes_only_changed"], 1)

    def test_own_sha256_and_notes_preserve_list_items_and_unnumbered_levels(self):
        # 1A: <content><list><item> inside a subdivision is owned by the subdivision.
        list_body_a = """
          <section identifier="/us/usc/t26/s63">
            <num value="63">§ 63.</num>
            <subsection identifier="/us/usc/t26/s63/c">
              <num value="c">(c)</num>
              <content><list><item>Rule 1: $100</item></list></content>
            </subsection>
          </section>
        """
        list_body_b = list_body_a.replace("$100", "$500")
        diff_list = uslm.diff_releases(
            uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=list_body_a)),
            uslm.inspect_xml(build_uslm(pub_name="Online@119-120", body_xml=list_body_b)),
        )
        self.assertEqual(diff_list["summary"]["subdivisions_direct_changed"], 1)
        self.assertEqual(len(diff_list["changed_subdivisions"]), 1)
        self.assertTrue(diff_list["changed_subdivisions"][0]["direct_change"])

        # 1B: unnumbered <level> text stays in parent own_sha256 while numbered children stay excluded.
        level_body_a = """
          <section identifier="/us/usc/t26/s63">
            <num value="63">§ 63.</num>
            <subsection identifier="/us/usc/t26/s63/c">
              <num value="c">(c)</num>
              <level>
                <content>Unnumbered flush amount $100.</content>
                <paragraph identifier="/us/usc/t26/s63/c/1">
                  <num value="1">(1)</num>
                  <content>Numbered child amount $10.</content>
                </paragraph>
              </level>
            </subsection>
          </section>
        """
        level_parent_edit = level_body_a.replace("$100", "$500")
        diff_level_parent = uslm.diff_releases(
            uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=level_body_a)),
            uslm.inspect_xml(build_uslm(pub_name="Online@119-120", body_xml=level_parent_edit)),
        )
        self.assertEqual(diff_level_parent["summary"]["subdivisions_direct_changed"], 1)
        self.assertEqual(
            [(c["identifier"], c["direct_change"]) for c in diff_level_parent["changed_subdivisions"]],
            [("/us/usc/t26/s63/c", True)],
        )

        level_child_edit = level_body_a.replace("$10.", "$20.")
        diff_level_child = uslm.diff_releases(
            uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=level_body_a)),
            uslm.inspect_xml(build_uslm(pub_name="Online@119-120", body_xml=level_child_edit)),
        )
        self.assertEqual(diff_level_child["summary"]["subdivisions_direct_changed"], 1)
        self.assertEqual(
            [(c["identifier"], c["direct_change"]) for c in diff_level_child["changed_subdivisions"]],
            [("/us/usc/t26/s63/c", False), ("/us/usc/t26/s63/c/1", True)],
        )

        # 1C: notes inside an unnumbered <level> belong to the parent subdivision's notes_sha256.
        note_body_a = """
          <section identifier="/us/usc/t26/s63">
            <num value="63">§ 63.</num>
            <subsection identifier="/us/usc/t26/s63/c">
              <num value="c">(c)</num>
              <level>
                <content>Stable flush text.</content>
                <note><p>Note v1</p></note>
              </level>
            </subsection>
          </section>
        """
        note_body_b = note_body_a.replace("Note v1", "Note v2")
        diff_note = uslm.diff_releases(
            uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=note_body_a)),
            uslm.inspect_xml(build_uslm(pub_name="Online@119-120", body_xml=note_body_b)),
        )
        self.assertEqual(diff_note["summary"]["subdivisions_notes_only_changed"], 1)
        self.assertEqual(
            [(c["identifier"], c["change"], c["notes_changed"]) for c in diff_note["changed_subdivisions"]],
            [("/us/usc/t26/s63/c", "notes_only", True)],
        )

    def test_section_filter_and_mismatched_scope_rejection(self):
        raw_a = build_uslm(pub_name="Online@118-274", body_xml=SYNTHETIC_EDITION_A_BODY)
        raw_b = build_uslm(pub_name="Online@119-120", body_xml=SYNTHETIC_EDITION_B_BODY)

        filtered_a = uslm.inspect_xml(raw_a, sections=["/us/usc/t26/s63", "7703"])
        filtered_b = uslm.inspect_xml(raw_b, sections=["63", "7703"])
        full_b = uslm.inspect_xml(raw_b)

        self.assertEqual(filtered_a["section_filter"], ["63", "7703"])
        self.assertEqual([s["section"] for s in filtered_a["sections"]], ["63", "7703"])

        # Same filter scope succeeds.
        diff = uslm.diff_releases(filtered_a, filtered_b)
        self.assertEqual(diff["section_filter"], ["63", "7703"])
        self.assertEqual(len(diff["changed_sections"]), 2)

        # Narrower explicit section subset succeeds.
        narrow = uslm.diff_releases(filtered_a, full_b, sections=["63"])
        self.assertEqual([s["section"] for s in narrow["changed_sections"]], ["63"])

        # Mismatched manifest filters without explicit --section must fail closed.
        with self.assertRaisesRegex(ValueError, "mismatched section_filter"):
            uslm.diff_releases(filtered_a, full_b)

        # Requesting a section not present in a manifest's filter must fail closed.
        with self.assertRaisesRegex(ValueError, "not covered by manifest section_filter"):
            uslm.diff_releases(filtered_a, full_b, sections=["1001"])

        # Bare string/bytes or non-string section filters must fail closed.
        for bad_filter in ("63", b"63", 63, [63], {"63": True}):
            with self.subTest(bad_filter=bad_filter):
                with self.assertRaises(ValueError):
                    uslm.inspect_xml(raw_a, sections=bad_filter)
        bad_manifest = dict(filtered_a, section_filter="63")
        with self.assertRaisesRegex(ValueError, "section_filter"):
            uslm.verify_manifest(bad_manifest, raw_a)
        with self.assertRaisesRegex(ValueError, "section_filter"):
            uslm.diff_releases(bad_manifest, bad_manifest)

    def test_verify_raw_and_wrapped_manifests_and_detect_drift(self):
        raw = build_uslm(pub_name="Online@118-274", body_xml=SYNTHETIC_EDITION_A_BODY)
        record = uslm.inspect_xml(raw, sections=["63"])
        wrapped = {
            "retrieved_on": "2026-11-29",
            "review_scope": "26 U.S.C. § 63(c)(7)",
            "applicability_review": {"status": "pending", "effective_from": None, "effective_until": None},
            "source": record,
        }

        self.assertEqual(uslm.verify_manifest(record, raw), record)
        self.assertEqual(uslm.verify_manifest(wrapped, raw), record)

        tampered_raw = raw.replace(b"$12,000", b"$12,001")
        with self.assertRaisesRegex(ValueError, "section:/us/usc/t26/s63"):
            uslm.verify_manifest(wrapped, tampered_raw)

        for bad_date in ("not-a-date", "20261201", "20261201T0", 20261129):
            with self.subTest(bad_date=bad_date):
                bad_date_wrapped = dict(wrapped, retrieved_on=bad_date)
                with self.assertRaises(ValueError):
                    uslm.verify_manifest(bad_date_wrapped, raw)

        # Variable-length RFC 3339 fractional seconds remain accepted across Python 3.8+.
        nano_raw = build_uslm(
            pub_name="Online@118-274",
            created="2025-01-06T08:15:00.123456789Z",
            body_xml=SYNTHETIC_EDITION_A_BODY,
        )
        nano_record = uslm.inspect_xml(nano_raw, sections=["63"])
        self.assertEqual(nano_record["created"], "2025-01-06T08:15:00.123456789Z")

    def test_verify_and_diff_reject_malformed_manifest_records_before_comparison(self):
        raw = build_uslm(pub_name="Online@118-274", body_xml=SYNTHETIC_EDITION_A_BODY)
        valid = uslm.inspect_xml(raw, sections=["63"])

        def clone() -> dict:
            return json.loads(json.dumps(valid))

        cases: list[tuple[str, object, str]] = []

        # Wrapped / top-level shape errors.
        cases.append(("non_dict_manifest", ["not", "an", "object"], "JSON object"))
        cases.append(("non_dict_wrapped_source", {"retrieved_on": "2026-11-29", "source": "bad"}, "source"))
        bad_bool_schema = clone()
        bad_bool_schema["schema"] = True
        cases.append(("bool_schema", bad_bool_schema, "schema-1"))
        bad_bool_bytes = clone()
        bad_bool_bytes["byte_length"] = True
        cases.append(("bool_byte_length", bad_bool_bytes, "byte_length"))
        missing_sections = clone()
        del missing_sections["sections"]
        cases.append(("missing_sections", missing_sections, "sections"))
        null_sections = clone()
        null_sections["sections"] = None
        cases.append(("null_sections", null_sections, "sections"))

        # Section record shape errors (would previously raise TypeError/KeyError).
        non_dict_sec = clone()
        non_dict_sec["sections"] = ["not-a-section-object"]
        cases.append(("non_dict_section", non_dict_sec, r"sections\[0\]"))
        sec_missing_id = clone()
        del sec_missing_id["sections"][0]["identifier"]
        cases.append(("section_missing_identifier", sec_missing_id, "identifier"))
        sec_unhashable_id = clone()
        sec_unhashable_id["sections"][0]["identifier"] = ["/us/usc/t26/s63"]
        cases.append(("section_unhashable_identifier", sec_unhashable_id, "identifier"))
        sec_dup_id = clone()
        sec_dup_id["sections"].append(json.loads(json.dumps(sec_dup_id["sections"][0])))
        cases.append(("duplicate_section_identifier", sec_dup_id, "duplicate section"))
        sec_bad_notes = clone()
        sec_bad_notes["sections"][0]["notes_sha256"] = 123
        cases.append(("section_non_string_notes_sha256", sec_bad_notes, "notes_sha256"))
        sec_null_subs = clone()
        sec_null_subs["sections"][0]["subdivisions"] = None
        cases.append(("section_null_subdivisions", sec_null_subs, "subdivisions"))

        # Subdivision/subsection record shape errors.
        non_dict_sub = clone()
        non_dict_sub["sections"][0]["subdivisions"] = ["not-a-subdivision-object"]
        cases.append(("non_dict_subdivision", non_dict_sub, r"subdivision\[0\]"))
        sub_missing_id = clone()
        del sub_missing_id["sections"][0]["subdivisions"][0]["identifier"]
        cases.append(("subdivision_missing_identifier", sub_missing_id, "identifier"))
        sub_unhashable_id = clone()
        sub_unhashable_id["sections"][0]["subdivisions"][0]["identifier"] = ["/us/usc/t26/s63/a"]
        cases.append(("subdivision_unhashable_identifier", sub_unhashable_id, "identifier"))
        sub_missing_own = clone()
        del sub_missing_own["sections"][0]["subdivisions"][0]["own_sha256"]
        cases.append(("subdivision_missing_own_sha256", sub_missing_own, "own_sha256"))
        sub_missing_notes_key = clone()
        del sub_missing_notes_key["sections"][0]["subdivisions"][0]["notes_sha256"]
        cases.append(("subdivision_missing_notes_sha256", sub_missing_notes_key, "notes_sha256"))
        sub_bad_notes = clone()
        sub_bad_notes["sections"][0]["subdivisions"][0]["notes_sha256"] = 42
        cases.append(("subdivision_non_string_notes_sha256", sub_bad_notes, "notes_sha256"))
        sub_dup_id = clone()
        sub_dup_id["sections"][0]["subdivisions"].append(
            json.loads(json.dumps(sub_dup_id["sections"][0]["subdivisions"][0]))
        )
        cases.append(("duplicate_subdivision_identifier", sub_dup_id, "duplicate subdivision"))

        for label, malformed, pattern in cases:
            with self.subTest(case=label):
                # Validate shape before XML inspection or field comparison.
                with patch.object(uslm, "inspect_xml", side_effect=AssertionError("must validate before inspecting XML")):
                    with self.assertRaisesRegex(ValueError, pattern):
                        uslm.verify_manifest(malformed, raw)
                with self.assertRaisesRegex(ValueError, pattern):
                    uslm.diff_releases(malformed, valid)

        # CLI verify exits non-zero with normal validation error and no traceback on malformed records.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            xml_path = root / "usc26.xml"
            xml_path.write_bytes(raw)
            manifest_path = root / "malformed-manifest.json"
            manifest_path.write_text(json.dumps(sub_missing_id), encoding="utf-8")
            repo_root = Path(__file__).resolve().parent.parent
            proc = subprocess.run(
                [sys.executable, str(repo_root / "scripts" / "uslm.py"), "verify", str(manifest_path), "--file", str(xml_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("uslm:", proc.stderr)
            self.assertIn("subdivision[0]", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

    def test_diff_detects_reordered_subdivisions_and_section_repeal(self):
        body_a = """
          <section identifier="/us/usc/t26/s70">
            <num value="70">§ 70.</num>
            <heading>Synthetic ordering and repeal</heading>
            <subsection identifier="/us/usc/t26/s70/a">
              <num value="a">(a)</num>
              <paragraph identifier="/us/usc/t26/s70/a/1">
                <num value="1">(1)</num>
                <content>Clause alpha.</content>
              </paragraph>
              <paragraph identifier="/us/usc/t26/s70/a/2">
                <num value="2">(2)</num>
                <content>Clause beta.</content>
              </paragraph>
            </subsection>
          </section>
          <section identifier="/us/usc/t26/s71">
            <num value="71">§ 71.</num>
            <heading>Synthetic active section</heading>
            <content>Active statutory rule.</content>
          </section>
        """
        body_b = """
          <section identifier="/us/usc/t26/s70">
            <num value="70">§ 70.</num>
            <heading>Synthetic ordering and repeal</heading>
            <subsection identifier="/us/usc/t26/s70/a">
              <num value="a">(a)</num>
              <paragraph identifier="/us/usc/t26/s70/a/2">
                <num value="2">(2)</num>
                <content>Clause beta.</content>
              </paragraph>
              <paragraph identifier="/us/usc/t26/s70/a/1">
                <num value="1">(1)</num>
                <content>Clause alpha.</content>
              </paragraph>
            </subsection>
          </section>
          <section identifier="/us/usc/t26/s71" status="repealed">
            <num value="71">§ 71.</num>
            <heading>[Repealed]</heading>
          </section>
        """
        rec_a = uslm.inspect_xml(build_uslm(pub_name="Online@118-274", body_xml=body_a))
        rec_b = uslm.inspect_xml(build_uslm(pub_name="Online@119-120", body_xml=body_b))
        self.assertEqual(rec_b["sections"][1]["status"], "repealed")

        diff = uslm.diff_releases(rec_a, rec_b)
        self.assertEqual(
            [(s["identifier"], s["change"]) for s in diff["changed_sections"]],
            [("/us/usc/t26/s70", "modified"), ("/us/usc/t26/s71", "modified")],
        )
        # Reordering (1) and (2) modifies parent (a) without mutating either child's own digest.
        self.assertEqual(
            [(s["identifier"], s["change"], s["direct_change"]) for s in diff["changed_subdivisions"]],
            [("/us/usc/t26/s70/a", "modified", False)],
        )


class TestUSLMValidationAndSecurity(unittest.TestCase):
    def test_rejects_dtd_and_entity_declarations(self):
        dtd_xml = b'<?xml version="1.0"?><!DOCTYPE uscDoc [<!ENTITY x "boom">]><uscDoc xmlns="http://xml.house.gov/schemas/uslm/1.0">&x;</uscDoc>'
        with self.assertRaisesRegex(ValueError, "DTD and entity"):
            uslm.inspect_xml(dtd_xml)

    def test_rejects_size_and_depth_limits(self):
        raw = build_uslm(body_xml=SYNTHETIC_EDITION_A_BODY)
        with self.assertRaisesRegex(ValueError, "maximum allowed size"):
            uslm.parse_xml(raw, max_bytes=32)

        deep = b"<a>" * 30 + b"x" + b"</a>" * 30
        with self.assertRaisesRegex(ValueError, "maximum allowed depth"):
            uslm.parse_xml(deep, max_depth=10)

    def test_rejects_misidentified_and_malformed_releases(self):
        cases = [
            ("empty", b""),
            ("malformed_xml", b"<uscDoc"),
            ("wrong_namespace", build_uslm(ns="http://example.invalid/xml")),
            ("wrong_title", build_uslm(title="29")),
            ("mismatched_doc_number", build_uslm(title="26", doc_number="29")),
            ("mismatched_inner_title_id", build_uslm(title="26", title_attr_id="/us/usc/t29")),
            ("missing_pub_name", build_uslm(pub_name=None)),
            ("malformed_pub_name", build_uslm(pub_name="Online@")),
            ("bad_created", build_uslm(created="not-an-iso-timestamp")),
            ("bad_positive_law", build_uslm(positive_law="maybe")),
            ("wrong_dc_type", build_uslm(dc_type="Bill")),
            (
                "section_missing_identifier",
                build_uslm(body_xml="<section><num value='1'>§ 1.</num></section>"),
            ),
            (
                "section_wrong_title",
                build_uslm(body_xml='<section identifier="/us/usc/t29/s1"><num value="1">§ 1.</num></section>'),
            ),
            (
                "subdivision_wrong_section",
                build_uslm(
                    body_xml=(
                        '<section identifier="/us/usc/t26/s63">'
                        '<subsection identifier="/us/usc/t26/s64/a"><num value="a">(a)</num></subsection>'
                        "</section>"
                    )
                ),
            ),
            (
                "numbered_subdivision_missing_identifier",
                build_uslm(
                    body_xml=(
                        '<section identifier="/us/usc/t26/s63">'
                        '<subsection><num value="a">(a)</num><content>No identifier.</content></subsection>'
                        "</section>"
                    )
                ),
            ),
        ]
        for label, payload in cases:
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    uslm.inspect_xml(payload)

    def test_rejects_diff_across_different_titles(self):
        t26 = uslm.inspect_xml(build_uslm(title="26"), expected_title="26")
        t29 = uslm.inspect_xml(build_uslm(title="29"), expected_title="29")
        with self.assertRaisesRegex(ValueError, "different titles"):
            uslm.diff_releases(t26, t29)

    def test_rejects_non_regular_file_and_oversized_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "regular file"):
                uslm.inspect_file(root)
            fifo = root / "stream.xml"
            os.mkfifo(fifo)
            with self.assertRaisesRegex(ValueError, "regular file"):
                uslm.inspect_file(fifo)
            sample = root / "usc26.xml"
            sample.write_bytes(build_uslm(body_xml=SYNTHETIC_EDITION_A_BODY))
            with patch.object(uslm, "MAX_XML_BYTES", 16), self.assertRaisesRegex(ValueError, "size limit"):
                uslm.inspect_file(sample)


class TestUSLMCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.xml_a = self.root / "usc26-a.xml"
        self.xml_b = self.root / "usc26-b.xml"
        self.xml_a.write_bytes(build_uslm(pub_name="Online@118-274", body_xml=SYNTHETIC_EDITION_A_BODY))
        self.xml_b.write_bytes(build_uslm(pub_name="Online@119-120", body_xml=SYNTHETIC_EDITION_B_BODY))

    def _run_main(self, argv):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = uslm.main(argv)
        return code, buf.getvalue()

    def test_cli_inspect_verify_and_diff_xml_and_json(self):
        code, inspect_out = self._run_main(["inspect", str(self.xml_a), "--section", "63", "--section", "7703"])
        self.assertEqual(code, 0)
        manifest_a = json.loads(inspect_out)
        self.assertEqual(manifest_a["release_identifier"], "118-274")

        manifest_a_path = self.root / "manifest-a.json"
        manifest_a_path.write_text(
            json.dumps({"retrieved_on": "2026-11-29", "source": manifest_a}, indent=2),
            encoding="utf-8",
        )

        code, verify_out = self._run_main(["verify", str(manifest_a_path), "--file", str(self.xml_a)])
        self.assertEqual(code, 0)
        self.assertIn("verified Online@118-274", verify_out)

        code, xml_diff_out = self._run_main(
            ["diff", str(self.xml_a), str(self.xml_b), "--section", "63", "--section", "7703"]
        )
        self.assertEqual(code, 0)
        xml_diff = json.loads(xml_diff_out)

        # Diffing a wrapped JSON manifest directly against a newer XML file matches XML-vs-XML.
        code, mixed_diff_out = self._run_main(
            ["diff", str(manifest_a_path), str(self.xml_b), "--section", "63", "--section", "7703"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(mixed_diff_out), xml_diff)

    def test_cli_script_exits_nonzero_on_mismatch(self):
        manifest_path = self.root / "manifest.json"
        manifest = uslm.inspect_file(self.xml_a)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

        repo_root = Path(__file__).resolve().parent.parent
        proc = subprocess.run(
            [sys.executable, str(repo_root / "scripts" / "uslm.py"), "verify", str(manifest_path), "--file", str(self.xml_b)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("uslm:", proc.stderr)
        self.assertIn("doc_publication_name", proc.stderr)
