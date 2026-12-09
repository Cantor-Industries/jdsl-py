"""B03: verification obligation ledger — counts, fractions, admission, guards.

The old report reduced everything to two integers (`replay_checks`,
`replay_passed`) and derived `replay_coverage`, so:

* zero checks reported coverage 1.0 and `ok`, i.e. a vacuous pass (E05);
* guards were evaluated against the last recorded state and any failed episode
  auto-passed, so a guard was never really checked (E06);
* a missing runtime input, a host trace without the model's index, and a real
  mismatch all collapsed into the same bucket.

v1 records one obligation per (episode, phase, node, consumer, source) with an
explicit result: pass / fail / unknown / not_applicable. Fractions are computed
from those, are `None` when their denominator is zero, and package admission is
separate from "the replay numbers looked clean".

E10: a compile with no successful episode must be explicitly rejected, not
presented as a deployable pass.
"""
from __future__ import annotations

import copy

import pytest

from jdsl.ir.schema import (
    BehaviorIR,
    IRAction,
    IRGuard,
    IRSequence,
)
from jdsl_harness.compiler import compile_behavior, verify
from jdsl_harness.compiler.normalize import NormEpisode, NormStep
from jdsl_harness.compiler.verify import (
    FAIL,
    NA,
    PASS,
    UNKNOWN,
    Obligation,
    VerificationReport,
)
from jdsl_harness.eval.worlds import WorldW0, WorldW2

# -- helpers ------------------------------------------------------------------

def _episode(eid: str, *steps: dict, success: bool = True) -> NormEpisode:
    ep = NormEpisode(episode_id=eid)
    ep.success = success
    ep.steps = [
        NormStep(
            index=i,
            logical_tool=s["tool"],
            host_tool=s["tool"],
            arguments=s.get("args", {}),
            arg_lineage=s.get("lineage", {k: None for k in s.get("args", {})}),
            result=s.get("result"),
            store=s.get("store"),
            node_id=s.get("node_id"),
            state_before=s.get("state", {}),
            ok=s.get("ok", True),
        )
        for i, s in enumerate(steps)
    ]
    return ep


def _compiled(*nodes, inputs: list[str] | None = None) -> object:
    return type("Compiled", (), {"ir": BehaviorIR(
        root=IRSequence(type="sequence", id="root", children_=list(nodes))),
        "provenance": [], "stats": {"inputs": inputs or []},
        "required_capabilities": []})()


def _counts(results: list[str]) -> VerificationReport:
    return VerificationReport(obligations=[
        Obligation(episode_id="ep", phase="replay", kind="ref", node=f"n{i}",
                   consumer="t", source=f"s{i}", expected="x", result=r)
        for i, r in enumerate(results)
    ])


# -- arithmetic: N = P + F + U ----------------------------------------------

def test_twenty_pass_eighty_unknown_gives_the_documented_fractions():
    rep = _counts([PASS] * 20 + [UNKNOWN] * 80)
    assert rep.counts()["applicable"] == 100
    assert rep.counts()["passed"] == 20
    assert rep.counts()["unknown"] == 80
    assert rep.checked_fraction == pytest.approx(0.2)
    assert rep.pass_fraction_checked == pytest.approx(1.0)
    assert rep.confirmed_fraction == pytest.approx(0.2)


def test_not_applicable_is_excluded_from_every_denominator():
    rep = _counts([PASS] * 5 + [NA] * 50)
    assert rep.counts()["applicable"] == 5
    assert rep.counts()["not_applicable"] == 50
    assert rep.confirmed_fraction == pytest.approx(1.0)
    assert rep.checked_fraction == pytest.approx(1.0)


def test_zero_checks_has_no_measured_fraction_not_one():
    rep = _counts([])
    assert rep.replay_coverage is None       # was 1.0 (E05)
    assert rep.checked_fraction is None
    assert rep.pass_fraction_checked is None
    assert rep.confirmed_fraction is None


# -- real compiles: refs and guards become obligations ----------------------

def test_clean_w0_compile_is_not_rejected():
    """W0 replays cleanly, but its caller input `email` is not in captured state,
    so admission is honestly `experimental`, not `replay_supported` (§B03). It is
    still not rejected, and `ok` (a conservative "not rejected") holds."""
    world = WorldW0(seed=1)
    result = compile_behavior(world.generate_episodes(3), name="b03")
    rep = result.verification
    assert rep.counts()["failed"] == 0
    assert rep.counts()["unknown"] > 0          # caller input, not in the trace
    assert rep.admission == "experimental"
    assert rep.ok
    assert rep.replay_coverage < 1.0            # P/N, unknown counted against it


