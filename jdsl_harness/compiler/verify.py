"""Verification: a deterministic obligation ledger (B03).

Compilation without verification produces fragile policies. None of this
trusts the compiler model: every check is deterministic and records *what
was expected, where, and what happened* rather than a single pass/fail integer.

The old report kept two counters (`replay_checks`, `replay_passed`); that made a
vacuous run look perfect (E05) and hid the difference between "the trace cannot
show this" and "this is wrong". B03 replaces it with an explicit ledger:

    Obligation(episode, phase, kind, node, consumer, source, expected, result)

`result` is one of PASS / FAIL / UNKNOWN / NA:

* PASS  - the expected value was observed and matched;
* FAIL  - it was observed and did not match;
* UNKNOWN - evidence is absent (missing runtime input, host capture without the
  model decision, no branch recorded). Never a failure by itself;
* NA    - the evidence establishes that the obligation did not apply (the guarded
  action never ran because the policy correctly refused).

Fractions follow the ledger: for N applicable obligations (P+F+U), checked = (P+F)/N,
pass-among-checked = P/(P+F), confirmed = P/N. Each is `None` when its
denominator is zero; a run with no checks has no measured replay fraction.

Replay still does **not** raise evidence grades: `promote_replay_verified` is a
no-op since P16 (D3).

Tiers are separate: `structural` (IR validity), `historical` (in-sample replay
consistency, this module), and `held_out` (a separate `verify` call the caller
runs on the held-out split). Replayed training consistency is never promoted to
held-out execution, which does not exist until B05.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from jdsl.ir.expr import _MISSING as EXPR_MISSING
from jdsl.ir.expr import evaluate, resolve_path
from jdsl.ir.schema import IRAction, IRGuard, IROptional, IRSequence
from jdsl.ir.validate import validate_ir
from jdsl_harness.compiler.normalize import NormEpisode
from jdsl_harness.compiler.staticize import CompiledBehavior

# obligation results
PASS = "pass"
FAIL = "fail"
UNKNOWN = "unknown"
NA = "not_applicable"
_RESULTS = (PASS, FAIL, UNKNOWN, NA)

# admission states (B03: distinct, and none of them is "deployable")
ADMITTED_CANDIDATE = "structural_candidate"   # structurally valid, nothing replayed
ADMITTED_REPLAY = "replay_supported"          # structurally valid and replay-consistent
ADMITTED_EXPERIMENTAL = "experimental"        # structurally valid but only unknown evidence
ADMITTED_REJECTED = "rejected"                # a failed obligation or invalid IR


@dataclass
class Obligation:
    """One thing verification expected to see, and what it actually saw."""
    episode_id: str
    phase: str                 # "structural" | "replay" | "held_out"
    kind: str                  # "ref" | "guard" | "action" | "structure"
    node: str                  # compiled node id
    consumer: str | None = None   # logical tool that consumes the value
    source: str | None = None     # ref path / expression evaluated
    expected: Any = None
    observed: Any = None
    result: str = PASS
    reason: str = ""
    criticality: str = "required"

    def to_dict(self) -> dict[str, Any]:
        out = {
            "episode": self.episode_id,
            "phase": self.phase,
            "kind": self.kind,
            "node": self.node,
            "consumer": self.consumer,
            "source": self.source,
            "result": self.result,
            "criticality": self.criticality,
        }
        # evidence is only useful (and only safe) when it is small and sanitized
        if self.reason:
            out["reason"] = self.reason
        return out


@dataclass
class VerificationReport:
    obligations: list[Obligation] = field(default_factory=list)
    structural_ok: bool = True
    structural_problems: list[str] = field(default_factory=list)

    # -- counts -------------------------------------------------------------
    def counts(self) -> dict[str, int]:
        out = {"applicable": 0, "passed": 0, "failed": 0, "unknown": 0,
               "not_applicable": 0}
        for o in self.obligations:
            if o.result == NA:
                out["not_applicable"] += 1
                continue
            out["applicable"] += 1
            if o.result == PASS:
                out["passed"] += 1
            elif o.result == FAIL:
                out["failed"] += 1
            elif o.result == UNKNOWN:
                out["unknown"] += 1
        return out

    # -- fractions ----------------------------------------------------------
    @property
    def checked_fraction(self) -> float | None:
        """(P+F)/N: how much of the applicable ledger was actually evaluated."""
        c = self.counts()
        return round((c["passed"] + c["failed"]) / c["applicable"], 4) if c["applicable"] else None

    @property
    def pass_fraction_checked(self) -> float | None:
        """P/(P+F): correctness among the obligations that were evaluated."""
        c = self.counts()
        checked = c["passed"] + c["failed"]
        return round(c["passed"] / checked, 4) if checked else None

    @property
    def confirmed_fraction(self) -> float | None:
        """P/N: the conservative fraction, unknown counted against the run."""
        c = self.counts()
        return round(c["passed"] / c["applicable"], 4) if c["applicable"] else None

    # -- legacy field, now honest ------------------------------------------
    @property
    def replay_checks(self) -> int:
        return self.counts()["applicable"]

    @property
    def replay_passed(self) -> int:
        return self.counts()["passed"]

    @property
    def replay_coverage(self) -> float | None:
        """Deprecated alias for `confirmed_fraction` (P/N).

        It used to be P/(P+F) with a `1.0` fallback on zero checks, which made a
        vacuous run look perfect (E05). Kept for existing callers, but it is now
        `None` when there is nothing measurable and never defaults to 1.0.
        """
        return self.confirmed_fraction

    @property
    def problems(self) -> list[str]:
        """Human-readable failures (kept for callers that print them)."""
        return [
            f"{o.phase} {o.episode_id}: {o.kind} {o.consumer or o.node} "
            f"[{o.source}] {o.reason}".strip()
            for o in self.obligations if o.result == FAIL
        ]

    @property
    def admission(self) -> str:
        """Classify the artifact. Never a deployment authorization."""
        if not self.structural_ok:
            return ADMITTED_REJECTED
        c = self.counts()
        if c["failed"]:
            return ADMITTED_REJECTED
        if c["applicable"] == 0:
            # valid IR but nothing was actually replayable: not deployable
            return ADMITTED_REJECTED
        if c["passed"] == 0:
            return ADMITTED_EXPERIMENTAL
        if c["unknown"]:
            return ADMITTED_EXPERIMENTAL
        return ADMITTED_REPLAY

    @property
    def ok(self) -> bool:
        """Conservative boolean: the artifact was not rejected.

        This deliberately still holds when replay was only partially observable
        (unknown caller inputs are normal). It never means "executable" or
        "deployable"; read `admission` for that distinction, and note that
        a vacuous run or an empty policy is rejected here too (E05, E10).
        """
        return self.admission != ADMITTED_REJECTED

    def to_dict(self) -> dict[str, Any]:
        c = self.counts()
        return {
            "status": "passed" if self.ok else "failed",
            "admission": self.admission,
            "structural_ok": self.structural_ok,
            "replay_coverage": self.replay_coverage,
            "replay_checks": c["applicable"],
            "replay_passed": c["passed"],
            "counts": c,
            "checked_fraction": self.checked_fraction,
            "pass_fraction_checked": self.pass_fraction_checked,
            "confirmed_fraction": self.confirmed_fraction,
            "problems": self.problems,
        }


def verify(compiled: CompiledBehavior, episodes: list[NormEpisode], *,
           required_capabilities: set[str] | None = None,
           phase: str = "replay") -> VerificationReport:
    """Build the obligation ledger for one capture tier."""
    report = VerificationReport()

    structural = validate_ir(compiled.ir, required_capabilities=required_capabilities)
    report.structural_ok = structural.ok
    report.structural_problems = list(structural.problems)
    _replay(compiled, episodes, report, phase=phase)
    return report


def _replay(compiled: CompiledBehavior, episodes: list[NormEpisode],
            report: VerificationReport, *, phase: str) -> None:
    if compiled.stats.get("joint_recovery"):
        for ep in episodes:
            _joint_replay(compiled, ep, report, phase)
        return
    nodes = list(compiled.ir.walk())
    actions = {n.id: n for n in nodes if isinstance(n, IRAction)}
    # Each guard's protected action is the next action in source order. Computed
    # from the compiled IR alone, so it does not depend on any episode recording
    # the branch.
    guards = [
        (node, _next_action_id(nodes, i))
        for i, node in enumerate(nodes) if isinstance(node, IRGuard)
    ]
    # A learned guard fences a whole tail rather than one action, so a correct
    # refusal has to excuse every action it protects. The scope is derived from the
    # IR shape (first child of the sequence inside an `optional`), never from an
    # episode, so a learned guard cannot broaden or narrow its own scope by
    # appearing in a convenient capture.
    scopes = _guard_scopes(nodes)
    # roots a compiled action can produce (its store) and declared caller inputs
    produced = {n.store for n in actions.values() if getattr(n, "store", None)}
    inputs = set(compiled.stats.get("inputs", []))
    model_indices = {
        sig.output.name for sig in compiled.ir.signatures.values()
        if sig.output is not None
    }

    for ep in episodes:
        _replay_refs(ep, actions, produced, inputs, model_indices, report, phase)
        excused = _replay_guards(ep, guards, report, phase, scopes=scopes)
        _record_absent_actions(ep, actions, excused, report, phase)


def _next_action_id(nodes: list, index: int) -> str | None:
    return next((n.id for n in nodes[index + 1:] if isinstance(n, IRAction)), None)


def _guard_scopes(nodes: list) -> dict[str, list[str]]:
    """Guard id -> the action ids it fences, when it fences a tail.

    Only the learned-guard shape is widened: a `guard` that is the first child of
    the `sequence` inside an `optional`. That sequence is the fenced subtree, so
    every action in it is protected by that guard. A guard elsewhere keeps the
    single-next-action semantics used by placement scoring.
    """
    by_id = {n.id: n for n in nodes if n.id}
    scopes: dict[str, list[str]] = {}
    for parent in nodes:
        if not isinstance(parent, IROptional):
            continue
        inner = parent.child
        if not isinstance(inner, IRSequence) or not inner.children_:
            continue
        head = inner.children_[0]
        if not isinstance(head, IRGuard) or not head.id:
            continue
        scopes[head.id] = _actions_under(inner, by_id)
    return scopes


def _actions_under(node: Any, by_id: dict[str, Any]) -> list[str]:
    """Action ids in source order beneath ``node`` (nodes carry their own walk)."""
    out: list[str] = []
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, IRAction) and current.id in by_id:
            out.append(current.id)
        stack.extend(reversed(current.children()))
    return out


def _replay_refs(ep: NormEpisode, actions: dict[str, IRAction],
                 produced: set[str], inputs: set[str], model_indices: set[str],
                 report: VerificationReport, phase: str) -> None:
    """Each compiled ref must resolve, in the step's recorded state, to the value
    the episode actually used."""
    for step in ep.steps:
        node = actions.get(step.node_id) or actions.get(_synth_id(step))
        if node is None:
            continue
        recorded = step.arguments or {}
        # A compiled ref argument the step has no recorded value for cannot be
        # judged; absence of evidence is unknown, never a silent skip.
        for arg, spec in node.arguments.items():
            if arg in recorded:
                continue
            if isinstance(spec, dict) and "ref" in spec:
                report.obligations.append(_ref_obligation(
                    ep, node, arg, spec["ref"], None, UNKNOWN,
                    reason="argument not recorded in this step", phase=phase))
        for arg, value in recorded.items():
            spec = node.arguments.get(arg)
            if not (isinstance(spec, dict) and "ref" in spec):
                continue
            resolved = resolve_path(spec["ref"], step.state_before)
            # A declared caller input is supplied at run time; if the capture did
            # not record it, that is absence of evidence, not a mismatch.
            if resolved is EXPR_MISSING and _ref_root(spec["ref"]) in inputs:
                report.obligations.append(_ref_obligation(
                    ep, node, arg, spec["ref"], value, UNKNOWN,
                    reason="value supplied at run time, not in captured state",
                    phase=phase))
                continue
            # A dynamic ref over a model-produced index is not replayable when the
            # host trace never recorded the decision (P35, D1).
            if resolved is EXPR_MISSING and _depends_on_model_index(spec["ref"], model_indices):
                report.obligations.append(_ref_obligation(
                    ep, node, arg, spec["ref"], value, UNKNOWN,
                    reason="model index not in capture", phase=phase))
                continue
            if resolved is EXPR_MISSING or resolved != value:
                report.obligations.append(_ref_obligation(
                    ep, node, arg, spec["ref"], value, FAIL,
                    reason=_mismatch_reason(resolved, value), phase=phase))
            else:
                report.obligations.append(_ref_obligation(
                    ep, node, arg, spec["ref"], value, PASS, phase=phase))


def _ref_root(path: str) -> str:
    """The blackboard key a ref starts from, e.g. `orders` for orders[0].id."""
    return path.split(".", 1)[0].split("[", 1)[0]

def _ref_obligation(ep: NormEpisode, node: IRAction, arg: str, source: str,
                    expected: Any, result: str, *, phase: str,
                    reason: str = "") -> Obligation:
    return Obligation(
        episode_id=ep.episode_id, phase=phase, kind="ref", node=node.id,
        consumer=f"{node.tool}.{arg}", source=source,
        expected=_sanitize(expected), result=result, reason=reason)


def _mismatch_reason(resolved: Any, value: Any) -> str:
    if resolved is EXPR_MISSING:
        return f"did not resolve; recorded {_sanitize(value)}"
    return f"resolved {_sanitize(resolved)} != recorded {_sanitize(value)}"


def _sanitize(value: Any) -> Any:
    """Never put a large or secret-looking value into diagnostics."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        text = repr(value)
        return text if len(text) <= 60 else text[:57] + "..."
    return f"<{type(value).__name__}>"


