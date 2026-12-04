"""Triage TIDED source-index updates into deterministic Title 26 USLM review proposals."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote, urlsplit

try:
    from scripts import ingest, uslm
except ImportError:
    import ingest  # type: ignore[no-redef]
    import uslm  # type: ignore[no-redef]


SCHEMA_VERSION = 1
DEFAULT_PROJECT = "craneq-tax-sources"
DEFAULT_MODULE = "olrc-uscode-downloads"
DEFAULT_TITLE = "26"
MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_STDERR_BYTES = 64 * 1024
TIDED_TIMEOUT_SECONDS = 30

# Supported official HTTPS origins (exact lowercase hostname -> allowed path prefixes).
OFFICIAL_USLM_ORIGINS: dict[str, tuple[str, ...]] = {
    "uscode.house.gov": ("/download/",),
    "www.govinfo.gov": ("/bulkdata/USCODE/", "/content/pkg/USCODE-"),
}
OFFICIAL_DISCOVERY_ORIGINS: dict[str, tuple[str, ...]] = {
    "uscode.house.gov": ("/download/", "/classification/"),
    "www.govinfo.gov": ("/app/collection/", "/bulkdata/", "/content/pkg/"),
    "www.irs.gov": ("/irb", "/forms-pubs/"),
}

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_BRANCH_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FRAC_SEC_RE = re.compile(r"(\.\d+)(?=(?:[+-]\d{2}:\d{2}|Z)?$)")
_VALID_PCT_PATH_RE = re.compile(r"^(?:[^%]|%[0-9A-Fa-f]{2})*$")


def _canonical_json_bytes(payload: dict) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _read_bounded_bytes(path: Path, limit: int = MAX_JSON_BYTES) -> bytes:
    data = bytearray()
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError(f"input must be a regular file within {limit} bytes: {path}")
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            if len(data) + len(chunk) > limit:
                raise ValueError(f"input exceeded {limit} bytes while reading: {path}")
            data.extend(chunk)
    return bytes(data)


def _parse_iso_datetime(value: str, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing or empty timestamp in {field_name}")
    candidate = value.strip()
    normalized = f"{candidate[:-1]}+00:00" if candidate.endswith("Z") else candidate
    normalized = _FRAC_SEC_RE.sub(lambda m: f".{m.group(1)[1:7].ljust(6, '0')}", normalized)
    try:
        return datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError(f"invalid ISO timestamp in {field_name}: {candidate!r}") from error


def _validate_iso_timestamp(value: str, field_name: str) -> str:
    _parse_iso_datetime(value, field_name)
    return value.strip()


def _utc_date_from_timestamp(value: str, field_name: str) -> str:
    parsed = _parse_iso_datetime(value, field_name)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.date().isoformat()


def parse_status_entries(raw: bytes | str) -> list[dict]:
    """Parse a `tided status -json` UTF-8 JSON array."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"invalid tided status JSON: {error}") from error
    if not isinstance(payload, list):
        raise ValueError("tided status JSON must be an array")
    for idx, entry in enumerate(payload):
        if not isinstance(entry, dict):
            raise ValueError(f"tided status entry {idx} must be a JSON object")
    return payload


