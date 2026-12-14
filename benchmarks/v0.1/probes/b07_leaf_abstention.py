"""B07: a residual leaf can decline, and it is told what a valid answer is.

The directive asks a semantic leaf to "return constrained selection or abstain".
Before this, every non-selection was FAILURE, so "the candidates do not determine
a choice" and "the reply was garbage" arrived identically, and the prompt never
stated the type or the bound. A model asked for an index over two candidates knew
only the output's name.

This probe runs the compiled W1 residual leaf against three replies on the same
frozen package, so the three outcomes are visible together:

* an in-range index  -> SUCCESS, value written;
* an out-of-range index -> FAILURE, refused at the leaf (bound_to), no value;
* the abstain token   -> ABSTAINED, no value written, protected action not run.

It also prints the prompt the leaf actually sends, so the constraint and the
decline instruction are checked rather than assumed.

    .venv/bin/python benchmarks/v0.1/probes/b07_leaf_abstention.py \
        > benchmarks/v0.1/raw/b07-leaf-abstention.txt
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from jdsl.context import RunContext
from jdsl.ir.lower import RuntimeBindings, lower
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.world import get_world


class Reply:
    def __init__(self, text: str) -> None:
        self.text = text

    def generate(self, **kwargs) -> str:
        return self.text


def _walk_for(node, kind):
    """Yield every node of `kind` in the tree (the runtime tree has no `walk`)."""
    if isinstance(node, kind):
        yield node
    for _edge, child in node._children():
        yield from _walk_for(child, kind)


def main() -> None:
    print("Tier: offline. Deterministic. Scripted replies, no live model.\n")

    world = get_world("w1", seed=1)
    rows = world.orders
    compiled = compile_behavior(world.generate_episodes(3), name="w1",
                                infer_residuals=True)
    sig = compiled.compiled.ir.signatures["resolve_target"]

    print("== the compiled residual leaf ==")
    print(f"  output schema : {sig.output.schema}")
    print(f"  bound_to      : {sig.context_policy.get('bound_to')!r}")
    print(f"  allow_abstain : {sig.context_policy.get('allow_abstain')!r}")
    print(f"  candidates    : {len(rows)} rows -> a valid index is 0..{len(rows) - 1}")

    def run(reply: str):
        tools = {
            "lookup": lambda email: {"id": world.customer_id, "email": email},
            "list_orders": lambda customer_id: [dict(r) for r in rows],
            "get_order": lambda order_id: {"id": order_id},
        }
        tree = lower(compiled.compiled.ir,
                     RuntimeBindings(tools=tools, signatures=compiled.compiled.ir.signatures))
        ctx = RunContext(blackboard={"request": "the pending row", "email": "a@x.com"},
                         model=Reply(reply))
        status = tree.tick(ctx)
        return status, ctx.blackboard.get("selected_index"), ctx.blackboard.get("order")

    print("\n== three replies, one package ==")
    for reply, expected in [("0", "picks a row"), (str(len(rows)), "out of range"),
                            ("abstain", "declines")]:
        status, index, order = run(reply)
        print(f"  reply={reply!r:10s} -> {status.name:10s} index={index!r:6s} "
              f"order={order!r:18s}  ({expected})")

    print("\n== the prompt the leaf actually sends ==")
    tree = lower(compiled.compiled.ir,
                 RuntimeBindings(tools={"lookup": lambda email: {"id": world.customer_id},
                                        "list_orders": lambda customer_id: [dict(r) for r in rows],
                                        "get_order": lambda order_id: {"id": order_id}},
                                 signatures=compiled.compiled.ir.signatures))
    from jdsl.tree import Predict
    leaf = next(_walk_for(tree, Predict))
    # `orders` is produced by the fetch that runs before the leaf in a real pass, so
    # seed it here: the bound is only statable once the collection exists.
    ctx = RunContext(blackboard={"request": "the pending row", "email": "a@x.com",
                                 "orders": [dict(r) for r in rows]},
                     model=Reply("0"))
    for line in leaf._build_prompt(ctx).splitlines():
        print(f"  | {line}")

    print("\nThe three outcomes are distinct: a wrong-but-readable answer is refused\n"
          "at the leaf, an undecidable one returns ABSTAINED rather than FAILURE,\n"
          "and neither writes a value or reaches the protected action.")


if __name__ == "__main__":
    main()
