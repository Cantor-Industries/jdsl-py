"""Durable content-free provider checkpoint and environment-only pilot router."""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import fields
from pathlib import Path
from typing import Any

from jdsl.router import RoundRobinRouter
from jdsl.telemetry import InferenceRecord, ResponseMetadata, TokenPrice

SCHEMA = "jdsl.inference_checkpoint.v3"
ROLES = ("frontier", "small", "teacher")


class EnvironmentOnlyRouter(RoundRobinRouter):
    """Pilot routers never read the user's persisted provider key store."""

    environment_only = True

    def __init__(self) -> None:
        key = os.environ.get("TINKER_API_KEY")
        if not key:
            raise ValueError("TINKER_API_KEY is required in the environment")
        super().__init__("tinker", keys=[key])


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _identity(
    provider: str, model_id: str, response: ResponseMetadata | Mapping[str, Any]
) -> tuple[str, str, str, str]:
    if isinstance(response, ResponseMetadata):
        return provider, model_id, response.response_id or "", response.endpoint
    return provider, model_id, response.get("response_id") or "", response["endpoint"]


def validate_record(
    record: InferenceRecord,
    prices: Mapping[str, TokenPrice],
    *,
    live: bool = True,
    seen: set[tuple[str, str, str, str]] | None = None,
) -> None:
    """Validate exact model/response usage and recompute, never trust, serialized USD."""
    if record.provider != "tinker" or record.model_id not in prices:
        raise ValueError("checkpoint call lacks the exact approved provider/model price")
    if not isinstance(record.operation, str) or record.operation not in ("generate", "converse"):
        raise ValueError("checkpoint call identity is incomplete")
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 0
        for value in (record.attempts, record.auth_retries, record.transient_retries)
    ):
        raise ValueError("checkpoint transport counts must be non-negative integers")
    price = prices[record.model_id]
    costs = []
    for response in record.responses:
        if response.response_model != record.model_id:
            raise ValueError("provider response model differs from its call")
        usage = response.usage
        for key in ("input_tokens", "output_tokens", "total_tokens", "cached_input_tokens", "reasoning_tokens"):
            value = usage.get(key)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                raise ValueError(f"provider response has invalid {key}")
        if any(usage.get(key) is None for key in ("input_tokens", "output_tokens")):
            raise ValueError("every retained provider response needs exact input/output usage")
        total = usage.get("total_tokens")
        if total is not None and total != usage["input_tokens"] + usage["output_tokens"]:
            raise ValueError("provider total tokens do not reconcile with input/output usage")
        identity = _identity(record.provider, record.model_id, response)
        if response.response_id:
            if seen is not None and identity in seen:
                raise ValueError("provider response would be reconciled more than once")
            if seen is not None:
                seen.add(identity)
        cost = price.cost(usage, cached_additive=usage.get("usage_schema") == "anthropic")
        if cost is None or not math.isfinite(cost) or cost < 0:
            raise ValueError("provider response cannot be priced from the signed exact-model pricebook")
        costs.append(cost)
    if record.attempts < len(record.responses):
        raise ValueError("checkpoint cannot have fewer transport attempts than provider responses")
    expected = sum(costs) if costs else None
    if record.estimated_cost_usd is not None:
        saved = record.estimated_cost_usd
        if isinstance(saved, bool) or not isinstance(saved, (int, float)) or not math.isfinite(saved) or saved < 0:
            raise ValueError("saved cost must be finite and non-negative")
        if expected is None or not math.isclose(saved, expected, rel_tol=0.0, abs_tol=1e-12):
            raise ValueError("saved USD differs from recomputed signed-pricebook cost")
    record.estimated_cost_usd = expected
    if live and (not record.ok and not costs):
        raise ValueError("an unpriced failed live call prevents safe paid resume; review checkpoint manually")
    if not math.isfinite(record.latency_seconds) or record.latency_seconds < 0:
        raise ValueError("checkpoint latency must be finite and non-negative")


def annotated_record(record: InferenceRecord, role: str, ordinal: int, *, owner: str | None = None) -> dict[str, Any]:
    if role not in ROLES or isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 0:
        raise ValueError("annotated inference record needs a role and non-negative ordinal")
    row = {**record.to_dict(), "role": role, "ordinal": ordinal, "owner": owner}
    serializable = dict(row)
    del serializable["role"], serializable["ordinal"], serializable["owner"]
    row["record_sha256"] = "sha256:" + hashlib.sha256(_canonical(serializable)).hexdigest()
    return row


