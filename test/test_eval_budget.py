"""Offline admission/reservation tests; no SDK provider is dispatched."""
from __future__ import annotations

import pytest

from jdsl.context import ModelTurn
from jdsl.provider import LanguageModel
from jdsl.telemetry import InferenceRecord, InferenceTelemetry, ResponseMetadata, TokenPrice
from jdsl_harness.eval.comparison import LiveBudgetGuard, ModelRegistry
from jdsl_harness.eval.config import ExperimentConfig, ModelSpec

Purchase = list[dict]


def _config(**changes):
    values = {role: ModelSpec(role, model_id=f"deepseek-{role}-v1", max_tokens=24,
                              catalog_checked=True, context_checked=True, tokenizer_checked=True,
                              pricing_checked=True, provider_metadata={
                                  "max_input_tokens": 50, "provider": "deepseek", "price_version": "reviewed-v1"})
              for role in ("frontier", "small", "teacher")}
    options = {"backend": "live", "live_approval": True, "max_spend_usd": 0.1,
               "max_provider_calls": 4, "price_version": "reviewed-v1",
               "max_transport_attempts": 20, "request_timeout_seconds": 30.0,
               "construction_digest": "sha256:" + "0" * 64,
               "evidence_scope": "development_live_exploratory"}
    values.update(options | changes)
    return ExperimentConfig(**values)


def _registry():
    price = {f"deepseek-{role}-v1": TokenPrice(0.0001, 0.001)
             for role in ("frontier", "small", "teacher")}
    models = {role: LanguageModel(telemetry=InferenceTelemetry(price))
              for role in ("frontier", "small", "teacher")}
    return ModelRegistry(**models), models


def _dispatch_broker(model, calls, error=None):
    """Exercise LanguageModel's real admission and resolved request hook."""
    def infer(_backend, operation, provider, model_id, **kwargs):
        if model._admission is not None and not model._admission(model_id, operation):
            raise RuntimeError("provider admission budget denied the requested live call")
        calls.append({"operation": operation, "provider": provider, "model_id": model_id, **kwargs})
        if error is not None:
            raise error
        model.telemetry.append(InferenceRecord(
            provider=provider, model_id=model_id, operation=operation, attempts=1,
            auth_retries=0, transient_retries=0, latency_seconds=0.0,
            responses=[ResponseMetadata(endpoint="offline", response_id=None, finish_reason=None,
                                        usage={"input_tokens": 50, "output_tokens": 24})]))
        return ModelTurn(text="turn") if operation == "converse" else "one"
    model._infer = infer


def test_admitted_generate_and_converse_have_one_owned_dispatch():
    registry, models = _registry()
    calls = []
    for model in models.values():
        _dispatch_broker(model, calls)
    guard = LiveBudgetGuard(_config(), registry)
    guard.validate()
    wrapped = guard.registry().small_factory(None)
    assert wrapped.generate(system="", messages=[], model_id="deepseek-small-v1") == "one"
    assert wrapped.converse(system="", messages=[], tools=[], model_id="deepseek-small-v1").text == "turn"
    assert [call["operation"] for call in calls] == ["generate", "converse"]
    assert all(call["request_options"] == {"temperature": 0.0, "max_tokens": 24, "seed": 0,
                                            "timeout_seconds": 30.0} for call in calls)
    # Re-resolving the same concrete adapter must not wrap the wrapper again.
    guard.registry().small_factory(None).generate(system="", messages=[], model_id="deepseek-small-v1")
    assert len(calls) == 3
    assert guard.pending == {}


def test_provider_error_releases_pending_and_denial_does_not_dispatch():
    registry, models = _registry()
    calls = []
    _dispatch_broker(models["small"], calls, KeyError("provider identity"))
    guard = LiveBudgetGuard(_config(), registry)
    wrapped = guard.registry().small_factory(None)
    with pytest.raises(KeyError, match="provider identity"):
        wrapped.generate(system="", messages=[], model_id="deepseek-small-v1")
    assert guard.pending == {}
    assert len(calls) == 1
    with pytest.raises(RuntimeError, match="budget denied"):
        wrapped.generate(system="", messages=[], model_id="deepseek-other")
    assert len(calls) == 1


def test_budget_guard_validates_price_and_declared_input_limit():
    registry, models = _registry()
    spec = _config().small
    bad = ModelSpec(**{**spec.__dict__, "provider_metadata": {
        **spec.provider_metadata, "max_input_tokens": None}})
    with pytest.raises(ValueError, match="max_input_tokens"):
        LiveBudgetGuard(_config(small=bad), registry).validate()
    models["small"].telemetry = InferenceTelemetry({"different": TokenPrice(0.1, 0.2)})
    with pytest.raises(ValueError, match="exact model ID"):
        LiveBudgetGuard(_config(), registry).validate()


def test_call_and_spend_caps_reserve_before_dispatch():
    registry, models = _registry()
    calls = []
    for model in models.values():
        _dispatch_broker(model, calls)
    guard = LiveBudgetGuard(_config(max_provider_calls=1), registry)
    wrapped = guard.registry().small_factory(None)
    assert wrapped.generate(system="", messages=[], model_id="deepseek-small-v1") == "one"
    # The local broker records resolved dispatch; genuine provider telemetry is
    # separately attached only by provider backends, never by reservations.
    with pytest.raises(RuntimeError, match="budget denied"):
        wrapped.generate(system="", messages=[], model_id="deepseek-small-v1")
    assert len(calls) == 1
