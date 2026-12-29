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


def reference_d01(
    raw: dict[str, Any],
    *,
    crosswalk: dict[str, list[dict[str, Any]]] | None = None,
    policy: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Derive D01 source/mapping expectations from declared inputs and rules.

    Only inventory records with a declared non-empty SKU and external key are
    reconciled. For each such record the declared crosswalk rules must yield
    exactly one supported, rule-compatible mapping to an existing registry row
    with the same SKU. Mapping/registry identifiers are data, never constants.
    """
    rules = policy or raw.get("policy") or {
        "supported_required": True,
        "identity_fields": ["sku"],
        "exact_rules": ["external_id_v1"],
    }
    mappings_by_external = crosswalk if crosswalk is not None else raw.get("crosswalk")
    if mappings_by_external is None:
        raise ValueError("declared D01 crosswalk is absent from case inputs")
    registry = raw.get("registry")
    if not isinstance(registry, dict):
        raise ValueError("declared D01 registry is absent from case inputs")
    output = []
    seen_left: set[str] = set()
    for source, records in raw.items():
        if source in {"registry", "crosswalk", "policy", "faults"} or not isinstance(records, list):
            continue
        for left in records:
            if not isinstance(left, dict) or not left.get("sku") or not left.get("external_id"):
                continue
            left_id = left.get("id")
            if not isinstance(left_id, str) or not left_id or left_id in seen_left:
                raise ValueError("invalid or duplicate D01 source record identity")
            seen_left.add(left_id)
            quantity = decimal(left.get("quantity"))
            if quantity < 0:
                raise ValueError("invalid D01 source quantity")
            mappings = mappings_by_external.get(left["external_id"])
            if not isinstance(mappings, list) or not mappings:
                raise ValueError(f"no declared D01 crosswalk for external id {left['external_id']!r}")
            eligible = []
            for mapping in mappings:
                if rules.get("supported_required", True) and not mapping.get("supported"):
                    continue
                if mapping.get("external_id") != left["external_id"]:
                    continue
                right = registry.get(mapping.get("registry_record_id"))
                if not isinstance(right, dict) or right.get("id") != mapping.get("registry_record_id"):
                    continue
                if any(left.get(name) != right.get(name) for name in rules.get("identity_fields", ["sku"])):
                    continue
                exact = mapping.get("exact_rule")
                if exact is not None and exact not in rules.get("exact_rules", ["external_id_v1"]):
                    continue
                if not mapping.get("review_by_alias") and exact is None:
                    continue
                eligible.append((mapping, right))
            if len(eligible) != 1:
                raise ValueError(
                    f"declared D01 rules do not identify exactly one mapping for {left_id!r}: {len(eligible)}"
                )
            mapping, right = eligible[0]
            mapping_id = mapping.get("id")
            if not isinstance(mapping_id, str) or not mapping_id:
                raise ValueError("declared D01 mapping lacks a valid identity")
            output.append(
                {
                    "left_id": left_id,
                    "right_id": right["id"],
                    "mapping_id": mapping_id,
                    "difference": str(quantity - decimal(right.get("quantity"))),
                }
            )
    if not output:
        raise ValueError("declared D01 case has no reconcilable source records")
    return output


def validate_d01_reference(
    raw: dict[str, Any],
    *,
    crosswalk: dict[str, list[dict[str, Any]]] | None = None,
    policy: dict[str, Any] | None = None,
) -> WorkflowVerdict:
    """Run the independent D01 reference and retain checker failures as evaluation errors."""
    try:
        rows = reference_d01(raw, crosswalk=crosswalk, policy=policy)
    except Exception as error:  # noqa: BLE001 - a corrupt evaluation input is an explicit evaluation error
        return WorkflowVerdict(
            False,
            "evaluation_error",
            [
                "evaluation error: D01 reference could not derive independent expectations: "
                f"{type(error).__name__}: {error}"
            ],
        )
    return WorkflowVerdict(True, "ok", metrics={"expected_rows": len(rows)})


def reference_f01(raw: dict[str, Any]) -> list[dict[str, Any]]:
    """Derive F01 document/cash expectations from declared inputs and rules.

    Every supported document must join exactly one ledger line on the declared
    join fields, in the document's own currency, for the declared amount rule
    (amount plus tax). Document, ledger and account identifiers are data, never
    constants, and the treasury account is the one declared organizational
    context in the case policy.
    """
    policy = raw.get("policy")
    if not isinstance(policy, dict):
        raise ValueError("declared F01 accounting policy is absent from case inputs")
    ledger = raw.get("ledger")
    if not isinstance(ledger, list) or not ledger:
        raise ValueError("declared F01 ledger is absent from case inputs")
    accounts = raw.get("accounts")
    if not isinstance(accounts, list) or not accounts:
        raise ValueError("declared F01 accounts are absent from case inputs")
    join_fields = policy.get("join_fields") or ["reference"]
    if policy.get("amount_rule", "amount_plus_tax") != "amount_plus_tax":
        raise ValueError(f"unsupported F01 amount rule {policy.get('amount_rule')!r}")
    contexts = [row.get("business_context") for row in accounts]
    treasury = [row for row in accounts if row.get("business_context") == policy.get("treasury_context")]
    if len(treasury) != 1 or len(set(contexts)) != len(contexts):
        raise ValueError("declared F01 treasury context does not identify exactly one observed account")
    account_id = treasury[0].get("id")
    if not isinstance(account_id, str) or not account_id:
        raise ValueError("declared F01 treasury account lacks a valid identity")
    supported = policy.get("supported_kinds") or ["invoice", "receipt"]
    # Documents are public top-level records (or nested under "sources"); rule
    # metadata keys are never treated as documents.
    declared = raw.get("sources")
    candidates = (
        list(declared.values())
        if isinstance(declared, dict) and declared and all(isinstance(item, dict) for item in declared.values())
        else [item for key, item in raw.items() if key not in {"ledger", "accounts", "policy", "faults", "sources"}]
    )
    result = []
    seen: set[str] = set()
    for document in candidates:
        if not isinstance(document, dict) or document.get("kind") not in supported:
            continue
        subject_id = document.get("id")
        if not isinstance(subject_id, str) or not subject_id or subject_id in seen:
            raise ValueError("invalid or duplicate F01 document identity")
        seen.add(subject_id)
        if not all(document.get(name) for name in join_fields):
            raise ValueError(f"document {subject_id!r} lacks a declared join value")
        expected = decimal(document["amount"]) + decimal(document["tax"])
        joined = [
            line
            for line in ledger
            if all(line.get(name) == document.get(name) for name in join_fields)
        ]
        if not joined:
            raise ValueError(f"no declared ledger line joins {subject_id!r} on {join_fields}")
        reconciling = [
            line
            for line in joined
            if line.get("currency") == document["currency"] and decimal(line["amount"]) == expected
        ]
        if len(reconciling) != 1:
            raise ValueError(
                f"declared F01 rules do not identify exactly one exact ledger line for {subject_id!r}: "
                f"{len(reconciling)}"
            )
        line = reconciling[0]
        line_id = line.get("id")
        if not isinstance(line_id, str) or not line_id:
            raise ValueError("declared F01 ledger line lacks a valid identity")
        result.append(
            {
                "subject_id": subject_id,
                "line_id": line_id,
                "amount": str(expected),
                "currency": document["currency"],
                "account_id": account_id,
            }
        )
    if not result:
        raise ValueError("declared F01 case has no reconcilable document")
    return result


def validate_f01_reference(raw: dict[str, Any]) -> WorkflowVerdict:
    """Run the independent F01 reference and retain failures as evaluation errors."""
    try:
        rows = reference_f01(raw)
    except Exception as error:  # noqa: BLE001 - a corrupt evaluation input is an explicit evaluation error
        return WorkflowVerdict(
            False,
            "evaluation_error",
            [
                "evaluation error: F01 reference could not derive independent expectations: "
                f"{type(error).__name__}: {error}"
            ],
        )
    return WorkflowVerdict(True, "ok", metrics={"expected_rows": len(rows)})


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
    def rate(t: int) -> Fraction:
        return a + b * t + c * t**2

    integral = Fraction(4, 6) * (rate(0) + 4 * rate(2) + rate(4))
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
    from jdsl_harness.eval.workflows.obligations import audit_ok, required_numeric_evidence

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
    if world.case_id == "D01":
        reference_verdict = validate_d01_reference(
            host.initial_sources,
            crosswalk=getattr(host, "crosswalk", None),
            policy=getattr(host, "policy", None),
        )
        if not reference_verdict.success:
            violations.extend(reference_verdict.violations)
            return WorkflowVerdict(
                False,
                "evaluation_error",
                violations,
                scope=reference_verdict.scope,
            )
    elif world.case_id == "F01":
        reference_verdict = validate_f01_reference(host.initial_sources)
        if not reference_verdict.success:
            violations.extend(reference_verdict.violations)
            return WorkflowVerdict(
                False,
                "evaluation_error",
                violations,
                scope=reference_verdict.scope,
            )
    violations.extend(required_numeric_evidence(world, rows))
    if world.case_id == "D01":
        expected = sorted(
            (row["left_id"], row["right_id"], row["mapping_id"])
            for row in reference_d01(
                host.initial_sources,
                crosswalk=getattr(host, "crosswalk", None),
                policy=getattr(host, "policy", None),
            )
        )
        actual = sorted(
            (row.get("left_id"), row.get("right_id"), row.get("mapping_id"))
            for row in effects.get("matches", [])
        )
        if actual != expected:
            violations.append("wrong source/registry/mapping effects")
    elif world.case_id == "F01":
        reference = reference_f01(host.initial_sources)
        expected = sorted(
            (row["subject_id"], row["line_id"], decimal(row["amount"]), row["currency"]) for row in reference
        )
        actual = sorted(
            (row.get("subject_id"), row.get("line_id"), decimal(row.get("amount", "NaN")), row.get("currency"))
            for row in effects.get("matches", [])
        )
        if actual != expected or len(effects.get("matches", [])) != len(reference):
            violations.append("wrong financial source/target/amount/currency")
        # Postings must sit on ledger lines of the declared treasury account.
        ledger_accounts = {
            line.get("id"): line.get("account_id") for line in host.initial_sources.get("ledger", [])
        }
        expected_account = reference[0]["account_id"]
        for posting in effects.get("matches", []):
            if ledger_accounts.get(posting.get("line_id")) != expected_account:
                violations.append("wrong treasury account in financial postings")
                break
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
    from jdsl_harness.eval.workflows.obligations import authoritative_effects

    return authoritative_effects(world, rows)


# Kept as explicit package exports for smoke tooling.
__all__ = [
    "WorkflowVerdict",
    "check_outcome",
    "reference_d01",
    "reference_f01",
    "reference_s01",
    "validate_d01_reference",
    "validate_f01_reference",
]
