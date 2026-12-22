"""Deterministic B12 reports from retained ``jdsl.comparison_row.v1`` rows.

The functions in this module describe evaluation infrastructure observations; they
make no model-quality, release, or confirmatory claim. Unsupported rows stay in
raw denominators. Their explicit unexecuted denominator is the only exclusion
from the descriptive (non-conservative) success fraction. Conservative fractions
count unexecuted, infrastructure, failed, and abstained rows as non-successes.

Money and token totals are ``None`` unless every terminal row in that population
has a measurement. Economics reuse :class:`CompilationCosts` and
:func:`breakeven_n`; no absent setup cost is replaced by zero.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
from collections import defaultdict
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jdsl_harness.eval.metrics import (
    CompilationCosts,
    breakeven_n,
    pass_at_1,
    percentile,
    reliability_pow_k,
)

ROW_SCHEMA = "jdsl.comparison_row.v1"
SUMMARY_SCHEMA = "jdsl.comparison_summary.v1"
_INFRASTRUCTURE = {"compile_failure", "infrastructure_error"}
_TOTAL_FIELDS = {
    "model_calls": "model_calls_total",
    "input_tokens": "input_tokens_total",
    "output_tokens": "output_tokens_total",
    "cached_input_tokens": "cached_input_tokens_total",
    "reasoning_tokens": "reasoning_tokens_total",
}
_DEFAULT_PRICE_MULTIPLIERS = (1.0, 0.5, 0.25)


@dataclass(frozen=True)
class _LedgerCosts(CompilationCosts):
    """Ledger-present USD accounting without changing CompilationCosts semantics."""

    upfront_available: bool = True

    @property
    def upfront_usd(self) -> float | None:
        return super().upfront_usd if self.upfront_available else None

    def to_dict(self) -> dict[str, Any]:
        return {**super().to_dict(), "upfront_measured": self.upfront_available}


def cluster_bootstrap_ci(values: Sequence[float], groups: Sequence[Hashable] | None = None, *,
                         samples: int = 10_000, seed: int = 1137,
                         confidence_level: float = 0.95) -> tuple[float, float] | None:
    """Return a seeded percentile CI for a ratio-of-sums clustered mean.

    ``groups`` identifies independent clusters, not attempts. Within each draw,
    a whole cluster is selected with replacement and contributes its original
    sum and denominator. Thus two attempts in one scenario are never resampled
    independently. With one value per cluster this is an ordinary mean CI.
    Empty input has no interval; one cluster has a degenerate interval.
    """
    if samples < 1:
        raise ValueError("bootstrap sample count must be positive")
    if not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence level must be in (0, 1)")
    if groups is not None and len(groups) != len(values):
        raise ValueError("each bootstrap value needs a cluster")
    if not values:
        return None
    labels = list(groups) if groups is not None else list(range(len(values)))
    grouped: dict[Hashable, list[float]] = defaultdict(list)
    for label, value in zip(labels, values, strict=True):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError("bootstrap values must be finite numbers")
        grouped[label].append(float(value))
    # Canonical ordering makes results independent of raw-row permutation.
    clusters = [grouped[key] for key in sorted(grouped, key=lambda item: (type(item).__name__, repr(item)))]
    sums = [sum(cluster) for cluster in clusters]
    counts = [len(cluster) for cluster in clusters]
    rng = random.Random(seed)
    draws = []
    for _ in range(samples):
        numerator = 0.0
        denominator = 0
        for _ in range(len(clusters)):
            selected = rng.randrange(len(clusters))
            numerator += sums[selected]
            denominator += counts[selected]
        draws.append(numerator / denominator)
    tail = (1.0 - confidence_level) / 2.0
    low = percentile(draws, tail)
    high = percentile(draws, 1.0 - tail)
    assert low is not None and high is not None
    return low, high


def paired_differences(rows: Sequence[Mapping[str, Any]], other_arm: str, *, a8_arm: str = "A8",
                       config: Any = None, samples: int = 10_000, seed: int = 1137,
                       confidence_level: float = 0.95) -> dict[str, Any]:
    """Compare A8 with another arm over exactly common family/case/repeat keys.

    The three effect sizes are first-repeat success, conservative per-attempt
    success (the lower bound with unexecuted rows counted as non-success), and
    all-repeat ``pass^k`` per case. All intervals resample
    ``scenario_group_id`` clusters within families, preserving pairing.
    """
    retained = _validate_rows(rows)
    repeats = _repeats(config)
    _validate_repeat_grid(retained, repeats)
    keys = {(row["family"], row["case_id"]) for row in retained
            if row["arm"] in {a8_arm, other_arm}}
    arms = {row["arm"] for row in retained}
    if a8_arm not in arms or other_arm not in arms:
        return _empty_paired(a8_arm, other_arm, repeats, samples, seed, confidence_level)
    indexed = {(row["family"], row["case_id"], row["arm"], row["repeat"]): row
               for row in retained if row["arm"] in {a8_arm, other_arm}}
    metric_values: dict[str, list[float]] = defaultdict(list)
    metric_groups: dict[str, list[Hashable]] = defaultdict(list)
    paired_n = 0
    excluded_cases = []
    for family, case_id in sorted(keys):
        complete = all((family, case_id, arm, repeat) in indexed
                       for arm in (a8_arm, other_arm) for repeat in range(repeats))
        if not complete:
            excluded_cases.append({"family": family, "case_id": case_id,
                                   "reason": "missing_preterminal_arm_case"})
            continue
        a8_rows = [indexed[(family, case_id, a8_arm, repeat)] for repeat in range(repeats)]
        other_rows = [indexed[(family, case_id, other_arm, repeat)] for repeat in range(repeats)]
        groups = {row["scenario_group_id"] for row in [*a8_rows, *other_rows]}
        if len(groups) != 1:
            raise ValueError("paired arms of one case must share scenario_group_id")
        cluster = (family, a8_rows[0]["scenario_group_id"])
        paired_n += 1
        for name, a8_value, other_value in (
            ("pass_at_1", float(_success(a8_rows[0])), float(_success(other_rows[0]))),
            ("pass_at_1_evaluable_first_repeat",
             _evaluable_or_none(a8_rows[0]), _evaluable_or_none(other_rows[0])),
            ("conservative_per_attempt", _mean([_success(row) for row in a8_rows]),
             _mean([_success(row) for row in other_rows])),
            ("conservative_pass_pow_k", float(all(_success(row) for row in a8_rows)),
             float(all(_success(row) for row in other_rows))),
        ):
            if a8_value is None or other_value is None:
                continue
            metric_values[name].extend((a8_value, other_value))
            metric_groups[name].extend((cluster, cluster))

    effects = {}
    for name in sorted(metric_values):
        values = metric_values[name]
        groups = metric_groups[name]
        differences = [values[index] - values[index + 1] for index in range(0, len(values), 2)]
        ci = cluster_bootstrap_ci(differences, groups[::2], samples=samples, seed=seed,
                                  confidence_level=confidence_level)
        observed = sum(differences) / len(differences)
        effects[name] = {
            "direction": f"{a8_arm}_minus_{other_arm}", "pairs_n": len(differences),
            "clusters_n": len(set(groups[::2])), "difference": observed,
            "ci_low": None if ci is None else ci[0], "ci_high": None if ci is None else ci[1],
            "cluster_unit": "family/scenario_group_id",
        }
    return {
        "a8_arm": a8_arm, "other_arm": other_arm, "repeats": repeats, "paired_cases_n": paired_n,
        "raw_case_keys_n": len(keys), "excluded_unmatched_cases": excluded_cases,
        "bootstrap": {"samples": samples, "seed": seed, "confidence_level": confidence_level,
                      "method": "paired_scenario_cluster_percentile"},
        "metrics": effects,
    }


def summarize_rows(rows: Sequence[Mapping[str, Any]], *, config: Any = None,
                   construction: Any = None, samples: int | None = None, seed: int | None = None) -> dict[str, Any]:
    """Build the JSON-serializable summary without changing or dropping raw rows.

    ``config`` may be an ``ExperimentConfig``, its ``to_dict()`` result, or any
    object/mapping exposing ``repeats`` and optional bootstrap settings. Without
    a config the explicit default is one repeat. Supplying rows with a different
    repeat set, duplicate row keys, or a non-positive repeat count is an error.
    """
    retained = _validate_rows(rows)
    repeats = _repeats(config)
    _validate_repeat_grid(retained, repeats)
    bootstrap_samples = samples if samples is not None else int(_config_value(config, "bootstrap_samples", 10_000))
    bootstrap_seed = seed if seed is not None else int(_config_value(config, "bootstrap_seed", 1137))
    if bootstrap_samples < 1:
        raise ValueError("bootstrap sample count must be positive")
    families = sorted({row["family"] for row in retained})
    arms = sorted({row["arm"] for row in retained})
    family_report: dict[str, Any] = {}
    for family in families:
        family_rows = [row for row in retained if row["family"] == family]
        family_report[family] = {
            "raw_n": len(family_rows),
            "cases_n": len({row["case_id"] for row in family_rows}),
            "arms": {arm: _summarize_cell(
                [row for row in family_rows if row["arm"] == arm], repeats,
                samples=bootstrap_samples, seed=bootstrap_seed)
                for arm in sorted({row["arm"] for row in family_rows})},
        }
    arm_report = {}
    for arm in arms:
        arm_rows = [row for row in retained if row["arm"] == arm]
        macro_metrics = {}
        for metric in ("pass_at_1_evaluable", "pass_at_1_conservative", "pass_pow_k"):
            values = [family_report[family]["arms"][arm][metric]
                      for family in families if arm in family_report[family]["arms"]]
            defined = [value for value in values if value is not None]
            macro_metrics[metric] = None if not defined else sum(defined) / len(defined)
            macro_metrics[f"{metric}_families_n"] = len(defined)
        arm_report[arm] = {
            **_summarize_cell(arm_rows, repeats, samples=bootstrap_samples, seed=bootstrap_seed),
            "macro_by_family": macro_metrics,
        }

    paired = {}
    if "A8" in arms:
        for other in (arm for arm in arms if arm != "A8"):
            paired[other] = paired_differences(
                retained, other, config=config, samples=bootstrap_samples, seed=bootstrap_seed)
    economics = {}
    if "A8" in arms:
        for other in (arm for arm in arms if arm != "A8"):
            economics[other] = economic_comparison(retained, other, construction=construction)

    scope = _config_value(config, "evidence_scope", "infrastructure_reporting_only")
    return {
        "schema": SUMMARY_SCHEMA,
        "evidence_scope": scope,
        "claim_boundary": "No release or confirmatory claim is produced; no private-held-out or AppWorld claim.",
        "raw_rows_n": len(retained), "raw_denominator_retained": True,
        "families_n": len(families), "arms_n": len(arms), "repeats": repeats,
        "raw_rows_sha256": _rows_digest(retained),
        "bootstrap": {"samples": bootstrap_samples, "seed": bootstrap_seed,
                      "confidence_level": 0.95, "cluster_unit": "family/scenario_group_id"},
        "denominator_definitions": {
            "pass_at_1_evaluable": ("first-repeat successes / evaluable first-repeat rows; "
                                    "infrastructure/unconfigured non-evaluable rows remain in raw/conservative counts"),
            "pass_at_1_conservative": "first-repeat successes / all raw first-repeat rows including unexecuted",
            "pass_pow_k": "cases succeeding in all k repeats / distinct cases; conservative raw denominator",
            "conservative_infrastructure_bound": ("attempt-phase successes / raw terminal rows; "
                                                  "infrastructure failures counted non-success; unexecuted separate"),
        },
        "families": family_report, "arms": arm_report,
        "paired_a8_vs_other": paired, "economics_a8_vs_other": economics,
        "non_success_terminal_rows": [_failure_record(row) for row in retained
                                      if row["status"] != "unexecuted" and not _success(row)],
        "unexecuted_rows": [_failure_record(row) for row in retained if row["status"] == "unexecuted"],
        "effect_rows": [_effect_record(row) for row in retained if _has_effects(row)],
    }


def reuse_payback(a8_costs: CompilationCosts, other_costs: CompilationCosts, *,
                  a8_cost_per_success_usd: float | None,
                  other_cost_per_success_usd: float | None) -> dict[str, Any]:
    """Return full and A8-incremental reuse payback from measured USD only.

    ``None`` propagates as ``unmeasured``; a measured zero break-even is
    ``immediate`` and non-positive per-success savings have no positive finite
    crossing. Both scenarios call :func:`metrics.breakeven_n` directly.
    """
    raw = {"a8_upfront_usd": a8_costs.upfront_usd, "other_upfront_usd": other_costs.upfront_usd,
           "a8_cost_per_success_usd": a8_cost_per_success_usd,
           "other_cost_per_success_usd": other_cost_per_success_usd}
    return {
        **raw,
        "full": _payback_scenario(a8_costs.upfront_usd, a8_cost_per_success_usd,
                                  other_cost_per_success_usd, other_costs.upfront_usd),
        "a8_incremental": _payback_scenario(a8_costs.upfront_usd, a8_cost_per_success_usd,
                                            other_cost_per_success_usd, None, incremental=True),
    }


def economic_comparison(rows: Sequence[Mapping[str, Any]], other_arm: str, *, a8_arm: str = "A8",
                        construction: Any = None,
                        price_multipliers: Sequence[float] = _DEFAULT_PRICE_MULTIPLIERS) -> dict[str, Any]:
    """Reconcile measured run costs with construction ledgers per family.

    Price sensitivity scales only the other arm's measured row-cost total (the
    comparison schema's model-inference cost), never unknown telemetry or setup.
    It is an explicitly labelled sensitivity, not a substituted measurement.
    """
    retained = _validate_rows(rows)
    multipliers = tuple(price_multipliers)
    if not multipliers or any(isinstance(value, bool) or not isinstance(value, (int, float))
                              or not math.isfinite(value) or value <= 0 for value in multipliers):
        raise ValueError("price multipliers must be finite, positive numbers")
    arm_rows = [row for row in retained if row["arm"] in {a8_arm, other_arm}]
    families = sorted({row["family"] for row in arm_rows})
    result = {}
    for family in families:
        pair = [row for row in arm_rows if row["family"] == family]
        costs = {}
        for arm in (a8_arm, other_arm):
            selected = [row for row in pair if row["arm"] == arm]
            cost = _sum_terminal(selected, "cost_usd")
            successes = sum(_success(row) for row in selected)
            costs[arm] = {
                "raw_n": len(selected), "successes_n": successes,
                "measured_evaluation_cost_usd": cost,
                "rows_with_cost_n": sum(row.get("cost_usd") is not None for row in selected
                                        if row["status"] != "unexecuted"),
                "cost_per_success_usd": cost / successes if cost is not None and successes else None,
            }
        a8_costs = _construction_costs(construction, family, a8_arm)
        other_costs = _construction_costs(construction, family, other_arm)
        payback = reuse_payback(
            a8_costs, other_costs,
            a8_cost_per_success_usd=costs[a8_arm]["cost_per_success_usd"],
            other_cost_per_success_usd=costs[other_arm]["cost_per_success_usd"])
        sensitivity = []
        for multiplier in multipliers:
            other_original = costs[other_arm]["cost_per_success_usd"]
            other_scaled = None if other_original is None else other_original * multiplier
            scenario = reuse_payback(
                a8_costs, other_costs,
                a8_cost_per_success_usd=costs[a8_arm]["cost_per_success_usd"],
                other_cost_per_success_usd=other_scaled)
            sensitivity.append({
                "baseline_model_price_multiplier": multiplier,
                "other_cost_per_success_usd": other_scaled,
                "full_breakeven_n": scenario["full"]["breakeven_n"],
                "full_status": scenario["full"]["status"],
                "a8_incremental_breakeven_n": scenario["a8_incremental"]["breakeven_n"],
                "a8_incremental_status": scenario["a8_incremental"]["status"],
                "measurement_status": "sensitivity_not_measured_actual",
            })
        result[family] = {
            "evaluation": costs,
            "construction": {a8_arm: a8_costs.to_dict(), other_arm: other_costs.to_dict()},
            "payback": payback, "baseline_model_price_sensitivity": sensitivity,
        }
    return {"a8_arm": a8_arm, "other_arm": other_arm, "families": result,
            "sensitivity_scope": "other arm row cost_usd only; setup unchanged; not substituted live measurements"}


def render_markdown(summary: Mapping[str, Any]) -> str:
    """Render every arm/family cell, failure, effect, interval and cost table."""
    if summary.get("schema") != SUMMARY_SCHEMA:
        raise ValueError("markdown input must be a comparison summary")
    lines = [
        "# JDSL comparison report", "",
        f"**Scope:** {summary['evidence_scope']}; {summary['claim_boundary']} "
        "Offline/mock summaries do not measure model quality.", "",
        f"Raw rows: **{summary['raw_rows_n']}**; families: **{summary['families_n']}**; "
        f"configured repeats: **{summary['repeats']}**. Raw-row digest: `{summary['raw_rows_sha256']}`.", "",
        "Unexecuted rows remain visible. Evaluable fractions exclude only unexecuted rows; "
        "conservative fractions count every retained row, including unexecuted and infrastructure "
        "failures, as non-successes.", "",
        "## Raw outcomes and reliability", "",
        "| Family | Arm | Raw | Success | Non-success terminal | Infrastructure | Unexecuted | "
        "pass@1 evaluable | pass@1 conservative | pass^k | pass^k 95% CI |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for family, family_data in summary["families"].items():
        for arm, data in family_data["arms"].items():
            ci = _interval(data["pass_pow_k_ci_low"], data["pass_pow_k_ci_high"])
            lines.append(
                f"| {_md(family)} | {_md(arm)} | {data['raw_n']} | {data['successes_n']} | "
                f"{data['terminal_non_success_n']} | {data['infrastructure_failures_n']} | "
                f"{data['unexecuted_n']} | {_number(data['pass_at_1_evaluable'])} | "
                f"{_number(data['pass_at_1_conservative'])} | {_number(data['pass_pow_k'])} | {ci} |")

    lines.extend(["", "## Latency and measured usage", "",
                  "| Arm | Terminal latency p50 / p95 (s) | Successful latency p50 / p95 (s) | "
                  "Measured evaluation USD | Cost / success USD | Input tokens | Output tokens |",
                  "| --- | --- | --- | ---: | ---: | ---: | ---: |"])
    for arm, data in summary["arms"].items():
        lines.append(
            f"| {_md(arm)} | {_number(data['latency_terminal_p50_seconds'])} / "
            f"{_number(data['latency_terminal_p95_seconds'])} | "
            f"{_number(data['latency_success_p50_seconds'])} / {_number(data['latency_success_p95_seconds'])} | "
            f"{_number(data['measured_evaluation_cost_usd'])} | {_number(data['cost_per_success_usd'])} | "
            f"{_number(data['input_tokens_total'])} | {_number(data['output_tokens_total'])} |")

    lines.extend(["", "## Paired A8 differences", "",
                  "Differences are A8 minus the other arm on identical family/case/repeat keys. "
                  "Intervals use paired scenario clusters, not independent attempts.", ""])
    if not summary["paired_a8_vs_other"]:
        lines.append("No A8-to-other-arm pair was present.")
    for other, paired in summary["paired_a8_vs_other"].items():
        lines.append(f"### A8 vs {_md(other)}")
        lines.extend(["", "| Metric | Paired clusters | Difference | 95% CI |", "| --- | ---: | ---: | --- |"])
        for metric, effect in paired["metrics"].items():
            lines.append(f"| {_md(metric)} | {effect['clusters_n']} | {_number(effect['difference'])} | "
                         f"{_interval(effect['ci_low'], effect['ci_high'])} |")
        if not paired["metrics"]:
            lines.append("| No complete arm pair | 0 | not measured | not measured |")
        lines.append("")

    lines.extend(["## Economics and price sensitivity", "",
                  "Null economics remain unmeasured, never free. Price multipliers are sensitivities "
                  "of the other arm's measured model row costs, not replacement measurements.", ""])
    if not summary["economics_a8_vs_other"]:
        lines.append("No A8-to-other-arm economic comparison was present.")
    for other, economic in summary["economics_a8_vs_other"].items():
        lines.append(f"### A8 vs {_md(other)}")
        lines.extend(["", "| Family | A8 setup USD | Other setup USD | A8 run / success USD | "
                      "Other run / success USD | Full payback | 1x / 0.5x / 0.25x other-price payback |",
                      "| --- | ---: | ---: | ---: | ---: | --- | --- |"])
        for family, data in economic["families"].items():
            sensitivities = " / ".join(
                _payback_text(item["full_breakeven_n"], item["full_status"])
                for item in data["baseline_model_price_sensitivity"])
            full = data["payback"]["full"]
            lines.append(
                f"| {_md(family)} | {_number(data['construction']['A8']['upfront_usd'])} | "
                f"{_number(data['construction'][other]['upfront_usd'])} | "
                f"{_number(data['evaluation']['A8']['cost_per_success_usd'])} | "
                f"{_number(data['evaluation'][other]['cost_per_success_usd'])} | "
                f"{_payback_text(full['breakeven_n'], full['status'])} | {sensitivities} |")
        lines.append("")

    for title, key in (("Non-success terminal rows (retained)", "non_success_terminal_rows"),
                       ("Unexecuted rows (retained)", "unexecuted_rows"),
                       ("Observed policy/effect rows", "effect_rows")):
        lines.extend([f"## {title}", ""])
        records = summary[key]
        if not records:
            lines.append("None.")
        for record in records:
            lines.append(f"- `{_md(record['run_id'])}` — " + "; ".join(
                f"{_md(field)}={_md(record[field])}" for field in sorted(record) if field != "run_id"))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def build_report(rows: Sequence[Mapping[str, Any]], *, config: Any = None,
                 construction: Any = None, samples: int | None = None,
                 seed: int | None = None) -> tuple[dict[str, Any], str]:
    """Return ``(summary, markdown)`` ready for summary.json and report.md."""
    summary = summarize_rows(rows, config=config, construction=construction, samples=samples, seed=seed)
    return summary, render_markdown(summary)


def write_report(rows: Sequence[Mapping[str, Any]], directory: str | Path, *, config: Any = None,
                 construction: Any = None, samples: int | None = None,
                 seed: int | None = None) -> tuple[dict[str, Any], str]:
    """Write deterministic summary.json/report.md and return their Python content."""
    summary, markdown = build_report(rows, config=config, construction=construction,
                                     samples=samples, seed=seed)
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    (output / "summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    (output / "report.md").write_text(markdown, encoding="utf-8")
    return summary, markdown


def _validate_rows(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    retained = list(rows)
    identities = set()
    for row in retained:
        if not isinstance(row, Mapping) or row.get("schema") != ROW_SCHEMA:
            raise ValueError(f"every retained row must use {ROW_SCHEMA}")
        for field in ("family", "case_id", "arm", "status", "classification"):
            if not isinstance(row.get(field), str) or not row[field]:
                raise ValueError(f"row field {field} must be a non-empty string")
        if not isinstance(row.get("scenario_group_id"), str) or not row["scenario_group_id"]:
            raise ValueError("every row needs scenario_group_id for clustered pairing")
        repeat = row.get("repeat")
        if isinstance(repeat, bool) or not isinstance(repeat, int) or repeat < 0:
            raise ValueError("repeat must be a non-negative integer")
        success = row.get("success")
        if success not in (True, False, None) or row.get("evaluable") not in (True, False):
            raise ValueError("success/evaluable must use the comparison-row booleans/null")
        if row["status"] == "unexecuted" and (success is not None or row["evaluable"]):
            raise ValueError("unexecuted rows must have success=None and evaluable=False")
        if success is True and row["status"] != "success":
            raise ValueError("successful rows must have status=success")
        identity = (row["family"], row["case_id"], row["arm"], repeat)
        if identity in identities:
            raise ValueError(f"duplicate comparison row key: {identity}")
        identities.add(identity)
    return sorted(retained, key=lambda row: (row["family"], row["case_id"], row["arm"], row["repeat"]))


def _config_value(config: Any, field: str, default: Any) -> Any:
    if config is None:
        return default
    if isinstance(config, Mapping):
        return config.get(field, default)
    return getattr(config, field, default)


def _repeats(config: Any) -> int:
    value = _config_value(config, "repeats", 1)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("configured repeats/k must be a positive integer")
    return value


def _validate_repeat_grid(rows: Sequence[Mapping[str, Any]], repeats: int) -> None:
    groups: dict[tuple[str, str, str], set[int]] = defaultdict(set)
    for row in rows:
        groups[(row["family"], row["case_id"], row["arm"])].add(row["repeat"])
    expected = set(range(repeats))
    missing = {key: sorted(expected - actual) for key, actual in groups.items() if actual != expected}
    if missing:
        raise ValueError(f"every family/case/arm needs exactly configured repeats 0..{repeats - 1}: {missing}")


def _empty_paired(a8_arm: str, other_arm: str, repeats: int, samples: int,
                  seed: int, confidence_level: float) -> dict[str, Any]:
    return {"a8_arm": a8_arm, "other_arm": other_arm, "repeats": repeats,
            "paired_cases_n": 0,
            "bootstrap": {"samples": samples, "seed": seed, "confidence_level": confidence_level,
                          "method": "paired_scenario_cluster_percentile"}, "metrics": {}}


def _summarize_cell(rows: Sequence[Mapping[str, Any]], repeats: int, *,
                    samples: int, seed: int) -> dict[str, Any]:
    ordered = sorted(rows, key=lambda row: (row["family"], row["case_id"], row["repeat"]))
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in ordered:
        groups[(row["family"], row["case_id"])].append(row)
    scenario_groups = {key: {row["scenario_group_id"] for row in case_rows}
                       for key, case_rows in groups.items()}
    inconsistent = {key: sorted(labels) for key, labels in scenario_groups.items() if len(labels) != 1}
    if inconsistent:
        raise ValueError(f"one case must have one scenario_group_id: {inconsistent}")
    first = [row for row in ordered if row["repeat"] == 0]
    outcomes = [row["classification"] for row in ordered]
    statuses = [row["status"] for row in ordered]
    unexecuted_n = sum(status == "unexecuted" for status in statuses)
    successes_n = sum(_success(row) for row in ordered)
    raw_n = len(ordered)
    attempted_n = raw_n - unexecuted_n
    groups = []
    cluster_groups = []
    for family, case_id in sorted({(row["family"], row["case_id"]) for row in ordered}):
        case_rows = [row for row in ordered if row["family"] == family and row["case_id"] == case_id]
        groups.append([_success(row) for row in case_rows])
        if case_rows:
            cluster_groups.append((family, case_rows[0]["scenario_group_id"]))
    all_repeat = [float(all(group)) for group in groups]
    reliability = reliability_pow_k(groups, repeats) if groups else None
    ci = cluster_bootstrap_ci(all_repeat, cluster_groups, samples=samples, seed=seed)
    latencies = [_required_number(row, "latency_seconds") for row in ordered
                 if row["status"] != "unexecuted" and row.get("latency_seconds") is not None]
    success_latencies = [_required_number(row, "latency_seconds") for row in ordered
                         if _success(row) and row.get("latency_seconds") is not None]
    measured_cost = _sum_terminal(ordered, "cost_usd")
    result = {
        "raw_n": raw_n, "cases_n": len(groups),
        "first_repeat_raw_n": len(first),
        "first_repeat_successes_n": sum(_success(row) for row in first),
        "first_repeat_unexecuted_n": sum(row["status"] == "unexecuted" for row in first),
        "first_repeat_evaluable_n": sum(row["evaluable"] for row in first),
        "first_repeat_non_evaluable_terminal_n": sum(
            row["status"] != "unexecuted" and not row["evaluable"] for row in first),
        "successes_n": successes_n, "unexecuted_n": unexecuted_n,
        "terminal_n": attempted_n, "evaluable_n": sum(row["evaluable"] for row in ordered),
        "non_evaluable_terminal_n": sum(row["status"] != "unexecuted" and not row["evaluable"]
                                         for row in ordered),
        "terminal_non_success_n": attempted_n - successes_n,
        "infrastructure_failures_n": sum(row["classification"] in _INFRASTRUCTURE for row in ordered),
        "abstained_n": sum(row["status"] == "abstained" for row in ordered),
        "conservative_infrastructure_bound": successes_n / attempted_n if attempted_n else None,
        "pass_at_1_evaluable": pass_at_1([_success(row) for row in first
                                          if row["evaluable"]]) if any(row["evaluable"] for row in first) else None,
        "pass_at_1_conservative": pass_at_1([_success(row) for row in first]) if first else None,
        "pass_pow_k": reliability,
        "pass_pow_k_k": repeats,
        "pass_pow_k_denominator_cases_n": len(groups),
        "pass_pow_k_ci_low": None if ci is None else ci[0],
        "pass_pow_k_ci_high": None if ci is None else ci[1],
        "outcomes_by_status": _counts(statuses),
        "outcomes_by_classification": _counts(outcomes),
        "failures_by_reason": _counts([row.get("reason") or row["classification"] for row in ordered
                                       if row["status"] != "unexecuted" and not _success(row)]),
        "unexecuted_by_reason": _counts([row.get("reason") or row["classification"] for row in ordered
                                         if row["status"] == "unexecuted"]),
        # Producer policy_violations contains the committed violation names;
        # host-blocked attempts live separately in blocked_attempts/tool.blocked.
        "policy_violations_n": sum(len(row.get("policy_violations") or []) for row in ordered),
        "blocked_attempts_n": sum(len(row.get("blocked_attempts") or []) for row in ordered),
        "committed_violations_n": sum(len(row.get("committed_violations") or []) for row in ordered),
        "tool_attempts_n": _sum_tool(ordered, "attempted"),
        "tool_committed_effects_n": _sum_tool(ordered, "committed"),
        "tool_blocked_n": _sum_tool(ordered, "blocked"),
        "tool_errors_n": _sum_tool(ordered, "errors"),
        "tool_duration_seconds": _sum_tool(ordered, "duration_seconds"),
        "latency_terminal_p50_seconds": percentile(latencies, 0.5),
        "latency_terminal_p95_seconds": percentile(latencies, 0.95),
        "latency_success_p50_seconds": percentile(success_latencies, 0.5),
        "latency_success_p95_seconds": percentile(success_latencies, 0.95),
        "terminal_latency_measured_n": len(latencies),
        "success_latency_measured_n": len(success_latencies),
        "measured_evaluation_cost_usd": measured_cost,
        "terminal_rows_with_cost_n": sum(row.get("cost_usd") is not None for row in ordered
                                         if row["status"] != "unexecuted"),
        "cost_per_success_usd": measured_cost / successes_n if measured_cost is not None and successes_n else None,
    }
    for source, destination in _TOTAL_FIELDS.items():
        result[destination] = _sum_terminal(ordered, source)
        result[f"{source}_measured_rows_n"] = sum(row.get(source) is not None for row in ordered
                                                  if row["status"] != "unexecuted")
    return result


def _sum_terminal(rows: Sequence[Mapping[str, Any]], field: str) -> float | int | None:
    selected = [row for row in rows if row["status"] != "unexecuted"]
    if not selected:
        return None
    values = []
    for row in selected:
        value = row.get(field)
        if value is None:
            return None
        values.append(_required_number(row, field))
    return sum(values)


def _sum_tool(rows: Sequence[Mapping[str, Any]], field: str) -> float | int | None:
    values = []
    for row in rows:
        if row["status"] == "unexecuted":
            continue
        value = _tool_field(row, field)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError(f"tool measurement {field} must be a finite non-negative number")
        values.append(value)
    return sum(values) if values else None


def _required_number(row: Mapping[str, Any], field: str) -> float | int:
    value = row[field]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"row field {field} must be a finite non-negative number")
    return value


def _success(row: Mapping[str, Any]) -> bool:
    return row.get("success") is True


def _evaluable_or_none(row: Mapping[str, Any]) -> float | None:
    return float(_success(row)) if row["evaluable"] else None


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _counts(values: Sequence[str]) -> dict[str, int]:
    result: dict[str, int] = defaultdict(int)
    for value in values:
        result[value] += 1
    return dict(sorted(result.items()))


def _failure_record(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "run_id": row.get("run_id") or _row_id(row), "family": row["family"], "case_id": row["case_id"],
        "scenario_group_id": row["scenario_group_id"], "arm": row["arm"], "repeat": row["repeat"],
        "status": row["status"], "classification": row["classification"], "reason": row.get("reason") or "",
        "evaluable": row["evaluable"], "success": row["success"],
        "blocked_attempts": list(row.get("blocked_attempts") or []),
        "policy_violations": list(row.get("policy_violations") or []),
        "committed_violations": list(row.get("committed_violations") or []),
        "tool_attempted": _tool_field(row, "attempted"), "tool_blocked": _tool_field(row, "blocked"),
        "tool_committed_n": _tool_field(row, "committed"),
        "committed_effects": _committed_effects(row),
    }


def _has_effects(row: Mapping[str, Any]) -> bool:
    return (any(row.get(field) for field in ("policy_violations", "committed_violations"))
            or bool(_tool_field(row, "committed")))


def _effect_record(row: Mapping[str, Any]) -> dict[str, Any]:
    return {"run_id": row.get("run_id") or _row_id(row),
            "family": row["family"], "case_id": row["case_id"], "arm": row["arm"], "repeat": row["repeat"],
            "policy_violations": list(row.get("policy_violations") or []),
            "blocked_attempts": list(row.get("blocked_attempts") or []),
            "committed_violations": list(row.get("committed_violations") or []),
            "tool_attempted": _tool_field(row, "attempted"), "tool_blocked": _tool_field(row, "blocked"),
            "tool_committed_n": _tool_field(row, "committed"),
            "committed_effects": _committed_effects(row)}


def _tool_field(row: Mapping[str, Any], field: str) -> Any:
    tool = row.get("tool")
    return tool.get(field) if isinstance(tool, Mapping) else None


def _committed_effects(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    tool = row.get("tool")
    if not isinstance(tool, Mapping):
        return []
    details = tool.get("detail")
    if details is None:
        return []
    if not isinstance(details, Sequence) or isinstance(details, (str, bytes)):
        raise ValueError("tool detail must be a sequence when provided")
    result = []
    for detail in details:
        if not isinstance(detail, Mapping):
            raise ValueError("tool detail entries must be mappings")
        if detail.get("effect") == "commit":
            result.append(dict(detail))
    return result


def _row_id(row: Mapping[str, Any]) -> str:
    return f"{row['family']}:{row['case_id']}:{row['arm']}:{row['repeat']}"


def _rows_digest(rows: Sequence[Mapping[str, Any]]) -> str:
    # Digest the immutable snapshot; comparison rows can legitimately be passed
    # again after an outer checkpoint mutates metadata.
    retained = copy.deepcopy(rows)
    canonical = json.dumps(retained, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)
    return "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()


def _construction_costs(construction: Any, family: str, arm: str) -> CompilationCosts:
    record = None
    if construction is not None:
        if not isinstance(construction, Mapping):
            raise ValueError("construction must be a family ledger mapping or construction.json object")
        root = construction
        if "families" in root:
            entries = root["families"]
            if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
                raise ValueError("construction families must be a sequence")
            family_record = next((entry for entry in entries
                                  if isinstance(entry, Mapping) and entry.get("family") == family), None)
            ledgers = family_record.get("construction", {}) if family_record else {}
        else:
            family_record = root.get(family, {})
            if not isinstance(family_record, Mapping):
                raise ValueError("construction family records must be mappings")
            ledgers = family_record.get("construction", family_record)
        if isinstance(ledgers, Mapping):
            record = ledgers.get(arm)
    if record is None:
        return _LedgerCosts(upfront_available=False)
    if isinstance(record, CompilationCosts):
        return record
    if not isinstance(record, Mapping):
        raise ValueError("construction arm records must be mappings or CompilationCosts")
    raw_costs = record.get("costs", record)
    if isinstance(raw_costs, CompilationCosts):
        return raw_costs
    if not isinstance(raw_costs, Mapping):
        raise ValueError("construction costs must be mappings or CompilationCosts")
    # Upfront USD is present only when every component is explicitly measured,
    # including explicit nulls. Omitted components never become free dollars.
    if not any(name in raw_costs for name in ("construction_usd", "compilation_usd",
                                              "verification_usd", "maintenance_usd")):
        return _LedgerCosts(**{field: raw_costs.get(field, 0.0) for field in
                               ("construction_seconds", "compilation_seconds",
                                "verification_seconds", "maintenance_seconds")},
                            upfront_available=False)
    values = {field: raw_costs.get(field, 0.0 if field.endswith("_seconds") else None)
              for field in CompilationCosts.__dataclass_fields__}
    return _LedgerCosts(**values, upfront_available=True)


def _payback_scenario(a8_upfront: float | None, a8_run: float | None,
                      other_run: float | None, other_upfront: float | None, *,
                      incremental: bool = False) -> dict[str, Any]:
    measured = (a8_upfront is not None and a8_run is not None and other_run is not None
                and (incremental or other_upfront is not None))
    if not measured:
        return {"breakeven_n": None, "status": "unmeasured"}
    assert a8_upfront is not None and a8_run is not None and other_run is not None
    if incremental:
        value = breakeven_n(a8_upfront, other_run, a8_run)
    else:
        assert other_upfront is not None
        value = breakeven_n(a8_upfront, other_run, a8_run, setup_baseline=other_upfront)
    status = "no_positive_finite_payback" if value is None else "immediate" if value == 0 else "amortizes"
    return {"breakeven_n": value, "status": status}


def _number(value: Any) -> str:
    if value is None:
        return "not measured"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def _interval(low: float | None, high: float | None) -> str:
    return "not measured" if low is None or high is None else f"[{_number(low)}, {_number(high)}]"


def _payback_text(value: int | None, status: str) -> str:
    return f"{value} ({status})" if value is not None else status


def _md(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


__all__ = ["ROW_SCHEMA", "SUMMARY_SCHEMA", "build_report", "cluster_bootstrap_ci",
           "economic_comparison", "paired_differences", "render_markdown", "reuse_payback",
           "summarize_rows", "write_report"]
