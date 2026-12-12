# JDSL-Bench v0.1

Evaluation artifacts for the v0.1 milestone defined in
`docs/draft/JDSL-Bench-v0.1-Coding-Agent-Directive.md` (that draft is
git-ignored and local-only; it is the contract this directory implements).

Status: **B06 complete** (B01 pinned baseline + audit; B02 v1 edge/slot scorer;
B03 verification obligation ledger; B04 frozen splits + independent checker;
B05 fresh execution; B06 W3 ambiguity/noise, WN negative control, deterministic
noise generator, per-world/per-tier/flag reporting). Every result is
oracle/scripted or development evidence — nothing here is blind or a
model-competence claim.

| File | What it is |
| --- | --- |
| [`baseline.md`](baseline.md) | B01: commit identity, environment, exact test/lint/wheel commands and results, P30 re-run, E01–E10 reproduction. §9 is B02 (v1 scorer); §10 is B03 (verification ledger); §11 is B04 (frozen splits + checker); §12 is B05 (fresh execution); §13 is B06 (world coverage, ambiguity, negative control, noise) |
| [`status.md`](status.md) | P01–P50, D1–D18 and E01–E12 inventory on `9f19841`, with observed evidence per row and the B02–B06 verdicts |
| [`protocol.md`](protocol.md) | B04: the two pipelines (public dev / owner final), split rules, freezing and reporting contract |
| [`private_world_template.md`](private_world_template.md) | B04: what the owner must supply for a blind final set; a template, not a working world |
| `smoke.json` / `recovery.json` / `exploratory.json` | B04: frozen benchmark configs (all `split: dev`) |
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
.venv/bin/python benchmarks/v0.1/probes/b04_frozen_datasets.py
.venv/bin/python benchmarks/v0.1/probes/b05_execution.py
.venv/bin/python benchmarks/v0.1/probes/b06_world_coverage.py
```

All probes are network-free and deterministic, and write only to temp dirs.

## Reading rules

- `legacy-v0` rows are historical and **append-only**. v1 metrics are published
  beside them, never in place of them.
- A green unit suite is not a green scientific result. Replay coverage is not
  held-out execution. A failed gate is a valid finding.
- `raw/` is evidence: do not hand-edit it. Regenerate with the matching probe.

`protocol.md` and the frozen configs landed in B04. The comparison runner is B12
work and does not exist yet.

## Branch layout

Work is one ticket per branch, stacked on the pinned baseline (`9f19841`):

| Branch | Tip | Contents |
| --- | --- | --- |
| `b01-pin-baseline` | `5dbda9e` | B01 baseline pin + audit reproduction, then B01.5 doc-accuracy fixes |
| `chore-lint-cleanup` | `e5d5186` | clears the 56 pre-existing ruff errors (behaviour-neutral) |
| `b02-scoring-v1` | `72d3633` | B02 edge/slot scorer v1, tests and the findings it raised |
| `b03-verification-ledger` | `0bc332a` | B03 obligation ledger: counts, fractions, admission, pre-action guards |
| `b04-freeze-datasets` | `1d46bb1` | B04 split validation, versioned truth, checker mutants, baselines, frozen manifests |
| `b05-execution-contract` | `985f133` | B05 freeze→load→bind→fresh execute→independent check; oracle/scripted tier |
| `b06-world-coverage` | `debc161` + `00aea37` | B06 W3 ambiguity/noise, WN negative control, deterministic noise generator, per-world/per-tier/flag reporting; residual acceptance cases (two-source ambiguity, contradicting support, positional slots, per-selection output variables) |

Each branch builds on the previous one and is green on its own. Merge order is
bottom-up (B01 → lint → B02 → … → B06).
