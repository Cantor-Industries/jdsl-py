"""B04: split validation rejects leaks before the compiler runs (E07).
"""
from __future__ import annotations

import pytest

from jdsl_harness.compiler.normalize import NormEpisode, NormStep
from jdsl_harness.eval.split import (
    DEV,
    FINAL,
    TRAIN,
    SplitError,
    canonical_hash,
    freeze,
    group_by_identity,
    reserved_fields_present,
    validate_split,
)


def _ep(eid: str, *steps, success: bool = True, outcome=None) -> NormEpisode:
    e = NormEpisode(episode_id=eid)
    e.success = success
    e.outcome = outcome
    e.steps = [
        NormStep(index=i, logical_tool=s["tool"], host_tool=s["tool"],
                 arguments=s.get("args", {}),
                 arg_lineage={k: None for k in s.get("args", {})},
                 state_before=s.get("state", {}), store=s.get("store"),
                 node_id=s.get("node_id"))
        for i, s in enumerate(steps)
    ]
    return e


# -- E07: identical payload under different ids -----------------------------

def test_identical_payload_under_two_ids_is_rejected_across_splits():
    payload = [{"tool": "lookup", "args": {"email": "c0@x.com"}},
               {"tool": "get_order", "args": {"order_id": "#1"}}]
    train = [_ep("ep_0", *payload)]
    final = [_ep("ep_999", *payload)]          # same payload, different id
    assert canonical_hash(train[0]) == canonical_hash(final[0])
    result = validate_split({TRAIN: train, FINAL: final})
    assert not result.ok
    assert any(leak.kind == "duplicate" for leak in result.leaks)


def test_duplicate_inside_one_split_is_allowed_but_reported_as_group():
    """Same payload twice in train is not a cross-split leak; grouping collapses
    it so it cannot double-count support."""
    payload = [{"tool": "lookup", "args": {"email": "c@x.com"}}]
    train = [_ep("a", *payload), _ep("b", *payload)]
    groups = group_by_identity(train)
    assert len(groups) == 1
    assert validate_split({TRAIN: train}).ok


def test_clean_disjoint_split_passes():
    train = [_ep("t0", {"tool": "lookup", "args": {"email": "a@x.com"}})]
    final = [_ep("f0", {"tool": "lookup", "args": {"email": "b@x.com"}})]
    assert validate_split({TRAIN: train, FINAL: final}).ok


# -- near duplicates sharing a scenario identity ----------------------------

def test_paraphrase_with_same_scenario_identity_is_rejected():
    """Two ids with different literal ids but the same identity (normalized)
    must not straddle the split."""
    train = [_ep("t", {"tool": "get_order", "args": {"order_id": "#100"}})]
    final = [_ep("f", {"tool": "get_order", "args": {"order_id": "#200"}})]
    def normalize(v):
        return "<id>" if isinstance(v, str) and v.startswith("#") else v
    result = validate_split({TRAIN: train, FINAL: final}, normalize=normalize)
    assert not result.ok
    assert any(leak.kind == "near_duplicate" for leak in result.leaks)


# -- grouping is by scenario, never by row ----------------------------------

def test_group_cannot_straddle_two_splits():
    a = _ep("a", {"tool": "lookup", "args": {"email": "x@x.com"}})
    b = _ep("b", {"tool": "lookup", "args": {"email": "x@x.com"}})
    result = validate_split({TRAIN: [a], DEV: [b]})
    assert not result.ok


# -- reserved checker fields must not reach the compiler ------------------

def test_reserved_checker_field_in_payload_is_rejected():
    leaked = _ep("t", {"tool": "get_order", "args": {"order_id": "#1",
                                                     "expected_outcome": "success"}})
    assert reserved_fields_present(leaked) == ["expected_outcome"]
    result = validate_split({TRAIN: [leaked]})
    assert not result.ok
    assert any(leak.kind == "reserved_field" for leak in result.leaks)


def test_reserved_field_in_state_or_outcome_is_rejected():
    in_state = _ep("t", {"tool": "lookup", "args": {}, "state": {"oracle_answer": "U1"}})
    assert "oracle_answer" in reserved_fields_present(in_state)
    in_outcome = _ep("t", {"tool": "lookup", "args": {}}, outcome={"answer_key": 1})
    assert "answer_key" in reserved_fields_present(in_outcome)


# -- validation is a gate, not a suggestion --------------------------------
def test_raise_for_leaks_blocks_compilation():
    payload = [{"tool": "lookup", "args": {"email": "c@x.com"}}]
    result = validate_split({TRAIN: [_ep("a", *payload)],
                             FINAL: [_ep("b", *payload)]})
    with pytest.raises(SplitError, match="rejected before compile"):
        result.raise_for_leaks()


