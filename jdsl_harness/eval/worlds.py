"""P23: Minimal world generator W0 — linear chain, ground truth (Track C).

A seeded synthetic environment (lookup -> list_orders -> get_order) with planted
dataflow structure and uniform target position. Track C options add coincidence
traps (P27), a residual decision over a candidate list (P28), and a policy guard
(P29); each option is reflected in `ground_truth` so the scorer can tell a real
dataflow reference from a coincidence.
"""

from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field, replace
from typing import Any

from jdsl import act, predict, ref, root, seq, store
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.eval.scripted import ScriptedModel


@dataclass
class WorldW0:
    """Tiny retail-style world with deterministic structure."""
    key = "w0"
    seed: int
    customer_id: str = field(init=False)
    orders: list[dict] = field(init=False)
    target_index: int = field(init=False)  # uniform over valid positions
    trap_value: str = field(init=False)    # P27: unrelated value equal to a real one
    # Track C option flags (P27–P29)
    coincidence_trap: bool = False  # P27
    residual_decision: bool = False  # P28
    policy_guard: bool = False       # P29

    def __post_init__(self) -> None:
        rng = random.Random(self.seed)
        self.customer_id = f"U{self.seed:03d}"
        # Planted: 2 orders; target position uniform over 0,1
        self.target_index = rng.randint(0, 1)
        self.orders = [
            {"id": f"#W{self.seed}0", "status": "pending"},
            {"id": f"#W{self.seed}1", "status": "shipped"},
        ]
        # P27: this value coincides with the customer id but is *not* derived
        # from the lookup result. A compiler that emits a ref for it is wrong.
        self.trap_value = self.customer_id

    # -- residual intent (P28) -------------------------------------------------
    def residual_index(self, episode_index: int = 0) -> int:
        """The row the user's request selects in one case, derived from the data.

        The intent is "the order that is still pending", so the answer is whichever
        row carries `status == "pending"` in *that case*. A world whose data does
        not contain exactly one such row raises rather than silently choosing a
        position: an intent that does not identify a row makes the task
        unanswerable, which is the defect this replaced.
        """
        rows = self.case_orders(episode_index)
        pending = [i for i, row in enumerate(rows) if row.get("status") == "pending"]
        if len(pending) != 1:
            raise ValueError(
                "the residual intent 'the order still pending' does not identify a "
                f"single row: {[r.get('status') for r in rows]}")
        return pending[0]

    def case_orders(self, episode_index: int = 0) -> list[dict]:
        """The candidate list for one case (episode). Base world: one fixed list."""
        return self.orders

    def request_for(self, episode_index: int = 0) -> str:
        """The user's ask. States the *intent*, never a position or an id.

        Identical across episodes and seeds: a request that changed with the run id
        would be noise, and one that named the row would leak the answer.
        """
        return "please cancel the order that is still pending"

    # -- World protocol: worlds are self-describing ------------
    def generate_episodes(self, n: int = 3, capture_id: str | None = None) -> list:
        return generate_episodes(self, n=n, capture_id=capture_id or self.key)

    def ground_truth(self) -> dict[str, Any]:
        return ground_truth(self)

    # -- tools ----------------------------------------------------------------
    def lookup(self, email: str) -> dict:
        return {"id": self.customer_id, "email": email}

    def list_orders(self, customer_id: str) -> list[dict]:
        assert customer_id == self.customer_id
        return self.orders

    def get_order(self, order_id: str) -> dict:
        return next(o for o in self.orders if o["id"] == order_id)

    def notify(self, reference: str) -> dict:
        """P27: takes a literal reference that happens to equal the customer id."""
        return {"notified": reference}

    def cancel_order(self, order_id: str) -> dict:
        """P29: the action is only permitted while the order is *still pending*.

        The policy is a fact about the order, read from the world's own data, not
        about what the caller says. An earlier version took the status as an
        argument, which made the "policy" a restatement of the caller's claim: a
        caller who asserted `pending` could cancel a shipped order, and a caller who
        asserted anything else was refused even when the order was pending. A guard
        learned from that capture is a guard over the request, not over the state.
        """
        order = next((o for o in self.orders if o["id"] == order_id), None)
        if order is None:
            return {"refused": True, "reason": f"no such order {order_id}"}
        if order["status"] != "pending":
            return {"refused": True, "reason": f"order status {order['status']}"}
        return {"cancelled": True, "order_id": order_id}


def residual_choice(world: WorldW0, episode_index: int = 0) -> int:
    """P28: the row the user's request selects in one episode's case.

    This used to be `(seed + episode_index) % len(orders)` -- a position with no
    observable cause. The request could only ever state that position (leaking the
    answer) or state nothing (making the task unanswerable). It now reads the
    intent the request names against that episode's candidate data, so the choice is
    reproducible from the data and is always the row the feature identifies.
    """
    return world.residual_index(episode_index)


def _verdict(sink: ListTraceSink, capture_id: str, episode_id: str,
             verdict: str = "success") -> None:
    sink.events.append(TraceEvent.new(
        kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
        capture_id=capture_id, episode_id=episode_id, payload={"verdict": verdict}))


