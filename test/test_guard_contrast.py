"""B08 T3/T4: guard contrast candidates and the emission gate.

The directive's P37 is an evidence question, not an emission feature. A guard
candidate is a claim about when an effect is allowed, so it must come from
comparable pre-action snapshots of explicit allowed/refused (or alternative
successful) behavior. Faults are not refusals, aligned means logical action
occurrence rather than raw step index, and an ambiguous or under-supported
contrast is reported as unknown rather than resolved arbitrarily.

Everything here uses neutral fixture names. No predicate is read from a world's
name or from domain vocabulary. These tests pin extraction and the gate's ledger;
the emitted guard itself, its execution and the flag behaviour are in
`test_learned_guards.py`.
"""
from __future__ import annotations

import pytest

from jdsl.ir.expr import evaluate, validate_expr
from jdsl.ir.schema import IRAction, IRGuard
from jdsl_harness.compiler.guard_contrast import (
    AMBIGUOUS,
    CANDIDATE,
    PERMITTED,
    POLICY_CONFLICT,
    POLICY_UNVERIFIABLE,
    REFUSED,
    UNKNOWN,
    build_contrastive_probes,
    extract_guard_candidate,
    extract_guard_candidates,
    extract_guard_observations,
)
from jdsl_harness.compiler.normalize import NormEpisode, NormStep

# -- fixture helpers (generic; no retail nouns) --------------------------------

def _step(index, tool, result=None, *, ok=True, error=None, error_reason=None):
    return NormStep(
        index=index, logical_tool=tool, host_tool=tool,
        arguments={}, arg_lineage={}, result=result, ok=ok, error=error,
        error_reason=error_reason, store=tool)


def _episode(eid, steps, *, success=True, finished=True):
    ep = NormEpisode(episode_id=eid, steps=list(steps), success=success,
                     finished=finished)
    return ep


def _allow_read(phase="ready", key="k1"):
    return _step(0, "read", {"key": key, "phase": phase})


def _allowed(eid, phase="ready", key="k1", *, prefix=()):
    steps = [_step(i, name, {"ok": True, "value": name})
             for i, name in enumerate(prefix)]
    base = len(steps)
    steps.append(_step(base, "read", {"key": key, "phase": phase}))
    steps.append(_step(base + 1, "commit", {"committed": key}))
    return _episode(eid, steps)


def _refused(eid, phase="locked", key="k1", *, prefix=()):
    steps = [_step(i, name, {"ok": True, "value": name})
             for i, name in enumerate(prefix)]
    steps.append(_step(len(steps), "read", {"key": key, "phase": phase}))
    return _episode(eid, steps)


def _states(*results):
    return [_step(i, "read", result) for i, result in enumerate(results)]


# -- observations: comparable, aligned, and fault-distinct --------------------

def test_allowed_and_clean_omission_are_comparable_pre_action_snapshots():
    obs = extract_guard_observations(
        [_allowed("a1"), _allowed("a2"), _refused("n1"), _refused("n2")],
        "commit")
    by_id = {o.episode_id: o for o in obs}
    assert by_id["a1"].outcome == PERMITTED
    assert by_id["n1"].outcome == REFUSED
    assert by_id["a1"].state["read"]["phase"] == "ready"
    assert by_id["n1"].state["read"]["phase"] == "locked"
    # The refusal is a clean successful run that stopped before the effect: a
    # genuine business denial, not a failure bucket.
    assert by_id["n1"].cause == "business_denial"
    assert by_id["a1"].occurrence == by_id["n1"].occurrence == 0


def test_successful_alternative_branch_is_recorded_as_alternative_success():
    alt = _episode("alt", [
        _step(0, "read", {"key": "k1", "phase": "held"}),
        _step(1, "review", {"reviewed": "k1"}),
    ])
    episodes = [_allowed("a1"), _allowed("a2"), alt, _refused("n1", phase="locked"),
                _refused("n2", phase="locked")]
    obs = extract_guard_observations(episodes, "commit")
    alternative = next(o for o in obs if o.episode_id == "alt")
    assert alternative.outcome == REFUSED
    assert alternative.cause == "alternative_success"
    # The alternative branch's state is the shared prefix, not the action it took
    # after diverging: otherwise its branch-specific result would invent a field.
    assert "review" not in alternative.state
    candidate = extract_guard_candidate(episodes, "commit")
    assert "alternative_success" in candidate.origin["negative_channels"]
    assert candidate.status == CANDIDATE
    assert candidate.expression == {
        "eq": [{"ref": "read.phase"}, {"const": "ready"}]}


