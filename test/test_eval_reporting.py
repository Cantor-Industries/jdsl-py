"""B12 pure reporting: retained rows, paired clusters and measured economics."""
from __future__ import annotations

import json

import pytest

from jdsl_harness.eval.metrics import CompilationCosts
from jdsl_harness.eval.reporting import (
    build_report,
    cluster_bootstrap_ci,
    economic_comparison,
    paired_differences,
    reuse_payback,
    summarize_rows,
    write_report,
)


def _row(family="f", case="c", arm="A8", repeat=0, *, group=None,
         status="success", classification="valid_completion", success=True,
         evaluable=True, cost=None, latency=1.0, reason="", **changes):
    row = {
        "schema": "jdsl.comparison_row.v1",
        "run_id": f"{family}:{case}:{arm}:{repeat}",
        "family": family, "case_id": case, "scenario_group_id": group or case,
        "branch": "default", "split": "dev", "world": family, "seed": 7,
        "arm": arm, "repeat": repeat, "backend": "offline_mock",
        "evidence_tier": "offline_mock", "status": status,
        "classification": classification, "reason": reason,
        "success": success, "evaluable": evaluable,
        "checked_ok": classification == "valid_completion",
        "latency_seconds": latency, "cost_usd": cost,
        "model_calls": None, "input_tokens": None, "output_tokens": None,
        "cached_input_tokens": None, "reasoning_tokens": None,
        "policy_violations": [], "blocked_attempts": [], "committed_violations": [],
    }
    row.update(changes)
    return row


def _unexecuted(**kwargs):
    return _row(status="unexecuted", classification="unconfigured",
                success=None, evaluable=False, latency=0.0,
                reason="artifact_unconfigured", **kwargs)


def test_empty_report_and_zero_k_are_explicit():
    summary = summarize_rows([])
    assert summary["raw_rows_n"] == 0
    assert summary["arms"] == {}
    assert summary["paired_a8_vs_other"] == {}
    with pytest.raises(ValueError, match="positive"):
        summarize_rows([], config={"repeats": 0})
    with pytest.raises(ValueError, match="positive"):
        cluster_bootstrap_ci([], samples=0)
    assert cluster_bootstrap_ci([]) is None


def test_missing_repeats_and_k_larger_than_data_are_rejected():
    rows = [_row(case="c1"), _row(case="c2")]
    with pytest.raises(ValueError, match="exactly configured repeats"):
        summarize_rows(rows, config={"repeats": 2})
    with pytest.raises(ValueError, match="exactly configured repeats"):
        summarize_rows(rows, config={"repeats": 3})


def test_all_repeat_reliability_is_per_case_not_pooled_attempts():
    rows = [
        _row(case="both", repeat=0), _row(case="both", repeat=1),
        _row(case="once", repeat=0),
        _row(case="once", repeat=1, status="failure", success=False,
             classification="wrong_final_state", reason="wrong state"),
    ]
    data = summarize_rows(rows, config={"repeats": 2})["arms"]["A8"]
    assert data["pass_pow_k"] == 0.5  # one TT case and one TF case
    assert data["successes_n"] / data["raw_n"] == 0.75  # pooled value is not reliability
    assert data["pass_pow_k_denominator_cases_n"] == 2
    assert data["pass_pow_k_k"] == 2


def test_pass_at_1_uses_first_repeat_and_preserves_unexecuted_denominator():
    rows = [
        _row(repeat=0, status="failure", classification="infrastructure_error",
             success=False, evaluable=True, cost=0.2, latency=2.0, reason="setup failed"),
        _row(repeat=1, cost=0.3, latency=4.0),
        _unexecuted(arm="A1", repeat=0), _unexecuted(arm="A1", repeat=1),
    ]
    summary = summarize_rows(rows, config={"repeats": 2}, samples=100)
    a8, a1 = summary["arms"]["A8"], summary["arms"]["A1"]
    assert a8["pass_at_1_evaluable"] == 0.0
    assert a8["pass_at_1_conservative"] == 0.0
    assert a8["pass_pow_k"] == 0.0
    assert a8["conservative_infrastructure_bound"] == 0.5  # one success / two retained attempts
    assert a8["infrastructure_failures_n"] == 1
    # Producer infrastructure failures are non-evaluable, but still terminal/raw.
    producer = summarize_rows([
        _row(status="failure", classification="infrastructure_error", success=False,
             evaluable=False, reason="model setup"),
        _row(case="other"),
    ])["arms"]["A8"]
    assert producer["pass_at_1_evaluable"] == 1.0
    assert producer["pass_at_1_conservative"] == 0.5
    # comparison.py may keep evaluable=False while a task succeeds: the probe
    # instrumentation boundary and raw task outcome are intentionally distinct.
    unchecked_success = summarize_rows([_row(evaluable=False, cost=None)])["arms"]["A8"]
    assert unchecked_success["pass_at_1_conservative"] == 1.0
    assert unchecked_success["pass_at_1_evaluable"] is None
    assert unchecked_success["pass_pow_k"] == 1.0
    assert producer["first_repeat_evaluable_n"] == 1
    assert producer["terminal_n"] == 2
    assert producer["conservative_infrastructure_bound"] == 0.5
    assert a8["latency_terminal_p50_seconds"] == 3.0
    assert a8["latency_success_p50_seconds"] == 4.0
    assert a1["pass_at_1_evaluable"] is None
    assert a1["pass_at_1_conservative"] == 0.0
    assert a1["pass_pow_k"] == 0.0
    assert a1["unexecuted_n"] == 2
    assert a1["raw_n"] == 2
    assert a1["pass_at_1_evaluable"] is None
    assert a1["first_repeat_evaluable_n"] == 0
    assert len(summary["unexecuted_rows"]) == 2


