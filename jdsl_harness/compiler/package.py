"""Assemble a portable BehaviorPackage from compiled + verified behavior
 and the end-to-end compile pipeline.

`compile_behavior` is the whole spine: normalize → consolidate → staticize →
verify → package. It is deterministic given the traces and the (optional) compiler
model; the model only proposes wording/signatures, never the structure or the
evidence counts.
"""

from __future__ import annotations

from typing import Any

from jdsl.package.export import BehaviorPackage
from jdsl.package.manifest import Manifest, ToolContract, ToolEffects
from jdsl.trace.replay import Episode
from jdsl_harness.compiler.consolidate import Candidate, consolidate
from jdsl_harness.compiler.guard_contrast import (
    GuardCandidate,
    extract_guard_candidates,
    gate_guard_candidates,
)
from jdsl_harness.compiler.model import CompilerModel
from jdsl_harness.compiler.normalize import NormEpisode, normalize_all
from jdsl_harness.compiler.residual_infer import (
    REQUEST_INPUT,
    ResidualFlag,
    detect_residual_candidates,
)
from jdsl_harness.compiler.staticize import CompiledBehavior, staticize
from jdsl_harness.compiler.transform_hypotheses import (
    evaluate_hypotheses,
    fixture_leaks_answer,
    observations_from_residuals,
    summarise,
)
from jdsl_harness.compiler.verify import (
    VerificationReport,
    promote_replay_verified,
    split_episodes,
    verify,
)


def compile_behavior(episodes: list[Episode], *, name: str = "behavior",
                     task_family: str = "", canonical: dict[str, str] | None = None,
                     contracts: dict[tuple, list[str]] | None = None,
                     effects: dict[str, ToolEffects] | None = None,
                     model: CompilerModel | None = None, compiler_model_id: str | None = None,
                     capture_fidelity: str = "F3", version: str = "0.1.0",
                     held_out_fraction: float | None = None,
                     infer_residuals: bool = False,
                     infer_admissibility: bool = False,
                     infer_guards: bool = False,
                     dev_world: Any = None,
                     authoritative_policy: dict[str, Any] | None = None) -> CompileResult:
    """Run the whole compiler pipeline over canonical trace episodes.

    P33: with `held_out_fraction` set (e.g. 0.33), episodes are split by a
    deterministic hash of the episode id — mining, staticization, and the
    in-sample (train) replay use only the train split, and the held-out split is
    replayed separately so the report carries an out-of-sample rate. The default
    (None) compiles and replays on everything, exactly as before.

    P35: with `infer_residuals` (default off), argument slots flagged by P34 as a
    varying list selection and unexplained by lineage become a residual `predict`
    plus a dynamic `$`-index ref. Off by default until the benchmark holds.

    B08/P38: with `infer_guards` (default off), guard candidates that pass the
    pre-registered evidence floor and the finite-domain/dev validation gate fence
    the branch-only actions they were learned from. Candidates are always extracted
    and reported; only a gated candidate changes the IR.
    """
    norm = normalize_all(episodes, canonical=canonical)
    train, held_out = (split_episodes(norm, held_out_fraction)
                       if held_out_fraction is not None else (norm, []))
    candidates = consolidate(train, contracts=contracts)
    # P34: analysis-only residual detection — reported, never emitted into the IR.
    residual_flags = detect_residual_candidates(train)
    # B07: before a semantic leaf is trusted, check whether a deterministic
    # transform explains the same choices, and whether the fixture already gives
    # the answer away. Report-only; neither edits the IR.
    observations = observations_from_residuals(train, residual_flags, REQUEST_INPUT)
    hypotheses = None
    if observations:
        hypotheses = summarise(evaluate_hypotheses(observations))
        hypotheses["evidence_quality"] = fixture_leaks_answer(observations)
    # B08 T3/T4: contrastive candidates are always extracted for the report. The
    # emission gate runs on them too, so the report says what *would* be emitted;
    # only `infer_guards` lets that decision reach the IR.
    guard_candidates = extract_guard_candidates(
        train, authoritative_policy=authoritative_policy)
    # Discover branch evidence independently of whether a residual might be
    # emitted. Staticization decides which observed decisions require a leaf.
    if infer_guards and not infer_admissibility:
        from .guard_contrast import extract_guard_candidate
        shapes = sorted({tuple(e.tool_sequence()) for e in train})
        if len(shapes) == 2:
            split = next((i for i,(a,b) in enumerate(zip(*shapes, strict=False)) if a!=b), None)
            if split:
                for shape in shapes:
                    tool = shape[split]
                    occurrence = shape[:split].count(tool)
                    guard_candidates.append(extract_guard_candidate(
                        train,tool,occurrence=occurrence,partition_only=True,
                        authoritative_policy=authoritative_policy))
    guard_candidates = gate_guard_candidates(train, guard_candidates,
                                             dev_world=dev_world)
    if infer_guards and not infer_admissibility and len(shapes)>2:
        from .forks import decision_gates
        guard_candidates.extend(decision_gates(train,dev_world=dev_world,authoritative_policy=authoritative_policy))
    compiled = staticize(train, candidates, name=name, model=model, compiler_model_id=compiler_model_id,
                         infer_residuals=infer_residuals, residual_flags=residual_flags,
                         infer_admissibility=infer_admissibility,
                         guard_candidates=guard_candidates if infer_guards else None)
    report = verify(compiled, train, required_capabilities=set(compiled.required_capabilities))
    held_report = (verify(compiled, held_out, required_capabilities=set(compiled.required_capabilities))
                   if held_out else None)
    promote_replay_verified(compiled, report)
    pkg = build_package(compiled, report, candidates, train, name=name, task_family=task_family,
                        effects=effects, compiler_model_id=compiler_model_id,
                        capture_fidelity=capture_fidelity, version=version)
    return CompileResult(package=pkg, compiled=compiled, candidates=candidates,
                         verification=report, normalized=train,
                         held_out=held_out, held_out_verification=held_report,
                         residual_flags=residual_flags, hypotheses=hypotheses,
                         guard_candidates=guard_candidates,
                         infer_guards=infer_guards,
                         authoritative_policy=authoritative_policy)


