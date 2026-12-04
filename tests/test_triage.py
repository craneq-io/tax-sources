from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from scripts import triage, uslm
from tests.test_uslm import (
    SYNTHETIC_EDITION_A_BODY,
    SYNTHETIC_EDITION_B_BODY,
    build_uslm,
)


def make_links_tsv(rows: list[tuple[str, str]]) -> str:
    return "".join(f"{url}\t{label}\n" for url, label in rows)


def make_status_entry(
    links_content: str,
    *,
    project: str = triage.DEFAULT_PROJECT,
    module: str = triage.DEFAULT_MODULE,
    shape: str = "links",
    versions: int = 1,
    fresh_as_of: str = "2026-12-01T02:00:00Z",
    changed_since: str = "2026-12-01T02:00:00Z",
    stale: bool = False,
    errors: list[str] | None = None,
    sha_override: str | None = None,
    bytes_override: int | None = None,
) -> dict:
    raw = links_content.encode("utf-8")
    return {
        "project": project,
        "name": module,
        "source": "https://uscode.house.gov/download/download.shtml",
        "uri": f"tided://{project}/{module}/index",
        "shape": shape,
        "schedule": "24h",
        "versions": versions,
        "fresh_as_of": fresh_as_of,
        "changed_since": changed_since,
        "stale": stale,
        "last_attempt": fresh_as_of,
        "next_attempt": "",
        "content_sha256": hashlib.sha256(raw).hexdigest() if sha_override is None else sha_override,
        "bytes": len(raw) if bytes_override is None else bytes_override,
        "errors": [] if errors is None else list(errors),
    }


def make_read_envelope(
    links_content: str,
    status_entry: dict,
    *,
    truncated: bool = False,
    refused: str = "",
    stale: bool = False,
    errors: list[str] | None = None,
    uri_override: str | None = None,
) -> dict:
    raw = links_content.encode("utf-8")
    env = {
        "uri": status_entry["uri"] if uri_override is None else uri_override,
        "fresh_as_of": status_entry["fresh_as_of"],
        "changed_since": status_entry["changed_since"],
        "stale": stale,
        "bytes": len(raw),
        "tokens_estimate": (len(raw) + 3) // 4,
        "truncated": truncated,
        "content": links_content,
    }
    if refused:
        env["refused"] = refused
    if errors:
        env["errors"] = list(errors)
    return env


SYNTHETIC_LINKS_ROWS = [
    (
        "https://uscode.house.gov/download/releasepoints/us/pl/119/120/xml_usc26@119-120.zip",
        "Title 26 XML release 119-120",
    ),
    (
        "https://uscode.house.gov/download/releasepoints/us/pl/119/120/xml_usc29@119-120.zip",
        "Title 29 XML release 119-120",
    ),
    (
        "https://uscode.house.gov/download/releasepoints/us/pl/119/120/xml_usc260@119-120.zip",
        "Title 260 synthetic unrelated release",
    ),
    (
        "https://uscode.house.gov/download/download.shtml",
        "U.S. Code Downloads Home",
    ),
]


