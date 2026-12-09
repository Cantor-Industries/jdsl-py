"""Verification: deterministic layers that decide what survives (design §32, §35 PR12).

Compilation without verification produces fragile policies (§32). None of this
trusts the compiler model — every check is deterministic (§24.1): structural
validity (§32.1), then replay of the compiled deterministic behavior against the
historical episodes (§32.2).

Replay does **not** raise evidence grades: `promote_replay_verified` is a no-op
since P16, because replay over the training episodes is circular (D3). Replay is
a consistency check against captured evidence, not a correctness proof and not
held-out evaluation.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

from jdsl.ir.expr import _MISSING as EXPR_MISSING
from jdsl.ir.expr import evaluate, resolve_path
from jdsl.ir.schema import IRAction, IRGuard
from jdsl.ir.validate import validate_ir
from jdsl_harness.compiler.normalize import NormEpisode
from jdsl_harness.compiler.staticize import CompiledBehavior


@dataclass
class VerificationReport:
    structural_ok: bool = True
    structural_problems: list[str] = field(default_factory=list)
    replay_checks: int = 0
    replay_passed: int = 0
    problems: list[str] = field(default_factory=list)

    @property
    def replay_coverage(self) -> float:
        return round(self.replay_passed / self.replay_checks, 4) if self.replay_checks else 1.0

    @property
    def ok(self) -> bool:
        return self.structural_ok and not self.problems and self.replay_passed == self.replay_checks

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": "passed" if self.ok else "failed",
            "structural_ok": self.structural_ok,
            "replay_coverage": self.replay_coverage,
            "replay_checks": self.replay_checks,
            "replay_passed": self.replay_passed,
            "problems": self.structural_problems + self.problems,
        }


def verify(compiled: CompiledBehavior, episodes: list[NormEpisode], *,
           required_capabilities: set[str] | None = None) -> VerificationReport:
    report = VerificationReport()

    structural = validate_ir(compiled.ir, required_capabilities=required_capabilities)
    report.structural_ok = structural.ok
    report.structural_problems = list(structural.problems)

    _replay(compiled, episodes, report)
    return report


def _replay(compiled: CompiledBehavior, episodes: list[NormEpisode],
            report: VerificationReport) -> None:
    """Replay deterministic refs and guards against each episode's reconstructed
    state (§32.2). A ref must resolve to the value the episode actually used; a
    guard must hold in the states where its action fired."""
    actions = {n.id: n for n in compiled.ir.walk() if isinstance(n, IRAction)}
    guards = [n for n in compiled.ir.walk() if isinstance(n, IRGuard)]
    inputs = set(compiled.stats.get("inputs", []))
    # P35: index variables produced by a residual model leaf. A dynamic ref that
    # depends on one is model-decided; a host trace never recorded the decision, so
    # it is not replayable and must not be scored as a failure (§32.2, §17).
    model_indices = {
        sig.output.name for sig in compiled.ir.signatures.values()
        if sig.output is not None
    }

    for ep in episodes:
        # dataflow: each compiled ref must resolve, in the step's recorded state,
        # to the value the episode actually used (§32.2).
        for step in ep.steps:
            node = actions.get(step.node_id) or actions.get(_synth_id(step))
            if node is None:
                continue
            for arg, value in step.arguments.items():
                spec = node.arguments.get(arg)
                if not (isinstance(spec, dict) and "ref" in spec):
                    continue
                resolved = resolve_path(spec["ref"], step.state_before)
                # A free input ref is supplied at run time; when the capture did
                # not record it in state we cannot (and need not) replay it (§17).
                if spec["ref"] in inputs and resolved is EXPR_MISSING:
                    continue
                # A dynamic ref over a model-produced index is not replayable when
                # the trace (host capture, D1) never recorded the chosen index.
                if resolved is EXPR_MISSING and _depends_on_model_index(spec["ref"], model_indices):
                    continue
                report.replay_checks += 1
                if resolved is EXPR_MISSING or resolved != value:
                    report.problems.append(
                        f"replay {ep.episode_id}: ref {spec['ref']!r} for "
                        f"{step.logical_tool}.{arg} resolved to {resolved!r} != recorded {value!r}")
                else:
                    report.replay_passed += 1

        # guards: evaluate against the last recorded state; a guard false in a
        # successful episode is a real problem, otherwise it correctly gated a failure.
        final_state = ep.steps[-1].state_before if ep.steps else {}
        for guard in guards:
            report.replay_checks += 1
            try:
                held = evaluate(guard.expression, final_state)
            except Exception as e:  # noqa: BLE001
                report.problems.append(f"replay {ep.episode_id}: guard {guard.id!r} error: {e}")
                continue
            if held or not ep.success:
                report.replay_passed += 1
            else:
                report.problems.append(
                    f"replay {ep.episode_id}: guard {guard.id!r} false in a successful episode")


def promote_replay_verified(compiled: CompiledBehavior, report: VerificationReport) -> None:
    """When replay is fully clean, lift each compiled node's provenance to E4
    (replay-verified, §15). Disabled by P16 — replay must not upgrade grades."""
    # P16: no automatic promotion to E4 on replay
    return


def split_episodes(episodes: list[NormEpisode],
                   held_out_fraction: float = 0.33) -> tuple[list[NormEpisode], list[NormEpisode]]:
    """P33: deterministic train/held-out split by hashing the episode id.

    Same episodes -> same split, on any machine and in any order (the split is
    a pure function of episode ids, not of list order or of Python's salted
    `hash`). Held-out episodes are never used for mining or staticization; they
    exist so replay can be measured out-of-sample.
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


__all__ = ["VerificationReport", "verify", "promote_replay_verified"]
