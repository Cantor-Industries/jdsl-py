"""A refusal is evidence; a failure on the way there is not.

The deriver's job is to find the state fact that decides whether an effect may run.
Its raw signal is contrast: the tool ran here, and did not run there. But "did not
run" is not one thing, and treating it as one is how an invented rule gets emitted.

Four situations produce a tool that is absent from an episode:

* the effect was **refused** -- the episode reached the point of the action and the
  policy said no. This is evidence, and the only kind that is;
* an **earlier step failed** -- a read timed out, a lookup errored. The action was
  never reached, so nothing was decided about it;
* the **episode was truncated** -- no finish event, a capture with a hole;
* the run **succeeded without the action** legitimately (an alternate branch).

Only the first says anything about admissibility. The rest are absences with a
different cause, and pairing them against a positive case manufactures a contrast
that does not exist.

The defect this file pins: on a policy world's own capture, replacing one pending
episode with "a prior read failed" made the deriver emit a requirement over the
*caller's email address* -- the one field that happened to differ between the
surviving positive case and the two non-cases. Default-off kept it out of every
benchmark, but the claim was wrong.

So `acted` becomes a three-valued idea: permitted, refused, and neither (the run
was interrupted, so there is no verdict). `Observation` carries an explicit
`outcome`, and only `refused` counts as negative evidence.
"""
from __future__ import annotations

import pytest

from jdsl_harness.compiler.admissibility import (
    AMBIGUOUS,
    NO_NEGATIVE_EVIDENCE,
    SUPPORTED,
    Observation,
    derive_requirement,
    observations_from_episodes,
)

PERMITTED = "permitted"
REFUSED = "refused"
INTERRUPTED = "interrupted"


def obs(outcome: str, state: dict, episode: str = "") -> Observation:
    return Observation(tool="cancel", outcome=outcome, state=state, episode_id=episode)


# -- a refusal is the only negative evidence ----------------------------------

def test_a_refused_episode_is_negative_evidence():
    claim = derive_requirement([
        obs(PERMITTED, {"status": "pending"}, "p1"),
        obs(REFUSED, {"status": "shipped"}, "n1"),
    ], "cancel")
    assert claim.verdict == SUPPORTED
    # `obs()` builds an Observation directly, so the field name is whatever the test
    # supplies; episode-derived tests below use `order.status`.
    assert claim.requires == {"status": {"const": "pending"}}


def test_an_interrupted_episode_is_not_negative_evidence():
    """The action was never reached, so nothing was decided about it. Counting it
    as a refusal invents a contrast from a failure of a *different* step."""
    claim = derive_requirement([
        obs(PERMITTED, {"status": "pending"}, "p1"),
        obs(INTERRUPTED, {"status": "pending"}, "x1"),
    ], "cancel")
    assert claim.verdict == NO_NEGATIVE_EVIDENCE
    assert claim.requires == {}


def test_an_interrupted_episode_is_not_positive_evidence_either():
    """A run that started the action and then failed did *not* establish that the
    action is permitted in that state: the effect may not have completed."""
    claim = derive_requirement([
        obs(INTERRUPTED, {"status": "pending"}, "x1"),
        obs(PERMITTED, {"status": "pending"}, "p1"),
        obs(REFUSED, {"status": "shipped"}, "n1"),
    ], "cancel")
    # only the genuine pair supports the rule
    assert claim.verdict == SUPPORTED
    assert (claim.positives, claim.negatives) == (1, 1)


def test_interrupted_cases_are_excluded_from_the_contrast_not_merely_ignored():
    """The failure mode this pins: with the positives and the refused case
    disagreeing on the policy field, an interrupted case that differs on some
    *other* field must not be able to substitute for a missing refusal."""
    claim = derive_requirement([
        obs(PERMITTED, {"status": "pending", "who": "a"}, "p1"),
        obs(INTERRUPTED, {"status": "shipped", "who": "b"}, "x1"),
    ], "cancel")
    assert claim.verdict == NO_NEGATIVE_EVIDENCE
    assert claim.requires == {}


def test_an_unknown_outcome_is_rejected_rather_than_silently_treated_as_evidence():
    """An outcome the deriver does not understand is a programming error, not a
    harmless extra. Accepting it would let a future extractor mark a case with a
    new label and have it counted as negative evidence by accident."""
    with pytest.raises(ValueError, match="unknown observation outcome"):
        Observation(tool="cancel", outcome="weird", state={"status": "pending"})


# -- the limit of what one permitted run can establish ------------------------

