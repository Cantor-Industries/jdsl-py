"""Producer-aware symbolic lineage, independent of the three public workflows."""
from __future__ import annotations

import copy

import pytest

from jdsl.trace import ListTraceSink, TraceEvent, segment_episodes
from jdsl.trace.events import EventKind
from jdsl_harness.compiler import consolidate, normalize_all, verify
from jdsl_harness.compiler.lineage import find_all_sources
from jdsl_harness.compiler.staticize import staticize


def _episode(name: str, rows: list[dict], index: int, tail: dict | None = None, *,
             declaration: str = "list.items") -> list:
    sink = ListTraceSink()
    events: list[dict] = []

    def emit(kind, payload, parent=None):
        event = sink.emit(TraceEvent.new(kind, "producer-lineage", name, payload=payload, parent_event_id=parent))
        events.append(event.to_dict())
        return event

    emit(EventKind.EPISODE_STARTED, {"inputs": {"request": "select the target"}})
    for tool, result in [("list", {"items": rows}), *(tail or {}).items()]:
        started = emit(EventKind.TOOL_CALL_STARTED, {
            "tool": {"host_name": tool, "logical_id": tool}, "store": tool, "arguments": {},
        })
        emit(EventKind.TOOL_CALL_COMPLETED, {"store": tool, "result": result}, started.event_id)
        emit(EventKind.BLACKBOARD_WRITE, {"key": tool, "value": result})
    emit(EventKind.NODE_ENTER, {
        "node_id": "pick", "type": "predict", "label": f"predict(request, {declaration} -> selected_index)",
    })
    requested = emit(EventKind.MODEL_REQUESTED, {
        "node_id": "pick", "input_fields": ["request", declaration], "output_fields": ["selected_index"],
        "inputs": {"request": "select the target", declaration: copy.deepcopy(rows)},
    })
    emit(EventKind.MODEL_RESPONDED, {
        "node_id": "pick", "output_fields": ["selected_index"], "status": "success", "parsed_output": index,
    }, requested.event_id)
    emit(EventKind.BLACKBOARD_WRITE, {"key": "selected_index", "value": index})
    started = emit(EventKind.TOOL_CALL_STARTED, {
        "tool": {"host_name": "get", "logical_id": "get"}, "store": "record", "node_id": "record",
        "arguments": {"id": rows[index]["id"]},
    })
    emit(EventKind.TOOL_CALL_COMPLETED, {"store": "record", "result": rows[index]}, started.event_id)
    emit(EventKind.BLACKBOARD_WRITE, {"key": "record", "value": {"id": rows[index]["id"]}})
    emit(EventKind.ENVIRONMENT_VERDICT, {"verdict": "success"})
    emit(EventKind.EPISODE_FINISHED, {"status": "success"})
    return segment_episodes(sink.events)


@pytest.mark.parametrize(
    "rows, index",
    [
        ([{"id": "first"}, {"id": "target"}, {"id": "third"}], 1),
        ([{"id": "target"}, {"id": "alternative"}, {"id": "third"}, {"id": "fourth"}], 0),
        ([{"id": "alternative"}, {"id": "third"}, {"id": "target"}], 2),
    ],
)
def test_reordered_candidates_and_changing_lengths_keep_declared_producer(rows, index):
    source = [{"id": "alternative"}, {"id": "target"}]
    episode = normalize_all(_episode("source", source, 1, {"other": [{"id": "target"}]},
                                    declaration="list.items"))[0]
    assert episode.steps[-1].arg_lineage["id"] == "list.items[$selected_index].id"
    # An unrelated nested list with the same value cannot become the symbolic source.
    assert "other[" not in episode.steps[-1].arg_lineage["id"]
    projected = normalize_all(_episode("fresh", rows, index, {"other": [{"id": "target"}]}))[0]
    path = projected.steps[-1].arg_lineage["id"]
    assert path == "list.items[$selected_index].id"
    from jdsl.ir.expr import resolve_path
    assert resolve_path(path, projected.steps[-1].state_before) == rows[index]["id"]


