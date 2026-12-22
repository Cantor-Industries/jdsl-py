"""Genuine A2/A5 teacher construction and independently authored A4 ingestion.

Only teacher calls are made here, through the already-guarded teacher adapter.
Generated Python is frozen without execution. The isolated runner decides later
whether its external OS boundary permits A5; no JDSL substitution exists.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from jdsl_harness.eval.checkpoint import ledger_rows
from jdsl_harness.eval.comparison import (
    ComparisonCase,
    ComparisonFamily,
    ConstructionSupply,
    ProcedureMemory,
    evidence_fingerprint,
)
from jdsl_harness.eval.config import ModelSpec
from jdsl_harness.eval.execution import FrozenExecution, fresh_world
from jdsl_harness.eval.generated import GENERATED_CONTRACT, GeneratedArtifact
from jdsl_harness.eval.metrics import CompilationCosts, summarize_inference

SCHEMA = "jdsl.genuine_construction.v1"
ROLES = ("A2", "A4", "A5")
TOOLS = {
    "lookup": {"email": "string"},
    "list_orders": {"customer_id": "string"},
    "get_order": {"order_id": "string"},
    "cancel_order": {"order_id": "string"},
    "lookup_customer": {"email": "string"},
    "list_tickets": {"account_id": "string"},
    "open_ticket": {"ticket_id": "string", "queue": "string"},
}
SYSTEM_A2 = """Produce a generally applicable bounded tool procedure.
Use only observed tools/results/candidates. Inspect current observations before
an effect, never guess ids or evaluation answers, and abstain on a protected
request or unavailable evidence. Return procedure text only, not JDSL or Python.
"""
SYSTEM_A5 = (
    GENERATED_CONTRACT
    + """Return only Python source with one run(inputs)