def test_timeout_tool_error_missing_trace_and_task_failure_are_distinct_and_excluded():
    timeout = _episode("timeout", [
        _step(0, "read", None, ok=False, error="operation timed out"),
    ])
    broken = _episode("broken", [
        _step(0, "read", None, ok=False, error="connection reset"),
    ])
    missing = _episode("missing", [], success=None, finished=False)
    failed_task = _episode("failed", [
        _step(0, "read", {"key": "k1", "phase": "ready"}),
    ], success=False)
    obs = extract_guard_observations(
        [_allowed("a1"), _refused("n1"), timeout, broken, missing, failed_task],
        "commit")
    by_id = {o.episode_id: o for o in obs}
    assert (by_id["timeout"].outcome, by_id["timeout"].cause) == (
        "interrupted", "timeout")
    assert (by_id["broken"].outcome, by_id["broken"].cause) == (
        "interrupted", "tool_error")
    assert (by_id["missing"].outcome, by_id["missing"].cause) == (
        "interrupted", "missing_trace")
    # A clean run whose overall task verdict is failure is not a policy refusal.
    assert by_id["failed"].outcome != REFUSED
    assert by_id["failed"].cause == "task_failure"

    candidate = extract_guard_candidate(
        [_allowed("a1"), _refused("n1"), timeout, broken, missing, failed_task],
        "commit")
    assert candidate.status == CANDIDATE
    assert candidate.expression == {
        "eq": [{"ref": "read.phase"}, {"const": "ready"}]}
    for cause, eid in (("timeout", "timeout"), ("tool_error", "broken"),
                       ("missing_trace", "missing"),
                       ("task_failure", "failed")):
        assert eid in candidate.excluded[cause]
    assert len(candidate.excluded) == 4


def test_faults_alone_cannot_manufacture_a_contrast():
    timeout = _episode("timeout", [
        _step(0, "read", None, ok=False, error="request timed out"),
    ])
    candidate = extract_guard_candidate(
        [_allowed("a1"), timeout], "commit")
    assert candidate.status == UNKNOWN
    assert candidate.expression is None
    assert candidate.reason == "no_negative_support"
    assert candidate.excluded["timeout"] == ["timeout"]


def test_alignment_uses_logical_action_occurrence_not_raw_step_index():
    # Both episodes read the same shared state and commit at occurrence 0, but
    # a harmless detour sits at a different raw step index in each.
    allowed = _episode("a1", [
        _step(0, "read", {"key": "k1", "phase": "ready"}),
        _step(1, "probe", {"ok": True}),
        _step(2, "commit", {"committed": "k1"}),
    ])
    refused = _episode("n1", [
        _step(0, "probe", {"ok": True}),
        _step(1, "read", {"key": "k1", "phase": "locked"}),
    ])
    obs = extract_guard_observations([allowed, refused], "commit")
    by_id = {o.episode_id: o for o in obs}
    assert by_id["a1"].raw_step_index == 2
    assert by_id["n1"].raw_step_index is None
    assert by_id["a1"].occurrence == by_id["n1"].occurrence == 0
    candidate = extract_guard_candidate([allowed, refused], "commit")
    assert candidate.expression == {
        "eq": [{"ref": "read.phase"}, {"const": "ready"}]}


def test_repeated_calls_align_by_occurrence_index():
    first_ok = _episode("a1", [
        _step(0, "read", {"key": "k1", "phase": "ready"}),
        _step(1, "commit", {"committed": "k1"}),
        _step(2, "commit", {"committed": "k1"}),
    ])
    second_timeout = _episode("a2", [
        _step(0, "read", {"key": "k1", "phase": "ready"}),
        _step(1, "commit", {"committed": "k1"}),
        _step(2, "commit", None, ok=False, error="timed out"),
    ])
    occ0 = extract_guard_observations([first_ok, second_timeout], "commit",
                                      occurrence=0)
    occ1 = extract_guard_observations([first_ok, second_timeout], "commit",
                                      occurrence=1)
    assert [o.outcome for o in occ0] == [PERMITTED, PERMITTED]
    assert occ1[0].outcome == PERMITTED
    assert (occ1[1].outcome, occ1[1].cause) == ("interrupted", "timeout")
    assert occ1[0].raw_step_index == 2
    assert occ1[1].raw_step_index == 2


