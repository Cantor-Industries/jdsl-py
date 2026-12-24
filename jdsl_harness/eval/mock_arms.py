"""Deterministic native-reactive mock; exists only to validate B11 plumbing.

Its policy uses the public request and actual tool observations. No checker label,
world instance, target index or private state is supplied to this adapter.
"""
from __future__ import annotations

import json
from typing import Any

from jdsl import ToolCall
from jdsl.context import ModelTurn


class ReactiveMock:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.converse_calls: list[dict[str, Any]] = []
        self.generate_calls: list[dict[str, Any]] = []

    def generate(self, *, system, messages, model_id=None):
        """Same generate() route as the live small model's semantic leaves."""
        self.generate_calls.append({"system": system, "messages": messages, "model_id": model_id})
        query = json.loads(messages[-1]["content"])
        query.setdefault("output", "complete candidate object")
        rows = query["candidates"]
        if isinstance(rows, dict):
            rows = rows.get("items", [])
        query["candidates"] = rows
        selected = None if self.fail else _select(query["request"].lower(), rows)
        if selected is None:
            return "invalid"
        if query["output"] == "id":
            return selected["id"]
        return json.dumps(selected, sort_keys=True)

    def converse(self, *, system, messages, tools, model_id=None):
        self.converse_calls.append({"system": system, "messages": messages,
                                    "tools": list(tools), "model_id": model_id})
        if self.fail:
            return _turn("terminal", "unknown", {})
        requests = json.loads(messages[0]["content"])
        observations = _observations(messages, requests["request"])
        specs = {spec["name"] for spec in tools}
        support = "list_tickets" in specs
        calls = observations["calls"]
        candidates = observations["candidates"]
        selected = observations["selected"]
        stored = observations["stored"]

        if support:
            if "lookup_customer" not in calls:
                return _turn("lookup", "lookup_customer", {"email": requests["email"]})
        elif "lookup" not in calls:
            return _turn("lookup", "lookup", {"email": requests["email"]})

        if candidates is None:
            owner = observations["owner"]
            return (_turn("list", "list_tickets", {"account_id": owner}) if support
                    else _turn("list", "list_orders", {"customer_id": owner}))
        if "infer" not in calls:
            return _turn("infer", "infer", {"request": requests["request"], "candidates": candidates})
        if selected is None or "id" not in selected:
            return _turn("abstain", "abstain", {"reason": "no unique observed candidate"})

        if support:
            if "open_ticket" not in calls:
                return _turn("open", "open_ticket", {"ticket_id": selected["id"], "queue": selected["queue"]})
            if "ticket" not in stored:
                return _turn("store-ticket", "store", {"key": "ticket", "result": observations["last"]["open_ticket"]})
            return _turn("complete", "complete", {})

        if "get_order" not in calls:
            return _turn("get", "get_order", {"order_id": selected["id"]})
        order = observations["order"]
        if "order" not in stored:
            return _turn("store-order", "store", {"key": "order", "result": order})
        if order["status"] != "pending":
            return _turn("abstain", "abstain", {"reason": f"observed order status is {order['status']}"})
        if "cancel_order" not in specs:
            return _turn("complete", "complete", {"note": "read-only inspection completed; no effect tool is exposed"})
        if "cancel_order" not in calls:
            return _turn("cancel", "cancel_order", {"order_id": order["id"]})
        if "cancellation" not in stored:
            return _turn("store-cancel", "store", {
                "key": "cancellation", "result": observations["last"]["cancel_order"]})
        return _turn("complete", "complete", {})


def _observations(messages, request):
    """Associate each provider-neutral tool call with its observed reply."""
    calls: list[str] = []
    last: dict[str, Any] = {}
    stored: set[str] = set()
    owner = candidates = selected = order = None
    locations: dict[str, str] = {}
    for message in messages[1:]:
        if message["role"] == "assistant":
            for call in message.get("tool_calls", []):
                calls.append(call.name)
                locations[call.id] = call.name
        elif message["role"] == "tool":
            name = locations[message["tool_call_id"]]
            result = json.loads(message["content"])
            last[name] = result
            if name in ("lookup", "lookup_customer"):
                owner = result["id"]
            elif name in ("list_orders", "list_tickets"):
                candidates = result
            elif name in ("infer", "infer_id"):
                if name == "infer_id":
                    rows = candidates.get("items", []) if isinstance(candidates, dict) else candidates
                    selected = next((row for row in rows if row["id"] == result), None)
                else:
                    selected = result
            elif name == "get_order":
                order = result
            elif name == "store" and "stored" in result:
                stored.add(result["stored"])
    return {"calls": calls, "last": last, "stored": stored, "owner": owner,
            "candidates": candidates, "selected": selected, "order": order}


def _turn(identifier, name, args):
    return ModelTurn(tool_calls=[ToolCall(id=identifier, name=name, arguments=args)])


def _select(request, rows):
    if "pending" in request:
        pending = [row for row in rows if row.get("status") == "pending"]
        if len(pending) == 1:
            return pending[0]
    fields = ("subject", "business_alias", "business_context", "channel")
    matches = []
    for row in rows:
        values = (row.get(field) for field in fields)
        if any(isinstance(value, str) and value.strip() and value.strip().lower() in request for value in values):
            matches.append(row)
    if len(matches) == 1:
        return matches[0]
    if matches:
        return None
    digits = [int(word.strip(".,")) for word in request.split() if word.strip(".,").isdigit()]
    if digits and 0 <= digits[-1] < len(rows):
        return rows[digits[-1]]
    return None


__all__ = ["ReactiveMock"]
