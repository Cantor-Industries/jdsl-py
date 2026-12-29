"""Staticization: build the Behavior IR from evidence.

The compiler objective is lowest model burden while preserving verified behavior.
We follow the staticization ordering: constant? exact dataflow?
deterministic predicate? fixed action? bounded recovery? classification? — and only
what survives as genuine judgment stays a residual model leaf.

The structural method is: build a control skeleton from explicitly successful
trajectories (one sequence, or an explicit two-branch prefix plan), replace
instance values with refs, insert verified guards, wrap known recovery, and
residualize the rest.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from jdsl.ir.schema import (
    BehaviorIR,
    IRAction,
    IRGuard,
    IRNode,
    IROptional,
    IRPredict,
    IRSelector,
    IRSequence,
    Signature,
    SignatureInput,
)
from jdsl.package.manifest import NodeProvenance
from jdsl_harness.compiler.admissibility import (
    AdmissibilityClaim,
    derive_requirement,
    observations_from_episodes,
)
from jdsl_harness.compiler.candidates import ACTION, DATAFLOW, GUARD, RECOVERY
from jdsl_harness.compiler.consolidate import E1, E2, E3, E4, Candidate
from jdsl_harness.compiler.guard_contrast import GuardCandidate, expr_ref_paths
from jdsl_harness.compiler.model import CompilerModel, HeuristicCompilerModel
from jdsl_harness.compiler.normalize import NormEpisode, NormStep, slug, synth_node_id, synth_store
from jdsl_harness.compiler.residual_infer import (
    INFER_MIN_SUPPORT,
    REQUEST_INPUT,
    SYNTH_INDEX_VAR,
    ResidualFlag,
)
from jdsl_harness.compiler.residualize import residualize_decision

_ACCEPTED_DATAFLOW = {E2, E3, E4}  # P17: require support >= 3, zero counterexamples


@dataclass
class CompiledBehavior:
    """The staticizer's output: an IR, its provenance, and burden metrics."""
    ir: BehaviorIR
    provenance: list[NodeProvenance] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    required_capabilities: list[str] = field(default_factory=list)