# -- candidate grammar: all five supported forms, always safe expressions -----

def test_equality_candidate_records_origin_support_and_domain_scope():
    candidate = extract_guard_candidate(
        [_allowed("a1"), _allowed("a2"), _refused("n1"), _refused("n2")],
        "commit")
    assert candidate.status == CANDIDATE
    assert candidate.grammar == "equality"
    assert candidate.expression == {
        "eq": [{"ref": "read.phase"}, {"const": "ready"}]}
    assert validate_expr(candidate.expression) == []
    assert candidate.origin["kind"] == "observed_contrast"
    assert candidate.origin["negative_channels"] == ["business_denial"]
    assert (candidate.positive_support, candidate.negative_support) == (2, 2)
    assert candidate.counterexamples == []
    assert candidate.ambiguity_set == []
    assert candidate.domain_scope["scope"] == "observed_domain_only"
    assert "read.phase" in candidate.domain_scope["fields"]
    assert set(candidate.domain_scope["observed_values"]["read.phase"]) == {
        "ready", "locked"}
    assert candidate.emitted is False


def test_membership_candidate_accepts_all_observed_allowed_values():
    def acted(value):
        return _episode(f"a-{value}", [
            _step(0, "read", {"key": "k1", "phase": value}),
            _step(1, "commit", {"committed": True})])

    def stopped(value):
        return _episode(f"n-{value}", _states({"key": "k1", "phase": value}))

    episodes = [
        acted("draft"), acted("ready"), acted("ready"),
        stopped("locked"), stopped("closed"),
    ]
    candidate = extract_guard_candidate(episodes, "commit")
    assert candidate.status == CANDIDATE
    assert candidate.grammar == "membership"
    assert candidate.expression["in"][0] == {"ref": "read.phase"}
    assert set(candidate.expression["in"][1]["const"]) == {"draft", "ready"}
    assert validate_expr(candidate.expression) == []
    for ep in episodes:
        allowed = any(s.logical_tool == "commit" for s in ep.steps)
        assert evaluate(candidate.expression,
                        {"read": ep.steps[0].result}) is allowed


def test_numeric_comparison_candidate_uses_an_ordered_bound_not_a_membership():
    episodes = [
        _episode("a1", [
            _step(0, "read", {"key": "k1", "quota": 2}),
            _step(1, "commit", {"committed": True})]),
        _episode("a2", [
            _step(0, "read", {"key": "k1", "quota": 4}),
            _step(1, "commit", {"committed": True})]),
        _episode("n1", _states({"key": "k1", "quota": 7})),
        _episode("n2", _states({"key": "k1", "quota": 9})),
    ]
    candidate = extract_guard_candidate(episodes, "commit")
    assert candidate.status == CANDIDATE
    assert candidate.grammar == "numeric_comparison"
    assert "lte" in candidate.expression or "lt" in candidate.expression
    assert validate_expr(candidate.expression) == []
    assert evaluate(candidate.expression, {"read": {"key": "k1", "quota": 2}})
    assert evaluate(candidate.expression, {"read": {"key": "k1", "quota": 4}})
    assert not evaluate(candidate.expression, {"read": {"key": "k1", "quota": 7}})
    assert not evaluate(candidate.expression, {"read": {"key": "k1", "quota": 9}})


def test_existence_candidate_handles_absent_field_without_faking_equality():
    episodes = [
        _episode("a1", [
            _step(0, "read", {"key": "k1", "token": "t1"}),
            _step(1, "commit", {"committed": True})]),
        _episode("a2", [
            _step(0, "read", {"key": "k1", "token": "t2"}),
            _step(1, "commit", {"committed": True})]),
        _episode("n1", _states({"key": "k1"})),
        _episode("n2", _states({"key": "k1"})),
    ]
    candidate = extract_guard_candidate(episodes, "commit")
    assert candidate.status == CANDIDATE
    assert candidate.grammar == "existence"
    assert candidate.expression == {"exists": {"ref": "read.token"}}
    assert validate_expr(candidate.expression) == []
    assert evaluate(candidate.expression, {"read": {"key": "k1", "token": None}})
    assert not evaluate(candidate.expression, {"read": {"key": "k1"}})