def validate_status_entry(
    entries: list[dict],
    *,
    project: str = DEFAULT_PROJECT,
    module: str = DEFAULT_MODULE,
) -> dict:
    """Locate one TIDED module status record and fail closed unless healthy."""
    matches = [
        entry
        for entry in entries
        if entry.get("project") == project and entry.get("name") == module
    ]
    if not matches:
        raise ValueError(f"module {project}/{module} not found in tided status")
    if len(matches) > 1:
        raise ValueError(f"duplicate module {project}/{module} in tided status")
    entry = matches[0]

    shape = entry.get("shape")
    if shape != "links":
        raise ValueError(f"{project}/{module}: expected shape 'links', got {shape!r}")

    stale = entry.get("stale")
    if not isinstance(stale, bool):
        raise ValueError(f"{project}/{module}: 'stale' must be a boolean")
    if stale:
        raise ValueError(f"{project}/{module}: source feed is stale; refusing to triage")

    errors = entry.get("errors")
    if not isinstance(errors, list):
        raise ValueError(f"{project}/{module}: 'errors' must be a list")
    if errors:
        raise ValueError(f"{project}/{module}: source feed has errors ({len(errors)}); refusing to triage")

    versions = entry.get("versions")
    if isinstance(versions, bool) or not isinstance(versions, int) or versions <= 0:
        raise ValueError(f"{project}/{module}: 'versions' must be >= 1, got {versions!r}")

    sha = entry.get("content_sha256")
    if not isinstance(sha, str) or not _HEX64_RE.fullmatch(sha):
        raise ValueError(f"{project}/{module}: invalid or empty content_sha256")

    uri = entry.get("uri")
    if not isinstance(uri, str) or not uri.strip():
        raise ValueError(f"{project}/{module}: missing uri")

    source = entry.get("source")
    if source is not None and source != "":
        if not isinstance(source, str) or not _is_official_https_url(source, OFFICIAL_DISCOVERY_ORIGINS):
            raise ValueError(f"{project}/{module}: unapproved source origin or path: {source!r}")

    _validate_iso_timestamp(entry.get("fresh_as_of", ""), "fresh_as_of")
    changed_since = entry.get("changed_since", "")
    if changed_since != "":
        _validate_iso_timestamp(changed_since, "changed_since")

    return entry


def extract_links_content(raw: bytes | str, status_entry: dict) -> str:
    """Decode `tided read` envelope JSON or raw TSV links and verify content SHA-256."""
    text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            envelope = json.loads(text)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid tided read envelope JSON: {error}") from error
        if not isinstance(envelope, dict):
            raise ValueError("tided read envelope must be a JSON object")
        refused = envelope.get("refused")
        if refused:
            raise ValueError(f"tided read refused by budget: {refused}")
        if envelope.get("truncated") is True:
            raise ValueError("tided read content is truncated; refusing partial link index")
        if envelope.get("stale") is True:
            raise ValueError("tided read envelope reports stale content; refusing to triage")
        env_errors = envelope.get("errors")
        if env_errors:
            raise ValueError("tided read envelope reports fetch errors; refusing to triage")
        env_uri = envelope.get("uri")
        if env_uri is not None and env_uri != status_entry["uri"]:
            raise ValueError(
                f"tided read uri ({env_uri!r}) does not match status uri ({status_entry['uri']!r})"
            )
        content = envelope.get("content")
        if not isinstance(content, str):
            raise ValueError("tided read envelope missing string 'content'")
    else:
        content = text

    encoded = content.encode("utf-8")
    expected_bytes = status_entry.get("bytes")
    if expected_bytes is not None:
        if isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int):
            raise ValueError("tided status 'bytes' must be an integer")
        if len(encoded) != expected_bytes:
            raise ValueError(
                f"link content byte length ({len(encoded)}) does not match status bytes ({expected_bytes})"
            )

    actual_sha = hashlib.sha256(encoded).hexdigest()
    expected_sha = status_entry["content_sha256"]
    if actual_sha != expected_sha:
        raise ValueError(
            f"link content SHA-256 ({actual_sha}) does not match status content_sha256 ({expected_sha})"
        )
    return content


def parse_links_tsv(content: str) -> list[dict[str, str]]:
    """Parse `shape = \"links\"` `<url>\\t<label>` lines into deterministic sorted records."""
    seen: set[tuple[str, str]] = set()
    records: list[dict[str, str]] = []
    for line_no, line in enumerate(content.splitlines(), start=1):
        if not line:
            continue
        url, sep, label = line.partition("\t")
        if not sep:
            raise ValueError(f"links TSV line {line_no} is missing tab separator")
        url = url.strip()
        label = label.strip()
        if not url:
            raise ValueError(f"links TSV line {line_no} has an empty URL")
        key = (url, label)
        if key not in seen:
            seen.add(key)
            records.append({"url": url, "label": label})
    records.sort(key=lambda item: (item["url"], item["label"]))
    return records


def _path_matches_prefix(path: str, prefix: str) -> bool:
    if prefix.endswith("/") or prefix.endswith("-"):
        return path.startswith(prefix)
    return path == prefix or path.startswith(prefix + "/")


