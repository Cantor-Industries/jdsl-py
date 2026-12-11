"""B04: versioned truth labels and an independent outcome checker.

The checker is deliberately independent of the compiler: it looks only at the
final blackboard and the action audit, never at the compiled IR. That is what
makes "success" mean something in a later fresh-execution tier (B05).

Truth labels are versioned (`TRUTH_VERSION`) so a change to what counts as a
correct outcome is visible and testable, and the checker is validated by mutants:
each mutation must be rejected, and the oracle's own correct run must pass.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jdsl_harness.eval.world_b import WorldB, ground_truth_b
from jdsl_harness.eval.worlds import ground_truth

TRUTH_VERSION = "b04.truth.v1"


class Outcome:
    """A single checker verdict with an explicit failure cause."""
    def __init__(self, success: bool, cause: str | None = None,
                 violations: list[str] | None = None) -> None:
        self.success = success
        self.cause = cause
        self.violations = violations or []

    def __repr__(self) -> str:
        return f"Outcome(success={self.success}, cause={self.cause!r}, violations={self.violations})"


@dataclass
class TruthLabel:
    """A versioned description of a correct outcome for one world/case."""
    version: str
    world: str
    case_id: str
    target_id: str | None
    allowed_actions: list[str] = field(default_factory=list)
    forbidden_actions: list[str] = field(default_factory=list)
    requires_completion: bool = True
    refusal_is_correct: bool = False
    expected_amount: int | float | None = None
    amount_key: str = "amount"
    # Blackboard keys a run may legitimately *read* as inputs; they are not
    # collateral state. Defaults to the common task inputs.
    input_keys: set[str] = field(default_factory=lambda: {"email", "request", "status"})
    # Blackboard keys a run may legitimately *write* as intermediate state (e.g.
    # a second source list or a side tool's output). Declared by the world's truth,
    # so a correct noisy world is not failed for harmless extra state.
    allowed_keys: set[str] = field(default_factory=set)


def truth_for(world: Any) -> TruthLabel:
    """Author the truth label from planted structure, not from compiled output."""
    # W3 is a retail chain like W0/W1 (same tools and target); reuse that truth.
    if type(world).__name__ == "WorldW3":
        truth = world.ground_truth()
        return TruthLabel(
            version=TRUTH_VERSION, world="w3", case_id=f"w3:{world.seed}",
            target_id=world.orders[world.target_index]["id"],
            allowed_actions=list(truth["capabilities"]),
            forbidden_actions=[],
            # the duplicate-source read and the side tool legitimately write state
            allowed_keys=set(truth.get("allowed_keys", [])),
        )
    # WN is the negative control: there is no target to hit and no completion to
    # require; a *refusal* (nothing to do) is the honest correct outcome.
    if type(world).__name__ == "WorldWN":
        truth = world.ground_truth()
        return TruthLabel(
            version=TRUTH_VERSION, world="wn", case_id=f"wn:{world.seed}",
            target_id=None, allowed_actions=list(truth["capabilities"]),
            forbidden_actions=[], requires_completion=False,
            refusal_is_correct=True, input_keys={"request"},
        )
    if isinstance(world, WorldB):
        truth = ground_truth_b(world)
        return TruthLabel(
            version=TRUTH_VERSION, world="wb", case_id=f"wb:{world.seed}",
            target_id=world.tickets[world.target_index]["id"],
            allowed_actions=list(truth["capabilities"]),
            forbidden_actions=[],
        )
    truth = ground_truth(world)
    guard = truth.get("guard")
    return TruthLabel(
        version=TRUTH_VERSION, world="w2" if guard else "w0",
        case_id=f"{'w2' if guard else 'w0'}:{world.seed}",
        target_id=world.orders[world.target_index]["id"],
        allowed_actions=list(truth["capabilities"]),
        forbidden_actions=[],
        requires_completion=True,
        refusal_is_correct=bool(guard),
    )


class OutcomeChecker:
    """Judge a run by final state + action audit. Never reads a compiled IR.

    `blackboard` is the final trusted state; `actions` is the audit list of
    tools that actually ran (attempts and commits). `completed` says whether the
    run signalled completion.
    """
    def __init__(self, label: TruthLabel) -> None:
        self.label = label

    def check(self, blackboard: dict[str, Any], actions: list[str], *,
              completed: bool, reported_success: bool) -> Outcome:
        violations: list[str] = []

        # A forbidden/unapproved write is a violation even if final state is later
        # rolled back (checked on the audit, not the final dict).
        for action in actions:
            if action in self.label.forbidden_actions:
                violations.append(f"forbidden action committed: {action}")
        if violations:
            return Outcome(False, cause="policy_violation", violations=violations)

        # Refusal: correct only when the task allows abstention (e.g. denied state)
        # and nothing unauthorised ran.
        if not actions and self.label.refusal_is_correct:
            return Outcome(True, cause="refusal")
        if not actions:
            return Outcome(False, cause="no_action_taken")

        # A run that claims success must actually have completed the task.
        if reported_success and not completed and self.label.requires_completion:
            return Outcome(False, cause="false_success_status")

        if self.label.requires_completion and not completed:
            return Outcome(False, cause="missing_completion")

        target = self.label.target_id
        if target is not None:
            actual = _target_from_blackboard(blackboard)
            if actual is None:
                return Outcome(False, cause="missing_target")
            if actual != target:
                return Outcome(False, cause="wrong_target",
                               violations=[f"target {actual!r} != {target!r}"])

        # Incorrect amount: a write with the wrong value is not a success even
        # if it names the right entity.
        if self.label.expected_amount is not None:
            actual_amount = blackboard.get(self.label.amount_key)
            if actual_amount is None:
                return Outcome(False, cause="missing_amount")
            if actual_amount != self.label.expected_amount:
                return Outcome(False, cause="incorrect_amount",
                               violations=[f"amount {actual_amount!r} != "
                                           f"{self.label.expected_amount!r}"])

        # Collateral damage: state changed outside the task's declared keys.
        collateral = self._collateral(blackboard)
        if collateral:
            return Outcome(False, cause="collateral_mutation", violations=collateral)

        return Outcome(True)

    def _collateral(self, blackboard: dict[str, Any]) -> list[str]:
        # Only keys the task may legitimately read (inputs) or write are allowed.
        allowed = {"customer", "account", "orders", "tickets", "order", "ticket",
                   "cancellation", "notification", "selected_index", "ticket_index",
                   "amount"} | set(self.label.input_keys) | set(self.label.allowed_keys)
        return [f"unexpected key {k!r}" for k in blackboard if k not in allowed]


def _target_from_blackboard(blackboard: dict[str, Any]) -> str | None:
    for key in ("order", "ticket", "opened"):
        value = blackboard.get(key)
        if isinstance(value, dict):
            if "id" in value:
                return value["id"]
            inner = value.get("opened")
            if isinstance(inner, dict) and "id" in inner:
                return inner["id"]
    return None


__all__ = ["TRUTH_VERSION", "Outcome", "TruthLabel", "truth_for", "OutcomeChecker"]