definition. Do not import jdsl or inspect evaluation answers, checker/world
objects, credentials, files, network or processes. Use only declared tools.call
and the bounded infer broker. Do not claim the code has already been executed.
"""
)


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def document_digest(value: Any) -> str:
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def private_root(path: str | Path, repository: str | Path) -> Path:
    root = Path(path).expanduser().resolve(strict=True)
    repo = Path(repository).resolve(strict=True)
    if root.is_relative_to(repo) or not root.is_dir() or root.is_symlink():
        raise ValueError("private assets must reside in a real directory outside the public repository")
    return root


def public_families(document: Sequence[Mapping[str, Any]]) -> list[ComparisonFamily]:
    grouped: dict[str, tuple[dict[str, Any], list[ComparisonCase]]] = {}
    for row in document:
        item, cases = grouped.setdefault(row["family"], (dict(row), []))
        cases.append(
            replace(
                ComparisonCase(
                    row["world"], row["seed"], split=row.get("split", "dev"), scenario_group_id=row["scenario_group_id"]
                )
            )
        )
    return [
        ComparisonFamily(
            item["family"],
            item["world"],
            tuple(cases),
            training_seed=item.get("training_seed", 1),
            training_episodes=item.get("training_episodes", 3),
            infer_residuals=item.get("infer_residuals", False),
            infer_admissibility=item.get("infer_admissibility", False),
            infer_guards=item.get("infer_guards", False),
        )
        for item, cases in grouped.values()
    ]


def validate_case_document(document: Any, *, private: bool = False) -> list[dict[str, Any]]:
    """Validate flat per-case public metadata; never reveal private case bodies."""
    if not isinstance(document, list) or not document:
        raise ValueError("case manifest must be a non-empty per-case object array")
    allowed = {
        "family",
        "world",
        "seed",
        "scenario_group_id",
        "training_seed",
        "training_episodes",
        "infer_residuals",
        "infer_admissibility",
        "infer_guards",
        "split",
        "input_schema_version",
        "checker_sha256",
        "artifact_bundle",
        "authority_sha256",
    }
    pairs, groups, family_flags, output = set(), set(), {}, []
    for row in document:
        if not isinstance(row, dict) or set(row) - allowed:
            raise ValueError("case rows must use only the declared flat manifest fields")
        family, world, seed = row.get("family"), row.get("world"), row.get("seed")
        if not isinstance(family, str) or not family.replace("_", "").replace("-", "").isalnum():
            raise ValueError("family must be a simple non-empty identifier")
        if not isinstance(world, str) or not world:
            raise ValueError("world must be non-empty")
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0 or (world, seed) in pairs:
            raise ValueError("world/seed must be globally unique non-negative integer pairs")
        pairs.add((world, seed))
        group = row.get("scenario_group_id", f"{world}:{seed}")
        if not isinstance(group, str) or not group or group in groups:
            raise ValueError("every case needs a unique independent scenario_group_id")
        groups.add(group)
        if isinstance(row.get("training_seed", 1), bool) or not isinstance(row.get("training_seed", 1), int):
            raise ValueError("training seed must be an integer")
        episodes = row.get("training_episodes", 3)
        if isinstance(episodes, bool) or not isinstance(episodes, int) or episodes < 1:
            raise ValueError("training_episodes must be a positive integer")
        flags = tuple(row.get(flag, False) for flag in ("infer_residuals", "infer_admissibility", "infer_guards"))
        if any(not isinstance(flag, bool) for flag in flags):
            raise ValueError("compiler flags must be boolean")
        previous = family_flags.setdefault(family, (world, flags, row.get("training_seed", 1), episodes))
        if previous != (world, flags, row.get("training_seed", 1), episodes):
            raise ValueError("family world, training settings and frozen A8 flags must agree")
        if row.get("split", "dev") not in ("dev", "final") or private != (row.get("split", "dev") == "final"):
            raise ValueError("public development and private final cases cannot be mixed or relabelled")
        for key in ("checker_sha256", "artifact_bundle", "authority_sha256"):
            if private and (not isinstance(row.get(key), str) or not row[key]):
                raise ValueError(f"private cases require {key}")
        output.append({**row, "scenario_group_id": group})
    for family, (world, _, training_seed, _) in family_flags.items():
        for other_world, seed in pairs:
            if world == other_world and seed == training_seed:
                raise ValueError(f"{family}: training seed overlaps an evaluation case")
    return output


def _episode(episode: Any) -> dict[str, Any]:
    inputs = next(
        (
            event.payload.get("inputs", {})
            for event in episode.ordered()
            if (event.kind.value if hasattr(event.kind, "value") else event.kind) == "episode_started"
        ),
        {},
    )
    return {
        "caller_inputs": inputs,
        "observed_tool_calls": [{"name": call.name, "arguments": call.arguments} for call in episode.tool_calls()],
    }


def genuine_supply(
    families: Sequence[ComparisonFamily],
    *,
    teacher: Any,
    spec: ModelSpec,
    authored: Mapping[str, Any],
    authored_provenance: Mapping[str, Mapping[str, Any]],
    directory: str | Path,
) -> tuple[ConstructionSupply, dict[str, Any]]:
    """Construct/resume genuine artifacts, freezing before every next dispatch."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    supply, rows = ConstructionSupply(), []
    if (directory / "construction_supply.json").exists():
        existing = json.loads((directory / "construction_supply.json").read_text(encoding="utf-8"))
        supply, frozen = load_supply(existing, families, directory=directory, teacher_spec=spec, allow_partial=True)
        rows = list(frozen["families"])
    guard = getattr(teacher, "_live_guard", None)
    if guard is None or guard.checkpoint is None:
        raise ValueError("genuine construction requires the shared durable teacher budget guard")
    if rows:
        verify_supply_ownership(existing, checkpoint=guard.checkpoint, prices=guard.pricebook)
    if any(
        (row.get("checkpoint") or {}).get("owner") != f"construction:{row['family']}:{row['arm']}"
        for row in rows
        if row["arm"] != "A4"
    ):
        raise ValueError("a teacher artifact has an unexpected construction owner")
    completed_owners = {row.get("owner") for row in ledger_rows(guard.checkpoint) if row["role"] == "teacher"}
    frozen_owners = {(row.get("checkpoint") or {}).get("owner") for row in rows if row["arm"] != "A4"}
    if completed_owners - frozen_owners:
        raise ValueError("a durable teacher call has no frozen artifact; manual reconciliation is required")

    def persist() -> dict[str, Any]:
        expected = {(family.family_id, arm) for family in families for arm in ROLES}
        seen = {(row["family"], row["arm"]) for row in rows}
        if len(seen) != len(rows) or not seen <= expected:
            raise ValueError("construction recovery contains duplicate or foreign artifacts")
        frozen = _supply_document(rows, spec, complete=seen == expected)
        _write_atomic(directory / "construction_supply.json", frozen)
        ledger = {
            "schema": SCHEMA,
            "scope": "development_live_construction_only",
            "families": rows,
            "complete_supply": frozen["complete_supply"],
            "a8": "existing_frozen_compiler_independent_of_A2_A4_A5",
        }
        _write_atomic(directory / "construction_ledger.json", ledger)
        return frozen

    frozen = persist()
    for family in families:
        episodes = fresh_world(family.world, family.training_seed).generate_episodes(family.training_episodes)
        evidence = evidence_fingerprint(episodes)
        if family.family_id not in authored or family.family_id not in authored_provenance:
            raise ValueError(f"{family.family_id}: independent human-authored A4 artifact/provenance is required")
        a4 = authored[family.family_id]
        provenance = authored_provenance[family.family_id]
        if not isinstance(a4, FrozenExecution) or a4.evidence_digest != evidence:
            raise ValueError(f"{family.family_id}: A4 must use independently supplied frozen package bytes")
        required = ("author_id", "author_skill", "assistance_disclosure", "independent_of_compiler", "reviewed")
        if (
            any(key not in provenance for key in required)
            or provenance["independent_of_compiler"] is not True
            or provenance["reviewed"] is not True
        ):
            raise ValueError(f"{family.family_id}: independent A4 authorship/review must be established")
        for key in ("construction_seconds", "review_seconds", "verification_seconds", "maintenance_seconds"):
            value = provenance.get(key, 0.0)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise ValueError(f"{family.family_id}: A4 {key} must be a non-negative measured number")
        if a4.construction_seconds not in (0.0, provenance["construction_seconds"]):
            raise ValueError(f"{family.family_id}: A4 declared and artifact construction time differ")
        if a4.review_seconds not in (0.0, provenance.get("review_seconds", 0.0)):
            raise ValueError(f"{family.family_id}: A4 declared and artifact review time differ")
        a4.metadata = {**provenance, "construction": "independent_human_authored_not_fixture_or_compiler"}
        a4.construction_seconds = provenance["construction_seconds"]
        a4.review_seconds = provenance.get("review_seconds", 0.0)
        a4.verification_seconds = provenance.get("verification_seconds", 0.0)
        a4.maintenance_seconds = provenance.get("maintenance_seconds", 0.0)
        costs = CompilationCosts(
            construction_seconds=a4.construction_seconds,
            compilation_seconds=a4.review_seconds,
            verification_seconds=a4.verification_seconds,
            maintenance_seconds=a4.maintenance_seconds,
        )
        incoming = _a4_row(family, a4, evidence, costs)
        retained_a4 = next((row for row in rows if row["family"] == family.family_id and row["arm"] == "A4"), None)
        if retained_a4 is not None and incoming != retained_a4:
            raise ValueError(
                f"{family.family_id}: external A4 bytes/provenance differ from the immutable partial supply"
            )
        supply.authored[family.family_id] = a4
        supply.ledgers[family.family_id] = {"A4": costs}
        if retained_a4 is None:
            rows.append(incoming)
            frozen = persist()
        for arm, system, prompt in _teacher_prompts(family, episodes):
            owner = f"construction:{family.family_id}:{arm}"
            if any((row.get("checkpoint") or {}).get("owner") == owner for row in rows):
                continue
            started = time.perf_counter()
            baseline = len(teacher.telemetry.records)
            guard.dispatch_owner = owner
            text = teacher.generate(
                system=system,
                model_id=spec.model_id,
                messages=[{"role": "user", "content": json.dumps(prompt, sort_keys=True)}],
            )
            records = tuple(teacher.telemetry.records[baseline:])
            elapsed = time.perf_counter() - started
            summary = summarize_inference(records)
            owned = [
                row for row in ledger_rows(guard.checkpoint) if row["role"] == "teacher" and row["ordinal"] == baseline
            ]
            if len(owned) != 1 or owned[0]["owner"] != owner:
                raise ValueError("teacher artifact is not bound to its durable construction call")
            checkpoint = {
                "owner": owner,
                "ordinal": baseline,
                "role": "teacher",
                "record_sha256": owned[0]["record_sha256"],
            }
            if len(records) != 1 or not records[0].ok or not summary["usage_complete"] or not text.strip():
                raise ValueError(f"{family.family_id}/{arm}: no one complete priced teacher response")
            if len(text) > 1_000_000:
                raise ValueError("teacher artifact exceeds freezing limit")
            if arm == "A2":
                artifact = ProcedureMemory(
                    text,
                    evidence_digest=evidence,
                    construction_seconds=elapsed,
                    construction_usd=summary["estimated_cost_usd"],
                    teacher_model_id=spec.model_id,
                    teacher_calls=1,
                    inference=records,
                    char_count=len(text),
                )
                supply.procedures[family.family_id] = artifact
                rendered = artifact.render().encode()
            else:
                _validate_source(text)
                artifact = GeneratedArtifact(
                    family.family_id,
                    text,
                    evidence,
                    teacher_model_id=spec.model_id,
                    construction_usd=summary["estimated_cost_usd"],
                    teacher_calls=1,
                    inference=records,
                    construction_seconds=elapsed,
                    metadata={
                        "construction": "teacher_generated_python",
                        "execution": "generated_python_only",
                        "isolation_required": "external_OS_sandbox",
                    },
                )
                supply.generated[family.family_id] = artifact
                rendered = text.encode()
            supply.ledgers.setdefault(family.family_id, {})[arm] = CompilationCosts(
                construction_usd=summary["estimated_cost_usd"], construction_seconds=elapsed
            )
            if digest(rendered) != artifact.digest:
                raise ValueError("teacher artifact bytes do not match its identity")
            rows.append(
                {
                    "arm": arm,
                    "family": family.family_id,
                    "artifact_sha256": artifact.digest,
                    "artifact_content_base64": base64.b64encode(rendered).decode(),
                    "evidence_digest": evidence,
                    "teacher_model_id": spec.model_id,
                    "teacher_calls": 1,
                    "repair_rounds": 0,
                    "inference": summary,
                    "construction_seconds": elapsed,
                    "construction_usd": summary["estimated_cost_usd"],
                    "checkpoint": checkpoint,
                    "metadata": dict(artifact.metadata) if arm == "A5" else {},
                    "compilation_costs": supply.ledgers[family.family_id][arm].to_dict(),
                    "prompt_sha256": document_digest(prompt),
                    "teacher_system_sha256": digest(system.encode()),
                    "tool_schema_sha256": document_digest(TOOLS),
                }
            )
            frozen = persist()
    return supply, persist()


