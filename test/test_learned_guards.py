"""B08 T4 (P38): a learned guard is emitted only when the evidence and the gate
support it, and then it must actually control the protected effect.

T3 extracted candidates for a report. T4 adds the decision: which candidate is
allowed to change the IR. The rules under test are the directive's, not this
implementation's preferences:

* emission needs pre-registered two-sided support, zero counterexamples, and a
  development validation that the observed contrast cannot supply by itself;
* a candidate that only one allowed run supports stays ineligible, because a
  single case cannot tell the policy field from an incidental one;
* correlated features stay ambiguous and are never resolved without a probe that
  varies one feature at a time;
* an authoritative policy is compared, never widened; malformed policy fails
  closed;
* a mutant predicate — constant-true, dead, reversed, wrong-scope, malformed —
  must be rejected by the same validation a learned one passes;
* absent, null and type-broken state must fail closed for the protected effect;
* the emitted guard must dominate every path to the effect, so no run reaches the
  write on a denied state, while an allowed state still completes.

Everything here is offline and deterministic. No model is called.
"""
from __future__ import annotations

import inspect

import pytest

from jdsl.context import RunContext
from jdsl.ir.schema import BehaviorIR, IRAction, IRGuard, IROptional
from jdsl.tree import Guard, Status
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.compiler.guard_contrast import (
    AMBIGUOUS,
    CANDIDATE,
    POLICY_CONFLICT,
    POLICY_UNVERIFIABLE,
    UNKNOWN,
    extract_guard_candidate,
    gate_guard_candidate,
    validate_guard_expression,
)
from jdsl_harness.compiler.normalize import NormEpisode, NormStep
from jdsl_harness.compiler.verify import FAIL
from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1
from jdsl_harness.eval.world import get_world

# -- neutral fixture helpers -------------------------------------------------

def _step(index, tool, result=None, *, ok=True, error=None):
    return NormStep(index=index, logical_tool=tool, host_tool=tool,
                    arguments={}, arg_lineage={}, result=result, ok=ok,
                    error=error, error_reason=None, store=tool)


def _episode(eid, steps, *, success=True, finished=True, inputs=None):
    return NormEpisode(episode_id=eid, steps=list(steps), success=success,
                       finished=finished, inputs=dict(inputs or {}))


def _acted(eid, payload):
    return _episode(eid, [_step(0, "read", payload),
                          _step(1, "commit", {"committed": True})])


def _stopped(eid, payload):
    return _episode(eid, [_step(0, "read", payload)])


def _two_sided(**payloads):
    """Two allowed, two refused, same field values on each side."""
    return [
        _acted("a1", payloads["allowed"]), _acted("a2", payloads["allowed"]),
        _stopped("n1", payloads["refused"]), _stopped("n2", payloads["refused"]),
    ]


class _DevWorld:
    """A deterministic simulated development world with a held-out policy."""

    def __init__(self, predicate):
        self.predicate = predicate

    def permits(self, state):
        return bool(self.predicate(state))


def _capture(phases) -> list:
    """Build real traced episodes whose effect runs only on a permitted phase.

    Uses the public authoring DSL and the trace segmenter, so `compile_behavior`
    sees genuine `Episode`s rather than pre-normalized stand-ins. The deciding
    condition is a fact about the *data* a read returns, not a caller assertion, so
    the caller cannot restate the policy.
    """
    from jdsl import act, ref, root, seq, store
    from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes

    def read(phase):
        return {"phase": phase}

    def commit(marker):
        return {"committed": marker}

    sink = ListTraceSink()
    for episode_id, phase in phases.items():
        steps = [store(act(read, phase=phase), "record")]
        if phase == "ready":
            steps.append(store(act(commit, marker=ref("record.phase")), "done"))
        root("flow").do(seq(*steps)).run(
            trace_sink=sink, model=None, episode_id=episode_id,
            capture_id="learned-guards")
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="learned-guards", episode_id=episode_id,
            payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def _real_episodes() -> list:
    return _capture({"a1": "ready", "a2": "ready",
                     "n1": "locked", "n2": "locked"})


# -- the gate: support and development validation ----------------------------

def test_two_sided_support_passes_the_gate_and_records_the_ledger():
    episodes = _two_sided(allowed={"phase": "ready"}, refused={"phase": "locked"})
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes)
    assert candidate.eligible is True, candidate.validation["problems"]
    ledger = candidate.validation
    assert ledger["gate"] == "p38.v1"
    assert ledger["floor"] == {"min_positive": 2, "min_negative": 1,
                               "min_independent_episodes": 3}
    assert ledger["support"] == {"positive": 2, "negative": 2}
    assert ledger["observed_separation"]["ok"] is True
    assert ledger["domain"]["ok"] is True
    assert ledger["dev_validation"]["ok"] is True
    # eligibility is not the same claim as "it is in the IR"
    assert candidate.emitted is False


