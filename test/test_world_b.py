"""World protocol + registry, and the independent "world B" (design §3.3, §11).

The benchmark must not be tied to one domain. These tests prove (a) worlds are
discovered through the registry, not named in the runner, and (b) a second,
independently-written world with different naming and result envelopes compiles
to the planted ground truth — the check that catches generator overfitting.
"""
from __future__ import annotations

import pytest

from jdsl.ir.schema import IRAction, IRPredict
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.benchmark import WORLDS, run_benchmark
from jdsl_harness.eval.scorer import score_ir
from jdsl_harness.eval.world import get_world, world_classes
from jdsl_harness.eval.world_b import WorldB, ground_truth_b
from jdsl_harness.eval.worlds import WorldW0

# -- registry -------------------------------------------------------------------

def test_registry_discovers_all_worlds():
    classes = world_classes()
    assert {"w0", "w1", "w2", "wb"} <= set(classes)
    # the runner reads the same registry (no hardcoded retail dict)
    assert WORLDS == classes


def test_get_world_builds_by_key_and_rejects_unknown():
    assert isinstance(get_world("wb", 1), WorldB)
    assert isinstance(get_world("w0", 1), WorldW0)
    with pytest.raises(KeyError):
        get_world("nope", 1)


def test_world_protocol_is_self_describing():
    """Every world exposes key/generate_episodes/ground_truth without the runner
    naming it — this is what lets a new world plug in with no runner change."""
    for key in world_classes():
        world = get_world(key, 3)
        assert isinstance(world.key, str) and world.key == key
        episodes = world.generate_episodes(2, capture_id=f"proto_{key}")
        assert len(episodes) == 2
        assert isinstance(world.ground_truth(), dict)


# -- world B is genuinely independent of retail --------------------------------

def test_world_b_uses_different_vocabulary_and_shapes():
    w0 = WorldW0(seed=1)
    wb = WorldB(seed=1)
    gt0, gtb = w0.ground_truth(), ground_truth_b(wb)
    # disjoint capability sets: B is not a re-parameterised W0
    assert not (set(gt0["capabilities"]) & set(gtb["capabilities"]))
    # ref roots differ (retail `customer`/`orders` vs support `account`/`tickets`)
    def roots(refs): return {r.split(".", 1)[0].split("[", 1)[0] for r in refs}
    assert not (roots(gt0["refs"]) & roots(gtb["refs"]))
    # the list is wrapped in an {"items": [...]} envelope, unlike W0's bare list
    assert wb.list_tickets(wb.account_id) == {"items": wb.tickets}


def test_world_b_target_index_varies_across_seeds():
    assert {WorldB(seed=s).target_index for s in range(20)} == {0, 1}


# -- world B compiles to its planted ground truth ------------------------------

def test_world_b_compiles_to_planted_ground_truth():
    world = WorldB(seed=7)
    result = compile_behavior(world.generate_episodes(3, capture_id="wb_test"),
                              name="wb")
    assert result.verification.ok
    # B03: P/N; the caller input `email` is unknown, so this is < 1.0, but no
    # obligation failed.
    assert result.verification.counts()["failed"] == 0
    assert result.verification.pass_fraction_checked == 1.0

    score = score_ir(result.compiled.ir, ground_truth_b(world))
    assert score["ref_precision"] == 1.0
    assert score["ref_recall"] == 1.0
    assert score["spurious_rate"] == 0.0
    assert score["caps_match"] is True

    # the residual decision survives, and both write args become symbolic refs
    assert any(isinstance(n, IRPredict) for n in result.compiled.ir.walk())
    opened = next(n for n in result.compiled.ir.walk()
                  if isinstance(n, IRAction) and n.tool == "open_ticket")
    assert opened.arguments == {
        "ticket_id": {"ref": "tickets.items[$ticket_index].id"},
        "queue": {"ref": "tickets.items[$ticket_index].queue"},
    }


def test_world_b_benchmark_runs_through_the_registry():
    """The runner is not retail-hardcoded: world B scores without a code change."""
    out = run_benchmark([1, 2], n_episodes=3, worlds=["wb"])
    assert out["count"] == 2
    for row in out["results"]:
        assert row["world"] == "wb"
        assert row["compile_ok"] is True
        assert row["ref_recall"] == 1.0
        assert row["residual_recovered"] == 1.0


def test_world_b_is_deterministic():
    a = run_benchmark([1, 2], n_episodes=3, worlds=["wb"])
    b = run_benchmark([1, 2], n_episodes=3, worlds=["wb"])
    assert a == b