class TestTriageStatusAndLinks(unittest.TestCase):
    def test_parses_status_envelope_tsv_and_filters_title26_links(self):
        tsv = make_links_tsv(SYNTHETIC_LINKS_ROWS)
        entry = make_status_entry(tsv)
        status_raw = json.dumps([entry]).encode("utf-8")
        envelope_raw = json.dumps(make_read_envelope(tsv, entry)).encode("utf-8")

        validated = triage.validate_status_entry(triage.parse_status_entries(status_raw))
        self.assertEqual(validated["content_sha256"], hashlib.sha256(tsv.encode("utf-8")).hexdigest())

        content_from_env = triage.extract_links_content(envelope_raw, validated)
        content_from_tsv = triage.extract_links_content(tsv.encode("utf-8"), validated)
        self.assertEqual(content_from_env, tsv)
        self.assertEqual(content_from_tsv, tsv)

        parsed = triage.parse_links_tsv(content_from_env)
        self.assertEqual(len(parsed), 4)
        matched = triage.extract_title_uslm_links(parsed, title="26")
        self.assertEqual(
            matched,
            [
                {
                    "url": "https://uscode.house.gov/download/releasepoints/us/pl/119/120/xml_usc26@119-120.zip",
                    "label": "Title 26 XML release 119-120",
                }
            ],
        )

    def test_fail_closed_on_unhealthy_and_tampered_feeds(self):
        tsv = make_links_tsv(SYNTHETIC_LINKS_ROWS)
        healthy = make_status_entry(tsv)

        bad_entries = [
            ("stale", make_status_entry(tsv, stale=True)),
            ("errors", make_status_entry(tsv, errors=["fetch failed: 503"])),
            ("zero_versions", make_status_entry(tsv, versions=0)),
            ("wrong_shape", make_status_entry(tsv, shape="page")),
            ("empty_sha", make_status_entry(tsv, sha_override="")),
            ("bad_sha", make_status_entry(tsv, sha_override="not-hex")),
            ("bad_timestamp", make_status_entry(tsv, fresh_as_of="not-a-timestamp")),
        ]
        for label, bad_entry in bad_entries:
            with self.subTest(case=label):
                with self.assertRaises(ValueError):
                    triage.validate_status_entry([bad_entry])

        with self.assertRaisesRegex(ValueError, "not found"):
            triage.validate_status_entry([])

        # Tampered content must fail SHA-256 verification.
        tampered = tsv.replace("119-120", "119-121")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            triage.extract_links_content(
                tampered,
                make_status_entry(tsv, bytes_override=len(tampered.encode("utf-8"))),
            )

        # Budget-refused, truncated, stale, or mismatched-URI read envelopes fail closed.
        bad_envelopes = [
            ("refused", make_read_envelope(tsv, healthy, refused="tokens_per_day")),
            ("truncated", make_read_envelope(tsv, healthy, truncated=True)),
            ("env_stale", make_read_envelope(tsv, healthy, stale=True)),
            ("env_errors", make_read_envelope(tsv, healthy, errors=["timeout"])),
            ("uri_mismatch", make_read_envelope(tsv, healthy, uri_override="tided://other/mod/index")),
        ]
        for label, env in bad_envelopes:
            with self.subTest(envelope=label):
                with self.assertRaises(ValueError):
                    triage.extract_links_content(json.dumps(env), healthy)

        # Index with zero Title 26 links fails closed.
        other_only = make_links_tsv([SYNTHETIC_LINKS_ROWS[1], SYNTHETIC_LINKS_ROWS[3]])
        with self.assertRaisesRegex(ValueError, "no official Title 26 USLM release links"):
            triage.extract_title_uslm_links(triage.parse_links_tsv(other_only), title="26")

    def test_rejects_unapproved_origins_and_paths_while_keeping_official_fixture_passing(self):
        unapproved_links = [
            ("external_host", "https://mirror.example.invalid/download/releasepoints/us/pl/119/120/xml_usc26@119-120.zip"),
            ("lookalike_suffix", "https://uscode.house.gov.evil.invalid/download/usc26.xml"),
            ("http_scheme", "http://uscode.house.gov/download/usc26.xml"),
            ("userinfo_spoof", "https://uscode.house.gov@evil.invalid/download/usc26.xml"),
            ("non_default_port", "https://uscode.house.gov:8443/download/usc26.xml"),
            ("unexpected_path", "https://uscode.house.gov/other/usc26.xml"),
            ("dotdot_traversal", "https://uscode.house.gov/download/../other/usc26.xml"),
            ("encoded_traversal", "https://uscode.house.gov/download/%2e%2e/other/usc26.xml"),
            ("double_encoded_traversal", "https://uscode.house.gov/download/%252e%252e/other/usc26.xml"),
            ("double_encoded_slash", "https://uscode.house.gov/download/a%252fb/usc26.xml"),
            ("triple_encoded_traversal", "https://uscode.house.gov/download/%25252e%25252e/other/usc26.xml"),
            ("split_percent_traversal", "https://uscode.house.gov/download/%2%352e%2%352e/other/usc26.xml"),
            ("encoded_slash", "https://uscode.house.gov/download/release%2f..%2fother/usc26.xml"),
            ("semicolon_dotdot", "https://uscode.house.gov/download/..;/other/usc26.xml"),
            ("encoded_semicolon_dotdot", "https://uscode.house.gov/download/%2e%2e;/other/usc26.xml"),
            ("encoded_crlf", "https://uscode.house.gov/download/foo%0d%0a/usc26.xml"),
            ("non_ascii_bidi", "https://uscode.house.gov/download/\u202e/usc26.xml"),
            ("bare_query", "https://uscode.house.gov/download/usc26.xml?"),
            ("bare_fragment", "https://uscode.house.gov/download/usc26.xml#"),
            ("query_smuggling", "https://uscode.house.gov/download/usc26.xml?next=https://evil.invalid"),
            ("govinfo_wrong_path", "https://www.govinfo.gov/app/collection/USCODE/usc26.xml"),
        ]
        for label, bad_url in unapproved_links:
            with self.subTest(case=label):
                rows = [{"url": bad_url, "label": "Title 26 XML release 119-120"}]
                with self.assertRaisesRegex(ValueError, "no official Title 26 USLM release links"):
                    triage.extract_title_uslm_links(rows, title="26")
                with self.assertRaisesRegex(ValueError, "no official Title 26 USLM release links"):
                    triage.extract_title_uslm_links(rows, title="26", link_pattern=r"usc26")

        with self.assertRaisesRegex(ValueError, "invalid link_pattern"):
            triage.extract_title_uslm_links(
                [{"url": "https://uscode.house.gov/download/usc26.xml", "label": "XML"}],
                title="26",
                link_pattern="[unterminated",
            )

        # Mixed index admits only the supported official HTTPS origin and expected path.
        official_olrc = {
            "url": "https://uscode.house.gov/download/releasepoints/us/pl/119/120/xml_usc26@119-120.zip",
            "label": "Title 26 XML release 119-120",
        }
        official_govinfo = {
            "url": "https://www.govinfo.gov/bulkdata/USCODE/2024/title26/xml_usc26@118-274.zip",
            "label": "Title 26 XML bulk archive",
        }
        mixed = [
            official_olrc,
            official_govinfo,
            {
                "url": "https://mirror.example.invalid/download/releasepoints/us/pl/119/120/xml_usc26@119-120.zip",
                "label": "Title 26 XML mirror",
            },
            {
                "url": "http://uscode.house.gov/download/usc26.xml",
                "label": "Title 26 XML insecure",
            },
        ]
        matched = triage.extract_title_uslm_links(mixed, title="26")
        self.assertEqual(matched, [official_olrc, official_govinfo])

        # Status entry with an unapproved discovery source origin fails closed.
        bad_source_entry = make_status_entry(make_links_tsv(SYNTHETIC_LINKS_ROWS))
        bad_source_entry["source"] = "https://mirror.example.invalid/download/download.shtml"
        with self.assertRaisesRegex(ValueError, "unapproved source origin"):
            triage.validate_status_entry([bad_source_entry])


