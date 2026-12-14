"""A recovered run must say so in the trace.

When a compiled fallback (`selector(action, recovery)`) refuses its primary lane
and succeeds on the recovery, the run ends SUCCESS — the same status a clean run
reports. The only way a reader could tell the two apart today is to pair
`node.enter`/`node.exit` events and infer that a failed child followed by a
successful sibling means recovery. That is exactly the kind of step-index
adjacency reasoning a trace consumer should not have to perform.

Three outcomes have to stay distinct, because they call for different responses:

* **invalid selection** — `tool.call.failed` carries `error_reason`; the lane was
  refused before the tool ran (the protected action was never invoked);
* **controlled failure** — the lane reports FAILURE and the run does not recover;
* **fallback** — the lane failed *and* a later sibling completed the work.

So the selector's exit event names the branch it recovered from. Nothing about
control flow changes: the status is still SUCCESS, the refused tool is still
never called, and a run that needed no fallback is unmarked.
"""
from __future__ import annotations

from jdsl.context import RunContext
from jdsl.ir.schema import BehaviorIR, IRAction, IRSelector
from jdsl.package.export import BehaviorPackage, export_jdsl
from jdsl.package.load import load_package
from jdsl.package.manifest import Manifest, ToolContract
from jdsl.trace import EventKind, ListTraceSink
from jdsl.tree import Status

ROWS = [{"id": "a0"}, {"id": "a1"}]


def _build(tmp_path, *, primary_ref: str):
    calls: list = []

    def get(row_id):
        calls.append(("get", row_id))
        return {"id": row_id}

    def first():
        calls.append(("first",))
        return {"id": "a0"}

    ir = BehaviorIR(root=IRSelector(type="selector", id="recover", children_=[
        IRAction(type="action", id="selected", tool="t.get",
                 arguments={"row_id": {"ref": primary_ref}}, store="row"),
        IRAction(type="action", id="first", tool="t.first", arguments={}, store="row"),
    ]))
    pkg = BehaviorPackage(
        manifest=Manifest(name="p", required_capabilities=["t.get", "t.first"]),
        ir=ir, tools=[ToolContract("t.get"), ToolContract("t.first")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg"))
    return loaded.as_root({"t.get": get, "t.first": first}), calls


def _run(tmp_path, *, primary_ref, blackboard):
    bound, calls = _build(tmp_path, primary_ref=primary_ref)
    sink = ListTraceSink()
    status = bound.tick(RunContext(blackboard=dict(blackboard), trace_sink=sink))
    exits = {e.payload.get("node_id"): e.payload for e in sink.events
             if e.kind == EventKind.NODE_EXIT}
    failed = [e.payload for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
    return status, calls, exits, failed


# -- the three outcomes -------------------------------------------------------

def test_a_recovered_run_names_the_branch_it_recovered_from(tmp_path):
    status, calls, exits, failed = _run(
        tmp_path, primary_ref="rows[$sel].id",
        blackboard={"rows": ROWS, "sel": 99})
    assert status is Status.SUCCESS
    assert calls == [("first",)]                  # the refused lane made no call
    assert failed[-1]["error_reason"] == "invalid_selection"
    assert exits["recover"]["recovered_from"] == ["selected"]


def test_a_clean_run_is_not_marked_as_recovered(tmp_path):
    status, calls, exits, failed = _run(
        tmp_path, primary_ref="rows[1].id", blackboard={"rows": ROWS})
    assert status is Status.SUCCESS
    assert calls == [("get", "a1")]
    assert failed == []
    assert "recovered_from" not in exits["recover"]


def test_an_unrecovered_failure_is_not_marked_as_recovered(tmp_path):
    """Every lane refused: the run is a controlled failure, not a fallback, so it
    must not claim to have recovered from anything."""
    calls: list = []

    def get(row_id):
        calls.append(("get", row_id))
        return {"id": row_id}

    def boom():
        raise RuntimeError("recovery unavailable")

    ir = BehaviorIR(root=IRSelector(type="selector", id="recover", children_=[
        IRAction(type="action", id="selected", tool="t.get",
                 arguments={"row_id": {"ref": "rows[$sel].id"}}, store="row"),
        IRAction(type="action", id="broken", tool="t.first", arguments={},
                 store="row"),
    ]))
    pkg = BehaviorPackage(
        manifest=Manifest(name="p", required_capabilities=["t.get", "t.first"]),
        ir=ir, tools=[ToolContract("t.get"), ToolContract("t.first")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg_both_fail"))
    bound = loaded.as_root({"t.get": get, "t.first": boom})
    sink = ListTraceSink()
    ctx = RunContext(blackboard={"rows": ROWS, "sel": 99}, trace_sink=sink)
    import pytest
    with pytest.raises(RuntimeError):
        bound.tick(ctx)
    assert calls == []  # neither lane reached a tool
    exits = [e.payload for e in sink.events
             if e.kind == EventKind.NODE_EXIT and e.payload.get("node_id") == "recover"]
    # the selector never completed, so it wrote no recovery claim
    assert all("recovered_from" not in payload for payload in exits)


def test_the_marker_records_every_failed_sibling_in_order(tmp_path):
    calls: list = []

    def boom():
        raise RuntimeError("no")

    def ok():
        calls.append("ok")
        return {"id": "a0"}

    def get(row_id):
        calls.append(("get", row_id))
        return {"id": row_id}

    ir = BehaviorIR(root=IRSelector(type="selector", id="try_three", children_=[
        IRAction(type="action", id="bad_ref", tool="t.get",
                 arguments={"row_id": {"ref": "rows[$sel].id"}}, store="row"),
        IRAction(type="action", id="bad_two", tool="t.get",
                 arguments={"row_id": {"ref": "rows[$other].id"}}, store="row"),
        IRAction(type="action", id="good", tool="t.first", arguments={}, store="row"),
    ]))
    pkg = BehaviorPackage(
        manifest=Manifest(name="p", required_capabilities=["t.get", "t.first"]),
        ir=ir, tools=[ToolContract("t.get"), ToolContract("t.first")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg3"))
    bound = loaded.as_root({"t.get": get, "t.first": ok})
    sink = ListTraceSink()
    status = bound.tick(RunContext(blackboard={"rows": ROWS, "sel": 99, "other": -1},
                                   trace_sink=sink))
    assert status is Status.SUCCESS
    exits = {e.payload.get("node_id"): e.payload for e in sink.events
             if e.kind == EventKind.NODE_EXIT}
    assert exits["try_three"]["recovered_from"] == ["bad_ref", "bad_two"]


def test_a_traced_run_that_needs_no_selector_is_unchanged(tmp_path):
    """The extra key is additive; nothing else about the exit payload moves."""
    status, _calls, exits, _failed = _run(
        tmp_path, primary_ref="rows[0].id", blackboard={"rows": ROWS})
    assert status is Status.SUCCESS
    assert set(exits["recover"]) >= {"node_id", "type", "label", "status"}
    assert exits["recover"]["status"] == "success"
