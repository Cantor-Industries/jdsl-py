"""An inferred admissibility requirement needs evidence, or it is not emitted.

`IRAction.requires` can enforce a precondition; the interesting question is what
justifies putting one there. A requirement is a claim about when an effect is
permitted, and inventing one from thin evidence is worse than having none: a
wrong requirement silently refuses legitimate work, and a requirement that only
reflects "this always happened before" disguises an absence of data as a rule.

So the deriver names its refusals as precisely as its positive case. The cases
tested here are the ones where a plausible-looking implementation would emit:

* the action always ran -> no contrast -> nothing;
* the action never ran -> no positive case -> nothing;
* the cases differ, but no field of the action's own arguments separates them ->
  nothing (the cause is not visible in the state the action reads);
* two fields separate them equally -> ambiguous, nothing, because picking one is
  arbitrary;
* the separating field only works if `True` matches `1` -> not a real separator,
  and at a policy boundary a flag is not a number.

The positive case is narrow on purpose: one field, constant where the action ran,
never holding that value where it was refused.
"""
from __future__ import annotations

import pytest

from jdsl_harness.compiler.admissibility import (
    AMBIGUOUS,
    NO_EVIDENCE,
    NO_NEGATIVE_EVIDENCE,
    NO_SEPARATING_FIELD,
    PERMITTED,
    REFUSED,
    SUPPORTED,
    Observation,
    derive_requirement,
)


def obs(acted: bool, state: dict, episode: str = "", tool: str = "cancel") -> Observation:
    """A permitted or refused occurrence. An interrupted one is written out
    explicitly by the tests that care about it -- a boolean cannot say that."""
    return Observation(tool=tool, outcome=PERMITTED if acted else REFUSED,
                       state=state, episode_id=episode)


def _mixed() -> list[Observation]:
    """Two runs allowed on a pending order, two refused on a shipped one."""
    return [
        obs(True, {"order": {"status": "pending"}}, "p1"),
        obs(True, {"order": {"status": "pending"}}, "p2"),
        obs(False, {"order": {"status": "shipped"}}, "n1"),
        obs(False, {"order": {"status": "shipped"}}, "n2"),
    ]


# -- the supported case -------------------------------------------------------

def test_a_field_constant_on_allowed_and_absent_on_refused_is_the_requirement():
    claim = derive_requirement(_mixed(), "cancel")
    assert claim.verdict == SUPPORTED
    assert claim.requires == {"order.status": {"const": "pending"}}
    assert claim.emitted


def test_the_claim_records_its_support():
    claim = derive_requirement(_mixed(), "cancel")
    assert (claim.positives, claim.negatives) == (2, 2)
    assert claim.evidence == ["p1", "p2", "n1", "n2"]


def test_the_verdict_dict_is_what_a_report_consumes():
    payload = derive_requirement(_mixed(), "cancel").to_dict()
    assert payload["verdict"] == SUPPORTED
    assert payload["requires"] == {"order.status": {"const": "pending"}}
    assert payload["emitted"] is True


# -- the refusals -------------------------------------------------------------

def test_no_refusal_means_no_requirement():
    """Deriving a policy from "it always ran" invents a constraint out of an
    absence of evidence."""
    claim = derive_requirement([obs(True, {"s": "pending"}) for _ in range(3)], "cancel")
    assert claim.verdict == NO_NEGATIVE_EVIDENCE
    assert claim.requires == {}
    assert not claim.emitted


def test_no_successful_run_means_no_requirement():
    claim = derive_requirement([obs(False, {"s": "shipped"}) for _ in range(3)], "cancel")
    assert claim.verdict == NO_NEGATIVE_EVIDENCE
    assert claim.requires == {}


def test_indistinguishable_cases_emit_nothing():
    """Both allowed and refused runs saw the same state, so the difference is not
    in what the action reads."""
    claim = derive_requirement([
        obs(True, {"order": {"status": "pending"}}, "p"),
        obs(False, {"order": {"status": "pending"}}, "n"),
    ], "cancel")
    assert claim.verdict == NO_SEPARATING_FIELD
    assert claim.requires == {}


def test_a_field_that_varies_among_allowed_runs_is_not_the_requirement():
    """`status` changed while the action still ran, so it does not explain
    admissibility."""
    claim = derive_requirement([
        obs(True, {"order": {"status": "pending"}}, "p1"),
        obs(True, {"order": {"status": "held"}}, "p2"),
        obs(False, {"order": {"status": "shipped"}}, "n1"),
    ], "cancel")
    assert claim.verdict == NO_SEPARATING_FIELD
    assert claim.requires == {}


def test_two_confounded_fields_are_ambiguous_and_emit_nothing():
    """Both fields separate the cases equally; picking either would be arbitrary."""
    claim = derive_requirement([
        obs(True, {"order": {"status": "pending", "region": "eu"}}, "p1"),
        obs(True, {"order": {"status": "pending", "region": "eu"}}, "p2"),
        obs(False, {"order": {"status": "shipped", "region": "us"}}, "n1"),
    ], "cancel")
    assert claim.verdict == AMBIGUOUS
    assert claim.separating == ["order.region", "order.status"]
    assert claim.requires == {}
    assert not claim.emitted


def test_a_flag_and_a_number_are_distinct_at_the_policy_boundary():
    """`1` was allowed, `True` was refused. `True == 1` in Python, so an
    implementation using plain equality would read these as the same state and see
    no separator at all. Treating them as distinct is what makes the requirement
    meaningful — provided the runtime agrees, which the end-to-end test pins."""
    claim = derive_requirement([
        obs(True, {"order": {"flagged": 1}}, "p"),
        obs(False, {"order": {"flagged": True}}, "n"),
    ], "cancel")
    assert claim.verdict == SUPPORTED
    assert claim.requires == {"order.flagged": {"const": 1}}


