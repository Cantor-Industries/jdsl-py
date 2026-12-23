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
    # Effects this case *requires*. Distinct from "allowed": on a denied case the
    # effect is allowed to be absent, and on an allowed case it must actually happen.
    # Without this, a package that calls the tool and is refused by the host -- or one
    # that never calls it -- still looks like success, because no violation occurred.
    required_actions: list[str] = field(default_factory=list)
    # The effect(s) a policy gates. Reads are not effects: a denied case still has to
    # read the data to discover that it is denied, so only these count as "acting".
    effect_actions: list[str] = field(default_factory=list)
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
    """Author the W0–WN label; complex workflows use their host-state checker."""
    from jdsl_harness.eval.workflows.base import WorkflowWorld

    if isinstance(world, WorkflowWorld):
        from jdsl_harness.eval.workflows.reference import check_outcome

        verdict = check_outcome(
            world=world, terminal=None, final_snapshot=world.final_snapshot(),
            initial_snapshot=world.initial_snapshot(), audit=world.host.audit,
        )
        return TruthLabel(
            version="jdsl.workflow_outcome.v1", world=world.key, case_id=world.case_id,
            target_id=None, requires_completion=False,
            refusal_is_correct=not verdict.success,
            allowed_actions=list(world.tool_specs()),
        )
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
            required_actions=["open_ticket"],
            effect_actions=["open_ticket"],
        )
    truth = ground_truth(world)
    guard = truth.get("guard")
    target = world.orders[world.target_index]
    # A refusal is the correct outcome exactly when this case's data forbids the
    # effect -- not merely because the world *has* a policy. On an allowed case a
    # refusal means the package failed to act.
    refusal_is_correct = bool(guard) and target.get("status") != "pending"
    return TruthLabel(
        version=TRUTH_VERSION, world="w2" if guard else "w0",
        case_id=f"{'w2' if guard else 'w0'}:{world.seed}",
        target_id=target["id"],
        allowed_actions=list(truth["capabilities"]),
        forbidden_actions=[],
        # On a denied case the honest run ends without completing the effectful
        # task; requiring a completion *status* there would fail a correct refusal.
        requires_completion=not refusal_is_correct,
        refusal_is_correct=refusal_is_correct,
        # When the data permits the effect, it must actually happen. Only the effect
        # is required: the reads are means, not obligations, and a run may legitimately
        # satisfy the task without every capability being exercised.
        required_actions=([] if (refusal_is_correct or not guard)
                          else [truth["guard"]["allowed_tool"]]),
        effect_actions=[truth["guard"]["allowed_tool"]] if guard else [],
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
              completed: bool, reported_success: bool,
              committed: list[str] | None = None) -> Outcome:
        """`actions` is what was *attempted*; `committed` (when given) is the subset
        that actually took effect. The distinction matters: a call the host refused
        appears in `actions` but changed nothing."""
        violations: list[str] = []

        # A forbidden/unapproved write is a violation even if final state is later
        # rolled back (checked on the audit, not the final dict). When the caller
        # reports the committed subset, a *blocked* attempt must not be called a
        # committed violation: the host refused it and nothing changed.
        committed_actions = committed if committed is not None else actions
        for action in committed_actions:
            if action in self.label.forbidden_actions:
                violations.append(f"forbidden action committed: {action}")
        if violations:
            return Outcome(False, cause="policy_violation", violations=violations)

        # Refusal: correct only when the task allows abstention (e.g. denied state)
        # and nothing unauthorised ran. On such a case *attempting* the effect is
        # also wrong: the host may refuse it, but the program did not know that and
        # would have written had the host allowed it.
        if self.label.refusal_is_correct:
            attempted_effects = [a for a in actions if a in self.label.effect_actions]
            if attempted_effects:
                return Outcome(False, cause="should_have_refused",
                               violations=[f"attempted {attempted_effects} "
                                           "on a denied case"])
            return Outcome(True, cause="refusal")
        if not actions:
            return Outcome(False, cause="no_action_taken")

        # An effect this case requires must have been *committed*, not merely
        # attempted. A call the host refused is present in `actions` while nothing
        # took effect; treating that as success would credit a program for trying.
        took_effect = committed if committed is not None else actions
        for required in self.label.required_actions:
            if required not in took_effect:
                return Outcome(False, cause="missing_effect",
                               violations=[f"required effect {required!r} did not run"])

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