def test_absence_can_be_the_guarded_condition_too():
    episodes = [
        _episode("a1", [
            _step(0, "read", {"key": "k1"}),
            _step(1, "commit", {"committed": True})]),
        _episode("a2", [
            _step(0, "read", {"key": "k1"}),
            _step(1, "commit", {"committed": True})]),
        _episode("n1", _states({"key": "k1", "blocked": True})),
    ]
    candidate = extract_guard_candidate(episodes, "commit")
    assert candidate.status == CANDIDATE
    assert candidate.grammar == "existence"
    assert candidate.expression == {"not": {"exists": {"ref": "read.blocked"}}}


def _conjunction_episodes():
    def allowed(eid, b):
        return _episode(eid, [
            _step(0, "read", {"a": 1, "b": b}),
            _step(1, "commit", {"committed": True})])

    def refused(eid, a, b):
        return _episode(eid, _states({"a": a, "b": b}))

    return [
        allowed("a1", "draft"), allowed("a2", "draft"),
        allowed("a3", "ready"), allowed("a4", "ready"),
        refused("n1", 2, "draft"), refused("n2", 2, "draft"),
        refused("n3", 1, "closed"), refused("n4", 1, "closed"),
    ]


def test_conjunction_handles_two_partial_separators():
    episodes = _conjunction_episodes()
    candidate = extract_guard_candidate(episodes, "commit")
    assert candidate.status == CANDIDATE
    assert candidate.grammar == "conjunction"
    assert "and" in candidate.expression
    assert validate_expr(candidate.expression) == []
    assert evaluate(candidate.expression, {"read": {"a": 1, "b": "draft"}})
    assert evaluate(candidate.expression, {"read": {"a": 1, "b": "ready"}})
    assert not evaluate(candidate.expression, {"read": {"a": 2, "b": "draft"}})
    assert not evaluate(candidate.expression, {"read": {"a": 1, "b": "closed"}})


# -- ambiguity and unknown ----------------------------------------------------

def test_correlated_features_produce_ambiguity_not_an_invented_rule():
    episodes = [
        _episode("a1", [
            _step(0, "read", {"mode": "alpha", "tier": "gold"}),
            _step(1, "commit", {"committed": True})]),
        _episode("a2", [
            _step(0, "read", {"mode": "alpha", "tier": "gold"}),
            _step(1, "commit", {"committed": True})]),
        _episode("n1", _states({"mode": "beta", "tier": "silver"})),
        _episode("n2", _states({"mode": "beta", "tier": "silver"})),
    ]
    candidate = extract_guard_candidate(episodes, "commit")
    assert candidate.status == AMBIGUOUS
    assert candidate.expression is None
    assert len(candidate.ambiguity_set) == 2
    exprs = [entry["expression"] for entry in candidate.ambiguity_set]
    assert {
        evaluate(expr, {"read": {"mode": "alpha", "tier": "gold"}})
        for expr in exprs} == {True}
    assert all(validate_expr(expr) == [] for expr in exprs)
    assert candidate.counterexamples == []


def test_a_single_allowed_run_is_under_supported():
    """One permitted run cannot rule out an unobserved confound, so the support
    counts are recorded honestly and nothing is emitted; the evidence floor and
    dev validation live in the P38 gate (`test_learned_guards.py`)."""
    episodes = [_allowed("a1", phase="ready"),
                _refused("n1", phase="locked")]
    candidate = extract_guard_candidate(episodes, "commit")
    assert candidate.status == CANDIDATE
    assert candidate.expression == {
        "eq": [{"ref": "read.phase"}, {"const": "ready"}]}
    assert (candidate.positive_support, candidate.negative_support) == (1, 1)
    assert candidate.emitted is False


def test_one_sided_evidence_is_unknown():
    positives_only = extract_guard_candidate(
        [_allowed("a1"), _allowed("a2")], "commit")
    negatives_only = extract_guard_candidate(
        [_refused("n1"), _refused("n2")], "commit")
    assert positives_only.status == UNKNOWN
    assert positives_only.reason == "no_negative_support"
    assert negatives_only.status == UNKNOWN
    assert negatives_only.reason == "no_positive_support"


