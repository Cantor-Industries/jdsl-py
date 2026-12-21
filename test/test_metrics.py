"""P22: Metrics module (Track C) — unit tests with hand-computed values."""
from __future__ import annotations

from jdsl_harness.eval.metrics import (
    breakeven_n,
    pass_at_1,
    pass_pow_k,
    precision_recall,
    rule_of_three_upper_bound,
)


def test_pass_at_1_basic():
    assert pass_at_1([True, False, True]) == 2 / 3


def test_pass_at_1_empty():
    assert pass_at_1([]) == 0.0


def test_pass_pow_k_flat():
    assert pass_pow_k([True, False], k=1) == 0.5


def test_precision_recall_perfect():
    p, r = precision_recall([True, True], [True, True])
    assert p == 1.0 and r == 1.0


def test_precision_recall_zero_division():
    p, r = precision_recall([False, False], [True, True])
    assert p == 0.0 and r == 0.0


def test_rule_of_three_upper_bound_three():
    # With 3 successes observed, upper bound should not exceed 1
    assert rule_of_three_upper_bound(3, 10) == 1.0


def test_breakeven_amortizes_compilation_verification_and_maintenance():
    # $100 compile + $20 verify + $30 maintenance; savings $.50 - $.05 per run.
    assert breakeven_n(100 + 20 + 30, 0.50, 0.05) == 334


def test_breakeven_requires_a_positive_per_run_saving():
    assert breakeven_n(100, 0.50, 0.50) is None
    assert breakeven_n(100, 0.50, 0.60) is None


def test_breakeven_counts_equality_as_amortized():
    assert breakeven_n(100, 1.0, 0.5) == 200


def test_breakeven_rejects_invalid_costs():
    import pytest
    with pytest.raises(ValueError, match="non-negative"):
        breakeven_n(-1, 0.50, 0.05)
    with pytest.raises(ValueError, match="non-negative"):
        breakeven_n(float("inf"), 0.50, 0.05)
