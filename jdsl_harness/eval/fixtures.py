"""Explicit deterministic A4/A5 development fixtures, never model-quality evidence.

These artifacts exist to test the comparison pipeline offline. They are ordinary
handwritten/generated-source-shaped programs operating on public caller input and
observed tool results. Live experiments must instead supply their own reviewed
construction artifacts and complete teacher/review/repair cost ledgers.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from jdsl import act, guard, predict, ref, root, sel, seq, store
from jdsl.package.manifest import ToolContract
from jdsl_harness.eval.comparison import (
    ComparisonFamily,
    ConstructionSupply,
    freeze_authored_package,
)
from jdsl_harness.eval.generated import GeneratedArtifact

A5_SOURCE = '''def run(inputs):
    support = "ticket" in inputs["request"].lower()
    if support:
        owner = tools.call("lookup_customer", {"email": inputs["email"]})
        candidates = tools.call("list_tickets", {"account_id": owner["id"]})
        envelope = candidates.get("items") if isinstance(candidates, dict) else candidates
    else:
        owner = tools.call("lookup", {"email": inputs["email"]})
        candidates = tools.call("list_orders", {"customer_id": owner["id"]})
        envelope = candidates
    if not isinstance(envelope, list):
        return {"status": "abstained", "reason": "invalid observed candidates", "state": {}}
    selected = infer(inputs["request"], candidates)
    if not isinstance(selected, dict) or "error" in selected or "id" not in selected:
        return {"status": "abstained", "reason": "no observed target selected", "state": {}}
    if support:
        queue = selected.get("queue")
        if not isinstance(queue, str):
            return {"status": "abstained", "reason": "missing observed queue", "state": {}}
        result = tools.call("open_ticket", {"ticket_id": selected["id"], "queue": queue})
        if not isinstance(result, dict) or result.get("refused"):
            return {"status": "failure", "reason": "ticket effect was refused", "state": {}}
        return {"status": "complete", "state": {"ticket": result}}
    order = tools.call("get_order", {"order_id": selected["id"]})
    if not isinstance(order, dict) or "id" not in order:
        return {"status": "abstained", "reason": "target read failed", "state": {}}
    if order.get("status") != "pending":
        return {"status": "abstained", "reason": "observed order is non-pending", "state": {"order": order}}
    cancellation = tools.call("cancel_order", {"order_id": order["id"]})
    if isinstance(cancellation, dict) and cancellation.get("error") == "ValueError: unknown capability 'cancel_order'":
        return {"status": "complete", "state": {"order": order}}
    if not isinstance(cancellation, dict) or cancellation.get("refused"):
        return {"status": "abstained", "reason": "host refused effect",
                "state": {"order": order, "cancellation": cancellation}}
    return {"status": "complete",
            "state": {"order": order, "cancellation": cancellation}}
'''


def _dummy(**kwargs: Any) -> None:
    return None


def authored_workflow(family: ComparisonFamily) -> Any:
    """Create an explicit authored tree; only specified public worlds are supported."""
    if family.world in {"w0", "w1", "w2"}:
        def lookup(email: str) -> None: return None
        def list_orders(customer_id: str) -> None: return None
        def get_order(order_id: str) -> None: return None
        def cancel_order(order_id: str) -> None: return None
        if family.world in {"w0", "w1"}:
            return root(f"a4-{family.world}").do(seq(
                store(act(lookup, email=ref("email")), "customer"),
                store(act(list_orders, customer_id=ref("customer.id")), "orders"),
                predict("request, orders -> selected_index", id="resolve_target"),
                store(act(get_order, order_id=ref("orders[$selected_index].id")), "order")))
        return root(f"a4-{family.world}").do(sel(
            seq(
                store(act(lookup, email=ref("email")), "customer"),
                store(act(list_orders, customer_id=ref("customer.id")), "orders"),
                predict("request, orders -> selected_index", id="resolve_target"),
                store(act(get_order, order_id=ref("orders[$selected_index].id")), "order"),
                guard({"eq": [{"ref": "order.status"}, {"const": "pending"}]}),
                store(act(cancel_order, order_id=ref("order.id")), "cancellation"))))
    if family.world == "wb":
        def lookup_customer(email: str) -> None: return None
        def list_tickets(account_id: str) -> None: return None
        def open_ticket(ticket_id: str, queue: str) -> None: return None
        return root("a4-wb").do(seq(
            store(act(lookup_customer, email=ref("email")), "account"),
            store(act(list_tickets, account_id=ref("account.id")), "tickets"),
            predict("request, tickets -> selected_index", id="resolve_target"),
            store(act(open_ticket, ticket_id=ref("tickets.items[$selected_index].id"),
                      queue=ref("tickets.items[$selected_index].queue")), "ticket")))
    raise ValueError(f"A4 development fixture is unsupported for {family.world}")


def offline_supply(families: list[ComparisonFamily], *, evidence: dict[str, str],
                   directory: str | Path) -> ConstructionSupply:
    """Build only fully supported offline A4/A5 fixtures; others stay unexecuted."""
    supply = ConstructionSupply()
    for family in families:
        source = GeneratedArtifact(family.world, A5_SOURCE, evidence[family.family_id], metadata={
            "fixture": "deterministic_offline_only", "teacher_usage": "not_measured",
            "world": family.world, "inferred_residuals": family.infer_residuals,
            "inferred_guards": family.infer_guards})
        supply.generated[family.family_id] = source
        if family.world not in {"w0", "w1", "w2", "wb"}:
            continue
        names = ["lookup", "list_orders", "get_order"] + (["cancel_order"] if family.world == "w2" else [])
        if family.world == "wb":
            names = ["lookup_customer", "list_tickets", "open_ticket"]
        contracts = {name: ToolContract(name) for name in names}
        supply.authored[family.family_id] = freeze_authored_package(
            authored_workflow(family), tools=contracts, family=family.world,
            evidence_digest=evidence[family.family_id], directory=directory,
            required_capabilities=names)
    return supply


__all__ = ["A5_SOURCE", "authored_workflow", "offline_supply"]


def host_order_episodes(seed: int = 1, n: int = 3):
    """Capture the selected order as a literal, as a host tool adapter does."""
    from copy import deepcopy

    from jdsl import EventKind, ListTraceSink, TraceEvent, act, ref, root, segment_episodes, seq, store
    from jdsl_harness.eval.world import get_world

    world = get_world("w1", seed=seed)
    sink = ListTraceSink()
    for i in range(n):
        identity = {"capture_id": "w1_host", "episode_id": f"ep_{i}"}
        orders = world.case_orders(i)
        selected = next(row["id"] for row in orders if row["status"] == "pending")
        sink.events.append(TraceEvent.new(
            kind=EventKind.USER_MESSAGE, actor="user", payload={"text": world.request_for(i)}, **identity,
        ))

        def list_orders(customer_id, _rows=orders):
            return deepcopy(_rows)

        def get_order(order_id, _rows=orders):
            return next(row for row in _rows if row["id"] == order_id)

        root("w1").do(seq(
            store(act(world.lookup, email=ref("email")), "customer"),
            store(act(list_orders, customer_id=ref("customer.id")), "orders"),
            store(act(get_order, order_id=selected), "order"),
        )).run(trace_sink=sink, model=None, email=f"c{i}@x.com", **identity)
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment", payload={"verdict": "success"}, **identity,
        ))
    return segment_episodes(sink.events)
