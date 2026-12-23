"""Behavior-tree nodes and the tree-walking interpreter (no codegen).

seq=AND, sel=OR, act=call a tool, check=guard on the blackboard, predict=LLM
leaf, root=entry point. Every node ticks to a Status; determinism is in the
tree, the model only at predict.
"""

from __future__ import annotations

import enum
import inspect
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, get_args, get_origin, get_type_hints

if TYPE_CHECKING:
    from jdsl.package import BehaviorPackage, ToolContract

from jdsl.context import Ref, RunContext


class Status(enum.Enum):
    SUCCESS = "success"
    FAILURE = "failure"
    # The node ran correctly and determined that the task cannot be completed from
    # the evidence it was given. Distinct from FAILURE on purpose: a caller can
    # escalate "undecidable" instead of treating it as a defect, and a downstream
    # effect must not run.
    ABSTAINED = "abstained"

    def __bool__(self) -> bool: return self is Status.SUCCESS


class Node:
    """Base node. Subclasses implement `_tick`; `tick` wraps it with trace
    emission. Context is scoped to the subtree.

    `node_id` is the optional stable identity used by compiled artifacts:
    author-supplied via the DSL `id=` argument, otherwise a path-derived runtime
    id is assigned by `assign_runtime_ids` when a run is being traced. Tree path
    is deliberately not the *persistent* identity — a compiler may insert nodes."""
    context_system: str | None = None
    node_id: str | None = None
    _runtime_id: str | None = None

    def _tick(self, ctx: RunContext) -> Status: raise NotImplementedError

    def tick(self, ctx: RunContext) -> Status:
        """Public entry: emit enter/exit around the subclass `_tick` when tracing."""
        if ctx.trace_sink is None:
            return self._tick(ctx)
        from jdsl.trace.events import EventKind
        enter = ctx.emit(EventKind.NODE_ENTER, payload=self._trace_meta())
        parent = enter.event_id if enter is not None else None
        status = self._tick(ctx)
        ctx.emit(EventKind.NODE_EXIT, parent_event_id=parent,
                 payload={**self._trace_meta(), "status": status.value})
        return status

    def effective_id(self) -> str | None:
        """The id used in traces/IR: author id if set, else the runtime path id."""
        return self.node_id or self._runtime_id

    def _trace_meta(self) -> dict[str, Any]:
        return {"node_id": self.effective_id(), "type": type(self).__name__.lower(),
                "label": self.label()}

    def label(self) -> str:
        """Short human-readable label for rendering / write provenance."""
        return type(self).__name__.lower()

    def _children(self) -> list[tuple[str | None, Node]]:
        """(edge-label, child) pairs for rendering. Leaves return []."""
        return []

    def _run_with_context(self, ctx: RunContext, body: Callable[[], Status]) -> Status:
        if self.context_system is None: return body()
        ctx.window.push_system(self.context_system)
        try: return body()
        finally: ctx.window.pop_system()


