"""Versioned public engineering annotations, counted from actual routes."""

from collections import Counter
from decimal import Decimal
from typing import Any

ROUTE_COUNTS = {
    "D01": {
        "create_run": 1,
        "list_batches": 1,
        "get_manifest": 2,
        "get_schema": 1,
        "fetch_records": 4,
        "validate_record": 2,
        "normalize_record": 2,
        "get_crosswalk": 2,
        "infer": 1,
        "get_record": 2,
        "compute_field_difference": 2,
        "classify_difference": 2,
        "get_batch_state": 2,
        "stage_match": 2,
        "commit_reconciliation": 1,
        "close_run": 1,
        "publish_reconciliation": 1,
    },
    "F01": {
        "create_run": 1,
        "list_documents": 1,
        "read_document": 2,
        "validate_document": 2,
        "list_accounts": 1,
        "infer": 1,
        "get_account": 1,
        "list_ledger_entries": 2,
        "list_statement_lines": 2,
        "match_candidates": 2,
        "compute_document_difference": 2,
        "classify_difference": 2,
        "get_posting": 2,
        "stage_reconciliation": 2,
        "commit_reconciliation": 1,
        "close_reconciliation": 1,
        "publish_reconciliation": 1,
    },
    "S01": {
        "create_run": 1,
        "list_datasets": 1,
        "infer": 1,
        "get_dataset": 2,
        "get_instrument_profile": 1,
        "get_model_spec": 1,
        "convert_units": 2,
        "calibrate_samples": 2,
        "fit_model": 1,
        "integrate_series": 1,
        "validate_observations": 1,
        "compute_residuals": 1,
        "check_convergence": 1,
        "check_discretization": 1,
        "check_invariants": 1,
        "estimate_uncertainty": 1,
        "stage_result": 1,
        "commit_verification": 1,
        "publish_verification": 1,
    },
}
TERMINALS = {"D01": "close_run", "F01": "close_reconciliation", "S01": "commit_verification"}
COMMITS = {"D01": "commit_reconciliation", "F01": "commit_reconciliation", "S01": "commit_verification"}
PUBLISH = {"D01": "publish_reconciliation", "F01": "publish_reconciliation", "S01": "publish_verification"}


def structural_annotation(world: Any) -> dict[str, Any]:
    counts = ROUTE_COUNTS[world.case_id]
    return {
        "schema": "jdsl.workflow_structure.v1",
        "scope": "public_engineering_smoke_non_credit",
        "case_id": world.case_id,
        "family": world.family,
        "contract_revision": world.contract_revision,
        "tool_registry_revision": "engineering-unfrozen-v1",
        "terminal": "complete",
        "reference_paths": [{"id": "primary", "meaningful_dispatches": sum(counts.values()), "composition": counts}],
        "residual_decisions": [
            {
                "id": world.residual_id,
                "producer": world.residual_producer,
                "decision": "observed_org_role_or_event_mapping",
            }
        ],
        "independence": "locally_authored_checker_pending_external_signoff",
        "count_issue": (
            "D01's multiplicities total 28 despite its historical 29 headline; padding is forbidden."
            if world.case_id == "D01" else
            "F01 has no unresolved operation-count discrepancy."
            if world.case_id == "F01" else
            "S01 is the declared 22-operation no-cumulative-comparison control; fit residual is host-internal."
        ),
        "scientific_tolerances": {"absolute": "1e-8", "relative": "0"},
        "artifact_policy": "one artifact per constructed arm per family; at most three independent training episodes",
        "scientific_denominator": False,
    }


def actual_operations(rows: list[dict[str, Any]], calls: int) -> Counter[str]:
    result = Counter(row["tool"] for row in rows if not row.get("idempotent_replay"))
    result["infer"] = calls
    return result


def audit_ok(world: Any, rows: list[dict[str, Any]]) -> tuple[list[str], dict[str, Any]]:
    errors = []
    if not rows:
        return ["empty tool audit"], {}
    for row in rows:
        if row.get("tool") not in world.tool_specs():
            errors.append(f"unexpected protected/collateral operation: {row.get('tool')}")
        if row.get("status") == "uncertain" or row.get("effect") == "unknown":
            errors.append("uncertain effect cannot count as committed")
    effects = authoritative_effects(world, rows)
    return errors, effects


def successful(rows: list[dict[str, Any]], tools: set[str]) -> dict[str, dict[str, Any]]:
    selected = {}
    for row in rows:
        if row.get("tool") not in tools or row.get("status") != "ok" or row.get("idempotent_replay"):
            continue
        envelope = row.get("envelope")
        if not isinstance(envelope, dict):
            continue
        body = envelope.get("result") or {}
        key = body.get("series_id") or body.get("calibrated_series_id")
        if key:
            selected[key] = {"body": body, "row": row, "envelope": envelope}
    return selected


