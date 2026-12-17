"""P48: per-run budgets checked before dispatch, bounded retries, and timeout
effect-uncertainty.

A budget is a *pre-dispatch* gate: when a model, tool, effect or wall clock
allowance is exhausted, the call is never dispatched. A timeout that abandons a
worker is not cancellation, so an effectful subtree that overruns records an
uncertain effect rather than pretending nothing happened.
"""
from __future__ import annotations

import threading
import time

import pytest

from jdsl import (
    EventKind,
    ListTraceSink,
    ModelTurn,
    RunBudget,
    RunContext,
    Status,
    ToolCall,
    act,
    predict,
    react,
    repeat,
    root,
    seq,
    timeout,
    tool,
)
from jdsl.package import ToolEffects
from jdsl.tree import Action


def test_tool_budget_stops_a_loop_before_dispatch():
    calls: list[int] = []

    def bump() -> int:
        calls.append(1)
        return len(calls)

    node = repeat(act(bump), max=5)
    sink = ListTraceSink()
    ctx = RunContext(budget=RunBudget(max_tool_calls=2), trace_sink=sink)
    assert node.tick(ctx) is Status.FAILURE
    assert calls == [1, 1]
    assert ctx.tool_calls == 2
    assert ctx.budget_exceeded == "max_tool_calls"
    exhausted = [e for e in sink.events if e.kind == EventKind.BUDGET_EXHAUSTED]
    assert len(exhausted) == 1
    assert exhausted[0].payload["category"] == "tool"
    assert exhausted[0].payload["reason"] == "max_tool_calls"


def test_root_run_accepts_budget_limits_and_records_failure_status():
    calls: list[int] = []

    def bump() -> int:
        calls.append(1)
        return len(calls)

    skill = root("budgeted").do(repeat(act(bump), max=4))
    ctx = skill.run(max_tool_calls=1)
    assert calls == [1]
    assert ctx.status is Status.FAILURE
    assert ctx.budget_exceeded == "max_tool_calls"


def test_model_budget_is_checked_before_generate(fake_model):
    model = fake_model("one", "two")
    # Two predict leaves in sequence would call the model twice without a budget.
    node = seq(predict("q -> a"), predict("q -> b"))
    sink = ListTraceSink()
    ctx = RunContext(blackboard={"q": "?"}, model=model,
                     budget=RunBudget(max_model_calls=1), trace_sink=sink)
    assert node.tick(ctx) is Status.FAILURE
    assert len(model.calls) == 1
    assert "a" in ctx.blackboard
    assert "b" not in ctx.blackboard
    assert ctx.model_calls == 1
    assert ctx.budget_exceeded == "max_model_calls"
    assert any(e.kind == EventKind.BUDGET_EXHAUSTED and e.payload["category"] == "model"
               for e in sink.events)


def test_effect_budget_counts_only_effectful_actions_and_blocks_before_write():
    reads: list[int] = []
    writes: list[int] = []

    def read() -> str:
        reads.append(1)
        return "ok"

    def write() -> str:
        writes.append(1)
        return "written"

    read_action = Action(fn=read, effects=ToolEffects(read_only=True))
    write_action = Action(fn=write,
                          effects=ToolEffects(read_only=False, destructive=True,
                                              idempotent=False))
    node = seq(read_action, repeat(write_action, max=4))
    ctx = RunContext(budget=RunBudget(max_effect_calls=1, max_tool_calls=20))
    assert node.tick(ctx) is Status.FAILURE
    assert reads == [1]
    assert writes == [1]
    assert ctx.effect_calls == 1
    assert ctx.budget_exceeded == "max_effect_calls"


def test_wall_time_budget_is_checked_before_dispatch():
    calls: list[int] = []

    def tool_fn() -> None:
        calls.append(1)

    ctx = RunContext(budget=RunBudget(max_wall_seconds=1.0))
    ctx.started_at -= 5.0  # the run has already exceeded its wall-clock allowance
    assert act(tool_fn).tick(ctx) is Status.FAILURE
    assert calls == []
    assert ctx.budget_exceeded == "wall_time"


def test_model_output_ceiling_fails_closed_without_writing(fake_model):
    model = fake_model("x" * 1000)
    ctx = RunContext(blackboard={"q": "?"}, model=model,
                     budget=RunBudget(max_model_calls=1, max_output_chars=50))
    assert predict("q -> answer").tick(ctx) is Status.FAILURE
    assert "answer" not in ctx.blackboard
    assert ctx.budget_exceeded == "max_output_chars"


