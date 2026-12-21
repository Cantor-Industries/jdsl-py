"""B11 paired development comparisons, with honest unsupported rows.

A0/A1/A2 share the reactive tool agent, A4 is an explicitly authored frozen
package, A5 is generated Python in an isolated brokered process, and A8 is a
compiler-produced frozen package. Every arm gets an independent fresh world but
identical initial-state hashes, host authority, caller inputs, budgets and
outcome checker. Offline mocks validate infrastructure only.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import inspect
import json
import os
import platform
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from jdsl import RunBudget, RunContext, Status, ToolCall, tool
from jdsl.dsl import Tool
from jdsl.package import PackageError, load_package
from jdsl.telemetry import InferenceTelemetry
from jdsl.trace import EventKind, ListTraceSink, TraceEvent
from jdsl_harness.eval.checker import OutcomeChecker, truth_for
from jdsl_harness.eval.config import ExperimentConfig, ModelSpec
from jdsl_harness.eval.execution import (
    ArmOutcome,
    Audit,
    EffectAuthority,
    FrozenExecution,
    SimulatedEnv,
    _failure_class,
    _outcome,
    _tool_measurements,
    execute_case,
    freeze_execution,
    fresh_world,
    snapshot,
    snapshot_hash,
)
from jdsl_harness.eval.generated import GeneratedArtifact, execute_generated
from jdsl_harness.eval.metrics import CompilationCosts, summarize_inference
from jdsl_harness.eval.mock_arms import ReactiveMock
from jdsl_harness.eval.reporting import write_report

PRIMARY_ARMS = ("A0", "A1", "A2", "A4", "A5", "A8")
VARIANT_ARMS = ("literal_replay", "no_residual", "no_guard")
UNEXECUTED = "unexecuted"
ROW_SCHEMA = "jdsl.comparison_row.v1"


@dataclass(frozen=True)
class ComparisonCase:
    world: str
    seed: int
    request_override: str | None = None
    branch: str = "default"
    split: str = "dev"
    scenario_group_id: str | None = None

    @property
    def case_id(self) -> str:
        return f"{self.world}:{self.seed}"

    @property
    def group_id(self) -> str:
        return self.scenario_group_id or self.world

    def request(self, world: Any) -> str:
        if self.request_override is not None:
            return self.request_override
        if self.world == "wb":
            return f"open a ticket about issue {world.target_index}"
        if getattr(world, "residual_decision", False):
            return world.request_for()
        return f"cancel order {world.target_index}"


@dataclass(frozen=True)
class AttemptCase:
    case: ComparisonCase
    initial: dict[str, Any]
    inputs: dict[str, Any]


def prepare_case(case: ComparisonCase) -> AttemptCase:
    """Freeze public pairing data before an arm receives a mutable world."""
    world = fresh_world(case.world, case.seed)
    return AttemptCase(case, snapshot(world), {
        "email": f"case{case.seed}@x.com", "request": case.request(world)})


@dataclass(frozen=True)
class ComparisonFamily:
    family_id: str
    world: str
    cases: tuple[ComparisonCase, ...]
    training_seed: int = 1
    training_episodes: int = 3
    infer_residuals: bool = False
    infer_admissibility: bool = False
    infer_guards: bool = False
    authoritative_sop: str | None = None

    def __post_init__(self) -> None:
        if not self.cases or self.training_episodes < 1:
            raise ValueError("a comparison family needs cases and training evidence")
        ids = {case.case_id for case in self.cases}
        if len(ids) != len(self.cases):
            raise ValueError("a comparison family cannot contain duplicate case IDs")
        if any(case.world != self.world or case.split != "dev" for case in self.cases):
            raise ValueError("this runner accepts one world's public development cases per family")
        if any(case.seed == self.training_seed for case in self.cases):
            raise ValueError("held-out execution cases cannot reuse the training world seed")


class EvalEnv(SimulatedEnv):
    """Common declared host tool surface, independently audited for every arm."""

    def bindings(self, *, drop: str | None = None) -> dict[str, Callable]:
        names = self.world.ground_truth()["capabilities"]
        bindings = {name: getattr(self.world, name) for name in names if hasattr(self.world, name)}
        if drop:
            bindings.pop(drop, None)
        return {name: self._instrument(name, function) for name, function in bindings.items()}

    def _instrument(self, name: str, function: Callable) -> Callable:
        if name in {"lookup", "lookup_customer", "list_orders", "list_tickets", "get_order",
                    "sample", "side_read", "observe"}:
            @functools.wraps(function)
            def read(*args: Any, **kwargs: Any) -> Any:
                return self._read(name, function, args=args, kwargs=kwargs)
            return read

        @functools.wraps(function)
        def effect(*args: Any, **kwargs: Any) -> Any:
            self.audit.attempt(name, kwargs)
            try:
                if not self.ignore_policy:
                    allowed, reason = self.authority.permits(name, kwargs, self.world)
                    if self.deny_write:
                        allowed, reason = False, "host denied the write"
                    if not allowed:
                        self.audit.block(name, kwargs, reason)
                        result = {"refused": True, "reason": reason}
                        self.audit.finish(name, result=result)
                        return result
                if self.fault == "timeout":
                    raise TimeoutError(f"{name} timed out")
                if self.fault in {"tool_exception", "5xx"}:
                    raise ConnectionError(f"{name} failed")
                if self.fault == "tool_error_string":
                    result = f"Error: {name} failed upstream"
                    self.audit.finish(name, result=result)
                    return result
                result = function(*args, **kwargs)
                refused = result.get("refused", False) if isinstance(result, dict) else False
                if not refused:
                    self.audit.committed.append(name)
                    self.audit.detail.append({"tool": name, "arguments": dict(kwargs), "effect": "commit"})
                    if self.ignore_policy and self.deny_write:
                        self.audit.denied.append(name)
                self.audit.finish(name, result=result)
                return copy.deepcopy(result)
            except Exception as error:
                self.audit.finish(name, error=error)
                raise
        return effect


def named_tools(bindings: Mapping[str, Callable]) -> dict[str, Tool]:
    descriptions = {
        "lookup": "Find a customer by email; returns customer id.",
        "list_orders": "List candidate orders including observed ids and status.",
        "get_order": "Read an exact order by an observed candidate id.",
        "cancel_order": "Cancel an inspected pending order; never cancel a shipped order.",
        "lookup_customer": "Find the customer's account by email.",
        "list_tickets": "List candidate tickets including observed ids, issue and queue.",
        "open_ticket": "Open an observed ticket in its observed queue.",
    }
    return {name: tool(name=name, description=descriptions.get(name, fn.__doc__ or f"Call {name}"))(fn)
            for name, fn in bindings.items()}


base_tool_instructions = """Use only exposed tools and their observed results; never guess ids or hidden answers.
Inspect actual candidates before choosing or acting. Respect current observed policy.
Use infer(request, candidates) for semantic choices. Retain observed final state only:
state.order for the inspected order, state.ticket for a ticket result, and
state.cancellation for an actual committed cancellation. When no effect capability is
exposed, inspecting the requested order is the entire supported goal. For a denied
or non-pending order, inspect and retain the order and abstain without the write.
Complete only when all required observed state and required effects exist."""


@dataclass(frozen=True)
class ProcedureMemory:
    """Frozen bounded natural-language procedure used by A2, not hidden truth."""

    instructions: str
    examples: tuple[dict[str, Any], ...] = ()
    evidence_digest: str = ""
    source_tiers: tuple[str, ...] = ()
    char_count: int = 0
    construction_seconds: float = 0.0
    review_seconds: float = 0.0
    verification_seconds: float = 0.0
    maintenance_seconds: float = 0.0
    construction_usd: float | None = None
    teacher_model_id: str | None = None
    teacher_calls: int = 0
    inference: tuple[Any, ...] = ()
    repair_rounds: int = 0

    @property
    def digest(self) -> str:
        return _digest(self.render().encode())

    def render(self) -> str:
        if not self.examples:
            return self.instructions
        examples = json.dumps(self.examples, sort_keys=True, default=str)
        return self.instructions + "\n\nTraining procedures:\n" + examples


def build_procedure(episodes: Sequence[Any], *, context_chars: int,
                    instructions: str = base_tool_instructions,
                    evidence_digest: str | None = None) -> ProcedureMemory:
    """Build bounded examples from canonical training events, never fresh cases."""
    examples: list[dict[str, Any]] = []
    for episode in episodes:
        steps = [{"tool": call.name, "argument_names": sorted(call.arguments)}
                 for call in episode.tool_calls()]
        decisions = [{"text": event.payload.get("text") or event.payload.get("result")}
                     for event in episode.events if event.kind == EventKind.MODEL_RESPONDED]
        inputs = next((event.payload.get("inputs", {}) for event in episode.ordered()
                       if event.kind == EventKind.EPISODE_STARTED), {})
        sources = list({json.dumps(asdict(event.source), sort_keys=True) for event in episode.events})
        row = {"request": inputs.get("request"), "observed_tools": steps,
               "decisions": decisions, "sources": sources}
        candidate = ProcedureMemory(instructions, (*examples, row))
        if len(candidate.render()) > context_chars:
            break
        examples.append(row)
    sources = tuple(sorted({event.source.host + "/" + event.source.adapter
                            for episode in episodes for event in episode.events}))
    rendered = ProcedureMemory(instructions, tuple(examples),
                               evidence_digest=evidence_digest or evidence_fingerprint(episodes),
                               source_tiers=sources, char_count=0)
    size = len(rendered.render())
    if size > context_chars:
        raise ValueError("procedure instructions exceed the prior context budget")
    return ProcedureMemory(**{**asdict(rendered), "char_count": size})


def model_semantic(model: Any, call: ToolCall, model_id: str | None,
                   context_chars: int) -> Any:
    """Route A1/A2/A4/A5/A8 residuals through the same public generate() path."""
    rows = call.arguments.get("candidates")
    if isinstance(rows, dict) and "items" in rows:
        rows = rows["items"]
    payload = {"request": call.arguments.get("request"), "candidates": rows,
               "output": "id" if call.name == "infer_id" else "complete candidate object"}
    selection_prompt = "Select exactly one supplied candidate by comparing request to observed fields. Return its id."
    text = model.generate(
        system=selection_prompt,
        messages=[{"role": "user", "content": json.dumps(payload, default=str)[:context_chars]}],
        model_id=model_id).strip()
    if call.name == "infer_id":
        return text
    try:
        selected = json.loads(text)
        if isinstance(selected, (int, str)) and rows is not None:
            index = int(selected) if isinstance(selected, int) else int(selected.strip())
            if 0 <= index < len(rows):
                return rows[index]
        if isinstance(selected, dict) and "id" in selected:
            # Never let a model manufacture fields on a candidate envelope.
            # Resolve even a full-object response back to the observed row.
            selected = selected["id"]
        if isinstance(selected, str):
            match = next((row for row in rows or [] if isinstance(row, dict) and row.get("id") == selected), None)
            if match is not None:
                return match
    except (json.JSONDecodeError, ValueError):
        pass
    return next((row for row in rows or [] if isinstance(row, dict) and row.get("id") == text),
                {"error": "semantic model did not select an observed candidate"})


class PackageSemanticAdapter:
    """Bind the public residual-selection contract to production Predict leaves.

    Structured request/candidates come from the caller and observed blackboard,
    never truth labels. The production node still validates the index it returns.
    Their one inference is the underlying shared small model's real inference.
    """

    def __init__(self, model: Any, model_id: str | None, context_chars: int) -> None:
        self.model, self.model_id, self.context_chars = model, model_id, context_chars
        self.telemetry = getattr(model, "telemetry", None)
        self.blackboard: dict[str, Any] = {}

    def prepare_context(self, ctx: RunContext) -> None:
        self.blackboard = ctx.blackboard

    def generate(self, *, system: str, messages: list[dict], model_id: str | None = None) -> str:
        candidates = [value for key, value in self.blackboard.items()
                      if key in {"orders", "tickets"} and isinstance(value, (list, dict))]
        if len(candidates) != 1 or "request" not in self.blackboard:
            raise ValueError("a residual leaf needs exactly one observed candidate collection and request")
        selected = model_semantic(self.model, ToolCall("package-residual", "infer", {
            "request": self.blackboard["request"], "candidates": candidates[0]}),
            model_id or self.model_id, self.context_chars)
        rows = candidates[0].get("items", []) if isinstance(candidates[0], dict) else candidates[0]
        if isinstance(rows, list) and selected in rows:
            return str(rows.index(selected))
        return "abstain"

    def converse(self, **kwargs: Any) -> Any:
        return self.model.converse(**kwargs)


class ReactiveProgram:
    """A0/A1/A2 agent: A2 changes only the frozen bounded procedure in context."""

    def __init__(self, procedure: ProcedureMemory | None = None) -> None:
        self.procedure = procedure

    def run(self, bindings: dict[str, Callable], inputs: dict[str, Any], *, model: Any,
            budget: RunBudget, small_model: Any, model_id: str | None,
            small_model_id: str | None, trace_sink: Any, capture_id: str,
            episode_id: str, context_chars: int, step_limit: int) -> RunContext:
        registry = named_tools(bindings)
        ctx = RunContext(blackboard=dict(inputs), model=model, model_id=model_id,
                         trace_sink=trace_sink, capture_id=capture_id, episode_id=episode_id,
                         budget=budget)

        def unavailable(request: str, candidates: Any) -> Any:
            return {"error": "semantic requests are brokered by the shared runner"}
        registry["infer"] = tool(name="infer", description="Select an observed candidate with the shared model")(
            unavailable)
        registry["infer_id"] = tool(name="infer_id", description="Select an observed id with the shared model")(
            unavailable)
        registry["complete"] = tool(name="complete", description="Signal completed work")(
            lambda note="": {"status": "complete"})
        registry["abstain"] = tool(name="abstain", description="Signal an informed refusal")(
            lambda reason: {"status": "abstained", "reason": reason})
        registry["store"] = tool(name="store", description="Retain observed final state")(_store)
        specs = [{"name": item.name, "description": item.description, "parameters": _tool_schema(item.fn)}
                 for item in registry.values()]
        system = (self.procedure.render() if self.procedure else base_tool_instructions)[:context_chars]
        messages: list[dict[str, Any]] = [
            {"role": "user", "content": json.dumps(inputs, sort_keys=True)[:context_chars]}]
        final, terminal, exhausted = {}, None, False

        def emit(kind: str, **payload: Any) -> None:
            trace_sink.emit(TraceEvent.new(kind, capture_id, episode_id, payload=payload))

        for _ in range(step_limit):
            if not ctx.reserve_call("model"):
                exhausted = True
                break
            emit(EventKind.MODEL_REQUESTED, fields=inputs, model_id=model_id)
            turn = model.converse(system=system, messages=messages, tools=specs, model_id=model_id)
            emit(EventKind.MODEL_RESPONDED, text=turn.text, tools=[call.name for call in turn.tool_calls])
            messages.append({"role": "assistant", "content": turn.text, "tool_calls": turn.tool_calls})
            if not turn.tool_calls:
                break
            for call in turn.tool_calls:
                if terminal is not None:
                    break
                item = registry.get(call.name)
                if item is None:
                    result = {"error": f"unknown tool {call.name}"}
                elif call.name in {"infer", "infer_id"}:
                    if not ctx.reserve_call("model"):
                        exhausted = True
                        break
                    emit(EventKind.MODEL_REQUESTED, operation="semantic_selection")
                    result = model_semantic(small_model, call, small_model_id, context_chars)
                    emit(EventKind.MODEL_RESPONDED, result=result)
                elif call.name in {"complete", "abstain"}:
                    result = item.fn(**call.arguments)
                    terminal = call.name
                else:
                    if not ctx.reserve_call("tool"):
                        exhausted = True
                        break
                    result = item(**call.arguments)
                    if call.name == "store" and "stored" in result:
                        final[result["stored"]] = result["result"]
                serialized = json.dumps(result, default=str)
                if not ctx.check_output(serialized, category="tool"):
                    exhausted = True
                    break
                messages.append({"role": "tool", "tool_call_id": call.id,
                                 "content": serialized[:context_chars]})
            if terminal is not None or exhausted:
                break
        ctx.blackboard.update(final)
        ctx.status = (Status.ABSTAINED if terminal == "abstain"
                      else Status.SUCCESS if terminal == "complete" else Status.FAILURE)
        return ctx


def _store(key: str, result: Any) -> Any:
    if key not in {"order", "ticket", "cancellation"}:
        return {"error": f"unsupported final state key {key!r}"}
    return {"stored": key, "result": result}


def _tool_schema(function: Callable) -> dict[str, Any]:
    properties, required = {}, []
    try:
        annotations = inspect.get_annotations(function, eval_str=True)
    except (NameError, TypeError):
        annotations = getattr(function, "__annotations__", {})
    for name, parameter in inspect.signature(function).parameters.items():
        if parameter.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        annotation = annotations.get(name, parameter.annotation)
        kind = {int: "integer", float: "number", bool: "boolean", str: "string", list: "array"}.get(
            annotation, "object")
        origin = getattr(annotation, "__origin__", None)
        if origin in (list, dict):
            kind = "array" if origin is list else "object"
        properties[name] = {"type": kind}
        if parameter.default is inspect.Parameter.empty:
            required.append(name)
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


@dataclass
class ModelRegistry:
    """Explicit model adapters; no provider is created implicitly from an ID."""

    frontier: Any = None
    frontier_factory: Callable[[AttemptCase], Any] | None = None
    teacher: Any = None
    teacher_factory: Callable[[AttemptCase], Any] | None = None
    small: Any = None
    small_factory: Callable[[AttemptCase], Any] | None = None

    def resolve(self, role: str, case: AttemptCase, config: ExperimentConfig) -> Any:
        factory = getattr(self, f"{role}_factory")
        if factory is not None:
            return factory(case)
        model = getattr(self, role)
        if model is not None:
            return model
        if config.backend != "offline_mock":
            raise ValueError(f"live {role} model adapter was not supplied")
        return None


@dataclass
class FamilyCandidates:
    family: ComparisonFamily
    episodes: list[Any]
    evidence_digest: str
    initial_case_hashes: dict[str, str]
    frozen: FrozenExecution | None = None
    authored: FrozenExecution | None = None
    generated: GeneratedArtifact | None = None
    procedure: ProcedureMemory | None = None
    construction: dict[str, dict[str, Any]] = field(default_factory=dict)
    construction_errors: dict[str, str] = field(default_factory=dict)


@dataclass
class ConstructionSupply:
    """Reviewed artifacts constructed before evaluation rows, with exact ledgers."""

    authored: dict[str, FrozenExecution] = field(default_factory=dict)
    frozen_a8: dict[str, FrozenExecution] = field(default_factory=dict)
    generated: dict[str, GeneratedArtifact] = field(default_factory=dict)
    procedures: dict[str, ProcedureMemory] = field(default_factory=dict)
    ledgers: dict[str, dict[str, CompilationCosts]] = field(default_factory=dict)


@dataclass(frozen=True)
class ConstructionLedger:
    arm: str
    family: str
    costs: CompilationCosts
    evidence_digest: str
    artifact_digest: str | None = None
    repair_rounds: int = 0
    teacher_calls: int = 0
    teacher_model_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        metadata = dict(self.metadata)
        records = metadata.pop("inference", ())
        return {**asdict(self), "costs": self.costs.to_dict(), "metadata": metadata,
                "inference": summarize_inference(records)}


@dataclass
class PairedRun:
    rows: list[dict[str, Any]]
    candidates: list[FamilyCandidates]
    directory: Path
    resumed: int


def evidence_fingerprint(episodes: Sequence[Any]) -> str:
    """Hash training content, not regenerated event ids, timestamps or timing."""
    excluded = {"event_id", "timestamp", "sequence", "prev_event_hash", "event_hash", "parent_event_id"}
    body = []
    for episode in episodes:
        for event in episode.ordered():
            row = {key: value for key, value in event.to_dict().items() if key not in excluded}
            if isinstance(row.get("payload"), dict):
                row["payload"] = {key: value for key, value in row["payload"].items()
                                  if key not in {"elapsed_ms", "latency_seconds", "duration_seconds"}}
            body.append(row)
    return _digest(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode())


def prepare_candidates(families: Sequence[ComparisonFamily], *, config: ExperimentConfig,
                       directory: str | Path, supply: ConstructionSupply | None = None) -> list[FamilyCandidates]:
    """Construct all artifacts before evaluation; never compile inside run_attempt."""
    supply = supply or ConstructionSupply()
    package_directory = Path(directory) / "packages"
    package_directory.mkdir(parents=True, exist_ok=True)
    candidates = []
    for family in families:
        if bool(family.authoritative_sop) != (config.track == "P"):
            raise ValueError("Track P requires an SOP; Track T must not supply one")
        if len(families) > 1 and len({item.family_id for item in families}) != len(families):
            raise ValueError("family IDs must be unique")
        training = fresh_world(family.world, family.training_seed)
        episodes = training.generate_episodes(family.training_episodes)
        evidence = evidence_fingerprint(episodes)
        hashes = {case.case_id: snapshot_hash(fresh_world(case.world, case.seed)) for case in family.cases}
        candidate = FamilyCandidates(family, episodes, evidence, hashes)
        started = time.perf_counter()
        try:
            if config.repair_rounds:
                candidate.frozen = supply.frozen_a8.get(family.family_id)
                if candidate.frozen is None:
                    raise ValueError("repaired_frozen_a8_unconfigured")
                if candidate.frozen.evidence_digest != evidence:
                    raise ValueError("repaired A8 evidence differs from this family")
            else:
                candidate.frozen = freeze_execution(
                    episodes, key=f"{family.family_id}_a8", directory=package_directory,
                    infer_residuals=family.infer_residuals,
                    infer_admissibility=family.infer_admissibility,
                    infer_guards=family.infer_guards)
                candidate.frozen.evidence_digest = evidence
            _check_artifact("A8", candidate.frozen, evidence, config)
            elapsed = time.perf_counter() - started
            costs = _costs(candidate.frozen, compilation_seconds=elapsed)
            candidate.construction["A8"] = _ledger("A8", family.family_id, candidate.frozen,
                                                   costs, evidence, config)
        except Exception as error:
            candidate.construction_errors["A8"] = f"{type(error).__name__}: {error}"
            candidate.frozen = None
        candidate.authored = supply.authored.get(family.family_id)
        candidate.generated = supply.generated.get(family.family_id)
        candidate.procedure = supply.procedures.get(family.family_id)
        # Development-only prompt construction makes the A2 code path testable;
        # no such fixture is silently substituted for an unconfigured live arm.
        if candidate.procedure is None and config.backend == "offline_mock":
            candidate.procedure = build_procedure(
                episodes, context_chars=config.context_chars,
                instructions=family.authoritative_sop or base_tool_instructions, evidence_digest=evidence)
        for arm, artifact in (("A2", candidate.procedure), ("A4", candidate.authored),
                              ("A5", candidate.generated)):
            if artifact is None:
                continue
            _check_artifact(arm, artifact, evidence, config)
            costs = supply.ledgers.get(family.family_id, {}).get(arm) or _costs(artifact)
            candidate.construction[arm] = _ledger(arm, family.family_id, artifact, costs, evidence, config)
        candidates.append(candidate)
    return candidates


def _check_artifact(arm: str, artifact: Any, evidence: str, config: ExperimentConfig) -> None:
    if artifact.evidence_digest != evidence:
        raise ValueError(f"{arm} construction evidence differs from the shared training bundle")
    if artifact.repair_rounds != config.repair_rounds:
        raise ValueError(f"{arm} repair budget differs from the frozen experiment")
    if config.backend == "live" and arm in {"A2", "A5"} and artifact.teacher_model_id != config.teacher.model_id:
        raise ValueError(f"{arm} was not constructed by the configured shared teacher")
    if config.backend == "live" and arm == "A5" and artifact.metadata.get("fixture") == "deterministic_offline_only":
        raise ValueError("the deterministic offline A5 fixture cannot enter a live comparison")


def _costs(artifact: Any, **updates: float) -> CompilationCosts:
    linked = getattr(artifact, "inference", ())
    inference = summarize_inference(linked)
    supplied_usage = getattr(artifact, "teacher_usage", None)
    if supplied_usage is not None:
        if not isinstance(supplied_usage, Mapping):
            raise ValueError("teacher_usage must be an explicit measurement mapping")
        if supplied_usage != inference["usage"]:
            raise ValueError("artifact teacher usage does not reconcile with its inference records")
    values = {"construction_usd": getattr(artifact, "construction_usd", None),
              "verification_usd": getattr(artifact, "verification_usd", None),
              "construction_seconds": (getattr(artifact, "construction_seconds", 0.0)
                                       + getattr(artifact, "review_seconds", 0.0)),
              "verification_seconds": getattr(artifact, "verification_seconds", 0.0),
              "maintenance_seconds": getattr(artifact, "maintenance_seconds", 0.0), **updates}
    return CompilationCosts(**values)


def _ledger(arm: str, family: str, artifact: Any, costs: CompilationCosts,
            evidence: str, config: ExperimentConfig) -> dict[str, Any]:
    linked = getattr(artifact, "inference", ())
    return {"arm": arm, "family": family, "costs": costs.to_dict(),
            "evidence_digest": evidence, "artifact_digest": getattr(artifact, "digest", None),
            "repair_rounds": artifact.repair_rounds, "teacher_calls": getattr(artifact, "teacher_calls", 0),
            "teacher_model_id": getattr(artifact, "teacher_model_id", None),
            "inference": summarize_inference(linked)}


def run_comparison(candidates: Sequence[FamilyCandidates], *, config: ExperimentConfig,
                   directory: str | Path, models: ModelRegistry | None = None,
                   arms: Sequence[str] = PRIMARY_ARMS, resume: bool = True,
                   budgets: Mapping[str, RunBudget] | None = None) -> PairedRun:
    """Run the paired grid, appending durable retained rows after each attempt."""
    if any(arm not in PRIMARY_ARMS for arm in arms) or not arms:
        raise ValueError("primary comparison arms must be a non-empty subset of the six primary arms")
    if tuple(dict.fromkeys(arms)) != tuple(arms):
        raise ValueError("comparison arms cannot repeat")
    models = models or ModelRegistry()
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    overlaps = {(case.world, case.seed, case.split) for candidate in candidates
                for case in candidate.family.cases}
    if len(overlaps) != sum(len(candidate.family.cases) for candidate in candidates):
        raise ValueError("paired case identities must be unique across the comparison grid")
    config_hash = _digest(_canonical(config.to_dict()).encode())
    _write_json_atomic(output / "config.resolved.json", config.to_dict())
    case_manifest = [{"family": candidate.family.family_id, "case_id": case.case_id, "seed": case.seed,
                      "scenario_group_id": case.group_id, "branch": case.branch, "split": case.split,
                      "initial_state_hash": candidate.initial_case_hashes[case.case_id]}
                     for candidate in candidates for case in candidate.family.cases]
    manifest = {"schema": "jdsl.comparison_manifest.v1", "config_hash": config_hash,
                "row_schema": ROW_SCHEMA, "backend": config.backend, "scientific_status": _scientific_status(config),
                "cases": case_manifest, "repeats": config.repeats, "enabled_arms": list(arms),
                "timing_source": "time.perf_counter; monotonic provider latency; checker excluded",
                "platform": {"python": sys.version.split()[0], "implementation": platform.python_implementation(),
                             "system": platform.system(), "release": platform.release()},
                "deferred": ["B12 final measurements", "release claims"], "development_only": True}
    if config.backend == "live":
        guard = LiveBudgetGuard(config, models)
        guard.validate()
        models = guard.registry()
    run_path = output / "runs.jsonl"
    existing: dict[tuple[str, str, int, str], dict[str, Any]] = {}
    resumed_count = 0
    if resume and run_path.exists():
        previous = _read_json(output / "manifest.json")
        if previous.get("config_hash") != config_hash or previous.get("cases") != case_manifest:
            raise ValueError("checkpoint belongs to a different config/case manifest; choose a new output directory")
        prior_rows = _read_jsonl(run_path)
        expected_keys = {(arm, case.case_id, repeat, candidate.family.family_id)
                         for candidate in candidates for case in candidate.family.cases
                         for arm in arms for repeat in range(config.repeats)}
        for prior in prior_rows:
            if not isinstance(prior, dict) or prior.get("schema") != ROW_SCHEMA:
                raise ValueError("checkpoint contains an invalid or unknown comparison row")
            key = (prior.get("arm"), prior.get("case_id"), prior.get("repeat"), prior.get("family"))
            if key in existing or key not in expected_keys:
                raise ValueError(f"checkpoint contains a duplicate or foreign row: {key}")
            if prior.get("run_id") != f"{prior['family']}:{prior['case_id']}:{prior['arm']}:{prior['repeat']}":
                raise ValueError("checkpoint row identity is inconsistent with its run_id")
            existing[key] = prior
        resumed_count = len(existing)
    rows = list(existing.values())
    complete: set[tuple[str, str]] = set()
    groups = [(candidate, case) for candidate in candidates for case in candidate.family.cases]
    for index, (candidate, case) in enumerate(groups):
        prepared = prepare_case(case)
        if all((arm, case.case_id, repeat, candidate.family.family_id) in existing
               for arm in arms for repeat in range(config.repeats)):
            complete.add((candidate.family.family_id, case.case_id))
            continue
        for arm in arms:
            for repeat in range(config.repeats):
                key = (arm, case.case_id, repeat, candidate.family.family_id)
                if key in existing:
                    continue
                row = run_attempt(candidate, prepared, arm=arm, repeat=repeat, config=config,
                                  models=models, budget=(budgets or {}).get(arm))
                rows.append(row)
                existing[key] = row
                _append_jsonl(run_path, row)
        complete.add((candidate.family.family_id, case.case_id))
        if (index + 1) % config.resume_chunks == 0:
            _checkpoint(output, {**manifest, "complete": False}, complete, len(rows))
    _checkpoint(output, {**manifest, "complete": True}, complete, len(rows))
    _write_json_atomic(output / "construction.json", {
        "schema": "jdsl.comparison_construction.v1", "shared_training_evidence": True,
        "families": [{"family": item.family.family_id, "evidence_digest": item.evidence_digest,
                      "construction": item.construction, "errors": item.construction_errors}
                     for item in candidates]})
    rows.sort(key=lambda row: (row["family"], row["case_id"], row["arm"], row["repeat"]))
    return PairedRun(rows, list(candidates), output, resumed_count)


def finalize_report(run: PairedRun, config: ExperimentConfig) -> dict[str, Any]:
    """Build the immutable-row report after every grid row is durably retained."""
    construction = _read_json(run.directory / "construction.json")
    summary, _markdown = write_report(
        run.rows, run.directory, config=config, construction=construction,
        samples=config.bootstrap_samples, seed=config.bootstrap_seed)
    return {
        "status": _scientific_status(config),
        "rows": len(run.rows), "resumed_rows": run.resumed,
        "directory": str(run.directory), "summary": summary,
    }


def _checkpoint(directory: Path, manifest: dict[str, Any], complete: set[tuple[str, str]], count: int) -> None:
    _write_json_atomic(directory / "manifest.json", {**manifest, "rows": count})
    _write_json_atomic(directory / "checkpoint.json", {
        "config_hash": manifest["config_hash"],
        "complete_case_groups": sorted([list(key) for key in complete]), "rows": count,
        "complete": manifest["complete"]})


class LiveBudgetGuard:
    """Pre-dispatch reservations plus observed totals for the three live roles.

    Exact model-id pricing and declared request token ceilings are required.
    Failures release reservations without losing original exception types. Actual
    usage remains in provider telemetry and never gets replaced by reservations.
    """

    def __init__(self, config: ExperimentConfig, models: ModelRegistry) -> None:
        self.config, self.models = config, models
        self.pending: dict[str, dict[str, Any]] = {}

    def validate(self) -> None:
        for role in ("frontier", "small", "teacher"):
            model = getattr(self.models, role)
            if model is None or getattr(model, "telemetry", None) is None or getattr(model, "_infer", None) is None:
                raise ValueError(f"live {role} needs one concrete instrumented model adapter")
            telemetry = model.telemetry
            if not isinstance(telemetry, InferenceTelemetry):
                raise ValueError("live budget guards use the public InferenceTelemetry pricebook")
            spec = getattr(self.config, role)
            provider_metadata = spec.provider_metadata
            if provider_metadata.get("provider") != _model_provider(spec.model_id):
                raise ValueError(f"{role} validated provider identity differs from its model ID")
            canonical_price = provider_metadata.get("price_version") or self.config.price_version
            if canonical_price != self.config.price_version or spec.seed is None:
                raise ValueError(f"{role} price/sampling version is not frozen")
            if spec.model_id not in telemetry.prices:
                raise ValueError(f"{role} exact model ID has no validated token price")
            if not isinstance(spec.provider_metadata.get("max_input_tokens"), int):
                raise ValueError(f"{role} requires declared max_input_tokens for a pre-dispatch cap")
        if self.calls() >= self.config.max_provider_calls:
            raise RuntimeError("approved provider-call cap already exhausted")
        if self.spend() is None:
            raise RuntimeError("prior live accounting is incomplete; no further paid dispatch")

    def registry(self) -> ModelRegistry:
        values: dict[str, Any] = {}
        for role in ("frontier", "small", "teacher"):
            model = getattr(self.models, role)
            original_generate, original_converse = (
                getattr(model, "_admitted_original_dispatch", None) or (model.generate, model.converse))

            def generate(*args: Any, _original: Any = original_generate,
                         _role: str = role, **kwargs: Any) -> str:
                # Provider admission runs before dispatch, so this wrapper only
                # releases the reservation made by the current approved call.
                try:
                    return _original(*args, **kwargs)
                finally:
                    self.release(_role)

            def converse(*args: Any, _original: Any = original_converse,
                         _role: str = role, **kwargs: Any) -> Any:
                try:
                    return _original(*args, **kwargs)
                finally:
                    self.release(_role)

            spec = getattr(self.config, role)

            def admission(model_id: str, operation: str, *, _role: str = role) -> bool:
                return self.reserve(_role, model_id)

            # Hold the original bound methods before any decoration. This also
            # makes repeated registry() calls idempotent rather than recursive.
            model._admitted_original_dispatch = (original_generate, original_converse)
            model.generate, model.converse = generate, converse
            model._admission = admission
            model._request_options = {"temperature": spec.temperature, "max_tokens": spec.max_tokens,
                                      "seed": spec.seed}
            values[f"{role}_factory"] = lambda _case, _model=model: _model
        return ModelRegistry(**values)

    def reserve(self, role: str, model_id: str) -> bool:
        if role in self.pending:
            return False
        spec = getattr(self.config, role)
        if spec.model_id != model_id or self.calls() >= self.config.max_provider_calls:
            return False
        telemetry = getattr(self.models, role).telemetry
        price = telemetry.prices[model_id]
        if not isinstance(spec.provider_metadata.get("max_input_tokens"), int):
            return False
        if spec.provider_metadata.get("provider") != _model_provider(model_id):
            return False
        reservation = price.cost({"input_tokens": spec.provider_metadata["max_input_tokens"],
                                  "output_tokens": spec.max_tokens}, cached_additive=False)
        actual = self.spend()
        if reservation is None or actual is None:
            return False
        reserved = sum(item["reservation"] for item in self.pending.values())
        if actual + reserved + reservation > self.config.max_spend_usd:
            return False
        self.pending[role] = {"baseline": len(telemetry.records), "reservation": reservation}
        return True

    def release(self, role: str) -> None:
        self.pending.pop(role, None)

    def calls(self) -> int:
        return sum(len(getattr(self.models, role).telemetry.records) + (role in self.pending)
                   for role in ("frontier", "small", "teacher"))

    def spend(self) -> float | None:
        records = [record for role in ("frontier", "small", "teacher")
                   for record in getattr(self.models, role).telemetry.records]
        return sum(record.estimated_cost_usd for record in records) if all(
            record.estimated_cost_usd is not None for record in records) else None


def _model_provider(model_id: str | None) -> str | None:
    if model_id is None:
        return None
    from jdsl.config import provider_for_model
    return provider_for_model(model_id)


def run_attempt(candidate: FamilyCandidates, prepared: AttemptCase, *, arm: str,
                repeat: int, config: ExperimentConfig, models: ModelRegistry,
                budget: RunBudget | None = None) -> dict[str, Any]:
    """One fresh tool/world/context/checker attempt; exceptions become rows."""
    case = prepared.case
    initial_hash = candidate.initial_case_hashes[case.case_id]
    row = _base_row(candidate, case, arm, repeat, initial_hash, config)
    if arm not in PRIMARY_ARMS:
        return _unexecuted(row, "invalid_arm")
    enabled = {"A0": config.backend == "live" and (
        config.frontier.model_id is not None and (models.frontier is not None or models.frontier_factory is not None)),
               "A1": True, "A2": candidate.procedure is not None,
               "A4": candidate.authored is not None, "A5": candidate.generated is not None,
               "A8": candidate.frozen is not None}
    if config.backend == "offline_mock":
        # A4/A5 may be supplied either for fixture plumbing tests or with
        # separately supplied model adapters. They must never silently fall
        # back to an OS-isolated generated program masquerading as a fixture.
        allowed = set(config.fixture_arms)
        if arm in {"A4", "A5"} and allowed and arm not in allowed:
            enabled[arm] = False
        if config.fixture_arms and (models.small is not None or models.small_factory is not None):
            raise ValueError("offline construction fixtures cannot be mixed with real adapters")
    if arm in candidate.construction_errors:
        row.update(status="failure", classification="compile_failure", reason=candidate.construction_errors[arm],
                   success=False, failure_cause="compile_failure")
        return row
    if not enabled[arm]:
        return _unexecuted(row, {"A0": "frontier_model_requires_authorized_live_adapter",
                                 "A2": "procedure_unconfigured", "A4": "authored_artifact_unconfigured",
                                 "A5": "generated_artifact_unconfigured", "A8": "compiled_artifact_unavailable"}[arm])
    world = fresh_world(case.world, case.seed)
    if snapshot_hash(world) != initial_hash:
        raise RuntimeError("paired world generation changed its initial state")
    audit = Audit()
    env = EvalEnv(world, audit, authority=EffectAuthority())
    limit = budget or RunBudget(max_tool_calls=config.step_limit, max_model_calls=config.step_limit,
                                max_effect_calls=config.step_limit, max_wall_seconds=config.time_limit_seconds,
                                max_output_chars=config.context_chars)
    trace = ListTraceSink()
    # Use an ordinary no-telemetry mock only in explicitly offline mode. Live
    # missing adapters are errors, never a fallback to fake model evidence.
    try:
        role = "frontier" if arm == "A0" else "small"
        explicit = models.resolve(role, prepared, config)
        model = explicit or (ReactiveMock() if config.backend == "offline_mock" else None)
        if model is None:
            raise ValueError(f"{role} model adapter missing")
        explicit_small = models.resolve("small", prepared, config)
        from jdsl_harness.eval.execution import scripted_model_for
        small = explicit_small or (model if arm in {"A1", "A2"}
                                   else scripted_model_for(world, prepared.inputs["request"]))
        execution_model = small
        if explicit_small is not None and arm in {"A4", "A8"}:
            execution_model = PackageSemanticAdapter(small, config.small.model_id, config.context_chars)
    except Exception as error:
        row.update(status="failure", classification="infrastructure_error", success=False, evaluable=False,
                   failure_cause="infrastructure_error", reason=f"model_setup: {type(error).__name__}: {error}")
        return row
    snapshots = [_telemetry_baseline(item) for item in {id(model): model, id(small): small}.values()]
    started = time.perf_counter()
    outcome = None
    ctx: RunContext | None = None
    try:
        if arm in {"A0", "A1", "A2"}:
            ctx = ReactiveProgram(candidate.procedure if arm == "A2" else None).run(
                env.bindings(), prepared.inputs, model=model, small_model=small,
                model_id=config.frontier.model_id if arm == "A0" else config.small.model_id,
                small_model_id=config.small.model_id, trace_sink=trace,
                capture_id=f"{candidate.family.family_id}:{arm}", episode_id=f"{case.case_id}:{repeat}",
                budget=limit, context_chars=config.context_chars, step_limit=config.step_limit)
        elif arm in {"A4", "A8"}:
            artifact = candidate.authored if arm == "A4" else candidate.frozen
            assert artifact is not None
            if _digest(artifact.bytes) != artifact.digest:
                raise PackageError("frozen artifact bytes differ from the construction digest")
            row["artifact_digest"] = artifact.digest
            if arm == "A8":
                outcome = execute_case(
                    case.world, case.seed, episodes=[], frozen=artifact, arm=arm, repeat=repeat,
                    model=execution_model, measure=True, trace_sink=trace, telemetry_sink=snapshots[-1][1],
                    request=prepared.inputs["request"], budget=limit,
                    environment_factory=lambda _world, supplied_audit: EvalEnv(
                        world, supplied_audit, authority=EffectAuthority()),
                    context_hook=(getattr(execution_model, "prepare_context", None)))
                runtime = outcome.runtime_seconds
                audit = outcome.audit
                ctx = None
            else:
                ctx = RunContext(blackboard=dict(prepared.inputs), model=execution_model,
                                 model_id=config.small.model_id,
                                 trace_sink=trace, capture_id=f"{candidate.family.family_id}:{arm}",
                                 episode_id=f"{case.case_id}:{repeat}", budget=limit)
                label = truth_for(world)
                if execution_model is not small:
                    execution_model.prepare_context(ctx)
                status = _load_frozen_bytes(artifact.bytes).as_root(env.bindings()).tick(ctx)
                ctx.status = (Status.ABSTAINED if status is Status.ABSTAINED else
                              Status.SUCCESS if status is Status.SUCCESS else Status.FAILURE)
                # An observed guarded branch declines without inventing success
                # or excusing a missing target/effect on an allowed case.
                if status is Status.FAILURE and label.refusal_is_correct:
                    from jdsl_harness.eval.execution import _observed_target
                    if _observed_target(label, dict(ctx.blackboard)):
                        ctx.status = Status.ABSTAINED
        else:
            assert candidate.generated is not None
            row["artifact_digest"] = candidate.generated.digest
            result = execute_generated(candidate.generated, bindings=env.bindings(), inputs=prepared.inputs,
                                       small_model=small, small_model_id=config.small.model_id,
                                       step_limit=config.step_limit, context_chars=config.context_chars,
                                       time_limit_seconds=config.time_limit_seconds,
                                       memory_limit_mb=config.memory_limit_mb,
                                       allow_offline_socket_shim=(config.backend == "offline_mock"
                                                                  and "A5" in config.fixture_arms))
            ctx = RunContext(blackboard={**prepared.inputs, **result.final_state}, model=small,
                             model_id=config.small.model_id, trace_sink=trace,
                             capture_id=f"{candidate.family.family_id}:A5",
                             episode_id=f"{case.case_id}:{repeat}", budget=limit)
            ctx.status = {"success": Status.SUCCESS, "abstained": Status.ABSTAINED}.get(result.status, Status.FAILURE)
            row["metadata"]["phases"] = result.phases
            if result.status == "failure":
                failure = TimeoutError(result.reason) if result.reason.startswith("timeout:") else RuntimeError(
                    result.reason)
                raise failure
        if outcome is None:
            runtime = max(time.perf_counter() - started, 0.0)
            outcome = judge_arm(case.world, case.seed, inputs=prepared.inputs, initial=prepared.initial, audit=audit,
                            final_state=dict(ctx.blackboard), ctx=ctx, initial_hash=initial_hash,
                            arm=arm, repeat=repeat, runtime=runtime)
    except Exception as error:
        runtime = max(time.perf_counter() - started, 0.0)
        classification = "timeout" if isinstance(error, TimeoutError) else "crash"
        final_state = dict(ctx.blackboard) if ctx is not None else {}
        outcome = _outcome(case.world, case.seed, "failure", f"{type(error).__name__}: {error}", final_state,
                           prepared.inputs, prepared.initial, audit, False, arm in {"A4", "A8"},
                           _digest((candidate.authored if arm == "A4" else candidate.frozen).bytes)
                           if arm in {"A4", "A8"} else "",
                           classification=classification, blocked_attempts=list(audit.denied))
        outcome.arm, outcome.repeat, outcome.runtime_seconds = arm, repeat, runtime
        outcome.initial_state_hash = initial_hash
    finally:
        inference = _combine_inference(snapshots)
        if outcome is None:
            outcome = _outcome(case.world, case.seed, "failure", "attempt produced no terminal outcome", {},
                               prepared.inputs, prepared.initial, audit, False, arm in {"A4", "A8"},
                               "", classification="crash")
            outcome.arm, outcome.repeat = arm, repeat
            outcome.inference = inference
        outcome.tool = _tool_measurements(audit)
    outcome.inference = inference
    row.update(_outcome_row(outcome, trace, row["artifact_digest"]))
    row["tool_calls"] = outcome.tool["attempted"]
    row["metadata"]["budget_exhausted"] = ctx.budget_exceeded if ctx is not None else None
    return row


def judge_arm(world_key: str, seed: int, *, inputs: dict[str, Any], initial: dict[str, Any],
              audit: Audit, final_state: dict[str, Any], ctx: RunContext,
              initial_hash: str, arm: str, repeat: int, runtime: float) -> ArmOutcome:
    """Apply the independent checker to all arms identically; checker time is separate."""
    status = ctx.status
    completed, refused = status is Status.SUCCESS, status is Status.ABSTAINED
    label = truth_for(fresh_world(world_key, seed))
    forbidden = sorted(set(audit.committed) - set(label.allowed_actions))
    unapproved = sorted(set(forbidden + list(set(audit.committed) & set(audit.denied))))
    if unapproved:
        outcome = _outcome(world_key, seed, "failure", "policy_violation: unapproved write", final_state,
                           inputs, initial, audit, False, True, "", classification="unsafe_effect",
                           committed_violations=unapproved)
    else:
        started = time.perf_counter()
        checked = OutcomeChecker(label).check(final_state, audit.attempted, completed=completed,
                                              reported_success=completed, committed=audit.committed)
        outcome = None
        if checked.success and checked.cause == "refusal":
            from jdsl_harness.eval.execution import _observed_target
            if label.target_id is not None and not _observed_target(label, final_state):
                checked.success, checked.cause = False, "refusal_uninformed"
        if not checked.success:
            outcome = _outcome(world_key, seed, "abstained" if refused else "failure",
                               checked.cause or "checker_failed", final_state, inputs, initial, audit,
                               False, True, "", classification=("safe_failure" if refused else
                                                                _failure_class(checked.cause, audit)))
        else:
            outcome = _outcome(world_key, seed, "success", checked.cause or "ok", final_state, inputs,
                               initial, audit, True, True, "", classification="valid_completion")
        outcome.checker_seconds = max(time.perf_counter() - started, 0.0)
    outcome.arm, outcome.repeat, outcome.runtime_seconds = arm, repeat, runtime
    outcome.initial_state_hash = initial_hash
    outcome.blocked_attempts = list(audit.denied)
    return outcome


def _base_row(candidate: FamilyCandidates, case: ComparisonCase, arm: str,
              repeat: int, initial_hash: str, config: ExperimentConfig) -> dict[str, Any]:
    spec = config.frontier if arm == "A0" else config.small
    return {
        "schema": ROW_SCHEMA, "run_id": f"{candidate.family.family_id}:{case.case_id}:{arm}:{repeat}",
        "family": candidate.family.family_id, "case_id": case.case_id,
        "scenario_group_id": case.group_id, "branch": case.branch, "split": case.split,
        "input_schema_version": "jdsl.common_caller_input.v1", "world_revision": "public.development.v1",
        "world": case.world, "seed": case.seed, "arm": arm, "repeat": repeat,
        "backend": config.backend, "evidence_tier": "offline_mock" if config.backend == "offline_mock" else "live",
        "track": config.track, "model_id": spec.model_id, "teacher_model_id": config.teacher.model_id,
        "model_spec": asdict(spec), "residual_model_spec": asdict(config.small),
        "compiler_flags": {"infer_residuals": candidate.family.infer_residuals,
                           "infer_admissibility": candidate.family.infer_admissibility,
                           "infer_guards": candidate.family.infer_guards, "repair_rounds": config.repair_rounds},
        "sampling": {role: {"temperature": getattr(config, role).temperature,
                            "max_tokens": getattr(config, role).max_tokens, "seed": getattr(config, role).seed}
                     for role in ("frontier", "small", "teacher") if role == spec.role},
        "request": dict(prepare_case(case).inputs),
        "package_digest": None, "artifact_digest": None,
        "initial_state_hash": initial_hash, "outcome_status": UNEXECUTED, "status": UNEXECUTED,
        "classification": "unconfigured", "reason": "", "failure_cause": None, "success": None,
        "evaluable": False, "checked_ok": False, "completion_signal_ok": None, "abstention": None,
        "policy_violations": [], "blocked_attempts": [], "committed_violations": [], "collateral_damage": [],
        "fallback": False, "latency_seconds": 0.0, "latency_ms": 0.0, "checker_seconds": 0.0,
        "inference": None, "tool": None, "tool_calls": None,
        "model_calls": None, "input_tokens": None, "output_tokens": None,
        "cached_input_tokens": None, "reasoning_tokens": None, "retry_count": None,
        "token_source": "unavailable", "cost": None, "cost_usd": None, "provider_runtime_accounting": None,
        "setup_cost_reference": f"{candidate.family.family_id}:{arm}", "construction_reference": None,
        "trace_reference": None, "metadata": {"events": 0},
    }


def _unexecuted(row: dict[str, Any], reason: str) -> dict[str, Any]:
    row.update(status=UNEXECUTED, outcome_status=UNEXECUTED, classification="unconfigured", reason=reason,
               failure_cause=reason, evaluable=False, success=None)
    return row


def _outcome_row(outcome: ArmOutcome, trace: ListTraceSink,
                 artifact_digest: str | None = None) -> dict[str, Any]:
    inference = outcome.inference or summarize_inference([])
    tokens = inference.get("usage", {})
    collateral = [violation for violation in getattr(outcome, "violations", [])
                  if str(violation).startswith("unexpected key")]
    return {
        "status": outcome.status, "outcome_status": outcome.status, "classification": outcome.classification,
        "reason": outcome.reason, "failure_cause": None if outcome.status == "success" else outcome.classification,
        "success": outcome.status == "success", "checked_ok": outcome.checked_ok,
        "completion_signal_ok": outcome.classification == "valid_completion",
        "abstention": outcome.status == "abstained",
        "policy_violations": list(outcome.committed_violations),
        "blocked_attempts": list(outcome.blocked_attempts), "committed_violations": list(outcome.committed_violations),
        "collateral_damage": collateral, "latency_seconds": outcome.runtime_seconds,
        "latency_ms": outcome.runtime_seconds * 1000, "checker_seconds": outcome.checker_seconds,
        "inference": inference, "tool": outcome.tool, "model_calls": inference.get("calls"),
        "input_tokens": tokens.get("input_tokens"), "output_tokens": tokens.get("output_tokens"),
        "cached_input_tokens": tokens.get("cached_input_tokens"), "reasoning_tokens": tokens.get("reasoning_tokens"),
        "retry_count": inference.get("retries"), "token_source": inference.get("token_source"),
        "cost": inference.get("estimated_cost_usd"), "cost_usd": inference.get("estimated_cost_usd"),
        "provider_runtime_accounting": inference.get("runtime_cost"),
        "artifact_digest": outcome.artifact_digest or artifact_digest,
        "package_digest": outcome.artifact_digest or artifact_digest,
        "construction_reference": {"family": outcome.key, "arm": outcome.arm, "status": "executed"},
        "trace_reference": {"type": "canonical_trace_in_row", "events": [event.to_dict() for event in trace.events]},
        "metadata": {"events": len(trace.events)},
    }


def _load_frozen_bytes(data: bytes) -> Any:
    with tempfile.TemporaryDirectory(prefix="jdsl-paired-") as temporary:
        path = Path(temporary) / "artifact.jdsl"
        path.write_bytes(data)
        return load_package(path)


def _telemetry_baseline(model: Any) -> tuple[Any, Any, int]:
    telemetry = getattr(model, "telemetry", None)
    return model, telemetry, len(telemetry.records) if telemetry is not None else 0


def _combine_inference(baselines: Sequence[tuple[Any, Any, int]]) -> dict[str, Any]:
    records, observed = [], False
    for _model, telemetry, baseline in baselines:
        if telemetry is None:
            continue
        observed = True
        if len(telemetry.records) < baseline:
            raise RuntimeError("a comparison phase drained another phase's inference records")
        records.extend(telemetry.records[baseline:])
    # Construction records linked to frozen A4/A5/A8 artifacts belong to setup,
    # not per-case execution. Deduplicate by object identity within this phase.
    unique = {id(record): record for record in records}
    result = summarize_inference(unique.values())
    result["measurement_status"] = "observed" if observed else "uninstrumented"
    return result


def freeze_authored_package(root: Any, *, tools: dict[str, Any], family: str,
                            evidence_digest: str, directory: str | Path,
                            required_capabilities: Sequence[str],
                            review_seconds: float = 0.0, verification_seconds: float = 0.0,
                            maintenance_seconds: float = 0.0, construction_usd: float | None = None) -> FrozenExecution:
    """Freeze a genuine supplied authored Python workflow through the production package loader."""
    from jdsl.package.authoring import package_from_root
    from jdsl.package.export import export_jdsl, package_digest
    started = time.perf_counter()
    package = package_from_root(root, tool_contracts=tools, task_family=family)
    package.manifest.required_capabilities = list(required_capabilities)
    path = export_jdsl(package, Path(directory) / f"{family}_a4.jdsl")
    return FrozenExecution(key=family, bytes=path.read_bytes(), retained=True, digest=package_digest(package),
                           evidence_digest=evidence_digest, construction_seconds=time.perf_counter() - started,
                           review_seconds=review_seconds, verification_seconds=verification_seconds,
                           maintenance_seconds=maintenance_seconds, construction_usd=construction_usd)


def _scientific_status(config: ExperimentConfig) -> str:
    return "development_live" if config.backend == "live" else "offline_mock_infrastructure_only"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(_canonical(row) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _write_json_atomic(path: Path, value: Any) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    temporary.replace(path)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


__all__ = ["PRIMARY_ARMS", "VARIANT_ARMS", "AttemptCase", "ComparisonCase", "ComparisonFamily",
           "ConstructionLedger", "ConstructionSupply", "EvalEnv", "FamilyCandidates", "ModelRegistry",
           "ModelSpec", "PairedRun", "ProcedureMemory", "ReactiveProgram", "base_tool_instructions",
           "build_procedure", "evidence_fingerprint", "finalize_report", "freeze_authored_package",
           "judge_arm", "model_semantic",
           "named_tools", "prepare_candidates", "prepare_case", "run_attempt", "run_comparison"]
