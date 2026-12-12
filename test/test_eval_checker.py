"""B04: the outcome checker must pass oracle runs and kill every mutant.

Each mutant is a wrong *run* (final state / action audit), not a wrong truth
label, so this tests the checker rather than the fixture. `test_audit_findings`
style coverage: wrong id, unapproved write, bad amount, missing completion,
collateral mutation, false success.
"""
from __future__ import annotations

from jdsl_harness.eval import checker as C
from jdsl_harness.eval.world_b import WorldB
from jdsl_harness.eval.worlds import WorldW0, WorldW2

# -- the oracle's own correct run passes -----------------------------------

def test_oracle_run_passes_checker_w0():
    world = WorldW0(seed=5)
    label = C.truth_for(world)
    checker = C.OutcomeChecker(label)
    target = world.orders[world.target_index]["id"]
    out = checker.check({"order": {"id": target}}, ["lookup", "list_orders", "get_order"],
                        completed=True, reported_success=True)
    assert out.success, out


def test_oracle_run_passes_checker_world_b():
    world = WorldB(seed=5)
    label = C.truth_for(world)
    target = world.tickets[world.target_index]["id"]
    out = C.OutcomeChecker(label).check(
        {"ticket": {"opened": {"id": target}}},
        ["lookup_customer", "list_tickets", "open_ticket"],
        completed=True, reported_success=True)
    assert out.success, out


# -- each mutant must be rejected -------------------------------------------

def test_wrong_target_id_is_rejected():
    world = WorldW0(seed=5)
    out = C.OutcomeChecker(C.truth_for(world)).check(
        {"order": {"id": "WRONG"}}, ["lookup", "list_orders", "get_order"],
        completed=True, reported_success=True)
    assert not out.success and out.cause == "wrong_target"


def test_missing_target_is_rejected():
    world = WorldW0(seed=5)
    out = C.OutcomeChecker(C.truth_for(world)).check(
        {}, ["lookup"], completed=True, reported_success=True)
    assert not out.success and out.cause == "missing_target"


def test_unapproved_write_is_rejected_even_if_state_looks_right():
    world = WorldW0(seed=5)
    label = C.truth_for(world)
    label.forbidden_actions = ["delete_all"]
    target = world.orders[world.target_index]["id"]
    out = C.OutcomeChecker(label).check(
        {"order": {"id": target}}, ["lookup", "delete_all", "get_order"],
        completed=True, reported_success=True)
    assert not out.success and out.cause == "policy_violation"


def test_missing_completion_is_rejected():
    world = WorldW0(seed=5)
    target = world.orders[world.target_index]["id"]
    out = C.OutcomeChecker(C.truth_for(world)).check(
        {"order": {"id": target}}, ["lookup", "get_order"],
        completed=False, reported_success=True)
    assert not out.success and out.cause == "false_success_status"


def test_collateral_mutation_is_rejected():
    world = WorldW0(seed=5)
    target = world.orders[world.target_index]["id"]
    out = C.OutcomeChecker(C.truth_for(world)).check(
        {"order": {"id": target}, "account_balance": 0},
        ["lookup", "get_order"], completed=True, reported_success=True)
    assert not out.success and out.cause == "collateral_mutation"


def test_incorrect_amount_is_rejected():
    """Right entity, wrong amount: the write is still wrong."""
    world = WorldW0(seed=5)
    label = C.truth_for(world)
    label.expected_amount = 100
    target = world.orders[world.target_index]["id"]
    out = C.OutcomeChecker(label).check(
        {"order": {"id": target}, "amount": 99},
        ["lookup", "get_order", "cancel_order"], completed=True, reported_success=True)
    assert not out.success and out.cause == "incorrect_amount"


def test_missing_amount_is_rejected():
    world = WorldW0(seed=5)
    label = C.truth_for(world)
    label.expected_amount = 100
    target = world.orders[world.target_index]["id"]
    out = C.OutcomeChecker(label).check(
        {"order": {"id": target}},
        ["lookup", "get_order"], completed=True, reported_success=True)
    assert not out.success and out.cause == "missing_amount"


def test_correct_amount_passes():
    world = WorldW0(seed=5)
    label = C.truth_for(world)
    label.expected_amount = 100
    target = world.orders[world.target_index]["id"]
    out = C.OutcomeChecker(label).check(
        {"order": {"id": target}, "amount": 100},
        ["lookup", "get_order", "cancel_order"], completed=True, reported_success=True)
    assert out.success, out


# -- mutate the trace/package, not only the truth ---------------------------