@dataclass
class Action(Node):
    """Leaf calling a tool. SUCCESS = didn't raise; a returned Status is honored;
    any other return is stored under store_as.

    `requires` is an admissibility precondition for an effectful call: a mapping of
    {name: {ref|const}} that must equal the live value before the tool runs. It is
    checked *here*, in the same node as the effect, so a guard that was supposed to
    run earlier cannot be skipped, reordered away, or bypassed by editing the tree.
    A mismatch refuses the call — the tool is never invoked — and the trace names
    `inadmissible` as the reason, which is distinct from an unusable ref."""
    fn: Callable[..., Any]
    args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)
    store_as: str | None = None
    context_system: str | None = None
    raise_ref_error: bool = True
    requires: dict[str, Any] = field(default_factory=dict)
    effects: Any = None

    def _is_effectful(self) -> bool:
        effects = self.effects
        if effects is None:
            return False
        return not bool(getattr(effects, "read_only", True))

    def _tick(self, ctx: RunContext) -> Status:
        def body() -> Status:
            try:
                args = tuple(self._resolve(a, ctx) for a in self.args)
                kwargs = {k: self._resolve(v, ctx) for k, v in self.kwargs.items()}
            except KeyError as err:
                if not self.raise_ref_error:
                    # `reason` separates "the caller never supplied this input"
                    # from "the selection it supplied is not a valid element", so
                    # a reader of the trace knows which side to fix.
                    reason = getattr(err, "reason", "unresolved")
                    self._emit_result(ctx, error=err, error_reason=reason)
                    return Status.FAILURE
                raise
            if self.requires:
                unmet = self._unmet_requirements(ctx)
                if unmet is not None:
                    # The precondition did not hold, so this effect must not happen.
                    self._emit_result(ctx, error=unmet[0], error_reason="inadmissible",
                                      requirement=unmet[1])
                    return Status.FAILURE
            # P48: check and consume the call/effect allowance *before* dispatch.
            # Exhaustion is a controlled failure, never a late correction.
            effectful = self._is_effectful()
            if not ctx.reserve_call("tool", effect=effectful,
                                    node_id=self.effective_id()):
                self._emit_result(ctx, error="budget exceeded",
                                  error_reason="budget_exceeded")
                return Status.FAILURE
            # Tier-A gateway capture: record the *resolved* tool arguments so
            # the compiler can mine exact dataflow. Without this an Action calls fn
            # directly and its arguments never appear in the trace.
            self._emit_call(ctx, args, kwargs)
            try:
                result = self.fn(*args, **kwargs)
            except Exception as err:  # noqa: BLE001 — record the failure, then re-raise
                self._emit_result(ctx, error=err)
                raise
            if not isinstance(result, Status) and not ctx.check_output(
                    result, category="tool", node_id=self.effective_id()):
                self._emit_result(ctx, error="budget exceeded: output too large",
                                  error_reason="budget_exceeded")
                return Status.FAILURE
            self._emit_result(ctx, result=result)
            if isinstance(result, Status): return result
            if self.store_as is not None: ctx.blackboard.set(self.store_as, result, writer=self.label())
            return Status.SUCCESS
        return self._run_with_context(ctx, body)

    def _tool_name(self) -> str:
        return getattr(self.fn, "name", None) or getattr(self.fn, "__name__", "fn")

    def _emit_call(self, ctx: RunContext, args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        if ctx.trace_sink is None: return
        from jdsl.trace.events import EventKind
        arguments = dict(kwargs)
        for i, a in enumerate(args): arguments[f"_arg{i}"] = a
        started = ctx.emit(EventKind.TOOL_CALL_STARTED, actor="model", payload={
            "node_id": self.effective_id(), "store": self.store_as,
            "tool": {"host_name": self._tool_name(), "logical_id": None}, "arguments": arguments})
        self._call_event_id = started.event_id if started is not None else None

    def _unmet_requirements(self, ctx: RunContext) -> tuple[Any, dict[str, Any]] | None:
        """Return (error, record) for the first unmet precondition, else None.

        An absent ref is *unmet*, not satisfied: a precondition about a field that
        is not there cannot be shown to hold, and an irreversible effect must not
        run on an unproven condition."""
        from jdsl.ir.expr import _MISSING, RefError, resolve_path

        for name, spec in self.requires.items():
            if isinstance(spec, dict) and "const" in spec:
                expected = spec["const"]
            elif isinstance(spec, dict) and "ref" in spec:
                expected = resolve_path(spec["ref"], ctx.blackboard)
                if expected is _MISSING:
                    return (RefError(spec["ref"], f"required value {name!r} is absent"),
                            {"argument": name, "expected": spec, "actual": None,
                             "why": "absent"})
            else:
                expected = spec
            actual = resolve_path(name, ctx.blackboard)
            if actual is _MISSING or not _same_value(actual, expected):
                return (RefError(name, f"{name!r} does not satisfy the precondition"),
                        {"argument": name, "expected": expected,
                         "actual": None if actual is _MISSING else actual,
                         "why": "absent" if actual is _MISSING else "mismatch"})
        return None

    def _emit_result(self, ctx: RunContext, *, result: Any = None, error: Any = None,
                     error_reason: str | None = None,
                     requirement: dict[str, Any] | None = None) -> None:
        if ctx.trace_sink is None: return
        from jdsl.trace.events import EventKind
        parent = getattr(self, "_call_event_id", None)
        if error is not None or _looks_like_error(result):
            payload = {
                "node_id": self.effective_id(), "tool": {"host_name": self._tool_name()},
                "error": str(error if error is not None else result)}
            if error_reason is not None:
                payload["error_reason"] = error_reason
            if requirement is not None:
                payload["requirement"] = requirement
            ctx.emit(EventKind.TOOL_CALL_FAILED, actor="tool", parent_event_id=parent,
                     payload=payload)
        else:
            ctx.emit(EventKind.TOOL_CALL_COMPLETED, actor="tool", parent_event_id=parent, payload={
                "node_id": self.effective_id(), "store": self.store_as,
                "tool": {"host_name": self._tool_name()},
                "result": result if not isinstance(result, Status) else result.value})

    def label(self) -> str:
        name = getattr(self.fn, "name", None) or getattr(self.fn, "__name__", "fn")
        return f"act({name})" + (f" -> {self.store_as}" if self.store_as else "")

    @staticmethod
    def _resolve(value: Any, ctx: RunContext) -> Any:
        if isinstance(value, dict):
            return {key: Action._resolve(item, ctx) for key, item in value.items()}
        if isinstance(value, list):
            return [Action._resolve(item, ctx) for item in value]
        if not isinstance(value, Ref): return value
        if value.name in ctx.blackboard:
            return ctx.blackboard[value.name]
        # Compiled refs may be JSON paths (e.g. "orders[$selected_index].id")
        # rather than a bare key. Fall back to the restricted path resolver, which
        # raises a classified error so a bad selection is distinguishable from an
        # input the caller never supplied.
        from jdsl.ir.expr import resolve_or_raise
        return resolve_or_raise(value.name, ctx.blackboard, ctx.bindings)


@dataclass
class Sequence(Node):
    """Run children in order; fail fast (AND)."""
    children: list[Node] = field(default_factory=list)
    context_system: str | None = None

    def _tick(self, ctx: RunContext) -> Status:
        def body() -> Status:
            for child in self.children:
                status = child.tick(ctx)
                if status is not Status.SUCCESS:
                    # Abort on a refusal or an abstention, and preserve *which*: a
                    # sequence that flattened abstention into failure would hide
                    # the case a caller is supposed to escalate.
                    return status
            return Status.SUCCESS
        return self._run_with_context(ctx, body)

    def label(self) -> str: return "seq"
    def _children(self) -> list[tuple[str | None, Node]]: return [(None, c) for c in self.children]


@dataclass
class Selector(Node):
    """Try children until one succeeds (OR)."""
    children: list[Node] = field(default_factory=list)
    context_system: str | None = None

    def _tick(self, ctx: RunContext) -> Status:
        self._recovered_from: list[str] = []

        def body() -> Status:
            failed: list[str] = []
            for child in self.children:
                if child.tick(ctx) is Status.SUCCESS:
                    # record only on success: a selector where every lane failed
                    # recovered from nothing and must not claim otherwise.
                    self._recovered_from = failed
                    return Status.SUCCESS
                failed.append(child.effective_id() or child.label())
            return Status.FAILURE
        return self._run_with_context(ctx, body)

    def _trace_meta(self) -> dict[str, Any]:
        """Name the branches this selector had to skip.

        A recovered run ends SUCCESS, the same status a clean run reports, so
        without this a reader can only tell them apart by pairing enter/exit
        events and inferring that a failed child followed by a successful sibling
        means recovery. Recording the failed branch ids keeps a fallback distinct
        from a controlled failure and from a clean run.
        """
        meta = super()._trace_meta()
        recovered = getattr(self, "_recovered_from", None)
        if recovered:
            meta["recovered_from"] = list(recovered)
        return meta

    def label(self) -> str: return "sel"
    def _children(self) -> list[tuple[str | None, Node]]: return [(None, c) for c in self.children]


@dataclass
class Repeat(Node):
    """Run child up to `max` times, stopping early when `until` succeeds (checked
    after each pass). SUCCESS when `until` is satisfied — or when there's no
    `until` (a fixed loop). FAILURE if `max` is reached unsatisfied, or the child
    fails. Behavior-tree repeat/retry decorator; do-while, not while."""
    child: Node
    until: Node | None = None
    max: int = 3
    context_system: str | None = None

    def _tick(self, ctx: RunContext) -> Status:
        def body() -> Status:
            for _ in range(self.max):
                if self.child.tick(ctx) is Status.FAILURE: return Status.FAILURE
                if self.until is not None and self.until.tick(ctx) is Status.SUCCESS: return Status.SUCCESS
            return Status.SUCCESS if self.until is None else Status.FAILURE
        return self._run_with_context(ctx, body)

    def label(self) -> str: return f"repeat(max={self.max})"
    def _children(self) -> list[tuple[str | None, Node]]:
        return [(None, self.child)] + ([("until", self.until)] if self.until is not None else [])


@dataclass
class Check(Node):
    """Guard leaf: SUCCESS iff blackboard[key] matches equals. String matches are
    lenient — case-insensitive, whitespace- and surrounding-punctuation-trimmed —
    because the value is usually fuzzy model text ("Yes." should match "yes").
    Non-string values compare with plain ==."""
    key: str
    equals: Any
    context_system: str | None = None

    def _tick(self, ctx: RunContext) -> Status:
        return Status.SUCCESS if self._match(ctx.blackboard.get(self.key)) else Status.FAILURE

    def label(self) -> str: return f"check({self.key} == {self.equals!r})"

    def _match(self, actual: Any) -> bool:
        if isinstance(actual, str) and isinstance(self.equals, str):
            return self._norm(actual) == self._norm(self.equals)
        return actual == self.equals

    @staticmethod
    def _norm(s: str) -> str: return s.strip().strip(".!?,;:\"'").strip().casefold()


@dataclass
class Guard(Node):
    """Compiled state predicate: SUCCESS iff the restricted expression is
    true over the blackboard. This is the general guard `check` is too narrow
    for — it reads refs/paths and combines them with eq/in/and/or/…. The
    expression is a safe JSON tree, never arbitrary code."""
    expression: dict[str, Any]
    context_system: str | None = None

    def _tick(self, ctx: RunContext) -> Status:
        # A guard decides whether a protected effect may run, so an expression the
        # runtime cannot evaluate must refuse the branch rather than escape as an
        # exception or be read as permission. A malformed node, a type-broken
        # comparison and an unexpected operand all fail closed here; `evaluate`
        # already returns False for an *absent* field (see `ir.expr._compare`).
        from jdsl.ir.expr import evaluate
        try:
            held = bool(evaluate(self.expression, ctx.blackboard))
        except Exception:  # noqa: BLE001 - an unevaluable precondition refuses
            return Status.FAILURE
        return Status.SUCCESS if held else Status.FAILURE

    def label(self) -> str:
        op = next(iter(self.expression), "?") if isinstance(self.expression, dict) else "?"
        return f"guard({op})"


@dataclass
class GuardCall(Node):
    """Guard backed by a trusted runtime predicate (`guard_call`). Domain
    logic that exceeds the expression system references a named capability the
    runtime supplies; the package only names it, it never ships its code."""
    predicate: Callable[..., Any]
    arguments: dict[str, Any] = field(default_factory=dict)
    predicate_id: str | None = None
    context_system: str | None = None

    def _tick(self, ctx: RunContext) -> Status:
        args = {k: Action._resolve(v, ctx) for k, v in self.arguments.items()}
        return Status.SUCCESS if self.predicate(**args) else Status.FAILURE

    def label(self) -> str: return f"guard_call({self.predicate_id or getattr(self.predicate, '__name__', '?')})"


@dataclass
class Predict(Node):
    """DSPy-style LLM leaf: read input fields, ask for output fields as JSON,
    write them back. FAILURE if nothing parseable comes back.

    `output_schemas` (from compiled signatures) attaches a JSON-schema fragment
    per output; when present the parsed value is coerced to the declared type and
    validated (integer index, enum, …) before it is written. Absent (the authoring
    default) leaves behavior unchanged — a single free-text output stored verbatim."""
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    instructions: str | None = None
    context_system: str | None = None
    output_schemas: dict[str, dict[str, Any]] | None = None
    signature_id: str | None = None
    input_sources: dict[str, str] | None = None
    examples: list[dict[str, Any]] = field(default_factory=list)
    # When set, a reply of exactly the abstain token returns ABSTAINED instead of
    # FAILURE. Opt-in because a leaf that accepted "abstain" without being asked
    # would turn a broken response into a policy decision.
    allow_abstain: bool = False
    # When set, an integer output is bounded by the length of this blackboard path,
    # so an out-of-range selection is refused at the leaf and stated in the prompt.
    bound_to: str | None = None

    def _tick(self, ctx: RunContext) -> Status:
        def body() -> Status:
            model = ctx.require_model()
            # State flows via the blackboard, so leaves don't leak raw output into
            # each other's prompts (and the message list always starts with `user`).
            prompt = self._build_prompt(ctx)
            request = self._emit_model_request(ctx, prompt)
            parent = request.event_id if request is not None else None
            t0 = time.monotonic()
            if not ctx.reserve_call("model", node_id=self.effective_id()):
                self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                          status=Status.FAILURE,
                                          error="budget exceeded: model call")
                return Status.FAILURE
            try:
                text = model.generate(system=ctx.window.system,
                                      messages=[{"role": "user", "content": prompt}],
                                      model_id=ctx.model_id)
            except Exception as err:  # noqa: BLE001 — trace the failed model turn, then preserve behavior
                self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                          status=Status.FAILURE, error=str(err))
                raise
            if not ctx.check_output(text, category="model", node_id=self.effective_id()):
                self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                          raw_output=text, parsed_output=None,
                                          status=Status.FAILURE,
                                          error="budget exceeded: output too large")
                return Status.FAILURE
            # single free-text output: store the reply verbatim (no JSON envelope,
            # which otherwise makes the model reason about the wrapper, not the task).
            if len(self.outputs) == 1:
                text = text.strip()
                if not text:
                    self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                              raw_output=text, parsed_output=None,
                                              status=Status.FAILURE, error="empty model output")
                    return Status.FAILURE
                if self.allow_abstain and _is_abstention(text):
                    # The leaf looked and could not decide. Nothing is written, so
                    # no later node can consume a partial or stale value.
                    self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                              raw_output=text, parsed_output=None,
                                              status=Status.ABSTAINED)
                    return Status.ABSTAINED
                value, ok = self._coerce(self.outputs[0], text, ctx.blackboard)
                if not ok:
                    self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                              raw_output=text, parsed_output=value,
                                              status=Status.FAILURE, error="output validation failed")
                    return Status.FAILURE
                self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                          raw_output=text, parsed_output=value, status=Status.SUCCESS)
                ctx.blackboard.set(self.outputs[0], value, writer=self.label())
                self._record_bindings(ctx)
                return Status.SUCCESS
            parsed = self._parse(text)
            if parsed is None:
                self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                          raw_output=text, parsed_output=None,
                                          status=Status.FAILURE, error="model output is not parseable JSON")
                return Status.FAILURE
            if self.allow_abstain and _declares_abstention(
                    parsed, self.outputs, tuple(self.output_schemas or ())):
                self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                          raw_output=text, parsed_output=None,
                                          status=Status.ABSTAINED)
                return Status.ABSTAINED
            coerced: dict[str, Any] = {}
            for key in self.outputs:
                value, ok = self._coerce(key, parsed.get(key), ctx.blackboard)
                if not ok:
                    self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                              raw_output=text, parsed_output={**coerced, key: value},
                                              status=Status.FAILURE,
                                              error=f"output validation failed for {key}")
                    return Status.FAILURE
                coerced[key] = value
            self._emit_model_response(ctx, parent_event_id=parent, elapsed_ms=_ms_float(t0),
                                      raw_output=text, parsed_output=coerced, status=Status.SUCCESS)
            for key, value in coerced.items():
                ctx.blackboard.set(key, value, writer=self.label())
            self._record_bindings(ctx)
            return Status.SUCCESS
        return self._run_with_context(ctx, body)

    def _emit_model_request(self, ctx: RunContext, prompt: str) -> Any:
        if ctx.trace_sink is None:
            return None
        from jdsl.trace.events import EventKind
        return ctx.emit(EventKind.MODEL_REQUESTED, actor="model", payload={
            "node_id": self.effective_id(),
            "signature_id": self.signature_id,
            "kind": "predict",
            "model_id": ctx.model_id,
            "input_fields": list(self.inputs),
            "inputs": self._input_values(ctx),
            "output_fields": list(self.outputs),
            "outputs": [{"name": name, "schema": (self.output_schemas or {}).get(name)}
                        for name in self.outputs],
            "prompt": prompt,
        })

    def _emit_model_response(self, ctx: RunContext, *, parent_event_id: str | None,
                             elapsed_ms: float, status: Status, raw_output: Any = None,
                             parsed_output: Any = None, error: str | None = None) -> None:
        if ctx.trace_sink is None:
            return
        from jdsl.trace.events import EventKind
        payload = {
            "node_id": self.effective_id(),
            "signature_id": self.signature_id,
            "kind": "predict",
            "model_id": ctx.model_id,
            "output_fields": list(self.outputs),
            "raw_output": raw_output,
            "parsed_output": parsed_output,
            "elapsed_ms": elapsed_ms,
            "status": status.value,
        }
        if error is not None:
            payload["error"] = error
        ctx.emit(EventKind.MODEL_RESPONDED, actor="model", parent_event_id=parent_event_id,
                 payload=payload)

    def _coerce(self, key: str, value: Any,
                blackboard: dict[str, Any] | None = None) -> tuple[Any, bool]:
        """Coerce/validate `value` against the output schema for `key`. Returns
        (value, ok); ok=False signals a validation failure (leaf -> FAILURE)."""
        schema = (self.output_schemas or {}).get(key)
        if not schema: return value, True
        typ = schema.get("type")
        # `bool` is a subclass of `int` in Python, so `True == 1` would pass an
        # integer schema and select a row the model never chose. A numeric slot
        # therefore refuses a boolean outright; if the value really is a flag it
        # belongs in a `boolean`-typed output.
        if typ in ("integer", "number") and isinstance(value, bool):
            return value, False
        try:
            if typ == "integer" and not isinstance(value, bool):
                value = int(str(value).strip())
            elif typ == "number" and not isinstance(value, bool):
                value = float(str(value).strip())
            elif typ == "boolean":
                value = str(value).strip().lower() in ("true", "yes", "1")
            elif typ == "string":
                value = str(value)
        except (TypeError, ValueError):
            return value, False
        enum = schema.get("enum")
        if enum is not None and not any(
                value == allowed and isinstance(value, bool) == isinstance(allowed, bool)
                for allowed in enum):
            # Membership alone is not enough: `True == 1`, so a boolean reply
            # would match a numeric enum. Require the same JSON kind as well.
            return value, False
        if "minimum" in schema and isinstance(value, (int, float)) and value < schema["minimum"]:
            return value, False
        if "maximum" in schema and isinstance(value, (int, float)) and value > schema["maximum"]:
            return value, False
        if self.bound_to and blackboard:
            # An index into a known candidate list is at most len-1. Checked here so
            # an out-of-range answer is refused at the leaf that produced it, rather
            # than later at the ref that consumes it. Opt-in: a leaf without
            # `bound_to` assumes nothing about the collection.
            from jdsl.ir.expr import _MISSING, candidate_collection, resolve_path
            bound = candidate_collection(resolve_path(self.bound_to, blackboard))
            if (bound is not _MISSING and isinstance(bound, (list, tuple))
                    and isinstance(value, int) and not isinstance(value, bool)
                    and not 0 <= value < len(bound)):
                return value, False
        return value, True

    def _record_bindings(self, ctx: RunContext) -> None:
        """Bind each integer output to the version of the collection *up to the row
        it chose*.

        A position means "the element at this index", which is fixed by everything
        at or before it. Rows appended later do not change which row index 0 names,
        so only `collection[:index+1]` is fingerprinted — binding the whole list
        would refuse a correct selection merely because the list grew. The consumer
        revalidates the same prefix; see `binding_conflicts`.
        """
        from jdsl.ir.expr import fingerprint, resolve_path

        for out in self.outputs:
            value = ctx.blackboard.get(out)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                continue
            bound: dict[str, str] = {}
            for name in self.inputs:
                source = (self.input_sources or {}).get(name, name).removeprefix("blackboard.")
                from jdsl.ir.expr import candidate_collection
                collection = candidate_collection(resolve_path(source, ctx.blackboard))
                if isinstance(collection, (list, tuple)) and value < len(collection):
                    bound[source] = fingerprint(collection[:value + 1])
            if bound:
                ctx.bindings[out] = bound

    def label(self) -> str:
        return f"predict({', '.join(self.inputs)} -> {', '.join(self.outputs)})"

    def _build_prompt(self, ctx: RunContext) -> str:
        bound_values: dict[str, int] = {}
        if self.bound_to:
            from jdsl.ir.expr import _MISSING, candidate_collection, resolve_path
            collection = candidate_collection(resolve_path(self.bound_to, ctx.blackboard))
            if collection is not _MISSING and isinstance(collection, (list, tuple)):
                for out in self.outputs:
                    bound_values[out] = len(collection)
        prompt = render_signature_prompt(
            self.instructions, self.inputs, self.outputs, self.examples,
            values=self._input_values(ctx),
            schemas=self.output_schemas,
            allow_abstain=self.allow_abstain,
            bound_values=bound_values,
        )
        # P42: the prompt is the outbound surface, so authored instruction text and
        # examples are scrubbed too — not only the values interpolated from state.
        if ctx.redactor is not None:
            prompt = ctx.redactor.redact_text(prompt)
        return prompt

    def _input_values(self, ctx: RunContext) -> dict[str, Any]:
        return _resolve_signature_inputs(self.inputs, self.input_sources, ctx)

    @staticmethod
    def _parse(text: str) -> dict[str, Any] | None:
        try: return json.loads(text)
        except json.JSONDecodeError: pass
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match: return None
        try: return json.loads(match.group(0))
        except json.JSONDecodeError: return None


