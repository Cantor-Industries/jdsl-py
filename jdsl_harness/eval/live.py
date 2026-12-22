"""Approval-gated admission and source-pinned Tinker pilot planning.

No function in this module fetches a catalog, installs a tokenizer, approves
spending, or by itself dispatches inference. ``registry_for`` constructs local
adapters only after all caller-supplied prerequisites have been checked.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from jdsl.config import provider_for_model, tinker_base_url_for_model
from jdsl.provider import LanguageModel
from jdsl.telemetry import InferenceTelemetry, TokenPrice
from jdsl_harness.eval.checkpoint import EnvironmentOnlyRouter, restore_records
from jdsl_harness.eval.comparison import ModelRegistry
from jdsl_harness.eval.config import MODEL_ENVIRONMENT, ExperimentConfig, ModelSpec

PRICE_SOURCE_REFERENCE = "TINKER_SERVERLESS_PRICE_SOURCE"
PRICE_FIELDS = ("input", "cached_input", "output")
ROLES = tuple(MODEL_ENVIRONMENT)
PUBLIC_KEYS = {
    "price_version",
    "version",
    "track",
    "repeats",
    "repair_rounds",
    "step_limit",
    "time_limit_seconds",
    "memory_limit_mb",
    "context_chars",
    "bootstrap_samples",
    "bootstrap_seed",
    "resume_chunks",
    "hourly_rate_usd",
    "max_spend_usd",
    "max_provider_calls",
    "max_transport_attempts",
    "request_timeout_seconds",
    "construction_digest",
    "private_manifest_digest",
}


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def canonical_digest(value: Any) -> str:
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def read_price_source(path: str | Path) -> tuple[bytes, list[dict[str, Any]], str]:
    data = Path(path).read_bytes()
    document = json.loads(data)
    rows = document.get("models") if isinstance(document, dict) else document
    if not isinstance(rows, list) or not rows:
        raise ValueError("Tinker pricebook must contain a non-empty model array")
    return data, rows, sha256(data)


def _dollars(value: Any, field: str) -> float:
    if not isinstance(value, str) or not value.startswith("$"):
        raise ValueError(f"missing/unrecognized Tinker {field} price")
    number = float(value[1:])
    if not math.isfinite(number) or number < 0:
        raise ValueError("prices must be finite and non-negative")
    return number


def _context(value: Any) -> int:
    if not isinstance(value, str) or not value.upper().endswith("K"):
        raise ValueError(f"unrecognized model context {value!r}")
    number = int(value[:-1]) * 1024
    if number < 1:
        raise ValueError("model context must be positive")
    return number


def pricebook(
    path: str | Path, *, expected_version: str | None = None, model_ids: Sequence[str] = ()
) -> tuple[dict[str, TokenPrice], dict[str, Any]]:
    """Read an authenticated local snapshot; published values are not a quote."""
    data, rows, version = read_price_source(path)
    if expected_version is not None and version != expected_version:
        raise ValueError("selected pricebook differs from the signed source digest")
    ids, prices, contexts = set(), {}, {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("pricebook rows must be objects")
        model_id = row.get("tinker_id")
        if not isinstance(model_id, str) or model_id in ids:
            raise ValueError(f"missing/duplicate Tinker model ID: {model_id!r}")
        ids.add(model_id)
        if model_ids and model_id not in model_ids:
            continue
        if provider_for_model(model_id) != "tinker" or not model_id.endswith(":serving"):
            raise ValueError(f"not an exact Tinker serving model ID: {model_id!r}")
        if "base" in str(row.get("name", "")).lower():
            raise ValueError("base models are not admitted to this chat/tool pilot")
        values = [_dollars(row.get(field), field) / 1_000_000 for field in PRICE_FIELDS]
        prices[model_id] = TokenPrice(values[0], values[2], values[1])
        contexts[model_id] = _context(row.get("context"))
    if set(model_ids) - set(prices):
        raise ValueError(f"model IDs absent from source pricebook: {sorted(set(model_ids) - set(prices))}")
    return prices, {
        "source_url": PRICE_SOURCE_REFERENCE,
        "source_sha256": version,
        "source_bytes": len(data),
        "contexts": contexts,
    }


def model_specs(document: Mapping[str, Any], source: str | Path) -> dict[str, ModelSpec]:
    _, catalog = pricebook(source, model_ids=[document[role]["model_id"] for role in ROLES])
    specs = {}
    for role in ROLES:
        raw = dict(document[role])
        if raw.get("model_id") not in catalog["contexts"]:
            raise ValueError(f"{role}: no exact published serving ID")
        metadata = {
            **raw.get("provider_metadata", {}),
            "provider": "tinker",
            "endpoint": tinker_base_url_for_model(raw["model_id"]),
            "context_tokens": catalog["contexts"][raw["model_id"]],
            "price_version": catalog["source_sha256"],
            "price_source_url": PRICE_SOURCE_REFERENCE,
        }
        specs[role] = ModelSpec(
            **{
                **raw,
                "catalog_checked": True,
                "context_checked": True,
                "pricing_checked": True,
                "provider_metadata": metadata,
            }
        )
    return specs


def estimated_ceiling(document: Mapping[str, Any], families: Sequence[Any], source: str | Path) -> dict[str, Any]:
    """Exact uncached reservations, counted over true per-arm operation limits."""
    cases = _case_count(families)
    specs = model_specs(document, source)
    prices, catalog = pricebook(source, model_ids=[spec.model_id or "" for spec in specs.values()])
    costs = {role: _decimal_cost(specs[role], prices[specs[role].model_id or ""]) for role in ROLES}
    published = {row["tinker_id"]: row for row in read_price_source(source)[1]}
    steps = document["step_limit"]
    plans = {
        "A0": (("frontier", steps),),
        "A1": (("frontier", steps), ("small", steps)),
        "A2": (("frontier", steps), ("small", steps)),
        "A4": (("small", steps),),
        "A5": (("small", steps),),
        "A8": (("small", steps),),
    }
    arms, totals, total, calls = {}, {}, Decimal(0), 0
    rows = cases * document["repeats"]
    for arm, plan in plans.items():
        arm_calls = sum(count for _, count in plan) * rows
        arm_cost = sum(costs[role] * count * rows for role, count in plan)
        one_attempt = sum(costs[role] * count for role, count in plan)
        arms[arm] = {
            "rows": rows,
            "reservations_per_row": dict(plan),
            "per_case_one_attempt_usd": format(one_attempt, "f"),
            "one_attempt_tokens": {
                "input": sum(specs[role].provider_metadata["max_input_tokens"] * count for role, count in plan),
                "output": sum(specs[role].max_tokens * count for role, count in plan),
            },
            "logical_provider_calls": arm_calls,
            "uncached_ceiling_usd": format(arm_cost, "f"),
            "five_attempt_ceiling_usd": format(arm_cost * 5, "f"),
        }
        total += arm_cost
        calls += arm_calls
        totals[arm] = arm_cost
    teacher_calls = 2 * _family_count(families)
    teacher = costs["teacher"] * teacher_calls
    retry_total = (total + teacher) * 5
    budget = Decimal(str(document["max_spend_usd"]))
    return {
        "schema": "jdsl.pilot_estimate.v2",
        "status": "planning_ceiling_not_usage_or_quote",
        "currency": "USD",
        "cases": cases,
        "repeats": document["repeats"],
        "per_arm_tokens": {
            arm: {
                "input": arms[arm]["one_attempt_tokens"]["input"] * document["repeats"],
                "output": arms[arm]["one_attempt_tokens"]["output"] * document["repeats"],
            }
            for arm in arms
        },
        "models": {
            role: {
                "model_id": specs[role].model_id,
                "published_per_million_usd": {field: published[specs[role].model_id][field] for field in PRICE_FIELDS},
                "max_input_tokens": specs[role].provider_metadata["max_input_tokens"],
                "max_output_tokens": specs[role].max_tokens,
                "per_attempt_reservation_usd": format(costs[role], "f"),
            }
            for role in ROLES
        },
        "arms": arms,
        "teacher_construction": {
            "calls": teacher_calls,
            "families": _family_count(families),
            "uncached_ceiling_usd": format(teacher, "f"),
            "five_attempt_ceiling_usd": format(teacher * 5, "f"),
        },
        "execution_uncached_ceiling_usd": format(total, "f"),
        "execution_five_attempt_ceiling_usd": format(total * 5, "f"),
        "total_uncached_ceiling_usd": format(total + teacher, "f"),
        "total_five_attempt_ceiling_usd": format(retry_total, "f"),
        "total_tokens_ceiling": {
            "input": sum(row["one_attempt_tokens"]["input"] * document["repeats"] for row in arms.values())
            + teacher_calls * specs["teacher"].provider_metadata["max_input_tokens"],
            "output": sum(row["one_attempt_tokens"]["output"] * document["repeats"] for row in arms.values())
            + teacher_calls * specs["teacher"].max_tokens,
        },
        "logical_provider_calls_ceiling": calls + teacher_calls,
        "max_transport_attempts": (calls + teacher_calls) * 5,
        "hard_spend_limit_usd": str(document["max_spend_usd"]),
        "within_hard_limit_including_retry_reservations": retry_total <= budget,
        "provider_call_cap": document.get("max_provider_calls"),
        "within_logical_call_cap": calls + teacher_calls <= document.get("max_provider_calls", 0),
        "pricebook_source": PRICE_SOURCE_REFERENCE,
        "assumptions": [
            "A0 frontier only; A1/A2 frontier driver plus up to step_limit small residual calls",
            "up to step_limit small residual calls for A4/A5/A8",
            "two teacher calls per family; A4 human construction excluded from provider reserve",
            "five transport attempts for every logical call; no cached-token discount assumed",
        ],
        "exclusions": [
            "independent human A4 effort",
            "AppWorld",
            "private evaluator work",
            "storage/compute/sandbox operations",
            "taxes or provider account adjustments",
        ],
    }


def _case_count(families: Sequence[Any]) -> int:
    count = 0
    for family in families:
        if hasattr(family, "cases"):
            count += len(family.cases)
        elif isinstance(family, Mapping) and "seed" in family:
            count += 1
        elif isinstance(family, Mapping) and "seeds" in family:
            count += len(family["seeds"])
        else:
            raise ValueError("estimate requires public case rows or ComparisonFamily objects")
    if count < 1:
        raise ValueError("estimate requires at least one paired case")
    return count


def _family_count(families: Sequence[Any]) -> int:
    identities = set()
    for row in families:
        if hasattr(row, "family_id"):
            identities.add(row.family_id)
        elif isinstance(row, Mapping) and isinstance(row.get("family"), str):
            identities.add(row["family"])
        else:
            raise ValueError("estimate requires family identities for teacher construction")
    if not identities:
        raise ValueError("teacher construction needs at least one family")
    return len(identities)


def _decimal_cost(spec: ModelSpec, price: TokenPrice) -> Decimal:
    ceiling = spec.provider_metadata.get("max_input_tokens")
    if isinstance(ceiling, bool) or not isinstance(ceiling, int) or ceiling < 1:
        raise ValueError(f"{spec.role}: declared measured max_input_tokens is required for this estimate")
    return Decimal(ceiling) * Decimal(str(price.input)) + Decimal(spec.max_tokens) * Decimal(str(price.output))


def require_credentials() -> None:
    if not os.environ.get("TINKER_API_KEY"):
        raise ValueError("TINKER_API_KEY must be present in the environment; stored keys are not read")


def approval_payload(
    document: Mapping[str, Any],
    cases: Any,
    source: str | Path,
    *,
    attachments: Mapping[str, str | Path] | None = None,
) -> dict[str, Any]:
    """Bind configuration, case inputs, price bytes and external prerequisities.

    No supply placeholder is invented for a nonce. The construction phase has a
    null supply digest and explicitly cannot execute it; execution signs the
    subsequently reviewed supply in a separate configuration and HMAC nonce.
    """
    cases_bytes = cases if isinstance(cases, bytes) else json.dumps(cases, sort_keys=True).encode()
    flag = document.get("allow_construction_before_supply_digest", False)
    if not isinstance(flag, bool):
        raise ValueError("construction authority flag must be an exact boolean")
    config = {key: value for key, value in document.items() if key not in {"live_approval", "approval_nonce"}}
    construction = config.pop("allow_construction_before_supply_digest", False)
    if construction and config.get("construction_digest") not in (None, ""):
        raise ValueError("construction-only approval cannot include an execution supply digest")
    if not construction and (
        config.get("construction_digest") in (None, "")
        or not isinstance(config.get("construction_digest"), str)
        or len(config["construction_digest"]) != 71
        or not config["construction_digest"].startswith("sha256:")
        or any(c not in "0123456789abcdef" for c in config["construction_digest"][7:])
    ):
        raise ValueError("execution requires an exact SHA-256 construction supply digest")
    return {
        "schema": "jdsl.pilot_owner_decision.v1",
        "authorized_phase": "construction_only" if construction else "frozen_supply_execution_only",
        "config": config,
        "cases_sha256": sha256(cases_bytes),
        "pricebook_sha256": sha256(Path(source).read_bytes()),
        "external_sha256": {
            name: sha256(Path(path).read_bytes()) for name, path in sorted((attachments or {}).items())
        },
    }


def approval_nonce(
    document: Mapping[str, Any],
    cases: Any,
    source: str | Path,
    *,
    secret: str | None = None,
    attachments: Mapping[str, str | Path] | None = None,
) -> str:
    supplied = secret if secret is not None else os.environ.get("JDSL_PILOT_APPROVAL_KEY")
    if not supplied:
        raise ValueError("JDSL_PILOT_APPROVAL_KEY must be supplied out of band; no approval was inferred")
    canonical = json.dumps(
        approval_payload(document, cases, source, attachments=attachments), sort_keys=True, separators=(",", ":")
    )
    return hmac.new(supplied.encode(), canonical.encode(), "sha256").hexdigest()


def prepare_pilot(
    document: Mapping[str, Any],
    cases: Any,
    source: str | Path,
    *,
    attachments: Mapping[str, str | Path] | None = None,
) -> ExperimentConfig:
    specs = model_specs(document, source)
    if (
        not isinstance(document.get("max_transport_attempts"), int)
        or isinstance(document.get("max_transport_attempts"), bool)
        or document["max_transport_attempts"] < 1
    ):
        raise ValueError("signed max_transport_attempts must be a positive integer")
    if document.get("max_spend_usd", 51) > 50:
        raise ValueError("initial pilot hard spend limit is 50 USD")
    flag = document.get("allow_construction_before_supply_digest", False)
    if not isinstance(flag, bool):
        raise ValueError("construction-only authorization must be an exact boolean")
    construction_authorized = flag
    if construction_authorized and document.get("construction_digest") not in (None, ""):
        raise ValueError("construction-only approval cannot carry a reviewed execution digest")
    if not construction_authorized:
        digest = document.get("construction_digest")
        if (
            not isinstance(digest, str)
            or not digest.startswith("sha256:")
            or len(digest) != 71
            or any(character not in "0123456789abcdef" for character in digest[7:])
        ):
            raise ValueError("execution requires the exact reviewed SHA-256 construction supply digest")
    expected = approval_nonce(document, cases, source, attachments=attachments)
    if construction_authorized:
        # Shared runtime schema only; this value is not a signed supply and
        # cannot pass the launch phase's separate execution authorization.
        document = {**document, "construction_digest": "sha256:" + "0" * 64}
    if document.get("private_manifest_digest") not in (None, ""):
        raise ValueError("private final evaluation is not enabled by this development-live launcher")
    supplied = document.get("approval_nonce")
    if (
        not document.get("live_approval")
        or not isinstance(supplied, str)
        or not hmac.compare_digest(supplied, expected)
    ):
        raise ValueError("explicit approval/nonce does not match the exact pilot, cases and source")
    for role, spec in specs.items():
        ceiling = spec.provider_metadata.get("max_input_tokens")
        tokens = spec.provider_metadata.get("tokenizer")
        if (
            not spec.tokenizer_checked
            or not isinstance(tokens, dict)
            or not tokens.get("identifier")
            or not tokens.get("revision")
        ):
            raise ValueError(f"{role}: immutable validated tokenizer identifier/revision is absent")
        if isinstance(ceiling, bool) or not isinstance(ceiling, int) or ceiling < 1:
            raise ValueError(f"{role}: validated max_input_tokens is absent")
        if ceiling + spec.max_tokens > spec.provider_metadata["context_tokens"]:
            raise ValueError(f"{role}: input generation ceilings exceed model context")
        if not spec.provider_revision:
            raise ValueError(f"{role}: authenticated provider preflight/revision remains absent")
    estimate = estimated_ceiling(document, cases, source)
    if not estimate["within_hard_limit_including_retry_reservations"] or not estimate["within_logical_call_cap"]:
        raise ValueError("signed conservative retry/call reservations exceed the pilot caps")
    if document["max_transport_attempts"] < estimate["max_transport_attempts"]:
        raise ValueError("signed transport cap is smaller than five attempts per planned logical call")
    public = {key: value for key, value in document.items() if key in PUBLIC_KEYS}
    require_credentials()
    return ExperimentConfig(
        **public,
        backend="live",
        live_approval=True,
        price_version=_price_version(source),
        evidence_scope="development_live_exploratory",
        **specs,
    )


def proof_digest(document: Mapping[str, Any]) -> str:
    """Canonical content identity; there is no self-referential digest field."""
    return canonical_digest({key: value for key, value in document.items() if key != "proof_digest"})


def _price_version(source: str | Path) -> str:
    return read_price_source(source)[2]


def request_guard(spec: ModelSpec, counter: Any) -> Any:
    """Measure each exact request before its backend call, including retries."""
    if not callable(counter) or not spec.provider_metadata.get("tokenizer"):
        raise ValueError(f"{spec.role}: a validated token counter is required")

    def guard(**request: Any) -> None:
        count = counter(
            system=request.get("system", ""),
            messages=request.get("messages", []),
            tools=request.get("tools"),
            model_id=spec.model_id,
        )
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise ValueError(f"{spec.role}: invalid request token count")
        if count > spec.provider_metadata["max_input_tokens"]:
            raise ValueError(
                f"{spec.role}: request input {count} tokens exceeds approved ceiling "
                f"{spec.provider_metadata['max_input_tokens']}; inference was not dispatched"
            )

    return guard


def registry_for(
    config: ExperimentConfig,
    prices: Mapping[str, TokenPrice],
    *,
    require_credentials_present: bool = True,
    checkpoint: str | Path | None = None,
    counters: Mapping[str, Any] | None = None,
    routers: Mapping[str, Any] | None = None,
) -> ModelRegistry:
    """Create local LangModel adapters with retry-reservation hooks; no request yet."""
    for role in ROLES:
        spec = getattr(config, role)
        if provider_for_model(spec.model_id or "") != "tinker" or spec.model_id not in prices:
            raise ValueError(f"{role}: exact Tinker serving ID/price pair is missing")
        if require_credentials_present:
            counters = dict(counters or {})
            counters.setdefault(role, None)
    if require_credentials_present:
        require_credentials()
    restored = restore_records(checkpoint, prices) if checkpoint is not None else {role: [] for role in ROLES}
    seen: set[tuple[str, str, str, str]] = set()
    models = {}
    for role in ROLES:
        expected = getattr(config, role).model_id
        telemetry = InferenceTelemetry(prices, validate_model_identity=True)
        for record in restored[role]:
            if record.model_id != expected or record.provider != "tinker":
                raise ValueError("checkpoint role/provider/model differs from approved pilot")
            for response in record.responses:
                if response.response_id:
                    key = (record.provider, record.model_id, response.response_id, response.endpoint)
                    if key in seen:
                        raise ValueError("duplicate provider response identity in restored ledger")
                    seen.add(key)
            telemetry.append(record)
        model = LanguageModel(telemetry=telemetry)
        spec = getattr(config, role)
        model._transport_limit = config.max_transport_attempts
        model._transport_timeout_seconds = config.request_timeout_seconds
        model._routers["tinker"] = EnvironmentOnlyRouter()
        if require_credentials_present:
            model._request_guard = request_guard(spec, (counters or {}).get(role))
        if routers and role in routers:
            # An explicitly isolated fake/test router can still be injected; its
            # environment-only declaration prevents real stored-key access.
            router = routers[role]
            if not getattr(router, "environment_only", False):
                raise ValueError("pilot router must be explicitly environment-only")
            model._routers["tinker"] = router
        models[role] = model
    return ModelRegistry(**models)


__all__ = [
    "PRICE_SOURCE_REFERENCE",
    "approval_nonce",
    "approval_payload",
    "canonical_digest",
    "estimated_ceiling",
    "model_specs",
    "prepare_pilot",
    "pricebook",
    "proof_digest",
    "read_price_source",
    "registry_for",
    "request_guard",
]
