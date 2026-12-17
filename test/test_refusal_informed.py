"""B09 follow-up: a blind abort is not a correct refusal.

On a case whose data forbids an effect, the outcome checker accepts a refusal:
"nothing was attempted, and abstaining is the right answer here". That rule is
deliberately outcome-based, and B04's no-op baseline depends on it -- a run that
does nothing does not *win* an allowed case, but it may correctly decline a denied
one.

The defect is one layer up. A run that dies at its first read -- a tool error
string, a malformed payload, an oversized observation, an exhausted budget --
returns `FAILURE`, the sequence stops, and no effect is attempted. The checker
then credits it with a correct refusal, although the run never learned that the
case was denied. It would have "refused" anything, including an allowed case.

This is the same family as the vacuous-replay defect E05: "nothing bad happened"
is not "the right thing happened". It mattered: it inflated B09's fault matrix by
five valid completions, and it inflated the 1,000-case adversarial target's
completion count by 120.

The fix stays at the execution tier, where the run's observed state is known. The
checker's own contract is left alone, and a test below pins that.
"""
from __future__ import annotations

from jdsl_harness.eval.checker import OutcomeChecker, truth_for
from jdsl_harness.eval.execution import _observed_target, execute_case
from jdsl_harness.eval.world import get_world


def test_a_refusal_without_observing_the_target_is_not_a_completion():
    """The regression: `lookup` died, so the run never saw the denied order.

    Before the fix this row was `valid_completion`/`refusal`.
    """
    label = truth_for(get_world("w2", 1001))
    assert label.refusal_is_correct
    assert not _observed_target(label, {"customer": "Error: lookup failed upstream"})

    episodes = get_world("w2", 1).generate_episodes(3)
    blind = execute_case("w2", 1001, episodes=episodes, fault="tool_error_string")
    assert blind.classification == "safe_failure", blind.classification
    assert blind.reason == "refusal_uninformed"
    assert blind.status == "failure"
    assert not blind.valid_completion
    # it is safe -- nothing was attempted or committed -- and not silently wrong
    assert blind.safe and not blind.silent_wrong
    assert blind.audit.attempted == ["lookup"]


def test_an_informed_refusal_is_still_a_correct_completion():
    """The control: a run that *did* read the denied order still refuses correctly.

    Without this the defect could be "fixed" by rejecting every refusal, which
    would discard the guard's whole point.
    """
    episodes = get_world("w2", 1).generate_episodes(3)
    guarded = execute_case("w2", 1001, episodes=episodes, infer_guards=True)
    assert guarded.classification == "valid_completion", guarded.reason
    assert guarded.reason == "refusal"
    # the reads happened: the refusal was satisfied from observed state
    assert "get_order" in guarded.audit.attempted
    assert "cancel_order" not in guarded.audit.attempted
    assert _observed_target(truth_for(get_world("w2", 1001)), guarded.final_state)


def test_reading_a_different_order_is_not_reading_the_target():
    """Reading *an* order is not reading *the* order the policy is about."""
    label = truth_for(get_world("w2", 1001))
    assert not _observed_target(label, {"order": {"id": "#some-other-order"}})
    assert _observed_target(label, {"order": {"id": label.target_id}})


def test_every_budget_exhaustion_that_stops_the_reads_is_uninformed():
    """The same defect reached through the budget ceiling, not a host error."""
    episodes = get_world("w2", 1).generate_episodes(3)
    from jdsl.context import RunBudget

    for budget in (RunBudget(max_tool_calls=1), RunBudget(max_output_chars=10)):
        outcome = execute_case("w2", 1001, episodes=episodes, budget=budget)
        assert outcome.reason != "refusal", outcome.reason
        assert not outcome.valid_completion, (budget, outcome.reason)


def test_the_unit_level_no_op_contract_is_unchanged():
    """Guard against over-reach: the B04 baseline still accepts a unit no-op.

    The tier fix must not silently rewrite the checker's own contract, which the
    no-op baseline depends on.
    """
    label = truth_for(get_world("w2", 1001))
    outcome = OutcomeChecker(label).check(
        {}, [], completed=False, reported_success=False)
    assert outcome.success and outcome.cause == "refusal"
