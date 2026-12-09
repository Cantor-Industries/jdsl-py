"""P33: held-out replay report — compile on train, replay out-of-sample."""

from __future__ import annotations

import hashlib
import random

from jdsl import act, predict, ref, root, seq, store
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.compiler import compile_behavior, normalize_all, split_episodes
from jdsl_harness.eval.worlds import WorldW1, generate_episodes

# -- split determinism ----------------------------------------------------------


def _world_episodes(n: int, capture_id: str = "hold") -> list:
    return generate_episodes(WorldW1(seed=7), n=n, capture_id=capture_id)


def test_split_is_deterministic_and_order_independent():
    episodes = normalize_all(_world_episodes(6))
    train_a, held_a = split_episodes(episodes, 0.33)
    train_b, held_b = split_episodes(episodes, 0.33)
    assert [e.episode_id for e in train_a] == [e.episode_id for e in train_b]
    assert [e.episode_id for e in held_a] == [e.episode_id for e in held_b]
    # same split regardless of input order — a pure function of episode ids
    shuffled = list(episodes)
    random.Random(0).shuffle(shuffled)
    train_c, held_c = split_episodes(shuffled, 0.33)
    assert sorted(e.episode_id for e in train_c) == sorted(e.episode_id for e in train_a)
    assert sorted(e.episode_id for e in held_c) == sorted(e.episode_id for e in held_a)
    # disjoint and exhaustive
    all_ids = sorted(e.episode_id for e in train_a + held_a)
    assert all_ids == sorted(e.episode_id for e in episodes)
    assert not (set(e.episode_id for e in train_a) & set(e.episode_id for e in held_a))


def test_split_rejects_degenerate_fractions():
    episodes = normalize_all(_world_episodes(2))
    for bad in (0.0, 1.0, -0.1, 1.5):
        try:
            split_episodes(episodes, bad)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for held_out_fraction={bad}")


# -- held-out report fields -----------------------------------------------------


def test_held_out_report_fields_present_when_requested():
    episodes = _world_episodes(8)
    result = compile_behavior(episodes, name="holdout", held_out_fraction=0.33)
    train_ids = {e.episode_id for e in result.normalized}
    held_ids = {e.episode_id for e in result.held_out}
    assert train_ids and held_ids and not (train_ids & held_ids)
    assert len(train_ids) + len(held_ids) == len(episodes)

    report = result.report()
    assert "held_out" in report
    assert report["held_out"]["episodes"] == len(held_ids)
    assert report["held_out"]["structural_ok"] is True
    assert report["held_out"]["replay_checks"] > 0
    # B03: no failure in the held-out replay either; unknowns (e.g. caller inputs)
    # are counted separately, not folded into "passed".
    assert report["held_out"]["counts"]["failed"] == 0
    assert report["held_out"]["checked_fraction"] <= 1.0
    # the train-side verification has no failures and is not rejected
    assert result.verification.counts()["failed"] == 0
    assert result.verification.ok


def test_default_compile_has_no_held_out_section():
    """No change to the default package output without the flag."""
    episodes = _world_episodes(3)
    result = compile_behavior(episodes, name="default")
    assert result.held_out == []
    assert result.held_out_verification is None
    assert "held_out" not in result.report()


# -- a seeded coincidence that only held-out replay catches ---------------------


class _Retail:
    """Minimal chain environment with a notify tool used as the trap slot."""

    def __init__(self, customer_id: str, orders: list[dict]) -> None:
        self.customer_id = customer_id
        self.orders = orders

    def lookup(self, email: str) -> dict:
        return {"id": self.customer_id, "email": email}

    def list_orders(self, customer_id: str) -> list[dict]:
        return self.orders

    def get_order(self, order_id: str) -> dict:
        return next(o for o in self.orders if o["id"] == order_id)

    def notify(self, reference: str) -> dict:
        return {"notified": reference}


def _capture(ids_refs: list[tuple[str, str]]) -> list:
    """Chain traces (§46 style). `notify.reference` is caller-chosen per episode:
    when it coincidentally equals the customer id, lineage reads customer.id."""
    sink = ListTraceSink()
    for i, (eid, reference) in enumerate(ids_refs):
        cid = f"U{i}"
        orders = [{"id": f"#W{i}0", "status": "shipped"}, {"id": f"#W{i}1", "status": "pending"}]
        env = _Retail(cid, orders)
        from test.conftest import FakeModel
        steps = [
            store(act(env.lookup, email=ref("email")), "customer"),
            store(act(env.list_orders, customer_id=ref("customer.id")), "orders"),
            predict("request, orders -> selected_index", id="resolve_target"),
            store(act(env.get_order, order_id=f"#W{i}1"), "order"),
            store(act(env.notify, reference=reference), "notification"),
        ]
        root("cancel").do(seq(*steps)).run(
            trace_sink=sink, model=FakeModel("1"), episode_id=eid, capture_id="cap_hold",
            email=f"c{i}@x.com", customer_id=cid, target_order_id=f"#W{i}1",
            request="cancel my order")
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="cap_hold", episode_id=eid, payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def _pick_ids(n_train: int, n_held: int, fraction: float = 0.33) -> tuple[list[str], list[str]]:
    """Choose episode ids that the deterministic split puts in each bucket."""
    threshold = fraction * 0xFF
    train: list[str] = []
    held: list[str] = []
    i = 0
    while len(train) < n_train or len(held) < n_held:
        eid = f"cand_{i}"
        bucket = held if hashlib.sha256(eid.encode()).digest()[0] <= threshold else train
        if len(bucket) < (n_train if bucket is train else n_held):
            bucket.append(eid)
        i += 1
    return train, held


def test_seeded_coincidence_passes_train_replay_fails_held_out():
    """D3/D5 shape: three train episodes where notify.reference coincides with
    customer.id (support 3 -> verified ref). It replays clean in-sample, but the
    held-out episode's reference is unrelated — the ref now resolves to the wrong
    value, which only out-of-sample replay exposes."""
    train_ids, held_ids = _pick_ids(3, 1)
    ids_refs = [(eid, f"U{i}") for i, eid in enumerate(train_ids)]
    ids_refs += [(eid, "z9-not-a-customer") for eid in held_ids]

    episodes = _capture(ids_refs)
    result = compile_behavior(episodes, name="coincidence", held_out_fraction=0.33)

    # did the split actually cooperate?
    assert {e.episode_id for e in result.normalized} == set(train_ids)
    assert {e.episode_id for e in result.held_out} == set(held_ids)

    # the coincidence was compiled as a ref (customer.id) — support 3, clean train
    from jdsl.ir.schema import IRAction
    actions = {n.tool: n for n in result.compiled.ir.walk() if isinstance(n, IRAction)}
    assert actions["notify"].arguments["reference"] == {"ref": "customer.id"}
    assert result.verification.ok
    assert result.verification.counts()["failed"] == 0  # in-sample has no failures

    # held-out replay exposes it
    held = result.report()["held_out"]
    assert held["replay_checks"] > 0
    assert held["counts"]["failed"] > 0
    assert held["confirmed_fraction"] < 1.0
    assert any("notify" in p and "customer.id" in p for p in held["problems"])
