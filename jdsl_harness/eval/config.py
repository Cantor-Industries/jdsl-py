"""Versioned, provider-neutral experiment configuration for B11."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MODEL_ENVIRONMENT = {
    "frontier": "FRONTIER_MODEL_ID",
    "small": "SMALL_MODEL_ID",
    "teacher": "TEACHER_MODEL_ID",
}


@dataclass(frozen=True)
class ModelSpec:
    """Model metadata is injected; an absent ID denotes an offline mock only."""

    role: str
    model_id: str | None = None
    temperature: float = 0.0
    max_tokens: int = 4096
    seed: int = 0
    provider_metadata: dict[str, Any] = field(default_factory=dict)
    catalog_checked: bool = False
    context_checked: bool = False
    tokenizer_checked: bool = False
    pricing_checked: bool = False
    provider_revision: str | None = None

    def __post_init__(self) -> None:
        if self.role not in MODEL_ENVIRONMENT:
            raise ValueError("role must be frontier, small or teacher")
        if self.max_tokens < 1 or not 0.0 <= self.temperature <= 2.0:
            raise ValueError("invalid sampling/token configuration")

    def validate_live(self) -> list[str]:
        if not self.model_id:
            return [f"live execution requires injected {MODEL_ENVIRONMENT[self.role]}"]
        missing = [name for name in ("catalog_checked", "context_checked",
                                     "tokenizer_checked", "pricing_checked") if not getattr(self, name)]
        return [f"{self.role}: {name.replace('_checked', '')} has not been validated" for name in missing]

    @classmethod
    def from_environment(cls, role: str, *, offline: bool = True, **overrides: Any) -> ModelSpec:
        model_id = os.environ.get(MODEL_ENVIRONMENT[role]) if not offline else None
        return cls(role=role, model_id=model_id, **overrides)


@dataclass(frozen=True)
class ExperimentConfig:
    """Frozen execution and spending contract, not permission to call a provider."""

    version: str = "b11.comparison.v1"
    repeats: int = 1
    repair_rounds: int = 0
    context_chars: int = 30_000
    step_limit: int = 20
    time_limit_seconds: float = 30.0
    memory_limit_mb: int = 256
    resume_chunks: int = 20
    bootstrap_samples: int = 10_000
    bootstrap_seed: int = 1137
    price_version: str | None = None
    hourly_rate_usd: float | None = None
    max_spend_usd: float = 0.0
    max_provider_calls: int = 0
    live_approval: bool = False
    frontier: ModelSpec = field(default_factory=lambda: ModelSpec("frontier"))
    small: ModelSpec = field(default_factory=lambda: ModelSpec("small"))
    teacher: ModelSpec = field(default_factory=lambda: ModelSpec("teacher"))
    backend: str = "offline_mock"
    track: str = "T"
    fixture_arms: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.backend not in ("offline_mock", "live"):
            raise ValueError("backend must be offline_mock or live")
        if self.track not in ("P", "T"):
            raise ValueError("track must be P (shared SOP) or T (traces only)")
        if any(arm not in ("A4", "A5") for arm in self.fixture_arms):
            raise ValueError("only reviewed A4/A5 offline fixtures may be selected")
        if self.backend == "live" and self.fixture_arms:
            raise ValueError("offline construction fixtures cannot be used for live experiments")
        if self.repeats < 1 or self.repair_rounds not in (0, 1, 3) or self.context_chars < 1:
            raise ValueError("repeats/context must be positive; repair rounds must be 0, 1 or 3")
        if self.step_limit < 1 or self.time_limit_seconds <= 0 or self.memory_limit_mb < 16:
            raise ValueError("execution limits are too small")
        if self.resume_chunks < 1 or self.bootstrap_samples < 1:
            raise ValueError("resume/bootstrap sizes must be positive")
        if self.max_spend_usd < 0 or self.max_provider_calls < 0:
            raise ValueError("spending/call limits cannot be negative")
        if self.hourly_rate_usd is not None and self.hourly_rate_usd < 0:
            raise ValueError("hourly rate cannot be negative")
        if self.backend == "live":
            errors = [error for spec in (self.frontier, self.small, self.teacher)
                      for error in spec.validate_live()]
            if not self.live_approval or self.max_spend_usd <= 0 or self.max_provider_calls < 1:
                errors.append("live execution requires explicit approval and positive spend/call caps")
            if not self.price_version:
                errors.append("live execution requires a validated price-book version")
            if errors:
                raise ValueError("; ".join(errors))

    @classmethod
    def from_environment(cls, *, offline: bool = True, **overrides: Any) -> ExperimentConfig:
        specs = {role: ModelSpec.from_environment(role, offline=offline)
                 for role in MODEL_ENVIRONMENT}
        return cls(**specs, backend="offline_mock" if offline else "live", **overrides)

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["fixture_arms"] = list(self.fixture_arms)
        return result


def load_config(path: str | Path, *, inject_environment: bool = False) -> ExperimentConfig:
    """Load declarative config; optional env values never come from defaults."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("experiment config must be a JSON object")
    data = {key: value for key, value in data.items() if key in ExperimentConfig.__dataclass_fields__}
    for role in MODEL_ENVIRONMENT:
        if role not in data:
            if inject_environment:
                data[role] = ModelSpec.from_environment(role, offline=False)
        elif isinstance(data[role], dict):
            data[role] = ModelSpec(**data[role])
    if "fixture_arms" in data:
        data["fixture_arms"] = tuple(data["fixture_arms"])
    known = set(ExperimentConfig.__dataclass_fields__)
    unknown = set(json.loads(Path(path).read_text(encoding="utf-8"))) - known - {"mode", "cases"}
    if unknown:
        raise ValueError(f"unknown experiment configuration keys: {sorted(unknown)}")
    return ExperimentConfig(**data)


__all__ = ["MODEL_ENVIRONMENT", "ExperimentConfig", "ModelSpec", "load_config"]