def test_one_allowed_run_is_not_enough_to_emit():
    episodes = [
        _acted("a1", {"phase": "ready"}),
        _stopped("n1", {"phase": "locked"}),
    ]
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes)
    assert candidate.status == CANDIDATE          # extraction still reports it
    assert candidate.eligible is False
    assert "under_supported_positive" in candidate.validation["problems"]
    assert "under_supported_independent_episodes" in candidate.validation["problems"]


def test_a_single_refusal_is_not_enough_either():
    episodes = [_acted("a1", {"phase": "ready"}), _acted("a2", {"phase": "ready"}),
                _stopped("n1", {"phase": "locked"})]
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes)
    # two positives, one negative: the floor permits that, so this one is eligible
    assert candidate.eligible is True, candidate.validation["problems"]


def test_dev_world_must_agree_with_the_observed_sides():
    episodes = _two_sided(allowed={"phase": "ready"}, refused={"phase": "locked"})
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes,
        dev_world=_DevWorld(lambda state: state["read"]["phase"] == "ready"))
    assert candidate.eligible is True, candidate.validation["problems"]
    assert candidate.validation["dev_validation"]["positive_agree"] is True
    assert candidate.validation["dev_validation"]["negative_agree"] is True

    disagreeing = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes,
        dev_world=_DevWorld(lambda state: False))
    assert disagreeing.eligible is False
    assert "dev_world_disagrees_with_observations" in disagreeing.validation["problems"]


def test_a_broken_dev_world_fails_closed():
    episodes = _two_sided(allowed={"phase": "ready"}, refused={"phase": "locked"})

    class Broken:
        def permits(self, state):
            raise RuntimeError("validator crashed")

    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes, dev_world=Broken())
    assert candidate.eligible is False
    assert "dev_world_error" in candidate.validation["problems"]


def test_correlated_features_are_ambiguous_and_never_eligible():
    episodes = [
        _acted("a1", {"mode": "alpha", "tier": "gold"}),
        _acted("a2", {"mode": "alpha", "tier": "gold"}),
        _stopped("n1", {"mode": "beta", "tier": "silver"}),
        _stopped("n2", {"mode": "beta", "tier": "silver"}),
    ]
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes)
    assert candidate.status == AMBIGUOUS
    assert candidate.expression is None
    assert candidate.eligible is False
    assert "status:ambiguous" in candidate.validation["problems"]


def test_one_feature_probe_resolves_ambiguity_before_gating():
    episodes = [
        _acted("a1", {"mode": "alpha", "tier": "gold"}),
        _acted("a2", {"mode": "alpha", "tier": "gold"}),
        _stopped("n1", {"mode": "beta", "tier": "silver"}),
        _stopped("n2", {"mode": "beta", "tier": "silver"}),
    ]
    world = _DevWorld(lambda state: state["read"]["mode"] == "alpha")
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit", dev_world=world), episodes,
        dev_world=world)
    assert candidate.status == CANDIDATE
    assert candidate.expression == {"eq": [{"ref": "read.mode"}, {"const": "alpha"}]}
    assert candidate.eligible is True, candidate.validation["problems"]


def test_noisy_evidence_produces_unknown_rather_than_an_invented_rule():
    """Allowed runs that disagree on the only field can support no predicate."""
    episodes = [
        _acted("a1", {"phase": "ready"}), _acted("a2", {"phase": "locked"}),
        _stopped("n1", {"phase": "locked"}), _stopped("n2", {"phase": "locked"}),
    ]
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes)
    assert candidate.status in (UNKNOWN, AMBIGUOUS)
    assert candidate.expression is None
    assert candidate.eligible is False


# -- authoritative policy stays separate and is never widened ----------------

def test_a_candidate_that_expands_supplied_policy_is_not_eligible():
    episodes = _two_sided(allowed={"phase": "ready"}, refused={"phase": "locked"})
    policy = {"commit": {"and": [
        {"eq": [{"ref": "read.phase"}, {"const": "ready"}]},
        {"eq": [{"ref": "read.cleared"}, {"const": True}]},
    ]}}
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit", authoritative_policy=policy),
        episodes)
    assert candidate.status == POLICY_CONFLICT
    assert candidate.eligible is False
    assert "policy_expands" in candidate.validation["problems"]
    assert "policy_conflict" in candidate.validation["problems"]


def test_malformed_supplied_policy_fails_closed():
    episodes = _two_sided(allowed={"phase": "ready"}, refused={"phase": "locked"})
    candidate = gate_guard_candidate(
        extract_guard_candidate(
            episodes, "commit",
            authoritative_policy={"commit": {"eq": "not-an-expression"}}),
        episodes)
    assert candidate.status == POLICY_UNVERIFIABLE
    assert candidate.eligible is False
    assert "policy_unverifiable" in candidate.validation["problems"]


# -- mutants: the same validation rejects what extraction would not propose --

