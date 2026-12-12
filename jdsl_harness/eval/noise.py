"""B06: a small deterministic noise generator for stress cases.

The generator perturbs *recorded trajectories*, never the planted truth:

* redundant reads — repeat a harmless read before the chain;
* irrelevant fields — write extra blackboard state that no later call consumes;
* inserted harmless detours — interleave an unrelated tool call in the middle of
  the chain;
* a mislabelled success — flip one episode's verdict (a *separate* stress case;
  the caller measures success-filtering separately from reconstruction).

It operates on real ``Episode`` traces, not on the compiler's normalized output,
so the noisy capture can be handed straight back to ``compile_behavior``. That is
what makes "can the compiler still reconstruct a noisy trace?" a real question
rather than an assertion about a pre-normalized list.

Injection is deterministic given ``NoiseConfig`` and the input episodes, so a
noisy run is reproducible. It mutates deep copies, never the caller's episodes or
the world's truth.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from jdsl.trace.events import EventKind, TraceEvent
from jdsl.trace.replay import Episode


@dataclass
class NoiseConfig:
    """How much noise to inject. All fields are deterministic knobs."""
    redundant_reads: int = 0          # repeat the first read this many times
    detours: list[str] = field(default_factory=list)   # extra tool names per episode
    irrelevant_fields: bool = False   # add unused state to each episode


def _tool(started: TraceEvent) -> dict[str, Any]:
    return started.payload.get("tool", {}) or {}


def _first_call_index(events: list[TraceEvent]) -> int:
    return next((i for i, e in enumerate(events)
                 if e.kind == EventKind.TOOL_CALL_STARTED), len(events))


def _dup_read(events: list[TraceEvent], start: int, k: int) -> list[TraceEvent]:
    """A copy of the tool call beginning at `start`, under a fresh store name."""
    original = events[start]
    tool = _tool(original)
    name = tool.get("host_name") or tool.get("logical_id") or "read"
    store = f"{(original.payload.get('store') or name)}_dup{k}"
    node_id = f"{original.payload.get('node_id') or name}/dup{k}"
    started = TraceEvent.new(
        EventKind.TOOL_CALL_STARTED, original.capture_id, original.episode_id,
        payload={"node_id": node_id, "store": store,
                 "tool": {"host_name": name, "logical_id": tool.get("logical_id")},
                 "arguments": copy.deepcopy(original.payload.get("arguments", {}))},
        actor=original.actor)
    result = copy.deepcopy(original.payload.get("arguments", {}))
    completed = TraceEvent.new(
        EventKind.TOOL_CALL_COMPLETED, original.capture_id, original.episode_id,
        payload={"node_id": node_id, "store": store,
                 "tool": {"host_name": name}, "result": result},
        actor=original.actor, parent_event_id=started.event_id)
    write = TraceEvent.new(
        EventKind.BLACKBOARD_WRITE, original.capture_id, original.episode_id,
        payload={"key": store, "value": result,
                 "writer": f"act({name}) -> {store}", "overwrote": False})
    return [started, completed, write]


def _detour(capture_id: str, episode_id: str, name: str, i: int) -> list[TraceEvent]:
    """An unrelated harmless call: it produces state no later call consumes."""
    store = f"{name}_detour"
    node_id = f"root/sequence.0/action.detour{i}"
    started = TraceEvent.new(
        EventKind.TOOL_CALL_STARTED, capture_id, episode_id,
        payload={"node_id": node_id, "store": store,
                 "tool": {"host_name": name, "logical_id": None},
                 "arguments": {"reference": f"detour-{i}"}},
        actor="tool")
    result = {"ok": True, "note": f"detour-{i}"}
    completed = TraceEvent.new(
        EventKind.TOOL_CALL_COMPLETED, capture_id, episode_id,
        payload={"node_id": node_id, "store": store,
                 "tool": {"host_name": name}, "result": result},
        actor="tool", parent_event_id=started.event_id)
    write = TraceEvent.new(
        EventKind.BLACKBOARD_WRITE, capture_id, episode_id,
        payload={"key": store, "value": result,
                 "writer": f"act({name}) -> {store}", "overwrote": False})
    return [started, completed, write]


def inject_noise(world: Any, episodes: list[Episode],
                 config: NoiseConfig) -> list[Episode]:
    """Return noisy copies of `episodes`. The world's truth is not touched."""
    if config.redundant_reads < 0:
        raise ValueError("redundant_reads must be non-negative")
    out: list[Episode] = []
    for ep in episodes:
        events = copy.deepcopy(list(ep.events))
        # redundant reads go before the chain: repeat the first recorded read
        first = _first_call_index(events)
        if first < len(events) and config.redundant_reads:
            extra: list[TraceEvent] = []
            for k in range(config.redundant_reads):
                extra.extend(_dup_read(events, first, k))
            events[first:first] = extra
        # a harmless detour sits between reads and the consumer
        mid = _first_call_index(events) + (len(events) - _first_call_index(events)) // 2
        for i, name in enumerate(config.detours):
            events[mid:mid] = _detour(ep.events[0].capture_id, ep.episode_id, name, i)
            mid += 3
        if config.irrelevant_fields:
            write = TraceEvent.new(
                EventKind.BLACKBOARD_WRITE, ep.events[0].capture_id, ep.episode_id,
                payload={"key": "__irrelevant__", "value": {"noise": True},
                         "writer": "noise", "overwrote": False})
            events.insert(_first_call_index(events), write)
        # renumber deterministically so the episode replays in insertion order
        for i, event in enumerate(events):
            event.sequence = i
        out.append(Episode(episode_id=ep.episode_id, events=events))
    return out


def mislabel_success(episodes: list[Episode], *, episode_index: int = 0) -> list[Episode]:
    """Return copies where one successful episode is labelled failed.

    A mislabelled success is a *separate* stress case: it exercises success
    filtering, not trace reconstruction, so the caller keeps both counts apart.
    The input list and episodes are not mutated.
    """
    if not 0 <= episode_index < len(episodes):
        raise IndexError("episode_index out of range")
    out = copy.deepcopy(episodes)
    target = out[episode_index]
    flipped = False
    for event in target.events:
        if event.kind in (EventKind.ENVIRONMENT_VERDICT, EventKind.ENVIRONMENT_REWARD):
            event.payload = {**event.payload, "verdict": "failure"}
            flipped = True
    if not flipped:
        raise ValueError("episode has no outcome event to mislabel")
    return out


__all__ = ["NoiseConfig", "inject_noise", "mislabel_success"]
