"""B01.3 - re-run the historical P30 baseline (legacy v0 schema) on this HEAD.

Reproduces docs/p30_baselines.md: seeds 1,2,3, n=3, worlds W0/W1/W2/WB, through
the offline deterministic runner. Output is `legacy-v0`: it is preserved beside
any future v1 metrics and must not be overwritten.

    .venv/bin/python benchmarks/v0.1/probes/p30_legacy_v0.py \
        > benchmarks/v0.1/raw/p30-legacy-v0.json

B02 note: `run_benchmark` now accepts `infer_residuals` and emits additive `v1_*`
columns and `n_rows`. This probe still runs with the default (flag off) and the
v0 fields below are unchanged; only extra keys appear beside them. See
`p30_infer_residuals_on.py` for the flag-on counterpart.
"""
from __future__ import annotations

import json

from jdsl_harness.eval.benchmark import run_benchmark, summarise

WORLDS = ["w0", "w1", "w2", "wb"]
SEEDS = [1, 2, 3]


def main() -> None:
    result = run_benchmark(SEEDS, n_episodes=3, worlds=WORLDS)
    print(json.dumps(
        {"schema": "legacy-v0",
         "runner": "jdsl_harness.eval.benchmark.run_benchmark",
         "seeds": SEEDS, "n_episodes": 3, "worlds": WORLDS,
         "summary": summarise(result["results"]),
         "rows": result["results"]},
        indent=2, default=str))


if __name__ == "__main__":
    main()
