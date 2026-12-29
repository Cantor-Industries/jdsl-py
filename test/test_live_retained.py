"""Synthetic retained-grid reconciliation; no paid or provider evidence."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from jdsl.telemetry import InferenceRecord, ResponseMetadata
from jdsl_harness.eval.checkpoint import annotated_record, append_records, ledger_rows
from jdsl_harness.eval.comparison import (
    PRIMARY_ARMS,
    LiveBudgetGuard,
    _checkpoint,
    _validate_ledger_conservation,
    prepare_candidates,
    run_comparison,
    validate_retained_comparison,
)
from jdsl_harness.eval.live_cli import _admit_remaining_budget, _missing_execution_rows, checkpoint, report
from test.test_live_admission import MODEL, _config, _models
from test.test_live_construction import _families, _independent


def _record(index: int):
    return InferenceRecord(
        "tinker",
        MODEL,
        "generate",
        1,
        0,
        0,
        0.1,
        responses=[
            ResponseMetadata(
                "chat.completions",
                f"synthetic-{index}",
                "stop",
                {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
                response_model=MODEL,
            )
        ],
    )


def _retained_grid(tmp_path: Path):
    """Create a minimal fake complete grid from immutable public construction bytes."""
    from dataclasses import replace

    from jdsl_harness.eval.comparison import evidence_fingerprint
    from jdsl_harness.eval.construction import (
        ConstructionSupply,
        ProcedureMemory,
        _a4_row,
        _supply_document,
        _write_atomic,
    )
    from jdsl_harness.eval.execution import fresh_world
    from jdsl_harness.eval.generated import GeneratedArtifact
    from jdsl_harness.eval.metrics import CompilationCosts, summarize_inference

    families = _families()[:1]
    family = families[0]
    models = _models()
    ledger = tmp_path / "inference_ledger.jsonl"
    rows = []
    supply = ConstructionSupply()
    _, package, provenance = _independent(tmp_path, family)
    package.evidence_digest = evidence_fingerprint(
        fresh_world(family.world, family.training_seed).generate_episodes(family.training_episodes)
    )
    package.construction_seconds = provenance["construction_seconds"]
    package.review_seconds = provenance["review_seconds"]
    package.metadata = {**provenance, "construction": "independent_human_authored_not_fixture_or_compiler"}
    supply.authored[family.family_id] = package
    supply.ledgers[family.family_id] = {
        "A4": CompilationCosts(
            construction_seconds=package.construction_seconds, compilation_seconds=package.review_seconds
        )
    }
    rows.append(_a4_row(family, package, package.evidence_digest, supply.ledgers[family.family_id]["A4"]))
    for index, arm in enumerate(("A2", "A5"), 1):
        record = _record(index)
        models.teacher.telemetry.append(record)
        artifact = (
            ProcedureMemory(
                "Inspect and abstain.",
                evidence_digest=package.evidence_digest,
                construction_usd=record.estimated_cost_usd,
                construction_seconds=0.1,
                teacher_model_id=MODEL,
                teacher_calls=1,
                inference=(record,),
            )
            if arm == "A2"
            else GeneratedArtifact(
                family.family_id,
                "def run(inputs):\n    return {'status': 'abstained', 'reason': 'fake', 'state': {}}\n",
                package.evidence_digest,
                teacher_model_id=MODEL,
                teacher_calls=1,
                construction_usd=record.estimated_cost_usd,
                construction_seconds=0.1,
                inference=(record,),
                metadata={"construction": "teacher_generated_python"},
            )
        )
        if arm == "A2":
            supply.procedures[family.family_id] = artifact
            raw = artifact.render().encode()
            from jdsl_harness.eval.construction import TOOLS, digest, document_digest
        else:
            supply.generated[family.family_id] = artifact
            raw = artifact.source.encode()
        supply.ledgers[family.family_id][arm] = CompilationCosts(
            construction_seconds=0.1, construction_usd=record.estimated_cost_usd
        )
        ordinal = index - 1
        identity = annotated_record(record, "teacher", ordinal, owner=f"construction:{family.family_id}:{arm}")
        append_records(ledger, [identity])
        row = {
            "arm": arm,
            "family": family.family_id,
            "artifact_sha256": digest(raw),
            "artifact_content_base64": __import__("base64").b64encode(raw).decode(),
            "evidence_digest": package.evidence_digest,
            "teacher_model_id": MODEL,
            "teacher_calls": 1,
            "repair_rounds": 0,
            "inference": summarize_inference([record]),
            "construction_seconds": 0.1,
            "construction_usd": record.estimated_cost_usd,
            "checkpoint": {
                "owner": f"construction:{family.family_id}:{arm}",
                "ordinal": ordinal,
                "role": "teacher",
                "record_sha256": identity["record_sha256"],
            },
            "metadata": dict(artifact.metadata) if arm == "A5" else {},
            "compilation_costs": supply.ledgers[family.family_id][arm].to_dict(),
            "prompt_sha256": document_digest({"synthetic": arm}),
            "teacher_system_sha256": digest(b"synthetic"),
            "tool_schema_sha256": document_digest(TOOLS),
        }
        rows.append(row)
    document = _supply_document(rows, _config().teacher, complete=True)
    _write_atomic(tmp_path / "construction_supply.json", document)
    config = replace(
        _config(max_provider_calls=2, max_spend_usd=2 * record.estimated_cost_usd, max_transport_attempts=2),
        construction_digest=document["supply_digest"],
    )
    candidates = prepare_candidates(families, config=config, directory=tmp_path, supply=supply)
    boundary = {
        "source_sha256": candidates[0].generated.digest,
        "proof_digest": "sha256:synthetic",
        "adapter_revision": "synthetic",
        "adapter_sha256": "sha256:synthetic",
    }
    candidates[0].generated = replace(candidates[0].generated, external_execution=boundary)
    case = family.cases[0]
    manifest = {
        "schema": "jdsl.comparison_manifest.v1",
        "config_hash": None,
        "cases": [
            {
                "family": family.family_id,
                "case_id": case.case_id,
                "seed": case.seed,
                "scenario_group_id": case.group_id,
                "branch": case.branch,
                "split": case.split,
                "initial_state_hash": candidates[0].initial_case_hashes[case.case_id],
            }
        ],
        "repeats": config.repeats,
        "enabled_arms": list(PRIMARY_ARMS),
        "execution_contracts": {
            family.family_id: {"A5": {"source_sha256": candidates[0].generated.digest, **boundary}}
        },
    }
    from jdsl_harness.eval.comparison import _canonical, _digest

    manifest["config_hash"] = _digest(_canonical(config.to_dict()).encode())
    from jdsl_harness.eval.construction import artifact_construction_rows

    _write_atomic(tmp_path / "construction.json", artifact_construction_rows(candidates, document))
    _write_atomic(tmp_path / "manifest.json", manifest)
    execution_rows = []
    for arm in PRIMARY_ARMS:
        run_id = f"{family.family_id}:{case.case_id}:{arm}:0"
        row = {
            "schema": "jdsl.comparison_row.v1",
            "run_id": run_id,
            "family": family.family_id,
            "case_id": case.case_id,
            "scenario_group_id": case.group_id,
            "branch": case.branch,
            "split": case.split,
            "input_schema_version": "jdsl.common_caller_input.v1",
            "world_revision": "public.development.v1",
            "world": case.world,
            "seed": case.seed,
            "arm": arm,
            "repeat": 0,
            "backend": "live",
            "evidence_tier": "live",
            "track": config.track,
            "initial_state_hash": candidates[0].initial_case_hashes[case.case_id],
            "status": "abstained",
            "outcome_status": "abstained",
            "success": False,
            "evaluable": True,
            "classification": "valid_abstention",
            "inference": None,
            "cost_usd": None,
        }
        row["inference"] = __import__("jdsl_harness.eval.checkpoint", fromlist=["bind_inference"]).bind_inference(
            {
                "inference": __import__(
                    "jdsl_harness.eval.metrics", fromlist=["summarize_inference"]
                ).summarize_inference([])
            },
            checkpoint=ledger,
            prices=models.teacher.telemetry.prices,
            phase="execution",
            owner=f"execution:{run_id}",
        )["inference"]
        if arm == "A5":
            actual = {**boundary, "phases": [{"boundary": boundary}]}
            from jdsl_harness.eval.comparison import _external_a5_identity

            row["artifact_digest"] = candidates[0].generated.digest
            row["metadata"] = _external_a5_identity(actual)
        elif arm in {"A4", "A8"}:
            row["artifact_digest"] = getattr(candidates[0], "authored" if arm == "A4" else "frozen").digest
        execution_rows.append(row)
    with (tmp_path / "runs.jsonl").open("w") as stream:
        for row in execution_rows:
            stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    _checkpoint(tmp_path, {**manifest, "complete": True}, {(family.family_id, case.case_id)}, len(execution_rows))
    return config, candidates, document, execution_rows, models


def test_complete_grid_restores_at_exhausted_cap_and_report_is_read_only(tmp_path, monkeypatch):
    config, candidates, document, rows, models = _retained_grid(tmp_path)
    restored = _models()
    guard = LiveBudgetGuard(config, restored, checkpoint=tmp_path / "inference_ledger.jsonl")
    guard.validate(dispatch=False)
    assert guard.calls() == config.max_provider_calls
    assert guard.attempts() == config.max_transport_attempts
    assert guard.spend() == config.max_spend_usd
    missing = _missing_execution_rows(candidates, [], config, tmp_path)
    assert (
        _admit_remaining_budget(guard, missing, restored.teacher.telemetry.prices)["remaining_logical_call_ceiling"]
        == 0
    )
    retained, construction = validate_retained_comparison(
        candidates,
        config=config,
        directory=tmp_path,
        supply_document=document,
        prices=restored.teacher.telemetry.prices,
    )
    assert len(retained) == 6 and construction["supply_digest"] == document["supply_digest"]
    wrapped = guard.registry()
    before_dispatch = len(ledger_rows(tmp_path / "inference_ledger.jsonl"))
    resumed = run_comparison(candidates, config=config, directory=tmp_path, models=wrapped)
    assert resumed.resumed == 6 and len(resumed.rows) == 6
    # A8 launch failure blocks the full paid grid; it is not silently skipped.
    from dataclasses import replace

    failed_candidates = [replace(candidates[0], construction_errors={"A8": "synthetic launch denial"})]
    with pytest.raises(ValueError, match="complete six-arm grid"):
        run_comparison(failed_candidates, config=config, directory=tmp_path / "a8-denied", models=wrapped)
    assert before_dispatch == len(ledger_rows(tmp_path / "inference_ledger.jsonl"))
    from argparse import Namespace

    from jdsl_harness.eval.reporting import build_report

    summary, markdown = build_report(rows, config=config, construction=construction, samples=10, seed=1)
    (tmp_path / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    (tmp_path / "report.md").write_text(markdown)
    _write_config = tmp_path / "config.resolved.json"
    prices_path = tmp_path / "prices.json"
    prices_path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "tinker_id": MODEL,
                        "name": "synthetic-check-only",
                        "context": "1K",
                        "input": "$0.1",
                        "cached_input": "$0.01",
                        "output": "$1",
                    }
                ]
            }
        )
    )
    from dataclasses import replace

    from jdsl_harness.eval.comparison import _digest
    from jdsl_harness.eval.live import sha256

    config = replace(config, price_version=sha256(prices_path.read_bytes()), bootstrap_samples=10, bootstrap_seed=1)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            json.loads((tmp_path / "manifest.json").read_text())
            | {"config_hash": _digest(json.dumps(config.to_dict(), sort_keys=True, separators=(",", ":")).encode())},
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    _checkpoint(
        tmp_path,
        json.loads((tmp_path / "manifest.json").read_text()) | {"complete": True},
        {(candidates[0].family.family_id, candidates[0].family.cases[0].case_id)},
        6,
    )
    _write_config.write_text(json.dumps(config.to_dict(), indent=2, sort_keys=True) + "\n")
    args = Namespace(
        output=tmp_path,
        cases=Path("unused-cases.json"),
        pricebook=prices_path,
        tokenizer_adapter=None,
        authored_manifest=None,
        a5_launcher=None,
        a5_boundary_proof=None,
    )
    expected_cases = [{"family": "w0-inspection", "world": "w0", "seed": 20, "scenario_group_id": "w0-test"}]
    monkeypatch.setattr(
        "jdsl_harness.eval.live_cli._read",
        lambda path: expected_cases if Path(path) == Path("unused-cases.json") else json.loads(Path(path).read_text()),
    )
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert report(args) == 0
    assert checkpoint(args) == 0
    after = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert before == after
    # Tampering with a row's claimed response identities or checkpoint identities
    # cannot borrow another execution owner's ledger records.
    attacked = copy.deepcopy(rows)
    attacked[0]["inference"]["response_identities"] = [["tinker", MODEL, "borrowed", "chat.completions"]]
    with (tmp_path / "runs.jsonl").open("w") as stream:
        for row in attacked:
            stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    with pytest.raises(ValueError, match="reconcile|identity"):
        validate_retained_comparison(
            candidates,
            config=config,
            directory=tmp_path,
            supply_document=document,
            prices=restored.teacher.telemetry.prices,
        )


def test_orphan_ledger_record_denies_complete_grid_report(tmp_path):
    config, candidates, document, rows, models = _retained_grid(tmp_path)
    extra = _record(99)
    append_records(tmp_path / "inference_ledger.jsonl", [annotated_record(extra, "frontier", 0, owner=None)])
    with pytest.raises(ValueError, match="unowned|orphan"):
        _validate_ledger_conservation(tmp_path / "inference_ledger.jsonl", document, rows)
    # Extra construction owners are not made valid by attaching a row elsewhere.
    from jdsl_harness.eval.construction import document_digest

    document["families"].append(copy.deepcopy(next(row for row in document["families"] if row["arm"] == "A2")))
    document["families"][-1]["family"] = "foreign"
    document["supply_digest"] = document_digest(
        {key: value for key, value in document.items() if key != "supply_digest"}
    )
    with pytest.raises(ValueError):
        validate_retained_comparison(
            candidates,
            config=config,
            directory=tmp_path,
            supply_document=document,
            prices=models.teacher.telemetry.prices,
        )


def test_one_missing_row_at_exhausted_cap_is_denied_before_dispatch(tmp_path):
    config, candidates, document, rows, models = _retained_grid(tmp_path)
    with (tmp_path / "runs.jsonl").open("w") as stream:
        for row in rows[:-1]:
            stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
    _checkpoint(tmp_path, json.loads((tmp_path / "manifest.json").read_text()) | {"complete": False}, set(), 5)
    restored = _models()
    guard = LiveBudgetGuard(config, restored, checkpoint=tmp_path / "inference_ledger.jsonl")
    missing = _missing_execution_rows(candidates, [], config, tmp_path)
    assert len(missing) == 1
    with pytest.raises(RuntimeError, match="cannot cover"):
        _admit_remaining_budget(guard, missing, restored.teacher.telemetry.prices)
    assert len(ledger_rows(tmp_path / "inference_ledger.jsonl")) == 2


def test_report_command_uses_the_callers_launcher(monkeypatch):
    import shlex
    import sys
    from argparse import Namespace

    from jdsl_harness.eval.live_cli import _command

    monkeypatch.setattr(sys, "argv", ["owner tools/run.py", "audit"])
    args = Namespace(config="config.json", cases="cases.json", pricebook="prices.json", output="my run")
    command = shlex.split(_command("report", args))
    assert command[2:6] == [sys.executable, "-B", "owner tools/run.py", "report"]
    assert command[-2:] == ["--output", "my run"]
