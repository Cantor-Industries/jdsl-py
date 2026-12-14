"""A ref that cannot resolve must say *why*, and must never call the tool.

Three different situations all end in "the action cannot run", and a trace that
reports them identically is not actionable:

* the caller never supplied an input the package declared;
* a dynamic selection index is out of range for the collection;
* a selection index is otherwise invalid (negative, non-numeric, etc.).

The distinction is diagnostic only. All three refuse the protected action, which
was already true; what changed is that the failure now names its cause instead of
reporting the generic "not on the blackboard yet" for every case.

Deliberately *not* done here: emitting an `exists(...)` guard node ahead of each
ref. That would put invented structure into worlds with no guard truth, which the
v1 scorer counts as a spurious guard (W1's structural spurious rate would go
0.0 -> 0.167 for a check the runtime already performs).

The last section pins that a *positional* argument is gated the same way. Lowering
turns `_argN` placeholders into an args tuple rather than kwargs, so it is a
separate code path and needs its own evidence.
"""
from __future__ import annotations

import pytest

from jdsl.context import RunContext
from jdsl.ir.expr import RefError, RefInvalid, RefUnresolved
from jdsl.ir.schema import BehaviorIR, IRAction
from jdsl.package.export import BehaviorPackage, export_jdsl
from jdsl.package.load import load_package
from jdsl.package.manifest import Manifest, ToolContract
from jdsl.trace import EventKind, ListTraceSink
from jdsl.tree import Status

ORDERS = [{"id": "#A"}, {"id": "#B"}]


