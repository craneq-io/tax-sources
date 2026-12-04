# Roadmap

Grouped by milestone. Delivery state lives in [`docs/PHASES.md`](docs/PHASES.md).
This repository records immutable official source bytes, deterministic digests, and review
proposals; legal applicability always requires separate domain review.

## M0 — Federal registry, GovInfo HTML verification, and archival intake

- Checked-in [`registry/us-federal.json`](registry/us-federal.json) mapping official U.S. federal
  discovery series (`usc`, `plaw`, `fr`, `cfr`, `irb`, `irs-forms`), pinned manifests under
  `manifests/usc/26/`, and enacted amendment evidence under `evidence/`.
- [`scripts/govinfo.py`](scripts/govinfo.py) for GovInfo HTML inspection and statutory-body hash
  verification (`tests/test_govinfo.py`).
- [`scripts/ingest.py`](scripts/ingest.py) for bounded, atomic PDF/text archival intake
  (`tests/test_ingest.py`).

## M1 — Structured Title 26 USLM XML intake and semantic diff

- [`scripts/uslm.py`](scripts/uslm.py) for official House OLRC Title 26 USLM XML releases
  (`inspect`, `verify`, `diff`, `tests/test_uslm.py`).
- Deterministic section (`sha256`, `statute_sha256`, `notes_sha256`) and subdivision (`sha256`,
  `own_sha256`) canonical hashing that distinguishes direct statutory edits, descendant-propagated
  edits, notes-only edits, and pure formatting churn, with strict manifest record-shape validation
  before comparison.

## M2 — Declarative release monitoring and idempotent triage

- [`tided.toml`](tided.toml) declaring read-only monitoring modules for the federal discovery
  series and House OLRC Title 26 download/classification indexes.
- [`scripts/triage.py`](scripts/triage.py) verifying feed health (`stale == false`, zero errors,
  digest match), official HTTPS source origins and expected paths, and streaming subprocess output
  bounds, generating one idempotent review proposal per canonical `delivery_key` without
  overwriting existing pinned manifests (`tests/test_triage.py`).

## M3 — Container pod verification with pinned official deliveries

- Native arm64 Darwin container pod run verifying byte-pinned official artifacts (IRS Rev. Proc.
  2025-32 via Poppler `pdfinfo`/`pdftotext` and an official House OLRC `usc26.xml` release point).

## M4 — Multi-series and jurisdictional expansion

- Structured adapters for Annual CFR XML, Federal Register entries, Internal Revenue Bulletin
  items, and state statutory sources as engine coverage expands.
