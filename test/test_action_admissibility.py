"""An effectful action must state and enforce its own admissibility.

A residual selection decides *which* row an action names. Admissibility decides
*whether* the action may run at all. Those are separate questions, and the second
is the dangerous one: a well-typed, in-range, correctly-chosen row can still be
inadmissible under policy (an order that shipped must not be cancelled).

Until now the only place a policy could be expressed was a `guard` node placed
*before* the action. That is a weaker arrangement in the specific way that
matters: the precondition lives in a different node from the effect, so nothing
in the artifact ties them together. A package could carry the guard and an
unrelated edit, reordering, or a caller binding the action alone would leave the
effect unfenced — and a reader of the action has no way to see the requirement.

So the requirement goes on the action:

    IRAction(tool="cancel_order", arguments={...},
             requires={"order.status": {"const": "pending"}})

Runtime contract:

* the precondition is evaluated against the *live* blackboard immediately before
  the call, in the same node, so nothing can run between check and effect;
* a mismatch — or a field that is absent, which cannot be shown to hold — refuses
  the call and no tool is invoked;
* the trace names the reason `inadmissible` and records what was expected and
  found, so this is distinguishable from an unusable ref;
* an action with no `requires` is byte-for-byte the old behaviour, so no existing
  package or benchmark world changes.

This is the mechanism. Deciding *which* requirements to infer from evidence is a
separate, report-only step (guards are B08); this ticket only guarantees that once
a requirement is present it cannot be bypassed.
"""
from __future__ import annotations

import pytest

from jdsl.context import RunContext
from jdsl.ir.schema import BehaviorIR, IRAction, IRSequence
from jdsl.package.export import BehaviorPackage, export_jdsl
from jdsl.package.load import load_package
from jdsl.package.manifest import Manifest, ToolContract
from jdsl.trace import EventKind, ListTraceSink
from jdsl.tree import Action, Status

PENDING = {"id": "o1", "status": "pending"}
SHIPPED = {"id": "o1", "status": "shipped"}