_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean"}

# The single token a leaf may reply to decline. One word, not a phrase, so a leaf
# that was not asked cannot stumble into it.
ABSTAIN_TOKEN = "abstain"


def _json_type(annotation: Any) -> dict[str, Any]:
    """Map a Python annotation to a JSON-schema fragment. Scalars map directly;
    list/tuple/set map to an array with an `items` type; anything else -> string."""
    if annotation in _JSON_TYPES: return {"type": _JSON_TYPES[annotation]}
    if annotation in (list, tuple, set) or get_origin(annotation) in (list, tuple, set):
        args = get_args(annotation)
        item = _JSON_TYPES.get(args[0], "string") if args else "string"
        return {"type": "array", "items": {"type": item}}
    return {"type": "string"}


def _tool_schema(fn: Callable[..., Any]) -> dict[str, Any]:
    """A JSON schema for fn's parameters, from its signature/annotations. Args
    without a default are required; unannotated args default to string. Uses
    get_type_hints so `from __future__ import annotations` (stringized hints)
    still resolves to real types."""
    try: hints = get_type_hints(fn)
    except Exception: hints = {}  # unresolvable forward refs -> treat all as string
    props: dict[str, Any] = {}
    required: list[str] = []
    for name, p in inspect.signature(fn).parameters.items():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD): continue
        props[name] = _json_type(hints.get(name))
        if p.default is inspect.Parameter.empty: required.append(name)
    return {"type": "object", "properties": props, "required": required}