def staticize(episodes: list[NormEpisode], candidates: list[Candidate], *,
              name: str = "behavior", model: CompilerModel | None = None,
              compiler_model_id: str | None = None,
              infer_residuals: bool = False,
              residual_flags: list[ResidualFlag] | None = None,
              infer_admissibility: bool = False,
              guard_candidates: list[GuardCandidate] | None = None,
              ) -> CompiledBehavior:
    model = model or HeuristicCompilerModel()
    plan = _skeleton_plan(episodes)
    recovery_error = None
    # Enabling inference alone does not introduce a decision. Keep real selections
    # on the residual-aware path instead of erasing their prediction nodes.
    inferable = _inferable_flags(residual_flags) if infer_residuals else {}
    if (guard_candidates is not None and not inferable and not infer_admissibility
            and plan["kind"] in ("single","divergent")):
        from .recovery import AmbiguousOperand, Unsupported, recover
        try:
            if any(g.origin.get("kind")=="observed_fork" for g in guard_candidates):
                from .forks import recover_tree
                return recover_tree(episodes,name,guard_candidates)
            return recover(episodes, name, gates=guard_candidates)
        except AmbiguousOperand as exc:
            # A first-match lineage hint cannot distinguish equal producer columns.
            empty = BehaviorIR(root=IRSequence(type="sequence", id=f"{name}_flow", children_=[]))
            return CompiledBehavior(ir=empty, stats={"note": "ambiguous operand", "recovery_error": str(exc)})
        except Unsupported as exc:
            recovery_error = str(exc)
    if plan["kind"] == "empty":
        empty = BehaviorIR(root=IRSequence(type="sequence", id=f"{name}_flow", children_=[]))
        return CompiledBehavior(ir=empty, stats={"note": "no successful episode to compile"})
    if plan["kind"] == "divergent":
        empty = BehaviorIR(root=IRSequence(type="sequence", id=f"{name}_flow", children_=[]))
        return CompiledBehavior(ir=empty, stats={
            "note": "divergent successful skeletons; refusing to choose a modal path",
            "divergent_sequences": plan["sequences"],
            "recovery_error": recovery_error,
        })
    skeleton = plan["skeleton"]
    steps = plan["steps"]

    dataflow = _index_dataflow(candidates)
    recovery = _index_recovery(candidates)
    guards = _index_guards(candidates)
    inputs = _input_args(episodes, dataflow)
    # P35: inferred residual selections to emit as a predict + dynamic ref. Default
    # off — kept behind a flag until the benchmark numbers hold (spec risk note).
    # The deciding feature for a host-captured selection is the user's ask. Only
    # consulted when a leaf is actually inferred, and only if the trace recorded it.
    request = _recorded_request(episodes) if inferable else None

    children: list[IRNode] = []
    signatures: dict[str, Signature] = {}
    provenance: list[NodeProvenance] = []
    caps: set[str] = set()
    decisions_by_index = plan["decisions"]
    # B07: a tool the oracle sometimes skipped has a policy the trace can show.
    # Default off, like residual inference: a wrong requirement silently refuses
    # legitimate work, so this is opt-in until the benchmark holds.
    requirements = _requirements_by_tool(episodes) if infer_admissibility else {}
    # B08 T4 (P38): learned guards. Only candidates the gate marked eligible are
    # used, and only to fence the branch-specific tail they were learned from.
    split = plan.get("split")
    branch_start: int | None = None
    guarded = _branch_guard(steps, split, guard_candidates)

    n_deterministic = 0
    n_model = 0

    for i, step in enumerate(steps):
        # interleave residual decisions observed just before this step
        for decision in decisions_by_index.get(i, []):
            sig, leaf = residualize_decision(decision, model=model)
            signatures[sig.id] = sig
            children.append(leaf)
            provenance.append(NodeProvenance(node_id=leaf.id or sig.id, evidence_grade="E0",
                                             behavior_candidate=None, compiler_model=compiler_model_id,
                                             rationale_summary="residual semantic decision"))
            n_model += 1
            caps.update(sig.tools)

        if guarded is not None and branch_start is None and i >= split:
            # The guarded tail starts at the split itself, after any shared-prefix
            # work and the residual decisions that precede it. Everything from this
            # point is wrapped, so no branch-only action can escape the guard.
            branch_start = len(children)

        # a verified guard scoped before this tool
        for gcand in guards.get(step.logical_tool, []):
            gnode = IRGuard(type="guard", id=f"guard_{step.logical_tool}_{i}".replace(".", "_"),
                            expression=gcand.claim["expression"])
            children.append(gnode)
            provenance.append(_prov(gnode.id, gcand, compiler_model_id))
            n_deterministic += 1

        action = _build_action(step, i, dataflow, inputs, caps)
        if requirements:
            claim = requirements.get(step.logical_tool)
            if claim is not None and claim.emitted:
                # The requirement goes on the action, not a separate node: it is
                # checked inside the same tick, immediately before the effect.
                action.requires = dict(claim.requires)

        # P35: emit a residual predict + dynamic ref for flagged slots the capture
        # could not explain (host traces carry no decision event, D1). Only when the
        # slot is not *already* a dynamic ref — native predict traces are untouched.
        inferred = _inferred_for_step(i, step, action, inferable)
        if inferred:
            for (node, sig, ref), flag in zip(
                    _infer_predict_leaves(inferred, inputs, model, request), inferred, strict=True):
                signatures[sig.id] = sig
                children.append(node)
                provenance.append(NodeProvenance(node_id=node.id or sig.id, evidence_grade="E0",
                                                 behavior_candidate=None, compiler_model=compiler_model_id,
                                                 rationale_summary="inferred residual selection (P35)"))
                n_model += 1
                action.arguments[flag.argument] = {"ref": ref}

        acand = _action_candidate(candidates, step)
        prov = _prov(action.id, acand, compiler_model_id) if acand else NodeProvenance(
            node_id=action.id or "", evidence_grade="E0", compiler_model=compiler_model_id)

        # known bounded recovery -> sel(action, recovery)
        rcand = recovery.get(step.logical_tool)
        if rcand is not None:
            rec_tool = rcand.claim["recover_with"]
            recover = _build_recovery_action(
                skeleton, i, rec_tool, dataflow, inputs, caps,
                fallback_store=action.store)
            node: IRNode = IRSelector(type="selector", id=f"try_{action.id}",
                                      children_=[action, recover])
            provenance.append(_prov(node.id, rcand, compiler_model_id))
        else:
            node = action
        provenance.append(prov)
        children.append(node)
        n_deterministic += 1

    # any trailing decisions after the last step
    for decision in decisions_by_index.get(len(steps), []):
        sig, leaf = residualize_decision(decision, model=model)
        signatures[sig.id] = sig
        children.append(leaf)
        provenance.append(NodeProvenance(node_id=leaf.id or sig.id, evidence_grade="E0",
                                         compiler_model=compiler_model_id,
                                         rationale_summary="residual semantic decision"))
        n_model += 1
        caps.update(sig.tools)

    # B08 T4 (P38): fence the branch-specific tail with the learned predicate.
    #
    # The guard controls every branch-only action at once by wrapping the subtree
    # in `optional(sequence(guard, tail...))`: when the predicate holds the tail
    # runs, and when it does not the tail is skipped and the run still succeeds.
    # That preserves the refusal branch (the observed clean run that stopped
    # before the effect) without inventing an alternate action, and the effect is
    # never reached on a denied state. The shared prefix stays outside the wrap so
    # the data the guard reads is still fetched on both branches.
    if guarded is not None and branch_start is not None and branch_start < len(children):
        gnode = IRGuard(type="guard", id=f"guard_{guarded.tool}_learned".replace(".", "_"),
                        expression=dict(guarded.expression or {}))
        tail = children[branch_start:]
        children = [
            *children[:branch_start],
            IROptional(type="optional", id=f"when_{guarded.tool}",
                       child=IRSequence(type="sequence",
                                        id=f"{guarded.tool}_branch".replace(".", "_"),
                                        children_=[gnode, *tail])),
        ]
        # `eligible` is the gate's verdict; `emitted` now means what it says: this
        # candidate's predicate is in the IR, controlling the branch-only actions.
        guarded.emitted = True
        stats_guard = {
            "status": "emitted",
            "tool": guarded.tool,
            "occurrence": guarded.occurrence,
            "expression": dict(guarded.expression or {}),
            "support": {"positive": guarded.positive_support,
                        "negative": guarded.negative_support},
            "scope": guarded.domain_scope.get("scope"),
            "validation": dict(guarded.validation),
        }
        provenance.append(NodeProvenance(
            node_id=gnode.id or "", behavior_candidate=None, evidence_grade="E2",
            source_episodes=list(guarded.domain_scope.get("episodes", [])),
            compiler_model=compiler_model_id,
            rationale_summary=(
                f"learned guard candidate, support={guarded.positive_support}/"
                f"{guarded.negative_support}, gate={guarded.validation.get('gate')}")))

    root = IRSequence(type="sequence", id=f"{name}_flow", children_=children)
    ir = BehaviorIR(root=root, signatures=signatures)
    _bind_selection_leaves(ir)
    total = n_deterministic + n_model
    declared_inputs = sorted(set(inputs.values()))
    stats = {
        "meaningful_decisions": total,
        "model_dependent_decisions": n_model,
        "residual_decision_burden": round(n_model / total, 4) if total else 0.0,
        "deterministic_coverage": round(n_deterministic / total, 4) if total else 0.0,
        "exact_dataflow_refs": sum(1 for s in steps for v in s.arg_lineage.values() if v),
        "inputs": declared_inputs,
    }
    if plan["kind"] == "branches":
        stats.update(plan["branch_stats"])
        # B08 T4: only an emitted guard may settle the branch choice; otherwise it
        # stays explicitly unresolved and unseen branches escalate.
        if guarded is not None and branch_start is not None:
            stats["branch_choice"] = {
                "status": "guarded",
                "distinguished_by": list(guarded.origin.get("fields") or []),
                "branch_input": None,
                "guard": guarded.expression,
                "on_unseen_branch": "escalate",
                "reason": "evidence-backed predicate controls the branch-only actions",
            }
            for branch in stats.get("branches", []):
                if branch["branch_actions"]:
                    branch["guard"] = guarded.expression
            stats["learned_guard"] = stats_guard
    return CompiledBehavior(ir=ir, provenance=provenance, stats=stats,
                            required_capabilities=sorted(caps))


