"""B10 hand-calculated telemetry and economics tests; no provider network."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from jdsl.telemetry import (
    InferenceRecord,
    InferenceTelemetry,
    ResponseMetadata,
    TokenPrice,
    response_metadata,
)
from jdsl_harness.eval.metrics import (
    CompilationCosts,
    breakeven_n,
    reconcile,
    reliability_pow_k,
    summarize_inference,
)


def _response(usage=None, *, runtime_cost=None):
    return SimpleNamespace(
        id="resp_1", usage=usage, runtime_cost=runtime_cost,
        choices=[SimpleNamespace(finish_reason="stop")],
    )


def _record(tokens=(10, 5), *, price=(0.01, 0.02), cost=None):
    metadata = ResponseMetadata(
        endpoint="chat.completions", response_id="r", finish_reason="stop",
        usage={"input_tokens": tokens[0] if tokens else None,
               "output_tokens": tokens[1] if tokens else None,
               "total_tokens": sum(tokens) if tokens else None,
               "cached_input_tokens": 0, "reasoning_tokens": 0,
               "usage_schema": "openai"})
    telemetry = InferenceTelemetry({"m": TokenPrice(*price)})
    record = InferenceRecord("tinker", "m", "generate", attempts=1,
                             auth_retries=0, transient_retries=0,
                             latency_seconds=0.25, responses=[metadata])
    if cost is not None:
        record.runtime_cost = [{"amount": cost, "allocation": "unallocated"}]
    telemetry.append(record)
    return record


def test_openai_usage_preserves_cached_reasoning_id_and_runtime_cost():
    usage = SimpleNamespace(
        prompt_tokens=100, completion_tokens=30, total_tokens=130,
        prompt_tokens_details=SimpleNamespace(cached_tokens=40),
        completion_tokens_details=SimpleNamespace(reasoning_tokens=12))
    row = response_metadata(_response(usage, runtime_cost={"allocation": "unallocated"}), "chat.completions")
    assert row.response_id == "resp_1"
    assert row.finish_reason == "stop"
    assert row.usage["input_tokens"] == 100
    assert row.usage["cached_input_tokens"] == 40
    assert row.usage["reasoning_tokens"] == 12
    assert row.runtime_cost == {"allocation": "unallocated"}


def test_openai_mapping_usage_also_uses_prompt_details():
    usage = {"input_tokens": 8, "output_tokens": 3, "total_tokens": 11,
             "prompt_tokens_details": {"cached_tokens": 2},
             "completion_tokens_details": {"reasoning_tokens": 1}}
    row = response_metadata(_response(usage), "chat.completions")
    assert row.usage["input_tokens"] == 8
    assert row.usage["cached_input_tokens"] == 2
    assert row.usage["reasoning_tokens"] == 1


def test_openai_cached_token_price_is_a_discount_not_an_extra_full_price():
    price = TokenPrice(input=0.01, output=0.02, cached_input=0.001)
    usage = {"input_tokens": 100, "output_tokens": 30, "cached_input_tokens": 40}
    # 60 ordinary input + 40 cached input + 30 output.
    assert price.cost(usage) == pytest.approx(0.60 + 0.04 + 0.60)
    assert TokenPrice(input=0.01, output=0.02).cost(usage) is None


def test_anthropic_cache_read_tokens_are_additive_to_uncached_input():
    usage = SimpleNamespace(input_tokens=60, output_tokens=30, cache_read_input_tokens=40)
    row = response_metadata(SimpleNamespace(id="a", stop_reason="end_turn", usage=usage), "messages")
    assert row.usage["total_tokens"] == 90
    assert row.usage["usage_schema"] == "anthropic"
    price = TokenPrice(input=0.01, output=0.02, cached_input=0.001)
    assert price.cost(row.usage, cached_additive=True) == pytest.approx(1.24)


def test_reasoning_rate_zero_is_not_replaced_by_output_rate():
    price = TokenPrice(input=1, output=5, reasoning=0)
    # Output already includes all 4 reasoning tokens; only 2 input units remain.
    assert price.cost({"input_tokens": 2, "output_tokens": 4, "reasoning_tokens": 4}) == 2


def test_missing_usage_is_unavailable_not_zero_and_not_priced():
    telemetry = InferenceTelemetry({"m": TokenPrice(1, 1)})
    record = InferenceRecord("tinker", "m", "generate", attempts=1,
                             auth_retries=0, transient_retries=0, latency_seconds=0.1)
    telemetry.append(record)
    assert record.estimated_cost_usd is None
    assert record.usage["input_tokens"] is None
    summary = summarize_inference(telemetry.records)
    assert summary["usage_complete"] is False
    assert summary["usage_response_count"] == 0
    assert summary["estimated_cost_usd"] is None


def test_retry_and_failed_task_are_counted_in_the_one_public_call():
    record = _record()
    record.attempts = 3
    record.auth_retries = 1
    record.transient_retries = 1
    record.ok = False
    summary = summarize_inference([record])
    assert summary["calls"] == 1
    assert summary["attempts"] == 3
    assert summary["retries"] == 2
    assert summary["failed_calls"] == 1
    assert summary["usage"] == {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
                                "cached_input_tokens": 0, "reasoning_tokens": 0}
    # 10 * .01 + 5 * .02.
    assert summary["estimated_cost_usd"] == pytest.approx(0.20)


def test_zero_call_arm_has_no_measured_provider_usage_or_cost():
    summary = summarize_inference([])
    assert summary["calls"] == summary["attempts"] == 0
    assert summary["usage_complete"] is False
    assert summary["usage"]["input_tokens"] is None
    assert summary["estimated_cost_usd"] is None
    assert summary["usage_source"] == "unknown"


def test_partial_prices_retain_a_denominator_but_no_all_call_total():
    known, missing = _record(), _record()
    missing.estimated_cost_usd = None
    summary = summarize_inference([known, missing])
    assert summary["estimated_cost_usd"] is None
    assert summary["estimated_cost_reported_usd"] == pytest.approx(0.20)
    assert summary["priced_call_count"] == 1
    assert summary["calls"] == 2


def test_provider_runtime_accounting_is_kept_separate_from_price_estimates():
    record = _record(cost=7)
    summary = summarize_inference([record])
    assert summary["runtime_cost"] == [{"amount": 7, "allocation": "unallocated"}]
    assert summary["estimated_cost_usd"] == pytest.approx(0.20)
    # Provider accounting is not an amount in USD and must not be silently added.
    assert "runtime_cost_usd" not in summary


def test_cost_per_correct_task_includes_failures_and_refusals():
    records = [_record(), _record(), _record()]
    phases = [{"status": "success", "evaluable": True, "elapsed_seconds": 2},
              {"status": "failure", "evaluable": True, "elapsed_seconds": 4},
              {"status": "abstained", "evaluable": True, "elapsed_seconds": 8}]
    summary = reconcile(records, [], phases, execution_usd=0.40)
    # Three calls * $.20 + $.40 other work, divided by one correct task.
    assert summary["cost_per_success_usd"] == pytest.approx(1.0)
    assert summary["successful_tasks"] == 1
    assert summary["attempted_tasks"] == 3
    assert summary["latency_p50_seconds"] == 4
    assert summary["latency_p95_seconds"] == pytest.approx(7.6)
    assert summary["successful_latency_p50_seconds"] == 2


def test_zero_success_has_no_finite_cost_per_task():
    summary = reconcile([_record()], [], [{"status": "failure"}], execution_usd=0)
    assert summary["cost_per_success_usd"] is None


def test_breakeven_canonical_zero_no_savings_and_upfront_cost_aggregation():
    assert breakeven_n(100, 3, 1) == 50
    assert breakeven_n(3, 3, 1) == 2
    assert breakeven_n(0, 3, 1) == 0
    assert breakeven_n(100, 1, 1) is None
    costs = CompilationCosts(construction_usd=10, compilation_usd=100,
                             verification_usd=20, maintenance_usd=30)
    assert costs.upfront_usd == 160


def test_all_repeat_reliability_uses_complete_task_groups_not_attempt_pool():
    assert reliability_pow_k([[True, True], [True, False]], 2) == 0.5
    with pytest.raises(ValueError, match="exactly k"):
        reliability_pow_k([[True]], 2)


def test_telemetry_drain_owns_previous_records_exactly_once():
    telemetry = InferenceTelemetry()
    telemetry.append(_record())
    assert len(telemetry.drain()) == 1
    assert telemetry.records == ()
    assert telemetry.drain() == []
