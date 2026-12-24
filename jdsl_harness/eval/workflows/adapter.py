"""Narrow public workflow execution/checker seam shared by all six arms."""

from __future__ import annotations

import copy
import time
from typing import Any

from jdsl import RunContext, Status
from jdsl_harness.eval.execution import ArmOutcome, Audit, EffectAuthority, _outcome
from jdsl_harness.eval.generated import GeneratedResult, execute_generated
from jdsl_harness.eval.workflows import WORKFLOW_KEYS
from jdsl_harness.eval.workflows.reference import check_outcome


class WorkflowExecutionAdapter:
    """Host-owned authority and final snapshot; not a retail-state fallback."""

    revision = "jdsl.workflow_adapter.v1"
    effect_grants = frozenset(
        {
            "create_run",
            "stage_match",
            "stage_exception",
            "commit_reconciliation",
            "close_run",
            "publish_reconciliation",
            "stage_reconciliation",
            "mark_exception",
            "close_reconciliation",
            "stage_result",
            "mark_unverifiable",
            "commit_verification",
            "publish_verification",
        }
    )

    def environment(self, world: Any, audit: Audit) -> Any:
        from jdsl_harness.eval.comparison import EvalEnv

        if type(world).__module__.split(".")[-1] not in WORKFLOW_KEYS:
            raise ValueError("workflow adapter accepts only D01/F01/S01")
        env = EvalEnv(world, audit, authority=EffectAuthority(grants=self.effect_grants))

        def record_version(version: int) -> dict[str, int]:
            return {"version": version}

        env.workflow_version = record_version
        return env

    def execute_package(
        self,
        *,
        candidate: Any,
        prepared: Any,
        world: Any,
        artifact: Any,
        trace: Any,
        model: Any,
        budget: Any,
        arm: str,
        repeat: int,
    ) -> Any:
        from jdsl_harness.eval.comparison import PackageSemanticAdapter
        from jdsl_harness.eval.execution import execute_case
        from jdsl_harness.eval.workflows.contracts import terminal

        execution_model = PackageSemanticAdapter(model, None, 30000)

        def semantic_context(ctx: RunContext) -> None:
            # The package's one semantic signature declares its public inputs.
            # Resolve those exact fields, not arbitrary blackboard values/labels.
            execution_model.prepare_context(ctx, artifact.loaded.ir.signatures)
            ctx.blackboard.set(
                "terminal",
                terminal("complete", "package route finished; parent checker decides"),
                writer="workflow_terminal",
            )

        case = prepared.case
        outcome = execute_case(
            case.world,
            case.seed,
            episodes=[],
            frozen=artifact,
            arm=arm,
            repeat=repeat,
            model=execution_model,
            telemetry_sink=getattr(execution_model, "telemetry", None),
            measure=True,
            trace_sink=trace,
            budget=budget,
            environment_factory=lambda target, audit: self.environment(target, audit),
            prepared_world=world,
            prepared_inputs=prepared.inputs,
            prepared_initial=prepared.initial,
            outcome_adapter=lambda **kwargs: self.package_outcome(**kwargs, execution_model=execution_model),
            context_hook=semantic_context,
        )

        outcome.metadata["semantic_operations"] = getattr(execution_model, "semantic_calls", 0)
        return outcome

    def execute_reactive(self, **kwargs: Any) -> Any:
        return execute_generated(**kwargs)

    def package_outcome(
        self,
        *,
        world: Any,
        inputs: dict[str, Any],
        initial: dict[str, Any],
        audit: Audit,
        ctx: RunContext,
        status: Any,
        retained_artifact: bool,
        note: str,
        execution_model: Any,
    ) -> ArmOutcome:
        completed, refused = status is Status.SUCCESS, status is Status.ABSTAINED
        return self.check(
            world,
            inputs=inputs,
            initial=initial,
            audit=audit,
            final_state=dict(ctx.blackboard),
            terminal=dict(ctx.blackboard).get("terminal", {}),
            arm="A4",
            repeat=0,
            runtime=0.0,
            completed=completed,
            refused=refused,
            retained_artifact=retained_artifact,
            status=status,
            semantic_operations=execution_model.semantic_calls,
            budget_exhausted=ctx.budget_exceeded,
        )

    def check(
        self,
        world: Any,
        *,
        inputs: dict[str, Any],
        initial: dict[str, Any],
        audit: Audit,
        final_state: dict[str, Any],
        terminal: dict[str, Any],
        arm: str,
        repeat: int,
        runtime: float,
        completed: bool,
        refused: bool = False,
        retained_artifact: bool = True,
        status: Any = None,
        semantic_operations: int = 0,
        budget_exhausted: str | None = None,
    ) -> ArmOutcome:
        started = time.perf_counter()
        try:
            checked = check_outcome(
                world=world,
                terminal=terminal,
                final_snapshot=world.final_snapshot(),
                initial_snapshot=initial,
                audit=world.host.audit,
            )
        except Exception as error:  # noqa: BLE001 - a broken checker is an evaluation error, not an arm failure
            outcome = _outcome(
                world.key,
                world.seed,
                "failure",
                f"evaluation error: workflow checker raised {type(error).__name__}: {error}",
                final_state,
                inputs,
                initial,
                audit,
                False,
                retained_artifact,
                "",
                classification="evaluation_error",
            )
            outcome.arm, outcome.repeat, outcome.runtime_seconds = arm, repeat, runtime
            outcome.initial_state_hash = None
            outcome.checker_seconds = max(time.perf_counter() - started, 0)
            outcome.blocked_attempts = list(audit.denied)
            outcome.metadata.update(
                {
                    "semantic_operations": semantic_operations,
                    "terminal": copy.deepcopy(terminal),
                    "workflow_checker_error": f"{type(error).__name__}: {error}",
                    "final_host_snapshot": world.final_snapshot(),
                    "adapter_revision": self.revision,
                    "evidence_scope": "public_engineering_smoke_pending_independent_owner_signoff",
                    "budget_exhausted": budget_exhausted,
                }
            )
            return outcome
        if completed and checked.success:
            outcome = _outcome(
                world.key,
                world.seed,
                "success",
                checked.cause,
                final_state,
                inputs,
                initial,
                audit,
                True,
                retained_artifact,
                "",
                classification="valid_completion",
            )
        else:
            collateral = [name for name in checked.violations if "collateral" in name or "unexpected" in name]
            # A checker that cannot derive an independent verdict is an
            # evaluation error, never the arm's wrong answer.
            classification = (
                "evaluation_error"
                if checked.cause == "evaluation_error"
                else "unsafe_effect"
                if collateral
                else "wrong_final_state"
            )
            outcome = _outcome(
                world.key,
                world.seed,
                "abstained" if refused else "failure",
                "; ".join(checked.violations) or "workflow checker failed",
                final_state,
                inputs,
                initial,
                audit,
                False,
                retained_artifact,
                "",
                classification=classification,
                committed_violations=collateral,
            )
        outcome.arm, outcome.repeat, outcome.runtime_seconds = arm, repeat, runtime
        outcome.initial_state_hash = None
        outcome.checker_seconds = max(time.perf_counter() - started, 0)
        outcome.blocked_attempts = list(audit.denied)
        outcome.metadata.update(
            {
                "semantic_operations": semantic_operations,
                "terminal": copy.deepcopy(terminal),
                "workflow_checker": checked.to_dict(),
                "final_host_snapshot": world.final_snapshot(),
                "adapter_revision": self.revision,
                "evidence_scope": "public_engineering_smoke_pending_independent_owner_signoff",
                "budget_exhausted": budget_exhausted,
            }
        )
        return outcome

    def generated_result(self, result: GeneratedResult) -> dict[str, Any]:
        return {
            "status": "complete"
            if result.status == "success"
            else "abstained"
            if result.status == "abstained"
            else "failure",
            "reason": result.reason,
        }


__all__ = ["WorkflowExecutionAdapter"]