def test_paired_interval_is_scenario_clustered_deterministic_and_exactly_paired():
    rows = []
    for arm in ("A8", "A1"):
        for case, group, a8_success in (("c1", "positive", True), ("c2", "positive", True),
                                        ("c3", "negative", False), ("c4", "negative", False)):
            success = a8_success if arm == "A8" else not a8_success
            for repeat in range(2):
                rows.append(_row(case=case, group=group, arm=arm, repeat=repeat,
                                 status="success" if success else "failure",
                                 classification="valid_completion" if success else "wrong_final_state",
                                 success=success))
    comparison = paired_differences(rows, "A1", config={"repeats": 2}, samples=500, seed=19)
    metric = comparison["metrics"]["conservative_pass_pow_k"]
    assert comparison["paired_cases_n"] == 4
    assert metric["clusters_n"] == 2
    assert metric["difference"] == 0.0  # +1 cluster paired with -1 cluster
    assert (metric["ci_low"], metric["ci_high"]) == (-1.0, 1.0)
    shuffled = paired_differences(list(reversed(rows)), "A1", config={"repeats": 2},
                                  samples=500, seed=19)
    assert shuffled == comparison
    assert metric["direction"] == "A8_minus_A1"
    assert comparison["metrics"]["pass_at_1"]["difference"] == 0.0


def test_cluster_bootstrap_holds_all_attempts_in_a_group_together():
    # Each cluster has a constant value. Independent-attempt resampling would
    # permit mixtures within a group; this sampler can only produce 0, .5 or 1.
    ci = cluster_bootstrap_ci([0, 0, 1, 1], ["a", "a", "b", "b"], samples=400, seed=3)
    assert ci == (0.0, 1.0)
    assert cluster_bootstrap_ci([1, 1], ["same", "same"], samples=10) == (1.0, 1.0)


def test_raw_failures_effects_and_none_economics_are_not_hidden():
    failed = _row(arm="A1", status="failure", classification="unsafe_effect", success=False,
                  reason="forbidden write", committed_violations=["cancel_order"],
                  policy_violations=["cancel_order"], blocked_attempts=["cancel_order"])
    unexecuted = _unexecuted(case="u")
    summary = summarize_rows([failed, unexecuted])
    assert summary["raw_rows_n"] == 2
    assert summary["non_success_terminal_rows"][0]["reason"] == "forbidden write"
    assert summary["non_success_terminal_rows"][0]["committed_violations"] == ["cancel_order"]
    assert summary["effect_rows"][0]["blocked_attempts"] == ["cancel_order"]
    assert summary["effect_rows"][0]["tool_committed_n"] is None
    with_effect = summarize_rows([_row(tool={
        "attempted": 2, "committed": 1, "blocked": 0, "duration_seconds": 0.2, "errors": 0,
        "detail": [{"tool": "cancel_order", "arguments": {"id": "x"}, "effect": "commit"}],
    })])
    assert with_effect["effect_rows"][0]["tool_committed_n"] == 1
    assert with_effect["effect_rows"][0]["committed_effects"][0]["tool"] == "cancel_order"
    assert with_effect["arms"]["A8"]["tool_committed_effects_n"] == 1
    assert summary["unexecuted_rows"][0]["reason"] == "artifact_unconfigured"
    a1 = summary["arms"]["A1"]
    assert a1["outcomes_by_classification"]["unsafe_effect"] == 1
    assert a1["committed_violations_n"] == 1
    assert a1["measured_evaluation_cost_usd"] is None
    assert a1["input_tokens_total"] is None
    assert a1["cost_per_success_usd"] is None