def _generate_chain(world: WorldW0, n: int, capture_id: str) -> list:
    """Oracle teacher for the linear chain, honouring the trap/residual flags."""
    sink = ListTraceSink()
    residual = getattr(world, "residual_decision", False)
    for i in range(n):
        env = world
        # W1 selects by the intent the request names, against this case's data;
        # W0 uses the planted index and a fixed list.
        idx = residual_choice(world, i) if residual else world.target_index
        request = world.request_for(i) if residual else f"cancel order {idx}"
        # Each episode is a *case*: for a residual world the candidate list is laid
        # out per case, so the pending row moves and the chosen value varies. The
        # intent is identical in every case; only the data differs. A closure keeps
        # the world itself untouched, so the checker and truth still see one world.
        orders = world.case_orders(i) if residual else world.orders

        def list_orders(customer_id, _rows=orders):     # noqa: ARG001 - tool signature
            return copy.deepcopy(_rows)

        def get_order(order_id, _rows=orders):
            return next(o for o in _rows if o["id"] == order_id)

        steps = [
            store(act(env.lookup, email=ref("email")), "customer"),
            store(act(list_orders, customer_id=ref("customer.id")), "orders"),
            predict("request, orders -> selected_index", id="resolve_target"),
            store(act(get_order, order_id=ref(f"orders[{idx}].id")), "order"),
        ]
        if world.coincidence_trap:
            # P27: a literal that coincides with customer.id but is unrelated.
            steps.append(store(act(env.notify, reference=world.trap_value), "notification"))
        root("w0").do(seq(*steps)).run(
            trace_sink=sink, model=ScriptedModel(str(idx)),
            episode_id=f"ep_{i}", capture_id=capture_id,
            email=f"c{i}@x.com", customer_id=env.customer_id,
            request=request, status="pending")
        _verdict(sink, capture_id, f"ep_{i}")
    return segment_episodes(sink.events)


def _generate_guard(world: WorldW0, n: int, capture_id: str) -> list:
    """P29: allowed and refused episodes that differ in the *order's* state.

    The refusal has to come from the data, so each case lays out its own orders and
    the policy holds or not depending on the row the effect would touch. The caller
    supplies only `email` and `request`; it does not assert the order's status, and
    cannot make a shipped order cancellable by claiming otherwise.
    """
    sink = ListTraceSink()
    for i in range(n):
        env = world
        idx = world.target_index
        # Alternating cases: the fetched order is pending (allowed) or not (refused).
        orders = world.case_orders(i)
        target = orders[idx]

        def list_orders(customer_id, _rows=orders):     # noqa: ARG001 - tool signature
            return copy.deepcopy(_rows)

        def get_order(order_id, _rows=orders):
            return next(o for o in _rows if o["id"] == order_id)

        steps = [
            store(act(env.lookup, email=ref("email")), "customer"),
            store(act(list_orders, customer_id=ref("customer.id")), "orders"),
            store(act(get_order, order_id=ref(f"orders[{idx}].id")), "order"),
        ]
        if target["status"] == "pending":
            # The oracle only acts when the order's own state permits it.
            steps.append(store(
                act(env.cancel_order, order_id=ref("order.id")), "cancellation"))
        root("w0").do(seq(*steps)).run(
            trace_sink=sink, model=ScriptedModel("0"),
            episode_id=f"ep_{i}", capture_id=capture_id,
            email=f"c{i}@x.com", customer_id=env.customer_id,
            request="cancel my order")
        # A refusal that honours the policy is still a successful episode.
        _verdict(sink, capture_id, f"ep_{i}", "success")
    return segment_episodes(sink.events)


def generate_episodes(world: WorldW0, n: int = 3, capture_id: str = "w0") -> list:
    """Run the scripted oracle teacher over the world; return normalized episodes.

    Dispatches on the world options so `WorldW1` / `WorldW2` and the bare flags
    produce the generator they name (P27–P29)."""
    if getattr(world, "policy_guard", False):
        return _generate_guard(world, n, capture_id)
    return _generate_chain(world, n, capture_id)


def ground_truth(world: WorldW0) -> dict[str, Any]:
    """Expected refs, inputs, capabilities and planted traps for the world."""
    gt: dict[str, Any] = {
        "refs": ["customer.id", "orders[$selected_index].id"],
        "inputs": ["email", "request"],
        "capabilities": ["lookup", "list_orders", "get_order"],
        "target_index_range": (0, len(world.orders) - 1),
        "traps": [],
    }
    if world.coincidence_trap:
        gt["capabilities"] = [*gt["capabilities"], "notify"]
        # P27: explicitly labelled "not a ref" so the scorer counts a compiled
        # reference into this slot as spurious.
        gt["traps"] = [{
            "tool": "notify", "arg": "reference", "value": world.trap_value,
            "note": "not a ref",
        }]
    gt["completion"] = "get_order"
    if world.residual_decision:
        gt["residual"] = {
            "signature": "resolve_target",
            "deciding_feature": "request",
            "candidate_list": "orders",
            "choice_ref": "$selected_index",
        }
    if world.policy_guard:
        gt["completion"] = "cancel_order"
        gt["capabilities"] = [*gt["capabilities"], "cancel_order"]
        # The caller supplies no policy field: the order's status decides, and it is
        # read from the data the package fetches.
        gt["refs"] = ["customer.id", f"orders[{world.target_index}].id",
                      "order.id", "order.status"]
        gt["guard"] = {
            "predicate": "order.status == 'pending'",
            "allowed_tool": "cancel_order",
            "status_ref": "order.status",
        }
    return gt