def test_tool_output_ceiling_fails_closed_without_storing():
    ctx = RunContext(budget=RunBudget(max_tool_calls=1, max_output_chars=20))
    node = act(lambda: "y" * 1000)
    node.store_as = "big"
    assert node.tick(ctx) is Status.FAILURE
    assert "big" not in ctx.blackboard
    assert ctx.budget_exceeded == "max_output_chars"


def test_react_respects_model_and_tool_budgets(fake_model):
    @tool
    def ping() -> str:
        return "pong"

    model = fake_model(turns=[
        ModelTurn(tool_calls=[ToolCall(id="1", name="ping", arguments={})]),
        ModelTurn(tool_calls=[ToolCall(id="2", name="ping", arguments={})]),
        ModelTurn(text="done"),
    ])
    ctx = RunContext(blackboard={"question": "?"}, model=model,
                     budget=RunBudget(max_model_calls=1, max_tool_calls=5))
    assert react("question -> answer", tools=[ping]).tick(ctx) is Status.FAILURE
    assert len(model.converse_calls) == 1
    assert "answer" not in ctx.blackboard
    assert ctx.budget_exceeded == "max_model_calls"

    model2 = fake_model(turns=[
        ModelTurn(tool_calls=[ToolCall(id="1", name="ping", arguments={})]),
        ModelTurn(text="done"),
    ])
    ctx2 = RunContext(blackboard={"question": "?"}, model=model2,
                      budget=RunBudget(max_model_calls=5, max_tool_calls=0))
    assert react("question -> answer", tools=[ping]).tick(ctx2) is Status.FAILURE
    assert len(model2.converse_calls) == 1
    assert ctx2.budget_exceeded == "max_tool_calls"


def test_timeout_abandonment_records_uncertain_effect():
    started = threading.Event()
    release = threading.Event()
    writes: list[int] = []

    def slow_write() -> str:
        started.set()
        release.wait(timeout=2)
        writes.append(1)
        return "wrote"

    node = timeout(Action(fn=slow_write,
                          effects=ToolEffects(read_only=False, destructive=True,
                                              idempotent=False)),
                   seconds=0.02)
    sink = ListTraceSink()
    ctx = RunContext(trace_sink=sink)
    assert node.tick(ctx) is Status.FAILURE
    # the worker was abandoned, not cancelled: it can still write after the timeout
    assert started.is_set()
    assert ctx.uncertain_effects, "an overrun effectful worker is not proof of no effect"
    assert ctx.uncertain_effects[0]["reason"] == "timeout_abandoned_worker"
    assert any(e.kind == EventKind.EFFECT_UNCERTAIN for e in sink.events)
    release.set()
    deadline = time.monotonic() + 1.0
    while not writes and time.monotonic() < deadline:
        time.sleep(0.005)
    assert writes == [1]


def test_timeout_does_not_record_uncertain_for_read_only_effect():
    release = threading.Event()

    def slow_read() -> str:
        release.wait(timeout=2)
        return "read"

    node = timeout(Action(fn=slow_read, effects=ToolEffects(read_only=True)), seconds=0.01)
    ctx = RunContext()
    assert node.tick(ctx) is Status.FAILURE
    assert ctx.uncertain_effects == []
    release.set()


# -- timeout before/after write, and effect-safe retries ----------------------

def test_timeout_after_write_still_records_uncertain_effect():
    release = threading.Event()
    writes: list[int] = []

    def write_then_hang() -> str:
        writes.append(1)
        release.wait(timeout=2)
        return "wrote"

    node = timeout(Action(fn=write_then_hang,
                          effects=ToolEffects(read_only=False, destructive=True,
                                              idempotent=False)), seconds=0.02)
    ctx = RunContext()
    assert node.tick(ctx) is Status.FAILURE
    assert writes == [1]  # the write committed even though the run saw FAILURE
    assert ctx.uncertain_effects[0]["reason"] == "timeout_abandoned_worker"
    release.set()


def test_timeout_before_write_does_not_claim_the_write_happened():
    release = threading.Event()
    writes: list[int] = []

    def hang_then_write() -> str:
        release.wait(timeout=2)
        writes.append(1)
        return "wrote"

    node = timeout(Action(fn=hang_then_write,
                          effects=ToolEffects(read_only=False, destructive=True,
                                              idempotent=False)), seconds=0.02)
    ctx = RunContext()
    assert node.tick(ctx) is Status.FAILURE
    assert writes == []  # not yet
    assert ctx.uncertain_effects  # but the abandoned worker may still write
    release.set()
    deadline = time.monotonic() + 1.0
    while not writes and time.monotonic() < deadline:
        time.sleep(0.005)
    assert writes == [1]


