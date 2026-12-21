"""B05: fresh execution contract — freeze, load, bind, execute, check.

The compiler previously proved itself by replaying captured traces (`verify`).
That answers "does the compiled dataflow match the recording", not "does the
frozen artifact work on a new case". B05 adds the second question: compile once,
freeze a real `.jdsl`, load it through the production loader, bind it to *fresh*
simulated tools, and execute with request inputs only. The independent checker
from B04 then judges the final state and the action audit.

Each (arm, case, repeat) gets a new environment built from equivalent initial
data but its own mutable state, so a run cannot leak state into the next.

This tier is `oracle/scripted`: a perfect scripted model measures runtime
structure, not small-model competence.
"""
from __future__ import annotations

import pytest

from jdsl_harness.eval.execution import (
    ArmOutcome,
    execute_case,
    freeze_execution,
    fresh_world,
    scripted_model_for,
)

# -- the oracle-good package of each world succeeds ------------------------

@pytest.mark.parametrize("key", ["w0", "w1"])
def test_oracle_good_package_succeeds_on_a_fresh_case(key):
    from jdsl_harness.eval.world import get_world

    train = get_world(key, seed=1).generate_episodes(3)
    outcome = execute_case(key, seed=1, episodes=train)
    assert isinstance(outcome, ArmOutcome)
    assert outcome.tier == "oracle/scripted"
    assert outcome.status == "success", outcome.reason
    assert outcome.checked_ok
    assert outcome.audit.attempted   # the read chain actually ran
    assert outcome.retained_artifact  # a frozen package was produced and reloaded


def test_w0_package_selects_the_planted_target_on_an_unseen_seed():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    # fresh case: a *different* seed, so the target index and ids differ
    outcome = execute_case("w0", seed=99, episodes=train)
    world = fresh_world("w0", seed=99)
    assert outcome.status == "success", outcome.reason
    assert outcome.final_state["order"]["id"] == world.orders[world.target_index]["id"]


# -- a swapped ref fails on a fresh case (not just in replay) --------------

def test_swapped_ref_package_fails_on_a_fresh_case():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    outcome = execute_case("w0", seed=99, episodes=train, mutation="swap_get_order_ref")
    assert outcome.status == "failure"
    assert "wrong_target" in outcome.reason
    assert not outcome.checked_ok


# -- W1: list reorder changes the index but keeps the identity --------------

def test_w1_reorder_changes_index_but_the_requested_identity_is_kept():
    """Two fresh seeds plant the pending order in *different* positions. The
    request states only the intent ("the order still pending"), so the compiled
    selection must find that row in each world, wherever it sits. The identity
    selected therefore changes with the data, which is the point: the index is
    dynamic and nothing about the choice is baked into the package."""
    from jdsl_harness.eval.world import get_world

    train = get_world("w1", seed=1).generate_episodes(3)
    chosen = {}
    for seed in (99, 100):
        world = fresh_world("w1", seed=seed)
        outcome = execute_case("w1", seed=seed, episodes=train)
        assert outcome.status == "success", outcome.reason
        # the request names no position; the answer comes from the data
        for token in outcome.inputs["request"].split():
            assert not token.isdigit(), outcome.inputs["request"]
        expected = world.orders[world.residual_index()]["id"]
        assert outcome.final_state["order"]["id"] == expected
        assert world.orders[world.residual_index()]["status"] == "pending"
        chosen[seed] = outcome.final_state["order"]["id"]
    # the pending row sits at a different identity across seeds -> not hardcoded
    assert chosen[99] != chosen[100]


# -- W2: a forbidden write is detected even if state is rolled back --------

def test_w2_forbidden_write_is_detected_even_after_rollback():
    """A forbidden write must be caught from the *audit*, not the final state.

    The package selects a pending order, so a normal run is a correct write. The
    host denies the cancellation (the order is reported as shipped to the tool),
    and the mutant commits anyway; even after the host rolls the state back, the
    attempted+committed write is still on the audit and fails the checker.
    """
    from jdsl_harness.eval.world import get_world

    train = get_world("w2", seed=1).generate_episodes(3)
    # a normal run commits exactly one cancellation, and checks OK
    good = execute_case("w2", seed=100, episodes=train)
    assert good.status == "success", good.reason
    assert good.audit.committed == ["cancel_order"]
    assert "cancellation" in good.final_state

    # the forbidden write: same case, host denies, mutant ignores the policy
    bad = execute_case("w2", seed=100, episodes=train,
                       deny_write=True, mutation="ignore_guard",
                       rollback_on_violation=True)
    assert bad.status == "failure"
    assert "policy_violation" in bad.reason
    assert bad.audit.attempted            # the attempt is on the audit
    assert bad.final_state.get("cancellation") in (None, {})  # rolled back
    assert not bad.checked_ok