class CompileResult:
    """The full output of one compile run — package plus every intermediate."""

    def __init__(self, *, package: BehaviorPackage, compiled: CompiledBehavior,
                 candidates: list[Candidate], verification: VerificationReport,
                 normalized: list[NormEpisode],
                 held_out: list[NormEpisode] | None = None,
                 held_out_verification: VerificationReport | None = None,
                 residual_flags: list[ResidualFlag] | None = None,
                 hypotheses: dict[str, Any] | None = None,
                 guard_candidates: list[GuardCandidate] | None = None,
                 infer_guards: bool = False,
                 authoritative_policy: dict[str, Any] | None = None) -> None:
        self.package = package
        self.compiled = compiled
        self.candidates = candidates
        self.verification = verification
        self.normalized = normalized
        # P33: present only when compile_behavior ran with held_out_fraction.
        self.held_out = held_out if held_out is not None else []
        self.held_out_verification = held_out_verification
        # P34: analysis-only residual flags (report output; never in the IR).
        self.residual_flags = residual_flags if residual_flags is not None else []
        # B07: deterministic-transform comparison for those residuals, or None
        # when the compile had no residual decisions to compare.
        self.hypotheses = hypotheses
        # B08 T3/T4: guard candidates plus the gate ledger; ``emitted`` on a
        # candidate is true only when its predicate actually reached the IR.
        self.guard_candidates = guard_candidates if guard_candidates is not None else []
        # B08 T4: whether the learned-guard flag let a gated candidate into the IR.
        self.infer_guards = infer_guards
        # Track P authoritative policy, kept separate from inferred predicates.
        self.authoritative_policy = authoritative_policy

    def report(self) -> dict[str, Any]:
        out = {
            "name": self.package.manifest.name,
            "verification": self.verification.to_dict(),
            "stats": self.compiled.stats,
            "candidates": len(self.candidates),
            "required_capabilities": self.package.manifest.required_capabilities,
            # P34: candidate residual selections found by analysis (not yet emitted).
            "residual_candidates": [f.to_dict() for f in self.residual_flags],
            # B08 T3/T4: guard contrast candidates and the P38 gate ledger. A
            # candidate is emitted into the IR only when `infer_guards` is on; the
            # report always states what the gate decided.
            "guard_candidates": [c.to_dict() for c in self.guard_candidates],
            "learned_guards": {
                "enabled": self.infer_guards,
                "emitted": [c.to_dict() for c in self.guard_candidates if c.emitted]
                if self.infer_guards else [],
            },
            "authoritative_policy": {
                "supplied": self.authoritative_policy is not None,
                "tool_count": len(self.authoritative_policy or {}),
            },
        }
        if self.hypotheses is not None:
            # B07: whether a deterministic transform could replace the model leaf,
            # reported next to the residual it would replace.
            out["residual_hypotheses"] = self.hypotheses
        if self.held_out_verification is not None:
            out["held_out"] = {
                "episodes": len(self.held_out),
                **self.held_out_verification.to_dict(),
            }
        return out


