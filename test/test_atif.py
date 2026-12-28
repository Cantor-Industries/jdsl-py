"""Public, synthetic ATIF interchange cases. These tests never dispatch tools."""

import json
import sys

import pytest
from typer.testing import CliRunner

from jdsl import act, cli, ref, root, seq, store
from jdsl.trace import ListTraceSink
from jdsl.trace.events import TraceEvent
from jdsl_harness.atif import AtifError, export_atif, import_atif, looks_like_atif, read_atif
from jdsl_harness.capture import CaptureCoordinator
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.compiler.normalize import normalize_episode
from jdsl_harness.server import IngestServer
from jdsl_harness.store import HarnessStore

pytestmark = pytest.mark.skipif(sys.version_info < (3, 12), reason="Official ATIF SDK needs Python 3.12+")


def example(path):
    tid = "agent-example"
    action = {
        "type": "tool",
        "action_id": "lookup-a",
        "name": "lookup",
        "executor": "environment",
        "arguments": {"sku": "F4"},
        "output": [{"type": "text", "text": "in stock"}],
    }
    records = [
        {"type": "meta", "meta": {"schema_version": "ATIF-v2.0", "document_type": "trajectories"}},
        {
            "type": "trajectory",
            "trajectory_id": tid,
            "trajectory": {
                "agent": {"name": "tester", "version": "1.0"},
                "status": "completed",
                "step_count": 2,
            },
        },
        {
            "type": "step",
            "trajectory_id": tid,
            "step": {
                "step_id": 1,
                "source": "user",
                "content": [{"type": "text", "text": "Find F4"}],
            },
        },
        {
            "type": "step",
            "trajectory_id": tid,
            "step": {
                "step_id": 2,
                "source": "agent",
                "content": [{"type": "action", "action_id": "lookup-a"}],
                "actions": [action],
                "metrics": {"input_tokens": 8, "output_tokens": 3},
            },
        },
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def test_read_foreign_trajectory(tmp_path):
    doc = read_atif(example(tmp_path / "example.atif.jsonl"))
    (entry,) = doc.trajectories
    assert entry.trajectory_id == "agent-example"
    assert entry.steps[1].actions[0].arguments == {"sku": "F4"}


def test_read_pretty_printed_legacy_trace(tmp_path):
    file = tmp_path / "trajectory.json"
    old = {
        "schema_version": "ATIF-v1.8",
        "session_id": "one",
        "agent": {"name": "legacy", "version": "1"},
        "steps": [
            {"step_id": 1, "source": "user", "message": "Find the size"},
            {
                "step_id": 2,
                "source": "agent",
                "message": "Checking",
                "tool_calls": [{"tool_call_id": "t", "function_name": "lookup", "arguments": {"product": "M"}}],
                "observation": {"results": [{"source_call_id": "t", "content": "medium"}]},
            },
        ],
    }
    file.write_text(json.dumps(old, indent=2))
    assert looks_like_atif(file)
    store = HarnessStore(tmp_path / "store")
    cid = import_atif(store, file)
    (episode,) = store.capture_episodes(cid)
    (step,) = normalize_episode(episode).steps
    assert step.host_tool == "lookup" and step.result == "medium"


def test_rejected_approval_does_not_count_as_execution(tmp_path):
    def reject(rows):
        action = rows[-1]["step"]["actions"][0]
        action["approval"] = {"authority": "policy", "decision": "rejected"}
        action.pop("output")

    path = transform(example(tmp_path / "rejected.atif.jsonl"), reject)
    store = HarnessStore(tmp_path / "store")
    cid = import_atif(store, path)
    (episode,) = store.capture_episodes(cid)
    assert not normalize_episode(episode).steps
    assert any(r.kind == "tool.call.proposed" for r in store.capture_events(cid))


def test_import_foreign_trajectory_is_compiler_evidence(tmp_path):
    store = HarnessStore(tmp_path / "store")
    cid = import_atif(store, example(tmp_path / "example.atif.jsonl"))
    (episode,) = store.capture_episodes(cid)
    normalized = normalize_episode(episode)
    (step,) = normalized.steps
    assert normalized.user_request == "Find F4"
    assert normalized.finished
    assert step.host_tool == step.logical_tool == "lookup"
    assert step.arguments == {"sku": "F4"}
    assert step.result == "in stock"


def test_native_public_workflow_reaches_unchanged_compiler(tmp_path):
    store = HarnessStore(tmp_path / "store")

    def send(ep, kind, parent=None, **payload):
        return store.ingest(TraceEvent.new(kind, "catalog", ep, payload=payload, parent_event_id=parent))

    for project, code in (("inventory", "P98"), ("orders", "P05"), ("returns", "P71")):
        send(project, "episode.started", inputs={"project": project})
        listing = send(project, "tool.call.started", tool={"host_name": "lookup"}, arguments={}, store="item")
        send(project, "tool.call.completed", listing.event_id, result={"code": code})
        detail = send(project, "tool.call.started", tool={"host_name": "detail"}, arguments={"sku": code})
        send(project, "tool.call.completed", detail.event_id, result={"available": True})
        send(project, "episode.finished")
    dst = export_atif(store, "catalog", tmp_path / "run.atif.jsonl")
    cid = import_atif(store, dst)
    episodes = store.capture_episodes(cid)
    ungraded = compile_behavior(episodes, name="local").report()
    assert ungraded["stats"]["note"] == "no successful episode to compile"
    for c in ("catalog", cid):
        for episode in store.capture_episodes(c):
            CaptureCoordinator(store).mark_outcome(c, episode.episode_id, verdict="success")
        graded = compile_behavior(store.capture_episodes(c), name="local").report()["verification"]
        assert graded["status"] == "passed" and graded["replay_passed"] > 0
    assessed = export_atif(store, cid, tmp_path / "assessed.atif.jsonl")
    original = read_atif(dst)
    updated = read_atif(assessed)
    assert updated.trajectories == original.trajectories
    assert len(updated.extensions) == len(original.extensions) + 3
    # Exchanging scores does not grant an external file authority to mark new training data successful.
    new_capture = import_atif(store, assessed)
    assert all(ep.succeeded() is None for ep in store.capture_episodes(new_capture))


def transform(path, mutate):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    mutate(records)
    path.write_text("".join(json.dumps(record) + "\n" for record in records))
    return path


def test_missing_output_is_not_evidence_of_success(tmp_path):
    path = example(tmp_path / "partial.atif.jsonl")
    transform(path, lambda rows: rows[-1]["step"]["actions"][0].pop("output"))
    store = HarnessStore(tmp_path / "store")
    cid = import_atif(store, path)
    kinds = [event.kind for event in store.capture_events(cid)]
    assert "tool.call.started" in kinds
    assert "tool.call.completed" not in kinds
    assert "episode.finished" not in kinds


def test_preserve_foreign_lineage_metrics_and_extensions(tmp_path):
    def fork(rows):
        for row in rows[1:]:
            row["session_id"] = "demo"
        rows.insert(1, {"type": "session", "session_id": "demo", "session": {"title": "training run"}})
        rows[2]["trajectory"]["child_trajectory_ids"] = ["branch"]
        rows[4]["step"]["content"].insert(0, {"type": "text", "text": "Checking"})
        rows.append(
            {
                "type": "trajectory",
                "session_id": "demo",
                "trajectory_id": "branch",
                "trajectory": {
                    "agent": {"name": "reviewer"},
                    "parent_reason": "subagent",
                    "parent_trajectory_id": "agent-example",
                    "parent_action_id": "lookup-a",
                    "parent_step_id": 2,
                    "status": "cancelled",
                },
            }
        )
        rows.append(
            {
                "type": "extension",
                "session_id": "demo",
                "trajectory_id": "branch",
                "extension": {"namespace": "com.example", "data": {"note": "cancelled"}},
            }
        )

    src = transform(example(tmp_path / "example.atif.jsonl"), fork)
    store = HarnessStore(tmp_path / "store")
    cid = import_atif(store, src)
    assert len(store.capture_episodes(cid)) == 2
    dst = export_atif(store, cid, tmp_path / "result.atif.jsonl")
    assert read_atif(dst).to_records() == read_atif(src).to_records()


def test_delta_retry_inherits_only_the_fork_prefix(tmp_path):
    def retry(rows):
        rows[1]["trajectory"]["child_trajectory_ids"] = ["alternative"]
        rows.extend(
            [
                {
                    "type": "trajectory",
                    "trajectory_id": "alternative",
                    "trajectory": {
                        "agent": {"name": "tester"},
                        "status": "cancelled",
                        "parent_trajectory_id": "agent-example",
                        "parent_reason": "retry",
                        "parent_step_id": 1,
                        "parent_steps_excluded": True,
                        "first_step_id": 2,
                        "step_count": 1,
                    },
                },
                {
                    "type": "step",
                    "trajectory_id": "alternative",
                    "step": {
                        "step_id": 2,
                        "source": "agent",
                        "content": [{"type": "text", "text": "Another try"}],
                    },
                },
            ]
        )

    path = transform(example(tmp_path / "delta.atif.jsonl"), retry)
    store = HarnessStore(tmp_path / "store")
    cid = import_atif(store, path)
    episodes = list(map(normalize_episode, store.capture_episodes(cid)))
    assert len(episodes) == 2
    (child,) = [ep for ep in episodes if not ep.finished]
    assert child.user_request == "Find F4" and not child.steps
    copy = export_atif(store, cid, tmp_path / "exported.atif.jsonl")
    assert read_atif(copy).to_records() == read_atif(path).to_records()


def test_capture_import_cli(tmp_path, monkeypatch):

    monkeypatch.setattr(cli, "_store_root", lambda: tmp_path / "traces")
    runner = CliRunner()
    path = example(tmp_path / "example.atif.jsonl")
    result = runner.invoke(cli.app, ["capture", "import", str(path), "--capture", "agent-a"])
    assert result.exit_code == 0, result.exception or result.output
    store = HarnessStore(tmp_path / "traces")
    assert len(store.capture_episodes("agent-a")) == 1
    assert any(e.kind == "tool.call.completed" for e in store.capture_events("agent-a"))
    exported = tmp_path / "recovered.atif-e.jsonl"
    result = runner.invoke(cli.app, ["capture", "export", "agent-a", "-o", str(exported)])
    assert result.exit_code == 0, result.exception or result.output
    assert json.loads(exported.read_text().splitlines()[0])["meta"]["document_type"] == "events"


def test_run_command_streams_multiple_skills_separately(tmp_path):
    source = tmp_path / "trusted.py"
    source.write_text(
        "from jdsl import root, seq, act, ref\n"
        "def echo(query: str): return query\n"
        "first = root('one').do(seq(act(echo, query=ref('query'))))\n"
        "second = root('two').do(seq(act(echo, query=ref('query'))))\n"
    )
    log = tmp_path / "run.atif-e.jsonl"
    args = ["run", str(source), "-i", "query=sample", "-i", "password=synthetic-secret", "--atif-events", str(log)]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.exception or result.output
    doc = read_atif(log)
    assert "synthetic-secret" not in log.read_text()
    assert [entry.trajectory.title for entry in doc.trajectories] == ["one", "two"]
    assert len(doc.sessions) == 1 and len(doc.trajectories) == 2
    for trajectory in doc.trajectories:
        (step,) = trajectory.steps
        assert step.actions[0].output[0].text == "sample"
    saved = log.read_bytes()
    assert CliRunner().invoke(cli.app, args).exit_code != 0
    assert log.read_bytes() == saved


def test_headerless_stream_groups_response_slices_and_consolidates_without_store(tmp_path, monkeypatch):

    monkeypatch.setattr(cli, "_store_root", lambda: pytest.fail("unexpected capture store access"))
    events = [
        {"event_id": "create", "trajectory": {"agent": {"name": "sample"}}},
        {"event_id": "a", "response_id": "r", "step": {"source": "agent", "content": [{"text": "Look"}]}},
        {
            "event_id": "b",
            "response_id": "r",
            "step": {
                "source": "agent",
                "actions": [
                    {"action_id": "t", "type": "tool", "name": "lookup", "arguments": {"sku": 1}},
                ],
            },
        },
        {"event_id": "c", "action": {"action_id": "t", "output": [{"text": "green"}]}},
        {"event_id": "done", "trajectory": {"status": "completed"}},
    ]
    path = tmp_path / "foreign.jsonl"
    for i, event in enumerate(events):
        event["timestamp"] = f"2026-11-03T00:00:0{i}Z"
    path.write_text(
        "".join(json.dumps({"type": "event", "trajectory_id": "foreign", "event": event}) + "\n" for event in events)
    )
    assert looks_like_atif(path)
    dst = tmp_path / "grouped.atif.jsonl"
    result = CliRunner().invoke(cli.app, ["capture", "consolidate", str(path), "-o", str(dst)])
    assert result.exit_code == 0, result.output
    (entry,) = read_atif(dst).trajectories
    (step,) = entry.steps
    assert step.content[0].text == "Look"
    assert step.actions[0].output[0].text == "green"
    assert step.step_id == 1


def native_episode(store, project="alpha"):

    def send(kind, parent=None, **payload):
        return store.ingest(TraceEvent.new(kind, "capture-1", project, payload=payload, parent_event_id=parent))

    send("episode.started", inputs={"project": project})
    send("user.message", text=f"check the {project} build")
    call = send("tool.call.started", tool={"host_name": "Bash"}, arguments={"command": "make test"})
    send("tool.call.completed", call.event_id, result={"exit_code": 0, "stdout": "OK"})
    send("assistant.message", text="Build passed.")
    send("episode.finished", status="success")


@pytest.mark.parametrize("suffix", ["atif-e.jsonl", "atif.jsonl"])
def test_export_validated_by_sdk(tmp_path, suffix):
    import atif
    from atif.findings import has_errors

    store = HarnessStore(tmp_path / "store")
    native_episode(store)
    path = tmp_path / f"run.{suffix}"
    export_atif(store, "capture-1", path)
    assert not has_errors(atif.validate(path))
    doc = atif.load_trajectories(path)
    (entry,) = doc.trajectories
    assert entry.trajectory.status == "completed"
    assert [s.source for s in entry.steps] == ["user", "agent", "agent"]
    (action,) = entry.steps[1].actions
    assert action.name == "Bash" and action.arguments == {"command": "make test"}
    assert action.canonical.shell_command.command == "make test"
    assert action.canonical.shell_command.exit_code == 0
    assert action.output[0].data == {"exit_code": 0, "stdout": "OK"}
    with pytest.raises(FileExistsError):
        export_atif(store, "capture-1", path)


def test_stream_receives_only_sealed_redacted_events(tmp_path):
    import atif

    store = HarnessStore.with_redaction(tmp_path / "store", key_names=["stdout"])
    output = tmp_path / "live.atif-e.jsonl"
    with store.stream_atif(output):
        native_episode(store)
        raw = output.read_text()
        assert "tool" in raw and '"OK"' not in raw
        assert len(atif.load_trajectories(output).trajectories) == 1
    assert output.read_text() == raw
    assert '"OK"' not in store.spool_path("capture-1").read_text()


def test_stream_resume_completes_pending_call_without_rewriting_prefix(tmp_path):
    store = HarnessStore(tmp_path / "store")
    path = tmp_path / "stream.atif-e.jsonl"
    with store.stream_atif(path):
        start = store.ingest(
            TraceEvent.new(
                "tool.call.started",
                "resume",
                "ep",
                payload={"tool": {"host_name": "lookup"}, "arguments": {"q": "size"}},
            )
        )
    before = path.read_bytes()
    with pytest.raises(FileExistsError), store.stream_atif(path):
        pytest.fail("accidental rewrite")
    with store.stream_atif(path, resume=True):
        store.ingest(
            TraceEvent.new(
                "tool.call.completed", "resume", "ep", parent_event_id=start.event_id, payload={"result": "large"}
            )
        )
    assert path.read_bytes().startswith(before)
    (entry,) = read_atif(path).trajectories
    (step,) = entry.steps
    assert step.actions[0].output[0].text == "large"
    truncated = path.read_bytes() + b'{"type":'
    path.write_bytes(truncated)
    with pytest.raises(ValueError), store.stream_atif(path, resume=True):
        pytest.fail("must not append to a torn line")
    assert path.read_bytes() == truncated


def test_mirror_error_never_retries_a_committed_native_event(tmp_path):
    store = HarnessStore(tmp_path / "store")
    with pytest.raises(RuntimeError, match="stream interrupted"):
        with store.stream_atif(tmp_path / "unwritable.atif-e.jsonl") as writer:
            writer.close()
            store.ingest(TraceEvent.new("user.message", "cap", "ep", payload={"text": "only once"}))
    assert len(store.capture_events("cap")) == 1


def test_model_usage_has_one_measured_response_and_no_invented_cost(tmp_path):
    store = HarnessStore(tmp_path / "store")
    request = store.ingest(
        TraceEvent.new(
            "model.requested", "model-run", "m", payload={"model_id": "fixture-model", "input_fields": ["q"]}
        )
    )
    store.ingest(
        TraceEvent.new(
            "model.responded",
            "model-run",
            "m",
            parent_event_id=request.event_id,
            payload={
                "status": "success",
                "parsed_output": 0,
                "elapsed_ms": 21.5,
                "usage": {"input_tokens": 11, "output_tokens": 5},
            },
        )
    )
    dst = export_atif(store, "model-run", tmp_path / "model.atif.jsonl")
    (entry,) = read_atif(dst).trajectories
    (step,) = entry.steps
    assert step.model.name == "fixture-model"
    assert step.metrics.input_tokens == 11 and step.metrics.output_tokens == 5
    assert step.metrics.cost_usd is None and step.metrics.duration_ms == 21.5
    assert step.content[0].data == {"value": 0}
    assert entry.trajectory.final_metrics.total_input_tokens == 11
    assert entry.trajectory.final_metrics.total_output_tokens == 5
    assert entry.trajectory.status != "completed"


def test_interleaved_tool_results_and_failures_are_matched_by_parent(tmp_path):
    store = HarnessStore(tmp_path / "local")

    def emit(kind, parent=None, **payload):
        return store.ingest(TraceEvent.new(kind, "calls", "work", parent_event_id=parent, payload=payload))

    first = emit("tool.call.started", tool={"host_name": "exec_command"}, arguments={"cmd": "false"})
    second = emit("tool.call.started", tool={"host_name": "read"}, arguments={"file": "OK"})
    emit("tool.call.completed", second.event_id, result="done")
    emit("tool.call.completed", first.event_id, result={"exit_code": 1, "stderr": "failed"})
    third = emit("tool.call.started", tool={"host_name": "lookup"}, arguments={})
    emit("tool.call.failed", third.event_id, error="no match")
    emit("model.responded", status="failure", error="out of context")
    emit("episode.finished", status="failure")
    path = export_atif(store, "calls", tmp_path / "errors.atif.jsonl")
    (entry,) = read_atif(path).trajectories
    assert entry.trajectory.status == "failed"
    actions = {action.action_id: action for step in entry.steps for action in step.actions}
    assert actions[first.event_id].errored is True
    assert actions[second.event_id].output[0].text == "done"
    assert actions[third.event_id].error.message == "no match"
    assert entry.steps[-1].stop_reason == "errored"
    cid = import_atif(store, path)
    (episode,) = store.capture_episodes(cid)
    norm = normalize_episode(episode)
    assert [step.ok for step in norm.steps] == [False, True, False]
    assert norm.steps[2].error == "no match"


def test_native_round_trip_preserves_result_types_and_producers(tmp_path):
    def inventory(product: str):
        return [product, "backup"]

    def reserve(options: list):
        return len(options)

    skill = root("inventory").do(
        seq(
            store(act(inventory, product=ref("product")), "choices"),
            store(act(reserve, options=ref("choices")), "count"),
        )
    )
    sink = ListTraceSink()
    skill.run(trace_sink=sink, product="green")
    local = HarnessStore(tmp_path / "local")
    for row in sink.events:
        local.ingest(row)
    cid = sink.events[0].capture_id
    path = export_atif(local, cid, tmp_path / "native.atif.jsonl")
    other = import_atif(local, path)
    (baseline,) = map(normalize_episode, local.capture_episodes(cid))
    (replay,) = map(normalize_episode, local.capture_episodes(other))
    assert replay.finished and replay.inputs == baseline.inputs == {"product": "green"}
    assert [s.result for s in replay.steps] == [["green", "backup"], 2]
    assert [s.store for s in replay.steps] == ["choices", "count"]
    assert replay.steps[1].arg_lineage == baseline.steps[1].arg_lineage


def test_authenticated_hook_stream_has_one_trajectory(tmp_path):
    import urllib.request

    import atif
    from atif.findings import has_errors

    store = HarnessStore(tmp_path / "store")
    coordinator = CaptureCoordinator(store)
    output = tmp_path / "hook.atif-e.jsonl"
    with store.stream_atif(output), IngestServer(store, port=0) as server:
        session = coordinator.start_session(host="opencode")
        for phase, extra in [("before", {"args": {"path": "test.txt"}}), ("after", {"result": "test OK"})]:
            body = {
                "schema": "jdsl.opencode-hook.v1",
                "hook": f"tool.execute.{phase}",
                "session_id": "session-a",
                "call_id": "call-1",
                "tool": "read",
                **extra,
            }
            request = urllib.request.Request(
                server.url + f"/hook/opencode?cap={session.capture_id}",
                data=json.dumps(body).encode(),
                headers={"X-JDSL-Capture-Token": session.token, "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(request, timeout=5) as response:
                assert json.load(response)["ok"]
        coordinator.finish(session.capture_id)
    assert session.token not in output.read_text()
    assert not has_errors(atif.validate(output))
    (entry,) = atif.load_trajectories(output).trajectories
    (action,) = entry.steps[0].actions
    assert action.name == "read" and action.output[0].text == "test OK"


def test_invalid_interchange_file_reports_location(tmp_path):
    path = tmp_path / "bad.atif.jsonl"
    path.write_text('{"type":"step", "step":}\n', encoding="utf-8")
    with pytest.raises(AtifError, match="line 1"):
        read_atif(path)


def test_invalid_step_never_registers_capture(tmp_path):
    path = example(tmp_path / "invalid.atif.jsonl")
    transform(path, lambda rows: rows[3]["step"].update(step_id=9))
    store = HarnessStore(tmp_path / "store")
    with pytest.raises(AtifError, match="line"):
        import_atif(store, path)
    assert not store.list_captures()


def test_invalid_event_export_leaves_no_partial_file(tmp_path):
    store = HarnessStore(tmp_path / "store")
    broken = TraceEvent.new("user.message", "native", "episode", payload={"text": "oops"})
    broken.timestamp = "unparseable"
    store.ingest(broken)
    output = tmp_path / "bad.atif-e.jsonl"
    with pytest.raises(AtifError):
        export_atif(store, "native", output)
    assert not output.exists()


def test_import_never_replaces_existing_capture_or_uses_foreign_path(tmp_path):
    path = example(tmp_path / "example.atif.jsonl")
    store = HarnessStore(tmp_path / "store")
    store.start_capture("mine", token="mine-only")
    with pytest.raises(FileExistsError):
        import_atif(store, path, capture_id="mine")
    assert store.authorize_capture("mine", "mine-only")
    assert not store.capture_events("mine")
    with pytest.raises(AtifError):
        import_atif(store, path, capture_id="../../outside")


def test_redacted_import_has_no_second_raw_copy(tmp_path):
    def sensitive(rows):
        rows[-1]["step"]["actions"][0]["arguments"]["sku"] = "synthetic-private-value"

    source = transform(example(tmp_path / "sensitive.atif.jsonl"), sensitive)
    store = HarnessStore.with_redaction(tmp_path / "store", json_paths=["arguments.sku"])
    cid = import_atif(store, source)
    assert "synthetic-private-value" not in store.spool_path(cid).read_text()
    result = export_atif(store, cid, tmp_path / "sanitized.atif.jsonl")
    assert "synthetic-private-value" not in result.read_text()
    assert len(read_atif(result).trajectories) == 1


def test_old_jsonl_import_keeps_existing_semantics(tmp_path, monkeypatch):

    home = tmp_path / "traces"
    monkeypatch.setattr(cli, "_store_root", lambda: home)
    path = tmp_path / "ordinary.jsonl"
    step = {"tool": "lookup", "arguments": {"sku": "F4"}, "result": "ok"}
    path.write_text(json.dumps({"episode_id": "sample", "steps": [step]}) + "\n")
    result = CliRunner().invoke(cli.app, ["capture", "import", str(path), "-c", "current"])
    assert result.exit_code == 0, result.exception
    (episode,) = HarnessStore(home).capture_episodes("current")
    assert episode.episode_id == "sample"


@pytest.mark.parametrize("agent", ["codex", "claude-code"])
def test_explicit_local_agent_file_through_sdk(tmp_path, monkeypatch, agent):

    home = tmp_path / "store"
    monkeypatch.setattr(cli, "_store_root", lambda: home)
    path = tmp_path / "session.jsonl"
    if agent == "codex":
        rows = [
            {"type": "session_meta", "payload": {"id": "synthetic", "cli_version": "1.0.0"}},
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "Check stock"}],
                },
            },
            {
                "type": "response_item",
                "payload": {"type": "function_call", "name": "lookup", "call_id": "call-a", "arguments": '{"sku":"M"}'},
            },
            {
                "type": "response_item",
                "payload": {"type": "function_call_output", "call_id": "call-a", "output": "available"},
            },
        ]
    else:
        rows = [
            {
                "type": "user",
                "sessionId": "synthetic",
                "uuid": "a",
                "message": {"role": "user", "content": "Check stock"},
            },
            {
                "type": "assistant",
                "sessionId": "synthetic",
                "uuid": "b",
                "parentUuid": "a",
                "message": {
                    "role": "assistant",
                    "id": "m-1",
                    "content": [{"type": "tool_use", "id": "call-a", "name": "lookup", "input": {"sku": "M"}}],
                },
            },
            {
                "type": "user",
                "sessionId": "synthetic",
                "uuid": "c",
                "parentUuid": "b",
                "message": {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "call-a", "content": "available"}],
                },
            },
        ]
    for i, row in enumerate(rows):
        row["timestamp"] = f"2026-11-03T00:00:0{i}Z"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    result = CliRunner().invoke(cli.app, ["capture", "import", str(path), "--format", agent, "-c", "demo"])
    assert result.exit_code == 0, result.output
    (ep,) = HarnessStore(home).capture_episodes("demo")
    norm = normalize_episode(ep)
    (step,) = norm.steps
    assert norm.user_request == "Check stock"
    assert step.host_tool == "lookup" and step.arguments == {"sku": "M"}
    assert step.result == "available"
