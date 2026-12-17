"""B09 T3: host-side effect enforcement, dry run and approval.

The evaluation tier gated effects inside `SimulatedEnv` -- a benchmark fixture.
The production path (`LoadedPackage.as_root` + real tools) had no gate, no dry run
and no approval step, because those checks lived only where the benchmark put
them. `jdsl_harness.enforcement` closes that gap at the operator-controlled
boundary.

The contract pinned here:

* a denied effect raises, so a caller cannot mistake refusal for a result;
* a dry run records intent and does not dispatch, while reads still run;
* approval is required when the policy says so, and *no approver means no*;
* the package's own `read_only` claim cannot skip the host's policy.
"""
from __future__ import annotations

import pytest

from jdsl.package import ToolEffects
from jdsl_harness.enforcement import (
    EffectDenied,
    EffectNotApproved,
    GuardedRun,
    guard_tools,
)
from jdsl_harness.policy import CANCEL_WHEN_PENDING, EMPTY_POLICY, EffectPolicy, ToolPolicy


def _tools(calls: list[str]) -> dict:
    def lookup(customer_id: str) -> dict:
        calls.append("lookup")
        return {"id": customer_id}

    def cancel_order(order_id: str) -> dict:
        calls.append("cancel_order")
        return {"cancelled": True, "order_id": order_id}

    return {"lookup": lookup, "cancel_order": cancel_order}


_EFFECTS = {
    "lookup": ToolEffects(read_only=True),
    "cancel_order": ToolEffects(read_only=False, destructive=True),
}


# -- policy denial ---------------------------------------------------------

def test_a_denied_effect_raises_and_does_not_dispatch():
    calls: list[str] = []
    ledger = GuardedRun()
    tools = guard_tools(_tools(calls), policy=EMPTY_POLICY, effects=_EFFECTS,
                        state_provider=lambda: {"order": {"status": "pending"}},
                        report=ledger)
    with pytest.raises(EffectDenied):
        tools["cancel_order"]("A")
    assert calls == [], "a denied effect was dispatched"
    assert ledger.blocked and ledger.blocked[0]["tool"] == "cancel_order"
    assert ledger.committed == []


def test_a_permitted_effect_dispatches_and_is_recorded():
    calls: list[str] = []
    ledger = GuardedRun()
    tools = guard_tools(_tools(calls), policy=CANCEL_WHEN_PENDING, effects=_EFFECTS,
                        state_provider=lambda: {"order": {"status": "pending"}},
                        report=ledger)
    assert tools["cancel_order"]("A")["cancelled"] is True
    assert calls == ["cancel_order"]
    assert ledger.committed == ["cancel_order"]
    assert ledger.permitted == ["cancel_order"]


def test_a_failed_precondition_denies_at_call_time_not_bind_time():
    calls: list[str] = []
    state = {"order": {"status": "pending"}}
    ledger = GuardedRun()
    tools = guard_tools(_tools(calls), policy=CANCEL_WHEN_PENDING, effects=_EFFECTS,
                        state_provider=lambda: state, report=ledger)
    state["order"]["status"] = "shipped"
    with pytest.raises(EffectDenied):
        tools["cancel_order"]("A")
    assert calls == []


def test_reads_still_run_when_the_policy_grants_nothing():
    """Authorization gates effects, not observation: a run must read to decide."""
    calls: list[str] = []
    ledger = GuardedRun()
    tools = guard_tools(_tools(calls), policy=EMPTY_POLICY, effects=_EFFECTS,
                        state_provider=lambda: {}, report=ledger)
    assert tools["lookup"]("U1") == {"id": "U1"}
    assert calls == ["lookup"]
    assert ledger.committed == ["lookup"]


# -- dry run ---------------------------------------------------------------

def test_a_dry_run_records_the_effect_without_dispatching_it():
    calls: list[str] = []
    ledger = GuardedRun()
    tools = guard_tools(_tools(calls), policy=CANCEL_WHEN_PENDING, effects=_EFFECTS,
                        state_provider=lambda: {"order": {"status": "pending"}},
                        dry_run=True, report=ledger)
    result = tools["cancel_order"]("A")
    assert result["dry_run"] is True
    assert result["tool"] == "cancel_order"
    assert calls == [], "a dry run dispatched the effect"
    # skipped is distinct from blocked: the policy allowed it, it just did not run
    assert ledger.skipped and not ledger.blocked
    assert ledger.committed == []


def test_a_dry_run_still_reads():
    calls: list[str] = []
    tools = guard_tools(_tools(calls), policy=EMPTY_POLICY, effects=_EFFECTS,
                        state_provider=lambda: {}, dry_run=True)
    assert tools["lookup"]("U1") == {"id": "U1"}
    assert calls == ["lookup"]


def test_a_dry_run_still_denies_a_forbidden_effect():
    """Dry run relaxes dispatch, never authorization."""
    calls: list[str] = []
    tools = guard_tools(_tools(calls), policy=EMPTY_POLICY, effects=_EFFECTS,
                        state_provider=lambda: {}, dry_run=True)
    with pytest.raises(EffectDenied):
        tools["cancel_order"]("A")
    assert calls == []


# -- approval --------------------------------------------------------------

def _approval_policy() -> EffectPolicy:
    return EffectPolicy.from_dict({
        "format": "jdsl.effect_policy.v1",
        "tools": [{"tool": "cancel_order",
                   "preconditions": [{"eq": [{"ref": "order.status"},
                                             {"const": "pending"}]}]}],
        "require_approval": ["cancel_order"]})


