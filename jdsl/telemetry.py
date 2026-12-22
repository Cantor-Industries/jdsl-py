"""Provider inference telemetry.

Both public model APIs keep returning their existing text/turn objects. Usage,
provider accounting, retry and latency facts are captured alongside them. Only
reported tokens are counted; absent usage and USD are ``None``, never zero.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

USAGE_KEYS = ("input_tokens", "output_tokens", "total_tokens", "cached_input_tokens", "reasoning_tokens")


@dataclass(frozen=True)
class TokenPrice:
    """Operator pricebook entry: currency units/token for an exact model id."""

    input: float
    output: float
    cached_input: float | None = None
    reasoning: float | None = None

    def cost(self, usage: Mapping[str, Any], *, cached_additive: bool = False) -> float | None:
        input_tokens, output_tokens = usage.get("input_tokens"), usage.get("output_tokens")
        if input_tokens is None or output_tokens is None:
            return None
        cached = usage.get("cached_input_tokens") or 0
        reasoning = usage.get("reasoning_tokens") or 0
        if cached and self.cached_input is None:
            return None  # cached tokens are not silently charged at the input rate
        if cached > input_tokens and not cached_additive:
            return None
        cached_rate = self.cached_input if self.cached_input is not None else self.input
        reasoning_rate = self.reasoning if self.reasoning is not None else self.output
        cached_cost = cached * cached_rate if cached_additive else cached * (cached_rate - self.input)
        return (
            input_tokens * self.input
            + cached_cost
            + output_tokens * self.output
            + reasoning * (reasoning_rate - self.output)
        )


@dataclass(frozen=True)
class ResponseMetadata:
    """Content-free metadata from one provider HTTP response."""

    endpoint: str
    response_id: str | None
    finish_reason: str | None
    usage: dict[str, int | str | None]
    runtime_cost: dict[str, Any] | None = None
    # Response identity is content-free metadata; does not echo private payloads.
    response_model: str | None = None
    reasoning_present: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "endpoint": self.endpoint,
            "response_id": self.response_id,
            "response_model": self.response_model,
            "finish_reason": self.finish_reason,
            "reasoning_present": self.reasoning_present,
            "usage": dict(self.usage),
            "runtime_cost": self.runtime_cost,
        }


@dataclass
class InferenceRecord:
    """One public model call, including all of its transport attempts."""

    provider: str
    model_id: str
    operation: str
    attempts: int
    auth_retries: int
    transient_retries: int
    latency_seconds: float  # includes internal retries and backoff
    responses: list[ResponseMetadata] = field(default_factory=list)
    endpoint_fallbacks: int = 0
    ok: bool = True
    error: str | None = None
    estimated_cost_usd: float | None = None
    # Opaque provider allocation/accounting records, never converted into USD.
    runtime_cost: list[dict[str, Any]] | None = None

    def __post_init__(self) -> None:
        if self.runtime_cost is None:
            costs = [row.runtime_cost for row in self.responses if row.runtime_cost is not None]
            self.runtime_cost = costs or None

    @property
    def retries(self) -> int:
        return max(self.attempts - 1, 0)

    @property
    def usage(self) -> dict[str, int | None]:
        out = {key: None for key in USAGE_KEYS}
        for response in self.responses:
            for key in out:
                value = response.usage.get(key)
                if isinstance(value, int) and not isinstance(value, bool):
                    out[key] = (out[key] or 0) + value
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model_id": self.model_id,
            "operation": self.operation,
            "attempts": self.attempts,
            "retries": self.retries,
            "auth_retries": self.auth_retries,
            "transient_retries": self.transient_retries,
            "endpoint_fallbacks": self.endpoint_fallbacks,
            "latency_seconds": self.latency_seconds,
            "responses": [response.to_dict() for response in self.responses],
            "usage": self.usage,
            "ok": self.ok,
            "error": self.error,
            "estimated_cost_usd": self.estimated_cost_usd,
            "runtime_cost": list(self.runtime_cost) if self.runtime_cost is not None else None,
            "token_source": (
                "provider_reported"
                if self.responses and self.usage["input_tokens"] is not None and self.usage["output_tokens"] is not None
                else "partial"
                if self.responses
                else "unknown"
            ),
        }


class InferenceTelemetry:
    """Thread-safe append-only record stream shared by runtime and economics."""

    def __init__(
        self, prices: Mapping[str, TokenPrice] | None = None, *, validate_model_identity: bool = False
    ) -> None:
        self._records: list[InferenceRecord] = []
        self._prices = dict(prices or {})
        self._validate_model_identity = validate_model_identity
        self._lock = threading.Lock()

    def validate_response(self, response: ResponseMetadata, provider: str, model_id: str) -> None:
        """Reject aliased/unidentified accounting before a result can be used."""
        if not self._validate_model_identity:
            return
        if response.response_model != model_id:
            raise ValueError(f"provider {provider!r} response model differs from the exact requested model ID")
        for key in ("input_tokens", "output_tokens"):
            if not isinstance(response.usage.get(key), int) or response.usage[key] < 0:
                raise ValueError(f"provider response lacks valid {key}; paid usage cannot be reconciled")

    @property
    def records(self) -> tuple[InferenceRecord, ...]:
        with self._lock:
            return tuple(self._records)

    @property
    def prices(self) -> Mapping[str, TokenPrice]:
        """Validated exact-model pricebook, for pre-dispatch budget guards."""
        return dict(self._prices)

    def append(self, record: InferenceRecord) -> InferenceRecord:
        price = self._prices.get(record.model_id)
        if price is not None:
            costs = [
                price.cost(response.usage, cached_additive=response.usage.get("usage_schema") == "anthropic")
                for response in record.responses
            ]
            if costs and all(cost is not None for cost in costs):
                record.estimated_cost_usd = sum(cost for cost in costs if cost is not None)
        with self._lock:
            self._records.append(record)
        return record

    def drain(self) -> list[InferenceRecord]:
        with self._lock:
            records, self._records = self._records, []
            return records

    def drain_since(self, index: int) -> list[InferenceRecord]:
        """Atomically remove only records appended after a phase's baseline.

        Prior records remain owned by their earlier phase. This avoids the
        tempting but incorrect ``drain()[baseline:]`` pattern, which indexes a
        shortened stream and silently drops the phase's own first calls.
        """
        with self._lock:
            if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index <= len(self._records):
                raise ValueError("telemetry baseline is outside the current stream")
            records = self._records[index:]
            del self._records[index:]
            return records


@contextmanager
def preserve_telemetry(model: Any):
    """Temporarily route a shared model's records to one isolated call phase.

    Generated Python may retain a model handle. Routing, rather than copying the
    returned public values, accounts for those later calls without adding a
    language-model request. A fallback retains an old in-process sink reference.
    """
    original = getattr(model, "telemetry", None)
    local = InferenceTelemetry(
        prices=getattr(original, "_prices", None),
        validate_model_identity=getattr(original, "_validate_model_identity", False),
    )
    if original is not None:
        model.telemetry = local
    try:
        yield local
    finally:
        if original is not None and getattr(model, "telemetry", None) is local:
            model.telemetry = original


def response_metadata(response: Any, endpoint: str) -> ResponseMetadata:
    """Extract OpenAI-compatible or Anthropic usage, never reasoning content."""
    raw = getattr(response, "usage", None)
    usage: dict[str, Any] = dict.fromkeys(USAGE_KEYS)
    if isinstance(raw, Mapping):
        usage.update(_openai_usage(raw))
    elif raw is not None:
        usage.update(_object_usage(raw))
    choices = getattr(response, "choices", None) or []
    finish = getattr(choices[0], "finish_reason", None) if choices else getattr(response, "stop_reason", None)
    runtime_cost = getattr(response, "runtime_cost", None)
    message = getattr(getattr(choices[0], "message", None), "reasoning_content", None) if choices else None
    usage["usage_schema"] = "anthropic" if getattr(response, "stop_reason", None) is not None else "openai"
    return ResponseMetadata(
        endpoint=endpoint,
        response_id=_text(getattr(response, "id", None)),
        finish_reason=_text(finish),
        usage=usage,
        response_model=_text(getattr(response, "model", None)),
        reasoning_present=bool(message) if choices else None,
        runtime_cost=dict(runtime_cost) if isinstance(runtime_cost, Mapping) else None,
    )


def _openai_usage(raw: Mapping[str, Any]) -> dict[str, int | None]:
    prompt = raw.get("prompt_tokens_details") or {}
    completion = raw.get("completion_tokens_details") or {}
    return {
        "input_tokens": _integer(raw.get("prompt_tokens", raw.get("input_tokens"))),
        "output_tokens": _integer(raw.get("completion_tokens", raw.get("output_tokens"))),
        "total_tokens": _integer(raw.get("total_tokens")),
        "cached_input_tokens": _integer(raw.get("cache_read_input_tokens", _detail(prompt, "cached_tokens"))),
        # Tinker has reasoning_content but no completion_tokens_details: the
        # token count stays unknown, already included in completion_tokens.
        "reasoning_tokens": _integer(_detail(completion, "reasoning_tokens")),
    }


def _object_usage(raw: Any) -> dict[str, int | None]:
    if hasattr(raw, "prompt_tokens") or hasattr(raw, "completion_tokens"):
        return _openai_usage(
            {
                key: getattr(raw, key, None)
                for key in (
                    *USAGE_KEYS,
                    "prompt_tokens",
                    "completion_tokens",
                    "prompt_tokens_details",
                    "completion_tokens_details",
                )
            }
        )
    return {
        "input_tokens": _integer(getattr(raw, "input_tokens", None)),
        "output_tokens": _integer(getattr(raw, "output_tokens", None)),
        "total_tokens": _sum_present(getattr(raw, "input_tokens", None), getattr(raw, "output_tokens", None)),
        "cached_input_tokens": _integer(getattr(raw, "cache_read_input_tokens", None)),
        "reasoning_tokens": None,
    }


def _detail(value: Any, key: str) -> Any:
    return value.get(key) if isinstance(value, Mapping) else getattr(value, key, None)


def _integer(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _sum_present(*values: Any) -> int | None:
    present = [_integer(value) for value in values]
    valid = [value for value in present if value is not None]
    return sum(valid) if valid else None


def _text(value: Any) -> str | None:
    return str(value) if value is not None else None


__all__ = [
    "USAGE_KEYS",
    "InferenceRecord",
    "InferenceTelemetry",
    "ResponseMetadata",
    "TokenPrice",
    "preserve_telemetry",
    "response_metadata",
]
