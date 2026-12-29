#!/bin/sh
# Offline replay from the B20 archive over a clean ca1e5ea checkout.
set -eu
d=evidence/jdsl-bench-v0.1-b20
current=benchmarks/v0.1/raw/b20-01
prior=benchmarks/v0.1/raw/b19-01
sha256sum --quiet -c B20-SHA256SUMS
scratch=$(mktemp -d)
uv run --offline python -m jdsl_harness.eval.workflows.b20_report "$current" --previous "$prior" --save "$scratch/check.json"
cmp "$scratch/check.json" "$d/report.json"
PYTHONPATH="$PWD" uv run --offline python "$d/tables.py" "$current" "$scratch"
cmp "$scratch/pairs.csv" "$d/pairs.csv"
cmp "$scratch/sensitivity.json" "$d/sensitivity.json"
PYTHONPATH="$PWD" uv run --offline python "$d/check_overlap.py"
uv run --offline pytest -q test/test_b20.py
