# Offline reproduction from the trusted repository root

## Read-only checks

These commands verify the retained bytes and replay recorded host calls. They do not dispatch A8 or compile a package.

```bash
export PYTHONDONTWRITEBYTECODE=1 UV_OFFLINE=1 UV_NO_SYNC=1 UV_CACHE_DIR=/tmp/jdsluv
d=benchmarks/v0.1/raw/a8-c-audit-01
p=benchmarks/v0.1/raw/a8-evidence-01
sha256sum --quiet --check "$d/SHA256SUMS"
sha256sum "$p/manifest.json" "$p/source.patch" "$p/support-ledger.json" "$p/C/A8.jdsl" "$p/C/grid/runs.jsonl" "$d/panel/frozen.json"
uv run python -B "$d/science_order_audit.py"
uv run python -B "$d/verify_audit.py"
```

## Commands used to create the audit

The following is the original single-execution sequence using the environment above. The output files already exist. For an independent reproduction use a new empty output directory for `o` and retain `d` as the script location. Only `once.py` dispatches the frozen package. It requires a frozen panel and refuses an existing execution directory.

```bash
o="$d"
uv run python -B "$d/provenance.py" "$o/provenance.json"
uv run python -B "$d/science_order_audit.py" --output "$o/controls.json"
uv run python -B "$d/original.py" "$o/controls.json" "$o/original.json"
uv run python -B "$d/panel.py" "$o/panel"
uv run python -B "$d/once.py" "$o/panel"
uv run python -B "$d/verify_audit.py" "$o" --save
```

## File attribution

`provenance.py` invoked `benchmarks/v0.1/raw/a8-evidence-01/verify.py` as `__main__` with an open-file audit hook. The equivalent direct invocation is `uv run python -B "$p/verify.py"`. The exact opened paths and SHA-256 hashes appear in [provenance.json](provenance.json) under `verifier_opened`. All are relative to the repository root. The retained verifier used these files under `$p`.

- `verify.py`, `before.json`, `after.json`, `manifest.json`, `source.patch`, `summary.json`
- `records.json`, `support.json` and `grid/runs.jsonl` under **each** of `A/`, `B/`, `C/`
- `C/A8.jdsl` and `C/verification.json`

The supplementary provenance check also used `C/freeze.json`, `C/grid/config.resolved.json`, `C/grid/construction.json`, `C/grid/manifest.json`, `support-ledger.json`, `overlap.json`, `prior-samples.json` and the source of `pair.py`. The pre-fit conflict is in `benchmarks/v0.1/raw/a8-evidence-00/conflict.json`. Running `pair.py` would perform new compilations, so it was excluded. No command depends on `a8-evidence-02`.

The [overlap ledger](panel/overlap.json) covers 130 distinct prior roots (90 portfolio, eight earlier science, 12 extra construction, 20 saved evaluations), plus the rejected draft and known legacy samples and controls. Available prior rows include the 360-row development run, 18-row smoke, D01/F01/S01 variations and the 20-row `a8-family-01` grid. The separate `a8-family-02/grid/runs.jsonl` was unavailable for direct comparison. No seed or normalized-shape conflict was detected against the available records.
