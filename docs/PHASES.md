# Phases

The YAML block is authoritative; the prose after it is a mirror for reading. Each phase lists the
test or verification command that checks its acceptance criteria; native container pod verification
lives in M3 and remains `todo` until executed in the target container environment.

```yaml
schema: phases/v1
current_phase: M3
updated: 2026-12-03
updated_by: veronaimars
phases:
  - id: M0
    title: Pinned federal registry, GovInfo HTML verification, and archival intake
    status: done
    depends_on: []
    subphases:
      - id: M0.1
        title: Registry, pinned manifests, GovInfo verifier, and archival PDF/text ingestor
        status: done
        deliverables:
          - id: M0.1-d1
            done: true
            desc: registry/us-federal.json declares federal series and pins every referenced manifest and evidence path
          - id: M0.1-d2
            done: true
            desc: scripts/govinfo.py inspects and verifies GovInfo Code-section HTML whole-file and statutory-body SHA-256 digests
          - id: M0.1-d3
            done: true
            desc: scripts/ingest.py archives UTF-8 text and PDF deliveries atomically with size, page, and timeout ceilings
        acceptance:
          - id: M0.1-a1
            met: true
            check: python3 -m unittest tests/test_govinfo.py tests/test_ingest.py -v passes with all registry evidence files present
            method: unit
  - id: M1
    title: Structured Title 26 USLM XML intake and semantic diff
    status: done
    depends_on: [M0]
    subphases:
      - id: M1.1
        title: House OLRC Title 26 USLM XML canonical inspection, verification, and diff
        status: done
        deliverables:
          - id: M1.1-d1
            done: true
            desc: scripts/uslm.py parses USLM 1.0/2.0 Title 26 releases with DTD rejection, regular-file checks, size/depth limits, manifest record-shape validation, and deterministic section/subdivision digests
          - id: M1.1-d2
            done: true
            desc: scripts/uslm.py diff separates direct statutory edits, descendant-propagated changes, editorial notes-only changes, and pure formatting changes
        acceptance:
          - id: M1.1-a1
            met: true
            check: python3 -m unittest tests/test_uslm.py -v passes on synthetic formatting-invariance, statutory-edit, and malformed-record fixtures
            method: unit
  - id: M2
    title: Declarative source-index monitoring and idempotent release triage
    status: done
    depends_on: [M1]
    subphases:
      - id: M2.1
        title: tided.toml federal monitoring manifest and idempotent triage proposal CLI
        status: done
        deliverables:
          - id: M2.1-d1
            done: true
            desc: tided.toml covers every discovery series in registry/us-federal.json plus House OLRC Title 26 downloads and classification tables
          - id: M2.1-d2
            done: true
            desc: scripts/triage.py fails closed on stale/errored/tampered feeds, enforces official HTTPS origins and streaming subprocess bounds, and emits one idempotent review proposal per canonical delivery_key without mutating pinned manifests
        acceptance:
          - id: M2.1-a1
            met: true
            check: python3 -m unittest tests/test_triage.py -v passes on retry idempotency, official-origin validation, bounded subprocess collection, and optional live tided validation via CRANEQ_TIDED_BIN
            method: unit
  - id: M3
    title: Native container pod verification with official pinned deliveries
    status: todo
    depends_on: [M2]
    subphases:
      - id: M3.1
        title: Poppler PDF and live House OLRC release verification in native pod
        status: todo
        deliverables:
          - id: M3.1-d1
            done: false
            desc: run test_pinned_revenue_procedure with pinned IRS Rev. Proc. 2025-32 and Poppler in a native container pod
          - id: M3.1-d2
            done: false
            desc: verify an official House OLRC Title 26 USLM XML delivery end-to-end with uslm.py and triage.py
        acceptance:
          - id: M3.1-a1
            met: false
            check: native container pod run with CRANEQ_RP_25_32_PDF, Poppler on PATH, and a pinned official House OLRC Title 26 USLM XML release
            method: manual
  - id: M4
    title: Multi-series and jurisdictional expansion (CFR, FR, IRB, states)
    status: todo
    depends_on: [M3]
```

## Prose mirror

### M0 — Federal registry, GovInfo HTML verification, and archival intake ✅
`registry/us-federal.json`, `manifests/usc/26/`, `evidence/26-usc-63/`, `scripts/govinfo.py`, and
`scripts/ingest.py` pin official bytes and verify editorial vs. statutory changes. Checked by
`tests/test_govinfo.py` and `tests/test_ingest.py`.

### M1 — Structured Title 26 USLM XML intake and semantic diff ✅
`scripts/uslm.py` inspects, verifies, and diffs House OLRC Title 26 USLM XML releases with
deterministic canonical hashing that separates direct statutory edits, propagated changes,
notes-only updates, and pure formatting churn, validating manifest record shapes before
comparison. Checked by `tests/test_uslm.py`.

### M2 — Declarative release monitoring and idempotent triage ✅
`tided.toml` and `scripts/triage.py` connect read-only source-index freshness monitoring (`tided`)
to `scripts/uslm.py`, enforcing official HTTPS origins and streaming subprocess bounds while
producing one idempotent review proposal per canonical `delivery_key` without overwriting pinned
manifests. Checked by `tests/test_triage.py`.

### M3 — Native container pod verification ⬜
Requires the project container pod with Poppler and byte-pinned official deliveries. Remains `todo`
until executed in that environment.

### M4 — Multi-series and jurisdictional expansion ⬜
Heading only until M3 is met.
