"""B04: frozen split manifests, baselines, and retained rows.

Records the four acceptance facts on the real public suite:

* the split validator rejects a known leak (identical payload, two ids) before
  any compile;
* the checker kills every mutant (see test/test_eval_checker.py) and a no-op
  cannot win an allowed world;
* the manifest records config/split/row hashes;
* the run emits every (baseline, world, seed) cell reproducibly.

    .venv/bin/python benchmarks/v0.1/probes/b04_frozen_datasets.py
"""
from __future__ import annotations

from jdsl_harness.compiler import normalize_all
from jdsl_harness.eval.datasets import (
    PUBLIC_DEV,
    baseline_rows,
    build_manifest,
    ensure_complete,
    resolve_config,
    rows_hash,
)
from jdsl_harness.eval.split import TRAIN, validate_split
from jdsl_harness.eval.world import get_world


def main() -> None:
    print("== config ==")
    resolved = resolve_config(PUBLIC_DEV)
    print(f"  {PUBLIC_DEV}")
    print(f"  config_hash={resolved['config_hash'][:16]}...")

    print("\n== leak rejection before compile (E07) ==")
    eps = normalize_all(get_world("w0", 1).generate_episodes(3))
    # identical payload under a different id, placed on the other side of a split
    clone = eps[0]
    clone.episode_id = "ep_clone_of_" + eps[0].episode_id
    result = validate_split({TRAIN: [eps[0]], "final": [clone]})
    print(f"  split ok={result.ok} kinds={[leak.kind for leak in result.leaks]}")

    print("\n== retained rows ==")
    rows = baseline_rows(PUBLIC_DEV)
    ensure_complete(rows, PUBLIC_DEV)
    print(f"  rows={len(rows)} (4 worlds x 3 seeds x 4 baselines)")
    from collections import Counter
    print(f"  outcomes={dict(Counter(r['outcome'] for r in rows))}")
    for baseline in ("jdsl", "noop", "random", "adjacency"):
        recalls = [r["ref_recall"] for r in rows
                   if r["baseline"] == baseline and r["ref_recall"] is not None]
        avg = sum(recalls) / len(recalls) if recalls else None
        print(f"  {baseline:10} mean ref_recall={avg}")

    print("\n== reproducibility ==")
    print(f"  rows_hash={rows_hash(rows)[:16]}...")
    print(f"  rerun identical={rows_hash(baseline_rows(PUBLIC_DEV)) == rows_hash(rows)}")

    print("\n== frozen manifest ==")
    split = {TRAIN: eps, "dev": [], "final": []}
    manifest = build_manifest(PUBLIC_DEV, rows, split)
    print(f"  config_hash={manifest['config_hash'][:16]}...")
    print(f"  split_hash={manifest['split_hash'][:16]}...")
    print(f"  rows_hash={manifest['rows_hash'][:16]}...")
    print(f"  n_rows={manifest['n_rows']} n_attempted={manifest['n_attempted']}")


if __name__ == "__main__":
    main()
