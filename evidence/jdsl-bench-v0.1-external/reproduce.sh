#!/usr/bin/env bash
# From the repository root. No network, provider, or recorded action dispatch.
set -euo pipefail
umask 077
if [ "$#" -ne 2 ]; then
    echo "Usage: bash $0 PINNED_INPUT_ROOT NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi
src=$(cd "$1" && pwd -P)
mkdir "$2"
out=$(cd "$2" && pwd -P)
export UV_NO_SYNC=1 UV_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
export UV_CACHE_DIR="${UV_CACHE_DIR:-$out/uv-cache}"
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
python_cmd=(uv run python -B)
for name in commons agentlogs swe; do
    ln -s "$src/$name" "$out/$name"
done
"${python_cmd[@]}" -c 'import pyarrow.parquet'
"${python_cmd[@]}" -m jdsl_harness.eval.external_trajectories --source "$src/commons" --output "$out/commons-import"
"${python_cmd[@]}" -m jdsl_harness.eval.agentlogs "$src/agentlogs" "$out/sample-01"
"${python_cmd[@]}" -m jdsl_harness.eval.trajectory_reuse "$out" "$out/reuse-01"
"${python_cmd[@]}" -m jdsl_harness.eval.finqa_probe build "$out/finqa-01" --dev "$src/finqa/dev.json"
"${python_cmd[@]}" -m jdsl_harness.eval.finqa_probe execute "$out/finqa-01"
"${python_cmd[@]}" -m jdsl_harness.eval.finqa_probe score "$out/finqa-01" --dev "$src/finqa/dev.json"
"${python_cmd[@]}" -m jdsl_harness.eval.finqa_lineage "$src/finqa/dev.json" "$out/finqa-01" "$out/finqa-lineage-01"
"${python_cmd[@]}" -m jdsl_harness.eval.swe_trajectory_probe --offline "$src/swe" --output "$out/swe-02"
"${python_cmd[@]}" evidence/jdsl-bench-v0.1-external/summarize.py "$out"
