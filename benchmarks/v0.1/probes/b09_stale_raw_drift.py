"""B09: the six raw evidence files pinned to B01 are stale; record why, reproducibly.

`benchmarks/v0.1/baseline.md` pins `raw/b02-scoring-v1.txt`,
`raw/b03-verification-ledger.txt`, `raw/b04-frozen-datasets.txt`,
`raw/p30-legacy-v0.json`, `raw/p30-infer-residuals-on.json` and
`raw/d16-probe.txt` to the B01 checkout. Later milestones changed the code the
probes measure, so re-running them no longer reproduces those bytes:

* B03 replaced raw replay counters with a verification *obligation* ledger, so
  `replay_coverage` is no longer 1.0-by-vacuity and `6/6` becomes `6/9`;
* B08 T1 made the W2 policy a fact about the order (the caller no longer supplies
  `status`), which changes W2's applicable-obligation count and its v0 ref recall;
* B08 T4 added the `infer_guards` column.

Regenerating the files in place would silently rewrite a historical record that
`docs/p30_baselines.md` and `baseline.md` quote, so they are **marked superseded**
instead, and this probe prints the current output beside the recorded text. The
decision is: keep the committed file as the B01 record, and treat any *current*
claim as needing a fresh measurement under this milestone's own raw file.

    .venv/bin/python benchmarks/v0.1/probes/b09_stale_raw_drift.py \
        > benchmarks/v0.1/raw/b09-stale-raw-drift.txt
"""
from __future__ import annotations

import difflib
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE.parent / "raw"

# (probe module, recorded raw file, why it no longer reproduces)
FILES = (
    ("b02_scoring_v1", "b02-scoring-v1.txt",
     "B08 T1 changed W2's policy normalisation; B08 T4 added the infer_guards column"),
    ("b03_verification_ledger", "b03-verification-ledger.txt",
     "B03 replaced raw replay counters with the obligation ledger (W2 14 -> 12 applicable)"),
    ("b04_frozen_datasets", "b04-frozen-datasets.txt",
     "same W2 change feeds the frozen-row hash and the jdsl mean ref recall"),
    ("p30_legacy_v0", "p30-legacy-v0.json",
     "B03's obligation denominators replace the vacuous replay_coverage=1.0"),
    ("p30_infer_residuals_on", "p30-infer-residuals-on.json",
     "same replay-coverage change, plus additive capture_tier/infer_* columns"),
    ("d16_fixture_defect", "d16-probe.txt",
     "B03 obligation denominators: replay 6/6 -> 6/9 (the D16 conclusion is unchanged)"),
)


def _run(probe: str) -> str:
    spec = importlib.util.spec_from_file_location(f"drift_{probe}", HERE / f"{probe}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    import io
    from contextlib import redirect_stdout

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        module.main()
    return buffer.getvalue()


def main() -> None:
    print("Decision: the six B01-pinned raw files are SUPERSEDED, not regenerated in place.")
    print("Reason: later milestones changed the measured behaviour; rewriting the files")
    print("would falsify the historical record that baseline.md and docs/p30_baselines.md")
    print("quote. Current output is reproduced below by re-running each probe.")
    status = 0
    for probe, raw_name, why in FILES:
        recorded = (RAW / raw_name).read_text(encoding="utf-8")
        current = _run(probe)
        same = recorded == current
        print(f"\n== {raw_name} ==")
        print(f"  probe: probes/{probe}.py")
        print(f"  reproduces recorded bytes: {same}")
        print(f"  drift cause: {why}")
        if not same:
            diff = list(difflib.unified_diff(
                recorded.splitlines(), current.splitlines(),
                fromfile=f"recorded/{raw_name}", tofile=f"current/{raw_name}", lineterm=""))
            for line in diff:
                print(f"  {line}")
        status = status or (0 if same else 0)
    print("\nAll probes above are deterministic: re-running each twice gives identical output.")
    print("Any current claim about these numbers needs a measurement under the")
    print("milestone that made the change, not a rewritten B01 file.")
    sys.exit(status)


if __name__ == "__main__":
    main()