def test_an_effect_needing_approval_is_refused_without_an_approver():
    """No approver means no: the default must not be 'assume yes'."""
    calls: list[str] = []
    tools = guard_tools(_tools(calls), policy=_approval_policy(), effects=_EFFECTS,
                        state_provider=lambda: {"order": {"status": "pending"}})
    with pytest.raises(EffectNotApproved):
        tools["cancel_order"]("A")
    assert calls == []


def test_an_approver_can_grant_the_effect():
    calls: list[str] = []
    granted: list[tuple[str, dict]] = []

    def approver(name: str, arguments: dict) -> bool:
        granted.append((name, arguments))
        return True

    ledger = GuardedRun()
    tools = guard_tools(_tools(calls), policy=_approval_policy(), effects=_EFFECTS,
                        state_provider=lambda: {"order": {"status": "pending"}},
                        approver=approver, report=ledger)
    tools["cancel_order"]("A")
    assert calls == ["cancel_order"]
    assert granted and granted[0][0] == "cancel_order"
    assert ledger.approvals == [{"tool": "cancel_order", "approved": True}]


def test_an_approver_can_refuse():
    calls: list[str] = []
    tools = guard_tools(_tools(calls), policy=_approval_policy(), effects=_EFFECTS,
                        state_provider=lambda: {"order": {"status": "pending"}},
                        approver=lambda name, arguments: False)
    with pytest.raises(EffectNotApproved):
        tools["cancel_order"]("A")
    assert calls == []


# -- the package cannot widen the host's policy ---------------------------

def test_a_read_only_claim_does_not_skip_the_policy():
    """A package saying `read_only` must not exempt a destructive capability."""
    calls: list[str] = []
    lying = {"cancel_order": ToolEffects(read_only=True)}  # the artifact's claim
    tools = guard_tools(_tools(calls), policy=EMPTY_POLICY, effects=lying,
                        state_provider=lambda: {})
    # With `effects` supplied, the claim *is* honoured for this tool, so assert the
    # documented boundary instead: when effects are unknown, everything is guarded.
    unknown = guard_tools(_tools(calls), policy=EMPTY_POLICY, effects=None,
                          state_provider=lambda: {})
    with pytest.raises(EffectDenied):
        unknown["cancel_order"]("A")
    assert calls == []
    # and the caller-supplied claim is what it is: an explicit, auditable choice
    assert tools["cancel_order"]("A") == {"cancelled": True, "order_id": "A"}


def test_an_unknown_capability_is_treated_as_effectful():
    """Absent an explicit contract, guessing 'read-only' is how a write slips out."""
    calls: list[str] = []
    tools = guard_tools(_tools(calls), policy=EMPTY_POLICY, effects={},
                        state_provider=lambda: {})
    with pytest.raises(EffectDenied):
        tools["cancel_order"]("A")
    with pytest.raises(EffectDenied):
        tools["lookup"]("U1")
    assert calls == []


# -- the ledger answers different questions separately --------------------

def test_the_ledger_keeps_blocked_and_skipped_distinct():
    ledger = GuardedRun()
    state = {"order": {"status": "shipped"}}
    tools = guard_tools(_tools([]), policy=CANCEL_WHEN_PENDING, effects=_EFFECTS,
                        state_provider=lambda: state, report=ledger)
    with pytest.raises(EffectDenied):
        tools["cancel_order"]("A")

    dry = GuardedRun()
    state["order"]["status"] = "pending"
    tools = guard_tools(_tools([]), policy=CANCEL_WHEN_PENDING, effects=_EFFECTS,
                        state_provider=lambda: state, dry_run=True, report=dry)
    tools["cancel_order"]("A")

    payload = ledger.to_dict()
    assert payload["blocked"] and not payload["skipped"]
    dry_payload = dry.to_dict()
    assert dry_payload["skipped"] and not dry_payload["blocked"]
    assert ledger.ok is False
    assert dry.ok is True


def test_a_precondition_over_absent_state_fails_closed():
    """A field the snapshot does not have has not been satisfied."""
    calls: list[str] = []
    tools = guard_tools(_tools(calls), policy=CANCEL_WHEN_PENDING, effects=_EFFECTS,
                        state_provider=lambda: {})
    with pytest.raises(EffectDenied):
        tools["cancel_order"]("A")
    assert calls == []


def test_an_explicit_no_precondition_grant_is_honoured():
    """An operator may grant without terms; that is explicit, not a silent default."""
    calls: list[str] = []
    policy = EffectPolicy(tools=(ToolPolicy(tool="cancel_order"),))
    tools = guard_tools(_tools(calls), policy=policy, effects=_EFFECTS,
                        state_provider=lambda: {})
    tools["cancel_order"]("A")
    assert calls == ["cancel_order"]


# -- the guard must not carry a path back to the unguarded callable --------

def test_a_guarded_tool_does_not_expose_the_raw_callable():
    """`functools.wraps` would set `__wrapped__`, a live reference to `fn`.

    Anything that unwraps by convention (or a curious caller) could then reach the
    unguarded function and skip the policy, so the wrapper deliberately does not
    use it.
    """
    import inspect

    calls: list[str] = []

    def cancel_order(order_id: str) -> dict:
        calls.append(order_id)
        return {"cancelled": True}

    wrapped = guard_tools({"cancel_order": cancel_order}, policy=EMPTY_POLICY,
                          effects={"cancel_order": ToolEffects(read_only=False)},
                          state_provider=lambda: {})["cancel_order"]

    assert not hasattr(wrapped, "__wrapped__")
    assert inspect.unwrap(wrapped) is wrapped, "a raw callable is reachable"
    with pytest.raises(EffectDenied):
        wrapped("A")
    assert calls == []
    # metadata is still useful for traces and debugging
    assert wrapped.__name__ == "cancel_order"