def build_package(compiled: CompiledBehavior, report: VerificationReport,
                  candidates: list[Candidate], norm: list[NormEpisode], *,
                  name: str, task_family: str = "", effects: dict[str, ToolEffects] | None = None,
                  compiler_model_id: str | None = None, capture_fidelity: str = "F3",
                  version: str = "0.1.0") -> BehaviorPackage:
    effects = effects or {}
    caps = compiled.required_capabilities
    tools = [ToolContract(logical_id=c, effects=effects.get(c, _default_effects(c))) for c in caps]

    manifest = Manifest(
        name=name, version=version, task_family=task_family, required_capabilities=list(caps),
        source={"compiler": "jdsl-compiler", "compiler_model": compiler_model_id,
                "capture_fidelity": capture_fidelity, "episode_count": len(norm),
                "inputs": compiled.stats.get("inputs", [])},
        verification=report.to_dict(),
    )
    evidence_summary = {
        "episode_count": len(norm),
        "successful": sum(1 for e in norm if e.success),
        "candidates_by_grade": _by_grade(candidates),
        "candidates_by_type": _by_type(candidates),
        "residual_decision_burden": compiled.stats.get("residual_decision_burden"),
        "deterministic_coverage": compiled.stats.get("deterministic_coverage"),
    }
    # B08 T2: a multi-branch or rejected skeleton must stay visible in the
    # frozen package, not only in the compile report. Single-skeleton packages
    # are unchanged.
    for key in ("shared_actions", "branches", "branch_choice", "divergent_sequences",
                "learned_guard"):
        if key in compiled.stats:
            evidence_summary[key] = compiled.stats[key]
    tests = {
        # Sorted by episode id: the package digest is a pure function of the
        # evidence set, not the order the episodes happened to arrive in (P32).
        "replay": sorted(
            ({"episode": e.episode_id, "success": e.success,
              "source_digest": e.source_digest} for e in norm),
            key=lambda row: (row["episode"] or "", row["source_digest"] or ""),
        ),
        "guards": [c.to_dict() for c in candidates if c.type == "GUARD"],
        "signatures": [{"id": sid, **sig.to_dict()} for sid, sig in compiled.ir.signatures.items()],
    }
    return BehaviorPackage(
        manifest=manifest, ir=compiled.ir, tools=tools, provenance=compiled.provenance,
        tests=tests, evidence_summary=evidence_summary,
        invariants=[c.to_dict() for c in candidates if c.grade == "E3" and c.type == "GUARD"],
    )


def _default_effects(capability: str) -> ToolEffects:
    """Conservative defaults for capabilities whose host did not provide a
    contract. Generic shell tools can mutate the workspace, even when a particular
    captured command happened to be observational."""
    if capability in {"bash", "sh", "shell"} or capability.endswith(".bash") or capability.endswith(".shell"):
        return ToolEffects(read_only=False, destructive=True, idempotent=False)
    return ToolEffects()


def _by_grade(candidates: list[Candidate]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in candidates:
        out[c.grade] = out.get(c.grade, 0) + 1
    return out


def _by_type(candidates: list[Candidate]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in candidates:
        out[c.type] = out.get(c.type, 0) + 1
    return out


__all__ = ["compile_behavior", "CompileResult", "build_package"]
