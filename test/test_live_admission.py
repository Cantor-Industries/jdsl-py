"""Offline tests for guarded live admission, genuine construction, and resume."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from jdsl import config, provider
from jdsl.telemetry import InferenceRecord, InferenceTelemetry, ResponseMetadata, TokenPrice
from jdsl_harness.eval.checkpoint import annotated_record, append_records, restore_records
from jdsl_harness.eval.comparison import LiveBudgetGuard, ModelRegistry
from jdsl_harness.eval.config import ExperimentConfig, ModelSpec
from jdsl_harness.eval.construction import (
    public_families,
    validate_case_document,
)
from jdsl_harness.eval.live import approval_nonce, approval_payload, request_guard

MODEL = "Qwen/Qwen4-35B-A3B:peft:262144:serving"


def _specs():
    return {
        role: ModelSpec(
            role,
            model_id=MODEL,
            max_tokens=4,
            provider_revision="offline-fixture-not-account-validation",
            seed=index,
            catalog_checked=True,
            context_checked=True,
            tokenizer_checked=True,
            pricing_checked=True,
            provider_metadata={
                "provider": "tinker",
                "max_input_tokens": 10,
                "price_version": "offline-test-v1",
                "tokenizer": {"identifier": "offline-test", "revision": "fixture"},
            },
        )
        for index, role in enumerate(("frontier", "small", "teacher"))
    }


def _config(**updates):
    values = dict(
        backend="live",
        live_approval=True,
        max_provider_calls=40,
        max_spend_usd=5.0,
        max_transport_attempts=40,
        request_timeout_seconds=10.0,
        price_version="offline-test-v1",
        construction_digest="sha256:" + "a" * 64,
        evidence_scope="development_live_exploratory",
        **_specs(),
    )
    return ExperimentConfig(**values | updates)


def _models():
    return ModelRegistry(
        **{
            role: provider.LanguageModel(
                telemetry=InferenceTelemetry({MODEL: TokenPrice(0.0000001, 0.000001, 0.00000001)})
            )
            for role in ("frontier", "small", "teacher")
        }
    )


def test_guard_concrete_roles_survive_revalidation_and_a0_resolution():
    models = _models()
    guard = LiveBudgetGuard(_config(), models)
    guard.validate()
    wrapped = guard.registry()
    assert all(getattr(wrapped, role) is getattr(models, role) for role in ("frontier", "small", "teacher"))
    LiveBudgetGuard(_config(), wrapped).validate()
    assert wrapped.resolve("frontier", None, _config()) is models.frontier


def test_input_guard_rejects_oversize_before_backend(monkeypatch):
    model = provider.LanguageModel()
    count = []
    model._request_guard = request_guard(_config().small, lambda **_: 11)
    model._attempt_admission = lambda *_: True
    monkeypatch.setattr(config, "keys_for", lambda _: ["test-only"])
    monkeypatch.setattr(provider, "_tinker_generate", lambda **kwargs: count.append(kwargs))
    with pytest.raises(ValueError, match="exceeds approved ceiling"):
        model.generate(system="", messages=[], model_id=MODEL)
    assert count == []


def test_retry_attempt_is_reserved_before_second_backend(isolated_config, monkeypatch):
    config.add_keys("tinker", ["offline-test-key"])
    calls = []

    def flaky(**kwargs):
        calls.append(kwargs)
        raise provider._RetryableTransientError

    monkeypatch.setattr(provider, "_tinker_generate", flaky)
    monkeypatch.setattr(provider.time, "sleep", lambda _: None)
    models = _models()
    models.small.telemetry = InferenceTelemetry({MODEL: TokenPrice(0.0000001, 0.000001)})
    guard = LiveBudgetGuard(_config(max_transport_attempts=1, max_spend_usd=0.000011), models)
    wrapped = guard.registry().small
    with pytest.raises(RuntimeError, match="transport-attempt budget"):
        wrapped.generate(system="", messages=[], model_id=MODEL)
    assert len(calls) == 1
    # A failed request has no fabricated provider usage/cost. Resume must not
    # claim hidden USD; failures remain explicit in the retained stream.
    assert len(models.small.telemetry.records) == 1
    assert models.small.telemetry.records[0].attempts == 1
    assert guard.pending == {}


def test_five_real_transient_attempts_and_no_sdk_hidden_retry(isolated_config, monkeypatch):
    config.add_keys("tinker", ["offline"])
    called, slept = [], []

    def fail(**_):
        called.append(1)
        raise provider._RetryableTransientError

    monkeypatch.setattr(provider, "_tinker_generate", fail)
    monkeypatch.setattr(provider.time, "sleep", slept.append)
    model = _models().small
    with pytest.raises(RuntimeError, match="failed after 5 attempts"):
        model.generate(system="", messages=[], model_id=MODEL)
    assert len(called) == 5
    assert len(slept) == 4
    assert model.telemetry.records[0].attempts == 5
    assert provider._transport_kwargs({"timeout_seconds": 2}) == {"timeout": 2, "max_retries": 0}


def test_serving_converse_and_generate_use_configured_endpoint_and_timeout(isolated_config, monkeypatch):
    from types import SimpleNamespace

    config.add_keys("tinker", ["offline"])
    response = SimpleNamespace(
        model=MODEL,
        id="resp",
        usage=SimpleNamespace(
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            prompt_tokens_details=None,
            completion_tokens_details=None,
        ),
        choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None), finish_reason="stop")],
    )
    seen = []

    class Client:
        def __init__(self):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: response))

        @property
        def completions(self):
            raise AssertionError("serving chat must not fall back to base completions")

    def factory(**kwargs):
        seen.append(kwargs)
        return Client()

    monkeypatch.setattr("openai.OpenAI", factory)
    model = provider.LanguageModel()
    model._transport_timeout_seconds = 12
    model._request_options = {"max_tokens": 10, "temperature": 0, "seed": 7}
    assert model.generate(system="", messages=[], model_id=MODEL) == "ok"
    assert model.converse(system="", messages=[], tools=[], model_id=MODEL).text == "ok"
    assert len(seen) == 2
    assert all(row["timeout"] == 12 and row["max_retries"] == 0 for row in seen)
    assert all(row["base_url"] == config.tinker_base_url_for_model(MODEL) for row in seen)


def test_budget_guard_restored_caps_block_before_provider(isolated_config, tmp_path):
    from jdsl_harness.eval.checkpoint import annotated_record, append_records

    response = ResponseMetadata(
        "chat.completions",
        "resp",
        "stop",
        {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
        response_model=MODEL,
    )
    record = InferenceRecord("tinker", MODEL, "generate", 1, 0, 0, 0.1, responses=[response])
    models = _models()
    models.small.telemetry.append(record)
    path = tmp_path / "ledger.jsonl"
    append_records(path, [annotated_record(record, "small", 0, owner="construction")])
    restored = _models()
    guard = LiveBudgetGuard(_config(max_provider_calls=1), restored, checkpoint=path)
    with pytest.raises(RuntimeError, match="call cap already exhausted"):
        guard.validate()
    guard = LiveBudgetGuard(_config(max_spend_usd=0.0000011), restored, checkpoint=path)
    guard.validate(dispatch=False)  # Read-only inspection/finalization is still possible.
    with pytest.raises(RuntimeError, match="USD cap already exhausted"):
        guard.validate()


def test_nonce_explicitly_binds_external_bytes_and_phase(tmp_path):
    source = tmp_path / "prices.json"
    external = tmp_path / "external.py"
    source.write_text("[]")
    external.write_text("pass")
    document = {"live_approval": False, "approval_nonce": None, "construction_digest": "sha256:" + "a" * 64}
    payload = approval_payload(document, [], source, attachments={"external": external})
    assert payload["authorized_phase"] == "frozen_supply_execution_only"
    assert payload["external_sha256"]["external"].startswith("sha256:")
    original = approval_nonce(document, [], source, secret="test", attachments={"external": external})
    external.write_text("changed")
    assert approval_nonce(document, [], source, secret="test", attachments={"external": external}) != original


def test_exact_response_validation_and_nonzero_usage_capture(isolated_config, monkeypatch):
    config.add_keys("tinker", ["offline-only-test"])
    message = SimpleNamespace(content="ok", tool_calls=None, reasoning_content="private reasoning not retained")
    response = SimpleNamespace(
        model=MODEL,
        id="resp-1",
        choices=[SimpleNamespace(message=message, finish_reason="stop")],
        usage=SimpleNamespace(
            prompt_tokens=10,
            completion_tokens=4,
            total_tokens=14,
            prompt_tokens_details=None,
            completion_tokens_details=None,
        ),
    )
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: response)))
    monkeypatch.setattr("openai.OpenAI", lambda **_: client)
    model = provider.LanguageModel(
        telemetry=InferenceTelemetry({MODEL: TokenPrice(0.0000001, 0.000001)}, validate_model_identity=True)
    )
    assert model.generate(system="", messages=[], model_id=MODEL) == "ok"
    record = model.telemetry.records[0]
    assert record.responses[0].response_model == MODEL
    assert record.responses[0].reasoning_present is True
    assert record.usage["reasoning_tokens"] is None
    assert not hasattr(record.responses[0], "message")


def test_checkpoint_restores_construction_and_duplicate_response_denial(tmp_path):
    response = ResponseMetadata(
        endpoint="chat",
        response_id="resp-1",
        finish_reason="stop",
        response_model=MODEL,
        usage={"input_tokens": 10, "output_tokens": 4},
    )
    record = InferenceRecord(
        provider="tinker",
        model_id=MODEL,
        operation="generate",
        attempts=1,
        auth_retries=0,
        transient_retries=0,
        latency_seconds=0.1,
        responses=[response],
    )
    model = provider.LanguageModel(telemetry=InferenceTelemetry({MODEL: TokenPrice(0.0000001, 0.000001)}))
    model.telemetry.append(record)
    path = tmp_path / "ledger.jsonl"
    append_records(path, [annotated_record(record, "teacher", 0)])
    prices = {MODEL: TokenPrice(0.0000001, 0.000001)}
    restored = restore_records(path, prices)
    assert restored["teacher"][0].usage == {
        "input_tokens": 10,
        "output_tokens": 4,
        "total_tokens": None,
        "cached_input_tokens": None,
        "reasoning_tokens": None,
    }
    assert restored["teacher"][0].estimated_cost_usd == pytest.approx(0.000005)
    # Immutable checkpoint reconstruction is denied rather than double-charging.
    append_records(path, [annotated_record(record, "teacher", 1)])
    with pytest.raises(ValueError, match="more than once"):
        restore_records(path, prices)


def test_flat_manifest_independent_groups_and_private_validation():
    rows = (
        validate_case_document(
            [
                {"family": "w0-inspection", "world": "w0", "seed": 20, "split": "dev"},
                {"family": "w0-inspection", "world": "w0", "seed": 20, "split": "dev"},
            ]
        )
        if False
        else validate_case_document(
            [
                {"family": "w0-inspection", "world": "w0", "seed": 20, "split": "dev"},
                {"family": "w0-inspection", "world": "w0", "seed": 21, "split": "dev"},
            ]
        )
    )
    families = public_families(rows)
    assert len(families[0].cases) == 2
    assert len({case.group_id for case in families[0].cases}) == 2
    rows[0]["scenario_group_id"] = rows[1]["scenario_group_id"]
    with pytest.raises(ValueError, match="unique"):
        validate_case_document(rows)
    with pytest.raises(ValueError, match="private"):
        validate_case_document([{"family": "held", "world": "private", "seed": 100, "split": "final"}])


def test_nonce_binds_cases_and_config_but_not_nonce_self(tmp_path):
    source = tmp_path / "price.json"
    source.write_text("[]")
    doc = {
        "max_spend_usd": 49.75,
        "live_approval": False,
        "approval_nonce": None,
        "construction_digest": "sha256:" + "a" * 64,
    }
    one = approval_payload(doc, [{"seed": 1}], source)
    assert one == approval_payload({**doc, "live_approval": True, "approval_nonce": "x"}, [{"seed": 1}], source)
    assert approval_nonce(doc, [{"seed": 1}], source, secret="offline-test") != approval_nonce(
        doc, [{"seed": 2}], source, secret="offline-test"
    )