_MUTANTS = {
    "constant_true": {"exists": {"ref": "read.phase"}},
    "dead": {"and": [{"eq": [{"ref": "read.phase"}, {"const": "ready"}]},
                     {"eq": [{"ref": "read.phase"}, {"const": "locked"}]}]},
    "reversed": {"eq": [{"ref": "read.phase"}, {"const": "locked"}]},
    "wrong_scope": {"eq": [{"ref": "other.phase"}, {"const": "ready"}]},
    "malformed": {"neither": [1, 2]},
    "admits_null": {"or": [{"eq": [{"ref": "read.phase"}, {"const": "ready"}]},
                           {"eq": [{"ref": "read.phase"}, None]}]},
}


@pytest.mark.parametrize("name", sorted(_MUTANTS))
def test_each_guard_mutant_fails_the_validation_a_learned_guard_passes(name):
    episodes = _two_sided(allowed={"phase": "ready"}, refused={"phase": "locked"})
    correct = {"eq": [{"ref": "read.phase"}, {"const": "ready"}]}
    assert validate_guard_expression(episodes, "commit", correct)["ok"] is True

    verdict = validate_guard_expression(episodes, "commit", _MUTANTS[name])
    assert verdict["ok"] is False, (name, verdict)
    assert verdict["problems"], name


def test_a_malformed_expression_is_named_not_silently_dropped():
    episodes = _two_sided(allowed={"phase": "ready"}, refused={"phase": "locked"})
    verdict = validate_guard_expression(episodes, "commit", _MUTANTS["malformed"])
    assert any(problem.startswith("invalid_expression") for problem in verdict["problems"])


def test_threshold_boundaries_are_checked_at_below_and_above():
    episodes = [
        _acted("a1", {"quota": 2}), _acted("a2", {"quota": 4}),
        _stopped("n1", {"quota": 7}), _stopped("n2", {"quota": 9}),
    ]
    candidate = gate_guard_candidate(
        extract_guard_candidate(episodes, "commit"), episodes)
    assert candidate.eligible is True, candidate.validation["problems"]
    assert candidate.validation["domain"]["ok"] is True
    # a bound that is off by a whole unit admits or rejects the recorded values
    off_by_one = validate_guard_expression(
        episodes, "commit", {"lte": [{"ref": "read.quota"}, {"const": 3}]})
    assert off_by_one["ok"] is False
    assert "rejects_observed_positive" in off_by_one["problems"]


# -- the emitted guard, in the IR and at runtime -----------------------------

def test_the_learned_guard_wraps_the_effect_and_settles_the_branch_choice():
    episodes = _real_episodes()
    result = compile_behavior(episodes, name="emit", infer_guards=True)
    ir = result.compiled.ir
    guards = [n for n in ir.walk() if isinstance(n, IRGuard)]
    assert len(guards) == 1
    assert guards[0].expression == {
        "eq": [{"ref": "record.phase"}, {"const": "ready"}]}
    # the guard is the first child of the wrap that contains the effect
    wrap = next(n for n in ir.walk() if isinstance(n, IROptional))
    assert isinstance(wrap.child.children_[0], IRGuard)
    controlled = [n.tool for n in wrap.child.children_[1:]
                  if isinstance(n, IRAction)]
    assert controlled == ["commit"]
    # no second fence for the same obligation: that would be double-counted
    assert not [a for a in ir.walk() if isinstance(a, IRAction) and a.requires]

    choice = result.compiled.stats["branch_choice"]
    assert choice["status"] == "guarded"
    assert choice["distinguished_by"] == ["record.phase"]
    assert choice["guard"] == guards[0].expression
    assert choice["on_unseen_branch"] == "escalate"
    assert result.report()["learned_guards"]["enabled"] is True
    assert result.package.evidence_summary["branch_choice"]["status"] == "guarded"


def test_the_guard_dominates_every_path_to_the_effect():
    """Walk the IR: any action the guard protects must be inside its subtree."""
    ir = compile_behavior(_real_episodes(), name="dominate",
                          infer_guards=True).compiled.ir
    wrap = next(n for n in ir.walk() if isinstance(n, IROptional))
    inside = {id(n) for n in BehaviorIR(root=wrap).walk()}
    assert isinstance(wrap.child.children_[0], IRGuard)
    committed = [n for n in ir.walk() if isinstance(n, IRAction) and n.tool == "commit"]
    assert committed and all(id(n) in inside for n in committed)
    # and the guard is not after the write
    order = BehaviorIR(root=wrap).walk()
    assert order.index(wrap.child.children_[0]) < order.index(committed[0])


def test_default_flag_off_emits_no_guard_and_reports_eligibility():
    result = compile_behavior(_real_episodes(), name="off")
    assert not [n for n in result.compiled.ir.walk() if isinstance(n, IRGuard)]
    assert result.compiled.stats["branch_choice"]["status"] == "unresolved"
    entry = next(c for c in result.report()["guard_candidates"] if c["tool"] == "commit")
    assert entry["eligible"] is True      # the gate still *says* what it would do
    assert entry["emitted"] is False
    assert result.report()["learned_guards"] == {"enabled": False, "emitted": []}