def _is_official_https_url(url: str, allowed_origins: dict[str, tuple[str, ...]]) -> bool:
    """Return True iff `url` uses HTTPS on a supported official host and normalized path prefix."""
    if not isinstance(url, str) or not url:
        return False
    if any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in url):
        return False
    if any(ch in url for ch in ("\\", "?", "#", ";")):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return False
    host = (parsed.hostname or "").lower()
    prefixes = allowed_origins.get(host)
    if prefixes is None:
        return False
    if parsed.netloc.lower() not in (host, f"{host}:443"):
        return False
    if parsed.query or parsed.fragment:
        return False
    raw_path = parsed.path
    if not raw_path.startswith("/") or "//" in raw_path:
        return False
    if not _VALID_PCT_PATH_RE.fullmatch(raw_path):
        return False
    decoded_path = unquote(raw_path)
    if "%" in decoded_path:
        return False
    if decoded_path.count("/") != raw_path.count("/"):
        return False
    if any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in decoded_path):
        return False
    if any(ch in decoded_path for ch in ("\\", "?", "#", ";")) or "//" in decoded_path:
        return False
    for candidate_path in (raw_path, decoded_path):
        if any(seg in (".", "..") for seg in candidate_path.split("/")):
            return False
    return any(
        _path_matches_prefix(raw_path, prefix) and _path_matches_prefix(decoded_path, prefix)
        for prefix in prefixes
    )


def extract_title_uslm_links(
    links: list[dict[str, str]],
    *,
    title: str = DEFAULT_TITLE,
    link_pattern: str | None = None,
) -> list[dict[str, str]]:
    """Select official HTTPS USLM XML release links for the target U.S. Code title."""
    escaped_title = re.escape(str(title))
    path_re = re.compile(
        rf"(?:^|/|_)xml_usc{escaped_title}(?![0-9A-Za-z]).*\.(?:zip|xml)$"
        rf"|(?:^|/|_)usc{escaped_title}(?![0-9A-Za-z]).*\.(?:zip|xml)$",
        re.IGNORECASE,
    )
    label_title_re = re.compile(rf"\btitle\s+{escaped_title}\b", re.IGNORECASE)
    label_xml_re = re.compile(r"\b(?:xml|uslm)\b", re.IGNORECASE)
    if link_pattern is not None:
        try:
            custom_re = re.compile(link_pattern)
        except re.error as error:
            raise ValueError(f"invalid link_pattern regex: {error}") from error
    else:
        custom_re = None

    matched: list[dict[str, str]] = []
    for item in links:
        url = item["url"]
        label = item["label"]
        if not _is_official_https_url(url, OFFICIAL_USLM_ORIGINS):
            continue
        parsed = urlsplit(url)
        if custom_re is not None:
            if custom_re.search(url) or custom_re.search(f"{url}\t{label}"):
                matched.append(item)
            continue
        path_lower = parsed.path.lower()
        if path_re.search(parsed.path):
            matched.append(item)
        elif (
            (path_lower.endswith(".xml") or path_lower.endswith(".zip"))
            and label_title_re.search(label)
            and label_xml_re.search(label)
        ):
            matched.append(item)

    if not matched:
        raise ValueError(f"no official Title {title} USLM release links found in TIDED link index")
    matched.sort(key=lambda item: (item["url"], item["label"]))
    return matched


def compute_delivery_key(title: str, release_identifier: str, raw_sha256: str) -> str:
    """Compute canonical immutable delivery key `uslm-t<title>:<release_identifier>:<sha[:12]>`."""
    rel = release_identifier.strip()
    if (
        not rel
        or "/" in rel
        or "\\" in rel
        or ".." in rel
        or "\x00" in rel
        or any(ch.isspace() for ch in rel)
    ):
        raise ValueError(f"unsafe release_identifier for delivery_key: {release_identifier!r}")
    if not _HEX64_RE.fullmatch(raw_sha256):
        raise ValueError(f"invalid raw_sha256: {raw_sha256!r}")
    return f"uslm-t{title}:{rel}:{raw_sha256[:12]}"


def compute_branch_slug(delivery_key: str) -> str:
    """Convert a delivery_key into a safe deterministic git branch slug `sources/<slug>`."""
    slug = _BRANCH_UNSAFE_RE.sub("-", delivery_key)
    while ".." in slug:
        slug = slug.replace("..", "-")
    slug = re.sub(r"-{2,}", "-", slug).strip(".-")
    if not slug:
        raise ValueError(f"could not derive valid branch slug from {delivery_key!r}")
    return f"sources/{slug}"