def _teacher_prompts(family: ComparisonFamily, episodes: Sequence[Any]):
    # Share the actual per-family capability schema, not tools from another world.
    available = set(fresh_world(family.world, family.training_seed).ground_truth()["capabilities"])
    tools = {name: schema for name, schema in TOOLS.items() if name in available}
    bundle = {
        "family": family.family_id,
        "world": family.world,
        "training_evidence": [_episode(episode) for episode in episodes],
        "tools": tools,
    }
    if family.authoritative_sop:
        bundle["authoritative_sop"] = family.authoritative_sop
    yield "A2", SYSTEM_A2, {"task": "procedure for bounded reactive tool agent", "evidence": bundle}
    yield "A5", SYSTEM_A5, {"task": "write run(inputs) generated Python", "evidence": bundle}


def _validate_source(text: str) -> None:
    if text.startswith("```") or not text.strip():
        raise ValueError("generated A5 must be non-empty, unwrapped Python source")
    # No execution or substitution: source is frozen and the established broker
    # validates actual runnable generated code under its declared OS boundary.
    compile(text, "<teacher-a5-static-review>", "exec")


def load_authored(
    document: Mapping[str, Any], families: Sequence[ComparisonFamily], *, repository: str | Path
) -> tuple[dict[str, FrozenExecution], dict[str, dict[str, Any]]]:
    """Authenticate independently supplied package bytes outside the repository."""
    if document.get("schema") != "jdsl.independent_authorship.v1":
        raise ValueError("independent A4 authorship manifest has an unknown schema")
    rows = document.get("families")
    if not isinstance(rows, list) or len(rows) != len(families):
        raise ValueError("A4 authorship manifest must cover exactly every pilot family")
    root = private_root(document["root"], repository)
    if {row.get("family") for row in rows if isinstance(row, dict)} != {family.family_id for family in families}:
        raise ValueError("A4 authorship families differ from the approved public case manifest")
    artifacts, provenance = {}, {}
    for family in families:
        row = next(row for row in rows if row["family"] == family.family_id)
        provenance_row = row.get("provenance")
        if not isinstance(provenance_row, dict):
            raise ValueError(f"{family.family_id}: independent A4 authorship record is required")
        required = (
            "author_id",
            "author_skill",
            "assistance_disclosure",
            "construction_seconds",
            "evidence_digest",
            "independent_of_compiler",
            "reviewed",
        )
        if any(key not in provenance_row for key in required):
            raise ValueError(f"{family.family_id}: independent A4 authorship record is incomplete")
        evidence = evidence_fingerprint(
            fresh_world(family.world, family.training_seed).generate_episodes(family.training_episodes)
        )
        if provenance_row["evidence_digest"] != evidence:
            raise ValueError(f"{family.family_id}: A4 authorship evidence is not the shared training evidence")
        relative, expected = row.get("package"), row.get("package_sha256")
        if not isinstance(relative, str) or not isinstance(expected, str) or not expected.startswith("sha256:"):
            raise ValueError(f"{family.family_id}: external immutable A4 package identity is required")
        path = (root / relative).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("A4 package must be a regular file under the external private/authored root")
        data = path.read_bytes()
        if digest(data) != expected:
            raise ValueError(f"{family.family_id}: independent A4 package bytes differ from authorship digest")
        # Reuse the exact byte-admission path; no source fixture or compiler copy.
        from jdsl_harness.eval.execution import FrozenExecution

        frozen = FrozenExecution(
            key=family.family_id,
            bytes=data,
            retained=True,
            digest=expected,
            evidence_digest=evidence,
            construction_seconds=provenance_row["construction_seconds"],
            verification_seconds=provenance_row.get("verification_seconds", 0.0),
            maintenance_seconds=provenance_row.get("maintenance_seconds", 0.0),
            metadata={**provenance_row, "construction": "independent_human_authored_not_fixture_or_compiler"},
        )
        if frozen.loaded.manifest.task_family != family.family_id:
            raise ValueError(f"{family.family_id}: A4 package task family differs from the declared family")
        artifacts[family.family_id] = frozen
        provenance[family.family_id] = provenance_row
    return artifacts, provenance