def test_partial_token_and_cost_measurements_remain_none_not_zero():
    rows = [_row(cost=0.1, input_tokens=10, model_calls=1),
            _row(case="c2", cost=None, input_tokens=None, model_calls=None)]
    data = summarize_rows(rows)["arms"]["A8"]
    assert data["measured_evaluation_cost_usd"] is None
    assert data["terminal_rows_with_cost_n"] == 1
    assert data["input_tokens_total"] is None
    assert data["input_tokens_measured_rows_n"] == 1
    assert data["model_calls_total"] is None


def test_reuse_payback_uses_metrics_breakeven_for_immediate_and_no_savings():
    a8 = CompilationCosts(construction_usd=20, compilation_usd=0,
                          verification_usd=0, maintenance_usd=0)
    other = CompilationCosts(construction_usd=10, compilation_usd=0,
                             verification_usd=0, maintenance_usd=0)
    result = reuse_payback(a8, other, a8_cost_per_success_usd=0.1,
                           other_cost_per_success_usd=0.4)
    assert result["full"]["breakeven_n"] == 34
    assert result["full"]["status"] == "amortizes"
    assert result["a8_incremental"]["breakeven_n"] == 67

    immediate = reuse_payback(CompilationCosts(construction_usd=5, compilation_usd=0,
                                               verification_usd=0, maintenance_usd=0), other,
                              a8_cost_per_success_usd=0.1, other_cost_per_success_usd=0.4)
    assert immediate["full"] == {"breakeven_n": 0, "status": "immediate"}
    no_savings = reuse_payback(a8, other, a8_cost_per_success_usd=0.4,
                               other_cost_per_success_usd=0.4)
    assert no_savings["full"] == {"breakeven_n": None, "status": "no_positive_finite_payback"}
    unknown = reuse_payback(a8, other, a8_cost_per_success_usd=None,
                            other_cost_per_success_usd=0.4)
    assert unknown["full"] == {"breakeven_n": None, "status": "unmeasured"}
    assert CompilationCosts(compilation_usd=None).upfront_usd is None


def test_price_sensitivity_scales_only_other_measured_run_cost():
    rows = [_row(arm="A8", cost=0.1), _row(arm="A1", cost=0.4)]
    construction = {"families": [{
        "family": "f", "construction": {
            "A8": {"costs": {"construction_usd": 20, "compilation_usd": 0,
                              "verification_usd": 0, "maintenance_usd": 0}},
            "A1": {"costs": {"construction_usd": 10, "compilation_usd": 0,
                              "verification_usd": 0, "maintenance_usd": 0}},
        },
    }]}
    result = economic_comparison(rows, "A1", construction=construction)
    family = result["families"]["f"]
    assert family["evaluation"]["A8"]["cost_per_success_usd"] == pytest.approx(0.1)
    assert family["evaluation"]["A1"]["cost_per_success_usd"] == pytest.approx(0.4)
    sensitivity = family["baseline_model_price_sensitivity"]
    assert [item["baseline_model_price_multiplier"] for item in sensitivity] == [1.0, 0.5, 0.25]
    assert [item["full_breakeven_n"] for item in sensitivity] == [34, 100, None]
    assert [item["a8_incremental_breakeven_n"] for item in sensitivity] == [67, 200, None]
    assert sensitivity[-1]["full_status"] == "no_positive_finite_payback"
    # The measured totals and supplied construction ledger are not rescaled.
    assert family["evaluation"]["A1"]["measured_evaluation_cost_usd"] == pytest.approx(0.4)
    assert family["construction"]["A1"]["upfront_usd"] == 10


def test_build_and_write_report_are_deterministic_offline_content(tmp_path):
    rows = [_unexecuted(), _row(arm="A1", status="failure", classification="crash",
                                success=False, reason="mock crash")]
    summary1, markdown1 = build_report(rows, samples=50, seed=4)
    summary2, markdown2 = build_report(list(reversed(rows)), samples=50, seed=4)
    assert summary1 == summary2
    assert markdown1 == markdown2
    written, markdown = write_report(rows, tmp_path, samples=50, seed=4)
    assert written == summary1
    assert markdown == markdown1
    assert json.loads((tmp_path / "summary.json").read_text()) == summary1
    assert (tmp_path / "report.md").read_text() == markdown1
    assert "artifact_unconfigured" in markdown
    assert "mock crash" in markdown
    assert "not measured" in markdown
    assert "no release or confirmatory claim" in markdown.lower()