# -- skeleton + indexing ------------------------------------------------------

def _bind_selection_leaves(ir: BehaviorIR) -> None:
    """Tell each selection leaf which collection its index ranges over.

    A residual leaf that answers with a position is consumed as `collection[$name]`
    somewhere in the package. That use *is* the declaration of the bound: the index
    is valid only if the collection has a row at it. So the leaf can state the bound
    in its prompt and refuse an out-of-range answer itself, rather than producing a
    number that fails later at the ref.

    Only leaves whose output is actually consumed this way are touched, and only
    when exactly one collection is named, so a leaf whose output is used as a plain
    number is left alone.
    """
    uses: dict[str, set[str]] = {}
    for node in ir.walk():
        if not isinstance(node, IRAction):
            continue
        def visit(spec: Any) -> None:
            if isinstance(spec, dict):
                if set(spec) == {"ref"}:
                    ref = str(spec["ref"])
                    for match in _INDEXED_CONSUMER.finditer(ref):
                        uses.setdefault(match.group(1), set()).add(ref)
                    return
                for item in spec.values():
                    visit(item)
            elif isinstance(spec, list):
                for item in spec:
                    visit(item)
        for spec in node.arguments.values():
            visit(spec)
    for node in ir.walk():
        if not isinstance(node, IRPredict):
            continue
        sig = ir.signatures.get(node.signature or "")
        if sig is None or sig.output is None:
            continue
        schema = sig.output.schema or {}
        if schema.get("type") != "integer":
            continue
        collections: set[str] = set()
        for path in uses.get(sig.output.name, set()):
            for match in _INDEXED_CONSUMER.finditer(path):
                if match.group(1) == sig.output.name:
                    collections.add(path[:match.start()])
        if len(collections) > 1 and len(sig.inputs) == 2 and "request" in sig.inputs:
            declared_sources = {spec.source for name, spec in sig.inputs.items() if name != "request"}
            if len(declared_sources) == 1:
                source = next(iter(declared_sources))
                matches = {collection for collection in collections
                           if collection == source or collection.startswith(source + ".")}
                if len(matches) == 1:
                    collections = matches
        if len(collections) != 1:
            continue        # ambiguous or unused: do not guess a bound
        sig.context_policy.setdefault("bound_to", collections.pop())
        # A position that cannot be valid is better declined than guessed, and a
        # leaf whose inputs do not determine a row can say so.
        sig.context_policy.setdefault("allow_abstain", True)


