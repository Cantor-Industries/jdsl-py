"""B11 retained-row, construction and checker-parity regression tests.

The small spawned fixtures are deterministic offline plumbing tests. They do
not authenticate a model comparison or an OS network sandbox.
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from jdsl.telemetry import InferenceRecord, InferenceTelemetry, ResponseMetadata
from jdsl_harness.eval.comparison import (
    PRIMARY_ARMS,
    ComparisonCase,
    ComparisonFamily,
    ModelRegistry,
    ToolCall,
    finalize_report,
    model_semantic,
    prepare_candidates,
    prepare_case,
    run_attempt,
    run_comparison,
)
from jdsl_harness.eval.config import ExperimentConfig
from jdsl_harness.eval.fixtures import offline_supply
from jdsl_harness.eval.mock_arms import ReactiveMock


def _candidate(world="w0", seed=20, *, directory, config=None, flags=None):
    family = ComparisonFamily(f"{world}-family", world, (ComparisonCase(world, seed),), **(flags or {}))
    config = config or ExperimentConfig(fixture_arms=("A4", "A5"), time_limit_seconds=3)
    # Build the shared evidence digest first, then the explicit A4/A5 supply.
    initial = prepare_candidates([family], config=config, directory=directory)
    supply = offline_supply([family], directory=directory,
                            evidence={family.family_id: initial[0].evidence_digest})
    return family, prepare_candidates([family], config=config, directory=directory, supply=supply)[0], config


@pytest.mark.parametrize(("world", "seed", "flags"), [
    ("w0", 20, {}), ("w1", 43, {"infer_residuals": True}),
    ("w2", 100, {}), ("w2", 101, {}), ("wb", 44, {}),
])
def test_a4_a5_execute_genuine_frozen_and_generated_artifacts(world, seed, flags, tmp_path):
    family, candidate, config = _candidate(world, seed, directory=tmp_path, flags=flags)
    for arm in ("A4", "A5"):
        row = run_attempt(candidate, prepare_case(family.cases[0]), arm=arm, repeat=0,
                          config=config, models=ModelRegistry())
        assert row["success"] is True, row
        assert row["artifact_digest"] is not None
    # One compiled artifact is used, not recompiled per attempt. The denied
    # unguarded branch remains an intentionally retained negative example.
    frozen = candidate.frozen
    assert frozen is not None
    digest = frozen.digest
    row = run_attempt(candidate, prepare_case(family.cases[0]), arm="A8", repeat=1,
                      config=config, models=ModelRegistry())
    assert candidate.frozen is frozen and candidate.frozen.digest == digest
    assert (row["success"] is False and world == "w2" and seed == 101) or row["success"] is True


def test_full_grid_retains_missing_a0_constructs_report_and_resumes(tmp_path):
    family, candidate, config = _candidate(directory=tmp_path)
    first = run_comparison([candidate], config=config, directory=tmp_path)
    assert len(first.rows) == len(PRIMARY_ARMS)
    assert {row["arm"] for row in first.rows} == set(PRIMARY_ARMS)
    assert next(row for row in first.rows if row["arm"] == "A0")["status"] == "unexecuted"
    report = finalize_report(first, config)
    assert report["summary"]["raw_rows_n"] == len(PRIMARY_ARMS)
    assert report["summary"]["arms"]["A0"]["pass_at_1_evaluable"] is None
    assert (tmp_path / "construction.json").exists()
    before = (tmp_path / "runs.jsonl").read_bytes()
    second = run_comparison([candidate], config=config, directory=tmp_path)
    assert second.resumed == len(PRIMARY_ARMS)
    assert (tmp_path / "runs.jsonl").read_bytes() == before


def test_checkpoint_and_frozen_bytes_reject_tampering(tmp_path):
    family, candidate, config = _candidate(directory=tmp_path)
    run_comparison([candidate], config=config, directory=tmp_path)
    rows = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    with (tmp_path / "runs.jsonl").open("a") as handle:
        handle.write(json.dumps(rows[0]) + "\n")
    with pytest.raises(ValueError, match="duplicate or foreign"):
        run_comparison([candidate], config=config, directory=tmp_path)
    assert candidate.frozen is not None
    candidate.frozen.bytes += b"tamper"
    with pytest.raises(ValueError, match="duplicate or foreign"):
        run_comparison([candidate], config=config, directory=tmp_path)
    # Direct execution also fails closed on an immutable construction mismatch.
    clean = tmp_path / "clean"
    family, other, config = _candidate(directory=clean)
    assert other.frozen is not None
    other.frozen.bytes += b"tamper"
    row = run_attempt(other, prepare_case(family.cases[0]), arm="A8", repeat=0,
                      config=config, models=ModelRegistry())
    assert row["classification"] == "crash"
    assert "digest" in row["reason"]


def test_semantic_envelope_cannot_substitute_an_unobserved_candidate():
    rows = {"items": [{"id": "actual", "queue": "billing"}]}
    class WrongId:
        def generate(self, **_kwargs):
            return "other"
    selected = model_semantic(WrongId(), ToolCall("x", "infer", {"request": "issue", "candidates": rows}),
                              "small", 2000)
    assert selected["error"]
    class ForgedRow:
        def generate(self, **_kwargs):
            return '{"id": "actual", "queue": "forged"}'
    assert model_semantic(ForgedRow(), ToolCall("x", "infer", {"request": "issue", "candidates": rows}),
                          "small", 2000) == rows["items"][0]


class _Instrumented(ReactiveMock):
    def __init__(self):
        super().__init__()
        self.telemetry = InferenceTelemetry()

    def generate(self, **kwargs):
        response = super().generate(**kwargs)
        self.telemetry.append(InferenceRecord(
            provider="offline", model_id=kwargs.get("model_id") or "mock", operation="generate",
            attempts=1, auth_retries=0, transient_retries=0, latency_seconds=0.01,
            responses=[ResponseMetadata(endpoint="mock", response_id=None, finish_reason=None,
                                        usage={"input_tokens": 5, "output_tokens": 1,
                                               "total_tokens": 6, "cached_input_tokens": None,
                                               "reasoning_tokens": None})]))
        return response


def test_shared_model_records_persist_and_each_phase_accounts_once(tmp_path):
    model = _Instrumented()
    model.telemetry.append(InferenceRecord(
        provider="prior", model_id="mock", operation="generate", attempts=1,
        auth_retries=0, transient_retries=0, latency_seconds=0.01, responses=[]))
    family = ComparisonFamily("w0-family", "w0", (ComparisonCase("w0", 20),))
    config = ExperimentConfig(time_limit_seconds=3)
    candidate = prepare_candidates([family], config=config, directory=tmp_path)[0]
    for repeat in (0, 1):
        row = run_attempt(candidate, prepare_case(family.cases[0]), arm="A8", repeat=repeat,
                          config=config, models=ModelRegistry(small=model))
        assert row["model_calls"] == 1
        assert len(row["inference"]["records"]) == 1
    assert len(model.telemetry.records) == 3


def test_fixture_arms_cannot_be_mixed_with_real_adapter(tmp_path):
    family, candidate, config = _candidate(directory=tmp_path)
    with pytest.raises(ValueError, match="cannot be mixed"):
        run_attempt(candidate, prepare_case(family.cases[0]), arm="A4", repeat=0,
                    config=config, models=ModelRegistry(small=ReactiveMock()))
    # Changing the declared case/config cannot resume an old favorable denominator.
    run_comparison([candidate], config=config, directory=tmp_path)
    with pytest.raises(ValueError, match="different config/case"):
        run_comparison([candidate], config=replace(config, repeats=2), directory=tmp_path)
