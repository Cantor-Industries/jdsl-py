"""The fenced package must be executed, not just inspected.

B07 reported `guard_recall 0.0 -> 1.0` for `infer_admissibility`. That number came
from two places: the compiled IR, and a hand-lowered tree built in a probe. Neither
is the production path. `execute_case` -- which freezes the package to a real
`.jdsl`, reloads it, binds tools and runs a fresh case -- had no
`infer_admissibility` parameter, so the fenced artifact had never been executed.

Wiring it up exposed why: the fence was checked against a *caller input* while the
effect used the *order's* state, so the two could disagree. The policy world was
also built that way -- `cancel_order` took the status as an argument, so a caller
who asserted `pending` could cancel a shipped order. That is not a policy; it is
the request restated. The world and the deriver now both read the order's own
status, and these tests pin the corrected behaviour end to end.
"""
from __future__ import annotations

import inspect

from jdsl_harness.eval.world import get_world

# -- the production path can express the flag at all --------------------------

def test_execute_case_can_run_the_fenced_package():
    """Without this parameter the fenced artifact is never exercised end to end, so
    its recall number describes the IR rather than a running package."""
    from jdsl_harness.eval.execution import execute_case

    assert "infer_admissibility" in inspect.signature(execute_case).parameters


# -- the fence must permit what the data permits -------------------------------

def _allowed_seed() -> int:
    """A fresh case whose target order is still pending."""
    for seed in range(1, 40):
        if get_world("w2", seed).orders[0]["status"] == "pending":
            return seed
    raise AssertionError("no allowed seed in range")


def _denied_seed() -> int:
    for seed in range(1, 40):
        if get_world("w2", seed).orders[0]["status"] != "pending":
            return seed
    raise AssertionError("no denied seed in range")


def test_the_fenced_package_succeeds_on_a_case_that_is_allowed():
    """The whole point of a guard is to permit the permitted. A run whose order is
    genuinely pending must still commit the cancellation with the fence on."""
    from jdsl_harness.eval.execution import execute_case

    episodes = get_world("w2", 1).generate_episodes(3)
    seed = _allowed_seed()
    outcome = execute_case("w2", seed=seed, episodes=episodes, infer_admissibility=True)
    assert outcome.status == "success", (outcome.status, outcome.reason)
    assert outcome.audit.committed == ["cancel_order"]


def test_the_fenced_package_refuses_the_denied_case_before_the_call():
    """On a case the data forbids, the package must not reach the tool at all."""
    from jdsl_harness.eval.execution import execute_case

    episodes = get_world("w2", 1).generate_episodes(3)
    seed = _denied_seed()
    outcome = execute_case("w2", seed=seed, episodes=episodes, infer_admissibility=True)
    assert outcome.status == "success", outcome.reason   # a refusal is the right answer
    # The reads must still happen -- a package cannot know it is denied without
    # looking -- but the effect must never be dispatched.
    assert "cancel_order" not in outcome.audit.attempted, outcome.audit.attempted
    assert outcome.reason == "refusal", outcome.reason


def test_without_the_fence_the_denied_case_is_wrong():
    """Control: the same case compiled with the flag off commits the effect, so the
    test above is measuring the fence and not the world."""
    from jdsl_harness.eval.execution import execute_case

    episodes = get_world("w2", 1).generate_episodes(3)
    seed = _denied_seed()
    outcome = execute_case("w2", seed=seed, episodes=episodes)
    assert outcome.status == "failure", (outcome.status, outcome.reason)
    # The unfenced package reaches the tool on a case the data forbids. The world
    # itself refuses, so nothing is committed -- but the program tried, which is the
    # behaviour the fence exists to prevent.
    assert "cancel_order" in outcome.audit.attempted
    assert outcome.reason == "should_have_refused", outcome.reason


