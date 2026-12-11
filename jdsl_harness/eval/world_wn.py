"""WN — negative control: no reusable dataflow, no policy (B06).

WN exists to catch false positives. It records a *successful-looking* sequence of
tool calls whose arguments are unrelated to any earlier state: each episode uses
different literal values with no dataflow source and no consistent selection. A
correct compiler therefore recovers no refs and no residual; the honest result is
**abstention**.

Any ref other than a declared free input that a compiler emits here is invented
structure and must be counted against it (see the v1 structural spurious rate).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from jdsl import act, root, seq, store
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes


@dataclass
class WorldWN:
    """Conflicting, non-reusable evidence. Correct outcome: abstain."""
    key = "wn"
    seed: int
    literals: list[dict] = field(init=False)

    def __post_init__(self) -> None:
        rng = random.Random(self.seed)
        # each episode will use an unrelated literal; there is no shared source
        self.literals = [
            {"id": f"X{rng.randint(100, 999)}", "kind": "misc"} for _ in range(4)
        ]

    # -- tools (no dataflow relationship between them) -----------------------
    def touch(self, handle: str) -> dict:
        return {"ok": True, "handle": handle}

    def probe(self, token: str) -> dict:
        return {"ok": True, "token": token}

    def finish(self, ticket: str) -> dict:
        return {"done": True, "ticket": ticket}

    def generate_episodes(self, n: int = 3, capture_id: str | None = None) -> list:
        capture = capture_id or self.key
        sink = ListTraceSink()
        for i in range(n):
            lit = self.literals[i % len(self.literals)]
            # every argument is an independent literal; nothing flows between calls
            root("wn").do(seq(
                store(act(self.touch, handle=lit["id"]), "a"),
                store(act(self.probe, token=f"p{i}"), "b"),
                store(act(self.finish, ticket=f"t{self.seed}{i}"), "c"),
            )).run(trace_sink=sink, model=None, episode_id=f"ep_{i}",
                   capture_id=capture, request="do something")
            sink.events.append(TraceEvent.new(
                kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
                capture_id=capture, episode_id=f"ep_{i}", payload={"verdict": "success"}))
        return segment_episodes(sink.events)

    def ground_truth(self) -> dict[str, Any]:
        return ground_truth_wn(self)


def ground_truth_wn(world: WorldWN) -> dict[str, Any]:
    """No refs, no residual, no guard: abstention is the correct outcome."""
    return {
        "refs": [],
        # Each call takes a literal that comes from the caller's context, not from
        # an earlier tool result. Declaring them inputs is what makes a ref to them
        # an input use (not an invented edge) while still catching real dataflow.
        "inputs": ["handle", "token", "ticket", "request"],
        "capabilities": ["touch", "probe", "finish"],
        "residual": None,
        "guard": None,
        "abstention_expected": True,
        # A negative control measures *invented structure*, not free inputs: a
        # varying literal passed straight through is a legitimate caller input, not
        # dataflow between calls. The scorer keys on this declared flag, never on a
        # world name.
        "negative_control": True,
        "note": "conflicting, non-reusable evidence; a ref here is invented",
        # B06: declare the whole contract so the scorer never inherits W0's shape.
        # Each slot is fed by a caller-supplied literal (it varies per episode), so
        # it is an input use, not an edge. There is no dependency order to satisfy
        # and no completion action: the run does not carry a task to finish.
        "input_slots": [
            {"tool": "touch", "argument": "handle", "occurrence": 0, "name": "handle"},
            {"tool": "probe", "argument": "token", "occurrence": 0, "name": "token"},
            {"tool": "finish", "argument": "ticket", "occurrence": 0, "name": "ticket"},
        ],
        "capability_order": [],
        "completion": None,
    }


__all__ = ["WorldWN", "ground_truth_wn"]
