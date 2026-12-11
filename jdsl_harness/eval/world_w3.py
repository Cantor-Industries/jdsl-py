"""W3 — ambiguity and noise world (B06).

W3 plants the same retail shape as W0 but surrounds every real edge with
plausible-looking noise, so a compiler or scorer that credits coincidence will
over-fit:

* **unrelated equal ids** — a decoy tool whose argument is *literally equal* to a
  real id but has no dataflow source;
* **duplicate candidate sources** — two lists contain an element with the same
  value, so "the value is in a list" alone does not identify the source;
* **varying decoys** — the decoy value changes across episodes, so it looks like a
  residual selection but is not one;
* **irrelevant fields** — extra state that never feeds a later call;
* **an inserted harmless detour** — an extra tool call in the middle of the chain
  that must not become part of the recovered dataflow.

The planted truth is authored by the generator (``ground_truth_w3``), never read
back from the compiler's output.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from jdsl import act, predict, ref, root, seq, store
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.eval.scripted import ScriptedModel


@dataclass
class WorldW3:
    """Retail chain with coincident decoys, duplicate sources and a detour."""
    key = "w3"
    seed: int
    customer_id: str = field(init=False)
    orders: list[dict] = field(init=False)
    archive: list[dict] = field(init=False)   # a second list holding a duplicate id
    target_index: int = field(init=False)
    decoy_value: str = field(init=False)

    def __post_init__(self) -> None:
        rng = random.Random(self.seed)
        self.customer_id = f"U{self.seed:03d}"
        self.target_index = rng.randint(0, 1)
        self.orders = [
            {"id": f"#W{self.seed}0", "status": "pending"},
            {"id": f"#W{self.seed}1", "status": "shipped"},
        ]
        # duplicate candidate source: the *same* id also lives in an archive list
        self.archive = [{"id": self.orders[0]["id"], "filed": True}]
        # a decoy literal, equal to the customer id, that also varies by seed
        self.decoy_value = self.customer_id

    # -- tools ---------------------------------------------------------------
    def lookup(self, email: str) -> dict:
        return {"id": self.customer_id, "email": email}

    def list_orders(self, customer_id: str) -> list[dict]:
        assert customer_id == self.customer_id
        return self.orders

    def list_archive(self, customer_id: str) -> list[dict]:
        assert customer_id == self.customer_id
        return self.archive

    def get_order(self, order_id: str) -> dict:
        return next(o for o in self.orders if o["id"] == order_id)

    def audit_note(self, reference: str) -> dict:
        """Irrelevant side tool: takes a decoy literal, feeds nothing later."""
        return {"noted": reference}

    # -- traces --------------------------------------------------------------
    def generate_episodes(self, n: int = 3, capture_id: str | None = None) -> list:
        capture = capture_id or self.key
        sink = ListTraceSink()
        for i in range(n):
            idx = (self.seed + i) % len(self.orders)
            steps = [
                store(act(self.lookup, email=ref("email")), "customer"),
                # irrelevant read of a duplicate source; feeds nothing later
                store(act(self.list_archive, customer_id=ref("customer.id")), "archive"),
                store(act(self.list_orders, customer_id=ref("customer.id")), "orders"),
                # harmless detour *between* list and read; no dataflow
                store(act(self.audit_note, reference=self.decoy_value), "note"),
                predict("request, orders -> selected_index", id="choose_order"),
                store(act(self.get_order, order_id=ref(f"orders[{idx}].id")), "order"),
            ]
            root("w3").do(seq(*steps)).run(
                trace_sink=sink, model=ScriptedModel(str(idx)),
                episode_id=f"ep_{i}", capture_id=capture,
                email=f"c{i}@x.com", request=f"cancel order {idx}", status="pending")
            sink.events.append(TraceEvent.new(
                kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
                capture_id=capture, episode_id=f"ep_{i}", payload={"verdict": "success"}))
        return segment_episodes(sink.events)

    def ground_truth(self) -> dict[str, Any]:
        return ground_truth_w3(self)


def ground_truth_w3(world: WorldW3) -> dict[str, Any]:
    """Planted refs/capabilities plus the decoys a scorer must not credit."""
    return {
        "refs": ["customer.id", f"orders[{world.target_index}].id"],
        "inputs": ["email", "request"],
        # every tool the recordings actually call is a real capability; the
        # detour and the duplicate-source read are noise, not invented calls
        "capabilities": ["lookup", "list_archive", "list_orders", "audit_note",
                         "get_order"],
        "residual": {
            "signature": "choose_order",
            "deciding_feature": "request",
            "candidate_list": "orders",
            "choice_ref": "$selected_index",
        },
        "guard": None,
        "decoys": [world.decoy_value],
        "decoy_tool": "audit_note",
        "detour_tool": "audit_note",
        "duplicate_source": "archive",
        # Blackboard keys the noisy run legitimately writes: the duplicate-source
        # list and the side tool's output. They are noise, not collateral damage.
        "allowed_keys": ["archive", "note"],
        # The coincidental argument is a *trap*: the slot must be a constant. This
        # is how the v1 scorer distinguishes "no ref here" from "no obligation
        # here", and it makes a ref to the decoy count against precision (P27).
        "traps": [{
            "tool": "audit_note", "arg": "reference",
            "value": world.decoy_value, "note": "not a ref",
        }],
        # B06: the world declares its own scoring contract so the v1 scorer needs
        # no W3-specific branch. The order constraint covers only the dataflow
        # chain; the detour may sit anywhere.
        "capability_order": ["lookup", "list_orders", "get_order"],
        "input_slots": [{"tool": "lookup", "argument": "email", "occurrence": 0,
                         "name": "email"}],
        "completion": "get_order",
        "ref_consumers": {
            "customer.id": ["list_orders", "customer_id"],
            "orders[$selected_index].id": ["get_order", "order_id"],
        },
        # The duplicate-source read genuinely consumes `customer.id` (only its
        # *result* is a decoy list). Declaring that edge keeps the compiler's
        # correct recovery of it from being mislabelled spurious; the only true
        # false positive left is the `audit_note` coincidence trap.
        "extra_edges": [
            {"tool": "list_archive", "argument": "customer_id",
             "source": "customer.id"},
        ],
    }


__all__ = ["WorldW3", "ground_truth_w3"]