def _is_abstention(text: str) -> bool:
    """The reply is the declared abstain token and nothing else.

    Trailing punctuation is tolerated (models add a period); anything else is not,
    so "abstain from cancelling this order" stays an unusable answer rather than
    becoming a decision.
    """
    return text.strip().strip(".!;:").strip().casefold() == ABSTAIN_TOKEN


def _declares_abstention(parsed: dict[str, Any], outputs: tuple[str, ...],
                         schema_keys: tuple[str, ...] = ()) -> bool:
    """A JSON envelope abstains by giving null for the value it was meant to decide.

    For a leaf with one output that is trivially that output. For a leaf with
    several, the decision is the typed one — the field carrying an output schema —
    because a null *reason* alongside a real selection is a normal answer, while a
    null selection is a refusal.
    """
    decided = [key for key in outputs if key in schema_keys] or list(outputs[:1])
    return any(key in parsed and parsed[key] is None for key in decided)


def _same_value(a: Any, b: Any) -> bool:
    """Equality that keeps a flag from matching a number.

    `True == 1` in Python, so a bare `==` would let a requirement written for `1`
    be satisfied by `True` at a policy boundary, where a flag and a number are not
    interchangeable. Everything else compares normally."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def _looks_like_error(result: Any) -> bool:
    """Heuristic for a tool observation that reports failure — used only to label
    a trace event tool.call.completed vs tool.call.failed. tau-bench and most
    tools prefix errors with 'Error: ...'; jdsl's own bridges use 'error:'."""
    return str(result).strip().lower().startswith("error")


