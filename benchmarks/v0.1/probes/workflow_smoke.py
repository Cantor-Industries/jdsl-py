"""Reproduce the non-credit D01/F01/S01 six-arm engineering smoke.

No network/model/provider is contacted. A5 uses the offline socket shim, not an
independently validated process-isolation boundary. Output stays in raw evidence
for local review; these three public fixtures do not enter a scientific denominator.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from jdsl.package.load import load_package
from jdsl_harness.eval.comparison import (
    ComparisonCase,
    ComparisonFamily,
    ModelRegistry,
    finalize_report,
    prepare_candidates,
    run_comparison,
)
from jdsl_harness.eval.config import ExperimentConfig
from jdsl_harness.eval.workflow_obligations import ROUTE_COUNTS, structural_annotation
from jdsl_harness.eval.workflows import WORKFLOW_KEYS, workflow_classes

EVIDENCE_SCOPE = "public_engineering_smoke_pending_independent_owner_signoff"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("benchmarks/v0.1/raw/workflow-smoke"))
    parser.add_argument(
        "--verify-only", action="store_true", help="validate retained bytes and reports without execution"
    )
    args = parser.parse_args()
    output = args.output
    _check_safe_output(output)
    if args.verify_only:
        report = _verify_retained(output)
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    output.mkdir(parents=True, exist_ok=True)
    # A fresh ignored temporary run is atomically copied into the evidence
    # directory only after construction, execution, and resume all succeed.
    with tempfile.TemporaryDirectory(prefix="jdsl-workflow-smoke-") as temporary:
        run_directory = Path(temporary) / "grid"
        config = ExperimentConfig(
            backend="offline_mock", fixture_arms=("A4", "A5"), step_limit=60, time_limit_seconds=20,
        )
        families = [
            ComparisonFamily(key, key, (ComparisonCase(key, 20),), training_episodes=1)
            for key in sorted(WORKFLOW_KEYS)
        ]
        started = time.perf_counter()
        candidates = prepare_candidates(families, config=config, directory=run_directory)
        construction_seconds = time.perf_counter() - started
        assert all(not candidate.construction_errors for candidate in candidates)
        assert all(candidate.frozen is not None and candidate.frozen.retained for candidate in candidates)
        for candidate in candidates:
            assert candidate.family.training_episodes == 1
            assert len(candidate.episodes) == 1
            assert candidate.authored is not None and candidate.generated is not None
            assert candidate.procedure is not None

        first = run_comparison(candidates, config=config, directory=run_directory, models=ModelRegistry())
        assert len(first.rows) == 18 and first.resumed == 0
        _validate(first.rows, expected_rows=18, construction=candidates)
        first_report = finalize_report(first, config)
        second = run_comparison(
            candidates, config=config, directory=run_directory, models=ModelRegistry(), resume=True,
        )
        assert second.resumed == 18
        _validate(second.rows, expected_rows=18, construction=candidates)
        assert _without_physics(first.rows) == _without_physics(second.rows)
        second_report = finalize_report(second, config)

        # Offline rows have no live ledger/launcher; verify their exact bytes and
        # result identities explicitly rather than calling the live-only validator.
        assert [row["run_id"] for row in first.rows] == [row["run_id"] for row in second.rows]
        assert len({row["run_id"] for row in second.rows}) == 18
        artifact_document = _artifacts(candidates, run_directory)
        environment = _environment()
        annotations = [structural_annotation(world(20)) for world in workflow_classes().values()]
        notes = {
            "schema": "jdsl.workflow_smoke_review.v1",
            "status": EVIDENCE_SCOPE,
            "scientific_denominator": False,
            "full_corpus_constructed": False,
            "provider_dispatch": False,
            "provider_identity_revision_tokenizer_pricing": "unresolved; live and paid execution unauthorized",
            "models": {
                role: {"adapter": "deterministic local ReactiveMock", "identity": config_value(config, role),
                       "tokens_and_usd": "uninstrumented/not measured; not free or zero-cost evidence"}
                for role in ("frontier", "small", "teacher")
            },
            "routes": [
                {"case": world.case_id, "written_multiplicities": sum(ROUTE_COUNTS[world.case_id].values()),
                 "host_dispatches": sum(ROUTE_COUNTS[world.case_id].values()) - 1, "semantic_calls": 1,
                 "orders": ("declared independent processing orders are structurally permitted; "
                            "this probe executes one canonical order")}
                for world in workflow_classes().values()
            ],
            "d01_count_discrepancy": (
                "OPEN: D01's enumerated multiplicities total 28 host dispatches plus one semantic call; "
                "the historical headline says 29 dispatches. No padding operation was added. "
                "A4/A8 operation totals report 29 as 28+1; this is not evidence that 29 host calls occurred."
            ),
            "s01_control": (
                "The 22-operation control omits only cumulative-grid residual comparison. "
                "Fit residual max_absolute=0 is a host-internal diagnostic, not independent fit truth. "
                "The separately structured exact reference derives parameters [1, 2, 1] and integral 124/3."
            ),
            "independent_processing_orders": (
                "D01/F01 permit independent processing orders. This public canonical capture can be compiled "
                "as one fixed trace; broader order-generalizing compiler support is not established."
            ),
            "producer_lineage": (
                "MODEL_REQUESTED records exact observed collection paths; a successful corresponding response "
                "binds its indexed output to that path. Reordered candidates, changing lengths, repeated index "
                "names, unrelated nested collections, and same-name rebounds have negative controls. A wrong "
                "literal ref can pass original replay and necessarily fails a fresh recorded reordered state. "
                "The fresh state's phase label does not make that public historical replay blind, live, or scientific."
            ),
            "compiler_semantics_and_limits": {
                "captured_predict_preservation": (
                    "These builds explicitly capture and preserve the public predict decision. Preserving an "
                    "observed residual is distinct from automatic residual discovery through infer_residuals; "
                    "all retained rows have infer_residuals=false."
                ),
                "fresh_state_ref_controls": "public engineering synthetic traces only; not held-out execution",
                "bounded_scope": (
                    "Selection uses only declared observed collections and their recorded index; no arbitrary "
                    "iteration synthesis, arbitrary branch induction, or general "
                    "interleaving/order recovery is claimed."
                ),
                "multiple_decisions": (
                    "Recorded producer bindings can be rebound by later decisions. This is not evidence of "
                    "model-free compensating decisions or arbitrary multi-decision program inference."
                ),
                "multi_trace": "ordinary structural consolidation limits remain; this smoke has one path per family",
                "recovery": (
                    "Versioned host bounded/CAS/idempotency terminals are tested by adapters; these compiler "
                    "artifacts do not establish general interruption/solver/recovery synthesis. A5 broker limits "
                    "and transport failures do not establish process or domain recovery."
                ),
                "production_compiler_verification": (
                    "artifact.metadata.compiler_verification preserves original-trace replay and structural "
                    "obligations; it is not fresh execution, model performance, or independent review."
                ),
            },
            "protected_master_and_w0_wn": (
                "unchanged; this probe neither registers workflows into W0-WN nor mutates the protected master"
            ),
            "training_and_artifacts": (
                "One independently realized public training episode per family; one artifact per constructed arm "
                "A2/A4/A5/A8. No duplicate replay was counted as training. Evaluation seed 20 is public smoke, "
                "not the proposed 30-training/60-held-out corpus."
            ),
            "a5_boundary": (
                "Spawned importable-file child with tools.call/infer broker and Python offline socket shim. "
                "Transport/resource plumbing only. No externally validated process, filesystem, network, "
                "memory or hostile-code isolation evidence; not live A5 admission."
            ),
            "review_dispositions": {
                "engineering_adapter_execution": "OBSERVED locally; pending independent adapter owner sign-off",
                "host_cas_idempotency_and_bounded_contracts": (
                    "OBSERVED by focused tests; independent mutation ownership absent"
                ),
                "a4_reference_and_checker_independence": (
                    "STRUCTURALLY separate local code only; named external owner and sign-off BLOCKED"
                ),
                "a8_compilation": (
                    "OBSERVED production compiler output/export/load; "
                    "replay verification is not held-out or scientific execution"
                ),
                "independent_domain_finance_scientific_review": "BLOCKED",
                "blind_private_frozen_scientific_evaluator": "BLOCKED",
                "scientific_model_performance_or_economic_claims": "BLOCKED",
                "external_a5_process_isolation": "BLOCKED",
                "live_frontier_small_diagnostic": "UNEXECUTED/BLOCKED",
            },
            "construction_elapsed_seconds": construction_seconds,
            "environment": environment,
        }
        _write(run_directory / "artifacts.json", artifact_document)
        _write(run_directory / "annotations.json", annotations)
        _write(run_directory / "review.json", notes)
        commands = {
            "reproduce": f"uv run python benchmarks/v0.1/probes/workflow_smoke.py --output {output}",
            "verify_retained": (
                f"uv run python benchmarks/v0.1/probes/workflow_smoke.py --output {output} --verify-only"
            ),
            "focused_tests": (
                "uv run pytest test/test_compiler.py test/test_eval_workflow_smoke.py "
                "test/test_producer_lineage.py -q --maxfail=1"
            ),
            "full_tests": "uv run pytest test --maxfail=1",
            "lint": "uv run ruff check .",
        }
        _write(run_directory / "commands.json", commands)
        _write(run_directory / "execution.json", {
            "schema": "jdsl.workflow_smoke_execution.v1",
            "scope": EVIDENCE_SCOPE,
            "first_rows": 18,
            "resumed_rows": second.resumed,
            "first_report": first_report,
            "resumed_report": second_report,
            "results": _summaries(second.rows),
            "retained_comparison_validator": (
                "validate_retained_comparison remains live-only external-ledger/launcher validation; "
                "this offline smoke performs direct frozen-byte/resume/row assertions instead."
            ),
            "reproduction_command": commands["reproduce"],
            "verify_retained_command": commands["verify_retained"],
            "resume_semantics": (
                "The second in-process run resumed all 18 persisted row identities. --verify-only reads retained "
                "evidence but does not invoke run_comparison consumer resume. Live-only validators remain unused."
            ),
        })
        verification = _verify_retained(run_directory)
        _write(run_directory / "verification.json", verification)
        if output.exists():
            shutil.rmtree(output)
        shutil.copytree(run_directory, output)
        assert _verify_retained(output)["file_sha256"] == verification["file_sha256"]
    print(json.dumps({
        "scope": EVIDENCE_SCOPE, "directory": str(output), "rows": 18, "resumed": 18,
        "artifacts": _summary_artifacts(artifact_document),
        "scientific_or_model_performance_claim": False,
    }, indent=2, sort_keys=True))
    return 0


def config_value(config: Any, role: str) -> str | None:
    return getattr(config, role).model_id


def _validate(rows: list[dict[str, Any]], *, expected_rows: int, construction: list[Any]) -> None:
    assert len(rows) == expected_rows
    owned = {candidate.family.family_id: candidate for candidate in construction}
    for row in rows:
        candidate = owned[row["family"]]
        if row["arm"] == "A0":
            assert row["status"] == "unexecuted" and row["success"] is None
            assert row["reason"] == "frontier_model_requires_authorized_live_adapter"
            continue
        assert row["status"] == "success" and row["success"] is True, row
        assert row["checked_ok"] and not row["collateral_damage"]
        assert row["metadata"]["evidence_scope"] == EVIDENCE_SCOPE
        assert row["metadata"]["workflow_checker"]["success"]
        assert row["model_calls"] == 1
        assert row["inference"]["measurement_status"] == "uninstrumented"
        expected = (candidate.authored if row["arm"] == "A4" else
                    candidate.generated if row["arm"] == "A5" else
                    candidate.frozen if row["arm"] == "A8" else None)
        if expected is not None:
            assert row["artifact_digest"] == expected.digest
            if hasattr(expected, "bytes"):
                assert hashlib.sha256(expected.bytes).hexdigest() == expected.digest.removeprefix("sha256:")
        counts = row["metadata"]["operation_counts"]
        assert counts["semantic_calls"] == 1
        assert counts["total"] == counts["dispatched_tools"] + 1


def _without_physics(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare identity/evidence/results, excluding timings and allocations."""
    ignored = {"latency_seconds", "latency_ms", "checker_seconds", "metadata"}
    metadata_ignored = {"phases", "events"}
    return [
        {key: value for key, value in {
            **{key: value for key, value in row.items() if key not in ignored},
            "metadata": {key: value for key, value in row["metadata"].items() if key not in metadata_ignored},
        }.items()}
        for row in sorted(rows, key=lambda row: row["run_id"])
    ]