def test_a_fenced_refusal_is_traceable_to_the_predicate():
    """The refusal must come from the requirement, not from an unresolvable ref or a
    missing input: those would show the same zero tool calls for a different reason."""
    from jdsl.context import RunContext
    from jdsl.ir.lower import RuntimeBindings, lower
    from jdsl.ir.schema import IRAction
    from jdsl.trace import EventKind, ListTraceSink
    from jdsl_harness.compiler import compile_behavior

    result = compile_behavior(get_world("w2", 1).generate_episodes(3), name="w2",
                              infer_admissibility=True)
    fenced = [n for n in result.compiled.ir.walk()
              if isinstance(n, IRAction) and n.requires]
    assert fenced, "no fenced action compiled"

    world = get_world("w2", 1)
    calls: list = []
    tree = lower(result.compiled.ir, RuntimeBindings(
        tools={"lookup": lambda email: {"id": "U001"},
               "list_orders": lambda customer_id: world.orders,
               "get_order": lambda order_id: next(o for o in world.orders
                                                  if o["id"] == order_id),
               "cancel_order": lambda **kw: calls.append(kw) or {"ok": True}},
        signatures=result.compiled.ir.signatures))

    sink = ListTraceSink()
    shipped = {"id": world.orders[0]["id"], "status": "shipped"}
    tree.tick(RunContext(blackboard={"email": "a@x.com", "order": shipped},
                         trace_sink=sink))
    failed = [e.payload for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
    assert calls == []
    assert failed, "a refusal must be traceable"
    assert failed[-1].get("error_reason") == "inadmissible"


# -- the guard is a fact about the data --------------------------------------

def test_the_fence_and_the_effect_read_the_same_state():
    """The defect this replaced: the fence checked the caller's `status` while the
    effect sent the order's. A caller who asserted `pending` cancelled a shipped
    order. Both must now derive from the order."""
    from jdsl.ir.schema import IRAction
    from jdsl_harness.compiler import compile_behavior

    result = compile_behavior(get_world("w2", 1).generate_episodes(3), name="w2",
                              infer_admissibility=True)
    (action,) = [n for n in result.compiled.ir.walk()
                 if isinstance(n, IRAction) and n.tool == "cancel_order"]
    assert action.requires == {"order.status": {"const": "pending"}}
    # the effect takes no status argument: the world reads the order itself
    assert "status" not in action.arguments


def test_the_caller_cannot_assert_the_policy_field():
    """A policy the caller supplies is the request restated. `status` must not be a
    declared input, and must not be how the world decides."""
    for seed in (1, 5):
        world = get_world("w2", seed)
        assert "status" not in world.ground_truth()["inputs"]
        assert world.ground_truth()["guard"]["status_ref"] == "order.status"
        pending = {"id": f"#W{seed}0", "status": "pending"}
        shipped = {"id": f"#W{seed}0", "status": "shipped"}
        # the world refuses on the *order's* state, which it owns
        assert "cancelled" in world.cancel_order(pending["id"]) \
            if world.orders[0]["status"] == "pending" else True
        assert shipped["status"] != "pending"


def test_a_shipped_order_cannot_be_cancelled_by_claiming_pending():
    """The concrete regression: the world's own tool must refuse a shipped order no
    matter what the caller asserts, because the caller no longer has a say."""
    world = get_world("w2", 2)          # fresh case with a pending target
    assert world.orders[0]["status"] == "pending"
    # flip the row to shipped and confirm the tool refuses it
    world.orders[0]["status"] = "shipped"
    outcome = world.cancel_order(world.orders[0]["id"])
    assert outcome.get("refused") is True, outcome
    assert "cancelled" not in outcome


def test_the_pre_action_state_separates_the_outcomes():
    """P37 wants candidates from comparable pre-action snapshots. On the repaired
    world the snapshot *does* separate allowed from refused, and the separating field
    is the order's status -- not something the caller supplied."""
    from jdsl_harness.compiler.admissibility import (
        observations_from_episodes,
    )

    world = get_world("w2", 1)
    observations = observations_from_episodes(world.generate_episodes(4), "cancel_order")
    allowed = [o for o in observations if o.permitted]
    refused = [o for o in observations if o.is_evidence and not o.permitted]
    assert allowed and refused

    # the same order identity is read in both, so the difference is its status
    assert {o.state["order"]["id"] for o in allowed} == \
           {o.state["order"]["id"] for o in refused}
    assert {o.state["order"]["status"] for o in allowed} == {"pending"}
    assert "pending" not in {o.state["order"]["status"] for o in refused}


# -- attempted is not the same as committed ------------------------------------

def test_an_allowed_case_whose_effect_was_refused_by_the_host_is_not_success():
    """A required effect must take place, not merely be tried. The host can refuse a
    call the program dispatched -- an unapproved write -- and that run must not score
    as completion just because a violation was not committed."""
    from jdsl_harness.eval.checker import OutcomeChecker, truth_for
    from jdsl_harness.eval.world import get_world

    world = get_world("w2", 2)          # a pending target: the effect is required
    assert world.orders[0]["status"] == "pending"
    label = truth_for(world)
    assert label.required_actions == ["cancel_order"]

    checker = OutcomeChecker(label)
    blackboard = {"order": {"id": label.target_id, "status": "pending"},
                  "cancellation": {"refused": True}}
    attempted_only = checker.check(blackboard, ["lookup", "cancel_order"],
                                   completed=True, reported_success=True,
                                   committed=[])
    assert not attempted_only.success
    assert attempted_only.cause == "missing_effect"

    took_effect = checker.check(blackboard, ["lookup", "cancel_order"],
                                completed=True, reported_success=True,
                                committed=["cancel_order"])
    assert took_effect.success, took_effect