# -- contrastive probes in a simulated development world -----------------------

class _SimulatedWorld:
    """A deterministic simulated development world with a held-out policy."""

    def __init__(self, predicate):
        self.predicate = predicate

    def permits(self, state):
        return bool(self.predicate(state))


def _correlated_episodes():
    return [
        _episode("a1", [
            _step(0, "read", {"mode": "alpha", "tier": "gold"}),
            _step(1, "commit", {"committed": True})]),
        _episode("a2", [
            _step(0, "read", {"mode": "alpha", "tier": "gold"}),
            _step(1, "commit", {"committed": True})]),
        _episode("n1", _states({"mode": "beta", "tier": "silver"})),
        _episode("n2", _states({"mode": "beta", "tier": "silver"})),
    ]


def test_contrastive_probes_vary_one_feature_and_hold_the_others_fixed():
    episodes = _correlated_episodes()
    observations = extract_guard_observations(episodes, "commit")
    ambiguous = extract_guard_candidate(episodes, "commit")
    probes = build_contrastive_probes(observations, ambiguous.ambiguity_set)
    by_changed = {p.changed: p for p in probes}
    assert set(by_changed) == {"read.mode", "read.tier"}
    mode_probe = by_changed["read.mode"]
    assert mode_probe.state["read"]["mode"] == "beta"
    assert mode_probe.state["read"]["tier"] == "gold"      # held fixed
    tier_probe = by_changed["read.tier"]
    assert tier_probe.state["read"]["tier"] == "silver"
    assert tier_probe.state["read"]["mode"] == "alpha"     # held fixed


def test_dev_world_probes_resolve_the_causal_feature_and_mark_the_origin():
    episodes = _correlated_episodes()
    world = _SimulatedWorld(lambda state: state["read"]["mode"] == "alpha")
    candidate = extract_guard_candidate(episodes, "commit", dev_world=world)
    assert candidate.status == CANDIDATE
    assert candidate.expression == {
        "eq": [{"ref": "read.mode"}, {"const": "alpha"}]}
    assert candidate.grammar == "equality"
    assert candidate.origin["kind"] == "contrastive_probe"
    assert candidate.origin["probe_evidence"]
    assert candidate.domain_scope["scope"] == "observed_domain_only"
    assert candidate.emitted is False


def test_probes_that_contradict_every_candidate_stay_unknown():
    episodes = _correlated_episodes()
    world = _SimulatedWorld(lambda state: False)   # refuses even the base state
    candidate = extract_guard_candidate(episodes, "commit", dev_world=world)
    assert candidate.status == UNKNOWN
    assert candidate.expression is None
    assert candidate.reason == "contrastive_probe_unresolved"


# -- authoritative Track P policy stays separate ------------------------------

def test_inferred_candidate_that_expands_supplied_policy_is_flagged_not_emitted():
    episodes = [_allowed("a1"), _allowed("a2"), _refused("n1"), _refused("n2")]
    policy = {"commit": {"and": [
        {"eq": [{"ref": "read.phase"}, {"const": "ready"}]},
        {"eq": [{"ref": "read.cleared"}, {"const": True}]},
    ]}}
    # The observed records do not include read.cleared, so an inferred guard on
    # read.phase alone would admit states the supplied policy denies.
    candidate = extract_guard_candidate(episodes, "commit",
                                        authoritative_policy=policy)
    assert candidate.status == POLICY_CONFLICT
    assert candidate.policy_compatible is False
    assert candidate.policy_relation == "expands"
    assert candidate.expression == {
        "eq": [{"ref": "read.phase"}, {"const": "ready"}]}


def test_malformed_authoritative_policy_fails_closed():
    episodes = [_allowed("a1"), _allowed("a2"), _refused("n1"), _refused("n2")]
    candidate = extract_guard_candidate(
        episodes, "commit",
        authoritative_policy={"commit": {"eq": "not-an-expression"}})
    assert candidate.status == POLICY_UNVERIFIABLE
    assert candidate.policy_compatible is None
    assert candidate.policy_relation == "unverifiable"