def _ms_float(t0: float) -> float:
    return round((time.monotonic() - t0) * 1000, 3)


def _resolve_signature_inputs(
    names: tuple[str, ...], sources: dict[str, str] | None, ctx: RunContext
) -> dict[str, Any]:
    from jdsl.ir.expr import _MISSING, resolve_path

    values: dict[str, Any] = {}
    for name in names:
        source = (sources or {}).get(name, name).removeprefix("blackboard.")
        value = resolve_path(source, ctx.blackboard)
        # P42: the prompt is an outbound surface. A redacting run sends the
        # pseudonymized form while the blackboard and tool arguments stay raw.
        values[name] = None if value is _MISSING else ctx.prompt_value(value)
    return values


def render_signature_prompt(
    instruction: str | None,
    inputs: tuple[str, ...],
    outputs: tuple[str, ...],
    examples: list[dict[str, Any]],
    *,
    values: dict[str, Any] | None = None,
    react: bool = False,
    max_value_chars: int | None = None,
    schemas: dict[str, dict[str, Any]] | None = None,
    allow_abstain: bool = False,
    bound_values: dict[str, int] | None = None,
) -> str:
    """Render the signature prompt consistently for runtime and editor preview.

    P20: each rendered input is capped so a huge observation cannot blow the
    prompt budget. Truncation is visible (`…[truncated N items]`) so the model
    knows it is not seeing the whole value.

    B07: the output constraint is stated, not merely enforced afterwards. A model
    that is asked for an index without being told the type or the count has no
    in-prompt reason to answer in range; validation catches it, but the cheaper
    fix is to say what a valid answer looks like. `schemas` carries the declared
    output schemas, `bound_values` an already-known upper bound (a candidate
    count), and `allow_abstain` offers the decline token. All are optional, so a
    schema-less authored leaf renders exactly as before.
    """
    limit = _MAX_RENDERED_VALUE_CHARS if max_value_chars is None else max_value_chars
    lines: list[str] = []
    if instruction:
        lines.append(instruction)
    if examples:
        lines.append("Examples:")
    for example in examples:
        lines.append(f"Input: {json.dumps(example.get('input', {}), sort_keys=True, default=str)}")
        lines.append(f"Output: {json.dumps(example.get('output', {}), sort_keys=True, default=str)}")
    if inputs:
        lines.append("Given these inputs:")
        values = values or {}
        lines.extend(f"- {name}: {_render_input_value(values.get(name), limit)}" for name in inputs)
    for name, rule in _output_constraints(outputs, schemas, bound_values).items():
        lines.append(f"{name} must be {rule}.")
    if react:
        lines.append("Use the available tools as needed, then give your final answer as plain text.")
    elif len(outputs) == 1:
        lines.append(f"Provide {outputs[0]} as your entire response — no preamble, no labels, no JSON.")
    else:
        lines.append(
            f"Respond with ONLY a JSON object containing exactly these keys: "
            f"{', '.join(outputs)}. No prose, no code fences."
        )
    if allow_abstain:
        lines.append(f'If the inputs do not determine {outputs[0]}, answer exactly '
                     f'"{ABSTAIN_TOKEN}" instead of guessing.')
    return "\n".join(lines)