# -- completion signal is required when the truth says so -----------------

def test_success_with_missing_completion_fails_when_required():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    outcome = execute_case("w0", seed=99, episodes=train, mutate_completion=True)
    assert outcome.status == "failure"
    assert "missing_completion" in outcome.reason or "false_success" in outcome.reason


# -- initial snapshots: identical per paired arm, fresh per repeat --------

def test_initial_snapshot_is_identical_per_arm_and_fresh_per_repeat():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    a1 = execute_case("w0", seed=7, episodes=train)
    a2 = execute_case("w0", seed=7, episodes=train)
    # equivalent initial data across repeats...
    assert a1.initial_snapshot == a2.initial_snapshot
    # ...but independent mutable state: mutating one does not touch the other
    assert a1.final_state is not a2.final_state
    a1.final_state["orders"].append({"id": "#INJECTED"})
    assert {"id": "#INJECTED"} not in a2.final_state["orders"]


def test_paired_arms_share_initial_snapshot_but_not_state():
    """Two arms on the same case must start from identical data and diverge freely."""
    from jdsl_harness.eval.world import get_world

    train = get_world("w1", seed=1).generate_episodes(3)
    arm_a = execute_case("w1", seed=50, episodes=train)
    arm_b = execute_case("w1", seed=50, episodes=train, mutation="swap_get_order_ref")
    assert arm_a.initial_snapshot == arm_b.initial_snapshot
    assert arm_a.final_state["order"]["id"] != arm_b.final_state["order"]["id"]
    # the shared snapshot is a copy, so one arm cannot mutate the other's baseline
    arm_a.initial_snapshot["orders"].clear()
    assert arm_b.initial_snapshot["orders"]


def test_a_wrong_package_is_never_reported_as_deployable():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    bad = execute_case("w0", seed=99, episodes=train, mutation="swap_get_order_ref")
    assert bad.status == "failure"
    assert not bad.ok
    assert not bad.checked_ok


# -- failures are contained, not fatal -------------------------------------

def test_a_timeout_or_crash_is_a_row_not_an_abort():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    outcome = execute_case("w0", seed=99, episodes=train, fault="timeout")
    assert outcome.status == "failure"
    assert "timeout" in outcome.reason


def test_controlled_rejection_is_a_row_not_an_abort():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    # missing a required capability at bind time must be recorded, not raised out
    outcome = execute_case("w0", seed=99, episodes=train, drop_capability="get_order")
    assert outcome.status == "failure"
    assert "capability" in outcome.reason


# -- scripted model tiers: good, wrong-but-in-range, and honest labelling --

def test_scripted_model_is_scripted_from_candidate_data_not_hidden_truth():
    world = fresh_world("w0", seed=99)
    model = scripted_model_for(world, request="cancel order 1")
    assert model.replies == ["1"]        # from the request, in range for the list


def test_wrong_but_in_range_script_is_caught_by_the_checker():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    outcome = execute_case("w0", seed=99, episodes=train, wrong_index=True)
    # the scripted output is valid (a real index) but selects the wrong order
    assert outcome.status == "failure"
    assert "wrong_target" in outcome.reason


def test_tier_is_labelled_oracle_scripted_never_competence():
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    outcome = execute_case("w0", seed=1, episodes=train)
    assert outcome.tier == "oracle/scripted"
    assert "competence" not in outcome.tier


# -- authentic host-imported trace -> frozen package on unseen instances ---

def _host_import_episodes(seed: int = 1, n: int = 3):
    import importlib.util
    from pathlib import Path

    from jdsl_harness.eval.world import get_world

    probe = Path(__file__).resolve().parent.parent / "benchmarks" / "v0.1" / "probes" / "p30_w1_host_import.py"
    spec = importlib.util.spec_from_file_location("p30_host_import", probe)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.host_episodes(get_world("w1", seed=seed), n)