def _is_uslm_manifest_payload(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    source = payload.get("source")
    if isinstance(source, dict):
        return source.get("format") == "uslm-xml"
    return payload.get("format") == "uslm-xml"


def scan_uslm_manifests(manifests_dir: Path, *, title: str = DEFAULT_TITLE) -> list[tuple[Path, dict]]:
    """Scan existing schema-1 uslm-xml manifests under `manifests_dir` without modifying them."""
    if not manifests_dir.exists():
        return []
    if not manifests_dir.is_dir():
        raise ValueError(f"manifests_dir must be a directory: {manifests_dir}")
    found: list[tuple[Path, dict]] = []
    for path in sorted(manifests_dir.rglob("*.json")):
        if not path.is_file():
            continue
        raw = _read_bounded_bytes(path, limit=uslm.MAX_XML_BYTES)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"invalid JSON in manifest {path}: {error}") from error
        if not _is_uslm_manifest_payload(payload):
            continue
        record = uslm._unwrap_manifest(payload)
        if record.get("title") == str(title):
            found.append((path, record))
    return found


def _manifest_label(path: Path, manifests_dir: Path) -> str:
    try:
        return path.resolve().relative_to(manifests_dir.resolve()).as_posix()
    except ValueError:
        return path.name


def _select_prior_manifest(
    existing: list[tuple[Path, dict]],
    *,
    prior_manifest: Path | None,
    candidate: dict,
    sections: list[str] | tuple[str, ...] | None,
    title: str,
) -> tuple[Path, dict] | None:
    if prior_manifest is not None:
        record = uslm.load_manifest(prior_manifest)
        if record["title"] != str(title):
            raise ValueError(
                f"prior manifest title ({record['title']}) does not match expected Title {title}"
            )
        return (prior_manifest, record)

    req_filter = candidate.get("section_filter")
    compatible: list[tuple[Path, dict]] = []
    for path, record in existing:
        rec_filter = record.get("section_filter")
        if sections is None:
            if rec_filter == req_filter:
                compatible.append((path, record))
        else:
            if rec_filter is None or set(req_filter or []).issubset(set(rec_filter)):
                compatible.append((path, record))

    if not compatible:
        return None
    compatible.sort(
        key=lambda item: (
            item[1].get("created") or "",
            item[1].get("release_identifier") or "",
            item[0].as_posix(),
        )
    )
    return compatible[-1]


def _run_bounded_command(
    args: list[str],
    *,
    cwd: Path | None,
    timeout: float,
    max_stdout_bytes: int,
    max_stderr_bytes: int,
    label: str,
) -> tuple[int, bytes, bytes]:
    """Run a subprocess while enforcing byte ceilings on stdout and stderr during collection."""
    if (
        isinstance(max_stdout_bytes, bool)
        or not isinstance(max_stdout_bytes, int)
        or max_stdout_bytes < 0
        or isinstance(max_stderr_bytes, bool)
        or not isinstance(max_stderr_bytes, int)
        or max_stderr_bytes < 0
    ):
        raise ValueError("subprocess byte limits must be non-negative integers")
    proc = subprocess.Popen(
        args,
        cwd=str(cwd) if cwd is not None else None,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None and proc.stderr is not None
    buffers: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
    limits: dict[str, int] = {"stdout": max_stdout_bytes, "stderr": max_stderr_bytes}
    deadline = time.monotonic() + timeout
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ, data="stdout")
            selector.register(proc.stderr, selectors.EVENT_READ, data="stderr")
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError(f"{label} timed out after {timeout}s")
                events = selector.select(remaining)
                if not events:
                    raise ValueError(f"{label} timed out after {timeout}s")
                for key, _mask in events:
                    stream_name = key.data
                    buf = buffers[stream_name]
                    limit = limits[stream_name]
                    read_size = min(65536, limit - len(buf) + 1)
                    chunk = os.read(key.fd, read_size)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        key.fileobj.close()
                        continue
                    buf.extend(chunk)
                    if len(buf) > limit:
                        raise ValueError(
                            f"{label} {stream_name} exceeded maximum byte limit ({limit} bytes)"
                        )
        remaining = max(0.0, deadline - time.monotonic())
        try:
            returncode = proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired as error:
            raise ValueError(f"{label} timed out after {timeout}s") from error
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for pipe in (proc.stdout, proc.stderr):
            if not pipe.closed:
                pipe.close()
    return returncode, bytes(buffers["stdout"]), bytes(buffers["stderr"])


