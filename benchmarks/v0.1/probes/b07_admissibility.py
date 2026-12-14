"""B07: a policy requirement is inferred from evidence, and enforced on the action.

Two things are measured here, and they are deliberately separate:

1. **Is the requirement supported?** The policy world records episodes where the
   effect ran and episodes where it did not. The deriver must find the one caller
   input that separates them — and must stay silent on the worlds where the effect
   never varied, because "it always ran" is not evidence of a rule.

2. **Does the package then enforce it?** With the requirement emitted, a run whose
   state does not satisfy it must not reach the tool. The strongest form of that
   check is a run that would otherwise *succeed*: a well-typed, correctly selected
   order that policy forbids. Nothing about the selection is wrong; the effect is
   simply not permitted, and it must not happen.

The world used is the policy world, but nothing here is special-cased to it: the
deriver sees only the recorded caller inputs and whether the tool ran.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from jdsl.context import RunContext
from jdsl.ir.schema import IRAction
from jdsl.trace import EventKind, ListTraceSink
from jdsl.tree import Status
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.compiler.admissibility import (
    derive_requirement,
    observations_from_episodes,
)
from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1
from jdsl_harness.eval.world import get_world

SEEDS = (1, 2, 3)


def _claims(world, tool: str):
    episodes = world.generate_episodes(3)
    observations = observations_from_episodes(episodes, tool)
    return observations, derive_requirement(observations, tool)


def main() -> None:
    print("Tier: offline. Deterministic. No model is called.\n")

    print("== what the evidence supports ==")
    print(f"  {'world':6s} {'tool':16s} {'pos':>4s} {'neg':>4s}  verdict")
    for key in ("w0", "w1", "w2", "wb"):
        world = get_world(key, seed=1)
        # every tool in the world's own capability list
        for tool in world.ground_truth().get("capabilities", []):
            observations, claim = _claims(world, tool)
            if not observations:
                continue
            verdict = claim.verdict
            requires = f"  {claim.requires}" if claim.requires else ""
            print(f"  {key:6s} {tool:16s} {claim.positives:4d} {claim.negatives:4d}"
                  f"  {verdict}{requires}")
    print("\n  Only a tool that was *both* allowed and refused at least once has a")
    print("  contrast to learn from. The other worlds never refused these tools,")
    print("  so no requirement is emitted for them — an always-allowed effect is")
    print("  not evidence of a precondition.")

    print("\n== the compiled package ==")
    world = get_world("w2", seed=1)
    for flag in (False, True):
        compiled = compile_behavior(world.generate_episodes(3), name="w2",
                                     infer_admissibility=flag)
        fenced = {n.tool: n.requires for n in compiled.compiled.ir.walk()
                  if isinstance(n, IRAction) and n.requires}
        score = score_ir_v1(compiled.compiled.ir, ground_truth_v1(world))
        print(f"  infer_admissibility={str(flag):5s}  fenced={fenced or '{}'}")
        print(f"      guard_recall={score.get('guard_recall')}"
              f" guard_precision={score.get('guard_precision')}"
              f" structural_spurious_rate={score.get('structural_spurious_rate')}")
    print("\n  Flag off: the effect is unfenced and the guard is not recovered.")
    print("  Flag on : the requirement is inferred from the recorded refusals and")
    print("            travels on the action itself, so the policy is recovered.")

    print("\n== the requirement is enforced on the effect ==")
    compiled = compile_behavior(world.generate_episodes(3), name="w2",
                                infer_admissibility=True)
    calls: list = []

    def cancel_order(order_id, status):
        # The world's own tool would refuse here; the package must not even call it.
        calls.append((order_id, status))
        return {"cancelled": status == "pending", "order_id": order_id}

    bound = compiled.package.ir  # the IR, not a lowered tree: show it carries the check
    fenced = {n.tool: n.requires for n in bound.walk() if isinstance(n, IRAction) and n.requires}
    print(f"  the action in the package carries: {fenced}")

    from jdsl.ir.lower import RuntimeBindings, lower

    tree = lower(bound, RuntimeBindings(
        tools={"lookup": lambda email: {"id": world.customer_id, "email": email},
               "list_orders": lambda customer_id: world.orders,
               "get_order": lambda order_id: next(o for o in world.orders
                                                   if o["id"] == order_id),
               "cancel_order": cancel_order},
        signatures=bound.signatures))

    for label, status in (("allowed", "pending"), ("denied", "shipped")):
        calls.clear()
        sink = ListTraceSink()
        ctx = RunContext(blackboard={"email": "a@x.com", "request": "cancel my order",
                                     "status": status}, trace_sink=sink)
        result = tree.tick(ctx)
        failed = [e.payload for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
        reason = failed[-1].get("error_reason") if failed else None
        req = failed[-1].get("requirement") if failed else None
        print(f"  status={status:8s} -> {result.name:8s} tool_calls={len(calls)}"
              f" reason={reason!r}" + (f" requirement={req}" if req else ""))
    print("\n  The denied run is refused *before* the call: zero tool invocations, and")
    print("  the trace names `inadmissible` with what was expected and found — which")
    print("  is distinguishable from an unusable ref.")


if __name__ == "__main__":
    main()
