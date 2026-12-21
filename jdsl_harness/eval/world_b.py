"""Independent support world ("world B"): a second generator for the evaluation
harness.

World B exists to catch overfitting to one generator. It plants the same shape of
structure as W0 — a lookup whose id flows into a list call, then a request-driven
choice of one element, then a write whose arguments are copied from that element —
but with deliberately *different* naming and tool-result envelopes:

    retail W0                      support world B
    ------------------------       ----------------------------------
    lookup -> {id}                 lookup_customer -> {account: {id}}
    list_orders -> [ ... ]         list_tickets -> {items: [ ... ]}
    get_order(id)                  open_ticket(ticket_id, queue)
    chosen index: selected_index   chosen index: ticket_index

A compiler tuned to W0's exact vocabulary or result shape will miss B's refs.
The planted refs and inputs are declared in `ground_truth_b` by the generator,
never read back from the compiler's own output.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from jdsl import act, predict, ref, root, seq, store
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.eval.scripted import ScriptedModel


@dataclass
class WorldB:
    """Seeded support-queue world with planted structure and independent naming."""
    key = "wb"
    seed: int
    account_id: str = field(init=False)
    tickets: list[dict] = field(init=False)
    target_index: int = field(init=False)  # uniform over valid positions

    def __post_init__(self) -> None:
        rng = random.Random(self.seed)
        self.account_id = f"ACCT-{self.seed:04d}"
        self.target_index = rng.randint(0, 1)
        queues = ["billing", "shipping"] if self.seed % 2 == 0 else ["shipping", "billing"]
        self.tickets = [
            {"id": f"T{self.seed}{i}", "subject": f"issue {i}", "queue": queues[i]}
            for i in range(2)
        ]

    # -- tools (different result envelopes than W0) ---------------------------
    def lookup_customer(self, email: str) -> dict:
        return {"id": self.account_id, "email": email}

    def list_tickets(self, account_id: str) -> dict:
        assert account_id == self.account_id
        # unlike W0's bare list, tickets arrive wrapped in an {"items": [...]} envelope
        return {"items": self.tickets}

    def open_ticket(self, ticket_id: str, queue: str) -> dict:
        return {"opened": {"id": ticket_id, "queue": queue}}

    # -- planted trace generator ---------------------------------------------
    def generate_episodes(self, n: int = 3, capture_id: str = "wb") -> list:
        sink = ListTraceSink()
        for i in range(n):
            # the request names which ticket to open, so the choice varies with
            # the episode (like W1) — otherwise the declared residual is unfounded.
            idx = (self.seed + i) % len(self.tickets)
            steps = [
                store(act(self.lookup_customer, email=ref("email")), "account"),
                store(act(self.list_tickets, account_id=ref("account.id")), "tickets"),
                predict("request, tickets -> ticket_index", id="choose_ticket"),
                store(act(self.open_ticket,
                          ticket_id=ref(f"tickets.items[{idx}].id"),
                          queue=ref(f"tickets.items[{idx}].queue")), "ticket"),
            ]
            root("support").do(seq(*steps)).run(
                trace_sink=sink, model=ScriptedModel(str(idx)),
                episode_id=f"ep_{i}", capture_id=capture_id,
                email=f"user{i}@x.com", request=f"open a ticket about issue {idx}")
            sink.events.append(TraceEvent.new(
                kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
                capture_id=capture_id, episode_id=f"ep_{i}", payload={"verdict": "success"}))
        return segment_episodes(sink.events)

    def ground_truth(self) -> dict[str, Any]:
        return ground_truth_b(self)


def ground_truth_b(world: WorldB) -> dict[str, Any]:
    """Expected refs, inputs, capabilities and residual for world B."""
    return {
        # the id is derived from the lookup; both write args are copied from the
        # chosen element, so their indices generalize to the model's decision.
        "refs": [
            "account.id",
            "tickets.items[$ticket_index].id",
            "tickets.items[$ticket_index].queue",
        ],
        "inputs": ["email", "request"],
        "capabilities": ["lookup_customer", "list_tickets", "open_ticket"],
        "completion": "open_ticket",
        "target_index_range": (0, len(world.tickets) - 1),
        "traps": [],
        "residual": {
            "signature": "choose_ticket",
            "deciding_feature": "request",
            "candidate_list": "tickets",
            "choice_ref": "$ticket_index",
        },
    }


__all__ = ["WorldB", "ground_truth_b"]
