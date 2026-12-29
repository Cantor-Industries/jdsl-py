"""Bounded public construction evidence for D01/F01/S01 plumbing.

A8 always invokes the production compiler; verification failures and unsupported
structures are evidence, not permission to substitute an authored A4 package.
These local non-independent development fixtures are not scientific evidence.
"""

from __future__ import annotations

from typing import Any

from jdsl import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.eval.generated import GeneratedArtifact
from jdsl_harness.eval.workflows.contracts import digest
from jdsl_harness.eval.workflows.plan import Operation, authored_tree, calls, execute, generated_source

SEMANTIC_STORE = {"D01": "crosswalk-0", "F01": "accounts", "S01": "datasets"}


def capture_fixture_episodes(world: Any, count: int, capture_id: str) -> list[Any]:
    """Capture one observed public realization in semantic-before-consumer order."""
    if count != 1:
        raise ValueError("one public realization cannot duplicate itself into independent episodes")
    capture = _FixtureCapture(world, capture_id)
    execute(world, capture.dispatch, lambda request, rows: capture.selection(
        request, rows, SEMANTIC_STORE[world.case_id]))
    return capture.episodes()


class _FixtureCapture:
    """Record the shared runner, rather than synthesizing compiled behavior."""

    def __init__(self, world: Any, capture_id: str) -> None:
        self.world, self.capture_id = world, capture_id
        self.episode_id = f"{capture_id.lower()}-experience-0"
        self.operations, self.index = calls(world.case_id), 0
        self.envelopes: dict[str, dict[str, Any]] = {}
        self.sink = ListTraceSink()
        self.emit("capture.started", {})
        self.emit(EventKind.EPISODE_STARTED, {"inputs": {"request": world.request_for()}}, actor="user")

    def emit(self, kind: str, payload: dict[str, Any], *, actor: str = "system", parent: str | None = None) -> Any:
        return self.sink.emit(TraceEvent.new(
            kind, self.capture_id, self.episode_id, payload=payload, actor=actor, parent_event_id=parent))

    def next_operation(self) -> Operation:
        if self.index >= len(self.operations):
            raise AssertionError("public capture exceeded its declared operations")
        return self.operations[self.index]

    def dispatch(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        operation = self.next_operation()
        if tool != operation.tool:
            raise AssertionError("capture departed from the public operation contract")
        self.index += 1
        started = self.emit(EventKind.TOOL_CALL_STARTED, {
            "node_id": operation.store, "store": operation.store,
            "tool": {"host_name": tool, "logical_id": tool}, "arguments": arguments}, actor="model")
        envelope = self.world.host.call(tool, arguments)
        self.envelopes[operation.store] = envelope
        self.emit(EventKind.TOOL_CALL_COMPLETED if envelope.get("status") == "ok" else EventKind.TOOL_CALL_FAILED,
                  {"node_id": operation.store, "store": operation.store,
                   "tool": {"host_name": tool, "logical_id": tool}, "result": envelope},
                  actor="tool", parent=started.event_id)
        self.emit(EventKind.BLACKBOARD_WRITE, {"key": operation.store, "value": envelope})
        return envelope

    def selection(self, request: str, rows: list[dict[str, Any]], producer: str) -> dict[str, Any]:
        operation = self.next_operation()
        if operation.semantic != producer or producer not in self.envelopes:
            raise AssertionError("semantic decision must follow its producer and precede its consumer")
        self.emit(EventKind.NODE_ENTER, {
            "node_id": "select_candidate", "type": "predict",
            "label": f"predict(request, {producer} -> selected_index)"})
        requested = self.emit(EventKind.MODEL_REQUESTED, {
            "node_id": "select_candidate", "signature_id": "select_candidate", "kind": "predict",
            "inputs": {"request": request, producer: self.envelopes[producer]["result"]},
            "input_fields": ["request", producer],
            "output_fields": ["selected_index"],
            "outputs": [{"name": "selected_index", "schema": {"type": "integer", "minimum": 0}}]}, actor="model")
        index = self.world.residual_selection(rows)  # public construction choice, not hidden execution authority
        self.emit(EventKind.MODEL_RESPONDED, {
            "node_id": "select_candidate", "signature_id": "select_candidate", "kind": "predict",
            "raw_output": str(index), "parsed_output": index, "output_fields": ["selected_index"],
            "status": "success"}, actor="model", parent=requested.event_id)
        self.emit(EventKind.BLACKBOARD_WRITE, {"key": "selected_index", "value": index})
        self.emit(EventKind.NODE_EXIT, {"node_id": "select_candidate", "type": "predict", "status": "success"})
        return rows[index]

    def episodes(self) -> list[Any]:
        if self.index != len(self.operations):
            raise ValueError("public capture contains missing operations")
        self.emit(EventKind.ENVIRONMENT_VERDICT, {"verdict": "success"}, actor="environment")
        self.emit(EventKind.EPISODE_FINISHED, {"status": "success"})
        self.emit("capture.finished", {})
        return segment_episodes(self.sink.events)


def construction_records(world: Any, peers: Any = ()) -> list[dict[str, Any]]:
    """Bind every shared construction case into the one frozen artifact.

    The package/source is still the single reviewed route; this only records the
    exact construction states it was built from and refuses a builder input that
    silently departs from that route.
    """
    worlds = [world, *(peers or ())]
    from jdsl_harness.eval.workflows.plan import calls

    declared = [(item.tool, item.store) for item in calls(world.case_id)]
    records = []
    for item in worlds:
        if item.key != world.key or item.case_id != world.case_id:
            raise ValueError("a constructed artifact may only be built from one workflow family")
        if [(entry.tool, entry.store) for entry in calls(item.case_id)] != declared:
            raise ValueError("shared construction cases departed from the public route")
        records.append(
            {
                "episode_seed": item.seed,
                "request": item.request_for(),
                "case_digest": digest(item.initial_snapshot()),
            }
        )
    return records


def authored_workflow(world: Any, *, peers: Any = ()) -> Any:
    construction_records(world, peers)  # fail closed if a construction case departs from the shared route
    return authored_tree(world)


def generated_workflow(world: Any, evidence_digest: str, *, peers: Any = ()) -> GeneratedArtifact:
    return GeneratedArtifact(
        family=world.key, source=generated_source(world.case_id), evidence_digest=evidence_digest,
        metadata={"fixture": "deterministic_offline_only", "public_smoke": True,
                  "transport_boundary": "offline_socket_shim_not_process_isolation_proof",
                  "construction_cases": construction_records(world, peers)},
    )


__all__ = [
    "SEMANTIC_STORE",
    "authored_workflow",
    "capture_fixture_episodes",
    "construction_records",
    "generated_workflow",
]
