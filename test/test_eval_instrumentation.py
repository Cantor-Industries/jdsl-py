from __future__ import annotations

from types import SimpleNamespace

import pytest

from jdsl.telemetry import InferenceRecord, InferenceTelemetry, ResponseMetadata
from jdsl_harness.eval import instrumentation
from jdsl_harness.eval.instrumentation import Phase, measured_case
from jdsl_harness.eval.worlds import WorldW0


def _record(model_id: str = "offline/injected") -> InferenceRecord:
    return InferenceRecord(
        provider="tinker", model_id=model_id, operation="generate", attempts=1,
        auth_retries=0, transient_retries=0, latency_seconds=0.25,
        responses=[ResponseMetadata(endpoint="chat.completions", response_id="r1",
                                    finish_reason="stop", usage={
                                        "input_tokens": 10, "output_tokens": 3,
                                        "total_tokens": 13, "cached_input_tokens": 2,
                                        "reasoning_tokens": None})],
    )


class _Clock:
    def __init__(self):
        self.value = 0.0

    def perf_counter(self):
        self.value += 0.5
        return self.value


def test_owned_phase_drains_only_its_suffix_and_never_slices_a_short_stream():
    telemetry = InferenceTelemetry()
    telemetry.append(_record("before"))
    model = SimpleNamespace(telemetry=telemetry)
    phase = Phase("A1", "run", model=model).begin()
    telemetry.append(_record("during"))
    ended = phase.end(drain=True)
    assert ended.inference["calls"] == 1
    assert [row["model_id"] for row in ended.inference["records"]] == ["during"]
    # The earlier phase still owns its record; it was not silently discarded.
    assert [row.model_id for row in telemetry.records] == ["before"]


def test_claimed_phase_includes_prior_records_exactly_once():
    telemetry = InferenceTelemetry()
    telemetry.append(_record("before"))
    phase = Phase("compile", "compile", model=SimpleNamespace(telemetry=telemetry)).begin(drain=True)
    telemetry.append(_record("during"))
    phase.end(drain=True)
    assert phase.inference["calls"] == 2
    assert phase.inference["usage"]["input_tokens"] == 20
    assert phase.inference["usage"]["cached_input_tokens"] == 4


def test_phase_accepts_injected_clock_and_uninstrumented_is_not_observed_zero():
    phase = Phase("A4", "run", clock=_Clock()).begin().end()
    assert phase.elapsed_seconds == 0.5
    assert phase.inference["measurement_status"] == "uninstrumented"
    assert phase.inference["calls"] == 0
    assert phase.inference["estimated_cost_usd"] is None


def test_measured_case_preserves_prior_records_and_restores_original(monkeypatch):
    original = InferenceTelemetry()
    original.append(_record("prior"))
    model = SimpleNamespace(telemetry=original)

    def fake_execute(*args, **kwargs):
        model.telemetry.append(_record("first"))
        model.telemetry.append(_record("second"))
        # Reads demonstrate the shared non-draining production capture; the
        # earlier phase's record stays out of this phase's suffix.
        assert len(model.telemetry.records) == 3
        raise ValueError("model fault")

    monkeypatch.setattr(instrumentation, "execute_case", fake_execute)
    measured = measured_case("w0", 7, episodes=[], model=model)
    assert measured.outcome.classification == "crash"
    assert measured.outcome.reason == "ValueError: model fault"
    assert measured.phase.inference["calls"] == 2
    assert measured.outcome.inference["usage"]["input_tokens"] == 20
    assert model.telemetry is original
    assert len(original.records) == 1
    with pytest.raises(RuntimeError):
        measured.phase.end()


def test_measured_uninstrumented_model_keeps_cost_unavailable(monkeypatch):
    model = SimpleNamespace()
    seen = []

    def fake_execute(*args, **kwargs):
        seen.append((kwargs["measure"], kwargs["arm"]))
        raise TimeoutError("offline stop")

    monkeypatch.setattr(instrumentation, "execute_case", fake_execute)
    measured = measured_case("w0", 7, episodes=[], model=model, arm="A1", attempt=2)
    assert measured.outcome.inference["measurement_status"] == "uninstrumented"
    assert measured.outcome.inference["calls"] == 0
    assert measured.outcome.inference["estimated_cost_usd"] is None
    assert seen == [(True, "A1")]
    assert measured.outcome.repeat == 2


def test_frozen_compilation_is_outside_measured_execution(tmp_path):
    from jdsl_harness.eval.execution import freeze_execution

    frozen = freeze_execution(WorldW0(1).generate_episodes(3), key="w0", directory=tmp_path)
    instrumentation_seen = []
    original = instrumentation.execute_case

    def execute(*args, **kwargs):
        instrumentation_seen.append(kwargs["model"])
        return original(*args, **kwargs)

    from jdsl_harness.eval.scripted import ScriptedModel
    model = SimpleNamespace(generate=ScriptedModel(str(WorldW0(20).target_index)).generate)
    measured = measured_case("w0", 20, episodes=[], model=model,
                             frozen=frozen, arm="A8")
    assert measured.outcome.status == "success"
    assert measured.phase.phase == "run"
    assert instrumentation_seen == []  # no nested monkeypatch is necessary for ownership