# `collection[$var]` or `collection[0].items[$var]` -> the var inside each bracket
_INDEXED_CONSUMER = re.compile(r"\[\$([A-Za-z_][\w]*)\]")


def _skeleton_plan(episodes: list[NormEpisode]) -> dict[str, Any]:
    """Choose the control skeleton explicitly, independent of episode order.

    Only explicitly successful episodes are considered (P15 / D4). One observed
    tool sequence is the ordinary single-skeleton case. A prefix-extension capture
    -- two sequences where the shorter is a prefix of the longer -- is kept as an
    explicit two-branch plan: shared actions compile once, branch-specific actions
    compile once, and the branch choice is reported as unresolved until there is
    evidence-backed predicate support. Any other divergence is rejected with a note
    rather than resolved by a modal guess.
    """
    successful = [e for e in episodes if e.success is True]
    if not successful:
        return {"kind": "empty"}
    by_seq: dict[tuple[str, ...], list[NormEpisode]] = {}
    for ep in successful:
        by_seq.setdefault(tuple(ep.tool_sequence()), []).append(ep)
    sequences = sorted(by_seq)
    if len(sequences) == 1:
        skeleton = _stable_episode(by_seq[sequences[0]])
        return {"kind": "single", "skeleton": skeleton,
                "steps": list(skeleton.steps),
                "decisions": _decisions_by_index(skeleton)}
    if len(sequences) == 2:
        first, second = sequences
        short, long = (first, second) if len(first) <= len(second) else (second, first)
        if short == long[:len(short)]:
            short_ep = _stable_episode(by_seq[short])
            long_ep = _stable_episode(by_seq[long])
            split = len(short)
            decisions = _merge_decisions(short_ep, long_ep)
            steps = list(short_ep.steps) + list(long_ep.steps[split:])
            shared = list(short)
            branches = []
            for seq in (short, long):
                branch_actions = list(seq[split:])
                branches.append({
                    "tool_sequence": list(seq),
                    "support": len(by_seq[seq]),
                    "episodes": sorted(ep.episode_id for ep in by_seq[seq]),
                    "shared_actions": list(shared),
                    "branch_actions": branch_actions,
                    "expected_completion": seq[-1] if seq else None,
                    "branch_input": None,
                    "guard": None,
                })
            return {
                "kind": "branches",
                "skeleton": long_ep,
                "steps": steps,
                "split": split,
                "decisions": decisions,
                "branch_stats": {
                    "shared_actions": shared,
                    "branches": branches,
                    "branch_choice": {
                        "status": "unresolved",
                        "distinguished_by": None,
                        "branch_input": None,
                        "guard": None,
                        "on_unseen_branch": "escalate",
                        "reason": "no evidence-backed predicate distinguishes the observed branches",
                    },
                },
            }
    return {"kind": "divergent",
            "sequences": [list(seq) for seq in sequences]}


