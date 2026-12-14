"""B07: controlled failure, invalid selection and fallback are three outcomes.

A compiled fallback is `selector(action, recovery)`. Before this change a run
that recovered was traced exactly like a clean run — same SUCCESS status, same
event kinds — so telling them apart required pairing enter/exit events and
inferring that a failed child followed by a successful sibling meant recovery.
That is step-adjacency reasoning, and it is also the only place an invalid
selection was visible at all.

This probe prints the trace for the three outcomes so the difference is by
inspection, not inference:

* clean        — the primary lane runs, no failure event, no recovery marker;
* fallback     — the primary lane is refused with `error_reason`, the protected
                 tool is never called, and the selector's exit event names the
                 branch it recovered from;
* controlled   — no recovery is available and the run fails, with the failure
                 still named.

Also printed: the same selector where every lane is refused (no recovery claim
is written, because nothing recovered).

    .venv/bin/python benchmarks/v0.1/probes/b07_trace_outcomes.py \
        > benchmarks/v0.1/raw/b07-trace-outcomes.txt
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from jdsl.context import RunContext
from jdsl.ir.schema import BehaviorIR, IRAction, IRSelector
from jdsl.package.export import BehaviorPackage, export_jdsl
from jdsl.package.load import load_package
from jdsl.package.manifest import Manifest, ToolContract
from jdsl.trace import EventKind, ListTraceSink
from jdsl.tree import Status

ROWS = [{"id": "a0"}, {"id": "a1"}]
WATCHED = (EventKind.NODE_EXIT, EventKind.TOOL_CALL_FAILED, EventKind.TOOL_CALL_COMPLETED)


def _selector(tmp_path, *, name: str, lanes: list[tuple[str, str, dict]]):
    """Build `selector(...)` from (node id, tool, arguments) triples."""
    children = [IRAction(type="action", id=node_id, tool=tool, arguments=args,
                         store="row")
                for node_id, tool, args in lanes]
    ir = BehaviorIR(root=IRSelector(type="selector", id="try", children_=children))
    pkg = BehaviorPackage(
        manifest=Manifest(name=name, required_capabilities=["t.get", "t.first"]),
        ir=ir, tools=[ToolContract("t.get"), ToolContract("t.first")])
    return load_package(export_jdsl(pkg, tmp_path / name))


def _tools(calls: list):
    def get(row_id):
        calls.append(("get", row_id))
        return {"id": row_id}

    def first():
        calls.append(("first",))
        return {"id": "a0"}

    return {"t.get": get, "t.first": first}


def _show(label: str, tmp_path, *, lanes, blackboard, expect: Status) -> None:
    calls: list = []
    loaded = _selector(tmp_path, name=label.replace(" ", "_"), lanes=lanes)
    bound = loaded.as_root(_tools(calls))
    sink = ListTraceSink()
    status = bound.tick(RunContext(blackboard=dict(blackboard), trace_sink=sink))
    mark = "ok" if status is expect else "UNEXPECTED"
    print(f"\n-- {label}  ->  {status.name} ({mark}); tool calls: {calls}")
    for event in sink.events:
        if event.kind not in WATCHED:
            continue
        payload = event.payload
        detail = payload.get("status") or payload.get("error_reason") or ""
        recovered = payload.get("recovered_from")
        extra = f" recovered_from={recovered}" if recovered else ""
        print(f"   {event.kind:22s} node={str(payload.get('node_id')):10s} "
              f"{detail}{extra}")


def main() -> None:
    print("Tier: offline. Deterministic. Compiled selector, no model.\n")

    with tempfile.TemporaryDirectory(prefix="jdsl-outcomes-") as tmp:
        base = Path(tmp)
        refused = {"row_id": {"ref": "rows[$sel].id"}}

        _show("clean run", base, expect=Status.SUCCESS,
              lanes=[("selected", "t.get", {"row_id": {"ref": "rows[1].id"}})],
              blackboard={"rows": ROWS})

        _show("fallback after invalid selection", base, expect=Status.SUCCESS,
              lanes=[("selected", "t.get", refused), ("first", "t.first", {})],
              blackboard={"rows": ROWS, "sel": 99})

        _show("fallback after missing input", base, expect=Status.SUCCESS,
              lanes=[("selected", "t.get", refused), ("first", "t.first", {})],
              blackboard={"rows": ROWS})

        _show("one lane, refused, no fallback", base, expect=Status.FAILURE,
              lanes=[("selected", "t.get", refused)],
              blackboard={"rows": ROWS, "sel": 99})

    print("\nA reader can now separate the three without reconstructing control flow:\n"
          "  invalid selection -> tool.call.failed with error_reason, no tool call;\n"
          "  fallback          -> that plus recovered_from on the selector's exit;\n"
          "  controlled fail   -> failure status, and no recovered_from anywhere.\n"
          "The protected action is never invoked in the refused lanes (calls show it).")


if __name__ == "__main__":
    main()