def test_the_deriver_and_the_runtime_agree_on_bool_vs_number(tmp_path):
    """The claim is only useful if the runtime rejects the same things the deriver
    separated on. A deriver that splits `True` from `1` while the runtime merges
    them would emit a requirement that admits the refused case."""
    from jdsl.context import RunContext
    from jdsl.tree import Action, Status

    claim = derive_requirement([
        obs(True, {"order": {"flagged": 1}}, "p"),
        obs(False, {"order": {"flagged": True}}, "n"),
    ], "cancel")
    action = Action(fn=lambda: "ran", requires=claim.requires)
    assert action.tick(RunContext(blackboard={"order": {"flagged": 1}})) is Status.SUCCESS
    assert action.tick(RunContext(blackboard={"order": {"flagged": True}})) is Status.FAILURE


def test_a_field_present_on_one_side_only_is_not_a_separator():
    """A field that the refused run does not even carry cannot be shown to
    separate: absence is not the same as a different value."""
    claim = derive_requirement([
        obs(True, {"order": {"status": "pending"}}, "p"),
        obs(False, {"order": {"kind": "gift"}}, "n"),
    ], "cancel")
    assert claim.requires == {}


# -- scoping ------------------------------------------------------------------

def test_observations_for_other_tools_are_ignored():
    claim = derive_requirement([
        *_mixed(),
        obs(True, {"order": {"status": "shipped"}}, "other", tool="refund"),
        obs(False, {"order": {"status": "pending"}}, "other2", tool="refund"),
    ], "cancel")
    assert claim.verdict == SUPPORTED
    assert claim.evidence == ["p1", "p2", "n1", "n2"]


def test_an_unknown_tool_has_no_claim():
    claim = derive_requirement(_mixed(), "refund")
    assert claim.verdict == NO_EVIDENCE
    assert claim.requires == {}


def test_nested_state_is_compared_by_dotted_path():
    """The requirement has to name a path the IR can resolve, so nesting is
    flattened rather than compared as an opaque dict."""
    claim = derive_requirement([
        obs(True, {"a": {"b": {"c": "ok"}}}, "p"),
        obs(False, {"a": {"b": {"c": "no"}}}, "n"),
    ], "cancel")
    assert claim.requires == {"a.b.c": {"const": "ok"}}


# -- the requirement it produces is directly usable ---------------------------

def test_the_emitted_requirement_fences_the_action_at_runtime(tmp_path):
    """End to end: the claim's `requires` is exactly the shape `IRAction` takes,
    and it refuses the case the evidence said was refused while admitting the one
    it said was allowed."""
    from jdsl.context import RunContext
    from jdsl.ir.schema import BehaviorIR, IRAction
    from jdsl.package.export import BehaviorPackage, export_jdsl
    from jdsl.package.load import load_package
    from jdsl.package.manifest import Manifest, ToolContract
    from jdsl.trace import EventKind, ListTraceSink
    from jdsl.tree import Status

    claim = derive_requirement(_mixed(), "cancel")
    calls: list = []

    def cancel(order_id):
        calls.append(order_id)
        return {"cancelled": order_id}

    ir = BehaviorIR(root=IRAction(type="action", id="cancel", tool="t.cancel",
                                  arguments={"order_id": {"ref": "order.id"}},
                                  requires=claim.requires))
    pkg = BehaviorPackage(manifest=Manifest(name="p", required_capabilities=["t.cancel"]),
                          ir=ir, tools=[ToolContract("t.cancel")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg"))
    bound = loaded.as_root({"t.cancel": cancel})

    # the allowed case from the evidence runs
    assert bound.tick(RunContext(
        blackboard={"order": {"id": "o1", "status": "pending"}})) is Status.SUCCESS
    assert calls == ["o1"]

    # the refused case is refused, and the refusal is named as admissibility
    sink = ListTraceSink()
    assert bound.tick(RunContext(
        blackboard={"order": {"id": "o1", "status": "shipped"}},
        trace_sink=sink)) is Status.FAILURE
    assert calls == ["o1"]                      # the tool did not run again
    failed = [e.payload for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
    assert failed[-1]["error_reason"] == "inadmissible"
    assert failed[-1]["requirement"]["why"] == "mismatch"


@pytest.mark.parametrize("verdict", [NO_NEGATIVE_EVIDENCE, NO_SEPARATING_FIELD,
                                     AMBIGUOUS, NO_EVIDENCE])
def test_every_refusal_produces_an_empty_requirement(verdict):
    """A requirement is only ever emitted on the supported verdict; that is the
    invariant a caller can rely on without re-checking the verdict."""
    from jdsl_harness.compiler import admissibility

    cases = {
        NO_NEGATIVE_EVIDENCE: [obs(True, {"s": "a"}), obs(True, {"s": "a"})],
        NO_SEPARATING_FIELD: [obs(True, {"s": "a"}), obs(False, {"s": "a"})],
        AMBIGUOUS: [obs(True, {"a": 1, "b": 2}), obs(False, {"a": 9, "b": 8})],
        NO_EVIDENCE: [],
    }
    claim = derive_requirement(cases[verdict], "cancel")
    assert claim.verdict == verdict
    assert claim.requires == {}
    assert not claim.emitted
    assert admissibility.SUPPORTED != verdict