def fetch_from_tided(
    tided_bin: Path,
    *,
    project: str = DEFAULT_PROJECT,
    module: str = DEFAULT_MODULE,
    cwd: Path | None = None,
    timeout: float = TIDED_TIMEOUT_SECONDS,
    max_stdout_bytes: int | None = None,
    max_stderr_bytes: int | None = None,
) -> tuple[bytes, bytes]:
    """Invoke a local `tided` binary for `status -json` and `read <module>`."""
    stdout_limit = MAX_JSON_BYTES if max_stdout_bytes is None else max_stdout_bytes
    stderr_limit = MAX_STDERR_BYTES if max_stderr_bytes is None else max_stderr_bytes

    status_rc, status_stdout, status_stderr = _run_bounded_command(
        [str(tided_bin), "status", "-json", "-project", project],
        cwd=cwd,
        timeout=timeout,
        max_stdout_bytes=stdout_limit,
        max_stderr_bytes=stderr_limit,
        label="tided status",
    )
    if status_rc != 0:
        detail = status_stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"tided status failed (exit {status_rc}): {detail}")

    read_rc, read_stdout, read_stderr = _run_bounded_command(
        [str(tided_bin), "read", module, "-project", project],
        cwd=cwd,
        timeout=timeout,
        max_stdout_bytes=stdout_limit,
        max_stderr_bytes=stderr_limit,
        label="tided read",
    )
    if read_rc != 0:
        detail = read_stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"tided read failed (exit {read_rc}): {detail}")

    return status_stdout, read_stdout


def _filter_covers(pinned_filter: list[str] | None, requested_filter: list[str] | None) -> bool:
    if pinned_filter is None:
        return True
    if requested_filter is None:
        return False
    return set(requested_filter).issubset(set(pinned_filter))


def _verify_existing_proposal(
    proposal_dir: Path,
    delivery_key: str,
    raw_sha256: str,
    section_filter: list[str] | None,
) -> dict:
    proposal_path = proposal_dir / "proposal.json"
    if not proposal_path.is_file():
        raise ValueError(f"existing proposal directory is missing proposal.json: {proposal_dir}")
    payload = json.loads(_read_bounded_bytes(proposal_path).decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"existing proposal.json is not a JSON object: {proposal_path}")
    if (
        payload.get("delivery_key") != delivery_key
        or payload.get("sha256") != raw_sha256
        or payload.get("section_filter") != section_filter
    ):
        raise ValueError(
            f"existing proposal at {proposal_path} conflicts with delivery_key {delivery_key} or section_filter"
        )
    return payload


def _publish_proposal_dir(staging_dir: Path, target_dir: Path) -> bool:
    """Publish staged proposal directory into `target_dir` without overwriting existing entries."""
    try:
        ingest.publish(staging_dir, target_dir)
        return True
    except FileExistsError:
        return False
    except OSError as error:
        if error.errno in (errno.EEXIST, errno.ENOTEMPTY):
            return False
        raise


