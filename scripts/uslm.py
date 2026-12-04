"""Parse, fingerprint, verify, and diff House OLRC USLM XML Title 26 releases."""
from __future__ import annotations

import argparse
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import xml.etree.ElementTree as ET
from xml.parsers import expat


SCHEMA_VERSION = 1
DEFAULT_TITLE = "26"
PUBLISHER = "Office of the Law Revision Counsel, U.S. House of Representatives"
SOURCE_TYPE = "codified_statute"

USLM_NAMESPACES = frozenset({
    "http://xml.house.gov/schemas/uslm/1.0",
    "http://xml.house.gov/schemas/uslm/2.0",
})
DC_NS = "http://purl.org/dc/elements/1.1/"
DCTERMS_NS = "http://purl.org/dc/terms/"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
XML_NS = "http://www.w3.org/XML/1998/namespace"

MAX_XML_BYTES = 128 * 1024 * 1024
MAX_XML_DEPTH = 256

SUBDIVISION_TAGS = frozenset({
    "subsection",
    "paragraph",
    "subparagraph",
    "clause",
    "subclause",
    "item",
    "subitem",
    "subsubitem",
    "level",
})
NON_STATUTORY_TAGS = frozenset({"notes", "note", "sourceCredit"})
SKIP_WALK_TAGS = frozenset({
    "meta",
    "preface",
    "toc",
    "notes",
    "note",
    "sourceCredit",
    "quotedContent",
    "appendix",
})
MILESTONE_IGNORED_TAGS = frozenset({"page", "pageNum"})
VOLATILE_ATTRS = frozenset({
    "id",
    "style",
    "class",
    "pos",
    "posText",
    "posCount",
    f"{{{XML_NS}}}id",
})
CONTAINER_TAGS = frozenset({
    "section",
    "subsection",
    "paragraph",
    "subparagraph",
    "clause",
    "subclause",
    "item",
    "subitem",
    "subsubitem",
    "level",
    "notes",
    "note",
    "quotedContent",
    "table",
    "thead",
    "tbody",
    "tfoot",
    "tr",
    "colgroup",
})
LEAF_WRAPPER_SKIP = frozenset({"num", "heading", "content", "chapeau", "continuation"})

_TITLE_ID_RE = re.compile(r"^/us/usc/t([0-9]+[A-Za-z]?)$")
_SECTION_ID_RE = re.compile(r"^/us/usc/t([0-9]+[A-Za-z]?)/s([0-9]+[A-Za-z0-9.-]*)$")
_SECTION_NUM_RE = re.compile(r"^[0-9]+[A-Za-z0-9.-]*$")
_WHITESPACE_RE = re.compile(r"\s+")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FRAC_SEC_RE = re.compile(r"(\.\d+)(?=(?:[+-]\d{2}:\d{2}|Z)?$)")


def _split_tag(tag: str) -> tuple[str, str]:
    if tag.startswith("{"):
        namespace, _, local = tag[1:].partition("}")
        return namespace, local
    return "", tag


def _collapse_ws(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text)


def _normalize_inline_text(elem: ET.Element | None) -> str | None:
    if elem is None:
        return None
    parts = [chunk for chunk in elem.itertext() if chunk]
    joined = _collapse_ws("".join(parts)).strip()
    return joined or None


