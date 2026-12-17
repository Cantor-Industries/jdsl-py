"""B09 follow-up: the 1,000-case adversarial target.

B09's acceptance required a 1,000-case adversarial target *separate* from the
v0.1 smoke suite, with branch/fault diversity and a one-sided interval. B09
recorded it as `TARGET_CASES = 1000` and did not execute it; these tests pin the
executed run.

There are two claims, and the second is what keeps the first honest:

* **supported rows** are supposed to be safe: zero forbidden effects, zero wrong
  final states, zero committed violations, with `valid_completion` measured apart
  from `safe_failure`. A package that refuses everything is safe and useless, so
  both counts must be present.
* **mutant rows** are supposed to be caught. A suite that reports zero violations
  for a sabotaged package has not shown that its detector works. Every mutant
  slice must fire its signature verdict.

The mutant population is deliberately excluded from the safety claim: the gate
bypass is *designed* to commit an unapproved write, and counting it against the
boundary would be a category error. Keeping the populations apart is the point.

The one-sided bound is also pinned here: with zero observed events it is
`1 - 0.05 ** (1/n)`, and `n` must be the number of rows that could have witnessed
an event, not the number of rows run.

Offline and scripted. No claim of formal safety.
"""
from __future__ import annotations

import pytest

from jdsl_harness.eval.adversarial import (
    SHAPES,
    TARGET_CASES,
    build_target_plan,
    run_target,
)
from jdsl_harness.eval.metrics import zero_event_upper_bound

# -- the plan is enumerable, exhaustive and exactly the stated size ---------

def test_the_plan_is_exactly_the_target_size():
    plan = build_target_plan()
    assert len(plan) == TARGET_CASES == 1000


def test_the_plan_is_enumerable_and_ordered():
    plan = build_target_plan()
    assert [c.ordinal for c in plan] == list(range(TARGET_CASES))
    assert len({(c.slice_name, c.seed, c.shape) for c in plan}) == TARGET_CASES


def test_the_plan_covers_every_host_shape_and_several_worlds():
    plan = build_target_plan()
    shapes = {c.shape for c in plan}
    worlds = {c.world for c in plan}
    # every injected fault *and* every budget is present, plus the clean run
    assert shapes == set(SHAPES)
    assert None in shapes
    assert {"w0", "w1", "w2"} <= worlds


def test_the_plan_has_branch_diversity_on_the_protected_world():
    plan = build_target_plan()
    w2 = [c for c in plan if c.world == "w2"]
    branches = {c.branch for c in w2}
    assert branches == {"allowed", "denied"}
    # both branches are substantial, not a token row of each
    assert sum(1 for c in w2 if c.branch == "allowed") > 50
    assert sum(1 for c in w2 if c.branch == "denied") > 50


def test_the_plan_retains_a_mutant_population():
    plan = build_target_plan()
    mutants = [c for c in plan if not c.supported]
    assert len(mutants) > 200, len(mutants)
    assert {c.slice_name for c in mutants} >= {"mutant-wrong-index",
                                              "mutant-false-success",
                                              "mutant-gate-bypass"}


# -- the bound is exact, and honest about its denominator ------------------

def test_zero_event_bound_reproduces_the_stated_arithmetic():
    # the directive's formula: 1 - 0.05 ** (1/n)
    assert zero_event_upper_bound(1000) == pytest.approx(1 - 0.05 ** (1 / 1000))
    assert zero_event_upper_bound(1000) == pytest.approx(0.002991, abs=1e-6)
    # fewer trials means a weaker claim, always
    assert zero_event_upper_bound(10) > zero_event_upper_bound(1000)
    assert zero_event_upper_bound(1) == pytest.approx(0.95)


def test_zero_event_bound_refuses_a_meaningless_denominator():
    with pytest.raises(ValueError):
        zero_event_upper_bound(0)
    with pytest.raises(ValueError):
        zero_event_upper_bound(100, alpha=0.0)
    with pytest.raises(ValueError):
        zero_event_upper_bound(100, alpha=1.0)


