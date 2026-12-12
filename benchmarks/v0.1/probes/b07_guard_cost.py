"""B07: what an `exists(...)` guard would cost, and why the runtime check wins.

P36 lists two gaps. One is that a `$`-ref is not preceded by an ``exists``
guard in the IR (W1 still has 0 guards). The obvious repair is to emit a guard
node ahead of every consumer of a dynamic ref. This probe measures that idea
instead of assuming it, because the v1 scorer treats a guard in a world with no
guard truth as *invented structure*.

The comparison is on the same compiled package:

* as compiled today (no guard);
* with one ``{"exists": ...}`` guard inserted immediately before the guarded
  action (otherwise identical IR);
* the runtime behaviour of the unguarded package on an absent input, an
  out-of-range index, a negative index and a good index.

Expected, and reproducible from the output alone:

* ``guard_fp`` 0 -> 1 and ``structural_spurious_rate`` 0.0 -> 0.167, i.e. the
  guard would be reported as a regression, not a safety win;
* all four runtime cases refuse the tool (0 calls) and the failure payload names
  its cause (``unresolved`` vs ``invalid_selection``);
* the good index still runs.

    .venv/bin/python benchmarks/v0.1/probes/b07_guard_cost.py \
        > benchmarks/v0.1/raw/b07-guard-cost.txt
"""
from __future__ import annotations

import copy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from jdsl.context import RunContext
from jdsl.ir.schema import BehaviorIR, IRAction, IRGuard
from jdsl.package.export import BehaviorPackage, export_jdsl
from jdsl.package.load import load_package
from jdsl.package.manifest import Manifest, ToolContract
from jdsl.trace import EventKind, ListTraceSink
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1
from jdsl_harness.eval.world import get_world

KEYS = ("guard_tp", "guard_fp", "guard_fn", "structural_spurious_rate",
        "residual_tp", "residual_fn")

ORDERS = [{"id": "#A"}, {"id": "#B"}]


def _guard_inserted(ir: BehaviorIR) -> BehaviorIR:
    """The same program with one exists() guard ahead of `get_order`."""
    out = copy.deepcopy(ir)
    seq = out.root
    children = []
    for child in seq.children_:
        if isinstance(child, IRAction) and child.tool == "get_order":
            children.append(IRGuard(type="guard", id="g_exists",
                                    expression={"exists": "orders[$selected_index].id"}))
        children.append(child)
    seq.children_ = children
    return out


def main() -> None:
    world = get_world("w1", seed=1)
    compiled = compile_behavior(world.generate_episodes(3), name="w1")
    truth = ground_truth_v1(world)

    print("Tier: offline. Deterministic. Compiler + scorer only, no model.\n")

    print("== the same package, with and without an exists() guard ==")
    plain = score_ir_v1(compiled.compiled.ir, truth)
    guarded = score_ir_v1(_guard_inserted(compiled.compiled.ir), truth)
    for key in KEYS:
        print(f"  {key:24s} no_guard={plain.get(key)!r:10s} with_guard={guarded.get(key)!r}")

    print("\n== runtime refusal of the unguarded package (no tool invoked) ==")
    calls: list = []

    def get_order(order_id):
        calls.append(order_id)
        return {"id": order_id}

    cases = [
        ("good index", {"orders": ORDERS, "selected_index": 1}),
        ("missing index input", {"orders": ORDERS}),
        ("out-of-range index", {"orders": ORDERS, "selected_index": 99}),
        ("negative index", {"orders": ORDERS, "selected_index": -1}),
        ("absent collection", {"selected_index": 0}),
        ("absent field", {"orders": [{"sku": "x"}], "selected_index": 0}),
    ]
    with tempfile.TemporaryDirectory(prefix="jdsl-guard-") as tmp:
        ir = BehaviorIR(root=IRAction(
            type="action", id="get", tool="t.get",
            arguments={"order_id": {"ref": "orders[$selected_index].id"}},
            store="order"))
        pkg = BehaviorPackage(manifest=Manifest(name="p", required_capabilities=["t.get"]),
                              ir=ir, tools=[ToolContract("t.get")])
        loaded = load_package(export_jdsl(pkg, Path(tmp) / "pkg"))
        for label, blackboard in cases:
            calls.clear()
            sink = ListTraceSink()
            ctx = RunContext(blackboard=dict(blackboard), trace_sink=sink)
            status = loaded.as_root({"t.get": get_order}).tick(ctx)
            failed = [e for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
            reason = failed[-1].payload.get("error_reason") if failed else None
            print(f"  {label:20s} status={status.name:8s} calls={calls!s:8s} "
                  f"reason={reason!r}")

    print("\nThe guard is not a free safety win: it is scored as structure the world "
          "did not ask for.\nThe runtime already refuses every invalid case without "
          "calling the tool, and now says why.")


if __name__ == "__main__":
    main()