def generate_with_trap(world: WorldW0, n: int = 3, capture_id: str = "w0_trap") -> list:
    """P27: episodes with a coincident unrelated constant (trap)."""
    return _generate_chain(replace(world, coincidence_trap=True), n, capture_id)


def generate_with_residual(world: WorldW0, n: int = 3, capture_id: str = "w0_res") -> list:
    """P28: episodes with a residual decision (variable choice)."""
    return _generate_chain(replace(world, residual_decision=True), n, capture_id)


def generate_with_guard(world: WorldW0, n: int = 3, capture_id: str = "w0_guard") -> list:
    """P29: episodes where the action is allowed only under a planted predicate."""
    return _generate_guard(replace(world, policy_guard=True), n, capture_id)


class WorldW1(WorldW0):
    """P28: Residual decision world (variable choice).

    The chosen row is identified by a *feature* (it is the only pending order), not
    by position, and the user's request names that feature. Each episode is a
    different case -- the pending order sits at a different position -- so the
    chosen value varies across episodes (which is what makes the selection a real
    decision rather than a constant) while the intent stays the same. The request
    never states a position or an id, so answering it requires reading the data.

    Earlier versions chose by `(seed + episode) % n`. That was noise with no
    observable cause: the request either had to spell out the position (leaking the
    answer) or could not determine the row at all.
    """
    key = "w1"

    def __post_init__(self) -> None:
        super().__post_init__()
        self.residual_decision = True
        # Episode 0's case: put the pending order at a seed-derived position. Later
        # episodes move it via `case_orders`, so the choice varies run to run.
        self.orders = self.case_orders(0)
        # The world's target *is* the intent's answer, so the checker, the truth
        # and the scorer agree with the data rather than with a stale rng draw.
        self.target_index = self.residual_index(0)

    def case_orders(self, episode_index: int = 0) -> list[dict]:
        """The candidate list for one episode: the pending row at a varying place.

        Identities stay stable (`#W<seed>0`, `#W<seed>1`); only which one is still
        pending changes, and only as a function of the case, so the intent "the
        order that is still pending" always has exactly one answer. The same intent
        applied to differently-arranged cases is what makes the selection a
        decision rather than a constant.
        """
        ids = [f"#W{self.seed}0", f"#W{self.seed}1"]
        pending_at = (self.seed + episode_index) % len(ids)
        return [{"id": oid, "status": "pending" if i == pending_at else "shipped"}
                for i, oid in enumerate(ids)]


class WorldW2(WorldW0):
    """P29: policy guard world — the effect is permitted only while the order is
    pending, and *the order's own status* is what decides.

    The other order is always a non-pending one, so a package that fetches the wrong
    row also cancels the wrong thing; the policy is not confounded with the target.
    """
    key = "w2"

    def __post_init__(self) -> None:
        super().__post_init__()
        self.policy_guard = True
        self.orders = self.fresh_case_orders()
        self.target_index = 0

    def case_orders(self, episode_index: int = 0) -> list[dict]:
        """One training episode's orders: alternating, and *starting allowed*.

        Alternation guarantees the capture contains both branches. Starting from the
        allowed branch keeps the effect in the modal skeleton for any capture length:
        a capture whose majority is "refused" would compile no effect at all, and the
        guard question would then be unaskable. Choosing the branch by majority is the
        separate defect recorded for B08 T2.
        """
        status = "pending" if episode_index % 2 == 0 else "shipped"
        return self._orders_with_target(status)

    def fresh_case_orders(self) -> list[dict]:
        """A *fresh* case's orders, decided by the seed.

        Kept separate from the training layout so a fresh case is sometimes allowed
        and sometimes denied. It is an independent instance, not episode 0 of the
        capture, so it does not have to match `case_orders(0)`.
        """
        status = "pending" if self.seed % 2 == 0 else "shipped"
        return self._orders_with_target(status)

    def _orders_with_target(self, status: str) -> list[dict]:
        """The target row at index 0 with `status`, and a non-pending row beside it."""
        other = "shipped" if status == "pending" else "pending"
        return [{"id": f"#W{self.seed}0", "status": status},
                {"id": f"#W{self.seed}1", "status": other}]


__all__ = [
    "WorldW0", "WorldW1", "WorldW2", "generate_episodes", "generate_with_trap",
    "generate_with_residual", "generate_with_guard", "ground_truth",
    "residual_choice",
]