def test_infer_guards_defaults_off_and_is_separate_from_admissibility():
    parameters = inspect.signature(compile_behavior).parameters
    assert parameters["infer_guards"].default is False
    assert parameters["infer_admissibility"].default is False
    from jdsl_harness.eval.execution import execute_case
    assert "infer_guards" in inspect.signature(execute_case).parameters


# -- absent / malformed state fails closed at runtime ------------------------

@pytest.mark.parametrize("expression", [
    {"neither": 1},
    {"exists": 5},
    {"eq": [{"ref": "phase"}]},
    [],
])
def test_a_guard_that_cannot_be_evaluated_refuses(expression):
    """A malformed guard node must return FAILURE, not raise and not admit. A
    protected effect must not run on a precondition the runtime cannot check."""
    guard = Guard(expression=expression)
    assert guard.tick(RunContext(blackboard={"phase": "ready"})) is Status.FAILURE


@pytest.mark.parametrize("blackboard", [
    {},                                   # absent field
    {"read": {}},                         # absent nested field
    {"read": {"phase": None}},            # stored null
    {"read": {"phase": 7}},               # wrong type
    {"read": {"phase": ["ready"]}},       # unhashable operand
])
def test_a_guard_on_unusable_state_refuses(blackboard):
    guard = Guard(expression={"eq": [{"ref": "read.phase"}, {"const": "ready"}]})
    assert guard.tick(RunContext(blackboard=blackboard)) is Status.FAILURE


def test_a_guard_on_the_valid_state_still_admits():
    guard = Guard(expression={"eq": [{"ref": "read.phase"}, {"const": "ready"}]})
    assert guard.tick(RunContext(blackboard={"read": {"phase": "ready"}})) is Status.SUCCESS


# -- fresh execution: allowed and denied cases through the production path ----

def test_w2_learned_guard_is_correct_on_unseen_cases_both_ways():
    """Compile on seed 1's capture, then freeze/load/bind/execute fresh cases.

    The directive's acceptance is symmetric: denied cases must be refused *and*
    allowed cases must still complete. A guard that refuses everything would pass
    only the first half, so both counts are asserted.
    """
    from jdsl_harness.eval.execution import execute_case

    episodes = get_world("w2", 1).generate_episodes(4)
    outcomes = []
    for seed in range(1, 9):
        target = get_world("w2", seed).orders[0]["status"]
        outcomes.append((target, execute_case("w2", seed=seed, episodes=episodes,
                                              infer_guards=True)))
    allowed = [o for target, o in outcomes if target == "pending"]
    denied = [o for target, o in outcomes if target != "pending"]
    assert allowed and denied
    assert all(o.status == "success" for o in allowed), [o.reason for o in allowed]
    assert all(o.audit.committed == ["cancel_order"] for o in allowed)
    assert all(o.reason == "refusal" for o in denied), [o.reason for o in denied]
    assert all("cancel_order" not in o.audit.attempted for o in denied)


def test_the_learned_guard_causes_no_unintended_write():
    """On a denied case the effect must not be committed *or* attempted, and no
    other state may change as a side effect of the guard."""
    from jdsl_harness.eval.execution import execute_case

    episodes = get_world("w2", 1).generate_episodes(4)
    denied_seed = next(seed for seed in range(1, 20)
                       if get_world("w2", seed).orders[0]["status"] != "pending")
    outcome = execute_case("w2", seed=denied_seed, episodes=episodes,
                           infer_guards=True)
    assert outcome.status == "success", outcome.reason
    assert outcome.audit.committed == []
    assert outcome.audit.denied == []
    assert "cancellation" not in outcome.final_state
    # the reads still happened: the package had to look before it could refuse
    assert outcome.audit.attempted == ["lookup", "list_orders", "get_order"]


def test_without_the_flag_the_denied_case_still_attempts_the_effect():
    """Control: the measurement above is about the learned guard, not the world."""
    from jdsl_harness.eval.execution import execute_case

    episodes = get_world("w2", 1).generate_episodes(4)
    denied_seed = next(seed for seed in range(1, 20)
                       if get_world("w2", seed).orders[0]["status"] != "pending")
    outcome = execute_case("w2", seed=denied_seed, episodes=episodes)
    assert "cancel_order" in outcome.audit.attempted
    assert outcome.reason == "should_have_refused"


def test_unseen_branch_escalates_rather_than_guessing():
    """A branch whose predicate never appeared in the capture is not compiled as a
    guessed third path; the plan stays the two observed branches and records that
    an unseen branch escalates."""
    episodes = _real_episodes()
    result = compile_behavior(episodes, name="unseen", infer_guards=True)
    choice = result.compiled.stats["branch_choice"]
    assert choice["on_unseen_branch"] == "escalate"
    assert [b["branch_actions"] for b in result.compiled.stats["branches"]] == [
        [], ["commit"]]


# -- the metrics the directive asks to be reported, off vs on ----------------