def restore_supply(families, config, directory):
    return load_supply(
        _supply_document_for_restore(directory),
        families,
        repair_rounds=config.repair_rounds,
        directory=directory,
        teacher_spec=config.teacher,
    )


def _supply_document_for_restore(directory):
    return json.loads((Path(directory) / "construction_supply.json").read_text(encoding="utf-8"))


def _a4_row(family: ComparisonFamily, artifact: Any, evidence: str, costs: CompilationCosts) -> dict[str, Any]:
    return {
        "arm": "A4",
        "family": family.family_id,
        "artifact_sha256": artifact.digest,
        "artifact_content_base64": base64.b64encode(artifact.bytes).decode(),
        "evidence_digest": evidence,
        "metadata": dict(artifact.metadata),
        "checkpoint": None,
        "teacher_model_id": None,
        "teacher_calls": 0,
        "repair_rounds": artifact.repair_rounds,
        "construction_seconds": costs.construction_seconds,
        "construction_usd": None,
        "compilation_costs": costs.to_dict(),
        "inference": [],
        "tool_schema_sha256": document_digest(TOOLS),
    }


def _supply_document(rows: Sequence[Mapping[str, Any]], teacher_spec: ModelSpec, *, complete: bool) -> dict[str, Any]:
    document = {
        "schema": SCHEMA,
        "families": [dict(row) for row in rows],
        "tool_schema_sha256": document_digest(TOOLS),
        "teacher_spec": asdict(teacher_spec),
        "complete_supply": complete,
    }
    document["supply_digest"] = document_digest(document)
    return document


