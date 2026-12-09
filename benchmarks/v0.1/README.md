# JDSL-Bench v0.1

Evaluation artifacts for the v0.1 milestone defined in
`docs/draft/JDSL-Bench-v0.1-Coding-Agent-Directive.md` (that draft is
git-ignored and local-only; it is the contract this directory implements).

Status: **B02 complete** (B01 pinned baseline + audit reproduction; B02 adds the
v1 edge/slot scorer beside legacy v0). Nothing here is a performance claim.

| File | What it is |
| --- | --- |
| [`baseline.md`](baseline.md) | B01: commit identity, environment, exact test/lint/wheel commands and results, P30 re-run, E01–E10 reproduction. §9 is B02: the v1 scorer, its evidence and the findings it raised |
| [`status.md`](status.md) | P01–P50, D1–D18 and E01–E12 inventory on `9f19841`, with observed evidence per row and the B02 verdicts |
| `raw/` | Immutable, machine-readable baseline output (`legacy-v0` rows, capture-tier comparison, audit probes) |
| `probes/` | The offline scripts that produced `raw/`; re-run them to reproduce |

## Reproduce

```bash
.venv/bin/python -m pytest -q
.venv/bin/python benchmarks/v0.1/probes/audit_findings.py
.venv/bin/python benchmarks/v0.1/probes/p30_legacy_v0.py
.venv/bin/python benchmarks/v0.1/probes/p30_infer_residuals_on.py
.venv/bin/python benchmarks/v0.1/probes/p30_w1_host_import.py
.venv/bin/python benchmarks/v0.1/probes/d16_fixture_defect.py
.venv/bin/python benchmarks/v0.1/probes/b02_scoring_v1.py
```

All probes are network-free and deterministic, and write only to temp dirs.

## Reading rules

- `legacy-v0` rows are historical and **append-only**. v1 metrics are published
  beside them, never in place of them.
- A green unit suite is not a green scientific result. Replay coverage is not
  held-out execution. A failed gate is a valid finding.
- `raw/` is evidence: do not hand-edit it. Regenerate with the matching probe.

`protocol.md`, configs and the comparison runner are B04/B12 work and do not
exist yet; this directory intentionally contains only what B01 delivered.