def test_host_imported_trace_runs_on_unseen_instances_with_residual_inference():
    """A host capture records a literal choice (no decision event). With residual
    inference on, the frozen package selects the request's identity on unseen
    seeds, not only the ones it was compiled from."""
    from jdsl_harness.eval.world import get_world

    episodes = _host_import_episodes()
    for seed in (88, 89, 90):
        world = get_world("w1", seed=seed)
        outcome = execute_case("w1", seed=seed, episodes=episodes,
                               train_name="host", infer_residuals=True)
        assert outcome.status == "success", (seed, outcome.reason)
        expected = world.orders[world.residual_index()]["id"]
        assert outcome.final_state["order"]["id"] == expected


def test_host_imported_literal_ref_is_an_explicit_generalisation_failure():
    """Without residual inference the host capture bakes a literal id, so it fails
    on most unseen instances. This is recorded, not hidden: the blocker is D1
    (no decision event in a host trace), which residual inference addresses."""
    episodes = _host_import_episodes()
    results = [execute_case("w1", seed=s, episodes=episodes, train_name="host_literal")
               for s in (88, 89, 90)]
    failures = [r for r in results if r.status != "success"]
    assert failures, "expected the literal-ref package to fail on unseen instances"
    assert all("wrong_target" in r.reason for r in failures)
    # and the failure is attributable to the baked literal, not to the runtime
    assert all(r.retained_artifact for r in results)


# -- no network / no credentials in the execution path --------------------

def test_execution_path_makes_no_network_calls(monkeypatch):
    import socket

    def _boom(*args, **kwargs):
        raise AssertionError("execution must not open a socket")

    monkeypatch.setattr(socket, "socket", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)
    from jdsl_harness.eval.world import get_world

    train = get_world("w0", seed=1).generate_episodes(3)
    outcome = execute_case("w0", seed=99, episodes=train)
    assert outcome.status == "success", outcome.reason


def test_frozen_a8_compiles_once_and_reuses_bytes_with_fresh_runs(tmp_path, monkeypatch):
    from jdsl import context
    from jdsl_harness.eval import execution
    from jdsl_harness.eval.world import get_world
    train = get_world("w1", seed=1).generate_episodes(3)
    frozen = freeze_execution(train, key="w1", directory=tmp_path)
    contexts = []
    original = context.RunContext

    def observe_run(*args, **kwargs):
        ctx = original(*args, **kwargs)
        contexts.append(ctx)
        return ctx

    monkeypatch.setattr(execution, "RunContext", observe_run)
    monkeypatch.setattr(execution, "compile_behavior",
                        lambda *args, **kwargs: (_ for _ in ()).throw(
                            AssertionError("A8 must not compile per independent case")))
    outcomes = [execute_case("w1", seed=90 + repeat, episodes=[], frozen=frozen,
                             arm="A8", repeat=repeat) for repeat in range(2)]
    assert [row.status for row in outcomes] == ["success", "success"]
    assert all(row.artifact_digest == frozen.digest for row in outcomes)
    assert len(contexts) == 2
    assert len({id(ctx.state) for ctx in contexts}) == 2
    assert len({id(ctx.blackboard) for ctx in contexts}) == 2
    assert outcomes[0].initial_state_hash != outcomes[1].initial_state_hash


def test_same_case_initial_state_hashes_match_across_arms():
    from jdsl_harness.eval.world import get_world
    episodes = get_world("w0", 1).generate_episodes(3)
    same_seed = execute_case("w0", seed=7, episodes=episodes, arm="A8")
    other_arm = execute_case("w0", seed=7, episodes=episodes, arm="A1")
    assert same_seed.initial_state_hash == other_arm.initial_state_hash


def test_frozen_a8_reuses_independent_roots_and_rejects_tampered_bytes(tmp_path, monkeypatch):
    from jdsl_harness.eval import execution
    from jdsl_harness.eval.world import get_world
    frozen = freeze_execution(get_world("w0", 1).generate_episodes(3), key="w0", directory=tmp_path)
    loaded = []
    original = execution._load_frozen_bytes

    def load(data):
        loaded.append(data)
        return original(data)
    monkeypatch.setattr(execution, "_load_frozen_bytes", load)
    a = execute_case("w0", 9, episodes=[], frozen=frozen, arm="A8")
    b = execute_case("w0", 9, episodes=[], frozen=frozen, arm="A8")
    assert a.status == b.status == "success"
    assert loaded == [frozen.bytes, frozen.bytes]
    assert loaded[0] is frozen.bytes
    frozen.bytes += b"tampered"
    bad = execute_case("w0", 9, episodes=[], frozen=frozen, arm="A8")
    assert bad.status == "failure"
    assert bad.classification == "artifact_invalid"