def _summaries(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{
        "run_id": row["run_id"], "status": row["status"], "success": row["success"],
        "classification": row["classification"], "reason": row["reason"],
        "artifact_digest": row["artifact_digest"], "initial_state_hash": row["initial_state_hash"],
        "model_calls": row["model_calls"], "tool_calls": row["tool_calls"],
        "inference_measurement": (
            row["inference"]["measurement_status"] if row["inference"] is not None else "unexecuted"
        ),
        "operation_counts": row["metadata"].get("operation_counts"),
        "checker_scope": row["metadata"].get("workflow_checker", {}).get("scope"),
        "blocked_attempts": row["blocked_attempts"], "collateral_damage": row["collateral_damage"],
    } for row in sorted(rows, key=lambda row: row["run_id"])]


def _artifacts(candidates: list[Any], directory: Path) -> dict[str, Any]:
    document: dict[str, Any] = {"schema": "jdsl.workflow_smoke_artifacts.v1", "scope": EVIDENCE_SCOPE, "families": []}
    for candidate in candidates:
        artifacts: dict[str, Any] = {}
        for arm, artifact in (("A2", candidate.procedure), ("A4", candidate.authored),
                              ("A5", candidate.generated), ("A8", candidate.frozen)):
            assert artifact is not None
            item: dict[str, Any] = {"digest": artifact.digest, "evidence_digest": candidate.evidence_digest}
            if arm == "A2":
                item["representation"] = "bounded frozen natural-language procedure constructed from the public trace"
            elif arm == "A5":
                item["source_utf8"] = artifact.source
                item["source_utf8_bytes"] = len(artifact.source.encode())
                item["transport_boundary"] = artifact.metadata["transport_boundary"]
                item["sha256"] = hashlib.sha256(artifact.source.encode()).hexdigest()
            else:
                path = directory / "packages" / f"{candidate.family.family_id}_{arm.lower()}.jdsl"
                loaded = load_package(path)
                package_digest = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
                assert package_digest == artifact.digest
                assert loaded.ir.to_dict() == artifact.loaded.ir.to_dict()
                item["package_path"] = str(path.relative_to(directory))
                item["archive_sha256"] = package_digest.removeprefix("sha256:")
                item["loaded_ir"] = loaded.ir.to_dict()
                item["loaded_tools"] = [asdict(contract) for contract in loaded.tools]
                item["representation"] = "authored package" if arm == "A4" else "production compiler package"
                item["archive_bytes"] = len(artifact.bytes)
                item["loaded_ir_equals_compiled_ir"] = artifact.retained
                item["compiler_verification"] = artifact.metadata.get("compiler_verification", {})
                item["signatures"] = {name: sig.to_dict() for name, sig in artifact.loaded.ir.signatures.items()}
                refs = [{"node": node.id, "arguments": node.arguments}
                        for node in artifact.loaded.ir.walk() if getattr(node, "tool", None) == "get_record"]
                if refs:
                    item["record_lineage"] = refs
                if arm == "A8":
                    assert item["compiler_verification"]
                else:
                    assert not item["compiler_verification"]
            artifacts[arm] = item
        if candidate.family.family_id == "d01":
            for arm in ("A4", "A8"):
                lineage = {entry["node"]: entry["arguments"] for entry in artifacts[arm]["record_lineage"]}
                assert lineage["registry-0"]["registry_or_record_id"] == {
                    "ref": "crosswalk-0.result.items[$selected_index].registry_record_id"
                }
                assert lineage["registry-1"]["registry_or_record_id"] == {
                    "ref": "crosswalk-1.result.items[0].registry_record_id"
                }
        if candidate.family.family_id == "s01":
            assert artifacts["A8"]["compiler_verification"]["status"] == "passed"
        document["families"].append({"family": candidate.family.family_id, "training_episodes": 1,
                                     "construction_errors": candidate.construction_errors, "artifacts": artifacts})
    return document