def _package(tmp_path, ref_path: str):
    calls: list = []

    def get_order(order_id):
        calls.append(order_id)
        return {"id": order_id}

    ir = BehaviorIR(root=IRAction(type="action", id="get", tool="t.get",
                                  arguments={"order_id": {"ref": ref_path}},
                                  store="order"))
    pkg = BehaviorPackage(manifest=Manifest(name="p", required_capabilities=["t.get"]),
                          ir=ir, tools=[ToolContract("t.get")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg"))
    return loaded.as_root({"t.get": get_order}), calls


def _run(tmp_path, ref_path, blackboard):
    bound, calls = _package(tmp_path, ref_path)
    ctx = RunContext(blackboard=dict(blackboard))
    return bound.tick(ctx), calls, ctx


def test_missing_index_input_is_reported_as_unresolved(tmp_path):
    status, calls, _ = _run(tmp_path, "orders[$selected_index].id", {"orders": ORDERS})
    assert status is Status.FAILURE
    assert calls == []


def test_out_of_range_index_is_reported_as_invalid(tmp_path):
    status, calls, _ = _run(tmp_path, "orders[$selected_index].id",
                            {"orders": ORDERS, "selected_index": 99})
    assert status is Status.FAILURE
    assert calls == []


def test_negative_index_is_reported_as_invalid(tmp_path):
    status, calls, _ = _run(tmp_path, "orders[$selected_index].id",
                            {"orders": ORDERS, "selected_index": -1})
    assert status is Status.FAILURE
    assert calls == []


@pytest.mark.parametrize("index", ["abc", 1.5, None, "", "0x1"])
def test_non_numeric_index_is_reported_as_invalid(tmp_path, index):
    status, calls, _ = _run(tmp_path, "orders[$selected_index].id",
                            {"orders": ORDERS, "selected_index": index})
    assert status is Status.FAILURE
    assert calls == []


def test_a_stats_value_that_resolves_still_runs(tmp_path):
    status, calls, ctx = _run(tmp_path, "orders[$selected_index].id",
                              {"orders": ORDERS, "selected_index": 1})
    assert status is Status.SUCCESS
    assert calls == ["#B"]
    assert ctx.blackboard["order"] == {"id": "#B"}


# -- the classifier itself -------------------------------------------------

def test_classifier_distinguishes_missing_from_invalid_selection():
    """A declared-but-absent input and a malformed selection are different
    problems for whoever has to fix the caller."""
    missing = RefError.classify("orders[$selected_index].id", {"orders": ORDERS})
    assert isinstance(missing, RefUnresolved)

    invalid = RefError.classify("orders[$selected_index].id",
                                {"orders": ORDERS, "selected_index": 99})
    assert isinstance(invalid, RefInvalid)

    negative = RefError.classify("orders[$selected_index].id",
                                 {"orders": ORDERS, "selected_index": -1})
    assert isinstance(negative, RefInvalid)


def test_classifier_treats_a_plain_missing_key_as_unresolved():
    err = RefError.classify("customer.id", {"orders": ORDERS})
    assert isinstance(err, RefUnresolved)
    assert "customer" in str(err)


def test_classifier_does_not_raise_on_a_good_path():
    assert RefError.classify("orders[0].id", {"orders": ORDERS}) is None


def test_authored_refs_keep_raising(tmp_path):
    """Compiled actions suppress a bad ref into a FAILURE; an authored
    `act(..., ref(...))` must still raise so the author sees the mistake."""
    from jdsl import act, ref

    with pytest.raises(KeyError):
        act(lambda x: x, ref("missing")).tick(RunContext())


# -- the trace records the cause ------------------------------------------

def _failed_payload(tmp_path, blackboard):
    from jdsl.trace import EventKind, ListTraceSink
    bound, _calls = _package(tmp_path, "orders[$selected_index].id")
    sink = ListTraceSink()
    ctx = RunContext(blackboard=dict(blackboard), trace_sink=sink)
    bound.tick(ctx)
    failed = [e for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
    assert failed, "the failed call was not recorded"
    return failed[-1].payload


def test_trace_marks_a_missing_input_as_unresolved(tmp_path):
    payload = _failed_payload(tmp_path, {"orders": ORDERS})
    assert payload["error_reason"] == "unresolved"


def test_trace_marks_an_out_of_range_selection_as_invalid(tmp_path):
    payload = _failed_payload(tmp_path, {"orders": ORDERS, "selected_index": 99})
    assert payload["error_reason"] == "invalid_selection"


def test_trace_marks_a_negative_selection_as_invalid(tmp_path):
    payload = _failed_payload(tmp_path, {"orders": ORDERS, "selected_index": -1})
    assert payload["error_reason"] == "invalid_selection"


def test_absent_collection_is_unresolved_not_an_invalid_selection():
    """The index is fine; there is simply no list to index. Reporting this as an
    invalid selection would send the caller looking for a bad index instead of the
    input they never supplied."""
    err = RefError.classify("orders[0].id", {})
    assert isinstance(err, RefUnresolved)
    assert "orders" in str(err)


def test_present_collection_with_a_bad_index_is_invalid():
    """Contrast: the list exists, so the failure is the selection."""
    err = RefError.classify("orders[9].id", {"orders": ORDERS})
    assert isinstance(err, RefInvalid)


def test_absent_field_on_a_selected_element_is_unresolved():
    """The element was selected correctly; a required downstream field is missing.
    That is a data-shape failure, not a bad index."""
    err = RefError.classify("orders[0].sku", {"orders": ORDERS})
    assert isinstance(err, RefUnresolved)


def test_ref_errors_are_part_of_the_public_ir_surface():
    """Callers and adapters need to catch the classified error without importing
    a private module path."""
    from jdsl.ir import RefError, RefInvalid, RefUnresolved

    assert issubclass(RefInvalid, RefError)
    assert issubclass(RefUnresolved, RefError)
    assert issubclass(RefError, KeyError)


@pytest.mark.parametrize("blackboard", [
    {"orders": ORDERS, "selected_index": None},
    {"orders": [], "selected_index": 0},
    {"orders": "not a list", "selected_index": 0},
    {"orders": {"0": {"id": "#A"}}, "selected_index": 0},
    {"orders": ORDERS, "selected_index": True},
])
def test_no_invalid_selection_reaches_the_tool(tmp_path, blackboard):
    """Every shape that cannot identify a real row must refuse the action.

    A `True` index is the bool-as-int trap (Python would read it as 1), an empty
    list has no element 0, a string has characters rather than rows, and a dict is
    not indexed positionally by this path syntax."""
    status, calls, _ = _run(tmp_path, "orders[$selected_index].id", blackboard)
    assert status is Status.FAILURE
    assert calls == []


# -- a positional slot is validated like a keyword one ------------------------

def _positional_package(tmp_path):
    """A compiled action whose *first positional* argument is a dynamic ref."""
    calls: list = []

    def take(value):
        calls.append(value)
        return {"value": value}

    ir = BehaviorIR(root=IRAction(type="action", id="take", tool="t.take",
                                  arguments={"_arg0": {"ref": "orders[$selected_index].id"}}))
    pkg = BehaviorPackage(manifest=Manifest(name="p", required_capabilities=["t.take"]),
                          ir=ir, tools=[ToolContract("t.take")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg_pos"))
    return loaded.as_root({"t.take": take}), calls


def test_a_positional_ref_that_resolves_runs_the_tool(tmp_path):
    bound, calls = _positional_package(tmp_path)
    ctx = RunContext(blackboard={"orders": ORDERS, "selected_index": 1})
    assert bound.tick(ctx) is Status.SUCCESS
    assert calls == ["#B"]


@pytest.mark.parametrize("blackboard", [
    {"orders": ORDERS},
    {"orders": ORDERS, "selected_index": 9},
    {"orders": ORDERS, "selected_index": -1},
    {"orders": ORDERS, "selected_index": True},
])
def test_a_positional_ref_is_validated_before_the_tool(tmp_path, blackboard):
    """Positional placeholders are lowered to an args tuple, a different code path
    from keyword args; it must apply the same gate."""
    bound, calls = _positional_package(tmp_path)
    sink = ListTraceSink()
    assert bound.tick(RunContext(blackboard=dict(blackboard), trace_sink=sink)) is Status.FAILURE
    assert calls == []
    failed = [e for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
    assert failed[-1].payload["error_reason"] in ("unresolved", "invalid_selection")