class TestTriageProposalsAndIdempotency(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifests_dir = self.root / "manifests"
        self.manifests_dir.mkdir()
        self.proposals_dir = self.root / "proposals"

        self.raw_a = build_uslm(pub_name="Online@118-274", body_xml=SYNTHETIC_EDITION_A_BODY)
        self.raw_b = build_uslm(pub_name="Online@119-120", body_xml=SYNTHETIC_EDITION_B_BODY)
        self.xml_a = self.root / "usc26-118-274.xml"
        self.xml_b = self.root / "usc26-119-120.xml"
        self.xml_a.write_bytes(self.raw_a)
        self.xml_b.write_bytes(self.raw_b)

        # Pin baseline 118-274 USLM manifest plus a non-USLM GovInfo-shaped manifest.
        rec_a = uslm.inspect_xml(self.raw_a)
        self.prior_manifest_path = self.manifests_dir / "uslm-118-274.json"
        self.prior_manifest_bytes = (
            json.dumps(
                {
                    "retrieved_on": "2026-11-29",
                    "applicability_review": {
                        "status": "pending",
                        "effective_from": None,
                        "effective_until": None,
                    },
                    "source": rec_a,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n"
        ).encode("utf-8")
        self.prior_manifest_path.write_bytes(self.prior_manifest_bytes)
        (self.manifests_dir / "govinfo-7703.json").write_text(
            json.dumps({"retrieved_on": "2026-11-25", "source": {"schema": 1, "granule_id": "USCODE-2024-title26-subtitleF-chap79-sec7703"}}),
            encoding="utf-8",
        )

        self.tsv = make_links_tsv(SYNTHETIC_LINKS_ROWS)
        self.entry = make_status_entry(self.tsv)
        self.status_json = json.dumps([self.entry])
        self.envelope_json = json.dumps(make_read_envelope(self.tsv, self.entry))

    def test_baseline_to_amended_proposal_and_append_only_manifests(self):
        result = triage.triage_release(
            status_raw=self.status_json,
            links_raw=self.envelope_json,
            candidate_xml=self.xml_b,
            manifests_dir=self.manifests_dir,
            proposals_dir=self.proposals_dir,
        )

        raw_b_sha = hashlib.sha256(self.raw_b).hexdigest()
        expected_key = f"uslm-t26:119-120:{raw_b_sha[:12]}"
        self.assertEqual(result["action"], "proposal_created")
        self.assertEqual(result["delivery_key"], expected_key)
        self.assertEqual(result["branch_slug"], f"sources/uslm-t26-119-120-{raw_b_sha[:12]}")

        proposal_dir = self.proposals_dir / expected_key
        self.assertTrue((proposal_dir / "proposal.json").is_file())
        self.assertTrue((proposal_dir / "manifest.json").is_file())
        self.assertTrue((proposal_dir / "diff.json").is_file())

        proposal = json.loads((proposal_dir / "proposal.json").read_text(encoding="utf-8"))
        self.assertEqual(proposal["delivery_key"], expected_key)
        self.assertEqual(proposal["applicability_review"], "pending")
        self.assertEqual(proposal["prior_manifest"], "uslm-118-274.json")
        self.assertEqual(proposal["affected_sections"], ["/us/usc/t26/s63", "/us/usc/t26/s7703"])
        self.assertEqual(proposal["statute_changed_sections"], ["/us/usc/t26/s63"])
        self.assertEqual(proposal["notes_only_sections"], ["/us/usc/t26/s7703"])
        self.assertEqual(proposal["direct_changed_subdivisions"], ["/us/usc/t26/s63/c/7/A"])
        self.assertEqual(proposal["tided_provenance"]["module"], triage.DEFAULT_MODULE)
        self.assertEqual(proposal["tided_provenance"]["uri"], self.entry["uri"])
        self.assertEqual(proposal["tided_provenance"]["content_sha256"], self.entry["content_sha256"])

        # Candidate manifest verifies cleanly against raw_b.
        candidate_manifest = json.loads((proposal_dir / "manifest.json").read_text(encoding="utf-8"))
        uslm.verify_manifest(candidate_manifest, self.raw_b)

        # Prior pinned 118-274 manifest is untouched (append-only invariant) and still verifies against raw_a.
        self.assertEqual(self.prior_manifest_path.read_bytes(), self.prior_manifest_bytes)
        prior_loaded = uslm.load_manifest(self.prior_manifest_path)
        uslm.verify_manifest(prior_loaded, self.raw_a)

    def test_retry_and_chrome_churn_idempotency(self):
        first = triage.triage_release(
            status_raw=self.status_json,
            links_raw=self.envelope_json,
            candidate_xml=self.xml_b,
            manifests_dir=self.manifests_dir,
            proposals_dir=self.proposals_dir,
        )
        self.assertEqual(first["action"], "proposal_created")
        proposal_dir = self.proposals_dir / first["delivery_key"]
        before_files = {
            name: (proposal_dir / name).read_bytes()
            for name in ("proposal.json", "manifest.json", "diff.json")
        }

        # Retried delivery: newer fresh_as_of, bumped versions, and reordered link lines pointing to same XML.
        reordered_tsv = make_links_tsv(list(reversed(SYNTHETIC_LINKS_ROWS)))
        retry_entry = make_status_entry(
            reordered_tsv,
            versions=3,
            fresh_as_of="2026-12-02T02:00:00Z",
            changed_since="2026-12-01T02:00:00Z",
        )
        second = triage.triage_release(
            status_raw=json.dumps([retry_entry]),
            links_raw=json.dumps(make_read_envelope(reordered_tsv, retry_entry)),
            candidate_xml=self.xml_b,
            manifests_dir=self.manifests_dir,
            proposals_dir=self.proposals_dir,
        )
        self.assertEqual(second["action"], "proposal_exists")
        self.assertEqual(second["delivery_key"], first["delivery_key"])
        self.assertEqual(sorted(p.name for p in self.proposals_dir.iterdir()), [first["delivery_key"]])
        for name, expected_bytes in before_files.items():
            self.assertEqual((proposal_dir / name).read_bytes(), expected_bytes)

        # Chrome-only HTML churn yields identical TIDED content_sha256 and byte-for-byte identical clean-room output.
        proposals_dir_b = self.root / "proposals-cleanroom"
        clean_second = triage.triage_release(
            status_raw=self.status_json,
            links_raw=self.envelope_json,
            candidate_xml=self.xml_b,
            manifests_dir=self.manifests_dir,
            proposals_dir=proposals_dir_b,
        )
        self.assertEqual(clean_second["delivery_key"], first["delivery_key"])
        clean_dir = proposals_dir_b / clean_second["delivery_key"]
        for name, expected_bytes in before_files.items():
            self.assertEqual((clean_dir / name).read_bytes(), expected_bytes)

    def test_already_pinned_performs_zero_writes(self):
        untouched_proposals = self.root / "should-not-be-created"
        result = triage.triage_release(
            status_raw=self.status_json,
            links_raw=self.envelope_json,
            candidate_xml=self.xml_a,
            manifests_dir=self.manifests_dir,
            proposals_dir=untouched_proposals,
        )
        self.assertEqual(result["action"], "already_pinned")
        self.assertEqual(result["pinned_manifest"], "uslm-118-274.json")
        self.assertEqual(result["release_identifier"], "118-274")
        self.assertFalse(untouched_proposals.exists())

    def test_cli_offline_mode_and_nonzero_exit_on_stale(self):
        status_path = self.root / "status.json"
        links_path = self.root / "links.json"
        status_path.write_text(self.status_json, encoding="utf-8")
        links_path.write_text(self.envelope_json, encoding="utf-8")

        repo_root = Path(__file__).resolve().parent.parent
        ok_proc = subprocess.run(
            [
                sys.executable,
                str(repo_root / "scripts" / "triage.py"),
                "--status-file",
                str(status_path),
                "--links-file",
                str(links_path),
                "--candidate-xml",
                str(self.xml_b),
                "--manifests-dir",
                str(self.manifests_dir),
                "--proposals-dir",
                str(self.proposals_dir),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
        out = json.loads(ok_proc.stdout)
        self.assertEqual(out["action"], "proposal_created")

        stale_path = self.root / "stale-status.json"
        stale_path.write_text(
            json.dumps([make_status_entry(self.tsv, stale=True)]),
            encoding="utf-8",
        )
        bad_proc = subprocess.run(
            [
                sys.executable,
                str(repo_root / "scripts" / "triage.py"),
                "--status-file",
                str(stale_path),
                "--links-file",
                str(links_path),
                "--candidate-xml",
                str(self.xml_b),
                "--manifests-dir",
                str(self.manifests_dir),
                "--proposals-dir",
                str(self.root / "stale-proposals"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(bad_proc.returncode, 0)
        self.assertIn("triage:", bad_proc.stderr)
        self.assertIn("stale", bad_proc.stderr)

    def test_cli_tided_bin_mode_invokes_status_and_read(self):
        status_path = self.root / "bin-status.json"
        links_path = self.root / "bin-links.json"
        status_path.write_text(self.status_json, encoding="utf-8")
        links_path.write_text(self.envelope_json, encoding="utf-8")

        fake_tided = self.root / "fake-tided"
        fake_tided.write_text(
            f"""#!{sys.executable}
import pathlib, sys
args = sys.argv[1:]
if args == ["status", "-json", "-project", "craneq-tax-sources"]:
    sys.stdout.write(pathlib.Path({str(status_path)!r}).read_text(encoding="utf-8"))
elif args == ["read", "olrc-uscode-downloads", "-project", "craneq-tax-sources"]:
    sys.stdout.write(pathlib.Path({str(links_path)!r}).read_text(encoding="utf-8"))
else:
    sys.stderr.write(f"unexpected args: {{args!r}}\\n")
    sys.exit(2)
""",
            encoding="utf-8",
        )
        fake_tided.chmod(0o755)

        repo_root = Path(__file__).resolve().parent.parent
        proc = subprocess.run(
            [
                sys.executable,
                str(repo_root / "scripts" / "triage.py"),
                "--tided-bin",
                str(fake_tided),
                "--candidate-xml",
                str(self.xml_b),
                "--manifests-dir",
                str(self.manifests_dir),
                "--proposals-dir",
                str(self.proposals_dir),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["action"], "proposal_created")
        self.assertEqual(out["proposal"]["statute_changed_sections"], ["/us/usc/t26/s63"])

    def test_fetch_from_tided_enforces_stdout_and_stderr_limits_during_collection(self):
        status_path = self.root / "ok-status.json"
        links_path = self.root / "ok-links.json"
        status_path.write_text(self.status_json, encoding="utf-8")
        links_path.write_text(self.envelope_json, encoding="utf-8")

        def write_fake(name: str, body: str) -> Path:
            script = self.root / name
            script.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
            script.chmod(0o755)
            return script

        # Exact limit passes on both stdout and stderr.
        exact_bin = write_fake(
            "exact-tided",
            """
import sys
sys.stderr.write("e" * 32)
sys.stderr.flush()
sys.stdout.write("x" * 64)
sys.stdout.flush()
""",
        )
        out_status, out_read = triage.fetch_from_tided(
            exact_bin,
            timeout=5.0,
            max_stdout_bytes=64,
            max_stderr_bytes=32,
        )
        self.assertEqual(len(out_status), 64)
        self.assertEqual(len(out_read), 64)

        # Oversized stdout or stderr on either `status` or `read` fails immediately during collection,
        # killing a child that would otherwise sleep 30 seconds before exiting.
        stdout_limit = max(len(self.status_json.encode("utf-8")) + 64, 1024)
        stderr_limit = 1024
        oversized_stdout = stdout_limit + 512
        oversized_stderr = stderr_limit + 512
        cases = [
            (
                "status_stdout_oversized",
                "tided status stdout exceeded maximum byte limit",
                f"""
import sys, time
sys.stdout.buffer.write(b"a" * {oversized_stdout})
sys.stdout.buffer.flush()
time.sleep(30)
""",
            ),
            (
                "status_stderr_oversized",
                "tided status stderr exceeded maximum byte limit",
                f"""
import sys, time
sys.stderr.buffer.write(b"e" * {oversized_stderr})
sys.stderr.buffer.flush()
time.sleep(30)
""",
            ),
            (
                "read_stdout_oversized",
                "tided read stdout exceeded maximum byte limit",
                f"""
import pathlib, sys, time
if sys.argv[1] == "status":
    sys.stdout.write(pathlib.Path({str(status_path)!r}).read_text(encoding="utf-8"))
else:
    sys.stdout.buffer.write(b"b" * {oversized_stdout})
    sys.stdout.buffer.flush()
    time.sleep(30)
""",
            ),
            (
                "read_stderr_oversized",
                "tided read stderr exceeded maximum byte limit",
                f"""
import pathlib, sys, time
if sys.argv[1] == "status":
    sys.stdout.write(pathlib.Path({str(status_path)!r}).read_text(encoding="utf-8"))
else:
    sys.stderr.buffer.write(b"f" * {oversized_stderr})
    sys.stderr.buffer.flush()
    time.sleep(30)
""",
            ),
        ]
        for label, expected_err, script_body in cases:
            with self.subTest(case=label):
                fake = write_fake(f"fake-{label}", script_body)
                started = time.monotonic()
                with self.assertRaisesRegex(ValueError, expected_err):
                    triage.fetch_from_tided(
                        fake,
                        timeout=5.0,
                        max_stdout_bytes=stdout_limit,
                        max_stderr_bytes=stderr_limit,
                    )
                elapsed = time.monotonic() - started
                self.assertLess(elapsed, 3.0, f"{label} waited {elapsed:.2f}s instead of stopping during collection")

        # Default module ceilings (MAX_JSON_BYTES / MAX_STDERR_BYTES) apply via fetch_from_tided defaults.
        flood_bin = write_fake(
            "fake-default-limit",
            """
import sys, time
sys.stdout.buffer.write(b"z" * 1025)
sys.stdout.buffer.flush()
time.sleep(30)
""",
        )
        with patch.object(triage, "MAX_JSON_BYTES", 1024):
            with self.assertRaisesRegex(ValueError, "tided status stdout exceeded maximum byte limit"):
                triage.fetch_from_tided(flood_bin, timeout=5.0)

    def test_section_filter_not_masked_by_narrower_pin_or_proposal(self):
        # A section-63-only proposal must fail closed if triaged later for section 7703.
        proposals_dir = self.root / "scoped-proposals"
        first = triage.triage_release(
            status_raw=self.status_json,
            links_raw=self.envelope_json,
            candidate_xml=self.xml_b,
            manifests_dir=self.manifests_dir,
            proposals_dir=proposals_dir,
            sections=["63"],
        )
        self.assertEqual(first["action"], "proposal_created")
        with self.assertRaisesRegex(ValueError, "section_filter"):
            triage.triage_release(
                status_raw=self.status_json,
                links_raw=self.envelope_json,
                candidate_xml=self.xml_b,
                manifests_dir=self.manifests_dir,
                proposals_dir=proposals_dir,
                sections=["7703"],
            )

        # A section-63-only pinned manifest must not mark a full-title triage as already_pinned.
        narrow_manifests = self.root / "narrow-manifests"
        narrow_manifests.mkdir()
        narrow_record = uslm.inspect_file(self.xml_b, sections=["63"])
        (narrow_manifests / "uslm-s63.json").write_text(
            json.dumps({"retrieved_on": "2026-12-01", "source": narrow_record}, indent=2),
            encoding="utf-8",
        )
        full_run = triage.triage_release(
            status_raw=self.status_json,
            links_raw=self.envelope_json,
            candidate_xml=self.xml_b,
            manifests_dir=narrow_manifests,
            proposals_dir=self.root / "full-proposals",
            sections=None,
        )
        self.assertEqual(full_run["action"], "proposal_created")
        self.assertIsNone(full_run["proposal"]["section_filter"])

        # A subset already covered by the pinned filter still returns already_pinned.
        covered_run = triage.triage_release(
            status_raw=self.status_json,
            links_raw=self.envelope_json,
            candidate_xml=self.xml_b,
            manifests_dir=narrow_manifests,
            proposals_dir=self.root / "covered-proposals",
            sections=["63"],
        )
        self.assertEqual(covered_run["action"], "already_pinned")

    def test_publish_proposal_race_preserves_empty_directory(self):
        staging_dir = self.root / "staged-proposal"
        staging_dir.mkdir()
        (staging_dir / "proposal.json").write_text("{}\n", encoding="utf-8")

        target_dir = self.root / "existing-empty-target"
        target_dir.mkdir()
        original_inode = target_dir.stat().st_ino

        created = triage._publish_proposal_dir(staging_dir, target_dir)
        self.assertFalse(created)
        self.assertEqual(target_dir.stat().st_ino, original_inode)
        self.assertEqual(list(target_dir.iterdir()), [])
        self.assertTrue((staging_dir / "proposal.json").is_file())

    def test_extract_title_uslm_links_matches_direct_filenames_and_rejects_prefixes(self):
        links = [
            {"url": "https://uscode.house.gov/download/usc26.xml", "label": "Download"},
            {"url": "https://uscode.house.gov/download/xml_usc26.zip", "label": "XML"},
            {"url": "https://uscode.house.gov/download/releasepoints/us/pl/119/120/usc26.xml", "label": "XML"},
            {"url": "https://uscode.house.gov/download/usc260.xml", "label": "XML"},
            {"url": "https://uscode.house.gov/download/xml_usc26a.zip", "label": "XML"},
        ]
        matched = triage.extract_title_uslm_links(links, title="26")
        self.assertEqual(
            [item["url"] for item in matched],
            [
                "https://uscode.house.gov/download/releasepoints/us/pl/119/120/usc26.xml",
                "https://uscode.house.gov/download/usc26.xml",
                "https://uscode.house.gov/download/xml_usc26.zip",
            ],
        )
        with self.assertRaisesRegex(ValueError, "no official Title 26 USLM release links"):
            triage.extract_title_uslm_links(
                [
                    {"url": "https://uscode.house.gov/download/usc260.xml", "label": "XML"},
                    {"url": "https://uscode.house.gov/download/xml_usc26a.zip", "label": "Download"},
                ],
                title="26",
            )

    def test_retrieved_on_converts_timezone_to_utc_and_rejects_compact_dates(self):
        offset_status = json.loads(self.status_json)
        offset_status[0]["fresh_as_of"] = "2026-12-01T23:30:00-07:00"
        out = triage.triage_release(
            status_raw=json.dumps(offset_status),
            links_raw=self.envelope_json,
            candidate_xml=self.xml_b,
            manifests_dir=self.manifests_dir,
            proposals_dir=self.root / "utc-proposals",
        )
        manifest_path = Path(out["proposal_dir"]) / "manifest.json"
        wrapped = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(wrapped["retrieved_on"], "2026-12-02")

        with self.assertRaisesRegex(ValueError, "YYYY-MM-DD"):
            triage.triage_release(
                status_raw=self.status_json,
                links_raw=self.envelope_json,
                candidate_xml=self.xml_b,
                manifests_dir=self.manifests_dir,
                proposals_dir=self.root / "bad-date-proposals",
                retrieved_on="20261201T0",
            )


class TestTidedManifest(unittest.TestCase):
    def test_tided_toml_structure_matches_federal_registry(self):
        repo_root = Path(__file__).resolve().parent.parent
        tided_path = repo_root / "tided.toml"
        text = tided_path.read_text(encoding="utf-8")

        self.assertRegex(text, r'(?m)^name\s*=\s*"craneq-tax-sources"$')
        self.assertIn("[budget]", text)
        self.assertIn("bytes_per_fetch", text)
        self.assertIn("bytes_per_read", text)
        self.assertIn("tokens_per_read", text)
        self.assertIn("tokens_per_day", text)

        module_names = re.findall(r'(?m)^name\s*=\s*"([^"]+)"$', text)
        # First name is [project].name, followed by [[module]].name entries.
        self.assertEqual(module_names[0], "craneq-tax-sources")
        expected_modules = {
            "olrc-uscode-downloads",
            "olrc-classification-tables",
            "irs-irb",
            "irs-prior-year-forms",
            "govinfo-uscode",
            "govinfo-plaw",
            "govinfo-fr",
            "govinfo-cfr",
        }
        self.assertEqual(set(module_names[1:]), expected_modules)

        # Every discovery URL in registry/us-federal.json is represented in tided.toml.
        registry = json.loads((repo_root / "registry" / "us-federal.json").read_text(encoding="utf-8"))
        for series in registry["series"]:
            self.assertIn(series["discovery_url"], text)

        # Optional live-binary validation when CRANEQ_TIDED_BIN is supplied in the test environment.
        tided_bin = os.environ.get("CRANEQ_TIDED_BIN")
        if tided_bin:
            with tempfile.TemporaryDirectory() as tided_home:
                env = {**os.environ, "TIDED_HOME": tided_home}
                subprocess.run(
                    [tided_bin, "mcp"],
                    cwd=str(repo_root),
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=15,
                    check=False,
                )
                status_proc = subprocess.run(
                    [tided_bin, "status", "-json", "-project", "craneq-tax-sources"],
                    cwd=str(repo_root),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=True,
                )
                entries = triage.parse_status_entries(status_proc.stdout)
                self.assertEqual({e["name"] for e in entries}, expected_modules)
                for entry in entries:
                    self.assertEqual(entry["project"], "craneq-tax-sources")
                    self.assertEqual(entry["shape"], "links")
                    self.assertEqual(entry["versions"], 0)
                    self.assertIs(entry["stale"], True)
