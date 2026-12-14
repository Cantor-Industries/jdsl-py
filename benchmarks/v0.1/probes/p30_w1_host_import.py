"""B01.3 - host-import counterpart to W1 (native decision evidence).

W1's generator is native: it emits a `predict` node, so the trace carries a
model-decision event and the compiler already sees a `$selected_index`. A host
capture (Tier B/C: Claude Code / Gemini / OpenCode hook payloads, or imported
JSONL) records the agent's *literal* choice and no decision event (D1). This
script builds that counterpart from the same world data and compiles it with the
flag off and on, which is what "verify W1 uses native decision evidence and add
a host-import counterpart" asks for.

    .venv/bin/python benchmarks/v0.1/probes/p30_w1_host_import.py \
        > benchmarks/v0.1/raw/p30-w1-host-import.json
"""
from __future__ import annotations

import copy
import json

from jdsl import act, ref, root, seq, store
from jdsl.ir.schema import IRAction, IRPredict
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.worlds import WorldW1, residual_choice

SEEDS = [1, 2, 3]


def host_episodes(world: WorldW1, n: int = 3, capture_id: str = "w1_host") -> list:
    """Same tools and data as W1, but each episode passes the chosen id as a
    literal - exactly what a host adapter records. No predict node, no model.

    A real host capture also records the user's ask (`user.message`); the Claude
    adapter emits one for every prompt. The ask states the *intent* ("the order
    that is still pending"), never a position or an id, so a package that answers
    it has to read the candidate data rather than copy an answer out of the
    prompt. Each episode is a different case: the pending row sits elsewhere, so
    the recorded literal varies and the selection is genuinely dynamic.
    """
    sink = ListTraceSink()
    for i in range(n):
        idx = residual_choice(world, i)
        orders = world.case_orders(i)
        order_id = orders[idx]["id"]
        sink.events.append(TraceEvent.new(
            kind=EventKind.USER_MESSAGE, actor="user", capture_id=capture_id,
            episode_id=f"ep_{i}",
            payload={"text": world.request_for(i)}))

        def list_orders(customer_id, _rows=orders):    # noqa: ARG001 - tool signature
            return copy.deepcopy(_rows)

        def get_order(order_id, _rows=orders):
            return next(o for o in _rows if o["id"] == order_id)

        root("w1").do(seq(
            store(act(world.lookup, email=ref("email")), "customer"),
            store(act(list_orders, customer_id=ref("customer.id")), "orders"),
            store(act(get_order, order_id=order_id), "order"),
        )).run(trace_sink=sink, model=None, episode_id=f"ep_{i}",
               capture_id=capture_id, email=f"c{i}@x.com")
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id=capture_id, episode_id=f"ep_{i}", payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def describe(result) -> dict:
    actions = {n.tool: n.arguments for n in result.compiled.ir.walk() if isinstance(n, IRAction)}
    return {
        "predicts": [n.signature for n in result.compiled.ir.walk() if isinstance(n, IRPredict)],
        "get_order": actions.get("get_order"),
        "verification_ok": result.verification.ok,
        "replay_checks": result.verification.replay_checks,
        "replay_passed": result.verification.replay_passed,
        "problems": result.verification.problems,
    }


def main() -> None:
    rows = []
    for seed in SEEDS:
        world = WorldW1(seed=seed)
        episodes = host_episodes(world, 3)
        rows.append({
            "seed": seed,
            "chosen": [residual_choice(world, i) for i in range(3)],
            "flag_off": describe(compile_behavior(episodes, name=f"host_s{seed}")),
            "flag_on": describe(compile_behavior(episodes, name=f"host_s{seed}",
                                                 infer_residuals=True)),
        })
    print(json.dumps({"schema": "capture-tier-comparison", "world": "w1", "seeds": SEEDS,
                      "native_capture": "TierA (predict event present)",
                      "host_capture": "TierB/C (literal choice, no decision event)",
                      "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