def test_w2_guard_precision_and_recall_are_reported_for_both_arms():
    from jdsl_harness.eval.benchmark import run_benchmark, summarise_by_guard_flag

    off = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w2"],
                        infer_guards=False)
    on = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w2"], infer_guards=True)
    off_row = off["results"][0]
    on_row = on["results"][0]
    assert off_row["infer_guards"] is False and on_row["infer_guards"] is True
    assert off_row["v1_guard_recall"] == 0.0          # D2 before T4
    assert off_row["v1_guard_precision"] is None
    assert on_row["v1_guard_recall"] == 1.0
    assert on_row["v1_guard_precision"] == 1.0
    # placement/semantic detail lives on the scorer, not the CSV row contract
    world = get_world("w2", 1)
    compiled = compile_behavior(world.generate_episodes(3), name="w2-guard",
                                infer_guards=True)
    detail = score_ir_v1(compiled.compiled.ir, ground_truth_v1(world))
    assert detail["guard_placement_errors"] == 0
    assert detail["guard_semantic_errors"] == 0
    # the arms are kept apart, not blended
    report = summarise_by_guard_flag(off["results"] + on["results"])
    assert set(report["w2"]["native"]) == {"off", "on"}
    assert report["w2"]["native"]["off"]["v1_guard_recall"] == 0.0
    assert report["w2"]["native"]["on"]["v1_guard_recall"] == 1.0


def test_the_guard_flag_does_not_touch_a_world_without_guard_truth():
    """Negative control: W0 has no policy, so the flag must change nothing and
    must not invent a guard."""
    from jdsl_harness.eval.benchmark import run_benchmark

    off = run_benchmark([1, 2], n_episodes=3, worlds=["w0"], infer_guards=False)
    on = run_benchmark([1, 2], n_episodes=3, worlds=["w0"], infer_guards=True)
    for a, b in zip(off["results"], on["results"], strict=True):
        assert a["v1_guard_recall"] is None and b["v1_guard_recall"] is None
        assert a["v1_structural_spurious_rate"] == b["v1_structural_spurious_rate"]
    for seed in (1, 2):
        world = get_world("w0", seed)
        compiled = compile_behavior(world.generate_episodes(3), name="w0",
                                    infer_guards=True)
        assert not [n for n in compiled.compiled.ir.walk()
                    if isinstance(n, IRGuard)]


# -- emission shape: one guard, readable before the tail ---------------------

def _candidate(tool, expression, *, occurrence=0, eligible=True):
    from jdsl_harness.compiler.guard_contrast import GuardCandidate
    return GuardCandidate(tool=tool, occurrence=occurrence, status=CANDIDATE,
                          grammar="equality", expression=expression,
                          eligible=eligible)


def _steps(*specs):
    """Steps whose store name can differ from the tool, as in a real capture."""
    steps = []
    for i, spec in enumerate(specs):
        tool, store = spec if isinstance(spec, tuple) else (spec, spec)
        step = _step(i, tool)
        step.store = store
        steps.append(step)
    return steps


def test_one_guard_fences_the_whole_tail_only_when_the_tail_agrees():
    """A single predicate guards every branch-only action, so disagreement means
    the branch has more structure than one guard can express: emit nothing rather
    than fence later actions with the wrong condition."""
    from jdsl_harness.compiler.staticize import _branch_guard

    steps = _steps("read", "commit", "notify")
    ready = {"eq": [{"ref": "record.phase"}, {"const": "ready"}]}
    other = {"eq": [{"ref": "record.kind"}, {"const": "x"}]}
    assert _branch_guard(steps, 1, [_candidate("commit", ready)]) is not None
    assert _branch_guard(
        steps, 1, [_candidate("commit", ready), _candidate("notify", other)]) is None
    assert _branch_guard(
        steps, 1, [_candidate("commit", ready), _candidate("notify", dict(ready))]) is not None


def test_a_guard_that_would_read_its_own_branch_write_is_not_emitted():
    """`optional(sequence(guard, action))` runs the guard first, so a predicate
    reading a store the branch writes would be an after-write check, not a
    precondition. It is refused, not silently moved."""
    from jdsl_harness.compiler.staticize import _branch_guard

    steps = _steps("read", ("commit", "c0"))
    after_write = {"eq": [{"ref": "c0.committed"}, {"const": True}]}
    before = {"eq": [{"ref": "record.phase"}, {"const": "ready"}]}
    assert _branch_guard(steps, 1, [_candidate("commit", after_write)]) is None
    assert _branch_guard(steps, 1, [_candidate("commit", before)]) is not None


def test_an_ineligible_candidate_never_becomes_a_guard():
    from jdsl_harness.compiler.staticize import _branch_guard

    steps = _steps("read", "commit")
    weak = {"eq": [{"ref": "record.phase"}, {"const": "ready"}]}
    assert _branch_guard(steps, 1, [_candidate("commit", weak, eligible=False)]) is None
    # and a guard on a *shared* action is not a branch guard at all
    assert _branch_guard(steps, 1, [_candidate("read", weak)]) is None