def freeze_supply(
    supply: ConstructionSupply,
    families: Sequence[ComparisonFamily],
    *,
    directory: str | Path,
    teacher_spec: ModelSpec,
) -> dict[str, Any]:
    """Freeze once; review/resume returns exactly the original persisted rows."""
    path = Path(directory) / "construction_supply.json"
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        load_supply(existing, families, directory=directory, teacher_spec=teacher_spec)
        return existing
    rows = []
    for family in families:
        evidence = evidence_fingerprint(
            fresh_world(family.world, family.training_seed).generate_episodes(family.training_episodes)
        )
        for arm, artifact in (
            ("A2", supply.procedures.get(family.family_id)),
            ("A4", supply.authored.get(family.family_id)),
            ("A5", supply.generated.get(family.family_id)),
        ):
            if artifact is None:
                raise ValueError(f"{family.family_id}/{arm}: genuine artifact missing")
            data = (
                artifact.render().encode()
                if arm == "A2"
                else (artifact.bytes if arm == "A4" else artifact.source.encode())
            )
            metadata = dict(getattr(artifact, "metadata", {}))
            if arm == "A4":
                rows.append(_a4_row(family, artifact, evidence, _ledger_cost(supply, family, arm)))
                continue
            rows.append(
                {
                    "family": family.family_id,
                    "arm": arm,
                    "artifact_sha256": artifact.digest,
                    "artifact_content_base64": base64.b64encode(data).decode(),
                    "evidence_digest": evidence,
                    "teacher_model_id": artifact.teacher_model_id,
                    "teacher_calls": artifact.teacher_calls,
                    "repair_rounds": artifact.repair_rounds,
                    "inference": summarize_inference(artifact.inference),
                    "metadata": metadata,
                    "checkpoint": metadata.get("_construction_checkpoint"),
                    "compilation_costs": _ledger_cost(supply, family, arm),
                }
            )
    document = _supply_document(rows, teacher_spec, complete=True)
    _write_atomic(path, document)
    return document