def _stable_episode(episodes: list[NormEpisode]) -> NormEpisode:
    """One representative for a tool sequence, chosen by stable identity rather
    than by the order episodes happened to arrive in."""
    return min(episodes, key=lambda ep: (ep.episode_id, ep.source_digest or ""))


def _merge_decisions(*episodes: NormEpisode) -> dict[int, list]:
    """All observed residual decisions, deduplicated and in a stable order.

    For a two-branch plan the shared prefix may record a decision in either
    representative, and a short branch may end with one after its last action. None
    of them may be dropped merely because representative selection changed.
    """
    unique: dict[tuple, Any] = {}
    for ep in episodes:
        for decision in ep.decisions:
            key = (decision.index, decision.node_id, decision.kind,
                   tuple(decision.inputs), tuple(decision.outputs))
            unique.setdefault(key, decision)
    out: dict[int, list] = {}
    for decision in sorted(unique.values(), key=lambda d: (
            d.index, d.node_id or "", d.kind, d.inputs, d.outputs)):
        out.setdefault(decision.index, []).append(decision)
    return out


def _pick_skeleton(episodes: list[NormEpisode]) -> NormEpisode | None:
    """The representative episode for the single-skeleton case, or the longer
    observed branch when the capture has two prefix-compatible branches. Returns
    None when no successful episode exists or the divergence is rejected."""
    plan = _skeleton_plan(episodes)
    if plan["kind"] in ("empty", "divergent"):
        return None
    return plan["skeleton"]


def _decisions_by_index(ep: NormEpisode) -> dict[int, list]:
    out: dict[int, list] = {}
    for d in ep.decisions:
        out.setdefault(d.index, []).append(d)
    return out


def _index_dataflow(candidates: list[Candidate]) -> dict[tuple[int, str, str], str]:
    out: dict[tuple[int, str, str], str] = {}
    for c in candidates:
        if c.type == DATAFLOW and c.grade in _ACCEPTED_DATAFLOW and c.status != "rejected":
            tgt = c.claim["target"]
            index = tgt.get("index", -1)
            out[(index if isinstance(index, int) else -1, tgt["tool"], tgt["argument"])] = c.claim["source"]
    return out


def _index_recovery(candidates: list[Candidate]) -> dict[str, Candidate]:
    out: dict[str, Candidate] = {}
    for c in candidates:
        if c.type == RECOVERY and c.grade in {E1, "E2", E3, E4} and c.status == "accepted":
            out.setdefault(c.claim["on_error_of"], c)
    return out


