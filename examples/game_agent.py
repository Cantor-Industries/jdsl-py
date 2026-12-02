"""Generalist gaming agent: the always-on outer loop for an unfamiliar real-time game.

The hard part is not "an LLM that can look at a screen" — it is that the game never
pauses while the agent thinks. The shape that survives that is a two-speed loop:

  * a fast, deterministic reactive layer (per frame) that decides without a model, and
  * a slow, *bounded* deliberative layer (per event) that may call a model but is
    never allowed to stall the game.

This example wires that loop with JDSL combinators over a tiny deterministic
"grid runner" stand-in game (no network, no key):

  root -> seq
    oneshot(brief)                       # glance at controls / objective once per episode
    repeat(                              # the tick loop
      seq
        store(sense   -> observation)    # perceive: only the current screen
        store(assess  -> status)         # fast guard state (stuck?)
        timeout(deliberate -> plan, 0.5s)# the SLOW brain, wall-clock bounded
        sel                              # fast branch, decided with NO model call
          seq(guard(status.stuck=yes), explore)   # recover from a repeated move
          pursue(plan)                            # execute the chosen target
        store(advance -> tick)           # score + terminal check
      until=guard(tick.episode_over=yes), max=20)

Swap `deliberate` for `predict("observation -> plan")` to make the planner an LLM;
`timeout(...)` is exactly what keeps it from stalling the game. Swap `explore` for a
learned policy and the deterministic control flow stays as it is. To turn one game's
learned decision into a fast offline policy, see examples/harness/game_capture.py.

Run it:
  uv run jdsl show examples/game_agent.py
  uv run jdsl run  examples/game_agent.py
"""

from __future__ import annotations

from dataclasses import dataclass, field

from jdsl import act, guard, oneshot, ref, repeat, root, sel, seq, store, timeout


@dataclass
class GridGame:
    """A tiny, deterministic stand-in for an unfamiliar game: partial view, no pause.

    The agent only ever sees what `observe` returns (the current screen), never the
    full state — mirroring the competition's "partial information" constraint.
    """

    brief: str
    player: dict = field(default_factory=lambda: {"x": 0, "y": 0})
    targets: list[dict] = field(default_factory=list)
    max_steps: int = 12
    step: int = 0
    score: int = 0
    _last_score: int = 0
    stuck_for: int = 0
    moves: list[str] = field(default_factory=list)

    # -- the perceived screen ------------------------------------------------

    def observe(self) -> dict:
        """Everything the agent can see right now (only the current screen)."""
        return {
            "player": dict(self.player),
            "targets": [
                {k: t[k] for k in ("id", "x", "y", "value")}
                for t in self.targets if not t["collected"]
            ],
            "score": self.score,
            "steps": self.step,
        }

    def assess(self, observation: dict) -> dict:
        """Fast, model-free status the tree branches on (a `guard` reads this)."""
        return {"stuck": "yes" if self.stuck_for >= 2 else "no",
                "visible_targets": len(observation["targets"])}

    # -- the slow brain (stand-in for an LLM planner) ------------------------

    def deliberate(self, observation: dict) -> str:
        """Pick what to do next. Deterministic here; replace with a `predict` leaf.

        A real agent would put `timeout(predict("observation -> plan"), seconds=...)`
        here, so a slow model can never block the tick loop.
        """
        visible = observation["targets"]
        if not visible:
            return "explore"
        best = max(visible, key=lambda t: t["value"])
        return best["id"]

    # -- fast actions --------------------------------------------------------

    def pursue(self, plan: str) -> str:
        """Move to and collect the planned target. Makes progress most ticks."""
        target = next((t for t in self.targets if t["id"] == plan and not t["collected"]), None)
        if target is None:
            self.moves.append(f"pursue({plan}) -> nothing")
            return "no target"
        self.player = {"x": target["x"], "y": target["y"]}
        target["collected"] = True
        self.score += target["value"]
        self.moves.append(f"pursue({plan}) -> +{target['value']} (score={self.score})")
        return plan

    def explore(self, observation: dict) -> str:
        """Deterministic recovery move when the agent is stuck repeating itself."""
        self.player = {"x": self.player["x"] + 1, "y": self.player["y"] + 1}
        self.moves.append(f"explore -> ({self.player['x']},{self.player['y']})")
        self.stuck_for = 0
        return "explored"

    def advance(self) -> dict:
        """One tick of the clock: update progress, then report terminal state."""
        self.step += 1
        progressed = self.score > self._last_score
        self.stuck_for = 0 if progressed else self.stuck_for + 1
        self._last_score = self.score
        remaining = [t for t in self.targets if not t["collected"]]
        done = not remaining or self.step >= self.max_steps
        return {"episode_over": "yes" if done else "no", "score": self.score}


game = GridGame(
    brief="Collect the glowing cells. Arrows move, space interacts.",
    targets=[
        {"id": "T0", "x": 2, "y": 1, "value": 3, "collected": False},
        {"id": "T1", "x": 5, "y": 4, "value": 7, "collected": False},
        {"id": "T2", "x": 1, "y": 6, "value": 2, "collected": False},
    ],
)


def build_skill(target_game: GridGame):
    """Build the two-speed outer loop for one game. Separated from the module-level
    `skill` so tests (and callers) can wire a fresh game without shared state."""
    return (
        root(
            "Game Agent",
            system="Play an unfamiliar real-time game from its brief. Act fast; plan bounded.",
        )
        .do(
            seq(
                # glance at the controls / objective exactly once per episode
                oneshot(store(act(target_game.observe), "brief")),
                repeat(
                    seq(
                        store(act(target_game.observe), "observation"),          # perceive the screen
                        store(act(target_game.assess, ref("observation")), "status"),
                        # the slow brain: hard wall-clock bound so it can never stall the game
                        timeout(store(act(target_game.deliberate, ref("observation")), "plan"), seconds=0.5),
                        sel(
                            # fast recovery, decided with NO model call
                            seq(
                                guard({"eq": [{"ref": "status.stuck"}, "yes"]}),
                                store(act(target_game.explore, ref("observation")), "action"),
                            ),
                            store(act(target_game.pursue, ref("plan")), "action"),
                        ),
                        store(act(target_game.advance), "tick"),              # clock + terminal check
                    ),
                    until=guard({"eq": [{"ref": "tick.episode_over"}, "yes"]}),
                    max=20,
                ),
            )
        )
    )


skill = build_skill(game)


def play(target_game: GridGame | None = None) -> dict:
    """Run one full episode on `target_game` (the module game by default)."""
    runner = skill if target_game is None else build_skill(target_game)
    return dict(runner.run().blackboard)


if __name__ == "__main__":
    # `jdsl run` executes the module-level skill; running directly prints the trace.
    final = play()
    print("brief        :", game.brief)
    print("score        :", final.get("tick", {}).get("score", game.score))
    print("steps        :", game.step)
    print("moves:")
    for move in game.moves:
        print("  -", move)
