"""The generalist gaming-agent prototype (design: real-time two-speed loop +
capture-to-policy distillation). Offline: no network, no key.

`game_agent.py` is the always-on outer loop; `harness/game_capture.py` is the
capture -> compile -> run path that turns one game's deliberate play into a small
`.jdsl` policy. These tests assert the loop's structure and both outcomes, the
recovery branch, the deterministic `timeout` bound, and that the compiler recovers
exact dataflow while leaving only the index as a model decision.
"""

from __future__ import annotations

from examples import game_agent
from examples.game_agent import GridGame, build_skill
from examples.harness import game_capture
from jdsl import Timeout
from jdsl.ir.schema import IRAction, IRPredict
from jdsl.package import export_jdsl, load_package
from jdsl.tree import Repeat, Selector, Sequence

# -- the outer loop -----------------------------------------------------------


def _fresh_game() -> GridGame:
    return GridGame(
        brief="collect",
        targets=[
            {"id": "T0", "x": 2, "y": 1, "value": 3, "collected": False},
            {"id": "T1", "x": 5, "y": 4, "value": 7, "collected": False},
        ],
        max_steps=20,
    )


def test_outer_loop_has_the_two_speed_shape():
    game = _fresh_game()
    tree = build_skill(game).child
    assert isinstance(tree, Sequence)
    # the loop is the second child (a bounded repeat that never runs forever)
    loop = tree.children[1]
    assert isinstance(loop, Repeat)
    assert loop.max == 20
    assert isinstance(loop.child, Sequence)
    # the slow brain is wall-clock bounded — it can never stall the tick
    deliberator = next(child for child in loop.child.children if isinstance(child, Timeout))
    assert deliberator.seconds == 0.5
    # the fast branch decides with no model call: a guard + a selector
    assert any(isinstance(child, Selector) for child in loop.child.children)


def test_plays_by_collecting_the_visible_targets():
    game = _fresh_game()
    build_skill(game).run()
    assert game.score == 10  # both values collected
    assert game.step <= game.max_steps
    assert all(t["collected"] for t in game.targets)


def test_stuck_state_takes_the_deterministic_recovery_branch():
    """When `assess` reports stuck, the guard routes to `explore` with no model."""
    game = _fresh_game()
    game.stuck_for = 5  # force the guard
    build_skill(game).run()
    assert any(move.startswith("explore") for move in game.moves)


def test_episode_is_bounded_and_marked_over():
    game = _fresh_game()
    final = game_agent.play(game)
    assert final["tick"]["episode_over"] == "yes"
    assert game.step <= game.max_steps


# -- capture -> compile -> run -------------------------------------------------


def test_compiler_recovers_dataflow_and_leaves_only_the_index():
    result = game_capture.compile_game(4)
    assert result.verification.ok, result.verification.to_dict()
    assert result.verification.replay_coverage == 1.0
    # only the residual index decision remains; the id copy became a ref
    assert result.compiled.stats["model_dependent_decisions"] == 1
    assert result.compiled.stats["exact_dataflow_refs"] == 1
    actions = {n.tool: n for n in result.compiled.ir.walk() if isinstance(n, IRAction)}
    assert actions["collect"].arguments["target_id"] == {
        "ref": "observation.targets[$target_index].id"
    }


def test_compiled_package_runs_on_an_unseen_game_with_a_small_model():
    result = game_capture.compile_game(4)
    # episode 7 and index 1 are not in the capture data
    final = game_capture.run_package(result.package, episode=7, index=1)
    env = game_capture.Game(7)
    assert final["collected"]["collected"] == env.chosen_id()  # index 1 -> the middle target


def test_compiled_package_round_trips_through_disk(tmp_path):
    result = game_capture.compile_game(4)
    loaded = load_package(export_jdsl(result.package, tmp_path / "game.jdsl"))
    assert loaded.manifest.required_capabilities == ["collect", "sense"]
    assert any(isinstance(n, IRPredict) for n in loaded.ir.walk())