def _build_recovery_action(skeleton: NormEpisode, index: int, rec_tool: str,
                           dataflow: dict[tuple[int, str, str], str],
                           inputs: dict[tuple[int, str, str], str],
                           caps: set[str], *, fallback_store: str | None) -> IRAction:
    """P19: build the recovery branch from the recovery step itself, so its
    argument specs (refs/constants/positional placeholders) survive compilation."""
    caps.add(rec_tool)
    rec_step = next(
        (s for s in skeleton.steps if s.index > index and s.logical_tool == rec_tool),
        None,
    )
    if rec_step is None:
        return IRAction(type="action", id=f"recover_{index}", tool=rec_tool,
                        store=fallback_store)
    recover = _build_action(rec_step, rec_step.index, dataflow, inputs, caps)
    recover.id = f"recover_{index}"
    return recover


def _index_guards(candidates: list[Candidate]) -> dict[str, list[Candidate]]:
    out: dict[str, list[Candidate]] = {}
    for c in candidates:
        # hard guards require contract-backed / verified evidence
        if c.type == GUARD and c.grade in {E3, E4} and "before_tool" in c.claim:
            out.setdefault(c.claim["before_tool"], []).append(c)
    return out


def _action_candidate(candidates: list[Candidate], step: NormStep) -> Candidate | None:
    for c in candidates:
        if c.type == ACTION and c.claim.get("tool") == step.logical_tool:
            return c
    return None


# -- P35: inferred residual selection (predict + dynamic ref) ------------------

def _inferable_flags(flags: list[ResidualFlag] | None) -> dict[tuple[int, str, str], ResidualFlag]:
    """Flags strong enough to *emit*: at the support floor and unambiguous.

    B06: an ambiguous flag (more than one plausible source) carries no path
    template and must never be emitted as a guess. Emitting it would fabricate a
    `$`-ref into an arbitrary list, which is exactly the first-source defect the
    ticket removes.
    """
    out: dict[tuple[int, str, str], ResidualFlag] = {}
    for f in flags or []:
        if f.support >= INFER_MIN_SUPPORT and not f.ambiguous and f.path_template:
            out[(f.index, f.tool, f.argument)] = f
    return out


def _inferred_for_step(index: int, step: NormStep, action: IRAction,
                       inferable: dict[tuple[int, str, str], ResidualFlag]) -> list[ResidualFlag]:
    """Flags for this step that are not already explained by a dynamic ref. A
    native predict trace already yields a `$`-path here and is left untouched."""
    out: list[ResidualFlag] = []
    for arg in step.arguments:
        flag = inferable.get((index, step.logical_tool, arg))
        if flag is None:
            continue
        spec = action.arguments.get(arg)
        if isinstance(spec, dict) and "ref" in spec and "$" in spec["ref"]:
            continue  # already a dynamic ref (native residual) — no inference needed
        out.append(flag)
    return out


def _infer_predict_leaves(flags: list[ResidualFlag], inputs: dict[tuple[int, str, str], str],
                          model: CompilerModel,
                          request: str | None = None) -> list[tuple[IRPredict, Signature, str]]:
    """Build one `predict(<free inputs>, <list> -> index)` leaf per flagged slot.

    Inputs are the run's free inputs plus the list the value is chosen from, so the
    resident small model sees exactly what decides it. When the capture recorded the
    user's ask, that ask is the deciding feature in practice — a host capture keeps
    the chosen literal but no decision event — so it is supplied under the
    `REQUEST_INPUT` name unless the trace already exposes an input by that name.

    Each leaf carries its **own** output variable so two selections in one run do
    not share a blackboard key: otherwise the second predict overwrites the first
    and one argument silently gets the wrong value. A lone selection keeps the
    canonical `selected_index` (so single-selection IR is unchanged); with more
    than one, the name is made unique per (tool, index, argument). The third
    element is the dynamic ref that binds this leaf's index into the slot's path.
    """
    free_inputs = sorted(set(inputs.values()))
    leaves: list[tuple[IRPredict, Signature, str]] = []
    used: set[str] = set()
    for flag in flags:
        source = f"{flag.list_root}"
        in_names = [*free_inputs, source]
        # The user's ask is the feature that usually decides the choice. Add it
        # last so the candidate list stays adjacent to the output it indexes, and
        # only when the trace does not already expose an input with that name (a
        # free argument called `request` is already there, and duplicating it
        # would make the prompt show the same value twice).
        if request is not None and REQUEST_INPUT not in in_names:
            in_names.append(REQUEST_INPUT)
        if len(flags) == 1:
            index_var = SYNTH_INDEX_VAR
        else:
            index_var = (f"{SYNTH_INDEX_VAR}_{slug(flag.tool)}_{flag.index}_"
                         f"{slug(flag.argument)}")
            # a recorded name is not guaranteed unique across slots, so the
            # per-slot name above wins; disambiguate any residual collision.
            while index_var in used:
                index_var += "_"
        used.add(index_var)
        decision = {
            "node_id": f"infer_{slug(flag.tool)}_{flag.index}_{flag.argument}",
            "inputs": in_names,
            "outputs": [index_var],
            "kind": "predict",
        }
        sig = model.name_signature(decision)
        # the list input resolves from the blackboard root (e.g. `orders`)
        sig.inputs = {name: SignatureInput(source=name) for name in in_names}
        node = IRPredict(type="predict", id=sig.id, signature=sig.id)
        leaves.append((node, sig, _with_index_var(flag.path_template, index_var)))
    return leaves


