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

## Paired offline infrastructure check

`probes/b11_comparison.py` retains A0/A1/A2/A4/A5/A8 rows across paired cases,
construction ledgers and resumable checkpoints, then writes `summary.json` and
`report.md`. The disclosed A4/A5 fixtures exercise transport and checker plumbing,
not model competence. Missing live adapters and unsupported artifacts remain
unexecuted; zero mock calls and null USD do not mean free execution.

```bash
.venv/bin/python benchmarks/v0.1/probes/b11_comparison.py --output /tmp/jdsl-b11-comparison
```

## AppWorld integration — blocked

The audit found no AppWorld package/assets or integration code. The standalone
read-only probe `probes/appworld_offline_integration.py` therefore reports
`BLOCKED` and exits **10**, without writing `raw/` evidence. It checks import
(direct vs transitive failures), distribution/provenance, the explicitly
expected license, authenticated offline assets and official evaluator readiness;
it never treats readiness as a score. Reproduce the blocked state with:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 .venv/bin/python -B benchmarks/v0.1/probes/appworld_offline_integration.py
```

A future authenticated run must also use `--execute-appworld`; that request
remains fail-closed until the official evaluator/JDSL adapter APIs are validated.

## Reading rules

- `legacy-v0` rows are historical and **append-only**. v1 metrics are published
  beside them, never in place of them.
- A green unit suite is not a green scientific result. Replay coverage is not
  held-out execution. A failed gate is a valid finding.
- `raw/` is evidence: do not hand-edit it. Regenerate with the matching probe.

The frozen configs and split/reporting contract are in place. Paired synthetic
infrastructure checks exist, but live model evaluation and external-benchmark
comparison remain blocked pending approved, authenticated adapters and assets.

## Provenance of the checks

Each check above corresponds to one build step, and the steps were developed in
order on short-lived branches rather than in one drop. The short ids used
throughout this directory (`B01`…`B06`, `P…`, `D…`, `E…`) are defined in the
legend at the top of [`status.md`](status.md); they name the work item, not a
public API version. The catalogue is not a scheme you need to learn to read the
results — each row states what it measured and what the number means.
