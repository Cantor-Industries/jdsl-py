"""Evaluation metrics for compiled behavior (P22, B10).

Pure functions and serializable measurements. Missing usage/cost is ``None``;
only actually reported usage contributes to totals.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


def pass_at_1(solutions: Sequence[bool]) -> float:
    """Proportion of tasks solved on first attempt."""
    if not solutions:
        return 0.0
    return sum(solutions) / len(solutions)


def pass_pow_k(solutions: Sequence[bool], k: int = 1) -> float:
    """Pass@k: task passes if any of k independent samples succeed.

    This is the historical recovery metric, not the B11 all-repeat reliability
    metric. Use ``reliability_pow_k`` for the latter.
    """
    if not solutions or k < 1:
        return 0.0
    if len(solutions) % k:
        raise ValueError("every task group needs exactly k complete attempts")
    n_groups = len(solutions) // k
    if n_groups == 0:
        return 0.0
    groups = [solutions[i * k:(i + 1) * k] for i in range(n_groups)]
    passed = sum(1 for g in groups if any(g))
    return passed / n_groups


def reliability_pow_k(groups: Sequence[Sequence[bool]], k: int) -> float:
    """B11 ``pass^k``: the fraction of task groups succeeding in ALL k repeats."""
    if k < 1:
        raise ValueError("k must be positive")
    if not groups:
        return 0.0
    if any(len(group) != k for group in groups):
        raise ValueError("every task group needs exactly k complete attempts")
    return sum(all(group) for group in groups) / len(groups)


def precision_recall(predictions: Sequence[bool], targets: Sequence[bool]) -> tuple[float, float]:
    """Precision = TP / (TP + FP); Recall = TP / (TP + FN)."""
    tp = sum(1 for p, t in zip(predictions, targets, strict=False) if p and t)
    fp = sum(1 for p, t in zip(predictions, targets, strict=False) if p and not t)
    fn = sum(1 for p, t in zip(predictions, targets, strict=False) if not p and t)
    denom_p = tp + fp
    denom_r = tp + fn
    return (tp / denom_p if denom_p else 0.0, tp / denom_r if denom_r else 0.0)


def rule_of_three_upper_bound(successes: int, total: int) -> float:
    """Legacy upper-bound heuristic; use ``zero_event_upper_bound`` for no events."""
    if total <= 0:
        return 0.0
    return min(1.0, max(successes / total, 3.0 / total) if successes < 3 else 1.0)


def zero_event_upper_bound(trials: int, alpha: float = 0.05) -> float:
    """Exact one-sided upper bound on a rate when *zero* events were observed."""
    if trials <= 0:
        raise ValueError("zero-event bound needs at least one trial")
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be in (0, 1)")
    return 1.0 - alpha ** (1.0 / trials)


def breakeven_n(c_upfront: float, c_baseline: float, c_compiled: float,
                setup_baseline: float | None = None) -> int | None:
    """Break-even cases after setup, including all declared construction costs.

    Canonical form: ``ceil(C_upfront / (C_baseline - C_compiled))``. Supplying
    ``setup_baseline`` instead compares ``C_upfront`` with another arm's setup
    and uses the required ``(setup_compiled - setup_baseline) / saving`` formula.
    A non-positive setup numerator with a positive saving is already payed back
    (0). Non-positive per-run savings have no positive finite crossing; this raw
    count deliberately does not pretend to select a favourable comparison horizon.
    """
    costs = (c_upfront, c_baseline, c_compiled) if setup_baseline is None else (
        c_upfront, c_baseline, c_compiled, setup_baseline)
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(v) or v < 0 for v in costs):
        raise ValueError("break-even costs must be finite, non-negative numbers")
    saving = c_baseline - c_compiled
    if saving <= 0:
        return None
    upfront = c_upfront if setup_baseline is None else c_upfront - setup_baseline
    return math.ceil(upfront / saving) if upfront > 0 else 0


@dataclass(frozen=True)
class CompilationCosts:
    """Construction and allocated maintenance costs for a reusable artifact."""

    construction_usd: float | None = None
    compilation_usd: float | None = None
    verification_usd: float | None = None
    maintenance_usd: float | None = None
    construction_seconds: float = 0.0
    compilation_seconds: float = 0.0
    verification_seconds: float = 0.0
    maintenance_seconds: float = 0.0

    def __post_init__(self) -> None:
        values = (self.construction_usd, self.compilation_usd, self.verification_usd,
                  self.maintenance_usd, self.construction_seconds,
                  self.compilation_seconds, self.verification_seconds, self.maintenance_seconds)
        if any(value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                     or not math.isfinite(value) or value < 0) for value in values):
            raise ValueError("compilation costs must be finite, non-negative numbers or None")

    @property
    def upfront_usd(self) -> float | None:
        # Construction/review is a real setup expenditure too; it is kept in its
        # own column as well as this total so marginal/full scenarios remain visible.
        values = (self.construction_usd, self.compilation_usd,
                  self.verification_usd, self.maintenance_usd)
        return _sum_or_none(values)

    @property
    def upfront_seconds(self) -> float:
        return (self.construction_seconds + self.compilation_seconds
                + self.verification_seconds + self.maintenance_seconds)

    def to_dict(self) -> dict[str, Any]:
        return {
            "construction_usd": self.construction_usd,
            "compilation_usd": self.compilation_usd,
            "verification_usd": self.verification_usd,
            "maintenance_usd": self.maintenance_usd,
            "upfront_usd": self.upfront_usd,
            "construction_seconds": self.construction_seconds,
            "compilation_seconds": self.compilation_seconds,
            "verification_seconds": self.verification_seconds,
            "maintenance_seconds": self.maintenance_seconds,
            "upfront_seconds": self.upfront_seconds,
        }


def measurement_window(model: Any, drain: bool = False) -> list[Any]:
    """Read model telemetry non-destructively, or explicitly isolate/drain it."""
    telemetry = getattr(model, "telemetry", None)
    if telemetry is None:
        return []
    return list(telemetry.drain()) if drain else list(telemetry.records)


def reconcile(records, measurements: list[dict[str, Any]], phases: list[dict[str, Any]],
              execution_usd=None) -> dict[str, Any]:
    """Derive every economic summary from one unchanged inference record stream."""
    records = list(records)
    inference = summarize_inference(records)
    counts = {
        "model_calls": inference["calls"], "attempts": inference["attempts"],
        "input_tokens": inference["usage"]["input_tokens"],
        "output_tokens": inference["usage"]["output_tokens"],
        "reasoning_tokens": inference["usage"]["reasoning_tokens"],
        "cached_input_tokens": inference["usage"]["cached_input_tokens"],
        "retries": inference["retries"], "inference_time_seconds": inference["latency_seconds"],
    }
    baseline = {key: measurements[0].get(key) if measurements else None for key in counts}
    differences = {key: None for key in counts}
    ratios = {key: None for key in counts}
    for key in counts:
        package, base = counts[key], baseline[key]
        if isinstance(package, (int, float)) and isinstance(base, (int, float)):
            differences[key] = package - base
            if base != 0:
                ratios[key] = package / base
    correct = sum(row.get("status") == "success" for row in phases)
    attempted = sum(row.get("evaluable", True) for row in phases)
    latencies = [row.get("elapsed_seconds") for row in phases if row.get("elapsed_seconds") is not None]
    success_latencies = [row.get("elapsed_seconds") for row in phases
                         if row.get("status") == "success" and row.get("elapsed_seconds") is not None]
    price = inference["estimated_cost_usd"]
    if price is not None and execution_usd is not None:
        price += execution_usd
    return {
        **counts, "inference": inference,
        "measurement_vector_package": counts,
        "measurement_vector_baseline": baseline,
        "measurement_vector_differences": differences,
        "measurement_vector_ratios": ratios,
        "elapsed_seconds": sum(latencies),
        "latency_seconds": percentile(latencies, 0.5), "latency_p50_seconds": percentile(latencies, 0.5),
        "latency_p95_seconds": percentile(latencies, 0.95),
        "successful_latency_p50_seconds": percentile(success_latencies, 0.5),
        "successful_latency_p95_seconds": percentile(success_latencies, 0.95),
        "successful_tasks": correct, "attempted_tasks": attempted,
        "execution_usd": execution_usd,
        "cost_per_success_usd": price / correct if price is not None and correct > 0 else None,
    }


def summarize_records(records) -> dict[str, Any]:
    """Compatibility alias for the canonical reconciliation function."""
    return reconcile(records, [], [])


def summarize_inference(records) -> dict[str, Any]:
    """Aggregate exact observed usage; null means missing, not free."""
    records = list(records)
    usage = {key: None for key in ("input_tokens", "output_tokens", "total_tokens",
                                  "cached_input_tokens", "reasoning_tokens")}
    for key in usage:
        for record in records:
            value = record.usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                usage[key] = (usage[key] or 0) + value
    usage_responses = sum(bool(row.responses) for row in records)
    io_reported = sum(row.usage["input_tokens"] is not None
                      and row.usage["output_tokens"] is not None for row in records)
    priced = sum(row.estimated_cost_usd is not None for row in records)
    complete = bool(records) and io_reported == len(records)
    if not records:
        price = None  # unavailable is not a free invocation
    elif priced == len(records):
        price = sum(row.estimated_cost_usd for row in records)
    else:
        price = None
    return {
        "calls": len(records), "attempts": sum(r.attempts for r in records),
        "retries": sum(r.retries for r in records),
        "auth_retries": sum(r.auth_retries for r in records),
        "transient_retries": sum(r.transient_retries for r in records),
        "failed_calls": sum(not r.ok for r in records),
        "latency_seconds": sum(r.latency_seconds for r in records),
        "usage": usage,
        "usage_complete": complete,
        "usage_response_count": usage_responses,
        "usage_complete_call_count": io_reported,
        "priced_call_count": priced,
        "usage_source": ("provider_reported" if complete else "partial" if usage_responses else "unknown"),
        "token_source": ("provider_reported" if complete else "partial" if usage_responses else "unknown"),
        "estimated_cost_usd": price,
        # A partial price-book total is useful evidence but never an all-call cost.
        "estimated_cost_reported_usd": (sum(row.estimated_cost_usd for row in records
                                           if row.estimated_cost_usd is not None)
                                        if priced else None),
        "runtime_cost": _runtime_costs(records),
        "records": [r.to_dict() for r in records],
    }


def percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("percentile fraction must be in [0, 1]")
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    low, high = math.floor(index), math.ceil(index)
    return ordered[low] if low == high else ordered[low] * (high - index) + ordered[high] * (index - low)


def _runtime_costs(records) -> list[dict[str, Any]] | None:
    rows = [cost for record in records for cost in (record.runtime_cost or [])]
    return rows or None


def _sum_or_none(values) -> float | None:
    return sum(values) if values and all(v is not None for v in values) else None


__all__ = ["CompilationCosts", "breakeven_n", "measurement_window", "pass_at_1", "pass_pow_k",
           "percentile", "precision_recall", "reconcile", "reliability_pow_k",
           "rule_of_three_upper_bound", "summarize_inference", "summarize_records",
           "zero_event_upper_bound"]
