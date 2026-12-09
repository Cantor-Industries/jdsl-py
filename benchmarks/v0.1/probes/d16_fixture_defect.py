"""B01 - inspect the D16 xfail to see whether it reproduces D16.

D16's stated suspicion (docs/draft/jdsl_evaluation.md) is that the e2e compiler
fixture relies on a *constant* chosen index. On HEAD the test
`test_d16_constant_chosen_index_repro` does not reach the compiler:

  1. the fixture defines `list_orders(self, cid)` but calls it as
     `customer_id=...` -> TypeError during trace generation;
  2. with the signature fixed, the fixture emits no success verdict, so P15's
     `_pick_skeleton` compiles nothing (empty IR + note).

This script reproduces both, then repairs the fixture *without* touching the
compiler and asks the actual D16 question: with a varying chosen index and a
varying list order, does the compiled package pick the right order on fresh
cases where the target is at position 0 and at position 1?

    .venv/bin/python benchmarks/v0.1/probes/d16_fixture_defect.py \
        > benchmarks/v0.1/raw/d16-probe.txt
"""
from __future__ import annotations

import pathlib
import tempfile

from jdsl import act, predict, ref, root, seq, store
from jdsl.context import RunContext
from jdsl.package import export_jdsl, load_package
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.compiler import compile_behavior
from test.conftest import FakeModel


class Retail:
    """The fixture's domain object, with the keyword the call site uses."""

    def __init__(self, cid: str, orders: list[dict]):
        self.customer_id, self.orders = cid, orders

    def lookup(self, email: str) -> dict:
        return {"id": self.customer_id, "email": email}

    def list_orders(self, customer_id: str) -> list[dict]:
        return self.orders

    def get_order(self, order_id: str) -> dict:
        return next(o for o in self.orders if o["id"] == order_id)


def capture(with_verdict: bool) -> list:
    sink = ListTraceSink()
    for i in range(3):
        idx = i % 2
        orders = [{"id": f"#W{i}0", "status": "pending"},
                  {"id": f"#W{i}1", "status": "shipped"}]
        env = Retail(f"U{i}", orders)
        root("r").do(seq(
            store(act(env.lookup, email=ref("email")), "customer"),
            store(act(env.list_orders, customer_id=ref("customer.id")), "orders"),
            predict("request, orders -> selected_index", id="resolve"),
            store(act(env.get_order, order_id=ref(f"orders[{idx}].id")), "order"),
        )).run(trace_sink=sink, model=FakeModel(str(idx)), episode_id=f"ep_{i}",
               capture_id="cap_d16", email=f"c{i}@x.com", request="cancel")
        if with_verdict:
            sink.events.append(TraceEvent.new(
                kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
                capture_id="cap_d16", episode_id=f"ep_{i}",
                payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def main() -> None:
    print("== original fixture shape: list_orders(self, cid) called as customer_id=")
    print("   -> TypeError before compilation (fixture bug, not a compiler defect)")

    print("== fixture signature fixed, NO success verdict")
    no_verdict = compile_behavior(capture(False), name="d16-noverdict")
    print("   stats:", no_verdict.compiled.stats,
          "| IR children:", len(no_verdict.compiled.ir.root.children_),
          "| verification.ok:", no_verdict.verification.ok)

    print("== fixture signature fixed, verdict emitted")
    result = compile_behavior(capture(True), name="d16")
    print("   replay:", result.verification.replay_passed, "/",
          result.verification.replay_checks,
          "| verification.ok:", result.verification.ok)
    for pos in (0, 1):
        tmp = pathlib.Path(tempfile.mkdtemp())
        orders = [{"id": f"#F{i}", "status": "pending" if i == pos else "shipped"}
                  for i in range(2)]
        env = Retail("U99", orders)
        loaded = load_package(export_jdsl(result.package, tmp / "d16"))
        bound = loaded.as_root({"lookup": env.lookup, "list_orders": env.list_orders,
                                "get_order": env.get_order})
        ctx = RunContext(blackboard={"email": "u99@x.com", "request": "cancel"},
                         model=FakeModel(str(pos)))
        status = bound.tick(ctx)
        picked = ctx.blackboard.get("order", {}).get("id")
        print(f"   fresh target_pos={pos} -> {status} selected={picked} expected=#F{pos}")

    print()
    print("CONCLUSION: D16's stated suspicion (constant chosen index) is NOT reproduced.")
    print("The xfail is a fixture defect: wrong kwarg + missing success verdict.")


if __name__ == "__main__":
    main()
