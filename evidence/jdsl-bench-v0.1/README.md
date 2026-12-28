# JDSL-Bench v0.1 public development evidence

This directory contains [148 files](SHA256SUMS) from public synthetic experiments. The originals live under the ignored `benchmarks/v0.1/raw/` directory. All copies preserve their original bytes. [pair.py.txt](raw/a8-evidence-01/pair.py.txt) has a text extension because importing the script triggers compilation. The verifier restores the original filename for hashing only. No private evaluation, provider inference or cost comparison is represented here.

## Review the frozen science package

- [Frozen-package audit](raw/a8-c-audit-01/REPORT.md) and [all 36 case verdicts](raw/a8-c-audit-01/cases.csv)
- [Construction comparison](raw/a8-evidence-01/summary.json), [guard support](raw/a8-evidence-01/support-ledger.json) and [pre-fit collision](raw/a8-evidence-00/conflict.json)
- [Saved C package](raw/a8-evidence-01/C/A8.jdsl), [source patch](raw/a8-evidence-01/source.patch) and [original 20 journals](raw/a8-evidence-01/C/grid/runs.jsonl)
- [Supplementary controls](raw/a8-c-audit-01/controls.json) and [new 16-case panel](raw/a8-c-audit-01/panel/frozen.json)

The original 10-root construction and the 16-root control were rejected. Their unexecuted rows carry no measured execution accuracy. The balanced 16-root construction produced one admitted package. It passed the stricter evidence checks on 20 original journals and 16 additional public cases. Two of the additional cases tested rank refusal. The audit identified late evidence accepted by the original checker and literal values in the successful restart branch. These results do not establish causality or performance on private cases.

## Earlier public runs

| Run | Review material |
|---|---|
| Original development grid | [360 rows](raw/workflow-dev-01/runs.jsonl), [manifest](raw/workflow-dev-01/manifest.json), [freeze](raw/workflow-dev-01/freeze.json), [checker tests](raw/workflow-dev-01/checks.json) |
| Two-route diagnostic | [Saved package](raw/a8-science-reuse-01/primary.jdsl), [eight evaluations](raw/a8-science-reuse-01/primary-rows.json), [reverse order](raw/a8-science-reuse-01/reverse-rows.json) |
| Scientific family | [Coverage](raw/a8-family-01/coverage.md), [summary](raw/a8-family-01/summary.json), [20 rows](raw/a8-family-01/grid/runs.jsonl) |
| Initial probes | [Smoke](raw/workflow-smoke/runs.jsonl), [D01](raw/d01-variation/runs.jsonl), [F01](raw/f01-variation/runs.jsonl), [S01](raw/s01-variation-01/runs.jsonl) |

The 360-row grid retains the original allocation. The later A8 diagnostics are separate experiments. The audit used `a8-evidence-01`. The proposed `a8-evidence-02` output and the separate `a8-family-02` grid were unavailable.

## Reproduce the audit

Use a trusted checkout with the repository's dependencies already installed and full history including `24ad255`. From the repository root run

```bash
UV_OFFLINE=1 uv run --no-sync python -B evidence/jdsl-bench-v0.1/verify_public.py
```

The verifier checks the review copies and reconstructs the audit's historical working tree in a temporary local clone. The historical verifier compares HEAD and the unstaged patch, so running it directly at the newer commit would fail its provenance check. The wrapper never changes the current checkout, rebuilds a package, calls a provider or reruns A8. It verifies the existing journals on fresh hosts.