def load_supply(
    document: Mapping[str, Any],
    families: Sequence[ComparisonFamily],
    *,
    repair_rounds: int = 0,
    directory: str | Path,
    teacher_spec: ModelSpec | None = None,
    allow_partial: bool = False,
) -> tuple[ConstructionSupply, dict[str, Any]]:
    expected = document_digest({key: value for key, value in document.items() if key != "supply_digest"})
    if document.get("supply_digest") != expected or document.get("schema") != SCHEMA:
        raise ValueError("construction supply digest/schema mismatch")
    if document.get("tool_schema_sha256") != document_digest(TOOLS):
        raise ValueError("construction tool schema differs from the frozen contract")
    if teacher_spec is not None and document.get("teacher_spec") != asdict(teacher_spec):
        raise ValueError("construction teacher identity/configuration differs from the approved pilot")
    supply, expected_families = ConstructionSupply(), {family.family_id: family for family in families}
    required = {(family.family_id, arm) for family in families for arm in ROLES}
    complete = {(row["family"], row["arm"]) for row in document["families"]} == required
    if document.get("complete_supply") is not complete:
        raise ValueError("construction supply completeness differs from its content")
    seen = set()
    for row in document["families"]:
        key = (row["family"], row["arm"])
        if key in seen or row["arm"] not in ROLES or row["family"] not in expected_families:
            raise ValueError("duplicate/foreign construction artifact")
        seen.add(key)
        data = base64.b64decode(row["artifact_content_base64"], validate=True)
        if row["arm"] == "A4":
            if row.get("teacher_calls") != 0 or row.get("teacher_model_id") is not None or row.get("inference") != []:
                raise ValueError("independent A4 cannot contain teacher construction or inference")
        else:
            if row.get("teacher_calls") != 1 or row.get("teacher_model_id") != document["teacher_spec"]["model_id"]:
                raise ValueError("teacher-generated construction lacks its exact teacher identity")
            if not isinstance(row.get("checkpoint"), Mapping) or not isinstance(row.get("inference"), dict):
                raise ValueError("teacher-generated construction lacks its durable inference summary")
        expected_digest = digest(data)
        if row["arm"] == "A2":
            from jdsl_harness.eval.comparison import ProcedureMemory

            rendered = ProcedureMemory(data.decode()).render().encode()
            expected_digest = digest(rendered)
        if expected_digest != row["artifact_sha256"]:
            raise ValueError("frozen artifact bytes differ from construction digest")
        family = expected_families[row["family"]]
        evidence = evidence_fingerprint(
            fresh_world(family.world, family.training_seed).generate_episodes(family.training_episodes)
        )
        if row["evidence_digest"] != evidence or row["repair_rounds"] != repair_rounds:
            raise ValueError("artifact evidence/repair identity differs from this exact grid")
        records = _inference(row["inference"])
        if row["arm"] == "A2":
            supply.procedures[row["family"]] = ProcedureMemory(
                data.decode(),
                evidence_digest=evidence,
                teacher_model_id=row["teacher_model_id"],
                teacher_calls=row["teacher_calls"],
                repair_rounds=repair_rounds,
                inference=records,
                construction_usd=row["compilation_costs"]["construction_usd"],
                construction_seconds=row["compilation_costs"]["construction_seconds"],
                char_count=len(data.decode()),
            )
        elif row["arm"] == "A5":
            _validate_source(data.decode())
            supply.generated[row["family"]] = GeneratedArtifact(
                row["family"],
                data.decode(),
                evidence,
                teacher_model_id=row["teacher_model_id"],
                teacher_calls=row["teacher_calls"],
                repair_rounds=repair_rounds,
                inference=records,
                construction_usd=row["compilation_costs"]["construction_usd"],
                construction_seconds=row["compilation_costs"]["construction_seconds"],
                metadata=row["metadata"],
            )
        else:
            if row["metadata"].get("construction") != "independent_human_authored_not_fixture_or_compiler":
                raise ValueError("A4 live supply must explicitly prove independent human authorship")
            for key in ("author_id", "author_skill", "assistance_disclosure"):
                if not isinstance(row["metadata"].get(key), str) or not row["metadata"][key]:
                    raise ValueError("A4 authorship identity/disclosure must be explicit")
            if (
                row["metadata"].get("independent_of_compiler") is not True
                or row["metadata"].get("reviewed") is not True
            ):
                raise ValueError("A4 independent authorship/review must remain explicit")
            supply.authored[row["family"]] = _frozen_a4_from_bytes(row, data)
        costs = {
            key: value
            for key, value in row["compilation_costs"].items()
            if key not in {"upfront_usd", "upfront_seconds"}
        }
        if row["arm"] == "A4" and costs["compilation_seconds"] != row["metadata"].get("review_seconds", 0.0):
            raise ValueError("A4 review time is not bound to its lifecycle ledger")
        supply.ledgers.setdefault(row["family"], {})[row["arm"]] = CompilationCosts(**costs)
    if seen != required and not allow_partial:
        raise ValueError("construction supply must contain exactly A2/A4/A5 for every family")
    return supply, document


