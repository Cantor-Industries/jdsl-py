"""B07: a selection belongs to the collection version it was made against.

A dynamic ref is a position, so it means something only relative to one version
of the list. This probe shows the failure the runtime used to allow and the
version check that now refuses it, on the same package shape a compiled residual
produces (`predict -> action` with `rows[$selection]`).

Cases:

* select from one fetch, act on it — runs;
* select, refetch *different* rows, act — refused (`stale_selection`), tool not
  called. Both lists have an element 0, so a pure range check passes;
* select, refetch *identical* rows, act — runs (a refresh is not a change);
* refetch reordered — refused (index 0 names a different row);
* a caller-supplied index across a refetch — runs, unchanged: no snapshot was
  recorded, so staleness is not knowable.

The last case is the honest limit of the check. It is not a semantic oracle: it
cannot say a row is the right one, only that the choice still points at the list
it was made from.

    .venv/bin/python benchmarks/v0.1/probes/b07_selection_binding.py \
        > benchmarks/v0.1/raw/b07-selection-binding.txt
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from jdsl.context import RunContext
from jdsl.ir.expr import fingerprint
from jdsl.ir.schema import BehaviorIR, IRAction, IRPredict, IRSequence, Signature, SignatureInput, SignatureOutput
from jdsl.package.export import BehaviorPackage, export_jdsl
from jdsl.package.load import load_package
from jdsl.package.manifest import Manifest, ToolContract
from jdsl.trace import EventKind, ListTraceSink

INDEX = {"type": "integer", "minimum": 0}
BEFORE = [{"id": "a0"}, {"id": "a1"}]
DIFFERENT = [{"id": "b0"}, {"id": "b1"}]
REORDERED = [{"id": "a1"}, {"id": "a0"}]


class Reply:
    def __init__(self, text: str) -> None:
        self.text = text

    def generate(self, **kwargs) -> str:
        return self.text


def _package(tmp_path, *, refetch: bool, predict: bool = True):
    """predict reads `rows`; optionally a second fetch overwrites `rows`; then the
    action indexes it with the selected position. With `predict=False` the index
    is a caller-supplied `run()` input, which records no snapshot."""
    sig = Signature(id="pick", inputs={"rows": SignatureInput(source="rows")},
                    output=SignatureOutput(name="selection", schema=INDEX))
    children = [IRAction(type="action", id="fetch", tool="t.rows", store="rows")]
    if predict:
        children.append(IRPredict(type="predict", id="pick", signature="pick"))
    if refetch:
        children.append(IRAction(type="action", id="refetch", tool="t.rows", store="rows"))
    children.append(IRAction(type="action", id="protect", tool="t.protect",
                             arguments={"row_id": {"ref": "rows[$selection].id"}}))
    ir = BehaviorIR(root=IRSequence(type="sequence", id="seq", children_=children),
                    signatures={"pick": sig})
    pkg = BehaviorPackage(
        manifest=Manifest(name="p", required_capabilities=["t.rows", "t.protect"]),
        ir=ir, tools=[ToolContract("t.rows"), ToolContract("t.protect")])
    return load_package(export_jdsl(pkg, tmp_path / "pkg"))


def _run(tmp_path, *, refetch: bool, versions: list[list[dict]], caller_index=None,
         predict: bool = True, label: str = ""):
    loaded = _package(tmp_path, refetch=refetch, predict=predict)
    fetched: list[int] = []
    calls: list[str] = []

    def rows():
        index = min(len(fetched), len(versions) - 1)
        fetched.append(1)
        return [dict(r) for r in versions[index]]

    def protect(row_id):
        calls.append(row_id)
        return {"id": row_id}

    bound = loaded.as_root({"t.rows": rows, "t.protect": protect})
    sink = ListTraceSink()
    blackboard = {"selection": caller_index} if caller_index is not None else {}
    status = bound.tick(RunContext(blackboard=blackboard, model=Reply("0"),
                                   trace_sink=sink))
    failed = [e.payload for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
    reason = failed[-1].get("error_reason") if failed else None
    print(f"  {label:38s} status={status.name:8s} calls={calls!s:8s} reason={reason!r}")


def main() -> None:
    print("Tier: offline. Deterministic. Compiled residual shape, no live model.\n")

    print("== the same index, applied across a refetch ==")
    with tempfile.TemporaryDirectory(prefix="jdsl-bind-") as tmp:
        base = Path(tmp)
        _run(base, refetch=False, versions=[BEFORE],
             label="select then act (one fetch)")
        _run(base, refetch=True, versions=[BEFORE, DIFFERENT],
             label="select, refetch DIFFERENT, act")
        _run(base, refetch=True, versions=[BEFORE, BEFORE],
             label="select, refetch IDENTICAL, act")
        _run(base, refetch=True, versions=[BEFORE, REORDERED],
             label="select, refetch REORDERED, act")
        _run(base, refetch=True, versions=[BEFORE, DIFFERENT], caller_index=0,
             predict=False, label="caller index across refetch")

        # A position depends on the list *up to and including* the chosen row. A
        # tail append or removal after it cannot change which row index 0 names, so
        # those must not be refused.
        _run(base, refetch=True, versions=[[{"id": "a0"}],
                                           [{"id": "a0"}, {"id": "a2"}]],
             label="select 0, append a row, act")
        _run(base, refetch=True, versions=[BEFORE, [{"id": "a0"}]],
             label="select 0, drop the last row, act")
        _run(base, refetch=True, versions=[BEFORE,
                                           [{"id": "a9"}, {"id": "a0"}, {"id": "a1"}]],
             label="select 1, insert before it, act")

    print("\n== the fingerprint ==")
    for label, value in [
        ("two rows", BEFORE),
        ("same rows, keys reordered", [{"id": "a0"}, {"id": "a1"}]),
        ("different rows", DIFFERENT),
        ("same rows, reversed", REORDERED),
    ]:
        print(f"  {label:30s} {fingerprint(value)[:16]}")
    print("  key order does not change it; content and order do.")

    print("\nThe check is a version check, not a correctness check. It refuses a\n"
          "position that no longer refers to the list it was chosen from; it does\n"
          "not know which row is right. An in-range wrong choice is the independent\n"
          "checker's job. What it does depend on is everything up to and including\n"
          "the chosen row, so a tail append or removal is correctly not stale: the\n"
          "row at the position did not move.")


if __name__ == "__main__":
    main()
