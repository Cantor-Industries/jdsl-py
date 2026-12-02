"""Distilling one game's play into fast, offline policy (capture -> compile -> run).

examples/game_agent.py is the always-on *outer loop*: it may call a slow model, but
the tree bounds that call with `timeout`. This script is the other half of the story
from the competition brief — turning expensive, deliberate play into a small
deterministic `.jdsl` policy that runs with little or no model at evaluation time.

The pipeline is the jdsl harness spine (normalize -> consolidate -> staticize ->
verify -> package). We capture a few episodes of a "teacher" player whose only real
judgment is *which visible target to take*:

    sense()                                   -> observation      # perception
    predict("observation -> target_index")                       # the judgment
    collect(target_id=observation.targets[$target_index].id)     # exact dataflow

Lineage notices the collected id is *exactly* an element of the target list, so the
compiler rewrites the copy into a ref. What survives is: a fixed `sense`, a fixed
`collect`, and one residual `predict` that only picks an index. The package then
runs on unseen games with a small model — no big planner in the loop.

Run it:
  uv run python examples/harness/game_capture.py
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from jdsl import act, predict, root, seq, store
from jdsl.package import export_jdsl, load_package_object
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.scripted import ScriptedModel

# -- a tiny unfamiliar game (partial view; different data each episode) --------


class Game:
    """Seeded stand-in game. The teacher sees only `sense()` (the current screen)."""

    def __init__(self, episode: int) -> None:
        # P18-style variation: change both the list order and the chosen position so
        # no fixture can pass by relying on a constant index.
        order = [0, 1, 2] if episode % 2 == 0 else [2, 1, 0]
        self.targets = [
            {"id": f"G{episode}-{slot}", "x": slot, "y": episode, "value": 1 + slot}
            for slot in order
        ]
        self.chosen = episode % len(self.targets)

    def sense(self) -> dict:
        return {"targets": [dict(t) for t in self.targets], "episode": self._episode}

    # Set by the capture loop; not part of the perceived screen.
    _episode: int = 0

    def chosen_id(self) -> str:
        return self.targets[self.chosen]["id"]

    def collect(self, target_id: str) -> dict:
        assert target_id == self.chosen_id()
        return {"collected": target_id, "value": 1 + self.targets[self.chosen]["value"]}


def _teacher(env: Game, chosen_id: str):
    """The teacher's behavior. `chosen_id` is the exact value the frontier player
    copied out of the screen; the compiler should recover the ref, not the value."""
    return root("play-unfamiliar").do(
        seq(
            store(act(env.sense), "observation"),
            predict("observation -> target_index", id="choose_target"),
            store(act(env.collect, target_id=chosen_id), "collected"),
        )
    )


def capture_episodes(n: int = 4, *, capture_id: str = "cap_game") -> list:
    """Run the teacher n times over different games; return canonical episodes."""
    sink = ListTraceSink()
    for i in range(n):
        env = Game(i)
        env._episode = i
        _teacher(env, env.chosen_id()).run(
            trace_sink=sink, model=ScriptedModel(str(env.chosen)),
            capture_id=capture_id, episode_id=f"ep_{i}",
        )
        # an explicit success verdict is required for a trace to seed the skeleton (P15)
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id=capture_id, episode_id=f"ep_{i}", payload={"verdict": "success"}))
    return segment_episodes(sink.events)


# -- host tools the compiled package binds to (its logical capabilities) --------


TOOLS = {"sense": Game(0).sense, "collect": Game(0).collect}


# -- compile / export / run ---------------------------------------------------


def compile_game(n: int = 4, *, name: str = "game-choose-target"):
    """Capture, compile, and verify one game behavior; return the CompileResult."""
    return compile_behavior(capture_episodes(n), name=name, task_family="game-agent")


def run_package(package, *, episode: int, index: int) -> dict:
    """Bind the compiled package to fresh host tools and play one game with a small
    model that only chooses the index."""
    env = Game(episode)
    env._episode = episode
    tools = {"sense": env.sense, "collect": env.collect}
    bound = load_package_object(package).as_root(tools)
    ctx = bound.run(model=ScriptedModel(str(index)))
    return dict(ctx.blackboard)


def main() -> None:
    result = compile_game(4)
    report = result.report()
    print("verification :", report["verification"]["status"],
          "(replay coverage", report["verification"]["replay_coverage"], ")")
    print("capabilities :", report["required_capabilities"])
    stats = report["stats"]
    print("model burden :", stats["residual_decision_burden"],
          "(residual decisions", stats["model_dependent_decisions"], ")")
    print("deterministic:", stats["deterministic_coverage"])
    print("dataflow refs:", stats["exact_dataflow_refs"])

    out = export_jdsl(result.package, Path(tempfile.mkdtemp(prefix="jdsl-game-")) / "game.jdsl")
    print("wrote        :", out)

    # a *different* small model runs the package on an unseen game
    final = run_package(result.package, episode=7, index=1)
    print("played       :", final.get("collected"))


if __name__ == "__main__":
    main()