def _record_absent_actions(ep: NormEpisode, actions: dict[str, IRAction],
                           excused: set[str | None], report: VerificationReport,
                           phase: str) -> None:
    """A compiled action with no matching step is a coverage gap, not a silent
    skip. An action excused by a correct guard refusal is already accounted for
    as not-applicable, so it is not repeated here."""
    seen = {step.node_id for step in ep.steps} | {_synth_id(step) for step in ep.steps}
    for node_id, node in actions.items():
        if node_id in seen or node_id in excused:
            continue
        report.obligations.append(Obligation(
            episode_id=ep.episode_id, phase=phase, kind="action", node=node_id,
            consumer=node.tool, expected="action occurred",
            result=UNKNOWN, reason="action absent from episode",
            criticality="coverage"))


def _guard_state(ep: NormEpisode, state: dict[str, Any]) -> dict[str, Any]:
    """The state a guard is judged against: caller inputs, then recorded writes.

    A guard learned from a caller-chosen branch reads an episode input (`status`),
    which `NormStep.state_before` does not carry — it starts from the store results
    only. The runtime blackboard starts with the run inputs, so the same layering
    must be used here or a correct guard looks false at replay time. Store results
    win over inputs, matching runtime write precedence.
    """
    if not ep.inputs:
        return state
    return {**ep.inputs, **state}


