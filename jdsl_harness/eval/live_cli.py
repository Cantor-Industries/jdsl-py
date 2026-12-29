"""Approval-bound six-arm development-live pilot; no implicit provider work.

Only ``construct`` and ``launch``/``resume`` can dispatch inference. Every paid
phase verifies the same owner nonce, cases, supply digest and pricebook bytes.
Planning, checkpoint inspection and reporting never instantiate SDK providers.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

from jdsl_harness.eval.checkpoint import ledger_rows, restore_records
from jdsl_harness.eval.comparison import (
    LiveBudgetGuard,
    finalize_report,
    prepare_candidates,
    run_comparison,
    snapshot_hash,
    validate_retained_comparison,
)
from jdsl_harness.eval.config import ExperimentConfig, load_config
from jdsl_harness.eval.construction import (
    freeze_supply,
    genuine_supply,
    load_authored,
    load_supply,
    private_root,
    public_families,
    validate_case_document,
    verify_supply_ownership,
)
from jdsl_harness.eval.live import (
    approval_nonce,
    approval_payload,
    estimated_ceiling,
    prepare_pilot,
    pricebook,
    registry_for,
)

BLOCKED = 10
REPOSITORY = Path(__file__).resolve().parents[2]
ROLES = ("frontier", "small", "teacher")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _inputs(args: argparse.Namespace, *, planning: bool = False) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    document = _read(args.config)
    cases = validate_case_document(_read(args.cases))
    if not isinstance(document, dict) or document.get("backend") != "live":
        raise ValueError("live pilot config must explicitly declare backend=live")
    if document.get("max_spend_usd", 51) > 50:
        raise ValueError("initial pilot hard spending ceiling is 50 USD")
    if planning:
        document = json.loads(json.dumps(document))
        for role in ROLES:
            metadata = document[role]["provider_metadata"]
            # Planning allowances are explicitly not measured/admitted ceilings.
            measured = metadata.get("measured_max_input_tokens")
            if isinstance(measured, int) and not isinstance(measured, bool) and measured > 0:
                metadata["max_input_tokens"] = measured
            metadata.pop("measured_max_input_tokens", None)
            metadata["tokenizer"] = metadata.get("tokenizer") or {"planning": "not_admitted_for_dispatch"}
    return document, cases


def admission_blockers(
    document: dict[str, Any], args: argparse.Namespace, cases: list[dict[str, Any]]
) -> list[dict[str, str]]:
    rows = []
    for role in ROLES:
        spec = document.get(role, {})
        metadata = spec.get("provider_metadata", {})
        if not spec.get("tokenizer_checked") or not isinstance(metadata.get("tokenizer"), dict):
            rows.append(
                {"code": f"{role}_tokenizer", "detail": "valid immutable model-specific tokenizer/revision absent"}
            )
        if not isinstance(spec.get("provider_metadata", {}).get("max_input_tokens"), int):
            rows.append({"code": f"{role}_input_ceiling", "detail": "measured maximum request tokens absent"})
        if not spec.get("provider_revision"):
            rows.append({"code": f"{role}_revision", "detail": "authenticated deployment/preflight revision absent"})
    if all(isinstance(document[role]["provider_metadata"].get("max_input_tokens"), int) for role in ROLES):
        estimate = estimated_ceiling(document, cases, args.pricebook)
        if not estimate["within_hard_limit_including_retry_reservations"]:
            rows.append({"code": "estimate_cap", "detail": "retry-inclusive exact reservation exceeds hard cap"})
        if not estimate["within_logical_call_cap"]:
            rows.append({"code": "logical_call_cap", "detail": "planned calls exceed the signed logical-call cap"})
        if document.get("max_transport_attempts", 0) < estimate["max_transport_attempts"]:
            rows.append(
                {
                    "code": "transport_cap_too_small",
                    "detail": "signed transport cap does not cover five attempts per planned call",
                }
            )
    if not os.environ.get("TINKER_API_KEY"):
        rows.append({"code": "credentials", "detail": "TINKER_API_KEY must be supplied only in the environment"})
    if not isinstance(document.get("max_transport_attempts"), int):
        rows.append({"code": "retry_cap", "detail": "frozen transport-attempt cap is absent"})
    if not args.tokenizer_adapter:
        rows.append({"code": "tokenizer_adapter", "detail": "external validated count-token adapter is absent"})
    if (
        document.get("live_approval") is not True
        or not isinstance(document.get("approval_nonce"), str)
        or not document["approval_nonce"]
    ):
        rows.append({"code": "approval", "detail": "explicit owner approval and exact HMAC nonce are absent"})
    if not isinstance(document.get("allow_construction_before_supply_digest", False), bool):
        rows.append({"code": "phase", "detail": "construction-only authority must be an exact boolean"})
    if args.command in {"construct", "approve", "audit"} and document.get("construction_digest"):
        rows.append({"code": "phase", "detail": "execution supply cannot be used as construction-only approval"})
    if args.command in {"launch", "resume", "checkpoint", "report"} and not document.get("construction_digest"):
        rows.append({"code": "construction_digest", "detail": "execution requires a reviewed frozen supply digest"})
    if document.get("allow_construction_before_supply_digest") and document.get("construction_digest"):
        rows.append({"code": "phase", "detail": "one nonce cannot combine construction and execution authority"})
    if not args.authored_manifest:
        rows.append({"code": "independent_A4", "detail": "independent A4 packages and authorship manifest are absent"})
    if args.command in {"launch", "resume"} and not args.a5_launcher:
        rows.append({"code": "a5_launcher", "detail": "external A5 sandboxed-launcher adapter is absent"})
    if args.command in {"launch", "resume"} and not args.a5_boundary_proof:
        rows.append(
            {
                "code": "a5_os_sandbox",
                "detail": "external OS sandbox preflight proof is absent; generic A5 stays unexecuted",
            }
        )
    if args.private_root:
        try:
            private_root(args.private_root, REPOSITORY)
        except (OSError, ValueError) as error:
            rows.append({"code": "external_root", "detail": str(error)})
    if args.appworld_root or args.appworld_manifest:
        rows.append(
            {"code": "appworld_evaluator", "detail": "AppWorld is a separate authenticated evaluation, not this pilot"}
        )
    if not os.environ.get("JDSL_PILOT_APPROVAL_KEY"):
        rows.append(
            {"code": "approval_key", "detail": "approval HMAC key is absent from the owner-supplied environment"}
        )
    return rows


def planning(args: argparse.Namespace) -> dict[str, Any]:
    document, cases = _inputs(args, planning=True)
    estimate = estimated_ceiling(document, cases, args.pricebook)
    blockers = admission_blockers(_read(args.config), args, cases)
    return {
        "schema": "jdsl.pilot_plan.v2",
        "status": "NOT_APPROVED_UNEXECUTED",
        "scientific_scope": "development_live_exploratory_public_cases",
        "estimate": estimate,
        "admission_blockers": blockers,
        "pricebook_is_planning_catalog_not_account_quote": True,
        "case_count": len(cases),
        "unique_scenario_groups": len({row["scenario_group_id"] for row in cases}),
        "provider_requests_sent": 0,
        "measured_provider_spend_usd": None,
        "commands": {
            name: _command(name, args)
            for name in ("approve", "construct", "launch", "resume", "checkpoint", "report", "audit")
        },
        "no_private_or_appworld_evidence": True,
    }


def readiness_audit(args: argparse.Namespace) -> dict[str, Any]:
    document, cases = _inputs(args)
    return {
        "schema": "jdsl.pilot_readiness.v2",
        "status": "blocked_not_executed",
        "admission_blockers": admission_blockers(document, args, cases),
        "prepared_output": _output_status(args.output),
        "no_scores_or_scientific_results": True,
    }


def _output_status(output: Path) -> dict[str, Any]:
    return {
        name: (output / name).exists()
        for name in (
            "construction_supply.json",
            "inference_ledger.jsonl",
            "manifest.json",
            "checkpoint.json",
            "runs.jsonl",
            "report.md",
            "summary.json",
        )
    }


def main(args: argparse.Namespace) -> int:
    try:
        if args.command == "plan":
            result = planning(args)
            _write(args.output / "pilot_plan.json", result)
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "audit":
            result = readiness_audit(args)
            _write(args.output / "readiness.json", result)
            print(json.dumps(result, indent=2))
            return BLOCKED if result["admission_blockers"] else 0
        if args.command == "approve":
            document, cases = _inputs(args)
            print(
                json.dumps(
                    {
                        "instruction": "Owner review only; this does not set live_approval or dispatch inference.",
                        "payload": approval_payload(document, cases, args.pricebook, attachments=_attachments(args)),
                        "nonce": approval_nonce(document, cases, args.pricebook, attachments=_attachments(args)),
                    },
                    indent=2,
                )
            )
            return 0
        if args.command == "checkpoint":
            return checkpoint(args)
        if args.command == "report":
            return report(args)
        if args.command == "construct":
            return construct(args)
        return launch(args)
    except (ValueError, OSError, json.JSONDecodeError, KeyError, TypeError, SyntaxError, RuntimeError) as error:
        print(f"BLOCKED: {type(error).__name__}: {error}", file=sys.stderr)
        if args.command in {"checkpoint", "report"}:
            print(
                "No inference was dispatched. Saved artifacts failed validation and were not reported as complete.",
                file=sys.stderr,
            )
        else:
            print("The command stopped; inspect the durable inference ledger before any paid retry.", file=sys.stderr)
        return BLOCKED


def _attachments(args: argparse.Namespace) -> dict[str, Path]:
    required = {
        "tokenizer_adapter": args.tokenizer_adapter,
        "authored_manifest": args.authored_manifest,
    }
    if not all(required.values()):
        raise ValueError("the exact tokenizer and independent A4 manifests must be owner-signed")
    if args.command in {"launch", "resume"}:
        required["a5_boundary_proof"] = args.a5_boundary_proof
        required["a5_launcher"] = args.a5_launcher
        if not all(required.values()):
            raise ValueError("launch needs signed external A5 launcher/proof bytes")
    return {name: path.resolve(strict=True) for name, path in required.items()}


def _load_counter(args: argparse.Namespace) -> dict[str, Any]:
    path = args.tokenizer_adapter
    if path is None or path.resolve(strict=True).is_relative_to(REPOSITORY):
        raise ValueError("a validated tokenizer adapter outside the public repository is required")
    spec = importlib.util.spec_from_file_location("jdsl_external_token_counter", path)
    if spec is None or spec.loader is None:
        raise ValueError("tokenizer adapter cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    counters = module.build_counters()
    if (
        not isinstance(counters, dict)
        or set(counters) != set(ROLES)
        or not all(callable(value) for value in counters.values())
    ):
        raise ValueError("tokenizer adapter must supply frontier/small/teacher callables")
    return counters


def _external_root(args: argparse.Namespace) -> Path:
    root = args.authored_root or args.private_root
    if root is None:
        raise ValueError("external independently authored assets require --authored-root outside the public repository")
    return private_root(root, REPOSITORY)


def _guarded(document: dict[str, Any], cases: list[dict[str, Any]], args: argparse.Namespace):
    # Estimated construction is authorized separately and must not depend on the
    # already frozen supply that it is intended to produce.
    config = prepare_pilot(document, cases, args.pricebook, attachments=_attachments(args))
    estimate = estimated_ceiling(document, cases, args.pricebook)
    if not estimate["within_hard_limit_including_retry_reservations"] or not estimate["within_logical_call_cap"]:
        raise ValueError("conservative call/spend reservations exceed the approved grid")
    if config.max_transport_attempts < estimate["max_transport_attempts"]:
        raise ValueError("transport cap is below the signed five-attempt reserve")
    prices, _ = pricebook(args.pricebook, model_ids=[getattr(config, role).model_id for role in ROLES])
    checkpoint = args.output / "inference_ledger.jsonl"
    models = registry_for(config, prices, counters=_load_counter(args), checkpoint=checkpoint)
    guard = LiveBudgetGuard(config, models, checkpoint=checkpoint)
    guard.validate(dispatch=False)
    return config, guard.registry(), guard, prices


def _missing_execution_rows(candidates, cases, config, output):
    from jdsl_harness.eval.comparison import PRIMARY_ARMS

    keys = {
        (item.family.family_id, case.case_id, arm, repeat)
        for item in candidates
        for case in item.family.cases
        for arm in PRIMARY_ARMS
        for repeat in range(config.repeats)
    }
    path = Path(output) / "runs.jsonl"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line:
                row = json.loads(line)
                keys.discard((row.get("family"), row.get("case_id"), row.get("arm"), row.get("repeat")))
    return keys


def _admit_remaining_budget(guard, missing, prices):
    """Admit only a remaining grid whose five-attempt reserve fits actual headroom."""
    from collections import Counter
    from decimal import Decimal

    from jdsl_harness.eval.live import _decimal_cost

    guard.validate(dispatch=False)
    counts = Counter()
    reservations = Counter()
    for _family, _case, arm, _repeat in missing:
        roles = ("frontier",) if arm == "A0" else ("small",)
        for role in roles:
            counts[role] += guard.config.step_limit
            spec = getattr(guard.config, role)
            reservations[role] += guard.config.step_limit * _decimal_cost(spec, prices[spec.model_id])
    if guard.calls() + sum(counts.values()) > guard.config.max_provider_calls:
        raise RuntimeError("approved logical-call cap cannot cover the remaining grid")
    if guard.attempts() + 5 * sum(counts.values()) > guard.config.max_transport_attempts:
        raise RuntimeError("approved transport cap cannot cover every remaining retry")
    reserved = sum(reservations.values(), Decimal(0)) * 5
    if Decimal(str(guard.spend())) + reserved > Decimal(str(guard.config.max_spend_usd)):
        raise RuntimeError("approved USD cap cannot cover the remaining five-attempt reserve")
    return {
        "missing_rows": len(missing),
        "remaining_logical_call_ceiling": sum(counts.values()),
        "remaining_five_attempt_usd_reserve": format(reserved, "f"),
    }


def construct(args: argparse.Namespace) -> int:
    document, cases = _check_blockers(args)
    if not document.get("allow_construction_before_supply_digest"):
        raise ValueError(
            "construct requires explicit allow_construction_before_supply_digest and its exact approval nonce"
        )
    config, models, guard, prices = _guarded(document, cases, args)
    if args.authored_manifest is None:
        raise ValueError("construct needs independently reviewed A4 package/authorship manifest")
    families = public_families(cases)
    authored_manifest = _read(args.authored_manifest)
    root = _external_root(args)
    if authored_manifest.get("root") != str(root):
        raise ValueError("authorship manifest root must match its separately supplied external root")
    authored, provenance = load_authored(authored_manifest, families, repository=REPOSITORY)
    supply, ledger = genuine_supply(
        families,
        teacher=models.teacher,
        spec=config.teacher,
        authored=authored,
        authored_provenance=provenance,
        directory=args.output,
    )
    frozen = freeze_supply(supply, families, directory=args.output, teacher_spec=config.teacher)
    restored, _ = load_supply(
        frozen, families, repair_rounds=config.repair_rounds, directory=args.output, teacher_spec=config.teacher
    )
    # Never execute construction automatically. The printed digest is a proposed
    # owner-binding field and must be reviewed into a new signed configuration.
    _write(args.output / "construction_ledger.json", ledger)
    _write(
        args.output / "construct_status.json",
        {
            "status": "CONSTRUCTED_NOT_EVALUATED_NOT_APPROVED",
            "supply_digest": frozen["supply_digest"],
            "teacher_calls": len(models.teacher.telemetry.records),
            "estimated_construction_usd": sum(r["estimated_cost_usd"] for r in models.teacher.telemetry.records),
            "a4_reviewed_independent_artifacts": len(authored),
            "a5_executed": False,
            "next": "Review artifacts, bind supply_digest as construction_digest, "
            "and request a new exact approval nonce.",
        },
    )
    print(_read(args.output / "construct_status.json"))
    return 0


def _check_blockers(args: argparse.Namespace) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    document, cases = _inputs(args)
    blockers = admission_blockers(document, args, cases)
    if blockers:
        raise ValueError("admission denied: " + "; ".join(row["code"] for row in blockers))
    args.output.mkdir(parents=True, exist_ok=True)
    return document, cases


def _load_frozen_supply(config: ExperimentConfig, cases: list[dict[str, Any]], output: Path):
    document = _read(output / "construction_supply.json")
    if document.get("supply_digest") != config.construction_digest:
        raise ValueError("frozen construction supply differs from the signed digest")
    families = public_families(cases)
    supply, _ = load_supply(
        document, families, repair_rounds=config.repair_rounds, directory=output, teacher_spec=config.teacher
    )
    return families, supply


def launch(args: argparse.Namespace) -> int:
    document, cases = _check_blockers(args)
    config, models, guard, prices = _guarded(document, cases, args)
    if not document.get("construction_digest") or document.get("allow_construction_before_supply_digest"):
        raise ValueError("execution requires separate reviewed-supply approval, not a construction-only nonce")
    boundary = _verify_a5_boundary(args.a5_boundary_proof, cases)
    from jdsl_harness.eval.external_a5 import load_launcher
    from jdsl_harness.eval.live import sha256

    launcher = load_launcher(args.a5_launcher, repository=REPOSITORY)
    approved_command = launcher.build_launch_command(
        source_sha256="preflight-source-identity-is-family-specific",
        memory_limit_mb=document["memory_limit_mb"],
        time_limit_seconds=document["time_limit_seconds"],
        step_limit=document["step_limit"],
        context_chars=document["context_chars"],
    )
    if approved_command != boundary["reviewed_launch_argv"]:
        raise ValueError("external A5 reviewed argv differs from the approved sandbox configuration")
    if getattr(launcher, "adapter_revision", None) != boundary["adapter_revision"]:
        raise ValueError("external A5 launcher revision differs from the signed isolation proof")
    families, supply = _load_frozen_supply(config, cases, args.output)
    verify_supply_ownership(
        _read(args.output / "construction_supply.json"),
        checkpoint=args.output / "inference_ledger.jsonl",
        prices=prices,
    )
    from dataclasses import replace

    for family, artifact in list(supply.generated.items()):
        boundary_identity = {
            **boundary,
            "source_sha256": artifact.digest,
            "adapter_revision": boundary["adapter_revision"],
            "adapter_sha256": sha256(args.a5_launcher.read_bytes()),
        }
        supply.generated[family] = replace(artifact, external_execution=boundary_identity)
    candidates = prepare_candidates(families, config=config, directory=args.output, supply=supply)
    for candidate in candidates:
        candidate.external_a5_launcher = launcher
    if any(
        item.procedure is None
        or item.authored is None
        or item.generated is None
        or item.frozen is None
        or item.construction_errors
        for item in candidates
    ):
        raise ValueError("the complete six-arm grid requires genuine A2/A4/A5 and successful frozen A8")
    missing = _missing_execution_rows(candidates, cases, config, args.output)
    remaining = _admit_remaining_budget(guard, missing, prices)
    _write(
        args.output / "approval_payload.json",
        approval_payload(document, cases, args.pricebook, attachments=_attachments(args)),
    )
    run = run_comparison(candidates, config=config, directory=args.output, models=models)
    report = finalize_report(run, config)
    _write(
        args.output / "launch_status.json",
        {
            "status": report["status"],
            "rows": len(run.rows),
            "resumed_rows": run.resumed,
            "spent_observed_usd": guard.spend(),
            "hard_cap_usd": config.max_spend_usd,
            "logical_calls": guard.calls(),
            "transport_attempts": guard.attempts(),
            "remaining_grid_preflight": remaining,
            "not_final_not_held_out_not_appworld": True,
        },
    )
    print(_read(args.output / "launch_status.json"))
    return 0


def _verify_a5_boundary(path: Path | None, cases: list[dict[str, Any]]) -> dict[str, Any]:
    if path is None:
        raise ValueError("generic generated A5 requires an external OS sandbox preflight proof")
    proof = _read(path.resolve(strict=True))
    required = {
        "schema": "jdsl.external_a5_boundary.v1",
        "verified": True,
        "network_namespace_test": "passed_without_generated_code",
        "filesystem_isolation": "verified_external",
        "process_isolation": "verified_external",
    }
    if any(proof.get(key) != value for key, value in required.items()):
        raise ValueError("external A5 sandbox proof does not establish its declared isolation boundary")
    if (
        not isinstance(proof.get("proof_digest"), str)
        or not isinstance(proof.get("operator_revision"), str)
        or not isinstance(proof.get("adapter_revision"), str)
        or not proof["adapter_revision"]
    ):
        raise ValueError("external A5 boundary proof needs immutable operator revision and digest")
    from jdsl_harness.eval.live import proof_digest

    case_identity = [
        {
            "family": row["family"],
            "world": row["world"],
            "seed": row["seed"],
            "scenario_group_id": row["scenario_group_id"],
        }
        for row in cases
    ]
    if proof.get("cases") != case_identity:
        raise ValueError("external A5 sandbox proof must cover this exact approved case manifest")
    reviewed_command = proof.get("reviewed_launch_argv")
    if (
        not isinstance(reviewed_command, list)
        or not reviewed_command
        or any(not isinstance(value, str) or not value for value in reviewed_command)
    ):
        raise ValueError("external A5 proof needs its reviewed concrete launcher argv")
    if proof["proof_digest"] != proof_digest(proof):
        raise ValueError("external A5 proof_digest must authenticate its canonical content")
    return {
        "schema": "jdsl.approved_external_a5_execution.v1",
        "cases": case_identity,
        "proof_digest": proof["proof_digest"],
        "operator_revision": proof["operator_revision"],
        "adapter_revision": proof["adapter_revision"],
        "reviewed_launch_argv": reviewed_command,
        "network_namespace_test": proof["network_namespace_test"],
        "filesystem_isolation": proof["filesystem_isolation"],
        "process_isolation": proof["process_isolation"],
    }


def _inspection(args: argparse.Namespace):
    from dataclasses import replace

    from jdsl_harness.eval.comparison import FamilyCandidates
    from jdsl_harness.eval.execution import FrozenExecution, fresh_world

    config = load_config(args.output / "config.resolved.json")
    families = public_families(validate_case_document(_read(args.cases)))
    prices, _ = pricebook(
        args.pricebook,
        expected_version=config.price_version,
        model_ids=[getattr(config, role).model_id for role in ROLES],
    )
    document = _read(args.output / "construction_supply.json")
    if document["supply_digest"] != config.construction_digest:
        raise ValueError("inspection's construction supply differs from the approved config")
    supply, _ = load_supply(
        document, families, repair_rounds=config.repair_rounds, directory=args.output, teacher_spec=config.teacher
    )
    verify_supply_ownership(document, checkpoint=args.output / "inference_ledger.jsonl", prices=prices)
    construction = _read(args.output / "construction.json")
    candidates = []
    for item in construction["families"]:
        family = next(family for family in families if family.family_id == item["family"])
        frozen_rows = {key: ledger for key, ledger in item["construction"].items() if key == "A8"}
        if len(frozen_rows) != 1:
            candidates.append(None)
            continue
        a8 = FrozenExecution(
            key=f"{family.family_id}_a8",
            bytes=_package_bytes(args.output, frozen_rows["A8"]["artifact_digest"]),
            retained=True,
            digest=frozen_rows["A8"]["artifact_digest"],
            evidence_digest=item["evidence_digest"],
            repair_rounds=config.repair_rounds,
        )
        from jdsl_harness.eval.live import sha256

        if sha256(a8.bytes) != a8.digest:
            raise ValueError("saved A8 package bytes do not match their frozen digest")
        candidates.append(
            FamilyCandidates(
                family=family,
                episodes=[],
                evidence_digest=item["evidence_digest"],
                initial_case_hashes={
                    case.case_id: snapshot_hash(fresh_world(case.world, case.seed)) for case in family.cases
                },
                construction=item["construction"],
                construction_errors=item["errors"],
                frozen=a8,
                procedure=supply.procedures[family.family_id],
                authored=supply.authored[family.family_id],
                generated=supply.generated[family.family_id],
            )
        )
    if any(item is None for item in candidates):
        raise ValueError("saved construction is missing exactly one successful A8 artifact per family")
    manifest = _read(args.output / "manifest.json")
    for item in candidates:
        contract = manifest.get("execution_contracts", {}).get(item.family.family_id, {}).get("A5")
        if contract is not None:
            item.generated = replace(
                item.generated,
                external_execution={
                    key: value
                    for key, value in contract.items()
                    if key not in {"source_sha256", "launcher_argv_sha256"}
                },
            )
    return config, candidates, prices, document


def _package_bytes(output: Path, digest: str) -> bytes:
    from jdsl_harness.eval.live import sha256

    for package in (output / "packages").glob("*.jdsl"):
        data = package.read_bytes()
        if sha256(data) == digest:
            return data
    raise ValueError("saved A8 package bytes cannot be authenticated by their construction digest")


def checkpoint(args: argparse.Namespace) -> int:
    config, candidates, prices, document = _inspection(args)
    rows, _ = validate_retained_comparison(
        candidates,
        config=config,
        directory=args.output,
        supply_document=document,
        prices=prices,
        require_complete=False,
    )
    restored = restore_records(args.output / "inference_ledger.jsonl", prices)
    result = {
        "checkpoint": _read(args.output / "checkpoint.json"),
        "ledger": {role: len(records) for role, records in restored.items()},
        "inference_calls": len(ledger_rows(args.output / "inference_ledger.jsonl")),
        "execution_rows": len(rows),
        "complete_grid": len(rows) == sum(len(item.family.cases) for item in candidates) * 6 * config.repeats,
        "no_provider_work_performed": True,
        "no_executable_external_adapter_loaded": True,
    }
    print(json.dumps(result, indent=2))
    return 0


def report(args: argparse.Namespace) -> int:
    from jdsl_harness.eval.reporting import build_report

    config, candidates, prices, document = _inspection(args)
    rows, construction = validate_retained_comparison(
        candidates, config=config, directory=args.output, supply_document=document, prices=prices, require_complete=True
    )
    summary, markdown = build_report(
        rows, config=config, construction=construction, samples=config.bootstrap_samples, seed=config.bootstrap_seed
    )
    saved_summary = args.output / "summary.json"
    saved_markdown = args.output / "report.md"
    if (
        not saved_summary.exists()
        or not saved_markdown.exists()
        or json.loads(saved_summary.read_text(encoding="utf-8")) != summary
        or saved_markdown.read_text(encoding="utf-8") != markdown
    ):
        raise ValueError("saved report is absent, stale, or differs from the validated immutable rows")
    result = {
        "status": config.evidence_scope,
        "rows": len(rows),
        "scope": config.evidence_scope,
        "scientific_claims": "exploratory_public_development_only",
        "not_appworld_not_private_final_not_release_evidence": True,
        "no_provider_work_performed": True,
        "read_only_artifacts_unchanged": True,
        "raw_rows_sha256": summary["raw_rows_sha256"],
        "summary_sha256": hashlib.sha256(saved_summary.read_bytes()).hexdigest(),
    }
    print(json.dumps(result, indent=2))
    return 0


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    temporary.replace(path)


def _command(command: str, args: argparse.Namespace) -> str:
    import shlex

    # The evaluation owner supplies the entry script.
    argv = [
        sys.executable, "-B", sys.argv[0], command,
        "--config", str(args.config), "--cases", str(args.cases),
        "--pricebook", str(args.pricebook), "--output", str(args.output),
    ]
    for name, flag in (
        ("private_root", "--private-root"),
        ("tokenizer_adapter", "--tokenizer-adapter"),
        ("authored_manifest", "--authored-manifest"),
        ("authored_root", "--authored-root"),
        ("a5_boundary_proof", "--a5-boundary-proof"),
        ("a5_launcher", "--a5-launcher"),
    ):
        value = getattr(args, name, None)
        if value:
            argv.extend((flag, str(value)))
    return "PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 " + shlex.join(argv)


__all__ = [
    "BLOCKED",
    "admission_blockers",
    "checkpoint",
    "construct",
    "launch",
    "main",
    "planning",
    "readiness_audit",
    "report",
]
