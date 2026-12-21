"""B10 phase measurements shared by execution arms.

A model's telemetry is routed, never called a second time. Phase boundaries own
only newly appended records; construction and checker phases cannot silently
consume or double-count another phase's inference stream.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from jdsl_harness.eval.execution import (
    ArmOutcome,
    Audit,
    _outcome,
    execute_case,
    fresh_world,
    snapshot,
    snapshot_hash,
)
from jdsl_harness.eval.metrics import summarize_inference


@dataclass
class Phase:
    """Closed, serializable phase attribution over one model's telemetry.

    ``clock`` may be an injected callable or an object with ``perf_counter``.
    ``drain=True`` at begin claims the model's pre-existing records too; the
    default isolates only this phase and never discards prior ownership.
    """

    arm: str
    phase: str
    model: Any = None
    case_id: str | None = None
    attempt: int | None = None
    clock: Any = time.perf_counter
    start_seconds: float | None = field(default=None, repr=False)
    elapsed_seconds: float | None = None
    inference: dict[str, Any] = field(default_factory=dict)
    external_usd: float | None = None
    review_seconds: float = 0.0
    verification_seconds: float = 0.0
    maintenance_seconds: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)
    _telemetry: Any = field(default=None, repr=False)
    _baseline: int = field(default=0, repr=False)
    _initial_records: list[Any] = field(default_factory=list, repr=False)
    _records: list[Any] = field(default_factory=list, repr=False)
    _preserve_prior: bool = field(default=True, repr=False)
    _ended: bool = field(default=False, repr=False)

    def _now(self) -> float:
        return self.clock() if callable(self.clock) else self.clock.perf_counter()

    def begin(self, *, drain: bool = False) -> Phase:
        if self.start_seconds is not None or self._ended:
            raise RuntimeError("phase was already started or closed")
        self._telemetry = getattr(self.model, "telemetry", None)
        if self._telemetry is not None:
            if drain:
                self._initial_records = list(self._telemetry.drain())
            self._preserve_prior = not drain
            self._baseline = len(self._telemetry.records)
            self.metadata["prior_records"] = len(self._initial_records) if drain else self._baseline
        self.start_seconds = self._now()
        return self

    def end(self, *, drain: bool = False) -> Phase:
        if self.start_seconds is None or self._ended:
            raise RuntimeError("phase was not started or was already closed")
        self.elapsed_seconds = max(self._now() - self.start_seconds, 0.0)
        self._ended = True
        if self._telemetry is not None:
            if len(self._telemetry.records) < self._baseline:
                raise RuntimeError("another capture drained records owned by this phase")
            if drain:
                # Remove only the suffix. The old drain()[baseline:] indexing
                # skipped precisely the calls this phase was meant to measure.
                current = list(self._telemetry.drain_since(self._baseline))
                self._records = [*self._initial_records, *current]
            else:
                self._records = list(self._telemetry.records)[self._baseline:]
        self.inference = summarize_inference(self._records)
        self.inference["scope"] = "phase_drain" if drain else "current_phase_capture"
        self.inference["measurement_status"] = "observed" if self._telemetry is not None else "uninstrumented"
        self.start_seconds = None
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "arm": self.arm, "phase": self.phase, "case_id": self.case_id,
            "attempt": self.attempt, "elapsed_seconds": self.elapsed_seconds,
            "inference": self.inference, "external_usd": self.external_usd,
            "review_seconds": self.review_seconds,
            "verification_seconds": self.verification_seconds,
            "maintenance_seconds": self.maintenance_seconds,
            "metadata": self.metadata,
        }


@dataclass
class MeasuredExecution:
    """A retained outcome and its non-duplicative execution measurement."""

    outcome: ArmOutcome
    phase: Phase

    def to_dict(self) -> dict[str, Any]:
        row = self.outcome
        return {
            "schema": "jdsl.execution_measurement.v1", "arm": self.phase.arm,
            "case_id": f"{row.key}:{row.seed}", "world": row.key, "seed": row.seed,
            "repeat": row.repeat, "status": row.status, "classification": row.classification,
            "reason": row.reason, "tier": row.tier, "evaluable": True,
            "elapsed_seconds": row.runtime_seconds,
            "checker_seconds": row.checker_seconds,
            "initial_state_hash": row.initial_state_hash, "artifact_digest": row.artifact_digest,
            "inference": row.inference, "tool": row.tool,
            "blocked_attempts": row.blocked_attempts,
            "committed_violations": row.committed_violations,
            "phase": self.phase.to_dict(),
        }


def measured_case(key: str, seed: int, *, episodes: list[Any], model: Any,
                  arm: str = "A8", attempt: int = 0, **kwargs: Any) -> MeasuredExecution:
    """Measure one execution's attached model, including exceptions.

    Production execution reads this same isolated stream without draining it,
    so its summary and this phase remain identical. The original telemetry is
    restored on success and on crashes.
    """
    original = getattr(model, "telemetry", None)
    phase = Phase(arm=arm, phase="run", model=model, case_id=f"{key}:{seed}",
                  attempt=attempt).begin(drain=False)
    outcome = None
    try:
        kwargs.update(model=model, arm=arm, repeat=attempt, measure=True)
        if "frozen" in kwargs:
            if arm != "A8":
                raise ValueError("frozen execution is reserved for A8")
            kwargs["arm"] = arm
        outcome = execute_case(key, seed, episodes=episodes, **kwargs)
    except Exception as error:
        world = fresh_world(key, seed)
        outcome = _outcome(key, seed, "failure", f"{type(error).__name__}: {error}",
                           {}, {}, snapshot(world), Audit(), False, False, "",
                           classification="crash")
        outcome.arm = arm
        outcome.repeat = attempt
        outcome.initial_state_hash = snapshot_hash(world)
        outcome.tool = {"attempted": 0, "committed": 0, "blocked": 0,
                        "duration_seconds": 0.0, "errors": 0, "detail": []}
    finally:
        phase.end(drain=True)
        if original is not None:
            model.telemetry = original
    assert outcome is not None
    outcome.inference = phase.inference
    outcome.arm = arm
    outcome.repeat = attempt
    outcome.metadata["phases"] = [phase.to_dict()]
    return MeasuredExecution(outcome, phase)


__all__ = ["MeasuredExecution", "Phase", "measured_case"]