def _replay_guards(ep: NormEpisode, guards: list[tuple[IRGuard, str | None]],
                   report: VerificationReport, phase: str,
                   *, scopes: dict[str, list[str]] | None = None,
                   ) -> set[str | None]:
    """A guard is judged where its protected action runs (E06).

    * the guarded action ran in this episode -> evaluate on the state *before* it;
    * the episode ended without the action and the guard is false at the end ->
      a correct refusal: not applicable;
    * evidence missing (no state, or a failed episode with no branch) -> unknown.
    """
    excused: set[str | None] = set()
    if not guards:
        return excused
    nodes = ep.steps
    final_state = _guard_state(ep, nodes[-1].state_before if nodes else {})
    for guard, controlled in guards:
        action_step = _find_step(ep, controlled)
        if action_step is not None:
            state = _guard_state(ep, action_step.state_before)
            result, observed = _judge_guard(guard, state)
            report.obligations.append(_guard_obligation(
                ep, guard, controlled, result, observed, phase=phase))
            continue
        if not nodes:
            report.obligations.append(_guard_obligation(
                ep, guard, controlled, UNKNOWN, None,
                reason="no recorded steps", phase=phase))
            continue
        held, _ = _judge_guard(guard, final_state)
        if controlled is None:
            # A guard that controls no action cannot excuse anything; if it is
            # false in a successful episode the policy would have rejected a run
            # that actually succeeded (the mutation case, P31).
            result = FAIL if (held == FAIL and ep.success) else UNKNOWN
            report.obligations.append(_guard_obligation(
                ep, guard, controlled, result, None,
                reason="guard controls no action" if result == FAIL
                else "no branch evidence", phase=phase))
        elif ep.success and held == PASS:
            # the action did not run although the guard permits it
            report.obligations.append(_guard_obligation(
                ep, guard, controlled, UNKNOWN, None,
                reason="guarded action absent although guard holds", phase=phase))
        elif held == FAIL and ep.success:
            # refusal on a denied state: the obligation did not apply, and every
            # action the guard fences is excused with it.
            report.obligations.append(_guard_obligation(
                ep, guard, controlled, NA, None,
                reason="correct refusal; action not reached", phase=phase))
            excused.add(controlled)
            if guard.id:
                excused.update((scopes or {}).get(guard.id, []))
        else:
            report.obligations.append(_guard_obligation(
                ep, guard, controlled, UNKNOWN, None,
                reason="no branch evidence", phase=phase))
    return excused


