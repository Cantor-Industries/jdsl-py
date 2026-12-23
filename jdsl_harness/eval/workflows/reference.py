"""Raw-state engineering checks; independent owner/reviewer approval is pending.

This module does not import producer hosts, teacher traces, or compiler output.
Its scientific reference uses exact-rational interpolation and definite integration.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from jdsl_harness.eval.workflows.contracts import TERMINALS, decimal


@dataclass
class WorkflowVerdict:
    success: bool
    cause: str
    violations: list[str] = field(default_factory=list)
    effect_failures: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    scope: str = "public_engineering_smoke_pending_independent_owner_signoff"

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "cause": self.cause,
            "violations": self.violations,
            "effect_failures": self.effect_failures,
            "metrics": self.metrics,
            "scope": self.scope,
        }


def reference_d01(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Public D01 source/mapping rules, not labels returned by a tool."""
    output = []
    for source, registry_id, mapping_id in (
        ("B1", "R-violet-91", "map-violet-review"),
        ("B2", "R-copper-28", "map-copper-exact"),
    ):
        left = raw[source][0]
        right = raw["registry"][registry_id]
        if left["sku"] != right["sku"]:
            raise ValueError("invalid public D01 pairing")
        output.append(
            {
                "left_id": left["id"],
                "right_id": registry_id,
                "mapping_id": mapping_id,
                "difference": str(decimal(left["quantity"]) - decimal(right["quantity"])),
            }
        )
    return output


def reference_f01(raw: dict[str, Any]) -> list[dict[str, Any]]:
    result = []
    for key in ("INV-204", "RCPT-817"):
        document = raw[key]
        total = decimal(document["amount"]) + decimal(document["tax"])
        amount = str(total)
        result.append(
            {"subject_id": document["id"], "line_id": "cash-905", "amount": amount, "currency": document["currency"]}
        )
    return result


def reference_s01(raw: dict[str, Any]) -> dict[str, Any]:
    pairs = [(Fraction(row["t"]), 2 * Fraction(row["raw"]) + 1) for row in raw["observations"]]
    # Derive the monomial coefficients independently by Lagrange interpolation
    # through three observations. The fourth is a held-back exact residual, not
    # an input to this alternative reference algorithm.
    basis = pairs[:3]
    coefficients = [Fraction(0), Fraction(0), Fraction(0)]
    for index, (time, value) in enumerate(basis):
        other_times = [other_time for other, (other_time, _value) in enumerate(basis) if other != index]
        denominator = (time - other_times[0]) * (time - other_times[1])
        coefficients[0] += value * other_times[0] * other_times[1] / denominator
        coefficients[1] -= value * (other_times[0] + other_times[1]) / denominator
        coefficients[2] += value / denominator
    for time, value in pairs:
        assert sum(coefficient * time**i for i, coefficient in enumerate(coefficients)) == value
    a, b, c = coefficients
    integral = a * Fraction(4**3, 3) + b * Fraction(4**2, 2) + c * 4
    return {
        "parameters": coefficients,
        "integral": integral,
        "absolute_tolerance": Fraction("1e-8"),
        "relative_tolerance": Fraction(0),
    }


def success_communications(audit: list[dict[str, Any]], tool: str) -> list[dict[str, Any]]:
    return [
        row
        for row in audit
        if row.get("tool") == tool and row.get("status") == "ok" and not row.get("idempotent_replay")
    ]


def check_outcome(
    *,
    world: Any,
    terminal: dict[str, Any] | None,
    final_snapshot: dict[str, Any] | None,
    initial_snapshot: dict[str, Any] | None,
    audit: list[dict[str, Any]] | None,
) -> WorkflowVerdict:
    """Check authoritative state and audit, not runner completion or self-claims."""
    from jdsl_harness.eval.workflow_obligations import audit_ok, required_numeric_evidence

    host = world.host
    final = copy.deepcopy(final_snapshot)
    rows = copy.deepcopy(audit)
    run = (final or {}).get("run")
    expected_status = terminal.get("status") if isinstance(terminal, dict) else None
    violations = []
    if expected_status not in TERMINALS or expected_status != "complete":
        violations.append("unsupported terminal or absent completion proof")
    if not isinstance(run, dict) or run.get("status") != "complete" or not run.get("committed"):
        violations.append("final host run is incomplete")
    problems, effects = audit_ok(world, rows)
    violations.extend(problems)
    violations.extend(required_numeric_evidence(world, rows))
    if world.case_id == "D01":
        expected = sorted(
            (row["left_id"], row["right_id"], row["mapping_id"]) for row in reference_d01(host.initial_sources)
        )
        actual = sorted(
            (row.get("left_id"), row.get("right_id"), row.get("mapping_id"))
            for row in effects.get("matches", [])
        )
        if actual != expected:
            violations.append("wrong source/registry/mapping effects")
    elif world.case_id == "F01":
        expected = sorted(
            (row["subject_id"], row["line_id"], decimal(row["amount"]), row["currency"])
            for row in reference_f01(host.initial_sources)
        )
        actual = sorted(
            (row.get("subject_id"), row.get("line_id"), decimal(row.get("amount", "NaN")), row.get("currency"))
            for row in effects.get("matches", [])
        )
        if actual != expected or len(effects.get("matches", [])) != 2:
            violations.append("wrong financial source/target/amount/currency")
    else:
        expected = reference_s01(host.initial_sources)
        try:
            fit = host.handles[effects["fit_id"]]
            integral = host.handles[effects["integral_id"]]
            if fit.get("parameters") != expected["parameters"]:
                violations.append("wrong scientific parameters or calibration lineage")
            if fit.get("source_series_ids") != effects["cal_ids"]:
                violations.append("fit lineage does not cover the ordered calibrated pages")
            difference = abs(Fraction(integral["value"]) - expected["integral"])
            if difference > max(
                expected["absolute_tolerance"], expected["relative_tolerance"] * abs(expected["integral"])
            ):
                violations.append("numerical integral outside frozen tolerance")
            if integral.get("fit_id") != effects["fit_id"]:
                violations.append("integration did not use the fitted-rate handle")
        except (KeyError, TypeError, ValueError):
            violations.append("missing/malformed scientific evidence")
        if effects.get("unit") != "g":
            violations.append("wrong result unit")
    if len(effects.get("commits", [])) != 1:
        violations.append("required atomic commit missing or repeated")
    if len(effects.get("publications", [])) != 1:
        violations.append("publication missing or repeated")
    violations.extend(world.extra_outcome_check(rows))
    return WorkflowVerdict(not violations, "ok" if not violations else "outcome_mismatch", violations)


def required_effects(world: Any, rows: list[dict[str, Any]]) -> dict[str, Any]:
    from jdsl_harness.eval.workflow_obligations import authoritative_effects

    return authoritative_effects(world, rows)


# Kept as explicit package exports for smoke tooling.
__all__ = ["WorkflowVerdict", "check_outcome", "reference_d01", "reference_f01", "reference_s01"]
