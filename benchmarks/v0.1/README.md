# JDSL-Bench v0.1

Evaluation artifacts for the v0.1 milestone.

Milestone status: the baseline pin and audit, the v1 edge/slot scorer, the
verification obligation ledger, frozen splits with an independent checker, the
fresh-execution contract, and world coverage (ambiguity/noise and negative
control worlds, a deterministic noise generator, per-world/per-tier/flag
reporting) are all landed. Every result here is oracle/scripted or development
evidence — nothing is blind, and nothing is a model-competence claim.

| File | What it is |
| --- | --- |
| [`baseline.md`](baseline.md) | Baseline identity, environment, exact test/lint/wheel commands and results, the legacy baseline re-run, and audit reproduction. Later sections add the v1 scorer, verification ledger, frozen splits + checker, fresh execution, and world coverage |
| [`status.md`](status.md) | The work-item inventory with observed evidence per row, including the identifier legend |
| [`protocol.md`](protocol.md) | The two pipelines (public dev / owner final), split rules, freezing and reporting contract |
| [`private_world_template.md`](private_world_template.md) | What the owner must supply for a blind final set; a template, not a working world |
| `smoke.json` / `recovery.json` / `exploratory.json` | Frozen benchmark configs (all `split: dev`) |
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

The frozen configs and the split/reporting contract are in place. A paired
comparison runner against external baselines does not exist yet.

## Provenance of the checks

Each check above corresponds to one build step, and the steps were developed in
order on short-lived branches rather than in one drop. The short ids used
throughout this directory (`B01`…`B06`, `P…`, `D…`, `E…`) are defined in the
legend at the top of [`status.md`](status.md); they name the work item, not a
public API version. The catalogue is not a scheme you need to learn to read the
results — each row states what it measured and what the number means.