def _judge_guard(guard: IRGuard, state: dict[str, Any]) -> tuple[str, bool | None]:
    try:
        held = bool(evaluate(guard.expression, state))
    except Exception:  # noqa: BLE001 - a guard that raises is a defect
        return FAIL, None
    return (PASS if held else FAIL), held


def _guard_obligation(ep: NormEpisode, guard: IRGuard, consumer: str | None,
                      result: str, observed: bool | None, *, phase: str,
                      reason: str = "") -> Obligation:
    return Obligation(
        episode_id=ep.episode_id, phase=phase, kind="guard", node=guard.id,
        consumer=consumer, source=_expr_label(guard.expression),
        expected="holds before protected action", observed=observed,
        result=result, reason=reason)


def _expr_label(expression: Any) -> str:
    try:
        return str(expression)
    except Exception:  # noqa: BLE001
        return "<expression>"


def _find_step(ep: NormEpisode, action_id: str | None):
    if action_id is None:
        return None
    for step in ep.steps:
        if step.node_id == action_id or _synth_id(step) == action_id:
            return step
    return None


def promote_replay_verified(compiled: CompiledBehavior, report: VerificationReport) -> None:
    """When replay is fully clean, lift each compiled node's provenance to E4
    (replay-verified). Disabled by P16 — replay must not upgrade grades."""
    return