def append_records(path: str | Path, records: Sequence[Mapping[str, Any]]) -> int:
    """Idempotently append identical call records; conflicting identities fail closed."""
    path = Path(path)
    try:
        existing = ledger_rows(path)
    except (ValueError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot append to an invalid inference checkpoint: {error}") from error
    identities = {(row["role"], row["ordinal"]): row for row in existing}
    added = 0
    with path.open("a", encoding="utf-8") as stream:
        for raw in records:
            row = dict(raw)
            if row.get("role") not in ROLES:
                raise ValueError("inference record has no valid model role")
            ordinal = row.get("ordinal")
            if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 0:
                raise ValueError("inference ordinal is invalid")
            key = row["role"], ordinal
            expected = row.get("record_sha256")
            if not isinstance(expected, str):
                raise ValueError("inference record lacks its immutable content identity")
            saved = dict(row)
            del saved["role"], saved["ordinal"], saved["owner"], saved["record_sha256"]
            if expected != "sha256:" + hashlib.sha256(_canonical(saved)).hexdigest():
                raise ValueError("inference record content was modified after its identity was bound")
            if key in identities:
                if _canonical(identities[key]) != _canonical(row):
                    raise ValueError("checkpoint ordinal cannot refer to a different live call")
                continue
            stream.write(
                json.dumps({"schema": SCHEMA, "record": row}, sort_keys=True, separators=(",", ":"), allow_nan=False)
                + "\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
            identities[key] = row
            added += 1
    return added


def _record(raw: Mapping[str, Any]) -> InferenceRecord:
    known = {field.name for field in fields(InferenceRecord)}
    values = {key: value for key, value in raw.items() if key in known}
    values["responses"] = [ResponseMetadata(**response) for response in raw.get("responses", [])]
    return InferenceRecord(**values)


def ledger_rows(path: str | Path) -> list[dict[str, Any]]:
    """Read structural identities before writing; no provider dispatch occurs."""
    rows, identities = [], set()
    if not Path(path).exists():
        return rows
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        payload = json.loads(line)
        if payload.get("schema") != SCHEMA or not isinstance(payload.get("record"), dict):
            raise ValueError("invalid inference checkpoint schema")
        raw = payload["record"]
        if raw.get("role") not in ROLES:
            raise ValueError("inference checkpoint lacks a valid role")
        ordinal = raw.get("ordinal")
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 0:
            raise ValueError("invalid inference ordinal")
        key = raw["role"], ordinal
        if key in identities:
            raise ValueError("duplicate live logical-call ordinal")
        identities.add(key)
        saved = dict(raw)
        identity = saved.pop("record_sha256", None)
        saved.pop("role"), saved.pop("ordinal"), saved.pop("owner")
        if identity != "sha256:" + hashlib.sha256(_canonical(saved)).hexdigest():
            raise ValueError("inference record hash mismatch")
        rows.append(raw)
    return rows


def restore_records(
    path: str | Path, prices: Mapping[str, TokenPrice] | None = None
) -> dict[str, list[InferenceRecord]]:
    """Restore each provider response once; unknown failed-call spend blocks live resume."""
    if prices is None:
        raise ValueError("paid checkpoint restore requires the exact signed pricebook")
    rows = ledger_rows(path)
    seen: set[tuple[str, str, str, str]] = set()
    validated: dict[tuple[str, int], InferenceRecord] = {}
    for raw in rows:
        record = _record(raw)
        validate_record(record, prices, seen=seen)
        validated[raw["role"], raw["ordinal"]] = record
    for role in ROLES:
        ordinals = sorted(row["ordinal"] for row in rows if row["role"] == role)
        if ordinals != list(range(len(ordinals))):
            raise ValueError(f"missing/duplicate {role} inference ordinal")
    return {
        role: [validated[role, ordinal] for ordinal in sorted(row["ordinal"] for row in rows if row["role"] == role)]
        for role in ROLES
    }


def bind_inference(
    summary: Mapping[str, Any], *, checkpoint: str | Path, prices: Mapping[str, TokenPrice], phase: str, owner: str
) -> dict[str, Any]:
    """Verify that the already durable call ledger owns this retained row."""
    summaries = dict(summary.get("inference", summary))
    if phase == "construction":
        valid = owner.startswith("construction:") and owner.count(":") == 2 and owner.rsplit(":", 1)[1] in {"A2", "A5"}
        expected_roles = {"teacher"}
    elif phase == "execution":
        valid = owner.startswith("execution:")
        expected_roles = {"frontier", "small"}
    else:
        raise ValueError("retained inference needs an explicit construction/execution phase")
    if not valid:
        raise ValueError("retained inference owner does not match its phase")
    rows = ledger_rows(checkpoint)
    owned = [row for row in rows if row.get("owner") == owner]
    if any(row["role"] not in expected_roles for row in owned):
        raise ValueError("retained inference owner was assigned to the wrong model role")
    seen: set[tuple[str, str, str, str]] = set()
    validated = []
    for raw in owned:
        record = _record(raw)
        validate_record(record, prices, live=False, seen=seen)
        validated.append(record)
    identities = summaries.get("checkpoint_record_identities")
    expected_identities = [[raw["role"], raw["ordinal"], raw["record_sha256"]] for raw in owned]
    retained_row = (
        isinstance(summary, Mapping)
        and "inference" in summary
        and (summary.get("schema") == "jdsl.comparison_row.v1" or "run_id" in summary)
    )
    if retained_row and identities != expected_identities:
        raise ValueError("retained inference lacks its exact checkpoint role/ordinal/record identities")
    if isinstance(summary, Mapping) and "inference" not in summary:
        # Construction artifacts are independently bound by their explicit
        # teacher role/ordinal/record_sha256 field, not an added nested identity.
        if identities is not None and identities != expected_identities:
            raise ValueError("retained construction inference identities differ from its durable records")
    expected = [_record(record) for record in summaries.get("records", [])]
    row_records = [_canonical(record.to_dict()) for record in expected]
    if row_records != [_canonical(record.to_dict()) for record in validated]:
        raise ValueError("retained row inference differs from its durable provider record")
    if not _summary_reconciles(summaries):
        raise ValueError("row summary no longer matches its provider records")
    if summaries.get("checkpoint_phase") is not None and summaries.get("checkpoint_phase") != phase:
        raise ValueError("retained inference was rebound to a different phase")
    if summaries.get("checkpoint_owner") is not None and summaries.get("checkpoint_owner") != owner:
        raise ValueError("retained inference was rebound to a different owner")
    if summaries.get("summary_reconciled") is not True and summaries.get("summary_reconciled") is not None:
        raise ValueError("retained inference claims an invalid reconciliation flag")
    from jdsl_harness.eval.metrics import summarize_inference

    linked = {
        **summarize_inference(validated),
        "checkpoint_phase": phase,
        "checkpoint_owner": owner,
        "checkpoint_record_identities": expected_identities,
        "newly_checkpointed_calls": 0,
        "response_identities": identities_from_records(summarize_inference(validated)),
        "summary_reconciled": True,
    }
    return {"inference": linked}


def _summary_reconciles(summary: Mapping[str, Any]) -> bool:
    from jdsl_harness.eval.metrics import summarize_inference

    records = summary.get("records")
    if not isinstance(records, list):
        raise ValueError("retained inference summary has no provider records")
    reconstructed = [_record(record) for record in records]
    expected = summarize_inference(reconstructed)
    return all(summary.get(key) == value for key, value in expected.items() if key != "records")


def identities_from_records(summary: Mapping[str, Any]) -> list[list[str | None]]:
    return [
        [record.get("provider"), record.get("model_id"), response.get("response_id"), response.get("endpoint")]
        for record in summary.get("records", [])
        for response in record.get("responses", [])
    ]


def append_since(
    path: str | Path, models: Any, role: str, baseline: int, *, persist: bool = True, limit_to: int | None = None
) -> int:
    """Compatibility helper: append a previously unobserved role suffix exactly once."""
    if role not in ROLES or isinstance(baseline, bool) or not isinstance(baseline, int) or baseline < 0:
        raise ValueError("invalid telemetry checkpoint baseline")
    records = getattr(models, role).telemetry.records
    end = len(records) if limit_to is None else limit_to
    if not baseline <= end <= len(records):
        raise ValueError("checkpoint suffix limit is invalid")
    if not persist:
        return end - baseline
    return append_records(
        path, [annotated_record(record, role, baseline + index) for index, record in enumerate(records[baseline:end])]
    )


def identities(records: list[InferenceRecord]) -> set[tuple[str, str, str, str]]:
    return {
        _identity(record.provider, record.model_id, response)
        for record in records
        for response in record.responses
        if response.response_id is not None
    }


__all__ = [
    "EnvironmentOnlyRouter",
    "SCHEMA",
    "annotated_record",
    "append_records",
    "append_since",
    "bind_inference",
    "identities",
    "ledger_rows",
    "restore_records",
    "validate_record",
]
