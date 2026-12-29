#!/bin/sh
# Verify the retained six-arm grid against its historical fixtures and review findings.
set -eu
repo=$PWD
e="$repo/evidence/jdsl-bench-v0.1-review"
echo "8eb2959583d549481a9d4dfce9ba91395152263beabfc09189adb8647ca32944  $e/jdsl-v01-review.tar.gz" | sha256sum --quiet -c -
work=$(mktemp -d /tmp/jdsl-b20-preflight.XXXXXXXX)
echo "$work"
git archive ca1e5ea jdsl jdsl_harness test pyproject.toml evidence/jdsl-bench-v0.1 | tar -x -C "$work"
tar -xzf "$e/jdsl-v01-review.tar.gz" -C "$work"
cd "$work"
sha256sum --quiet -c REVIEW-SHA256SUMS
export PYTHONPATH="$work" UV_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
py="$repo/.venv/bin/python"
p=benchmarks/v0.1/raw/review-six-arm-01
"$py" -B benchmarks/v0.1/probes/workflow_bench.py --verify-only "$p/public-routing"
"$py" -B "$p/readiness.py" --output "$work/readiness.json"
rc=0
"$py" -B "$p/review.py" --output "$work/review.json" || rc=$?
echo "review status=$rc"
cmp "$p/readiness.json" "$work/readiness.json"
cmp "$p/review.json" "$work/review.json"
test "$rc" = 1
