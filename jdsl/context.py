"""Runtime state threaded through a run: the blackboard, the context window,
and the model handle. Nodes read/write the blackboard and scope system text on
the window as the tree is walked."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # avoid an import cycle with provider
    from jdsl.provider import LanguageModel
    from jdsl.trace.events import EventSource, TraceEvent
    from jdsl.trace.sink import TraceSink


@dataclass
class Write:
    """One record of a blackboard write: what, to what, by whom, over what."""
    key: str
    value: Any
    writer: str
    previous: Any = None
    overwrote: bool = False  # a *different* writer had already set this key


class Blackboard(dict[str, Any]):
    """Shared key/value store for one run — a dict with provenance. Every write is
    recorded in `activity` with its writer, and overwrites by a different writer are
    flagged (the silent-clobber bug when two leaves share an output name). Read with
    normal dict access; write via set(key, value, writer=...) to attribute it."""

    def __init__(self, initial: dict[str, Any] | None = None, /, **kwargs: Any) -> None:
        super().__init__()
        self.activity: list[Write] = []
        self._writer: dict[str, str] = {}
        # optional trace hook: RunContext installs a callback so every write can be
        # emitted as a blackboard.write event without the blackboard
        # needing to know about the trace layer. None => no capture, no overhead.
        self.on_write: Callable[[Write], None] | None = None
        for k, v in {**(initial or {}), **kwargs}.items():
            self.set(k, v, writer="input")

    def set(self, key: str, value: Any, *, writer: str = "?") -> Any:
        prev = self.get(key)
        overwrote = key in self and self._writer.get(key) not in (None, writer)
        super().__setitem__(key, value)
        self._writer[key] = writer
        record = Write(key, value, writer, prev, overwrote)
        self.activity.append(record)
        if self.on_write is not None:
            self.on_write(record)
        return value

    def __setitem__(self, key: str, value: Any) -> None: self.set(key, value)

    def who_wrote(self, key: str) -> str | None: return self._writer.get(key)

    def clobbers(self) -> list[Write]: return [w for w in self.activity if w.overwrote]


@dataclass(frozen=True)
class Ref:
    """Placeholder for blackboard[name], resolved when an act runs."""
    name: str


@dataclass
class ToolCall:
    """A provider-neutral tool call the model asked for: name + parsed arguments."""
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ModelTurn:
    """One provider-neutral assistant turn: free text and/or tool calls. Empty
    tool_calls means the model is done and `text` is its final answer."""
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


@dataclass
class ContextWindow:
    """A stack of system fragments, pushed/popped so context is subtree-scoped."""
    _system: list[str] = field(default_factory=list)

    def push_system(self, text: str) -> None: self._system.append(text)
    def pop_system(self) -> None:
        if self._system: self._system.pop()

    @property
    def system(self) -> str: return "\n\n".join(self._system)


@dataclass
class RunBudget:
    """Per-run dispatch ceilings (P48).

    Every limit is checked *before* a model or tool call is dispatched. A limit
    of ``None`` means unlimited. Exceeding a limit fails the current node closed
    and records the category; it never lets a call through and records it after
    the fact. A wall-clock timeout on a worker thread abandons rather than
    cancels that thread, so uncertain effects are tracked separately via
    ``RunContext.uncertain_effects``.
    """
    max_tool_calls: int | None = None
    max_model_calls: int | None = None
    max_effect_calls: int | None = None
    max_wall_seconds: float | None = None
    max_output_chars: int | None = None
    max_retries: int = 0

    def __post_init__(self) -> None:
        for name in ("max_tool_calls", "max_model_calls", "max_effect_calls",
                     "max_output_chars", "max_retries"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)
                                      or value < 0):
                raise ValueError(f"{name} must be a non-negative integer or None")
        if self.max_wall_seconds is not None:
            if isinstance(self.max_wall_seconds, bool) or self.max_wall_seconds <= 0:
                raise ValueError("max_wall_seconds must be positive or None")


@dataclass
class RunContext:
    blackboard: Blackboard = field(default_factory=Blackboard)
    window: ContextWindow = field(default_factory=ContextWindow)
    model: LanguageModel | None = None
    model_id: str | None = None
    state: dict[int, Any] = field(default_factory=dict)  # per-run scratch for stateful nodes (oneshot)
    # output variable -> {collection path: fingerprint} recorded when a leaf made
    # a selection from that collection. Consumers revalidate before acting.
    bindings: dict[str, dict[str, str]] = field(default_factory=dict)

    # -- trace plane ----------------------------------------------------------
    # A sink for canonical trace events; the default drops everything so the
    # interpreter behaves exactly as before when nobody is capturing. capture_id
    # and episode_id scope the events this run emits.
    trace_sink: TraceSink | None = None
    capture_id: str = "cap_local"
    episode_id: str = "ep_local"
    trace_source: EventSource | None = None
    _event_tail: str | None = field(default=None, repr=False)

    # -- budgets and effect uncertainty (P48) ---------------------------------
    budget: RunBudget = field(default_factory=RunBudget)
    tool_calls: int = 0
    model_calls: int = 0
    effect_calls: int = 0
    started_at: float = field(default_factory=time.monotonic)
    budget_exceeded: str | None = None
    uncertain_effects: list[dict[str, Any]] = field(default_factory=list)
    status: Any = None
    # -- prompt redaction (P42) ------------------------------------------------
    # An optional `Redactor` for values interpolated into a model prompt or a
    # model-event payload. The runtime still reasons over the raw blackboard; only
    # what leaves the process carries the redacted form.
    redactor: Any = None

    def prompt_value(self, value: Any) -> Any:
        """The form of a blackboard value that may be sent to a model."""
        if self.redactor is None:
            return value
        return self.redactor.redact(value)

    def __post_init__(self) -> None:
        # accept a plain dict for convenience; upgrade it to a tracked Blackboard.
        if not isinstance(self.blackboard, Blackboard):
            self.blackboard = Blackboard(self.blackboard)
        if self.trace_sink is not None:
            self._install_trace()

    def _install_trace(self) -> None:
        from jdsl.trace.events import EventKind, EventSource

        if self.trace_source is None:
            self.trace_source = EventSource()

        def _on_write(record: Write) -> None:
            self.emit(EventKind.BLACKBOARD_WRITE, actor="system", payload={
                "key": record.key,
                "value": record.value,
                "writer": record.writer,
                "overwrote": record.overwrote,
            })

        self.blackboard.on_write = _on_write

    @property
    def tracing(self) -> bool:
        from jdsl.trace.sink import NullTraceSink
        return self.trace_sink is not None and not isinstance(self.trace_sink, NullTraceSink)

    def emit(self, kind: str, *, payload: dict[str, Any] | None = None, actor: str = "system",
             parent_event_id: str | None = None, blob_refs: list[str] | None = None) -> TraceEvent | None:
        """Emit one canonical trace event on this run's sink. No-op (returns None)
        when there is no sink. The sink assigns sequence + hash chain."""
        if self.trace_sink is None:
            return None
        from jdsl.trace.events import TraceEvent
        event = TraceEvent.new(kind, self.capture_id, self.episode_id, payload=payload,
                               actor=actor, source=self.trace_source,
                               parent_event_id=parent_event_id, blob_refs=blob_refs)
        return self.trace_sink.emit(event)

    # -- budget enforcement (P48) ---------------------------------------------

    def reserve_call(self, category: str, *, effect: bool = False,
                     node_id: str | None = None) -> bool:
        """Check and consume one model/tool/effect allowance before dispatch.

        Returns False (and emits one ``budget.exhausted`` event) when a ceiling
        is already exhausted. On False the caller must not dispatch the call.
        """
        if self.budget_exceeded is not None:
            return False
        if self.budget.max_wall_seconds is not None:
            elapsed = time.monotonic() - self.started_at
            if elapsed > self.budget.max_wall_seconds:
                self._exhaust("wall_time", "wall_time", None, elapsed, node_id)
                return False
        if category == "model":
            limit = self.budget.max_model_calls
            used = self.model_calls
        elif category == "tool":
            limit = self.budget.max_tool_calls
            used = self.tool_calls
        else:
            raise ValueError(f"unknown budget category {category!r}")
        if limit is not None and used >= limit:
            name = "max_model_calls" if category == "model" else "max_tool_calls"
            self._exhaust(name, category, limit, used, node_id)
            return False
        if effect:
            limit = self.budget.max_effect_calls
            used = self.effect_calls
            if limit is not None and used >= limit:
                self._exhaust("max_effect_calls", "effect", limit, used, node_id)
                return False
        if category == "model":
            self.model_calls += 1
        else:
            self.tool_calls += 1
            if effect:
                self.effect_calls += 1
        return True

    def check_output(self, value: Any, *, category: str, node_id: str | None = None) -> bool:
        """Reject an oversized model/tool observation before it is trusted."""
        limit = self.budget.max_output_chars
        if limit is None:
            return True
        size = _output_size(value)
        if size <= limit:
            return True
        self._exhaust("max_output_chars", category, limit, size, node_id)
        return False

    def _exhaust(self, reason: str, category: str, limit: Any, used: Any,
                 node_id: str | None) -> None:
        if self.budget_exceeded is not None:
            return
        self.budget_exceeded = reason
        from jdsl.trace.events import EventKind
        self.emit(EventKind.BUDGET_EXHAUSTED, payload={
            "category": category, "reason": reason, "limit": limit,
            "used": used, "node_id": node_id,
        })

    def record_uncertain_effect(self, *, node_id: str | None, tool: str | None,
                                reason: str = "timeout_abandoned_worker",
                                detail: str | None = None) -> None:
        """Record that an abandoned worker may still commit an effect.

        Python cannot kill a running thread, so a timeout is not cancellation.
        The caller must treat any effectful action inside the overrun subtree as
        possibly committed until reconciled against external state.
        """
        entry = {"node_id": node_id, "tool": tool, "reason": reason}
        if detail:
            entry["detail"] = detail
        self.uncertain_effects.append(entry)
        from jdsl.trace.events import EventKind
        self.emit(EventKind.EFFECT_UNCERTAIN, payload=dict(entry))

    def require_model(self) -> LanguageModel:
        if self.model is None:
            raise RuntimeError("This skill uses an LLM leaf (predict) but no model is attached. "
                               "Give the root a model, e.g. root(...).model('claude-opus-4-8').")
        return self.model


def _output_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    try:
        return len(json.dumps(value, default=str, separators=(",", ":")))
    except (TypeError, ValueError):
        return len(repr(value))


__all__ = ["Blackboard", "ContextWindow", "ModelTurn", "Ref", "RunBudget", "RunContext",
           "ToolCall", "Write"]