def _read_bounded(path: Path, limit: int | None = None) -> bytes:
    max_size = MAX_XML_BYTES if limit is None else limit
    data = bytearray()
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > max_size:
            raise ValueError("input must be a regular file within the size limit")
    except BaseException:
        os.close(fd)
        raise
    with os.fdopen(fd, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            if len(data) + len(chunk) > max_size:
                raise ValueError("input exceeded the size limit while reading")
            data.extend(chunk)
    return bytes(data)


def parse_xml(
    raw: bytes,
    *,
    max_bytes: int | None = None,
    max_depth: int | None = None,
) -> ET.Element:
    """Parse XML bytes safely with expat, rejecting DTDs, entities, and excessive depth."""
    byte_limit = MAX_XML_BYTES if max_bytes is None else max_bytes
    depth_limit = MAX_XML_DEPTH if max_depth is None else max_depth
    if not raw:
        raise ValueError("empty XML input")
    if len(raw) > byte_limit:
        raise ValueError("XML input exceeds maximum allowed size")

    builder = ET.TreeBuilder()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True
    depth = 0

    def _forbid_dtd(*_args):
        raise ValueError("DTD and entity declarations are not permitted")

    def _convert_name(name: str) -> str:
        if "}" in name:
            namespace, local = name.rsplit("}", 1)
            return f"{{{namespace}}}{local}"
        return name

    def _start(tag: str, attrs: dict[str, str]) -> None:
        nonlocal depth
        depth += 1
        if depth > depth_limit:
            raise ValueError("XML nesting exceeds maximum allowed depth")
        converted_attrs = {_convert_name(k): v for k, v in attrs.items()}
        builder.start(_convert_name(tag), converted_attrs)

    def _end(tag: str) -> None:
        nonlocal depth
        depth -= 1
        builder.end(_convert_name(tag))

    parser.StartDoctypeDeclHandler = _forbid_dtd
    parser.EntityDeclHandler = _forbid_dtd
    parser.UnparsedEntityDeclHandler = _forbid_dtd
    parser.ExternalEntityRefHandler = _forbid_dtd
    parser.StartElementHandler = _start
    parser.EndElementHandler = _end
    parser.CharacterDataHandler = builder.data

    try:
        parser.Parse(raw, True)
        root = builder.close()
    except expat.ExpatError as error:
        raise ValueError(f"malformed XML: {error}") from error

    if root is None:
        raise ValueError("XML document has no root element")
    return root


def _parse_iso_timestamp(value: str) -> str:
    candidate = value.strip()
    if not candidate:
        raise ValueError("empty dcterms:created timestamp")
    normalized = f"{candidate[:-1]}+00:00" if candidate.endswith("Z") else candidate
    # Pad or truncate variable-length RFC 3339 fractional seconds to 6 digits for Python 3.8-3.10.
    normalized = _FRAC_SEC_RE.sub(lambda m: f".{m.group(1)[1:7].ljust(6, '0')}", normalized)
    try:
        datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError(f"invalid dcterms:created timestamp: {candidate!r}") from error
    return candidate


def _extract_release_identifier(doc_publication_name: str) -> str:
    cleaned = doc_publication_name.strip()
    if not cleaned or any(ch in cleaned for ch in "\r\n\t"):
        raise ValueError("missing or malformed docPublicationName release identifier")
    if "@" in cleaned:
        channel, _, release_point = cleaned.partition("@")
        channel = channel.strip()
        release_point = release_point.strip()
        if not channel or not release_point or any(ch.isspace() for ch in release_point):
            raise ValueError(f"malformed docPublicationName release identifier: {doc_publication_name!r}")
        return release_point
    return cleaned


def _format_citation(identifier: str) -> str:
    base = identifier.split("#", 1)[0]
    parts = base.strip("/").split("/")
    if len(parts) < 4 or parts[0] != "us" or parts[1] != "usc" or not parts[2].startswith("t") or not parts[3].startswith("s"):
        raise ValueError(f"unexpected USLM identifier format: {identifier!r}")
    title = parts[2][1:]
    section = parts[3][1:]
    subdivision_suffix = "".join(f"({segment})" for segment in parts[4:])
    return f"{title} U.S.C. § {section}{subdivision_suffix}"


def _normalize_section_filter(sections: list[str] | tuple[str, ...] | None, title: str) -> list[str] | None:
    if sections is None:
        return None
    if isinstance(sections, (str, bytes, bytearray)) or not isinstance(sections, (list, tuple, set, frozenset)):
        raise ValueError("section_filter must be a non-string sequence or set of section strings")
    selected = []
    seen = set()
    for raw in sections:
        if not isinstance(raw, str):
            raise ValueError(f"section selector must be a string: {raw!r}")
        token = raw.strip()
        if not token:
            raise ValueError("empty section selector")
        match = _SECTION_ID_RE.fullmatch(token)
        if match:
            sec_title, sec_num = match.groups()
            if sec_title != title:
                raise ValueError(f"section selector {token!r} does not match title {title}")
        elif _SECTION_NUM_RE.fullmatch(token):
            sec_num = token
        else:
            raise ValueError(f"invalid section selector: {raw!r}")
        if sec_num not in seen:
            seen.add(sec_num)
            selected.append(sec_num)
    return sorted(selected)


def _canonical_tag(tag: str, uslm_ns: str) -> str:
    namespace, local = _split_tag(tag)
    if namespace == uslm_ns or not namespace:
        return local
    return f"{{{namespace}}}{local}"


def _canonical_attrs(elem: ET.Element) -> list[list[str]]:
    attrs = []
    for key, value in elem.attrib.items():
        if key in VOLATILE_ATTRS:
            continue
        namespace, _ = _split_tag(key)
        if namespace == XSI_NS:
            continue
        attrs.append([key, value])
    attrs.sort(key=lambda item: item[0])
    return attrs


def _canonical_node(
    elem: ET.Element,
    uslm_ns: str,
    *,
    exclude_non_statutory: bool = False,
    exclude_child_subdivisions: bool = False,
    in_quoted: bool = False,
    in_leaf_wrapper: bool = False,
) -> list:
    namespace, local = _split_tag(elem.tag)
    is_container = (namespace == uslm_ns and local in CONTAINER_TAGS)
    next_in_quoted = in_quoted or (namespace == uslm_ns and local == "quotedContent")
    next_in_leaf_wrapper = in_leaf_wrapper or (namespace == uslm_ns and local in LEAF_WRAPPER_SKIP)

    items: list = []
    pending_text = elem.text or ""

    def _flush_text(text_chunk: str, *, at_start: bool, at_end: bool) -> None:
        if not text_chunk:
            return
        if is_container and not text_chunk.strip():
            return
        collapsed = _collapse_ws(text_chunk)
        if at_start:
            collapsed = collapsed.lstrip()
        if at_end:
            collapsed = collapsed.rstrip()
        if collapsed:
            items.append(collapsed)

    kept_children: list[tuple[str, ET.Element]] = []
    for child in elem:
        c_ns, c_local = _split_tag(child.tag)
        if c_ns == uslm_ns and c_local in MILESTONE_IGNORED_TAGS:
            pending_text += child.tail or ""
            continue
        if (
            exclude_non_statutory
            and not next_in_quoted
            and c_ns == uslm_ns
            and c_local in NON_STATUTORY_TAGS
        ):
            pending_text += child.tail or ""
            continue
        if (
            exclude_child_subdivisions
            and not next_in_quoted
            and not next_in_leaf_wrapper
            and c_ns == uslm_ns
            and c_local in SUBDIVISION_TAGS
            and (child.attrib.get("identifier") or "").strip()
        ):
            pending_text += child.tail or ""
            continue
        kept_children.append((pending_text, child))
        pending_text = child.tail or ""

    if not kept_children:
        _flush_text(pending_text, at_start=True, at_end=True)
    else:
        for index, (before_text, child) in enumerate(kept_children):
            _flush_text(before_text, at_start=(index == 0), at_end=False)
            items.append(
                _canonical_node(
                    child,
                    uslm_ns,
                    exclude_non_statutory=exclude_non_statutory,
                    exclude_child_subdivisions=exclude_child_subdivisions,
                    in_quoted=next_in_quoted,
                    in_leaf_wrapper=next_in_leaf_wrapper,
                )
            )
        _flush_text(pending_text, at_start=False, at_end=True)

    return [_canonical_tag(elem.tag, uslm_ns), _canonical_attrs(elem), items]


def _digest_canonical(payload) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _collect_notes(
    elem: ET.Element,
    uslm_ns: str,
    *,
    descend_subdivisions: bool,
    in_leaf_wrapper: bool = False,
) -> list[ET.Element]:
    collected: list[ET.Element] = []
    for child in elem:
        namespace, local = _split_tag(child.tag)
        if namespace != uslm_ns:
            continue
        if local in NON_STATUTORY_TAGS:
            collected.append(child)
        elif local == "quotedContent":
            continue
        elif local in LEAF_WRAPPER_SKIP:
            collected.extend(
                _collect_notes(
                    child,
                    uslm_ns,
                    descend_subdivisions=descend_subdivisions,
                    in_leaf_wrapper=True,
                )
            )
        elif local in SUBDIVISION_TAGS:
            is_indexed_child = (not in_leaf_wrapper) and bool((child.attrib.get("identifier") or "").strip())
            if not is_indexed_child or descend_subdivisions:
                collected.extend(
                    _collect_notes(
                        child,
                        uslm_ns,
                        descend_subdivisions=descend_subdivisions,
                        in_leaf_wrapper=in_leaf_wrapper,
                    )
                )
        else:
            collected.extend(
                _collect_notes(
                    child,
                    uslm_ns,
                    descend_subdivisions=descend_subdivisions,
                    in_leaf_wrapper=in_leaf_wrapper,
                )
            )
    return collected


def _notes_digest(elem: ET.Element, uslm_ns: str, *, descend_subdivisions: bool) -> str | None:
    notes = _collect_notes(elem, uslm_ns, descend_subdivisions=descend_subdivisions)
    if not notes:
        return None
    canonical = [_canonical_node(note, uslm_ns) for note in notes]
    return _digest_canonical(["$notes", canonical])


def _direct_child(elem: ET.Element, namespace: str, local: str) -> ET.Element | None:
    target = f"{{{namespace}}}{local}" if namespace else local
    return elem.find(target)


def _allocate_identifier(
    raw_identifier: str,
    seen_counts: dict[str, int],
    duplicates: list[str],
) -> str:
    count = seen_counts.get(raw_identifier, 0) + 1
    seen_counts[raw_identifier] = count
    if count == 1:
        return raw_identifier
    if count == 2:
        duplicates.append(raw_identifier)
    return f"{raw_identifier}#{count}"


def _extract_subdivisions(
    parent_elem: ET.Element,
    parent_id: str,
    section_raw_id: str,
    uslm_ns: str,
    seen_counts: dict[str, int],
    duplicates: list[str],
    out: list[dict],
) -> None:
    for child in parent_elem:
        namespace, local = _split_tag(child.tag)
        if namespace != uslm_ns or local in SKIP_WALK_TAGS or local in LEAF_WRAPPER_SKIP:
            continue
        if local in SUBDIVISION_TAGS:
            raw_id = (child.attrib.get("identifier") or "").strip()
            num_elem = _direct_child(child, uslm_ns, "num")
            if not raw_id:
                if num_elem is not None:
                    raise ValueError(f"numbered <{local}> under {parent_id} is missing @identifier")
                _extract_subdivisions(child, parent_id, section_raw_id, uslm_ns, seen_counts, duplicates, out)
                continue
            if not raw_id.startswith(section_raw_id + "/"):
                raise ValueError(
                    f"subdivision identifier {raw_id!r} does not belong to section {section_raw_id!r}"
                )
            sub_id = _allocate_identifier(raw_id, seen_counts, duplicates)
            heading_elem = _direct_child(child, uslm_ns, "heading")
            statute_tree = _canonical_node(child, uslm_ns, exclude_non_statutory=True)
            own_tree = _canonical_node(
                child,
                uslm_ns,
                exclude_non_statutory=True,
                exclude_child_subdivisions=True,
            )
            out.append({
                "identifier": sub_id,
                "parent": parent_id,
                "kind": local,
                "citation": _format_citation(sub_id),
                "num": _normalize_inline_text(num_elem),
                "num_value": num_elem.attrib.get("value") if num_elem is not None else None,
                "heading": _normalize_inline_text(heading_elem),
                "status": child.attrib.get("status"),
                "sha256": _digest_canonical(statute_tree),
                "own_sha256": _digest_canonical(own_tree),
                "notes_sha256": _notes_digest(child, uslm_ns, descend_subdivisions=False),
            })
            _extract_subdivisions(child, sub_id, section_raw_id, uslm_ns, seen_counts, duplicates, out)
        else:
            _extract_subdivisions(child, parent_id, section_raw_id, uslm_ns, seen_counts, duplicates, out)


def _walk_sections(elem: ET.Element, uslm_ns: str, out: list[ET.Element]) -> None:
    for child in elem:
        namespace, local = _split_tag(child.tag)
        if namespace != uslm_ns or local in SKIP_WALK_TAGS:
            continue
        if local == "section":
            out.append(child)
        else:
            _walk_sections(child, uslm_ns, out)


def inspect_xml(
    raw: bytes,
    *,
    sections: list[str] | tuple[str, ...] | None = None,
    expected_title: str | None = DEFAULT_TITLE,
) -> dict:
    """Parse one House OLRC USLM XML release and return deterministic digests."""
    root = parse_xml(raw)
    uslm_ns, root_local = _split_tag(root.tag)
    if root_local != "uscDoc" or uslm_ns not in USLM_NAMESPACES:
        raise ValueError("expected a House OLRC USLM <uscDoc> document")

    doc_identifier = (root.attrib.get("identifier") or "").strip()
    id_match = _TITLE_ID_RE.fullmatch(doc_identifier)
    if not id_match:
        raise ValueError(f"missing or invalid root @identifier: {doc_identifier!r}")
    title_from_id = id_match.group(1)

    meta = _direct_child(root, uslm_ns, "meta")
    if meta is None:
        raise ValueError("USLM document is missing <meta>")

    doc_number = _normalize_inline_text(_direct_child(meta, uslm_ns, "docNumber"))
    if not doc_number or doc_number != title_from_id:
        raise ValueError(
            f"<docNumber> ({doc_number!r}) does not match root @identifier ({doc_identifier!r})"
        )
    if expected_title is not None and doc_number != str(expected_title):
        raise ValueError(f"expected Title {expected_title}, got Title {doc_number}")

    dc_type = _normalize_inline_text(_direct_child(meta, DC_NS, "type"))
    if dc_type is not None and dc_type != "USCTitle":
        raise ValueError(f"expected USCTitle document type, got {dc_type!r}")

    doc_publication_name = _normalize_inline_text(_direct_child(meta, uslm_ns, "docPublicationName"))
    if not doc_publication_name:
        raise ValueError("USLM <meta> is missing <docPublicationName> release identifier")
    release_identifier = _extract_release_identifier(doc_publication_name)

    created_raw = _normalize_inline_text(_direct_child(meta, DCTERMS_NS, "created"))
    created = _parse_iso_timestamp(created_raw) if created_raw is not None else None

    positive_law = None
    for prop in meta.findall(f"{{{uslm_ns}}}property"):
        if prop.attrib.get("role") == "is-positive-law":
            val = (_normalize_inline_text(prop) or "").lower()
            if val == "yes":
                positive_law = True
            elif val == "no":
                positive_law = False
            else:
                raise ValueError(f"unexpected is-positive-law value: {val!r}")

    main = _direct_child(root, uslm_ns, "main")
    if main is None:
        raise ValueError("USLM document is missing <main>")

    title_elem = _direct_child(main, uslm_ns, "title")
    if title_elem is not None:
        inner_id = (title_elem.attrib.get("identifier") or "").strip()
        if inner_id and inner_id != doc_identifier:
            raise ValueError(
                f"<title> @identifier ({inner_id!r}) does not match root @identifier ({doc_identifier!r})"
            )

    section_filter = _normalize_section_filter(sections, doc_number)
    filter_set = set(section_filter) if section_filter is not None else None

    section_elements: list[ET.Element] = []
    _walk_sections(main, uslm_ns, section_elements)

    seen_counts: dict[str, int] = {}
    duplicates: list[str] = []
    section_records: list[dict] = []

    for sec_elem in section_elements:
        raw_id = (sec_elem.attrib.get("identifier") or "").strip()
        sec_match = _SECTION_ID_RE.fullmatch(raw_id)
        if not sec_match or sec_match.group(1) != doc_number:
            raise ValueError(f"missing or mismatched section @identifier: {raw_id!r}")
        sec_num = sec_match.group(2)
        if filter_set is not None and sec_num not in filter_set:
            continue

        sec_id = _allocate_identifier(raw_id, seen_counts, duplicates)
        num_elem = _direct_child(sec_elem, uslm_ns, "num")
        heading_elem = _direct_child(sec_elem, uslm_ns, "heading")

        subdivisions: list[dict] = []
        _extract_subdivisions(sec_elem, sec_id, raw_id, uslm_ns, seen_counts, duplicates, subdivisions)

        section_records.append({
            "identifier": sec_id,
            "section": sec_num,
            "citation": _format_citation(sec_id),
            "num": _normalize_inline_text(num_elem),
            "heading": _normalize_inline_text(heading_elem),
            "status": sec_elem.attrib.get("status"),
            "sha256": _digest_canonical(_canonical_node(sec_elem, uslm_ns)),
            "statute_sha256": _digest_canonical(
                _canonical_node(sec_elem, uslm_ns, exclude_non_statutory=True)
            ),
            "notes_sha256": _notes_digest(sec_elem, uslm_ns, descend_subdivisions=True),
            "subdivisions": subdivisions,
        })

    return {
        "schema": SCHEMA_VERSION,
        "format": "uslm-xml",
        "source_type": SOURCE_TYPE,
        "publisher": PUBLISHER,
        "uslm_namespace": uslm_ns,
        "title": doc_number,
        "identifier": doc_identifier,
        "doc_title": _normalize_inline_text(_direct_child(meta, DC_NS, "title")),
        "doc_type": dc_type,
        "doc_publication_name": doc_publication_name,
        "release_identifier": release_identifier,
        "dc_publisher": _normalize_inline_text(_direct_child(meta, DC_NS, "publisher")),
        "dc_creator": _normalize_inline_text(_direct_child(meta, DC_NS, "creator")),
        "created": created,
        "positive_law": positive_law,
        "byte_length": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "section_filter": section_filter,
        "duplicate_identifiers": sorted(duplicates),
        "sections": section_records,
    }


def inspect_file(
    path: Path,
    *,
    sections: list[str] | tuple[str, ...] | None = None,
    expected_title: str | None = DEFAULT_TITLE,
) -> dict:
    """Read a local USLM XML file within bounds and inspect it."""
    return inspect_xml(_read_bounded(path), sections=sections, expected_title=expected_title)


def _require_nonempty_str(record: dict, key: str, context: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{context} is missing non-empty string field {key!r}")
    return value


def _require_optional_str(record: dict, key: str, context: str, *, required_key: bool = False) -> None:
    if key not in record:
        if required_key:
            raise ValueError(f"{context} is missing field {key!r}")
        return
    value = record[key]
    if value is not None and not isinstance(value, str):
        raise ValueError(f"{context} field {key!r} must be a string or null")


def _validate_subdivision_record(sub: object, sec_context: str, idx: int, seen_ids: set[str]) -> None:
    context = f"{sec_context} subdivision[{idx}]"
    if not isinstance(sub, dict):
        raise ValueError(f"{context} must be a JSON object")
    sub_id = _require_nonempty_str(sub, "identifier", context)
    if sub_id in seen_ids:
        raise ValueError(f"{sec_context} contains duplicate subdivision identifier {sub_id!r}")
    seen_ids.add(sub_id)
    for field in ("parent", "kind", "citation", "sha256", "own_sha256"):
        _require_nonempty_str(sub, field, context)
    _require_optional_str(sub, "notes_sha256", context, required_key=True)
    if sub["notes_sha256"] == "":
        raise ValueError(f"{context} field 'notes_sha256' must be a non-empty string or null")
    for opt_field in ("num", "num_value", "heading", "status"):
        _require_optional_str(sub, opt_field, context)


def _validate_section_record(sec: object, idx: int, seen_ids: set[str]) -> None:
    context = f"manifest sections[{idx}]"
    if not isinstance(sec, dict):
        raise ValueError(f"{context} must be a JSON object")
    sec_id = _require_nonempty_str(sec, "identifier", context)
    if sec_id in seen_ids:
        raise ValueError(f"manifest contains duplicate section identifier {sec_id!r}")
    seen_ids.add(sec_id)
    for field in ("section", "citation", "sha256", "statute_sha256"):
        _require_nonempty_str(sec, field, context)
    _require_optional_str(sec, "notes_sha256", context, required_key=True)
    if sec["notes_sha256"] == "":
        raise ValueError(f"{context} field 'notes_sha256' must be a non-empty string or null")
    for opt_field in ("num", "heading", "status"):
        _require_optional_str(sec, opt_field, context)
    subdivisions = sec.get("subdivisions")
    if not isinstance(subdivisions, list):
        raise ValueError(f"{context} field 'subdivisions' must be a list")
    seen_sub_ids: set[str] = set()
    for sub_idx, sub in enumerate(subdivisions):
        _validate_subdivision_record(sub, context, sub_idx, seen_sub_ids)


def _validate_manifest_record(record: dict) -> dict:
    schema = record.get("schema")
    if isinstance(schema, bool) or schema != SCHEMA_VERSION or record.get("format") != "uslm-xml":
        raise ValueError("manifest is not a schema-1 uslm-xml record")
    title = _require_nonempty_str(record, "title", "manifest")
    for field in ("doc_publication_name", "release_identifier", "sha256"):
        _require_nonempty_str(record, field, "manifest")
    byte_length = record.get("byte_length")
    if isinstance(byte_length, bool) or not isinstance(byte_length, int) or byte_length < 0:
        raise ValueError("manifest field 'byte_length' must be a non-negative integer")
    if "created" in record:
        _require_optional_str(record, "created", "manifest")
    if "positive_law" in record and record["positive_law"] is not None and not isinstance(record["positive_law"], bool):
        raise ValueError("manifest field 'positive_law' must be a boolean or null")
    if "duplicate_identifiers" in record:
        dups = record["duplicate_identifiers"]
        if not isinstance(dups, list) or not all(isinstance(item, str) and item.strip() for item in dups):
            raise ValueError("manifest field 'duplicate_identifiers' must be a list of non-empty strings")
    if record.get("section_filter") is not None:
        _normalize_section_filter(record["section_filter"], title)
    sections = record.get("sections")
    if not isinstance(sections, list):
        raise ValueError("manifest field 'sections' must be a list")
    seen_sec_ids: set[str] = set()
    for idx, sec in enumerate(sections):
        _validate_section_record(sec, idx, seen_sec_ids)
    return record


def _unwrap_manifest(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("manifest must be a JSON object")
    if "source" in payload:
        if not isinstance(payload["source"], dict):
            raise ValueError("manifest 'source' must be a JSON object")
        if "retrieved_on" in payload:
            retrieved_on = payload["retrieved_on"]
            if not isinstance(retrieved_on, str) or not _ISO_DATE_RE.fullmatch(retrieved_on):
                raise ValueError(f"invalid retrieved_on date (expected YYYY-MM-DD): {retrieved_on!r}")
            date.fromisoformat(retrieved_on)
        record = payload["source"]
    else:
        record = payload
    return _validate_manifest_record(record)


def load_manifest(path: Path) -> dict:
    """Load a raw or wrapped schema-1 uslm-xml JSON manifest."""
    raw = _read_bounded(path)
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid JSON manifest: {error}") from error
    return _unwrap_manifest(payload)


def verify_manifest(manifest: dict, xml_raw: bytes) -> dict:
    """Verify raw XML bytes against a schema-1 uslm-xml manifest (raw or wrapped)."""
    expected = _unwrap_manifest(manifest)
    actual = inspect_xml(
        xml_raw,
        sections=expected.get("section_filter"),
        expected_title=expected.get("title"),
    )
    if actual == expected:
        return actual

    mismatches = []
    for key in sorted(actual.keys() | expected.keys()):
        if key == "sections":
            continue
        if actual.get(key) != expected.get(key):
            mismatches.append(key)

    expected_secs = {sec["identifier"]: sec for sec in expected.get("sections", [])}
    actual_secs = {sec["identifier"]: sec for sec in actual.get("sections", [])}
    for sec_id in sorted(expected_secs.keys() | actual_secs.keys()):
        if expected_secs.get(sec_id) != actual_secs.get(sec_id):
            mismatches.append(f"section:{sec_id}")

    if not mismatches:
        mismatches.append("sections:order")
    raise ValueError(
        f"{expected.get('doc_publication_name', 'uslm-xml')}: mismatch in {', '.join(mismatches)}"
    )


def _ordered_union(before_ids: list[str], after_ids: list[str]) -> list[str]:
    """Combine identifier sequences in deterministic statutory reading order."""
    after_set = set(after_ids)
    removed_after_anchor: dict[str | None, list[str]] = {}
    anchor: str | None = None
    for item in before_ids:
        if item in after_set:
            anchor = item
        else:
            removed_after_anchor.setdefault(anchor, []).append(item)

    result: list[str] = []
    result.extend(removed_after_anchor.get(None, ()))
    for item in after_ids:
        result.append(item)
        result.extend(removed_after_anchor.get(item, ()))
    return result


def _filter_release(release: dict, sections: list[str] | tuple[str, ...] | None) -> dict:
    if sections is None:
        return release
    selected = _normalize_section_filter(sections, release["title"])
    existing_filter = release.get("section_filter")
    if existing_filter is not None:
        normalized_existing = _normalize_section_filter(existing_filter, release["title"])
        missing = sorted(set(selected) - set(normalized_existing))
        if missing:
            raise ValueError(
                f"requested sections not covered by manifest section_filter: {', '.join(missing)}"
            )
    selected_set = set(selected)
    filtered = dict(release)
    filtered["section_filter"] = selected
    filtered["sections"] = [sec for sec in release["sections"] if sec["section"] in selected_set]
    return filtered


def _release_header(release: dict) -> dict:
    return {
        "doc_publication_name": release["doc_publication_name"],
        "release_identifier": release["release_identifier"],
        "created": release.get("created"),
        "byte_length": release["byte_length"],
        "sha256": release["sha256"],
    }


def _subdivision_change_record(
    sec_id: str,
    section: str,
    b_sub: dict | None,
    a_sub: dict | None,
    *,
    change: str,
    direct_change: bool,
    notes_changed: bool,
) -> dict:
    ref = a_sub if a_sub is not None else b_sub
    return {
        "identifier": ref["identifier"],
        "section_identifier": sec_id,
        "section": section,
        "parent": ref["parent"],
        "kind": ref["kind"],
        "citation": ref["citation"],
        "change": change,
        "direct_change": direct_change,
        "notes_changed": notes_changed,
        "before_sha256": b_sub["sha256"] if b_sub is not None else None,
        "after_sha256": a_sub["sha256"] if a_sub is not None else None,
        "before_own_sha256": b_sub["own_sha256"] if b_sub is not None else None,
        "after_own_sha256": a_sub["own_sha256"] if a_sub is not None else None,
    }


def _section_change_record(
    b_sec: dict | None,
    a_sec: dict | None,
    *,
    change: str,
    statute_changed: bool,
    notes_changed: bool,
    changed_subdivision_ids: list[str],
) -> dict:
    ref = a_sec if a_sec is not None else b_sec
    return {
        "identifier": ref["identifier"],
        "section": ref["section"],
        "citation": ref["citation"],
        "change": change,
        "statute_changed": statute_changed,
        "notes_changed": notes_changed,
        "before_sha256": b_sec["sha256"] if b_sec is not None else None,
        "after_sha256": a_sec["sha256"] if a_sec is not None else None,
        "before_statute_sha256": b_sec["statute_sha256"] if b_sec is not None else None,
        "after_statute_sha256": a_sec["statute_sha256"] if a_sec is not None else None,
        "before_notes_sha256": b_sec["notes_sha256"] if b_sec is not None else None,
        "after_notes_sha256": a_sec["notes_sha256"] if a_sec is not None else None,
        "changed_subdivisions": changed_subdivision_ids,
    }


def diff_releases(
    before: dict,
    after: dict,
    *,
    sections: list[str] | tuple[str, ...] | None = None,
) -> dict:
    """Compare two parsed USLM releases and report changed sections and subdivisions."""
    before_rec = _unwrap_manifest(before)
    after_rec = _unwrap_manifest(after)
    if before_rec["title"] != after_rec["title"]:
        raise ValueError(
            f"cannot diff different titles: Title {before_rec['title']} vs Title {after_rec['title']}"
        )
    if sections is None and before_rec.get("section_filter") != after_rec.get("section_filter"):
        raise ValueError(
            "cannot diff releases with mismatched section_filter scopes; pass --section explicitly"
        )

    before_rec = _filter_release(before_rec, sections)
    after_rec = _filter_release(after_rec, sections)
    section_filter = before_rec.get("section_filter")

    before_secs = {sec["identifier"]: sec for sec in before_rec["sections"]}
    after_secs = {sec["identifier"]: sec for sec in after_rec["sections"]}
    all_sec_ids = _ordered_union(
        [sec["identifier"] for sec in before_rec["sections"]],
        [sec["identifier"] for sec in after_rec["sections"]],
    )

    changed_sections: list[dict] = []
    changed_subdivisions: list[dict] = []
    summary = {
        "sections_added": 0,
        "sections_removed": 0,
        "sections_statute_changed": 0,
        "sections_notes_only_changed": 0,
        "sections_unchanged": 0,
        "subdivisions_added": 0,
        "subdivisions_removed": 0,
        "subdivisions_modified": 0,
        "subdivisions_notes_only_changed": 0,
        "subdivisions_direct_changed": 0,
        "subdivisions_unchanged": 0,
    }

    for sec_id in all_sec_ids:
        b_sec = before_secs.get(sec_id)
        a_sec = after_secs.get(sec_id)

        if b_sec is None or a_sec is None:
            added = b_sec is None
            ref_sec = a_sec if added else b_sec
            change = "added" if added else "removed"
            summary["sections_added" if added else "sections_removed"] += 1
            sec_sub_ids = []
            for sub in ref_sec["subdivisions"]:
                summary["subdivisions_added" if added else "subdivisions_removed"] += 1
                summary["subdivisions_direct_changed"] += 1
                sec_sub_ids.append(sub["identifier"])
                changed_subdivisions.append(
                    _subdivision_change_record(
                        sec_id,
                        ref_sec["section"],
                        None if added else sub,
                        sub if added else None,
                        change=change,
                        direct_change=True,
                        notes_changed=sub["notes_sha256"] is not None,
                    )
                )
            changed_sections.append(
                _section_change_record(
                    b_sec,
                    a_sec,
                    change=change,
                    statute_changed=True,
                    notes_changed=ref_sec["notes_sha256"] is not None,
                    changed_subdivision_ids=sec_sub_ids,
                )
            )
            continue

        b_subs = {sub["identifier"]: sub for sub in b_sec["subdivisions"]}
        a_subs = {sub["identifier"]: sub for sub in a_sec["subdivisions"]}
        all_sub_ids = _ordered_union(
            [sub["identifier"] for sub in b_sec["subdivisions"]],
            [sub["identifier"] for sub in a_sec["subdivisions"]],
        )

        sec_changed_sub_ids: list[str] = []
        for sub_id in all_sub_ids:
            b_sub = b_subs.get(sub_id)
            a_sub = a_subs.get(sub_id)
            if b_sub is None or a_sub is None:
                added = b_sub is None
                ref_sub = a_sub if added else b_sub
                summary["subdivisions_added" if added else "subdivisions_removed"] += 1
                summary["subdivisions_direct_changed"] += 1
                sec_changed_sub_ids.append(sub_id)
                changed_subdivisions.append(
                    _subdivision_change_record(
                        sec_id,
                        a_sec["section"],
                        b_sub,
                        a_sub,
                        change="added" if added else "removed",
                        direct_change=True,
                        notes_changed=ref_sub["notes_sha256"] is not None,
                    )
                )
                continue

            sub_statute_changed = b_sub["sha256"] != a_sub["sha256"]
            sub_notes_changed = b_sub["notes_sha256"] != a_sub["notes_sha256"]
            if not sub_statute_changed and not sub_notes_changed:
                summary["subdivisions_unchanged"] += 1
                continue
            if sub_statute_changed:
                sub_change = "modified"
                direct_change = b_sub["own_sha256"] != a_sub["own_sha256"]
                summary["subdivisions_modified"] += 1
                if direct_change:
                    summary["subdivisions_direct_changed"] += 1
            else:
                sub_change = "notes_only"
                direct_change = False
                summary["subdivisions_notes_only_changed"] += 1
            sec_changed_sub_ids.append(sub_id)
            changed_subdivisions.append(
                _subdivision_change_record(
                    sec_id,
                    a_sec["section"],
                    b_sub,
                    a_sub,
                    change=sub_change,
                    direct_change=direct_change,
                    notes_changed=sub_notes_changed,
                )
            )

        statute_changed = b_sec["statute_sha256"] != a_sec["statute_sha256"]
        notes_changed = b_sec["notes_sha256"] != a_sec["notes_sha256"]
        if not statute_changed and not notes_changed and not sec_changed_sub_ids:
            summary["sections_unchanged"] += 1
            continue

        sec_change = "modified" if statute_changed else "notes_only"
        summary["sections_statute_changed" if statute_changed else "sections_notes_only_changed"] += 1
        changed_sections.append(
            _section_change_record(
                b_sec,
                a_sec,
                change=sec_change,
                statute_changed=statute_changed,
                notes_changed=notes_changed,
                changed_subdivision_ids=sec_changed_sub_ids,
            )
        )

    return {
        "schema": SCHEMA_VERSION,
        "format": "uslm-xml-diff",
        "title": before_rec["title"],
        "before": _release_header(before_rec),
        "after": _release_header(after_rec),
        "section_filter": section_filter,
        "raw_bytes_changed": before_rec["sha256"] != after_rec["sha256"],
        "release_changed": before_rec["doc_publication_name"] != after_rec["doc_publication_name"],
        "summary": summary,
        "changed_sections": changed_sections,
        "changed_subdivisions": changed_subdivisions,
    }


def _load_release_input(
    path: Path,
    *,
    sections: list[str] | tuple[str, ...] | None = None,
    expected_title: str | None = DEFAULT_TITLE,
) -> dict:
    if path.suffix.lower() == ".json":
        record = load_manifest(path)
        if expected_title is not None and record["title"] != str(expected_title):
            raise ValueError(f"expected Title {expected_title}, got Title {record['title']}")
        return _filter_release(record, sections)
    return inspect_file(path, sections=sections, expected_title=expected_title)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    inspect_cmd = commands.add_parser(
        "inspect",
        help="emit deterministic release, section, and subdivision metadata for a USLM XML file",
    )
    inspect_cmd.add_argument("file", type=Path)
    inspect_cmd.add_argument(
        "--section",
        action="append",
        dest="sections",
        help="restrict section digests to one or more section numbers or USLM section identifiers",
    )
    inspect_cmd.add_argument(
        "--title",
        default=DEFAULT_TITLE,
        help="expected U.S. Code title number (default: 26)",
    )

    verify_cmd = commands.add_parser(
        "verify",
        help="verify a local USLM XML file against a pinned schema-1 manifest",
    )
    verify_cmd.add_argument("manifest", type=Path)
    verify_cmd.add_argument("--file", type=Path, required=True)

    diff_cmd = commands.add_parser(
        "diff",
        help="compare two USLM XML releases or schema-1 JSON manifests and report changed subdivisions",
    )
    diff_cmd.add_argument("before", type=Path)
    diff_cmd.add_argument("after", type=Path)
    diff_cmd.add_argument(
        "--section",
        action="append",
        dest="sections",
        help="restrict comparison to one or more section numbers or USLM section identifiers",
    )
    diff_cmd.add_argument(
        "--title",
        default=DEFAULT_TITLE,
        help="expected U.S. Code title number (default: 26)",
    )

    args = parser.parse_args(argv)

    if args.command == "inspect":
        record = inspect_file(args.file, sections=args.sections, expected_title=args.title)
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0

    if args.command == "verify":
        manifest = load_manifest(args.manifest)
        actual = verify_manifest(manifest, _read_bounded(args.file))
        print(f"verified {actual['doc_publication_name']} {actual['sha256']}")
        return 0

    before = _load_release_input(args.before, sections=args.sections, expected_title=args.title)
    after = _load_release_input(args.after, sections=args.sections, expected_title=args.title)
    report = diff_releases(before, after, sections=args.sections)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(f"uslm: {error}")
