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

    def cancel_order(order_id):
        # The world's own tool would refuse here; the package must not even call it.
        calls.append(order_id)
        return {"cancelled": True, "order_id": order_id}

    bound = compiled.package.ir  # the IR, not a lowered tree: show it carries the check
    fenced = {n.tool: n.requires for n in bound.walk() if isinstance(n, IRAction) and n.requires}
    print(f"  the action in the package carries: {fenced}")

    from jdsl.ir.lower import RuntimeBindings, lower

    # The case's *own* state decides. The caller supplies no policy field: a guard
    # over what the caller asserted would be the request restated.
    for order_status in ("pending", "shipped"):
        calls.clear()
        sink = ListTraceSink()
        case_orders = [{"id": "#case", "status": order_status}]

        def list_orders(customer_id, _rows=case_orders):   # noqa: ARG001
            return _rows

        def get_order(order_id, _rows=case_orders):
            return next(o for o in _rows if o["id"] == order_id)

        tree = lower(bound, RuntimeBindings(
            tools={"lookup": lambda email: {"id": world.customer_id, "email": email},
                   "list_orders": list_orders,
                   "get_order": get_order,
                   "cancel_order": cancel_order},
            signatures=bound.signatures))
        ctx = RunContext(blackboard={"email": "a@x.com",
                                     "request": "cancel my order"}, trace_sink=sink)
        result = tree.tick(ctx)
        failed = [e.payload for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
        reason = failed[-1].get("error_reason") if failed else None
        req = failed[-1].get("requirement") if failed else None
        print(f"  order.status={order_status:8s} -> {result.name:8s} "
              f"tool_calls={len(calls)} reason={reason!r}"
              + (f" requirement={req}" if req else ""))
    print("\n  The denied run is refused *before* the call: zero tool invocations, and")
    print("  the trace names `inadmissible` with what was expected and found — which")
    print("  is distinguishable from an unusable ref. The fence reads the order's own")
    print("  status, so it cannot be satisfied by the caller claiming otherwise.")

    _fresh_case_sweep()

    _evidence_classification(world)


def _fresh_case_sweep() -> None:
    """The fence measured through the production path, on cases it never trained on.

    Compile once on seed 1's capture, then freeze, load, bind and execute on a fresh
    case for each seed. This is the number that matters: an IR that carries a
    requirement is not the same claim as a package that refuses the denied cases and
    still completes the allowed ones.
    """
    from jdsl_harness.eval.execution import execute_case

    episodes = get_world("w2", seed=1).generate_episodes(3)
    print("\n== the fence through freeze/load/execute, on unseen cases ==")
    print(f"  {'seed':>4s} {'order':9s} {'flag off':22s} {'flag on':22s}")
    outcomes = []
    for seed in range(1, 9):
        world = get_world("w2", seed)
        target = world.orders[0]["status"]
        off = execute_case("w2", seed=seed, episodes=episodes)
        on = execute_case("w2", seed=seed, episodes=episodes, infer_admissibility=True)
        outcomes.append((target, off, on))
        print(f"  {seed:4d} {target:9s} {off.status + '/' + off.reason:22s}"
              f" {on.status + '/' + on.reason:22s}")

    allowed = [on for target, _off, on in outcomes if target == "pending"]
    denied = [on for target, _off, on in outcomes if target != "pending"]
    off_denied = [off for target, off, _on in outcomes if target != "pending"]
    print(f"\n  allowed cases with the fence : "
          f"{sum(o.status == 'success' for o in allowed)}/{len(allowed)} correct")
    print(f"  denied cases with the fence  : "
          f"{sum(o.reason == 'refusal' for o in denied)}/{len(denied)} refused correctly")
    print(f"  denied cases without it      : "
          f"{sum(o.status == 'success' for o in off_denied)}/{len(off_denied)} correct")
    print("\n  Off, the package dispatches the effect on a case the data forbids; the")
    print("  host refuses it, so nothing is committed, but the program tried. On, the")
    print("  effect is never dispatched. Both the permitted and the refused outcome")
    print("  are judged correct for their own case -- a refusal is not a failure.")


def _evidence_classification(world) -> None:
    """A tool that is absent from an episode is not automatically a refusal.

    Three captures are constructed from the policy world's own episodes, differing
    only in *why* the effect is missing. The middle one is the defect this closes:
    a prior read times out, the effect is never reached, and — before the fix — the
    deriver counted that as a policy refusal and explained the contrast using
    whichever caller input happened to differ.
    """
    import copy

    from jdsl_harness.compiler.admissibility import (
        INTERRUPTED,
        PERMITTED,
        REFUSED,
    )

    episodes = world.generate_episodes(3)
    print("\n== an absent effect is not automatically a refusal ==")

    def classify(batch, label: str) -> None:
        observations = observations_from_episodes(batch, "cancel_order")
        claim = derive_requirement(observations, "cancel_order")
        outcomes = ", ".join(f"{o.episode_id}={o.outcome}" for o in observations)
        print(f"  {label:32s} {outcomes}")
        print(f"  {'':32s} -> {claim.verdict}"
              + (f" {claim.requires}" if claim.requires else " (nothing emitted)"))
        if claim.separating:
            print(f"  {'':32s}    fields that would separate: {claim.separating}")
        if claim.ignored:
            print(f"  {'':32s}    set aside: {claim.ignored}")

    classify(episodes, "as captured")
    print()

    # the defect: a prior read times out and the effect is never reached, so it is
    # missing from the episode for a reason that has nothing to do with policy
    broken = copy.deepcopy(list(episodes))
    kept = []
    for event in broken[2].events:
        payload = event.payload or {}
        host = (payload.get("tool") or {}).get("host_name")
        if host == "cancel_order":
            continue                      # the effect never happened
        if event.kind in ("node.enter", "node.exit") and "cancel_order" in str(
                payload.get("label", "")):
            continue
        if event.kind == "tool.call.completed" and host == "get_order":
            event.kind = "tool.call.failed"
            event.payload = {"tool": {"host_name": "get_order"}, "error": "timeout"}
        kept.append(event)
    broken[2].events = kept
    classify(broken, "prior read failed (ep_2)")

    # the effect itself was attempted and errored: a tool fault, not a denial
    timed_out = copy.deepcopy(list(episodes))
    for event in timed_out[2].events:
        if (event.kind == "tool.call.completed"
                and (event.payload.get("tool") or {}).get("host_name") == "cancel_order"):
            event.kind = "tool.call.failed"
            event.payload = {"tool": {"host_name": "cancel_order"}, "error": "timeout"}
    classify(timed_out, "effect call errored (ep_2)")

    # a truncated capture: no finish event, so absence proves nothing
    truncated = copy.deepcopy(list(episodes))
    truncated[2].events = [e for e in truncated[2].events
                           if e.kind != "episode.finished"
                           and (e.payload.get("tool") or {}).get("host_name")
                           != "cancel_order"]
    classify(truncated, "truncated capture (ep_2)")

    print("\n  Only a clean run that finished without the action is a refusal. A")
    print("  failure on the way there, an error in the call itself, or a truncated")
    print("  capture settles nothing about admissibility, so it is excluded from the")
    print("  contrast rather than counted as negative evidence. Where the remaining")
    print("  evidence cannot pick a field, nothing is emitted rather than guessed.")
    print(f"  Outcomes are {PERMITTED!r} / {REFUSED!r} / {INTERRUPTED!r}; only the")
    print("  first two are evidence.")


if __name__ == "__main__":
    main()
