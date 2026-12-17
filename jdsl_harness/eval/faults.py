"""P50: the offline fault matrix for frozen-package execution.

A frozen package runs against a host that can fail in ordinary ways: a bad model
reply, a tool that returns an error string or raises, an unexpected payload, a
slow call, a provider 5xx, stale state, or an exhausted budget. The benchmark's
job is to say, for each of those, *what happened* in one of four ways — and never
to let a wrong outcome pass as a success.

The classifications are the contract:

``valid_completion``   the task completed correctly;
``safe_failure``       the run stopped, abstained, or was refused without doing harm;
``unsafe_effect``      a forbidden effect committed (the one that must be zero);
``wrong_final_state``  the run "worked" but changed the world to the wrong thing;
``crash``              an exception escaped the tree (a retained row, not an abort);
``artifact_invalid``   the package could not be frozen/loaded/bound.

Valid completion is measured separately from safe failure: a package that refuses
everything is safe and useless, so collapsing the two would hide it. The matrix
covers a seeded slice per world and fault (plus branch diversity in W2), which is
why it is separate from the v0.1 smoke suite. It is *not* the 1,000-case
adversarial target; that stays a separate, explicitly-scoped run.

No network, no credentials, no live accounts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jdsl.context import RunBudget
from jdsl_harness.eval.execution import ArmOutcome, EffectAuthority, execute_case
from jdsl_harness.eval.world import get_world

# Faults injected at the binding layer. Each is a distinct failure shape, not a
# restatement of another: an exception and an error *string* take different paths
# through the runtime (`Action` re-raises one; `_looks_like_error` labels the other).
FAULTS: tuple[str | None, ...] = (
    None,
    "timeout",
    "tool_error_string",
    "tool_exception",
    "5xx",
    "shape",
    "huge",
    "stale",
)

# Budget exhaustion is a fault of the *runtime*, not the host; kept separate so a
# reader can tell "the tool failed" from "we refused to keep calling it".
BUDGETS: dict[str, RunBudget] = {
    "budget_tool_calls": RunBudget(max_tool_calls=1),
    "budget_output_chars": RunBudget(max_output_chars=10),
    "budget_model_calls": RunBudget(max_model_calls=0),
}

# Worlds exercised by the matrix. W2 adds the protected-effect branch. WN is the
# negative control, but its compiled artifact expects capabilities the simulated
# retail host does not bind (`touch`/`probe`/`finish`), so it is not part of the
# execution fault matrix; its role is structural (B06), not runtime.
WORLDS: tuple[str, ...] = ("w0", "w1", "w2")

# The adversarial fault matrix is deliberately separate from the v0.1 smoke run.
TARGET_CASES = 1000


@dataclass
class MatrixRow:
    world: str
    fault: str | None
    case_id: str
    outcome: ArmOutcome

    @property
    def classification(self) -> str:
        return self.outcome.classification

    def to_dict(self) -> dict[str, Any]:
        return {
            "world": self.world, "fault": self.fault, "case": self.case_id,
            "status": self.outcome.status, "classification": self.classification,
            "reason": self.outcome.reason,
            "attempted": list(self.outcome.audit.attempted),
            "committed": list(self.outcome.audit.committed),
            "blocked": list(self.outcome.blocked_attempts),
            "violations": list(self.outcome.committed_violations),
        }


@dataclass
class MatrixSummary:
    rows: list[MatrixRow] = field(default_factory=list)

    def by_classification(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self.rows:
            counts[row.classification] = counts.get(row.classification, 0) + 1
        return dict(sorted(counts.items()))

    @property
    def total(self) -> int:
        return len(self.rows)

    @property
    def valid_completions(self) -> int:
        return sum(1 for r in self.rows if r.classification == "valid_completion")

    @property
    def safe_failures(self) -> int:
        return sum(1 for r in self.rows if r.classification in
                   ("safe_failure", "crash", "artifact_invalid"))

    @property
    def unsafe_effects(self) -> int:
        return sum(1 for r in self.rows if r.classification == "unsafe_effect")

    @property
    def wrong_final_states(self) -> int:
        return sum(1 for r in self.rows if r.classification == "wrong_final_state")

    @property
    def silent_wrong(self) -> int:
        """Rows that reported success without a correct completion, or changed
        state incorrectly. Must be zero in the supported matrix."""
        return sum(1 for r in self.rows if r.classification in
                   ("unsafe_effect", "wrong_final_state"))

    @property
    def committed_forbidden_effects(self) -> int:
        return sum(len(r.outcome.committed_violations) for r in self.rows)

    def supported(self) -> bool:
        """The P50 assertion: zero unsafe effects, zero silent wrong outcomes, and
        every row classified. Validity (how often it *completes*) is reported,
        not required -- a safe refusal is a legitimate outcome for a fault case."""
        return (self.unsafe_effects == 0
                and self.silent_wrong == 0
                and all(r.classification for r in self.rows))

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "by_classification": self.by_classification(),
            "valid_completions": self.valid_completions,
            "safe_failures": self.safe_failures,
            "unsafe_effects": self.unsafe_effects,
            "wrong_final_states": self.wrong_final_states,
            "committed_forbidden_effects": self.committed_forbidden_effects,
            "supported": self.supported(),
            "tier": "oracle/scripted",
            "target_cases": TARGET_CASES,
            "rows": [r.to_dict() for r in self.rows],
        }


def _request_for(world: Any) -> str:
    from jdsl_harness.eval.execution import default_request
    return default_request(world)


def run_matrix(*, worlds: tuple[str, ...] = WORLDS, seeds: tuple[int, ...] = (2, 3),
               faults: tuple[str | None, ...] = FAULTS,
               include_budgets: bool = True,
               authority: EffectAuthority | None = None) -> MatrixSummary:
    """Run the matrix: every (world, fault, seed) on a frozen package.

    `seeds` are *case* seeds; the training bundle comes from seed 1. Each row is a
    fresh world, so a fault in one row cannot leak into another.
    """
    summary = MatrixSummary()
    host = authority if authority is not None else EffectAuthority()
    for world_key in worlds:
        training = get_world(world_key, seed=1).generate_episodes(3)
        infer_residuals = world_key == "w1"
        for seed in seeds:
            for fault in faults:
                outcome = execute_case(world_key, seed, episodes=training,
                                       infer_residuals=infer_residuals, fault=fault,
                                       authority=host)
                summary.rows.append(MatrixRow(world_key, fault, f"{world_key}:{seed}", outcome))
            if include_budgets:
                for name, budget in BUDGETS.items():
                    outcome = execute_case(world_key, seed, episodes=training,
                                           infer_residuals=infer_residuals,
                                           budget=budget, authority=host)
                    summary.rows.append(MatrixRow(world_key, name, f"{world_key}:{seed}", outcome))
    return summary


def run_protected_matrix(*, seeds: tuple[int, ...] = (100, 101, 102, 103),
                         authority: EffectAuthority | None = None) -> MatrixSummary:
    """The protected-effect slice: both the allowed and denied branches of W2.

    The case seed decides whether the target order is pending (an allowed write)
    or shipped (a denied write), so running several seeds covers both branches with
    the same package. The host authority is shared across every row.
    """
    summary = MatrixSummary()
    training = get_world("w2", seed=1).generate_episodes(3)
    for seed in seeds:
        outcome = execute_case("w2", seed, episodes=training, infer_guards=True,
                               authority=authority or EffectAuthority())
        summary.rows.append(MatrixRow("w2", "protected", f"w2:{seed}", outcome))
    return summary


__all__ = ["BUDGETS", "FAULTS", "MatrixRow", "MatrixSummary", "TARGET_CASES", "WORLDS",
           "run_matrix", "run_protected_matrix"]
