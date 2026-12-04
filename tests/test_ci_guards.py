"""Negative self-tests for hack/ci.sh guards and Darwin TMPDIR handling."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent
CI_SCRIPT = REPO_ROOT / "hack" / "ci.sh"


def _git_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base_env is None else base_env)
    env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    env["GIT_CONFIG_SYSTEM"] = "/dev/null"
    env["GIT_AUTHOR_NAME"] = "veronaimars"
    env["GIT_AUTHOR_EMAIL"] = "veronaimars@users.noreply.github.com"
    env["GIT_COMMITTER_NAME"] = "veronaimars"
    env["GIT_COMMITTER_EMAIL"] = "veronaimars@users.noreply.github.com"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _build_fixture_repo(
    root: Path,
    *,
    skeleton_exits_zero: bool = False,
    skeleton_marker: bool = True,
    skeleton_gate_path: str = "hack/acceptance/m3.sh",
) -> Path:
    repo = root / "repo"
    (repo / "hack" / "acceptance").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "tests").mkdir()
    shutil.copy2(CI_SCRIPT, repo / "hack" / "ci.sh")
    (repo / "hack" / "acceptance" / "m0.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    if skeleton_exits_zero:
        skel_body = "#!/bin/sh\nexit 0\n"
    elif skeleton_marker:
        skel_body = "#!/bin/sh\necho 'CRANEQ-SKELETON: stub' >&2\nexit 1\n"
    else:
        skel_body = "#!/bin/sh\necho 'unexpected crash' >&2\nexit 1\n"
    (repo / "hack" / "acceptance" / "m3.sh").write_text(skel_body, encoding="utf-8")
    manifest = {
        "schema": "phases-manifest/v1",
        "gates": [
            {"phase": "M0", "gate": "hack/acceptance/m0.sh", "skeleton": False, "manual": False},
            {"phase": "M3", "gate": skeleton_gate_path, "skeleton": True, "manual": True},
        ],
    }
    (repo / "hack" / "acceptance" / "phases.json").write_text(json.dumps(manifest), encoding="utf-8")
    (repo / "tests" / "test_ok.py").write_text(
        "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): self.assertTrue(True)\n",
        encoding="utf-8",
    )

    env = _git_env()
    subprocess.run(
        ["git", "init", "-b", "main"],
        cwd=repo,
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(["git", "add", "."], cwd=repo, env=env, check=True)
    subprocess.run(
        ["git", "commit", "-s", "-m", "chore: initial fixture"],
        cwd=repo,
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["git", "checkout", "-b", "feat/test"],
        cwd=repo,
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return repo


class TestCIGuards(unittest.TestCase):
    def _run_ci(self, repo: Path, *, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        env = _git_env()
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            ["sh", "hack/ci.sh"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_clean_fixture_repo_passes_and_verifies_red_skeleton(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _build_fixture_repo(Path(tmp))
            res = self._run_ci(repo)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("manual pod skeleton stays red", res.stdout)

    def test_rejects_hosted_ci_dir_symlink_and_gitlab(self):
        for kind in ("dir", "symlink", "gitlab"):
            with self.subTest(kind=kind):
                with tempfile.TemporaryDirectory() as tmp:
                    repo = _build_fixture_repo(Path(tmp))
                    if kind == "dir":
                        (repo / ".github" / "workflows").mkdir(parents=True)
                    elif kind == "symlink":
                        (repo / ".github").mkdir()
                        (repo / ".github" / "workflows").symlink_to("nonexistent-target")
                    else:
                        (repo / ".gitlab-ci.yml").write_text("stages: [test]\n", encoding="utf-8")
                    res = self._run_ci(repo)
                    self.assertNotEqual(res.returncode, 0)
                    self.assertIn("forbidden hosted CI path", res.stderr)

    def test_rejects_skeleton_that_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _build_fixture_repo(Path(tmp), skeleton_exits_zero=True)
            res = self._run_ci(repo)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("skeleton gate M3", res.stderr)

    def test_rejects_missing_skeleton_gate_and_unmarked_skeleton_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _build_fixture_repo(Path(tmp), skeleton_gate_path="hack/acceptance/missing.sh")
            res = self._run_ci(repo)
            self.assertNotEqual(res.returncode, 0, res.stdout)
            self.assertIn("missing for M3", res.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            repo = _build_fixture_repo(Path(tmp), skeleton_marker=False)
            res = self._run_ci(repo)
            self.assertNotEqual(res.returncode, 0, res.stdout)
            self.assertIn("CRANEQ-SKELETON", res.stderr)

    def test_dco_rejects_missing_empty_wrong_author_and_checks_origin_main(self):
        cases = [
            ("missing", "feat: unsigned commit"),
            ("empty", "feat: empty signoff\n\nSigned-off-by:"),
            ("wrong_author", "feat: mismatched signoff\n\nSigned-off-by: Other <other@example.com>"),
        ]
        for label, message in cases:
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    repo = _build_fixture_repo(Path(tmp))
                    env = _git_env()
                    (repo / "scripts" / "note.txt").write_text(label, encoding="utf-8")
                    subprocess.run(["git", "add", "scripts/note.txt"], cwd=repo, env=env, check=True)
                    subprocess.run(
                        ["git", "commit", "-m", message],
                        cwd=repo,
                        env=env,
                        check=True,
                        stdout=subprocess.DEVNULL,
                    )
                    res = self._run_ci(repo)
                    self.assertNotEqual(res.returncode, 0, res.stdout)
                    self.assertIn("author-matching Signed-off-by", res.stderr)

        # Deleting local main when origin/main exists must still catch an unsigned commit.
        with tempfile.TemporaryDirectory() as tmp:
            repo = _build_fixture_repo(Path(tmp))
            env = _git_env()
            main_sha = subprocess.check_output(["git", "rev-parse", "main"], cwd=repo, env=env, text=True).strip()
            subprocess.run(["git", "update-ref", "refs/remotes/origin/main", main_sha], cwd=repo, env=env, check=True)
            subprocess.run(["git", "branch", "-D", "main"], cwd=repo, env=env, check=True, stdout=subprocess.DEVNULL)
            (repo / "scripts" / "note.txt").write_text("unsigned", encoding="utf-8")
            subprocess.run(["git", "add", "scripts/note.txt"], cwd=repo, env=env, check=True)
            subprocess.run(
                ["git", "commit", "-m", "feat: unsigned with origin/main only"],
                cwd=repo,
                env=env,
                check=True,
                stdout=subprocess.DEVNULL,
            )
            res = self._run_ci(repo)
            self.assertNotEqual(res.returncode, 0, res.stdout)
            self.assertIn("author-matching Signed-off-by", res.stderr)

    def test_m1_gate_respects_custom_tmpdir(self):
        with tempfile.TemporaryDirectory() as custom_tmp:
            # Negative check: an unwritable/missing TMPDIR must fail mktemp, proving m1.sh uses TMPDIR.
            env_bad = _git_env()
            env_bad["TMPDIR"] = str(Path(custom_tmp) / "does-not-exist")
            bad_res = subprocess.run(
                ["sh", "hack/acceptance/m1.sh"],
                cwd=REPO_ROOT,
                env=env_bad,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad_res.returncode, 0, bad_res.stdout)

            # Positive check: a custom TMPDIR with spaces and a trailing slash succeeds.
            spaced_dir = Path(custom_tmp) / "dir with space"
            spaced_dir.mkdir()
            env_ok = _git_env()
            env_ok["TMPDIR"] = str(spaced_dir) + "/"
            res = subprocess.run(
                ["sh", "hack/acceptance/m1.sh"],
                cwd=REPO_ROOT,
                env=env_ok,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("M1: met", res.stdout)

    def test_m3_rejects_missing_pdf_and_empty_title26_xml(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            for tool in ("pdfinfo", "pdftotext"):
                script = fake_bin / tool
                script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                script.chmod(0o755)
            empty_xml = root / "empty-t26.xml"
            empty_xml.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<uscDoc xmlns="http://xml.house.gov/schemas/uslm/1.0" identifier="/us/usc/t26">\n'
                '  <meta><docNumber>26</docNumber><docPublicationName>Online@119-1</docPublicationName></meta>\n'
                '  <main><title identifier="/us/usc/t26"/></main>\n'
                "</uscDoc>\n",
                encoding="utf-8",
            )
            base_env = _git_env()
            base_env["CRANEQ_POD_GATE"] = "1"
            base_env["CRANEQ_OLRC_USC26_XML"] = str(empty_xml)
            base_env["PATH"] = f"{fake_bin}:{base_env.get('PATH', '')}"

            # Missing PDF path fails closed before running tests.
            env_missing_pdf = dict(base_env, CRANEQ_RP_25_32_PDF=str(root / "missing.pdf"))
            res_pdf = subprocess.run(
                ["sh", "hack/acceptance/m3.sh"],
                cwd=REPO_ROOT,
                env=env_missing_pdf,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_pdf.returncode, 0)
            self.assertIn("CRANEQ_RP_25_32_PDF not found", res_pdf.stderr)

            # Empty Title 26 shell lacking sections 63 and 7703 fails closed.
            dummy_pdf = root / "dummy.pdf"
            dummy_pdf.write_bytes(b"%PDF-1.4\n")
            env_empty_xml = dict(base_env, CRANEQ_RP_25_32_PDF=str(dummy_pdf))
            res_xml = subprocess.run(
                ["sh", "hack/acceptance/m3.sh"],
                cwd=REPO_ROOT,
                env=env_empty_xml,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_xml.returncode, 0)
            self.assertIn("missing required sections", res_xml.stderr)