def triage_release(
    *,
    status_raw: bytes | str,
    links_raw: bytes | str,
    candidate_xml: Path,
    manifests_dir: Path,
    proposals_dir: Path,
    project: str = DEFAULT_PROJECT,
    module: str = DEFAULT_MODULE,
    title: str = DEFAULT_TITLE,
    sections: list[str] | tuple[str, ...] | None = None,
    prior_manifest: Path | None = None,
    retrieved_on: str | None = None,
    link_pattern: str | None = None,
) -> dict:
    """Run fail-closed TIDED health checks and emit an idempotent USLM review proposal."""
    entries = parse_status_entries(status_raw)
    status_entry = validate_status_entry(entries, project=project, module=module)
    links_content = extract_links_content(links_raw, status_entry)
    links = parse_links_tsv(links_content)
    matched_links = extract_title_uslm_links(links, title=title, link_pattern=link_pattern)

    candidate = uslm.inspect_file(candidate_xml, sections=sections, expected_title=title)
    delivery_key = compute_delivery_key(title, candidate["release_identifier"], candidate["sha256"])
    branch_slug = compute_branch_slug(delivery_key)

    existing_manifests = scan_uslm_manifests(manifests_dir, title=title)
    for manifest_path, record in existing_manifests:
        if (
            record["sha256"] == candidate["sha256"]
            and _filter_covers(record.get("section_filter"), candidate["section_filter"])
        ):
            return {
                "schema": SCHEMA_VERSION,
                "action": "already_pinned",
                "delivery_key": delivery_key,
                "branch_slug": branch_slug,
                "title": candidate["title"],
                "release_identifier": candidate["release_identifier"],
                "doc_publication_name": candidate["doc_publication_name"],
                "sha256": candidate["sha256"],
                "pinned_manifest": _manifest_label(manifest_path, manifests_dir),
            }

    proposal_dir = proposals_dir / delivery_key
    if proposal_dir.exists():
        existing_proposal = _verify_existing_proposal(
            proposal_dir, delivery_key, candidate["sha256"], candidate["section_filter"]
        )
        return {
            "schema": SCHEMA_VERSION,
            "action": "proposal_exists",
            "delivery_key": delivery_key,
            "branch_slug": branch_slug,
            "proposal_dir": str(proposal_dir),
            "proposal_path": str(proposal_dir / "proposal.json"),
            "proposal": existing_proposal,
        }

    if retrieved_on is not None:
        if not isinstance(retrieved_on, str) or not _ISO_DATE_RE.fullmatch(retrieved_on):
            raise ValueError(f"invalid retrieved_on date (expected YYYY-MM-DD): {retrieved_on!r}")
        date.fromisoformat(retrieved_on)
        retrieved_date = retrieved_on
    else:
        retrieved_date = _utc_date_from_timestamp(status_entry["fresh_as_of"], "status.fresh_as_of")

    prior = _select_prior_manifest(
        existing_manifests,
        prior_manifest=prior_manifest,
        candidate=candidate,
        sections=sections,
        title=title,
    )
    diff_report: dict | None = None
    prior_label: str | None = None
    if prior is not None:
        prior_path, prior_record = prior
        prior_label = _manifest_label(prior_path, manifests_dir)
        diff_report = uslm.diff_releases(prior_record, candidate, sections=sections)
        affected_sections = [s["identifier"] for s in diff_report["changed_sections"]]
        statute_changed_sections = [
            s["identifier"] for s in diff_report["changed_sections"] if s["statute_changed"]
        ]
        notes_only_sections = [
            s["identifier"] for s in diff_report["changed_sections"] if s["change"] == "notes_only"
        ]
        affected_subdivisions = [s["identifier"] for s in diff_report["changed_subdivisions"]]
        direct_changed_subdivisions = [
            s["identifier"] for s in diff_report["changed_subdivisions"] if s["direct_change"]
        ]
    else:
        affected_sections = [s["identifier"] for s in candidate["sections"]]
        statute_changed_sections = list(affected_sections)
        notes_only_sections = []
        affected_subdivisions = [
            sub["identifier"]
            for sec in candidate["sections"]
            for sub in sec["subdivisions"]
        ]
        direct_changed_subdivisions = list(affected_subdivisions)

    wrapped_manifest = {
        "applicability_review": {
            "effective_from": None,
            "effective_until": None,
            "status": "pending",
        },
        "retrieved_on": retrieved_date,
        "source": candidate,
    }

    proposal = {
        "affected_sections": affected_sections,
        "affected_subdivisions": affected_subdivisions,
        "applicability_review": "pending",
        "branch_slug": branch_slug,
        "byte_length": candidate["byte_length"],
        "delivery_key": delivery_key,
        "direct_changed_subdivisions": direct_changed_subdivisions,
        "doc_publication_name": candidate["doc_publication_name"],
        "files": {
            "diff": "diff.json" if diff_report is not None else None,
            "manifest": "manifest.json",
        },
        "matched_links": matched_links,
        "notes_only_sections": notes_only_sections,
        "prior_manifest": prior_label,
        "release_identifier": candidate["release_identifier"],
        "schema": SCHEMA_VERSION,
        "section_filter": candidate["section_filter"],
        "sha256": candidate["sha256"],
        "statute_changed_sections": statute_changed_sections,
        "tided_provenance": {
            "changed_since": status_entry.get("changed_since", ""),
            "content_sha256": status_entry["content_sha256"],
            "fresh_as_of": status_entry["fresh_as_of"],
            "module": status_entry["name"],
            "project": status_entry["project"],
            "source": status_entry.get("source", ""),
            "uri": status_entry["uri"],
        },
        "title": candidate["title"],
    }

    proposals_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=proposals_dir, prefix=".triage-stage-") as staging_root:
        staged = Path(staging_root) / "proposal"
        staged.mkdir()
        (staged / "manifest.json").write_bytes(_canonical_json_bytes(wrapped_manifest))
        if diff_report is not None:
            (staged / "diff.json").write_bytes(_canonical_json_bytes(diff_report))
        (staged / "proposal.json").write_bytes(_canonical_json_bytes(proposal))
        created = _publish_proposal_dir(staged, proposal_dir)

    if not created:
        existing_proposal = _verify_existing_proposal(
            proposal_dir, delivery_key, candidate["sha256"], candidate["section_filter"]
        )
        return {
            "schema": SCHEMA_VERSION,
            "action": "proposal_exists",
            "delivery_key": delivery_key,
            "branch_slug": branch_slug,
            "proposal_dir": str(proposal_dir),
            "proposal_path": str(proposal_dir / "proposal.json"),
            "proposal": existing_proposal,
        }

    return {
        "schema": SCHEMA_VERSION,
        "action": "proposal_created",
        "delivery_key": delivery_key,
        "branch_slug": branch_slug,
        "proposal_dir": str(proposal_dir),
        "proposal_path": str(proposal_dir / "proposal.json"),
        "proposal": proposal,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="TIDED project name")
    parser.add_argument("--module", default=DEFAULT_MODULE, help="TIDED links module name")
    parser.add_argument("--title", default=DEFAULT_TITLE, help="expected U.S. Code title number")
    parser.add_argument(
        "--tided-bin",
        type=Path,
        help="path to a local tided executable (mutually exclusive with --status-file/--links-file)",
    )
    parser.add_argument(
        "--status-file",
        type=Path,
        help="path to a saved `tided status -json` payload",
    )
    parser.add_argument(
        "--links-file",
        type=Path,
        help="path to a saved `tided read` envelope JSON or raw `shape = \"links\"` TSV file",
    )
    parser.add_argument(
        "--candidate-xml",
        type=Path,
        required=True,
        help="path to the downloaded candidate House OLRC Title 26 USLM XML file",
    )
    parser.add_argument(
        "--manifests-dir",
        type=Path,
        required=True,
        help="directory of existing pinned manifests (read-only; never overwritten)",
    )
    parser.add_argument(
        "--proposals-dir",
        type=Path,
        required=True,
        help="output directory for deterministic `<delivery_key>/proposal.json` bundles",
    )
    parser.add_argument(
        "--prior-manifest",
        type=Path,
        help="optional explicit prior schema-1 uslm-xml manifest for diff comparison",
    )
    parser.add_argument(
        "--section",
        action="append",
        dest="sections",
        help="restrict USLM inspection and diff to one or more section numbers or identifiers",
    )
    parser.add_argument(
        "--retrieved-on",
        help="UTC retrieval date YYYY-MM-DD for the candidate manifest (defaults to fresh_as_of date)",
    )
    parser.add_argument(
        "--link-pattern",
        help="optional regex override for matching Title 26 release links in the TIDED link index",
    )

    args = parser.parse_args(argv)

    has_bin = args.tided_bin is not None
    has_files = args.status_file is not None or args.links_file is not None
    if has_bin and has_files:
        raise ValueError("pass either --tided-bin or --status-file/--links-file, not both")
    if not has_bin:
        if args.status_file is None or args.links_file is None:
            raise ValueError("offline mode requires both --status-file and --links-file")
        status_raw = _read_bounded_bytes(args.status_file)
        links_raw = _read_bounded_bytes(args.links_file)
    else:
        status_raw, links_raw = fetch_from_tided(
            args.tided_bin,
            project=args.project,
            module=args.module,
        )

    result = triage_release(
        status_raw=status_raw,
        links_raw=links_raw,
        candidate_xml=args.candidate_xml,
        manifests_dir=args.manifests_dir,
        proposals_dir=args.proposals_dir,
        project=args.project,
        module=args.module,
        title=args.title,
        sections=args.sections,
        prior_manifest=args.prior_manifest,
        retrieved_on=args.retrieved_on,
        link_pattern=args.link_pattern,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"triage: {error}")