def _with_index_var(path: str, var: str) -> str:
    """Rewrite the bracketed index in an element path to `[$var]`:
    `orders[$selected_index].id` -> `orders[$orders_2_x].id`."""
    start = path.index("[")
    end = path.index("]", start)
    return f"{path[:start]}[${var}]{path[end + 1:]}"


def _build_action(step: NormStep, i: int, dataflow: dict[tuple[int, str, str], str],
                  inputs: dict[tuple[int, str, str], str], caps: set[str]) -> IRAction:
    caps.add(step.logical_tool)
    arguments: dict[str, Any] = {}
    for arg, value in step.arguments.items():
        # Positional placeholders preserved for lowering (P12)
        key = (i, step.logical_tool, arg)
        legacy_key = (-1, step.logical_tool, arg)
        if arg.startswith("_arg"):
            # Keep positional specs exactly as emitted (const or resolved)
            arguments[arg] = {"const": value}
            continue
        legacy_key = (-1, step.logical_tool, arg)
        path = dataflow.get(key) or dataflow.get(legacy_key) or step.arg_lineage.get(arg)
        if path:
            arguments[arg] = {"ref": path}          # verified exact dataflow
        elif key in inputs:
            arguments[arg] = {"ref": inputs[key]}    # free input: bound from run seed
        else:
            arguments[arg] = {"const": value}        # constant across all episodes
    store = step.store or synth_store(step.logical_tool, i)
    node_id = step.node_id or synth_node_id(step.logical_tool, i)
    return IRAction(type="action", id=node_id, tool=step.logical_tool,
                    arguments=arguments, store=store)


def _requirements_by_tool(episodes: list[NormEpisode]) -> dict[str, AdmissibilityClaim]:
    """Infer each tool's admissibility precondition from the recorded episodes.

    Uses the same extractor the probe does, so a tool that is absent because an
    earlier step failed is *not* read as a refusal here either. Only a supported
    claim is emitted, and an action with no supported claim is left exactly as it
    was.
    """
    tools = sorted({step.logical_tool for ep in episodes for step in ep.steps})
    claims: dict[str, AdmissibilityClaim] = {}
    for tool in tools:
        claim = derive_requirement(observations_from_episodes(episodes, tool), tool)
        if claim.emitted:
            claims[tool] = claim
    return claims


def _recorded_request(episodes: list[NormEpisode]) -> str | None:
    """A representative user request, when any episode recorded one.

    The request is a **run-time input**, not a constant: the caller supplies it
    when the package runs, exactly like a caller-chosen `email`. It varies per
    episode in the traces that motivated this (the ask names the target row), and
    that variation is the deciding feature rather than a reason to discard it, so
    no single value is baked into the package. The returned text is only used to
    declare the input; the caller supplies the real value at run time.
    """
    for ep in episodes:
        if ep.user_request:
            return ep.user_request
    return None