def _output_constraints(outputs: tuple[str, ...], schemas: dict[str, dict[str, Any]] | None,
                        bound_values: dict[str, int] | None) -> dict[str, str]:
    """A plain-language statement of each output's declared constraint.

    Deliberately limited to what the validator actually enforces — type, enum,
    minimum, maximum — and to a bound the caller has supplied. Nothing is asserted
    that `_coerce` would not also reject, so the prompt cannot describe a rule the
    leaf does not apply.
    """
    rules: dict[str, str] = {}
    for name in outputs:
        schema = (schemas or {}).get(name) or {}
        parts: list[str] = []
        enum = schema.get("enum")
        if enum is not None:
            parts.append("one of " + ", ".join(json.dumps(v, default=str) for v in enum))
        else:
            typ = schema.get("type")
            if typ:
                parts.append({"integer": "a whole number", "number": "a number",
                              "boolean": "true or false"}.get(typ, f"a {typ}"))
        low, high = schema.get("minimum"), schema.get("maximum")
        if high is None and bound_values and name in bound_values:
            # an index into n candidates is at most n-1
            high = bound_values[name] - 1
        if low is not None and high is not None:
            parts.append(f"from {low} to {high} inclusive")
        elif low is not None:
            parts.append(f"at least {low}")
        elif high is not None:
            parts.append(f"at most {high}")
        if parts:
            rules[name] = " ".join(parts)
    return rules


_MAX_RENDERED_VALUE_CHARS = 2000


def _render_input_value(value: Any, limit: int) -> str:
    """repr(value), bounded to roughly `limit` chars with a visible marker."""
    text = repr(value)
    if len(text) <= limit:
        return text
    if isinstance(value, (list, tuple)):
        return _truncate_items(list(value), limit)
    if isinstance(value, dict):
        return _truncate_mapping(value, limit)
    omitted = len(text) - limit
    return f"{text[:limit]}…[truncated {omitted} chars]"


def _truncate_items(items: list[Any], limit: int) -> str:
    shown: list[Any] = []
    for item in items:
        if len(repr([*shown, item])) > limit:
            break
        shown.append(item)
    omitted = len(items) - len(shown)
    marker = f"…[truncated {omitted} items]"
    if not shown:
        return marker
    return f"{repr(shown)[:-1]}, {marker}]"


def _truncate_mapping(value: dict[Any, Any], limit: int) -> str:
    shown: dict[Any, Any] = {}
    for key, item in value.items():
        if len(repr({**shown, key: item})) > limit:
            break
        shown[key] = item
    omitted = len(value) - len(shown)
    marker = f"…[truncated {omitted} items]"
    if not shown:
        return marker
    return f"{repr(shown)[:-1]}, {marker}}}"


def assign_runtime_ids(root: Node) -> None:
    """Assign path-derived `_runtime_id`s to every node lacking an author id.

    The id is the structural path from the root (e.g. `root/seq.0/act.1`). It is a
    *runtime* identity only — stable across a single tree's formatting, but the
    persistent package identity is the author-supplied `node_id`, since a compiler
    may insert nodes and shift paths."""
    def walk(node: Node, path: str) -> None:
        node._runtime_id = node._runtime_id or path
        for i, (_edge, child) in enumerate(node._children()):
            walk(child, f"{path}/{type(child).__name__.lower()}.{i}")
    walk(root, type(root).__name__.lower())