def test_bounded_retry_is_pre_dispatch_counted_against_budget():
    from jdsl import RetryPolicy, call_with_retry
    from jdsl.retry import BudgetExceeded

    attempts: list[int] = []

    def flaky_read() -> str:
        attempts.append(1)
        if len(attempts) < 3:
            raise TimeoutError("transient")
        return "ok"

    ctx = RunContext(budget=RunBudget(max_tool_calls=3, max_retries=2))
    assert call_with_retry(ctx, flaky_read, policy=RetryPolicy(max_retries=2)) == "ok"
    assert len(attempts) == 3
    assert ctx.tool_calls == 3

    attempts.clear()
    ctx2 = RunContext(budget=RunBudget(max_tool_calls=2, max_retries=5))
    with pytest.raises(BudgetExceeded):
        call_with_retry(ctx2, flaky_read, policy=RetryPolicy(max_retries=5))
    assert len(attempts) == 2
    assert ctx2.budget_exceeded == "max_tool_calls"


def test_duplicate_retry_of_read_is_bounded():
    from jdsl import RetryPolicy, call_with_retry

    attempts: list[int] = []

    def always_timeout() -> str:
        attempts.append(1)
        raise TimeoutError("still down")

    ctx = RunContext(budget=RunBudget(max_tool_calls=5, max_retries=1))
    with pytest.raises(TimeoutError):
        call_with_retry(ctx, always_timeout, policy=RetryPolicy(max_retries=1))
    assert len(attempts) == 2  # initial attempt + one retry


def test_non_idempotent_write_is_not_retried_after_ambiguous_failure():
    from jdsl import AmbiguousEffectError, RetryPolicy, call_with_retry

    writes: list[int] = []

    def ambiguous_write() -> str:
        writes.append(1)
        raise TimeoutError("response lost")

    ctx = RunContext(budget=RunBudget(max_tool_calls=5, max_retries=3))
    with pytest.raises(AmbiguousEffectError, match="non-idempotent"):
        call_with_retry(ctx, ambiguous_write, effect=True, idempotent=False,
                        policy=RetryPolicy(max_retries=3), tool="cancel_order")
    assert len(writes) == 1, "a duplicate write must not be dispatched"
    assert ctx.uncertain_effects[0]["reason"] == "ambiguous_effect_failure"
    assert ctx.uncertain_effects[0]["tool"] == "cancel_order"


def test_non_idempotent_write_retries_only_with_state_reconciliation():
    from jdsl import RetryPolicy, call_with_retry

    writes: list[int] = []
    state = {"committed": False}

    def maybe_write() -> str:
        writes.append(1)
        if len(writes) == 1:
            state["committed"] = True  # the write happened before the timeout
            raise TimeoutError("response lost")
        return "second attempt wrote"

    ctx = RunContext(budget=RunBudget(max_tool_calls=5, max_retries=2))

    def reconcile() -> tuple[bool, object]:
        return (True, "reconciled: already committed") if state["committed"] else (False, None)

    result = call_with_retry(ctx, maybe_write, effect=True, idempotent=False,
                             reconcile=reconcile, policy=RetryPolicy(max_retries=2))
    assert result == "reconciled: already committed"
    assert len(writes) == 1  # reconciled state avoided a duplicate retry


def test_reconciliation_reporting_not_committed_allows_one_retry():
    from jdsl import RetryPolicy, call_with_retry

    writes: list[int] = []

    def maybe_write() -> str:
        writes.append(1)
        if len(writes) == 1:
            raise TimeoutError("connection dropped before commit")
        return "committed"

    ctx = RunContext(budget=RunBudget(max_tool_calls=5, max_retries=1))
    result = call_with_retry(ctx, maybe_write, effect=True, idempotent=False,
                             reconcile=lambda: (False, None),
                             policy=RetryPolicy(max_retries=1))
    assert result == "committed"
    assert len(writes) == 2


def test_idempotency_key_allows_retry_of_non_idempotent_write():
    from jdsl import RetryPolicy, call_with_retry

    keys: list[str | None] = []
    writes: list[int] = []

    def keyed_write(*, idempotency_key: str | None = None) -> str:
        keys.append(idempotency_key)
        writes.append(1)
        if len(writes) == 1:
            raise TimeoutError("response lost")
        return "committed"

    ctx = RunContext(budget=RunBudget(max_tool_calls=5, max_retries=1))
    result = call_with_retry(ctx, lambda: keyed_write(idempotency_key="req-123"),
                             effect=True, idempotent=False,
                             idempotency_key="req-123",
                             policy=RetryPolicy(max_retries=1))
    assert result == "committed"
    assert keys == ["req-123", "req-123"]