def split_episodes(episodes: list[NormEpisode],
                   held_out_fraction: float = 0.33) -> tuple[list[NormEpisode], list[NormEpisode]]:
    """P33: deterministic train/held-out split by hashing the episode id.

    Same episodes -> same split, on any machine and in any order (the split is
    a pure function of episode ids, not of list order or of Python's salted
    `hash`). Held-out episodes are never used for mining or staticization; they
    exist so replay can be measured out-of-sample.

    NOT a blind benchmark split. Two ids carrying the same payload can land on
    opposite sides (E07), so this is only a *historical replay partition*. For a
    train/dev/final split that claims to be blind, use
    `jdsl_harness.eval.split.validate_split` (which rejects exactly this leak)
    plus `freeze` for the manifest.
    """
    if not 0 < held_out_fraction < 1:
        raise ValueError("held_out_fraction must be between 0 and 1 (exclusive)")
    train: list[NormEpisode] = []
    held_out: list[NormEpisode] = []
    threshold = held_out_fraction * 0xFF
    for ep in episodes:
        digest = hashlib.sha256(ep.episode_id.encode("utf-8")).digest()
        (held_out if digest[0] <= threshold else train).append(ep)
    return train, held_out


def _depends_on_model_index(ref: str, model_indices: set[str]) -> bool:
    """True when a ref path uses a residual output as an index, e.g.
    `orders[$selected_index].id`. Such a ref cannot be replayed from a host trace
    that never recorded the model decision (P35, D1)."""
    for name in model_indices:
        if f"${name}]" in ref:
            return True
    return False