@dataclass
class React(Node):
    """Agentic LLM leaf: the model reasons and calls @tools in a loop (native
    provider function-calling) until it answers. Reads input fields, runs each
    tool the model picks, feeds results back, and writes the final answer to the
    single output field. FAILURE if the model answers empty or `max_steps` is hit
    without a final answer."""
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    tools: list[Any] = field(default_factory=list)
    instructions: str | None = None
    max_steps: int = 6
    context_system: str | None = None
    input_sources: dict[str, str] | None = None
    examples: list[dict[str, Any]] = field(default_factory=list)

    def _tick(self, ctx: RunContext) -> Status:
        # PR2: react is the largest trace gap in the runtime — its internal tool
        # trajectory used to stay local and only the final answer hit the
        # blackboard. We emit the whole loop (model turns + every tool call) so
        # the compiler can mine dataflow, recovery, and tool visibility.
        from jdsl.trace.events import EventKind

        def body() -> Status:
            model = ctx.require_model()
            by_name = {t.name: t for t in self.tools}
            specs = [{"name": t.name, "description": t.description, "parameters": _tool_schema(t.fn)}
                     for t in self.tools]
            ctx.emit(EventKind.REACT_STARTED, payload={"node_id": self.effective_id(),
                     "inputs": list(self.inputs), "outputs": list(self.outputs)})
            ctx.emit(EventKind.TOOLSET_EXPOSED, payload={"node_id": self.effective_id(),
                     "tools": [{"host_name": t.name, "description": t.description} for t in self.tools]})
            history: list[dict[str, Any]] = [{"role": "user", "content": self._build_prompt(ctx)}]
            for _ in range(self.max_steps):
                ctx.emit(EventKind.MODEL_REQUESTED, actor="model",
                         payload={"node_id": self.effective_id(), "tools": [t.name for t in self.tools]})
                if not ctx.reserve_call("model", node_id=self.effective_id()):
                    ctx.emit(EventKind.REACT_FINISHED, payload={
                        "node_id": self.effective_id(), "status": Status.FAILURE.value})
                    return Status.FAILURE
                turn = model.converse(system=ctx.window.system, messages=history,
                                      tools=specs, model_id=ctx.model_id)
                ctx.emit(EventKind.MODEL_RESPONDED, actor="model", payload={
                    "node_id": self.effective_id(), "text": turn.text,
                    "tool_calls": [{"name": c.name, "arguments": c.arguments} for c in turn.tool_calls]})
                if not turn.tool_calls:
                    answer = turn.text.strip()
                    if not answer:
                        ctx.emit(EventKind.REACT_FINISHED, payload={"node_id": self.effective_id(),
                                 "status": Status.FAILURE.value})
                        return Status.FAILURE
                    ctx.blackboard.set(self.outputs[0], answer, writer=self.label())
                    ctx.emit(EventKind.REACT_FINISHED, payload={"node_id": self.effective_id(),
                             "status": Status.SUCCESS.value})
                    return Status.SUCCESS
                history.append({"role": "assistant", "content": turn.text, "tool_calls": turn.tool_calls})
                for call in turn.tool_calls:
                    tool = by_name.get(call.name)
                    started = ctx.emit(EventKind.TOOL_CALL_STARTED, actor="model", payload={
                        "node_id": self.effective_id(),
                        "tool": {"host_name": call.name, "logical_id": None},
                        "arguments": call.arguments})
                    parent = started.event_id if started is not None else None
                    effects = getattr(tool, "effects", None) if tool else None
                    effectful = effects is not None and not bool(getattr(effects, "read_only", True))
                    if not ctx.reserve_call("tool", effect=effectful,
                                            node_id=self.effective_id()):
                        ctx.emit(EventKind.REACT_FINISHED, payload={
                            "node_id": self.effective_id(), "status": Status.FAILURE.value})
                        return Status.FAILURE
                    try:
                        result = tool(**call.arguments) if tool else f"error: no tool named {call.name!r}"
                    except Exception as err:  # noqa: BLE001 — surface tool errors to the model, don't crash
                        result = f"error: {err}"
                    if not ctx.check_output(result, category="tool",
                                            node_id=self.effective_id()):
                        ctx.emit(EventKind.REACT_FINISHED, payload={
                            "node_id": self.effective_id(), "status": Status.FAILURE.value})
                        return Status.FAILURE
                    if _looks_like_error(result) or tool is None:
                        ctx.emit(EventKind.TOOL_CALL_FAILED, actor="tool", parent_event_id=parent,
                                 payload={"node_id": self.effective_id(),
                                          "tool": {"host_name": call.name}, "error": str(result)})
                    else:
                        ctx.emit(EventKind.TOOL_CALL_COMPLETED, actor="tool", parent_event_id=parent,
                                 payload={"node_id": self.effective_id(),
                                          "tool": {"host_name": call.name}, "result": result})
                    history.append({"role": "tool", "tool_call_id": call.id,
                                    "name": call.name,
                                    "content": (ctx.redactor.redact_text(str(result))
                                                if ctx.redactor is not None else str(result))})
            ctx.emit(EventKind.REACT_FINISHED, payload={"node_id": self.effective_id(),
                     "status": Status.FAILURE.value})
            return Status.FAILURE  # ran out of steps without a final answer
        return self._run_with_context(ctx, body)

    def _build_prompt(self, ctx: RunContext) -> str:
        prompt = render_signature_prompt(
            self.instructions, self.inputs, self.outputs, self.examples,
            values=_resolve_signature_inputs(self.inputs, self.input_sources, ctx),
            react=True,
        )
        # P42: the react leaf builds a history and forwards tool results verbatim,
        # so the prompt is scrubbed here as well as the tool observations it starts
        # from. The raw values stay on the blackboard.
        if ctx.redactor is not None:
            prompt = ctx.redactor.redact_text(prompt)
        return prompt

    def label(self) -> str:
        names = ", ".join(t.name for t in self.tools)
        return f"react({', '.join(self.inputs)} -> {', '.join(self.outputs)}, tools=[{names}])"


@dataclass
class Decorator(Node):
    """Base for single-child wrappers ('a behaviour wearing a different hat'):
    they transform a child's status without introducing a new composite type."""
    child: Node
    context_system: str | None = None

    def _children(self) -> list[tuple[str | None, Node]]: return [(None, self.child)]


@dataclass
class Invert(Decorator):
    """Flip the child's status: SUCCESS <-> FAILURE."""
    def _tick(self, ctx: RunContext) -> Status:
        def body() -> Status:
            return Status.FAILURE if self.child.tick(ctx) is Status.SUCCESS else Status.SUCCESS
        return self._run_with_context(ctx, body)

    def label(self) -> str: return "invert"