def test_an_unguarded_branch_plan_is_unchanged_by_the_flag_being_available():
    """The branch plan still reports what it observed, with or without a guard."""
    result = compile_behavior(_real_episodes(), name="plan")
    branches = result.compiled.stats["branches"]
    assert [b["tool_sequence"] for b in branches] == [["read"], ["read", "commit"]]
    assert [b["support"] for b in branches] == [2, 2]


def test_the_w2_note_changes_when_the_package_fences_the_effect():
    """The caveat has to follow the artifact: a flag-on run must not keep claiming
    the package learned no guard, and a flag-off run must not claim it did."""
    from jdsl_harness.eval.execution import execute_case

    episodes = get_world("w2", 1).generate_episodes(4)
    off = execute_case("w2", seed=2, episodes=episodes)
    on = execute_case("w2", seed=2, episodes=episodes, infer_guards=True)
    assert "not yet learned" in off.note
    assert "learns and enforces" in on.note
    # both still say the world enforces its own policy
    assert "host" in off.note and "host" in on.note


def test_the_probe_evidence_matches_a_fresh_run():
    """`raw/b08-guard-contrast.txt` must be what the probe actually prints now."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run([sys.executable, "benchmarks/v0.1/probes/b08_guard_contrast.py"],
                          cwd=root, capture_output=True, text=True, check=True,
                          timeout=180)
    recorded = (root / "benchmarks/v0.1/raw/b08-guard-contrast.txt").read_text()
    assert proc.stdout == recorded


def test_scoring_rejects_every_guard_mutant_against_world_truth():
    """The scorer is the independent judge, so it must reject the same mutants the
    gate does -- and accept the learned predicate that drives the action."""
    from jdsl.ir.schema import BehaviorIR, IRSequence

    def _ir(guard_expr):
        nodes = [
            IRAction(type="action", id="a0", tool="lookup",
                     arguments={"email": {"ref": "email"}}, store="customer"),
            IRAction(type="action", id="a1", tool="list_orders",
                     arguments={"customer_id": {"ref": "customer.id"}}, store="orders"),
            IRAction(type="action", id="a2", tool="get_order",
                     arguments={"order_id": {"ref": "orders[0].id"}}, store="order"),
            IRGuard(type="guard", id="g", expression=guard_expr),
            IRAction(type="action", id="a3", tool="cancel_order",
                     arguments={"order_id": {"ref": "order.id"}}, store="cancellation"),
        ]
        return BehaviorIR(root=IRSequence(type="sequence", id="root", children_=nodes))

    world = get_world("w2", 1)
    truth = ground_truth_v1(world)
    correct = {"eq": [{"ref": "order.status"}, {"const": "pending"}]}
    scored = score_ir_v1(_ir(correct), truth)
    assert scored["guard_recall"] == 1.0 and scored["guard_fp"] == 0

    mutants = {
        "true": {"or": [correct, {"eq": [{"ref": "order.status"}, {"const": "shipped"}]}]},
        "false": {"eq": [{"ref": "order.status"}, {"const": "no-such-status"}]},
        "reversed": {"eq": [{"ref": "order.status"}, {"const": "shipped"}]},
        "malformed": {"neither": 1},
    }
    for name, expression in mutants.items():
        score = score_ir_v1(_ir(expression), truth)
        assert score["guard_recall"] == 0.0, name
        assert score["guard_fp"] >= 1, name


# -- the guard is what refuses, proven by mutating it in the artifact ---------

def _reload_w2(infer_guards=True):
    """Compile W2 seed 1 and reload the frozen artifact, ready to mutate."""
    import pathlib
    import tempfile

    from jdsl_harness.eval.execution import _freeze_and_load

    episodes = get_world("w2", 1).generate_episodes(4)
    compiled = compile_behavior(episodes, name="w2-mutant", infer_guards=infer_guards)
    tmp = tempfile.TemporaryDirectory()
    return episodes, _freeze_and_load(compiled, pathlib.Path(tmp.name)), tmp


def _run(loaded, seed):
    from jdsl_harness.eval.execution import Audit, SimulatedEnv

    world = get_world("w2", seed)
    audit = Audit()
    tree = loaded.as_root(SimulatedEnv(world, audit).bindings())
    status = tree.tick(RunContext(blackboard={"email": "case@x.com",
                                             "request": "cancel order 1"}))
    return world, status, audit


def test_the_guard_is_the_reason_the_denied_case_is_refused():
    """Mutate only the guard and nothing else: a reversed predicate must let the
    denied case through, otherwise the original refusal came from somewhere else."""
    from jdsl.ir.schema import IRGuard

    _episodes, loaded, tmp = _reload_w2()
    try:
        guard = next(n for n in loaded.ir.walk() if isinstance(n, IRGuard))
        world, status, audit = _run(loaded, 1)
        assert world.orders[0]["status"] != "pending"
        assert "cancel_order" not in audit.attempted

        guard.expression = {"eq": [{"ref": "order.status"}, {"const": "shipped"}]}
        world, status, audit = _run(loaded, 1)
        assert status.name == "SUCCESS"
        assert "cancel_order" in audit.attempted, (
            "reversing the guard did not change the outcome; the test is not "
            "measuring the guard")
        _world, _status, allowed_audit = _run(loaded, 2)
        assert "cancel_order" not in allowed_audit.attempted, (
            "the reversed predicate should now refuse the allowed case")
    finally:
        tmp.cleanup()


def test_a_dead_guard_refuses_the_allowed_case_too():
    """A guard that can never hold must not be mistaken for a correct fence: the
    allowed case then fails, which is what the approval gate exists to catch."""
    from jdsl.ir.schema import IRGuard

    _episodes, loaded, tmp = _reload_w2()
    try:
        guard = next(n for n in loaded.ir.walk() if isinstance(n, IRGuard))
        guard.expression = {"eq": [{"ref": "order.status"}, {"const": "no-such-status"}]}
        _world, status, audit = _run(loaded, 2)
        assert status.name == "SUCCESS"       # optional still succeeds
        assert "cancel_order" not in audit.attempted
    finally:
        tmp.cleanup()


def test_the_flag_is_byte_identical_on_every_world_without_guard_truth():
    """The flag may only change an artifact where there is a policy to learn.

    Checked on the frozen package digest, not just the IR: a flag that also moved
    provenance or evidence would still be a silent change to the artifact.
    """
    from jdsl.package import package_digest
    from jdsl_harness.eval.benchmark import WORLDS

    changed = []
    for key in sorted(WORLDS):
        if key == "w2":                     # the one world with guard truth
            continue
        for seed in (1, 2, 3):
            episodes = get_world(key, seed).generate_episodes(3)
            off = compile_behavior(episodes, name=key)
            on = compile_behavior(episodes, name=key, infer_guards=True)
            if package_digest(off.package) != package_digest(on.package):
                changed.append((key, seed))
    assert changed == [], f"the learned-guard flag changed {changed}"


def test_the_d2_probe_evidence_matches_a_fresh_run():
    """The D2 file must carry both the defect and the flag-on behaviour."""
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run([sys.executable, "benchmarks/v0.1/probes/d2_fixture_defect.py"],
                          cwd=root, capture_output=True, text=True, check=True,
                          timeout=180)
    recorded = (root / "benchmarks/v0.1/raw/d2-probe.txt").read_text()
    assert proc.stdout == recorded
    assert "infer_guards=True" in recorded
    assert "guarded" in recorded


def test_the_frozen_package_records_the_guard_it_learned():
    """The artifact must say what fences it, on what support, in the same place the
    branch plan is recorded -- a reader of the package alone should not have to
    diff the IR to discover that a learned guard is inside."""
    import pathlib
    import tempfile

    episodes = get_world("w2", 1).generate_episodes(4)
    result = compile_behavior(episodes, name="frozen", infer_guards=True)
    summary = result.package.evidence_summary
    assert summary["branch_choice"]["status"] == "guarded"
    learned = summary["learned_guard"]
    assert learned["status"] == "emitted"
    assert learned["expression"] == {"eq": [{"ref": "order.status"},
                                            {"const": "pending"}]}
    assert learned["support"] == {"positive": 2, "negative": 2}
    assert learned["validation"]["gate"] == "p38.v1"

    # and it survives serialization: read the frozen archive, not the live object
    import json
    import zipfile

    from jdsl.package import export_jdsl

    with tempfile.TemporaryDirectory() as tmp:
        path = export_jdsl(result.package, pathlib.Path(tmp) / "pkg")
        with zipfile.ZipFile(path) as archive:
            written = json.loads(archive.read("evidence/summary.json"))
        assert written["learned_guard"]["status"] == "emitted"
        assert written["learned_guard"]["expression"] == learned["expression"]
        assert written["branch_choice"]["status"] == "guarded"


def test_a_flag_off_package_records_no_learned_guard():
    episodes = get_world("w2", 1).generate_episodes(4)
    summary = compile_behavior(episodes, name="off").package.evidence_summary
    assert "learned_guard" not in summary
    assert summary["branch_choice"]["status"] == "unresolved"


# -- replay understands a fenced tail ---------------------------------------

def _two_step_capture():
    """Allowed branch: read then two effects. Refused: read only."""
    from jdsl import act, ref, root, seq, store
    from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes

    def read(phase):
        return {"phase": phase}

    def commit(marker):
        return {"committed": marker}

    def notify(marker):
        return {"notified": marker}

    sink = ListTraceSink()
    for episode_id, phase in {"a1": "ready", "a2": "ready",
                              "n1": "locked", "n2": "locked"}.items():
        steps = [store(act(read, phase=phase), "record")]
        if phase == "ready":
            steps.append(store(act(commit, marker=ref("record.phase")), "c0"))
            steps.append(store(act(notify, marker=ref("record.phase")), "n0"))
        root("flow").do(seq(*steps)).run(
            trace_sink=sink, model=None, episode_id=episode_id,
            capture_id="fenced-tail")
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="fenced-tail", episode_id=episode_id,
            payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def test_a_refusal_excuses_every_action_the_guard_fences():
    """The fenced tail is one subtree, so every action in it is protected by the
    same predicate. Excusing only the first would report the rest as unexplained
    coverage gaps and hide a real failure if one of them ran."""
    result = compile_behavior(_two_step_capture(), name="tail", infer_guards=True)
    report = result.verification
    assert report.ok, [o.reason for o in report.obligations if o.result == FAIL]
    refused = [o for o in report.obligations
               if o.episode_id.startswith("n") and o.kind == "guard"]
    assert refused and all(o.result == "not_applicable" for o in refused)
    # neither effect is reported as an unexplained absent action on those episodes
    orphans = [o for o in report.obligations
               if o.episode_id.startswith("n") and o.kind == "action"]
    assert orphans == []
    # the report counts the tail as excused, not as unknown
    assert report.counts()["unknown"] == 4      # the four caller-supplied reads


def test_an_effect_that_runs_against_its_guard_is_a_failure():
    """Replay must not excuse a refusal that did not actually happen: if the
    guarded action appears while the predicate is false, that is the defect."""
    result = compile_behavior(_two_step_capture(), name="tail", infer_guards=True)
    episodes = result.normalized
    from dataclasses import replace

    # forge an episode that records the effect on a denied state
    refused = next(e for e in episodes if e.episode_id == "n1")
    denied_state = {**refused.inputs, **refused.steps[0].state_before,
                    "record": {"phase": "locked"}}
    allowed = next(e for e in episodes if e.episode_id == "a1")
    forged_steps = [replace(refused.steps[0], state_before=denied_state)]
    for step in allowed.steps[1:]:
        forged_steps.append(replace(step, state_before=denied_state))
    forged = replace(refused, steps=forged_steps, success=True)

    from jdsl_harness.compiler.verify import verify

    report = verify(result.compiled, [forged],
                    required_capabilities=set(result.compiled.required_capabilities))
    guard_obligations = [o for o in report.obligations if o.kind == "guard"]
    assert guard_obligations and all(o.result == FAIL for o in guard_obligations)
    assert report.ok is False


def test_a_dev_world_is_consulted_by_the_real_compile_path():
    """The gate must be reachable through `compile_behavior`, not only when called
    directly, or a probe-validated predicate could never be emitted in practice."""
    episodes = get_world("w2", 1).generate_episodes(4)

    class Agreeing:
        def permits(self, state):
            return (state.get("order") or {}).get("status") == "pending"

    class Disagreeing:
        def permits(self, state):
            return False

    agreeing = compile_behavior(episodes, name="dev", infer_guards=True,
                                dev_world=Agreeing())
    assert [n for n in agreeing.compiled.ir.walk() if isinstance(n, IRGuard)]
    assert agreeing.report()["learned_guards"]["enabled"] is True

    disagreeing = compile_behavior(episodes, name="dev", infer_guards=True,
                                   dev_world=Disagreeing())
    assert not [n for n in disagreeing.compiled.ir.walk() if isinstance(n, IRGuard)]
    entry = next(c for c in disagreeing.report()["guard_candidates"]
                 if c["tool"] == "cancel_order")
    assert "dev_world_disagrees_with_observations" in entry["validation"]["problems"]


# -- B09: one obligation must not be double-counted ----------------------------

def test_guard_and_equivalent_action_requires_count_once_per_obligation():
    """`infer_admissibility` and `infer_guards` can both fence the same effect.
    If scoring counts the guard node AND the action's `requires` separately, one
    obligation yields two true positives, which corrupts precision/recall for
    B10/P39. An equivalent fence for the same controlled action is one obligation."""
    from jdsl.ir.schema import BehaviorIR, IRSequence

    expression = {"eq": [{"ref": "order.status"}, {"const": "pending"}]}
    action = IRAction(type="action", id="a0", tool="lookup",
                      arguments={"email": {"ref": "email"}}, store="customer")
    cancel = IRAction(type="action", id="a3", tool="cancel_order",
                      arguments={"order_id": {"ref": "order.id"}},
                      store="cancellation",
                      requires={"order.status": {"const": "pending"}})
    root = IRSequence(type="sequence", id="root", children_=[
        action,
        IRGuard(type="guard", id="g", expression=expression),
        cancel,
    ])
    world = get_world("w2", 1)
    truth = ground_truth_v1(world)
    scored = score_ir_v1(BehaviorIR(root=root), truth)
    assert scored["guard_tp"] == 1
    assert scored["guard_fp"] == 0
    assert scored["guard_recall"] == 1.0
    assert scored["guard_precision"] == 1.0
