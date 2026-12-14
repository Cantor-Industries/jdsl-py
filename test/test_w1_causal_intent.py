"""W1's residual decision must be caused by something the request can name.

W1 is the world that is supposed to test whether a package can resolve *which*
candidate the user meant. It previously chose by ``(seed + episode) % n``: pure
noise, with no observable cause. That made the world unable to test the thing it
names, in two ways:

* the only request that could select the row spelled out its position
  ("cancel order 1"), so a model that answered correctly was copying an index,
  not resolving an intent;
* once that wording was removed, nothing in the data distinguished the rows, so
  the task was unanswerable by construction.

These tests pin the repair: each order carries an attribute that the request's
intent selects, the chosen row is the one that attribute identifies, and the
request never states a position. They are offline and deterministic.

The measurement question -- does a real model resolve it -- is separate and
recorded elsewhere; these tests only ensure the world *can* pose it.
"""
from __future__ import annotations

from jdsl_harness.eval.worlds import WorldW1, ground_truth


def _rows(world) -> list[dict]:
    return world.orders


def test_the_chosen_row_is_the_one_the_intent_names():
    """The choice is a function of an observable field, not of the seed."""
    world = WorldW1(seed=1)
    chosen = world.residual_index()
    assert world.orders[chosen]["status"] == "pending", (
        "the residual must select the row its stated intent identifies, not an "
        "arbitrary position")


def test_the_choice_does_not_depend_on_the_seed():
    """The *identity* the intent selects is always the pending row; its position
    may vary by seed (that is what makes the index dynamic), but it is always the
    row the feature names, never a seed-derived position that ignores the data."""
    for seed in range(12):
        world = WorldW1(seed=seed)
        chosen = world.residual_index()
        assert world.orders[chosen]["status"] == "pending", (
            f"seed {seed}: chose {world.orders[chosen]} which is not pending")


def test_the_position_varies_across_seeds():
    """A dynamic selection needs the chosen *index* to differ across seeds while
    the intent stays the same; otherwise it would constant-fold to one path."""
    positions = {WorldW1(seed=s).residual_index() for s in range(12)}
    assert len(positions) > 1, (
        "the pending row sits at the same position for every seed, so there is no "
        "dynamic selection to compile")



def test_the_intent_is_stable_across_episodes():
    """The request is the same instruction every episode; only the world differs.
    An intent that changed run to run would be noise again."""
    world = WorldW1(seed=1)
    requests = {world.request_for(i) for i in range(4)}
    assert len(requests) == 1, requests


def test_the_request_does_not_state_a_position():
    """The leak that made the old 6/6 meaningless: the prompt named the row's
    index. A causal intent names the *feature*, never an ordinal."""
    world = WorldW1(seed=1)
    request = world.request_for(0)
    for token in request.split():
        assert not token.isdigit(), f"request leaks a position: {request!r}"


def test_the_request_does_not_state_the_target_id():
    """Naming the id would also leak the answer: it turns selection into lookup."""
    world = WorldW1(seed=1)
    request = world.request_for(0)
    target_id = world.orders[world.residual_index()]["id"]
    assert target_id not in request


def test_the_feature_distingishes_exactly_one_row():
    """The deciding feature must select a single candidate, or the task is not
    answerable at all."""
    for seed in range(8):
        world = WorldW1(seed=seed)
        pending = [i for i, row in enumerate(world.orders) if row["status"] == "pending"]
        assert len(pending) == 1, (
            f"seed {seed}: {len(pending)} rows satisfy the intent; the selection "
            "would be ambiguous")


def test_reordering_the_list_moves_the_index_but_not_the_choice():
    """The identity the intent selects is stable under a list reorder; only its
    position changes. This is what makes the index genuinely dynamic."""
    world = WorldW1(seed=1)
    before = world.residual_index()
    target_id = world.orders[before]["id"]
    reordered = list(reversed(world.orders))
    after = next(i for i, row in enumerate(reordered) if row["id"] == target_id)
    assert reordered[after]["status"] == "pending"
    assert after != before or len(reordered) == 1


def test_ground_truth_still_names_the_request_as_the_deciding_feature():
    """The truth contract is unchanged; only the world's *data* now honours it."""
    world = WorldW1(seed=1)
    residual = ground_truth(world)["residual"]
    assert residual["deciding_feature"] == "request"
    assert residual["candidate_list"] == "orders"