@dataclass
class Optional(Decorator):
    """Fail-soft: run the child but always report SUCCESS, so a failing step never
    aborts its parent sequence (py_trees' FailureIsSuccess)."""
    def _tick(self, ctx: RunContext) -> Status:
        def body() -> Status:
            self.child.tick(ctx)
            return Status.SUCCESS
        return self._run_with_context(ctx, body)

    def label(self) -> str: return "optional"


@dataclass
class Timeout(Decorator):
    """Run the child with a wall-clock bound; FAILURE if it doesn't finish in
    `seconds`. The child runs in a worker thread — on timeout it is abandoned
    (Python can't kill it), so use this for read-only/idempotent work like an LLM
    or lookup call."""
    seconds: float = 30.0

    def _tick(self, ctx: RunContext) -> Status:
        import concurrent.futures
        def body() -> Status:
            # Do not use a context manager: its shutdown waits for the worker,
            # which would turn an abandoned timeout into a blocking call. The
            # thread cannot be killed in Python, so we abandon it explicitly and
            # record any effect it may still commit as uncertain.
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            future = pool.submit(self.child.tick, ctx)
            try:
                return future.result(timeout=self.seconds)
            except concurrent.futures.TimeoutError:
                pool.shutdown(wait=False)
                effectful = self._effectful_descendants()
                for node in effectful:
                    ctx.record_uncertain_effect(
                        node_id=node.effective_id(), tool=node._tool_name()
                        if isinstance(node, Action) else node.effective_id(),
                        reason="timeout_abandoned_worker",
                        detail=f"timeout({self.seconds}s) abandoned a worker; "
                               "the thread cannot be cancelled")
                return Status.FAILURE
            finally:
                # For a completed/failed future this releases the worker; for a
                # timed-out one wait=False was already set above.
                if future.done():
                    pool.shutdown(wait=False)
        return self._run_with_context(ctx, body)

    def _effectful_descendants(self) -> list[Node]:
        out: list[Node] = []
        stack = [self.child]
        while stack:
            current = stack.pop()
            if isinstance(current, Action) and current._is_effectful():
                out.append(current)
            stack.extend(child for _edge, child in current._children())
        return out

    def label(self) -> str: return f"timeout({self.seconds}s)"


@dataclass
class OneShot(Decorator):
    """Run the child at most once per run; latch and replay its status on any
    later tick (only observable inside a repeat/loop). State is per-run."""
    def _tick(self, ctx: RunContext) -> Status:
        def body() -> Status:
            key = id(self)
            if key not in ctx.state:
                ctx.state[key] = self.child.tick(ctx)
            return ctx.state[key]
        return self._run_with_context(ctx, body)

    def label(self) -> str: return "oneshot"


@dataclass
class Root(Node):
    """Entry point: one child + name/system/model. Also a builder."""
    name: str
    child: Node | None = None
    context_system: str | None = None
    model_id: str | None = None

    def model(self, model_id: str) -> Root: self.model_id = model_id; return self
    def do(self, child: Node) -> Root: self.child = child; return self

    def to_package(self, *, tool_contracts: dict[str, ToolContract] | None = None,
                   task_family: str = "", version: str = "0.1.0",
                   redactor: Any = None) -> BehaviorPackage:
        """Build a portable package from this tree without changing direct run().

        `tool_contracts` maps each callable's exposed name to its portable
        ToolContract. Python implementations are never embedded in the package.
        """
        from jdsl.package.authoring import package_from_root
        return package_from_root(self, tool_contracts=tool_contracts,
                                 task_family=task_family, version=version,
                                 redactor=redactor)

    def _tick(self, ctx: RunContext) -> Status:
        if self.child is None: raise RuntimeError(f"Root {self.name!r} has no child; call .do(...) on it.")
        if ctx.model_id is None: ctx.model_id = self.model_id
        return self._run_with_context(ctx, lambda: self.child.tick(ctx))

    def label(self) -> str:
        return f"root {self.name!r}" + (f" [{self.model_id}]" if self.model_id else "")

    def _children(self) -> list[tuple[str | None, Node]]:
        return [(None, self.child)] if self.child is not None else []

    def run(self, *, model: Any = None, trace_sink: Any = None, capture_id: str = "cap_local",
            episode_id: str = "ep_local", trace_source: Any = None,
            budget: Any = None, max_tool_calls: int | None = None,
            max_model_calls: int | None = None, max_effect_calls: int | None = None,
            max_wall_seconds: float | None = None, max_output_chars: int | None = None,
            max_retries: int = 0, redactor: Any = None, **inputs: Any) -> RunContext:
        """Execute the skill and return the final RunContext (read ctx.blackboard).

        Pass a `trace_sink` to capture a canonical event stream for this run
        (episode `episode_id` under `capture_id`); omit it and the run is
        untraced and behaves exactly as before.

        Pass a `redactor` to send redacted values to the model and to the model
        events while the blackboard keeps the raw values (P42)."""
        from jdsl.context import Blackboard
        if model is None and self.model_id is not None:
            from jdsl.provider import LanguageModel
            model = LanguageModel.from_config()
        if trace_sink is not None:
            assign_runtime_ids(self)
        from jdsl.context import RunBudget
        run_budget = budget if budget is not None else RunBudget(
            max_tool_calls=max_tool_calls, max_model_calls=max_model_calls,
            max_effect_calls=max_effect_calls, max_wall_seconds=max_wall_seconds,
            max_output_chars=max_output_chars, max_retries=max_retries)
        ctx = RunContext(blackboard=Blackboard(inputs), model=model, model_id=self.model_id,
                         trace_sink=trace_sink, capture_id=capture_id, episode_id=episode_id,
                         trace_source=trace_source, budget=run_budget, redactor=redactor)
        if trace_sink is not None:
            from jdsl.trace.events import EventKind
            ctx.emit(EventKind.EPISODE_STARTED, payload={"skill": self.name, "inputs": dict(inputs)})
        ctx.status = self.tick(ctx)
        if trace_sink is not None:
            from jdsl.trace.events import EventKind
            ctx.emit(EventKind.EPISODE_FINISHED, payload={"skill": self.name})
        return ctx