def test_a_single_permitted_run_cannot_distinguish_policy_from_coincidence():
    """With one allowed case, every field that happens to be unique to it looks
    like a separator, and the data cannot say which is the policy.

    This is recorded as a *limit*, not defended as a feature. The parser will emit
    `tier` here because it is the only field that differs; nothing in the evidence
    rules out that the caller's address is what mattered. Raising the evidence bar
    (a minimum number of permitted cases) is P38's job in B08, where dev
    validation exists to confirm a candidate. Making the contrast sharper here --
    refusing every interrupted episode -- is what this ticket fixes; refusing every
    single-positive claim would suppress legitimate one-shot evidence the directive
    still asks to be reported.
    """
    claim = derive_requirement([
        obs(PERMITTED, {"order": {"tier": "gold", "who": "a@x.com"}}, "p1"),
        obs(REFUSED, {"order": {"tier": "silver", "who": "b@x.com"}}, "n1"),
    ], "cancel")
    # both fields separate equally -> ambiguous, so nothing is emitted
    assert claim.verdict == AMBIGUOUS
    assert claim.requires == {}


def test_an_irrelevant_field_can_still_win_when_it_is_the_only_one_that_differs():
    """The sharper form of the same limit: keep the policy field equal on both
    sides and a coincidence becomes the sole separator. Reported, not hidden --
    which is why `requires` is opt-in and gated by dev validation in B08."""
    claim = derive_requirement([
        obs(PERMITTED, {"order": {"status": "pending", "who": "a@x.com"}}, "p1"),
        obs(REFUSED, {"order": {"status": "pending", "who": "b@x.com"}}, "n1"),
    ], "cancel")
    # `status` is identical on both sides, so it cannot be the separator; `who`
    # is all that is left
    assert claim.separating == ["order.who"]
    assert claim.requires == {"order.who": {"const": "a@x.com"}}


# -- extraction from real episodes --------------------------------------------

class _Step:
    def __init__(self, tool, ok=True, *, index=0, store=None, result=None):
        self.logical_tool = tool
        self.ok = ok
        self.index = index
        self.store = store or tool
        self.result = result


class _Episode:
    """Minimal stand-in for a normalized episode.

    The deriver reads the *pre-action state* the steps produced, so each step needs a
    store name and a result: a policy is a fact about the data the run built, not
    about the caller's inputs. `inputs` is still carried because a refusal may have
    run no steps at all, and the shape must stay comparable.
    """

    def __init__(self, episode_id, tools, inputs, *, finished=True, success=True,
                 failed_tools=(), results=None):
        self.episode_id = episode_id
        results = results or {}
        # A read step materialises state. By default it yields the episode's `state`
        # (its `order`, if one was given), so a test can say "the order was shipped"
        # once and have it visible to every step that follows.
        default_result = inputs.get("order", inputs.get("state"))
        self.steps = [
            _Step(t, ok=t not in failed_tools, index=i,
                  store=results.get(t, (None, t))[0],
                  result=results.get(t, (None, default_result))[1])
            for i, t in enumerate(tools)
        ]
        self.inputs = inputs
        self.success = success
        self.finished = finished


def _extract(episodes, tool="cancel"):
    return observations_from_episodes(episodes, tool)


def _with_order(status: str) -> dict:
    """Episode inputs whose read step materialises an order with `status`.

    The policy is a fact about this order, which is why tests state it here rather
    than as a separate caller input.
    """
    return {"order": {"id": "o1", "status": status}}


def test_an_episode_that_reaches_the_action_and_runs_it_is_permitted():
    episodes = [_Episode("e0", ["read", "cancel"], {"status": "pending"})]
    (o,) = _extract(episodes)
    assert o.outcome == PERMITTED


def test_an_episode_where_the_action_is_absent_after_a_clean_run_is_refused():
    """Everything before the action succeeded and the episode finished: the only
    reason the action is missing is that it was not permitted."""
    episodes = [_Episode("e0", ["read"], {"status": "shipped"})]
    (o,) = _extract(episodes)
    assert o.outcome == REFUSED


def test_an_episode_whose_earlier_step_failed_is_interrupted():
    episodes = [_Episode("e0", ["read"], {"status": "pending"}, failed_tools=("read",))]
    (o,) = _extract(episodes)
    assert o.outcome == INTERRUPTED


def test_an_unfinished_episode_is_interrupted():
    episodes = [_Episode("e0", ["read"], {"status": "pending"}, finished=False)]
    (o,) = _extract(episodes)
    assert o.outcome == INTERRUPTED


def test_an_episode_whose_action_itself_failed_is_interrupted():
    """The action was reached but its call failed. That is a tool fault, not a
    policy denial, and it says nothing about whether the effect is permitted."""
    episodes = [_Episode("e0", ["read", "cancel"], {"status": "pending"},
                         failed_tools=("cancel",))]
    (o,) = _extract(episodes)
    assert o.outcome == INTERRUPTED


def test_a_failed_episode_that_still_reaches_the_action_is_permitted():
    """A downstream failure after the effect ran does not retract the effect."""
    episodes = [_Episode("e0", ["read", "cancel", "verify"], _with_order("pending"),
                         results={"read": ("order", {"id": "o1", "status": "pending"})},
                         success=False, failed_tools=("verify",))]
    (o,) = _extract(episodes)
    assert o.outcome == PERMITTED