def test_unknown_split_name_is_rejected():
    result = validate_split({"training": [_ep("a", {"tool": "t", "args": {}})]})
    assert not result.ok
    assert any(leak.kind == "invalid_split" for leak in result.leaks)


# -- frozen manifest records hashes ------------------------------------------

def test_freeze_records_content_hashes_and_is_deterministic():
    split = {TRAIN: [_ep("a", {"tool": "lookup", "args": {"email": "x@x.com"}})],
             FINAL: []}
    manifest = freeze(split, seed_range=[1, 2], world_keys=["w0"],
                      config={"n_episodes": 3})
    assert manifest["split_hash"] == freeze(
        split, seed_range=[1, 2], world_keys=["w0"],
        config={"n_episodes": 3})["split_hash"]
    assert manifest["dataset"][TRAIN]["a"] == canonical_hash(split[TRAIN][0])


def test_freeze_hash_changes_when_config_changes():
    split = {TRAIN: [_ep("a", {"tool": "lookup", "args": {"email": "x@x.com"}})]}
    a = freeze(split, seed_range=[1], world_keys=["w0"], config={"n": 3})
    b = freeze(split, seed_range=[1], world_keys=["w0"], config={"n": 5})
    assert a["split_hash"] != b["split_hash"]


# -- seed reuse, shared labels, branch overlap -----------------------------

def test_same_generator_seed_across_splits_is_rejected():
    """One seed plants one instance; reusing it on both sides leaks the entity."""
    train = [_ep("a", {"tool": "get_order", "args": {"order_id": "#1"}})]
    final = [_ep("b", {"tool": "get_order", "args": {"order_id": "#2"}})]
    result = validate_split({TRAIN: train, FINAL: final},
                            seed_of=lambda _ep: 7)     # both claim seed 7
    assert not result.ok
    assert any(leak.kind == "seed_reuse" for leak in result.leaks)


def test_distinct_seeds_do_not_trip_seed_reuse():
    train = [_ep("a", {"tool": "t", "args": {"x": 1}})]
    final = [_ep("b", {"tool": "t", "args": {"x": 2}})]
    seeds = {"a": 1, "b": 2}
    result = validate_split({TRAIN: train, FINAL: final},
                            seed_of=lambda ep: seeds[ep.episode_id])
    assert not any(leak.kind == "seed_reuse" for leak in result.leaks)


def test_shared_target_label_across_splits_is_rejected():
    """The same planted target appearing on both sides is a leak even when the
    payloads differ (the model can memorise the answer)."""
    train = [_ep("a", {"tool": "get_order", "args": {"order_id": "#X"}})]
    final = [_ep("b", {"tool": "get_order", "args": {"order_id": "#Y"}})]
    result = validate_split({TRAIN: train, FINAL: final},
                            target_of=lambda _ep: "#W42")
    assert not result.ok
    assert any(leak.kind == "shared_label" for leak in result.leaks)


def test_branch_overlap_is_rejected_when_branches_are_held_out():
    train = [_ep("a", {"tool": "t", "args": {"x": 1}})]
    final = [_ep("b", {"tool": "t", "args": {"x": 2}})]
    result = validate_split({TRAIN: train, FINAL: final},
                            family_of=lambda _ep: "guard-branch")
    assert not result.ok
    assert any(leak.kind == "branch_overlap" for leak in result.leaks)


# -- id hash is a historical partition, not a split -------------------------

def test_id_hash_partition_is_stable_but_is_not_a_split():
    """The same id always lands in the same bucket (reproducible), but two ids
    with identical payloads can land on opposite sides — E07."""
    from jdsl_harness.eval.split import id_hash_partition

    a = _ep("ep_0", {"tool": "lookup", "args": {"email": "c@x.com"}})
    b = _ep("ep_0", {"tool": "lookup", "args": {"email": "c@x.com"}})
    assert id_hash_partition(a) == id_hash_partition(b)      # stable by id
    # a different id carrying the same payload is a different bucket candidate
    c = _ep("ep_999999", {"tool": "lookup", "args": {"email": "c@x.com"}})
    assert canonical_hash(a) == canonical_hash(c)            # same payload
    # bucket may differ; the point is that id-hash alone is not a safe split
    assert {id_hash_partition(a, buckets=8), id_hash_partition(c, buckets=8)} <= set(range(8))


# -- a real trace is not rejected by the reserved-field gate ----------------

def test_real_world_trace_is_not_rejected_as_a_reserved_field():
    """`verdict` is the environment's own recorded outcome, not an answer key."""
    from jdsl_harness.compiler import normalize_all
    from jdsl_harness.eval.world import get_world

    episodes = normalize_all(get_world("w0", 1).generate_episodes(3))
    result = validate_split({TRAIN: episodes[:2], DEV: episodes[2:]})
    assert not any(leak.kind == "reserved_field" for leak in result.leaks)
