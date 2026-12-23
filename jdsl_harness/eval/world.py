"""World protocol and registry for the evaluation harness.

The benchmark must not be hardcoded to one domain: a second, independently
written world ("world B") with different naming and structure is how we tell a
real compiler improvement from one tuned to a single generator. Every world
exposes a seed, a planted trace generator, and its own ground truth; the
registry maps a short key to the class so the runner never names a world.
"""

from __future__ import annotations

from typing import Any, Protocol


class World(Protocol):
    """A seeded synthetic domain with planted ground truth.

    `key` is the short benchmark name; `seed` is accepted by the constructor.
    `generate_episodes` emits labelled-success canonical traces through the
    world's own scripted teacher; `ground_truth` describes the planted refs,
    inputs and capabilities the scorer compares a compiled IR against.

    **Execution contract (B05).** A world is also a *simulated environment*: its
    tool methods are callable against an instance's mutable data, so a frozen
    package can be bound to fresh tools and run on a case it never saw
    (``jdsl_harness.eval.execution``). The world supplies initial data
    deterministically from `seed`, and each execution builds a new instance so
    paired arms share an initial snapshot but never share mutable state. Effectful
    tools report success/refusal in their return value; policy is enforced by the
    host wrapper, not by the compiled artifact (see D2).
    """

    key: str

    def generate_episodes(self, n: int = 3, capture_id: str | None = None) -> list: ...

    def ground_truth(self) -> dict[str, Any]: ...


def world_classes() -> dict[str, type]:
    """Registry: benchmark key -> world class. Imports lazily so a world module
    can depend on this one without a cycle. Add a new world here only."""
    from jdsl_harness.eval.world_b import WorldB
    from jdsl_harness.eval.world_w3 import WorldW3
    from jdsl_harness.eval.world_wn import WorldWN
    from jdsl_harness.eval.worlds import WorldW0, WorldW1, WorldW2
    return {"w0": WorldW0, "w1": WorldW1, "w2": WorldW2, "wb": WorldB,
            "w3": WorldW3, "wn": WorldWN}


def get_world(key: str, seed: int) -> World:
    """Construct the world registered under `key` for `seed`."""
    classes = world_classes()
    if key not in classes:
        from jdsl_harness.eval.workflows import workflow_classes
        classes = classes | workflow_classes()
    if key not in classes:
        raise KeyError(f"unknown world {key!r}; known: {sorted(classes)}")
    return classes[key](seed=seed)


__all__ = ["World", "world_classes", "get_world"]