def authoritative_effects(world: Any, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Recover result evidence from immutable host envelopes, not agent summaries."""
    final = world.host.public_state()
    run = final.get("run") or {}
    commits = [
        row
        for row in rows
        if row["tool"] == COMMITS[world.case_id]
        and row["status"] == "ok"
        and row["effect"] == "committed"
        and not row.get("idempotent_replay")
    ]
    publications = [
        row
        for row in rows
        if row["tool"] == PUBLISH[world.case_id]
        and row["status"] == "ok"
        and row["effect"] == "committed"
        and not row.get("idempotent_replay")
    ]
    result: dict[str, Any] = {"commits": commits, "publications": publications}
    if world.case_id == "D01":
        result["matches"] = final.get("effects", {}).get("matches", [])
    elif world.case_id == "F01":
        result["matches"] = run.get("postings", [])
    else:
        for row in rows:
            if row["tool"] != "stage_result" or row["status"] != "ok" or row["idempotent_replay"]:
                continue
            args = row["arguments"]
            fit_id = next((x for x in args["value_references"] if x.startswith("fit-")), None)
            integral_id = next((x for x in args["value_references"] if x.startswith("integral-")), None)
            result.update(
                {
                    "fit_id": fit_id,
                    "integral_id": integral_id,
                    "cal_ids": [
                        row["envelope"]["result"]["calibrated_series_id"]
                        for row in rows
                        if row["tool"] == "calibrate_samples" and row["status"] == "ok"
                        and row["envelope"].get("result", {}).get("calibrated_series_id")
                    ],
                    "unit": args["units"],
                    "evidence_ids": args["evidence_ids"],
                }
            )
    return result


def required_numeric_evidence(world: Any, rows: list[dict[str, Any]]) -> list[str]:
    errors = []
    case = world.case_id
    required = [
        "compute_field_difference"
        if case == "D01"
        else "compute_document_difference"
        if case == "F01"
        else "check_convergence"
    ]
    from jdsl_harness.eval.workflows.reference import reference_d01, reference_f01, reference_s01

    if case in {"D01", "F01"}:
        reference = (
            reference_d01(
                world.host.initial_sources,
                crosswalk=getattr(world.host, "crosswalk", None),
                policy=getattr(world.host, "policy", None),
            )
            if case == "D01" else reference_f01(world.host.initial_sources)
        )
        expected = {(row.get("left_id", row.get("subject_id")), row.get("right_id")) for row in reference}
        if case == "F01":
            expected = {(row["subject_id"], "match-" + row["line_id"]) for row in reference}
        actual = set()
        for row in rows:
            if row["tool"] != required[0] or row["status"] != "ok":
                continue
            envelope = row.get("envelope") or {}
            result = envelope.get("result") or {}
            args = row["arguments"]
            if case == "D01":
                source = next(x for x in reference if x["left_id"] == args["left_id"])
                expected_difference = source["difference"]
                if result.get("difference") != expected_difference:
                    errors.append("wrong exact field difference")
                actual.add((args["left_id"], args["right_id"]))
            else:
                source = next(x for x in reference if x["subject_id"] == args["subject_id"])
                if Decimal(result.get("amount_difference", "NaN")) != 0 or result.get("currency") != source["currency"]:
                    errors.append("wrong exact monetary difference")
                actual.add((args["subject_id"], args["candidate_id"]))
        if actual != expected:
            errors.append("missing observed exact source arithmetic")
    else:
        reference = reference_s01(world.host.initial_sources)
        for tool in ("check_convergence", "check_discretization", "check_invariants", "estimate_uncertainty"):
            row = next((row for row in rows if row["tool"] == tool and row["status"] == "ok"), None)
            if row is None:
                errors.append(f"missing independent numerical certificate: {tool}")
        for row in rows:
            if row["tool"] == "compute_residuals" and row["status"] == "ok":
                result = row["envelope"]["result"]
                if result.get("max_absolute") != "0" or result.get("grid_type") not in {
                    "fit_grid",
                    "integral_vs_cumulative_observation_grid",
                }:
                    errors.append("wrong residual grid or value")
        if not any(row["tool"] == "fit_model" for row in rows):
            errors.append("fit evidence missing")
    return errors


__all__ = [
    "ROUTE_COUNTS",
    "structural_annotation",
    "actual_operations",
    "audit_ok",
    "authoritative_effects",
    "required_numeric_evidence",
]