def _input_args(episodes: list[NormEpisode],
                dataflow: dict[tuple[int, str, str], str]) -> dict[tuple[int, str, str], str]:
    """A call-slot argument is a free *input*, not a constant, when it has no
    verified dataflow source yet its value is not identical across every episode
    that supplies it. Repeated calls to the same tool are intentionally
    distinguished by step index, so `bash.command` at step 0 and step 1 are not
    collapsed into one runtime input."""
    seen: dict[tuple[int, str, str], set[str]] = {}
    for ep in episodes:
        for step in ep.steps:
            for arg, value in step.arguments.items():
                if arg.startswith("_arg"):
                    continue
                key = (step.index, step.logical_tool, arg)
                legacy_key = (-1, step.logical_tool, arg)
                if key in dataflow or legacy_key in dataflow or step.arg_lineage.get(arg):
                    continue  # explained by dataflow — never an input
                seen.setdefault(key, set()).add(_stable(value))
    variable = sorted(key for key, values in seen.items() if len(values) > 1)
    arg_counts = Counter(arg for (_index, _tool, arg) in variable)
    return {
        key: key[2] if arg_counts[key[2]] == 1 else f"{slug(key[1])}_{key[0]}_{key[2]}"
        for key in variable
    }


def _stable(value: Any) -> str:
    import json
    try:
        return json.dumps(value, sort_keys=True, default=str)
    except Exception:  # noqa: BLE001
        return repr(value)


def _prov(node_id: str | None, cand: Candidate, compiler_model_id: str | None) -> NodeProvenance:
    return NodeProvenance(
        node_id=node_id or "", behavior_candidate=cand.candidate_id, evidence_grade=cand.grade,
        source_episodes=cand.evidence.episodes, contract_sources=cand.contract_sources,
        compiler_model=compiler_model_id,
        rationale_summary=f"{cand.type} candidate, support={cand.evidence.support}, "
                          f"counterexamples={cand.evidence.counterexamples}",
    )


def _branch_guard(steps: list[NormStep], split: int | None,
                  candidates: list[GuardCandidate] | None) -> GuardCandidate | None:
    """Pick the one learned guard allowed to fence the branch-only tail.

    The predicate must (a) be gate-eligible, (b) be a candidate for a branch-only
    occurrence, and (c) be readable before the tail runs -- a ref rooted in a store
    the branch itself writes would only be true after that write, which is an
    after-write check, not a precondition. A guard failing (c) is reported as
    unemitted rather than relocated.

    One guard fences the whole tail, so every branch-only occurrence that has an
    eligible predicate must agree on it. Disagreeing predicates mean the branch has
    more structure than the guard can express; emitting the first one would fence
    the rest with the wrong condition, so nothing is emitted.
    """
    if split is None or not candidates or split >= len(steps):
        return None
    tail = steps[split:]
    occurrences_all = _occurrence_index(steps)
    branch_stores = {step.store for step in tail if step.store}
    eligible = {(c.tool, c.occurrence): c for c in candidates if c.eligible}
    found = [eligible[key] for key in occurrences_all[split:] if key in eligible]
    if not found:
        return None
    expressions = {_stable(c.expression) for c in found}
    first = found[0]
    if len(expressions) > 1 or _refs_written_in_branch(first.expression, branch_stores):
        return None
    return first


def _occurrence_index(steps: list[NormStep]) -> list[tuple[str, int]]:
    """(tool, occurrence) for each step, the key guard candidates carry."""
    seen: dict[str, int] = {}
    keys: list[tuple[str, int]] = []
    for step in steps:
        count = seen.get(step.logical_tool, 0)
        keys.append((step.logical_tool, count))
        seen[step.logical_tool] = count + 1
    return keys


def _refs_written_in_branch(expression: Any, stores: set[str]) -> list[str]:
    """Refs whose root is a store written inside the guarded branch.

    A learned guard is a precondition of the effect, so it must be evaluable
    before the branch runs. Refs rooted in a store the branch itself writes can
    only be true after that write, which would make the guard a check on the
    action's own result rather than a gate in front of it.
    """
    if not stores:
        return []
    written: list[str] = []
    for path in expr_ref_paths(expression):
        root = path.split(".", 1)[0]
        if root in stores and path not in written:
            written.append(path)
    return sorted(written)


__all__ = ["CompiledBehavior", "staticize"]