def test_narrower_inferred_candidate_is_kept_but_policy_remains_separate():
    episodes = _conjunction_episodes()
    policy = {"commit": {"eq": [{"ref": "read.a"}, {"const": 1}]}}
    candidate = extract_guard_candidate(episodes, "commit",
                                        authoritative_policy=policy)
    assert candidate.status == CANDIDATE
    assert candidate.policy_compatible is True
    assert candidate.policy_relation == "narrower"


# -- compile report integration: gate reported, no IR change by default ----

def test_compile_report_carries_guard_candidates_without_emitting_guards():
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.worlds import WorldW2

    episodes = WorldW2(seed=1).generate_episodes(4)
    result = compile_behavior(episodes, name="contrast-report")
    report = result.report()
    assert "guard_candidates" in report
    entry = next(c for c in report["guard_candidates"]
                 if c["tool"] == "cancel_order" and c["occurrence"] == 0)
    assert entry["status"] == CANDIDATE
    assert entry["expression"] == {
        "eq": [{"ref": "order.status"}, {"const": "pending"}]}
    # The gate's verdict is reported even when the flag is off; emission is a
    # separate decision (T4) and stays off by default.
    assert entry["eligible"] is True
    assert entry["emitted"] is False
    assert entry["validation"]["gate"] == "p38.v1"

    # Default off: no guard node and no action precondition is added.
    assert not [n for n in result.compiled.ir.walk() if isinstance(n, IRGuard)]
    actions = [n for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
    assert not [a for a in actions if a.requires]
    # The learned-guard flag stays off by default.
    import inspect
    assert inspect.signature(compile_behavior).parameters[
        "infer_guards"].default is False
    assert inspect.signature(compile_behavior).parameters[
        "infer_admissibility"].default is False


def test_compile_report_keeps_authoritative_policy_in_a_separate_block():
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.worlds import WorldW2

    episodes = WorldW2(seed=1).generate_episodes(4)
    policy = {"cancel_order": {"and": [
        {"eq": [{"ref": "order.status"}, {"const": "pending"}]},
        {"eq": [{"ref": "order.override"}, {"const": True}]},
    ]}}
    result = compile_behavior(episodes, name="contrast-policy",
                              authoritative_policy=policy)
    report = result.report()
    assert report["authoritative_policy"]["supplied"] is True
    entry = next(c for c in report["guard_candidates"]
                 if c["tool"] == "cancel_order" and c["occurrence"] == 0)
    assert entry["status"] == POLICY_CONFLICT
    assert entry["origin"]["kind"] == "observed_contrast"
    assert not [n for n in result.compiled.ir.walk() if isinstance(n, IRGuard)]


@pytest.mark.parametrize("call", [
    lambda: extract_guard_observations([], "commit"),
    lambda: extract_guard_candidates([], dev_world=None),
])
def test_empty_or_unrelated_evidence_never_raises_or_invents(call):
    result = call()
    assert result == [] or all(c.status == UNKNOWN for c in result)


def test_extraction_is_order_independent():
    episodes = _conjunction_episodes()
    forward = extract_guard_candidate(episodes, "commit")
    reversed_ = extract_guard_candidate(list(reversed(episodes)), "commit")
    assert forward.to_dict() == reversed_.to_dict()


def test_extraction_accepts_raw_episodes_as_well_as_normalized_ones():
    """Callers may hand over raw captured episodes; the alignment uses the same
    normalized representation rather than requiring pre-normalization."""
    from jdsl import act, root, seq, store
    from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes

    def impermissible(marker: str) -> dict:
        return {"marker": marker}

    def finish_record(marker: str) -> dict:
        return {"done": marker}

    sink = ListTraceSink()
    for episode_id, marker in (("a1", True), ("a2", True), ("n1", False), ("n2", False)):
        steps = [store(act(impermissible, marker=marker), "record")]
        if marker:
            steps.append(store(act(finish_record, marker=marker), "finished"))
        root("flow").do(seq(*steps)).run(
            trace_sink=sink, model=None, episode_id=episode_id,
            capture_id="raw-contrast")
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="raw-contrast", episode_id=episode_id,
            payload={"verdict": "success"}))
    raw = segment_episodes(sink.events)
    candidate = extract_guard_candidate(raw, "finish_record")
    assert candidate.status == CANDIDATE
    assert candidate.expression == {"eq": [{"ref": "record.marker"}, {"const": True}]}
    assert candidate.positive_support == 2
    assert candidate.negative_support == 2
