# JDSL-Bench v0.1

Evaluation artifacts for the v0.1 milestone defined in
`docs/draft/JDSL-Bench-v0.1-Coding-Agent-Directive.md` (that draft is
git-ignored and local-only; it is the contract this directory implements).

Status: **B03 complete** (B01 pinned baseline + audit reproduction; B02 adds the
v1 edge/slot scorer beside legacy v0; B03 adds the verification obligation
ledger). Nothing here is a performance claim.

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
.venv/bin/python benchmarks/v0.1/probes/b03_verification_ledger.py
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

## Branch layout

Work is one ticket per branch, stacked on the pinned baseline (`9f19841`):

| Branch | Tip | Contents |
| --- | --- | --- |
| `b01-pin-baseline` | `5dbda9e` | B01 baseline pin + audit reproduction, then B01.5 doc-accuracy fixes |
| `chore-lint-cleanup` | `e5d5186` | clears the 56 pre-existing ruff errors (behaviour-neutral) |
| `b02-scoring-v1` | `72d3633` | B02 edge/slot scorer v1, tests and the findings it raised |
| `b03-verification-ledger` | (this branch) | B03 obligation ledger: counts, fractions, admission, pre-action guards |

Each branch builds on the previous one and is green on its own. None is pushed;
`d35-emit-residual` is left matching `origin`. Merge order is bottom-up: B01 →
lint → B02.