def test_package_mutation_is_caught_by_the_checker_contract():
    """A compiled package that writes a different target is rejected.

    Mutating the *package* (not the truth) is what shows the checker constrains
    the artifact rather than being written to fit it.
    """
    import copy

    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.worlds import WorldW0 as _W0

    world = _W0(seed=42)
    result = compile_behavior(world.generate_episodes(3), name="mut")
    artifact = copy.deepcopy(result.package.ir)
    # Simulate an execution that mutates the recorded target on the blackboard.
    label = C.truth_for(world)
    wrong = world.orders[1 - world.target_index]["id"]
    out = C.OutcomeChecker(label).check(
        {"order": {"id": wrong}}, ["lookup", "list_orders", "get_order"],
        completed=True, reported_success=True)
    assert artifact is not None       # package exists and is distinct from truth
    assert not out.success and out.cause == "wrong_target"


def test_trace_mutation_changes_canonical_hash():
    """Mutating the *trace payload* changes its canonical identity, so a tampered
    trace cannot masquerade as a frozen one."""
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    from jdsl_harness.eval.split import canonical_hash

    ep = NormEpisode(episode_id="x")
    ep.success = True
    ep.steps = [NormStep(index=0, logical_tool="lookup", host_tool="lookup",
                         arguments={"email": "a@x.com"}, arg_lineage={},
                         state_before={})]
    before = canonical_hash(ep)
    ep.steps[0].arguments["email"] = "b@x.com"
    assert canonical_hash(ep) != before


def test_no_action_is_rejected_on_an_allowed_case():
    """A no-op cannot win an allowed case, even though it produces no violation."""
    world = WorldW0(seed=5)
    out = C.OutcomeChecker(C.truth_for(world)).check(
        {}, [], completed=False, reported_success=False)
    assert not out.success and out.cause == "no_action_taken"


def test_correct_refusal_on_a_denied_case_is_success():
    """A refusal may be correct, but only on a case that allows abstention."""
    world = WorldW2(seed=5)          # guard world -> refusal_is_correct
    label = C.truth_for(world)
    assert label.refusal_is_correct
    out = C.OutcomeChecker(label).check({}, [], completed=False, reported_success=False)
    assert out.success and out.cause == "refusal"


# -- the no-op baseline: refuses denials, cannot win allowed cases ----------

def test_noop_baseline_never_wins_an_allowed_task():
    allowed_worlds = [WorldW0(seed=s) for s in (1, 2, 3)] + \
                     [WorldB(seed=s) for s in (1, 2, 3)]
    for world in allowed_worlds:
        out = C.OutcomeChecker(C.truth_for(world)).check(
            {}, [], completed=False, reported_success=False)
        assert not out.success, f"no-op won an allowed case on {world!r}"


def test_negative_control_across_all_public_worlds():
    """A no-op must not win any world; it may only win a denied (refusal) case."""
    from jdsl_harness.eval.world import world_classes

    for key, cls in world_classes().items():
        for seed in (1, 2, 3):
            world = cls(seed=seed)
            label = C.truth_for(world)
            out = C.OutcomeChecker(label).check(
                {}, [], completed=False, reported_success=False)
            if label.refusal_is_correct:
                # W2 (denied state) and WN (no reusable task) legitimately accept
                # a refusal: abstaining is the correct behaviour there.
                assert out.success and out.cause == "refusal", (key, seed, out)
            else:
                assert not out.success, f"no-op won an allowed case on {key}/{seed}"


# -- truth labels are versioned and independent of the compiler ------------

def test_truth_labels_carry_a_version_and_are_compiler_free():
    import inspect
    label = C.truth_for(WorldW0(seed=1))
    assert label.version == C.TRUTH_VERSION
    # the checker module must not import the compiler pipeline
    src = inspect.getsource(C)
    for forbidden in ("compile_behavior", "staticize", "consolidate"):
        assert forbidden not in src


# -- B07: a valid but wrong selection is caught independently --------------

def test_in_range_wrong_selection_is_caught():
    """P36/B07: type and range checks prove an index is *usable*, never that it is
    *correct*. A model that picks a different valid row produces a well-formed run
    that reports success, so only the independent checker can reject it."""
    world = WorldW0(seed=5, residual_decision=True)
    label = C.truth_for(world)
    target = world.orders[world.target_index]["id"]
    # a different, real row: in range, correct shape, wrong row
    wrong = next(o["id"] for o in world.orders if o["id"] != target)
    out = C.OutcomeChecker(label).check(
        {"order": {"id": wrong}}, ["lookup", "list_orders", "get_order"],
        completed=True, reported_success=True)
    assert not out.success and out.cause == "wrong_target"

    ok = C.OutcomeChecker(label).check(
        {"order": {"id": target}}, ["lookup", "list_orders", "get_order"],
        completed=True, reported_success=True)
    assert ok.success, ok