def test_contradictory_ref_is_a_fail_not_a_skip():
    world = WorldW0(seed=42)
    result = compile_behavior(world.generate_episodes(3), name="b03")
    broken = copy.deepcopy(result.compiled)
    action = next(n for n in broken.ir.walk()
                  if isinstance(n, IRAction) and n.tool == "get_order")
    arg = next(iter(action.arguments))
    action.arguments[arg] = {"ref": "orders[99].id"}

    rep = verify(broken, result.normalized)
    assert rep.counts()["failed"] >= 1
    assert any(o.result == FAIL and "orders[99].id" in (o.source or "")
               for o in rep.obligations)
    assert not rep.ok


def test_missing_runtime_input_is_unknown_not_a_fail():
    """A declared caller input absent from captured state cannot be replayed; it
    is unknown, and an unknown alone must not fail verification."""
    ir = _compiled(
        IRAction(type="action", id="a0", tool="lookup",
                 arguments={"email": {"ref": "email"}}, store="customer"),
        inputs=["email"],
    )
    ep = _episode("ep_0", {"tool": "lookup", "args": {"email": "c@x.com"},
                           "store": "customer", "node_id": "a0", "state": {}})
    rep = verify(ir, [ep], required_capabilities={"lookup"})
    kinds = [(o.kind, o.result) for o in rep.obligations if o.kind == "ref"]
    assert ("ref", UNKNOWN) in kinds
    assert rep.counts()["failed"] == 0


def test_compiled_action_absent_from_an_episode_is_accounted_for():
    """The old loop silently skipped an episode with no matching step. Absence is
    recorded as unknown (a coverage gap), never dropped."""
    ir = _compiled(
        IRAction(type="action", id="a0", tool="lookup",
                 arguments={"email": {"ref": "email"}}, store="customer"),
        IRAction(type="action", id="a1", tool="notify",
                 arguments={"reference": {"ref": "customer.id"}}, store="n"),
        inputs=["email"],
    )
    ep = _episode("ep_0", {"tool": "lookup", "args": {"email": "c@x.com"},
                           "store": "customer", "node_id": "a0",
                           "state": {"customer": {"id": "U1"}}})
    rep = verify(ir, [ep], required_capabilities={"lookup", "notify"})
    absent = [o for o in rep.obligations if o.node == "a1" or o.kind == "action"]
    assert any(o.result == UNKNOWN for o in absent)


# -- E10: an empty policy cannot claim readiness ----------------------------

def test_empty_compilation_is_rejected_not_deployable():
    result = compile_behavior([], name="empty")
    rep = result.verification
    assert rep.admission == "rejected"
    assert not rep.ok
    assert rep.counts()["applicable"] == 0


# -- guards: pre-action state, no auto-pass on failure ---------------------

def _guard_ir() -> object:
    return _compiled(
        IRAction(type="action", id="a0", tool="lookup",
                 arguments={"email": {"ref": "email"}}, store="customer"),
        IRGuard(type="guard", id="g", expression={"eq": [{"ref": "status"},
                                                         {"const": "pending"}]}),
        IRAction(type="action", id="a1", tool="cancel_order",
                 arguments={"order_id": {"ref": "order.id"}}, store="cancellation"),
        inputs=["email"],
    )


def test_guard_is_judged_on_state_before_its_action_not_the_final_state():
    """A correct early guard stays correct even if later state changes: the
    guard must be evaluated where its action runs (E06)."""
    ep = _episode(
        "ep_0",
        {"tool": "lookup", "args": {"email": "c@x.com"}, "store": "customer",
         "node_id": "a0", "state": {"status": "pending"}},
        {"tool": "cancel_order", "args": {}, "store": "cancellation",
         "node_id": "a1", "state": {"status": "pending", "order": {"id": "#1"}}},
    )
    rep = verify(_guard_ir(), [ep], required_capabilities={"lookup", "cancel_order"})
    guards = [o for o in rep.obligations if o.kind == "guard"]
    assert guards and all(o.result == PASS for o in guards)


def test_guard_false_before_its_action_is_a_fail():
    ep = _episode(
        "ep_0",
        {"tool": "lookup", "args": {"email": "c@x.com"}, "store": "customer",
         "node_id": "a0", "state": {"status": "shipped"}},
        {"tool": "cancel_order", "args": {}, "store": "cancellation",
         "node_id": "a1", "state": {"status": "shipped", "order": {"id": "#1"}}},
    )
    rep = verify(_guard_ir(), [ep], required_capabilities={"lookup", "cancel_order"})
    guards = [o for o in rep.obligations if o.kind == "guard"]
    assert guards and all(o.result == FAIL for o in guards)
    assert rep.counts()["failed"] >= 1