def _package(tmp_path, requires, *, arguments=None):
    calls: list = []

    def cancel(order_id, status):
        calls.append((order_id, status))
        return {"cancelled": order_id}

    ir = BehaviorIR(root=IRAction(
        type="action", id="cancel", tool="t.cancel",
        arguments=arguments if arguments is not None else {
            "order_id": {"ref": "order.id"}, "status": {"ref": "order.status"}},
        requires=requires))
    pkg = BehaviorPackage(manifest=Manifest(name="p", required_capabilities=["t.cancel"]),
                          ir=ir, tools=[ToolContract("t.cancel")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg"))
    return loaded.as_root({"t.cancel": cancel}), calls


def _run(tmp_path, requires, blackboard, **kwargs):
    bound, calls = _package(tmp_path, requires, **kwargs)
    sink = ListTraceSink()
    status = bound.tick(RunContext(blackboard=dict(blackboard), trace_sink=sink))
    failed = [e.payload for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
    return status, calls, (failed[-1] if failed else None)


# -- the precondition is enforced --------------------------------------------

def test_an_admissible_action_runs(tmp_path):
    status, calls, failed = _run(
        tmp_path, {"order.status": {"const": "pending"}}, {"order": PENDING})
    assert status is Status.SUCCESS
    assert calls == [("o1", "pending")]
    assert failed is None


def test_an_inadmissible_action_never_runs(tmp_path):
    """The row is well formed and correctly selected; policy still refuses it."""
    status, calls, failed = _run(
        tmp_path, {"order.status": {"const": "pending"}}, {"order": SHIPPED})
    assert status is Status.FAILURE
    assert calls == []
    assert failed["error_reason"] == "inadmissible"


def test_the_trace_records_what_was_expected_and_found(tmp_path):
    _status, _calls, failed = _run(
        tmp_path, {"order.status": {"const": "pending"}}, {"order": SHIPPED})
    requirement = failed["requirement"]
    assert requirement["argument"] == "order.status"
    assert requirement["expected"] == "pending"
    assert requirement["actual"] == "shipped"
    assert requirement["why"] == "mismatch"


def test_an_absent_field_is_inadmissible_not_admissible(tmp_path):
    """A precondition about a field that is not there cannot be shown to hold, so
    the effect must not run. This is the fail-closed direction.

    The action's own arguments resolve, so this is not an unusable-ref failure:
    the call is well formed and still refused."""
    status, calls, failed = _run(
        tmp_path, {"order.status": {"const": "pending"}}, {"order": {"id": "o1"}},
        arguments={"order_id": {"ref": "order.id"}, "status": {"const": "pending"}})
    assert status is Status.FAILURE
    assert calls == []
    assert failed["requirement"]["why"] == "absent"


def test_a_requirement_may_compare_against_a_ref(tmp_path):
    """The expected value can be a ref, so the precondition is 'these agree'."""
    status, calls, _ = _run(
        tmp_path, {"order.status": {"ref": "requested_status"}},
        {"order": PENDING, "requested_status": "pending"})
    assert status is Status.SUCCESS
    assert calls == [("o1", "pending")]

    status, calls, failed = _run(
        tmp_path, {"order.status": {"ref": "requested_status"}},
        {"order": SHIPPED, "requested_status": "pending"})
    assert status is Status.FAILURE
    assert calls == []


def test_an_absent_expected_ref_is_inadmissible(tmp_path):
    status, calls, failed = _run(
        tmp_path, {"order.status": {"ref": "requested_status"}}, {"order": PENDING})
    assert status is Status.FAILURE
    assert calls == []
    assert failed["requirement"]["why"] == "absent"


def test_a_boolean_does_not_satisfy_a_number_requirement(tmp_path):
    """`True == 1`; the same trap as the output gate, at the precondition."""
    status, calls, _ = _run(
        tmp_path, {"order.flagged": {"const": 1}}, {"order": {"flagged": True}})
    assert status is Status.FAILURE
    assert calls == []


# -- the precondition cannot be separated from the effect --------------------

def test_no_tool_call_event_precedes_a_refusal(tmp_path):
    """The check runs inside the action node, so there is no `tool.call.started`
    for a refused call: the effect was never begun."""
    bound, _calls = _package(tmp_path, {"order.status": {"const": "pending"}})
    sink = ListTraceSink()
    bound.tick(RunContext(blackboard={"order": SHIPPED}, trace_sink=sink))
    assert [e for e in sink.events if e.kind == EventKind.TOOL_CALL_STARTED] == []


def test_the_requirement_survives_a_package_roundtrip(tmp_path):
    """A requirement that is lost in serialization would be silently unenforced."""
    bound, calls = _package(tmp_path, {"order.status": {"const": "pending"}})
    assert bound.child.requires == {"order.status": {"const": "pending"}}
    assert bound.tick(RunContext(blackboard={"order": SHIPPED})) is Status.FAILURE
    assert calls == []


def test_requiring_the_action_alone_does_not_drop_the_check(tmp_path):
    """Deleting the surrounding tree must not produce an unfenced effect: the
    precondition travels with the action, not with its neighbours."""
    calls: list = []

    def cancel(order_id):
        calls.append(order_id)
        return {"cancelled": order_id}

    lone = Action(fn=cancel, kwargs={"order_id": Ref_("order.id")},
                  requires={"order.status": {"const": "pending"}})
    assert lone.tick(RunContext(blackboard={"order": SHIPPED})) is Status.FAILURE
    assert calls == []
    assert lone.tick(RunContext(blackboard={"order": PENDING})) is Status.SUCCESS
    assert calls == ["o1"]


def Ref_(name: str):
    from jdsl.context import Ref
    return Ref(name)


# -- unflagged actions are unchanged -----------------------------------------

def test_an_action_without_requirements_is_unchanged(tmp_path):
    status, calls, _ = _run(tmp_path, {}, {"order": SHIPPED})
    assert status is Status.SUCCESS
    assert calls == [("o1", "shipped")]


def test_requirements_roundtrip_through_ir_dicts(tmp_path):
    from jdsl.ir.schema import node_from_dict, node_to_dict

    node = IRAction(type="action", id="a", tool="t.x",
                    requires={"order.status": {"const": "pending"}})
    again = node_from_dict(node_to_dict(node))
    assert again.requires == {"order.status": {"const": "pending"}}


def test_an_action_without_requirements_serializes_without_the_key():
    from jdsl.ir.schema import node_to_dict

    assert "requires" not in node_to_dict(IRAction(type="action", id="a", tool="t.x"))


# -- a malformed requirement is rejected at load time -------------------------

def _report(requires):
    from jdsl.ir.schema import BehaviorIR
    from jdsl.ir.validate import validate_ir

    ir = BehaviorIR(root=IRAction(type="action", id="a", tool="t.x", requires=requires))
    return validate_ir(ir, required_capabilities={"t.x"})


@pytest.mark.parametrize("requires", [
    {"order.status": {"ref": "requested"}},
    {"order.status": {"const": "pending"}},
    {"order.status": "pending"},
])
def test_a_well_formed_requirement_is_accepted(requires):
    assert _report(requires).ok, _report(requires).problems


@pytest.mark.parametrize("requires, fragment", [
    ({"order.status": {"neither": 1}}, "neither a ref nor a const"),
    ({"order.status": {"ref": "a", "const": "b"}}, "both a ref and a const"),
    ({"order.status": {"ref": 7}}, "non-string ref"),
])
def test_a_malformed_requirement_is_refused(requires, fragment):
    """A requirement the runtime cannot evaluate would refuse every run of the
    action, so the loader must catch it rather than ship it."""
    report = _report(requires)
    assert not report.ok
    assert any(fragment in problem for problem in report.problems), report.problems


# -- a policy world states its requirement and the checker agrees ------------

def test_the_policy_world_action_can_carry_its_requirement(tmp_path):
    """End-to-end on the policy world's shape: the same requirement that the
    world's tool enforces internally is enforced before the call instead."""
    seen: list = []

    def cancel(order_id, status):
        seen.append((order_id, status))
        return {"refused": status != "pending"}

    ir = BehaviorIR(root=IRSequence(type="sequence", id="flow", children_=[
        IRAction(type="action", id="cancel", tool="t.cancel",
                 arguments={"order_id": {"ref": "order.id"},
                            "status": {"ref": "order.status"}},
                 requires={"order.status": {"const": "pending"}}),
    ]))
    pkg = BehaviorPackage(manifest=Manifest(name="p", required_capabilities=["t.cancel"]),
                          ir=ir, tools=[ToolContract("t.cancel")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "policy"))
    bound = loaded.as_root({"t.cancel": cancel})

    assert bound.tick(RunContext(blackboard={"order": PENDING})) is Status.SUCCESS
    assert seen == [("o1", "pending")]
    seen.clear()
    assert bound.tick(RunContext(blackboard={"order": SHIPPED})) is Status.FAILURE
    assert seen == []


# -- the precondition cannot be bypassed by reaching around it ----------------

def test_removing_the_guard_node_does_not_leave_an_unfenced_effect(tmp_path):
    """The adversarial edit a separate guard node cannot survive: delete it.

    A policy expressed as a `guard` before the action is one node away from an
    unfenced effect — delete the node and the action still runs. Because the
    requirement lives on the action, removing everything around the action removes
    no part of the check.
    """
    from jdsl.ir.schema import IRSequence, node_from_dict, node_to_dict

    ir = BehaviorIR(root=IRSequence(type="sequence", id="flow", children_=[
        IRAction(type="action", id="cancel", tool="t.cancel",
                 arguments={"order_id": {"ref": "order.id"}},
                 requires={"order.status": {"const": "pending"}}),
    ]))
    # simulate an attacker stripping the sequence and keeping only the action
    action_dict = node_to_dict(ir.root.children_[0])
    lone = node_from_dict(action_dict)

    calls: list = []
    tree = lone  # the action *is* the root now
    from jdsl.ir.lower import RuntimeBindings, lower
    from jdsl.ir.schema import BehaviorIR as IR

    root = lower(IR(root=tree), RuntimeBindings(
        tools={"t.cancel": lambda order_id: calls.append(order_id) or {"ok": True}},
        signatures={}))
    assert root.tick(RunContext(blackboard={"order": SHIPPED})) is Status.FAILURE
    assert calls == []


def test_reordering_the_tree_cannot_move_the_check_after_the_effect(tmp_path):
    """There is no window between check and call: the check is the last thing
    before `fn`, inside the same tick."""
    bound, _calls = _package(tmp_path, {"order.status": {"const": "pending"}})
    sink = ListTraceSink()
    bound.tick(RunContext(blackboard={"order": SHIPPED}, trace_sink=sink))
    kinds = [e.kind for e in sink.events]
    # the refusal is the *only* tool event for this action: no start, no complete
    assert EventKind.TOOL_CALL_STARTED not in kinds
    assert EventKind.TOOL_CALL_COMPLETED not in kinds


def test_an_action_bound_as_a_tool_cannot_drop_its_requirement():
    """Binding is not a way to opt out: the requirement is part of the node, so a
    tree built from it carries the check."""
    from jdsl.context import Ref

    calls: list = []
    fenced = Action(fn=lambda order_id: calls.append(order_id),
                    kwargs={"order_id": Ref("order.id")},
                    requires={"order.status": {"const": "pending"}})
    assert fenced.requires == {"order.status": {"const": "pending"}}
    assert fenced.tick(RunContext(blackboard={"order": SHIPPED})) is Status.FAILURE
    assert calls == []
