"""B11 declarative configuration and owner-controlled live admission."""
from __future__ import annotations

import json

import pytest

from jdsl_harness.eval.config import MODEL_ENVIRONMENT, ExperimentConfig, ModelSpec, load_config


def test_offline_default_does_not_read_or_spend_provider_configuration(monkeypatch):
    for variable in MODEL_ENVIRONMENT.values():
        monkeypatch.setenv(variable, "forbidden-live-id")
    config = ExperimentConfig.from_environment()
    assert config.backend == "offline_mock"
    assert config.frontier.model_id is None
    assert config.max_spend_usd == config.max_provider_calls == 0
    assert not config.live_approval


def test_versioned_config_roundtrip_and_unknown_keys(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "version": "b11.comparison.v1", "backend": "offline_mock",
        "fixture_arms": ["A4", "A5"], "repeats": 2,
        "small": {"role": "small", "model_id": "development-small"},
        "cases": [{"world": "w0", "seeds": [20]}],
    }))
    config = load_config(path)
    assert config.fixture_arms == ("A4", "A5")
    assert config.small.model_id == "development-small"
    assert config.to_dict()["fixture_arms"] == ["A4", "A5"]
    document = json.loads(path.read_text())
    document["unknown_field"] = True
    path.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="unknown experiment"):
        load_config(path)


def test_environment_model_injection_is_versioned_and_explicit(tmp_path, monkeypatch):
    for role, variable in MODEL_ENVIRONMENT.items():
        monkeypatch.setenv(variable, f"catalog/{role}-v1")
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"backend": "offline_mock"}))
    config = load_config(path, inject_environment=True)
    assert config.small.model_id == "catalog/small-v1"
    assert config.teacher.model_id == "catalog/teacher-v1"


@pytest.mark.parametrize("changes", [
    {"live_approval": False}, {"max_spend_usd": 0}, {"max_provider_calls": 0},
    {"price_version": None},
])
def test_live_requires_approval_caps_and_price_book(changes):
    values = {
        "backend": "live", "live_approval": True, "max_spend_usd": 1,
        "max_provider_calls": 10, "price_version": "reviewed-v1",
    }
    values.update(changes)
    with pytest.raises(ValueError):
        ExperimentConfig(**values)


def test_live_model_validation_requires_every_capability_check():
    with pytest.raises(ValueError, match="live execution"):
        ExperimentConfig(backend="live")
    spec = ModelSpec("small", model_id="catalog/small-v1")
    assert spec.validate_live()
    checked = ModelSpec("small", model_id="catalog/small-v1", catalog_checked=True,
                        context_checked=True, tokenizer_checked=True, pricing_checked=True)
    assert checked.validate_live() == []


@pytest.mark.parametrize("fixture", ["A0", "A1", "A2", "A8", "unknown"])
def test_only_disclosed_construction_fixtures_are_authorized(fixture):
    with pytest.raises(ValueError, match="only reviewed"):
        ExperimentConfig(fixture_arms=(fixture,))