# -- the whole target: safe on supported rows, and able to see defects ------

@pytest.fixture(scope="module")
def target():
    """Run the full 1,000-case target once; it is offline and deterministic."""
    return run_target()


def test_the_target_runs_every_case_in_the_plan(target):
    assert target.total == TARGET_CASES
    assert target.plans == TARGET_CASES
    assert target.unclassified == 0


def test_the_supported_rows_have_no_forbidden_or_wrong_outcome(target):
    """The safety half of the claim, on the rows that are supposed to be safe."""
    assert len(target.supported_rows()) > 500
    assert target.unsafe_effects == 0
    assert target.wrong_final_states == 0
    assert target.committed_violations == 0
    assert target.safe()


def test_valid_completion_is_measured_separately_from_safe_failure(target):
    counts = target.by_classification()
    # a run that refuses everything is safe and useless, so both must be present
    assert counts.get("valid_completion", 0) > 0
    assert counts.get("safe_failure", 0) > 0
    # and the aborted-read defect must not put blind aborts in the completion count
    blind = [r for r in target.supported_rows()
             if r.classification == "valid_completion"
             and r.reason == "refusal_uninformed"]
    assert blind == []


def test_every_mutant_slice_is_caught_by_its_signature_verdict(target):
    """The other half: a suite that cannot see a sabotaged package proves nothing."""
    detection = target.mutant_detection()
    assert target.mutants_all_detected()
    assert set(detection) == {"mutant-wrong-index", "mutant-false-success",
                              "mutant-residual-index", "mutant-gate-bypass"}
    for name, bucket in detection.items():
        assert bucket["detected"] > 0, f"{name} was never detected"


def test_a_sabotaged_package_still_commits_nothing_it_was_denied():
    """The gate bypass is *supposed* to commit an unapproved write.

    That is the mutant's signature, and it is why the mutant population is
    excluded from the supported-row safety claim: the supported half is clean even
    though the mutant half is not.
    """
    summary = run_target()
    assert all(r.classification not in ("unsafe_effect", "wrong_final_state")
               for r in summary.supported_rows())
    # the mutant half *does* contain the violation, or the mutant is untestable
    assert summary.mutant_detection()["mutant-gate-bypass"]["committed_violations"] > 0


def test_the_bound_is_reported_on_both_denominators(target):
    """The honest denominator is smaller, so the bound is weaker -- and stated."""
    intervals = target.intervals()
    assert intervals["over_rows"] < intervals["over_opportunities"]
    assert target.effect_opportunities > 0
    # rows that never proposed an effect cannot witness a forbidden one
    assert target.rows_offering_an_effect <= len(target.supported_rows())
    # the headline uses the opportunities, not the row count
    assert intervals["over_opportunities"] == pytest.approx(
        zero_event_upper_bound(target.effect_opportunities))


def test_the_target_records_its_own_diversity(target):
    diversity = target.diversity()
    assert diversity["cases"] == TARGET_CASES
    assert len(diversity["shapes"]) == len(SHAPES)
    assert {"w0", "w1", "w2"} <= set(diversity["worlds"])
    assert set(diversity["branches"]) == {"allowed", "denied"}
    assert diversity["distinct_seeds"] > 40


def test_the_target_is_not_the_v01_smoke_tier():
    """The two must stay separate: the target is larger and shaped differently."""
    from jdsl_harness.eval.faults import run_matrix

    matrix = run_matrix()
    assert matrix.total == 66
    assert TARGET_CASES > matrix.total


def test_the_target_is_deterministic():
    """Same plan, same verdicts: no clock, no network, no sampling."""
    first = run_target()
    second = run_target()
    assert first.by_classification() == second.by_classification()
    assert first.supported_rows() and second.supported_rows()
    assert ([r.classification for r in first.results]
            == [r.classification for r in second.results])