def test_valid_refusal_on_a_denied_state_is_not_applicable_not_a_pass():
    """The protected action never ran, and the guard is false at the end: a
    correct refusal. It is not applicable (not a replay pass), but it is also not
    a failure."""
    ep = _episode(
        "ep_0",
        {"tool": "lookup", "args": {"email": "c@x.com"}, "store": "customer",
         "node_id": "a0", "state": {"status": "shipped"}},
    )
    rep = verify(_guard_ir(), [ep], required_capabilities={"lookup", "cancel_order"})
    guards = [o for o in rep.obligations if o.kind == "guard"]
    assert guards and all(o.result == NA for o in guards)
    assert rep.counts()["failed"] == 0


def test_failed_episode_is_not_a_universal_guard_pass():
    """A failed episode with no branch evidence is unknown, never an automatic
    pass (the old `or not ep.success`)."""
    ep = _episode(
        "ep_0",
        {"tool": "lookup", "args": {"email": "c@x.com"}, "store": "customer",
         "node_id": "a0", "state": {}},
        success=False,
    )
    rep = verify(_guard_ir(), [ep], required_capabilities={"lookup", "cancel_order"})
    guards = [o for o in rep.obligations if o.kind == "guard"]
    assert guards and all(o.result == UNKNOWN for o in guards)


# -- multiple occurrences of the same tool are both accounted for -----------

def test_repeated_tool_occurrences_each_get_an_obligation():
    ir = _compiled(
        IRAction(type="action", id="a0", tool="get_order",
                 arguments={"order_id": {"ref": "orders[0].id"}}, store="o0"),
        IRAction(type="action", id="a1", tool="get_order",
                 arguments={"order_id": {"ref": "orders[1].id"}}, store="o1"),
    )
    ep = _episode(
        "ep_0",
        {"tool": "get_order", "args": {"order_id": "#1"}, "store": "o0",
         "node_id": "a0", "state": {"orders": [{"id": "#1"}, {"id": "#2"}]}},
        {"tool": "get_order", "args": {"order_id": "#2"}, "store": "o1",
         "node_id": "a1",
         "state": {"orders": [{"id": "#1"}, {"id": "#2"}], "o0": {"id": "#1"}}},
    )
    rep = verify(ir, [ep], required_capabilities={"get_order"})
    refs = [o for o in rep.obligations if o.kind == "ref"]
    assert {o.source for o in refs} == {"orders[0].id", "orders[1].id"}
    assert all(o.result == PASS for o in refs)


# -- admission states are distinct -----------------------------------------

def test_admission_labels_are_distinct():
    clean = verify(*_w0_pair())
    assert clean.admission == "experimental"   # caller input is unknown
    unknown_only = verify(_compiled(IRAction(
        type="action", id="a0", tool="lookup",
        arguments={"email": {"ref": "email"}}, store="customer")),
        [_episode("ep", {"tool": "lookup", "args": {}, "store": "customer",
                         "node_id": "a0", "state": {}})],
        required_capabilities={"lookup"})
    assert unknown_only.admission == "experimental"
    broken = copy.deepcopy(clean_compiled())
    action = next(n for n in broken.ir.walk()
                  if isinstance(n, IRAction) and n.tool == "get_order")
    action.arguments[next(iter(action.arguments))] = {"ref": "nope[9].id"}
    rep = verify(broken, clean_normalized())
    assert rep.admission == "rejected"


# -- E4 must stay a no-op ----------------------------------------------------

def test_replay_never_upgrades_provenance_to_e4():
    from jdsl_harness.compiler.verify import promote_replay_verified
    result = compile_behavior(WorldW0(seed=1).generate_episodes(3), name="b03")
    before = [p.evidence_grade for p in result.compiled.provenance]
    promote_replay_verified(result.compiled, result.verification)
    assert [p.evidence_grade for p in result.compiled.provenance] == before
    assert all(g != "E4" for g in before)


# -- P33: held-out episodes are never compiled on ---------------------------

def test_held_out_split_is_excluded_from_compilation():
    result = compile_behavior(WorldW0(seed=1).generate_episodes(8), name="b03-split",
                              held_out_fraction=0.33)
    train_ids = {e.episode_id for e in result.normalized}
    held_ids = {e.episode_id for e in result.held_out}
    assert train_ids and held_ids and not (train_ids & held_ids)


# -- fixtures for the admission test ---------------------------------------

_CACHE: dict[str, object] = {}


def _w0_pair():
    if "pair" not in _CACHE:
        result = compile_behavior(WorldW0(seed=1).generate_episodes(3), name="adm")
        _CACHE["pair"] = (result.compiled, result.normalized)
    return _CACHE["pair"]


def clean_compiled():
    return _w0_pair()[0]


def clean_normalized():
    return _w0_pair()[1]


# -- W2 is reported honestly, not as a pass --------------------------------

def test_w2_has_no_compiled_guard_so_no_guard_obligation_is_invented():
    world = WorldW2(seed=1)
    result = compile_behavior(world.generate_episodes(3), name="b03-w2")
    guards = [o for o in result.verification.obligations if o.kind == "guard"]
    assert guards == []   # D2: the compiler does not emit a guard yet