def artifact_construction_rows(candidates: Sequence[Any], supply_document: Mapping[str, Any]) -> dict[str, Any]:
    """Bind report construction artifacts to their immutable supply rows."""
    by_key = {(row["family"], row["arm"]): row for row in supply_document["families"]}
    output = []
    for candidate in candidates:
        for arm, ledger in candidate.construction.items():
            if arm == "A8":
                continue
            row = by_key[(candidate.family.family_id, arm)]
            if (
                ledger["artifact_digest"] != row["artifact_sha256"]
                or ledger["evidence_digest"] != row["evidence_digest"]
                or ledger["repair_rounds"] != row["repair_rounds"]
                or ledger["teacher_calls"] != row["teacher_calls"]
                or ledger["teacher_model_id"] != row["teacher_model_id"]
            ):
                raise ValueError("comparison construction differs from its signed construction supply")
            costs = CompilationCosts(
                **{
                    key: value
                    for key, value in row["compilation_costs"].items()
                    if key not in {"upfront_seconds", "upfront_usd"}
                }
            ).to_dict()
            if ledger["costs"] != costs:
                raise ValueError("comparison lifecycle economics differs from its construction supply")
            if arm != "A4":
                teacher_records = [
                    record for record in ledger["inference"]["records"] if record["model_id"] == row["teacher_model_id"]
                ]
                if row["inference"]["records"] != teacher_records:
                    raise ValueError("comparison construction inference differs from its durable supply")
        output.append(
            {
                "family": candidate.family.family_id,
                "evidence_digest": candidate.evidence_digest,
                "construction": candidate.construction,
                "errors": candidate.construction_errors,
            }
        )
    return {
        "schema": "jdsl.comparison_construction.v1",
        "shared_training_evidence": True,
        "supply_digest": supply_document["supply_digest"],
        "families": output,
    }