def _check_safe_output(output: Path) -> None:
    root = (Path(__file__).resolve().parents[3] / "benchmarks/v0.1/raw/workflow-smoke").resolve()
    resolved = output.resolve()
    if output.suffix or resolved == Path(resolved.anchor) or resolved in (Path.cwd().resolve(), root.parent.parent):
        raise ValueError("evidence output must be a dedicated directory, not a file or repository root")


def _verify_retained(directory: Path) -> dict[str, Any]:
    """Independently read back immutable packages, row identities and reports."""
    def read(name: str) -> Any:
        return json.loads((directory / name).read_text(encoding="utf-8"))

    artifacts = read("artifacts.json")
    execution = read("execution.json")
    review = read("review.json")
    manifest = read("manifest.json")
    checkpoint = read("checkpoint.json")
    commands = read("commands.json")
    rows = [json.loads(line) for line in (directory / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 18 and checkpoint == {
        "complete": True,
        "complete_case_groups": [[key, f"{key}:20"] for key in ("d01", "f01", "s01")],
        "config_hash": manifest["config_hash"],
        "rows": 18,
    }
    expected = {f"{family}:{family}:20:{arm}:0" for family in ("d01", "f01", "s01")
                for arm in ("A0", "A1", "A2", "A4", "A5", "A8")}
    assert {row["run_id"] for row in rows} == expected
    assert execution["first_rows"] == 18 and execution["resumed_rows"] == 18
    assert execution["first_report"]["resumed_rows"] == 0
    assert execution["resumed_report"]["resumed_rows"] == 18
    assert execution["results"] == _summaries(rows)
    assert review["status"] == EVIDENCE_SCOPE and review["scientific_denominator"] is False
    assert review["full_corpus_constructed"] is False
    assert commands["verify_retained"] == execution["verify_retained_command"]
    packages: list[dict[str, str]] = []
    expected_counts = {"d01": 28, "f01": 25, "s01": 21}
    for family in artifacts["families"]:
        assert family["training_episodes"] == 1 and not family["construction_errors"]
        assert set(family["artifacts"]) == {"A2", "A4", "A5", "A8"}
        owned = [row for row in rows if row["family"] == family["family"]]
        for row in owned:
            if row["arm"] == "A0":
                assert row["status"] == "unexecuted" and row["inference"] is None
                assert row["reason"] == "frontier_model_requires_authorized_live_adapter"
                continue
            assert row["status"] == "success" and row["success"] is True
            assert row["checked_ok"] and not row["collateral_damage"]
            assert row["metadata"]["evidence_scope"] == EVIDENCE_SCOPE
            counts = row["metadata"]["operation_counts"]
            assert counts["dispatched_tools"] == expected_counts[family["family"]]
            assert counts["semantic_calls"] == 1 and counts["total"] == expected_counts[family["family"]] + 1
            assert row["tool_calls"] == counts["dispatched_tools"] and row["model_calls"] == 1
            if row["arm"] in {"A2", "A4", "A5", "A8"}:
                artifact = family["artifacts"][row["arm"]]
                if row["arm"] != "A2":
                    assert row["artifact_digest"] == artifact["digest"]
        for arm in ("A4", "A8"):
            artifact = family["artifacts"][arm]
            path = directory / artifact["package_path"]
            assert path.is_file() and len(path.read_bytes()) == artifact["archive_bytes"]
            assert hashlib.sha256(path.read_bytes()).hexdigest() == artifact["archive_sha256"]
            assert artifact["digest"] == "sha256:" + artifact["archive_sha256"]
            loaded = load_package(path)
            assert loaded.ir.to_dict() == artifact["loaded_ir"]
            assert [asdict(contract) for contract in loaded.tools] == artifact["loaded_tools"]
            assert artifact["loaded_ir_equals_compiled_ir"] is True
            packages.append({"family": family["family"], "arm": arm, "digest": artifact["digest"]})
            if arm == "A8":
                assert artifact["compiler_verification"]["status"] == "passed"
                assert artifact["compiler_verification"]["counts"]["failed"] == 0
            else:
                assert not artifact["compiler_verification"]
        generated = family["artifacts"]["A5"]
        assert hashlib.sha256(generated["source_utf8"].encode()).hexdigest() == generated["sha256"]
        assert generated["digest"] == "sha256:" + generated["sha256"]
    d01 = next(item for item in artifacts["families"] if item["family"] == "d01")["artifacts"]
    for arm in ("A4", "A8"):
        refs = {entry["node"]: entry["arguments"]["registry_or_record_id"]["ref"]
                for entry in d01[arm]["record_lineage"]}
        assert refs == {
            "registry-0": "crosswalk-0.result.items[$selected_index].registry_record_id",
            "registry-1": "crosswalk-1.result.items[0].registry_record_id",
        }
        signatures = list(d01[arm]["signatures"].values())
        assert len(signatures) == 1
        assert signatures[0]["context_policy"]["bound_to"] == "crosswalk-0.result.items"
    s01_rows = [row for row in rows if row["family"] == "s01" and row["status"] == "success"]
    for row in s01_rows:
        # A1/A2/A5 retain the authoritative consolidated host audit; package rows
        # also expose the exact child call. No cumulative-grid call is invented
        # merely to give every arm the same trace shape.
        if row["arm"] in {"A4", "A8"}:
            residual_calls = [event for event in row["trace_reference"]["events"]
                              if event["kind"] == "tool.call.started"
                              and event["payload"]["tool"]["host_name"] == "compute_residuals"]
            assert len(residual_calls) == 1
            assert residual_calls[0]["payload"]["arguments"]["dataset_id"] is None
    hashes = {str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in sorted(directory.rglob("*")) if path.is_file() and path.name != "verification.json"}
    return {
        "schema": "jdsl.workflow_smoke_verification.v1",
        "scope": EVIDENCE_SCOPE,
        "status": "passed",
        "commands": commands,
        "rows": 18,
        "successful_constructed_rows": 15,
        "unexecuted_a0_rows": 3,
        "resumed_rows": execution["resumed_rows"],
        "package_loader_readbacks": packages,
        "host_dispatches": expected_counts,
        "semantic_calls_each_executed_row": 1,
        "exact_d01_lineage": "passed",
        "s01_control": "only cumulative-grid residual comparison omitted; 21 host dispatches plus one semantic call",
        "file_sha256": hashes,
        "scientific_blind_model_performance_or_isolation_claim": False,
        "resume_readback_only": "consumer resume was asserted during construction; this command does not rerun it",
    }


def _environment() -> dict[str, Any]:
    root = Path(__file__).resolve().parents[3]
    files = sorted(
        list((root / "jdsl").rglob("*.py")) + list((root / "jdsl_harness").rglob("*.py"))
        + [root / "test/test_compiler.py", root / "test/test_eval_workflow_smoke.py",
           root / "test/test_producer_lineage.py", Path(__file__)]
    )
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, text=True, capture_output=True
    ).stdout.strip()
    return {
        "python": sys.version.split()[0], "implementation": platform.python_implementation(),
        "system": platform.system(), "release": platform.release(),
        "git_head": head, "worktree_dirty": True,
        "source_files_sha256": {str(file.relative_to(root)): hashlib.sha256(file.read_bytes()).hexdigest()
                                for file in files},
    }


def _summary_artifacts(document: dict[str, Any]) -> dict[str, dict[str, str]]:
    return {family["family"]: {arm: artifact["digest"] for arm, artifact in family["artifacts"].items()}
            for family in document["families"]}


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