def _synth_id(step) -> str:
    from jdsl_harness.compiler.normalize import synth_node_id
    return synth_node_id(step.logical_tool, step.index)


__all__ = [
    "Obligation", "VerificationReport", "verify", "promote_replay_verified",
    "split_episodes", "PASS", "FAIL", "UNKNOWN", "NA",
]


def _joint_replay(compiled, ep, report, phase):
    """Replay a fork against its observed path, including nested argument leaves."""
    from jdsl.ir.schema import IRSelector
    from jdsl_harness.compiler.recovery import stable

    state = dict(ep.inputs)
    pos = 0

    def check(kind,node,ok,source=None):
        report.obligations.append(Obligation(ep.episode_id,phase,kind,node.id,source=source,
                                  result=PASS if ok else FAIL,reason="" if ok else "trace mismatch"))

    def compare(node,spec,value):
        if "object" in spec:
            children=spec["object"]
            if not isinstance(value,dict) or children.keys()!=value.keys():
                check("action",node,False)
                return
            for k,item in children.items():
                compare(node,item,value[k])
        elif "ref" in spec:
            resolved=resolve_path(spec["ref"],state)
            check("ref",node,resolved is not EXPR_MISSING and stable(resolved)==stable(value),spec["ref"])
        else:
            check("action",node,"const" in spec and stable(spec["const"])==stable(value))

    def visit(node):
        nonlocal pos
        if isinstance(node,IRSequence):
            for child in node.children_:
                visit(child)
        elif isinstance(node,IRSelector):
            selected=[]
            for arm in node.children_:
                guard=arm.children_[0]
                if not isinstance(guard, IRGuard):
                    check("structure",arm,False)
                    return
                matched=evaluate(guard.expression,state)
                taken=pos<len(ep.steps) and ep.steps[pos].logical_tool==arm.children_[1].tool
                check("guard",guard,matched==taken,stable(guard.expression))
                if matched:
                    selected.append(arm)
            check("structure",node,len(selected)==1)
            if len(selected)==1:
                for child in selected[0].children_[1:]:
                    visit(child)
        elif isinstance(node,IRAction) and pos<len(ep.steps):
            step=ep.steps[pos]
            pos+=1
            ok=step.ok and node.tool==step.logical_tool and node.arguments.keys()==step.arguments.keys()
            check("action",node,ok)
            if ok:
                for k,spec in node.arguments.items():
                    compare(node,spec,step.arguments[k])
                state[node.store]=step.result
        else:
            check("structure",node,False)
    visit(compiled.ir.root)
    check("structure",compiled.ir.root,pos==len(ep.steps) and ep.success and ep.finished)