def test_repeated_index_names_can_coexist_without_implying_the_same_producer():
    state = {"first_row": 0, "second_row": 0, "selected_index": 1,
             "first": [{"id": "one"}, {"id": "target"}],
             "second": {"result": {"other": [{"id": "target"}], "items": [{"id": "target"}]}}}
    paths = find_all_sources("target", state, index_producers={"second_row": "second.result.items",
                                                                 "selected_index": "first"})
    assert "first[$selected_index].id" in paths
    assert "second.result.items[$second_row].id" in paths
    assert "second.result.other[$second_row].id" not in paths
    # Numeric arguments still have literal candidates, so this index value cannot
    # be borrowed from an unrelated field or binding merely because both are zero.


def test_second_decision_rebinds_same_named_index_and_first_remains_producer_bound():
    sink = ListTraceSink()

    def tool(name, value):
        started = sink.emit(TraceEvent.new(EventKind.TOOL_CALL_STARTED, "cap", "ep", payload={
            "tool": {"host_name": name, "logical_id": name}, "store": name, "node_id": name,
            "arguments": {"id": value},
        }))
        sink.emit(TraceEvent.new(EventKind.TOOL_CALL_COMPLETED, "cap", "ep", payload={
            "store": name, "result": {"id": value}}, parent_event_id=started.event_id))

    for name in ("first", "second"):
        started = sink.emit(TraceEvent.new(EventKind.TOOL_CALL_STARTED, "cap", "ep", payload={
            "tool": {"host_name": name, "logical_id": name}, "store": name, "arguments": {},
        }))
        sink.emit(TraceEvent.new(EventKind.TOOL_CALL_COMPLETED, "cap", "ep", payload={
            "store": name, "result": [{"id": "old"}, {"id": "target"}]}, parent_event_id=started.event_id))
        sink.emit(TraceEvent.new(EventKind.BLACKBOARD_WRITE, "cap", "ep", payload={
            "key": name, "value": [{"id": "old"}, {"id": "target"}]}))
        request = sink.emit(TraceEvent.new(EventKind.MODEL_REQUESTED, "cap", "ep", payload={
            "node_id": "pick-" + name, "input_fields": ["request", name], "output_fields": ["selected_index"],
            "inputs": {"request": name, name: [{"id": "old"}, {"id": "target"}]},
        }))
        sink.emit(TraceEvent.new(EventKind.MODEL_RESPONDED, "cap", "ep", payload={
            "node_id": "pick-" + name, "status": "success", "parsed_output": 1,
            "output_fields": ["selected_index"]}, parent_event_id=request.event_id))
        sink.emit(TraceEvent.new(
            EventKind.BLACKBOARD_WRITE, "cap", "ep", payload={"key": "selected_index", "value": 1}
        ))
        # The current declaration is the preceding decision's collection, not the
        # same-named collection from the earlier decision or any coincidental store.
        if name == "first":
            sink.emit(TraceEvent.new(EventKind.BLACKBOARD_WRITE, "cap", "ep", payload={
                "key": "second", "value": [{"id": "other"}, {"id": "other"}]}))
        tool("read-" + name, "target")
    steps = normalize_all(segment_episodes(sink.events))[0].steps
    first_read = next(step for step in steps if step.logical_tool == "read-first")
    second_read = next(step for step in steps if step.logical_tool == "read-second")
    assert first_read.arg_lineage["id"] == "first[$selected_index].id"
    assert second_read.arg_lineage["id"] == "second[$selected_index].id"


def test_wrong_compiled_ref_passes_original_replay_but_fails_a_reordered_trace():
    rows = [{"id": "correct"}, {"id": "wrong"}]
    training_trace = normalize_all(_episode("source", rows, 0))
    correct = staticize(training_trace, consolidate(training_trace))
    action = next(node for node in correct.ir.walk() if getattr(node, "tool", None) == "get")
    argument = action.arguments["id"]
    training = normalize_all(_episode("source", rows, 0))
    assert verify(correct, training).counts()["failed"] == 0

    action.arguments["id"] = {"ref": "list.items[0].id"}  # wrong once target moves to row 1
    original = verify(correct, training)
    assert original.counts()["failed"] == 0
    original_episode = normalize_all(_episode("fresh", [{"id": "wrong"}, {"id": "correct"}, {"id": "extra"}], 1))[0]
    fresh = verify(correct, [original_episode], phase="held_out")
    assert fresh.counts()["failed"] == 1
    action.arguments["id"] = argument
    assert verify(correct, [original_episode], phase="held_out").counts()["failed"] == 0