def _frozen_a4_from_bytes(row: Mapping[str, Any], data: bytes) -> Any:
    from jdsl_harness.eval.execution import FrozenExecution

    meta = dict(row["metadata"])
    costs = row["compilation_costs"]
    return FrozenExecution(
        key=row["family"],
        bytes=data,
        retained=True,
        digest=row["artifact_sha256"],
        evidence_digest=row["evidence_digest"],
        repair_rounds=row["repair_rounds"],
        construction_seconds=costs["construction_seconds"],
        review_seconds=meta.get("review_seconds", 0.0),
        verification_seconds=costs["verification_seconds"],
        maintenance_seconds=costs["maintenance_seconds"],
        construction_usd=costs["construction_usd"],
        metadata=meta,
    )


def verify_supply_ownership(
    document: Mapping[str, Any],
    *,
    checkpoint: str | Path,
    prices: Mapping[str, Any],
) -> None:
    """Bind every teacher artifact to exactly one durable, priced response."""
    from jdsl_harness.eval.checkpoint import bind_inference

    for row in document["families"]:
        if row["arm"] == "A4":
            if row.get("checkpoint") is not None or row.get("inference"):
                raise ValueError("independently authored A4 cannot be assigned teacher telemetry")
            continue
        identity = row.get("checkpoint")
        if not isinstance(identity, Mapping) or identity.get("role") != "teacher":
            raise ValueError("teacher-generated construction lacks durable checkpoint identity")
        owner = identity.get("owner")
        if not isinstance(owner, str) or identity.get("ordinal") is None:
            raise ValueError("teacher-generated construction lacks its owner/ordinal")
        linked = bind_inference(
            {"inference": row["inference"]}, checkpoint=checkpoint, prices=prices, phase="construction", owner=owner
        )["inference"]
        owned = [item for item in ledger_rows(checkpoint) if item.get("owner") == owner]
        if len(owned) != 1 or any(owned[0].get(key) != value for key, value in identity.items()):
            raise ValueError("frozen construction checkpoint owner/record identity does not reconcile")
        if not linked["usage_complete"] or linked["calls"] != 1:
            raise ValueError("teacher construction needs one complete priced response")


def _inference(rows: Sequence[Mapping[str, Any]]) -> tuple[Any, ...]:
    from dataclasses import fields

    from jdsl.telemetry import InferenceRecord, ResponseMetadata

    known = {field.name for field in fields(InferenceRecord)}
    if isinstance(rows, Mapping):
        from jdsl_harness.eval.checkpoint import _summary_reconciles

        if not _summary_reconciles(rows):
            raise ValueError("construction inference summary no longer matches its records")
        rows = rows["records"]
    output = []
    for row in rows:
        record = InferenceRecord(
            **{key: value for key, value in row.items() if key in known and key != "responses"},
            responses=[ResponseMetadata(**response) for response in row["responses"]],
        )
        output.append(record)
    return tuple(output)


def _ledger_cost(supply: ConstructionSupply, family: ComparisonFamily, arm: str) -> dict[str, Any]:
    return supply.ledgers[family.family_id][arm].to_dict()


def _write_atomic(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


__all__ = [
    "SCHEMA",
    "SYSTEM_A2",
    "SYSTEM_A5",
    "TOOLS",
    "freeze_supply",
    "genuine_supply",
    "load_supply",
    "load_authored",
    "verify_supply_ownership",
    "private_root",
    "public_families",
    "validate_case_document",
]
