# JDSL-Bench v0.1 public review

The [contract and checker review](review-six-arm-01/REPORT.md) records the open findings, the [review worksheet](review-six-arm-01/review-register.json) lists the 42 unresolved items and eight certifications, and the [public routing results](review-six-arm-01/readiness.json) distinguish fixtures from production components. No independent sign-off, blind evaluation or paid inference is represented here.

The [family study](family-evidence-01-report/REPORT.md) compares three construction sets per family. Only the balanced scientific package passed admission. The [clean reproduction](family-evidence-01-report/clean-reproduction.json) records differences in artifact identity and latency. Earlier experiments remain in [the historical evidence directory](../jdsl-bench-v0.1/README.md).

## Verify in a temporary directory

The two archives preserve the public synthetic inputs, frozen rows, checks and source patches. Their reports describe reproducing the historical working tree from `b619c36`. **The current checkout already contains the source changes.** Use the commands below from the repository root with dependencies installed in `.venv`. They leave the local benchmark directories alone.

```sh
set -eu
repo=$PWD
e="$repo/evidence/jdsl-bench-v0.1-review"
work=$(mktemp -d)
py="$repo/.venv/bin/python"
git archive HEAD jdsl jdsl_harness test pyproject.toml evidence/jdsl-bench-v0.1 | tar -x -C "$work"
tar -xzf "$e/jdsl-v01-review.tar.gz" -C "$work"
cd "$work"
sha256sum --quiet -c REVIEW-SHA256SUMS
raw=benchmarks/v0.1/raw
p="$raw/review-six-arm-01"
tar -xzf "$e/jdsl-bench-v0.1-family-evidence-01.tar.gz" -C "$raw"
(cd "$raw" && sha256sum --quiet -c SHA256SUMS)
export PYTHONPATH="$work" UV_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
"$py" -B "$raw/family-evidence-01-report/verify_results.py"
"$py" -B benchmarks/v0.1/probes/workflow_bench.py --verify-only "$p/public-routing"
"$py" -B "$p/readiness.py" --output "$work/readiness.json"
cmp "$p/readiness.json" "$work/readiness.json"
rc=0
"$py" -B "$p/review.py" --output "$work/review.json" || rc=$?
test "$rc" = 1
cmp "$p/review.json" "$work/review.json"
echo "Reproduced the recorded findings in $work"
```

The review probe intentionally returns 1 because it reproduced unresolved findings. The byte comparisons check that the new outputs match the archived findings. Passing these comparisons does not open the live gate.

| Archive | SHA-256 |
| --- | --- |
| [Family study](jdsl-bench-v0.1-family-evidence-01.tar.gz) | `50c6f97a11a4a35aa2c23e4a1deee1ccc10ef591cd8464a592fffc5842e88481` |
| [Review and routing](jdsl-v01-review.tar.gz) | `8eb2959583d549481a9d4dfce9ba91395152263beabfc09189adb8647ca32944` |