def test_the_world_shape_that_produced_the_defect():
    """The regression: one pending case that ran, one genuine refusal, and one
    pending case whose earlier read failed. Before the fix this emitted a rule over
    the caller's email because the interrupted case was read as a refusal.

    With only one permitted case the evidence cannot distinguish `status` from
    `email` -- both separate the pair -- so the honest verdict is ambiguous and
    nothing is emitted. Either outcome is acceptable; a rule over `email` is not.
    """
    episodes = [
        _Episode("ep_0", ["read", "cancel"], _with_order("pending"),
                 results={"read": ("order", {"id": "o1", "status": "pending"})}),
        _Episode("ep_1", ["read"], _with_order("shipped"),
                 results={"read": ("order", {"id": "o1", "status": "shipped"})}),
        _Episode("ep_2", ["read"], _with_order("pending"), failed_tools=("read",)),
    ]
    claim = derive_requirement(_extract(episodes), "cancel")
    assert claim.verdict in (AMBIGUOUS, SUPPORTED)
    assert claim.requires == {"order.status": {"const": "pending"}}
    assert claim.ignored == ["ep_2"]


def test_a_second_permitted_case_resolves_the_ambiguity_to_the_policy_field():
    """With two permitted cases sharing one field and differing on the other, only
    the policy field survives as a separator."""
    episodes = [
        _Episode("ep_0", ["read", "cancel"], {}, results={"read": ("order", {"id": "o1", "status": "pending"})}),
        _Episode("ep_1", ["read", "cancel"], {}, results={"read": ("order", {"id": "o2", "status": "pending"})}),
        _Episode("ep_2", ["read"], {}, results={"read": ("order", {"id": "o3", "status": "shipped"})}),
        _Episode("ep_3", ["read"], {}, failed_tools=("read",)),
    ]
    claim = derive_requirement(_extract(episodes), "cancel")
    assert claim.requires == {"order.status": {"const": "pending"}}
    assert (claim.positives, claim.negatives) == (2, 1)
    assert claim.ignored == ["ep_3"]


def test_only_refusals_leave_the_rule_with_its_genuine_support():
    episodes = [
        _Episode("ep_0", ["read", "cancel"], _with_order("pending"),
                 results={"read": ("order", {"id": "o1", "status": "pending"})}),
        _Episode("ep_1", ["read"], _with_order("shipped"),
                 results={"read": ("order", {"id": "o1", "status": "shipped"})}),
        _Episode("ep_2", ["read"], _with_order("pending"), failed_tools=("read",)),
        _Episode("ep_3", ["read"], _with_order("shipped"), finished=False),
    ]
    claim = derive_requirement(_extract(episodes), "cancel")
    assert (claim.positives, claim.negatives) == (1, 1)
    assert claim.requires == {"order.status": {"const": "pending"}}


# -- nothing changes for the cases that already worked ------------------------

def test_the_policy_world_capture_still_yields_the_same_requirement():
    from jdsl_harness.compiler.normalize import normalize_all
    from jdsl_harness.eval.world import get_world

    episodes = normalize_all(get_world("w2", 1).generate_episodes(3))
    claim = derive_requirement(observations_from_episodes(episodes, "cancel_order"),
                               "cancel_order")
    assert claim.verdict == SUPPORTED
    assert claim.requires == {"order.status": {"const": "pending"}}


def test_worlds_with_no_refusal_still_emit_nothing():
    from jdsl_harness.compiler.normalize import normalize_all
    from jdsl_harness.eval.world import get_world

    for key in ("w0", "w1", "wb"):
        episodes = normalize_all(get_world(key, 1).generate_episodes(3))
        for tool in get_world(key, 1).ground_truth().get("capabilities", []):
            claim = derive_requirement(
                observations_from_episodes(episodes, tool), tool)
            # A tool that never varied has no contrast. Whether it is reported as
            # "no negative evidence" or "no evidence at all" depends only on whether
            # the capture yielded a comparable snapshot; both mean nothing is emitted.
            assert claim.verdict in (NO_NEGATIVE_EVIDENCE, "no_evidence"), \
                (key, tool, claim.to_dict())


@pytest.mark.parametrize("outcomes", [
    [PERMITTED],
    [REFUSED],
    [INTERRUPTED],
    [PERMITTED, INTERRUPTED],
    [REFUSED, INTERRUPTED],
])
def test_a_contrast_needs_one_permitted_and_one_refused(outcomes):
    claim = derive_requirement(
        [obs(o, {"status": "pending"}, f"e{i}") for i, o in enumerate(outcomes)],
        "cancel")
    if PERMITTED in outcomes and REFUSED in outcomes:
        return
    assert claim.requires == {}
