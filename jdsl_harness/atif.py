"""Interchange with public ATIF trajectories. Reading a trace never runs its tools."""

from __future__ import annotations

import io
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from itertools import chain
from pathlib import Path
from uuid import uuid4

from jdsl.trace.events import EventKind as K
from jdsl.trace.events import EventSource, TraceEvent
from jdsl_harness.adapters.atif_events import EVENT_HEADER, NAMESPACE, AtifEventWriter, extension_record


class AtifError(ValueError):
    """A malformed trajectory or an unsupported interchange operation."""


def looks_like_atif(path: Path) -> bool:
    """Route named files and recognizable headers without loading an SDK for native JSONL."""
    if path.name.lower().endswith((".atif-e.jsonl", ".atif.jsonl", ".atif.json")):
        return True
    with path.open("rb") as stream:
        header = stream.readline(65536)
    try:
        row = json.loads(header)
    except (UnicodeDecodeError, ValueError):
        return path.suffix.lower() == ".json" and header.strip() == b"{"
    if not isinstance(row, dict):
        return False
    return (
        row.get("type") in ("meta", "event")
        and row["type"] in row
        or str(row.get("schema_version", "")).startswith("ATIF-")
    )


def _sdk():
    try:
        import atif
        from atif import v2  # noqa: F401
    except ImportError as exc:
        raise AtifError("ATIF reading requires Python 3.12+ and atif[pydantic] 2.0") from exc
    return atif


def read_atif(path: Path, *, source_format: str = "atif"):
    """Validate input and use the standard consolidator for interleaved events."""
    sdk = _sdk()
    from atif.errors import AtifError as SdkError
    from atif.findings import Severity

    def check(finding, offset=0):
        if finding.severity == Severity.ERROR:
            line = f"line {finding.line - offset}: " if finding.line else ""
            raise AtifError(f"{line}{finding.rule_id}: {finding.message}")

    try:
        with Path(path).open("rb") as source:
            stream = source
            if source_format != "atif":
                from atif.adapters import ClaudeCodeAdapter, CodexAdapter

                adapters = {"claude-code": ClaudeCodeAdapter, "codex": CodexAdapter}
                if source_format not in adapters:
                    raise AtifError(f"unsupported agent format: {source_format}")
                # Use only the explicit file stream. No session-store discovery,
                # third-party entry points or automatic searches of home directories.
                stream = io.BytesIO()
                report = adapters[source_format]().import_stream(source, stream)
                for finding in report.findings:
                    check(finding)
                stream.seek(0)
            detected = sdk.detect_format(stream)
            stream.seek(0)
            if detected.headerless and detected.kind == "v2_events":
                # The SDK reader accepts headerless events, while its line validator
                # requires a meta record. Supply one to validation only.
                header = (json.dumps(EVENT_HEADER) + "\n").encode()
                lines = iter(lambda: stream.readline(sdk.ReadLimits().max_line_bytes + 1), b"")
                for finding in sdk.validate(chain((header,), lines), format="v2_events"):
                    check(finding, 1)
            else:
                for finding in sdk.validate(stream):
                    check(finding)
            stream.seek(0)
            doc = sdk.load_trajectories(stream, on_finding=check)
        for finding in sdk.validate_document(doc):
            check(finding)
        return doc
    except SdkError as exc:
        line = getattr(exc, "line", None)
        raise AtifError(f"line {line}: {exc}" if line else str(exc)) from exc


def _value(parts):
    if len(parts) == 1:
        item = parts[0]
        if item.get("type") == "text":
            return item["text"]
        if item.get("type") == "data":
            if item.get("extensions", {}).get(NAMESPACE, {}).get("wrapped_value") is True:
                return item["data"]["value"]
            return item["data"]
    return parts


def _project(doc, entry, capture_id, *, retain):
    """Treat foreign identifiers as data, never as local paths or primary keys."""
    episode_id = uuid4().hex
    source = EventSource(host="atif", adapter="atif")
    trajectory = entry.trajectory.model_dump(mode="json", exclude_none=True)

    def event(kind, payload, actor="system", parent=None, time=None):
        row = TraceEvent.new(
            kind, capture_id, episode_id, source=source, actor=actor, parent_event_id=parent, payload=payload
        )
        if time:
            row.timestamp = time
        return row

    start = {"trajectory_id": entry.trajectory_id, "session_id": entry.session_id}
    if retain:
        start["atif"] = trajectory
    inputs = trajectory.get("extensions", {}).get(NAMESPACE, {}).get("inputs")
    if isinstance(inputs, dict):
        start["inputs"] = inputs
    yield event(K.EPISODE_STARTED, start, time=trajectory.get("start_time"))
    pending = set()
    steps = entry.steps
    if entry.trajectory.parent_steps_excluded:
        try:
            steps = doc.resolve_delta_steps(entry.trajectory_id)
        except (KeyError, ValueError) as exc:
            raise AtifError(f"cannot resolve the prefix of trajectory {entry.trajectory_id}") from exc
    inherited = len(steps) - len(entry.steps)
    for index, item in enumerate(steps):
        step = item.model_dump(mode="json", exclude_none=True)
        source_name = step["source"]
        role = {"user": K.USER_MESSAGE, "agent": K.ASSISTANT_MESSAGE}.get(source_name, K.ANNOTATION)
        text = "".join(part.get("text", "") for part in step.get("content", []))
        content = {"text": text, "step_id": step["step_id"]}
        if index < inherited:
            content["inherited"] = True
        elif retain:
            content["atif"] = step
        message = event(
            role, content, {"user": "user", "agent": "model"}.get(source_name, "system"), time=step.get("start_time")
        )
        yield message
        results = []
        for action in step.get("actions", []):
            if action.get("type", "tool") != "tool":
                continue
            args = action.get("arguments") or {}
            if not isinstance(args, dict):
                raise AtifError("tool arguments must be an object")
            native = action.get("extensions", {}).get(NAMESPACE, {})
            tool = {"host_name": action["name"]}
            if isinstance(native.get("logical_id"), str):
                tool["logical_id"] = native["logical_id"]
            details = {"tool": tool, "arguments": args, "action_id": action["action_id"]}
            for key in ("store", "node_id"):
                if isinstance(native.get(key), str):
                    details[key] = native[key]
            approval = action.get("approval")
            if approval:
                details["approval"] = approval
                if approval.get("decision") != "approved":
                    yield event(
                        K.TOOL_CALL_PROPOSED,
                        details,
                        "model",
                        message.event_id,
                        action.get("start_time") or step.get("start_time"),
                    )
                    continue
            call = event(
                K.TOOL_CALL_STARTED,
                details,
                "tool",
                message.event_id,
                action.get("start_time") or step.get("start_time"),
            )
            yield call
            if action.get("errored") or action.get("error") is not None:
                error = action.get("error") or {}
                kind, payload = K.TOOL_CALL_FAILED, {"error": error.get("message") or "tool failed"}
                if "output" in action:
                    payload["result"] = _value(action["output"])
            elif "output" in action:
                kind, payload = K.TOOL_CALL_COMPLETED, {"result": _value(action["output"])}
            else:
                pending.add(action["action_id"])
                continue
            results.append(event(kind, payload, "tool", call.event_id, action.get("end_time") or step.get("end_time")))
        # Calls in a single response cannot have selected arguments using a sibling's result.
        yield from results
    if trajectory.get("status") == "completed" and not pending:
        yield event(K.EPISODE_FINISHED, {"status": "success"}, time=trajectory.get("end_time"))


def _check_id(capture_id: str) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*", capture_id):
        raise AtifError("expected a local capture identifier")


def import_atif(store, path: Path, *, capture_id: str | None = None, source_format: str = "atif") -> str:
    """Validate all trajectories before creating a capture. Ingest through normal redaction and hashing."""
    if capture_id is None:
        capture_id = uuid4().hex
    _check_id(capture_id)
    if store.spool_path(capture_id).exists():
        raise FileExistsError(f"Capture {capture_id!r} already exists")
    doc = read_atif(path, source_format=source_format)
    # A second raw copy of arguments inside a step would bypass native JSON-path
    # redactors. When redacting, retain only the normal projected payloads.
    retain = not store.redaction_enabled
    rows = [row for entry in doc.trajectories for row in _project(doc, entry, capture_id, retain=retain)]
    if not rows:
        raise AtifError("no trajectories to import")
    if retain:
        rows[0].payload["atif_document"] = {
            "event_count": len(rows),
            "headers": [
                row.model_dump(mode="json", exclude_none=True)
                for row in doc.to_records()
                if row.type not in {"trajectory", "step"}
            ],
        }
    store.start_capture(capture_id, host="atif", adapter="atif", exclusive=True)
    for row in rows:
        store.ingest(row)
    store.finish_capture(capture_id)
    return capture_id


def _preserved_records(rows):
    """Recover the consolidated SDK records of an intact, unredacted ATIF import."""
    envelope = rows[0].payload["atif_document"]
    count = envelope["event_count"]
    if len(rows) < count or any(r.source.adapter != "atif" for r in rows[:count]):
        raise AtifError("capture changed after import; export its current events instead")
    headers = envelope["headers"]
    yield from (r for r in headers if r["type"] in {"meta", "session"})
    scopes = {}
    for row in rows[:count]:
        if "atif" not in row.payload:
            continue
        if row.kind == K.EPISODE_STARTED:
            scope = {"trajectory_id": row.payload["trajectory_id"]}
            if row.payload.get("session_id") is not None:
                scope["session_id"] = row.payload["session_id"]
            scopes[row.episode_id] = scope
            yield {"type": "trajectory", **scope, "trajectory": row.payload["atif"]}
        else:
            yield {"type": "step", **scopes[row.episode_id], "step": row.payload["atif"]}
    yield from (r for r in headers if r["type"] not in {"meta", "session"})
    for row in rows[count:]:
        if row.episode_id not in scopes or row.kind not in (K.ANNOTATION, K.ENVIRONMENT_REWARD, K.ENVIRONMENT_VERDICT):
            raise AtifError("new execution events after import; export the current events instead")
        yield extension_record(row, scopes[row.episode_id])


@contextmanager
def _new_document(path: Path, *, events=False):
    """Link only complete files into place. Even a concurrent creator wins over this writer."""
    if path.exists():
        raise FileExistsError(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        output = Path(tmp) / ("run.atif-e.jsonl" if events else "run.atif.jsonl")
        yield output
        if not events or sys.version_info >= (3, 12):
            read_atif(output)
        output.chmod(0o600)
        os.link(output, path)


def consolidate_atif(source: Path, path: Path) -> Path:
    """Validate, consolidate and hydrate an ATIF input independently of the capture store."""
    sdk = _sdk()
    with _new_document(Path(path)) as output:
        sdk.dump(sdk.hydrate(read_atif(source)), output)
    return Path(path)


def export_atif(store, capture_id: str, path: Path, *, document_type: str | None = None) -> Path:
    """Export a sealed spool. Publish the file only when it is complete, never replacing an existing path."""
    _check_id(capture_id)
    path = Path(path)
    if document_type is None:
        document_type = "events" if path.name.endswith(".atif-e.jsonl") else "trajectories"
    if document_type not in {"trajectories", "events"}:
        raise AtifError("expected events or trajectories")
    rows = iter(store.iter_capture(capture_id))
    first = next(rows, None)
    if first is None:
        raise AtifError(f"no events in capture {capture_id!r}")
    with _new_document(path, events=document_type == "events") as output:
        if document_type == "trajectories" and first.source.adapter == "atif" and "atif_document" in first.payload:
            sdk = _sdk()
            sdk.write_raw_records(_preserved_records([first, *rows]), output)
        else:
            stream = output.parent / "run.atif-e.jsonl"
            with AtifEventWriter(stream) as writer:
                writer.emit(first)
                for row in rows:
                    writer.emit(row)
            if document_type == "trajectories":
                sdk = _sdk()
                doc = read_atif(stream)
                normalized = sdk.normalize_document_actions(doc, sdk.BuiltinActionNormalizer())
                sdk.dump(sdk.hydrate(normalized), output)
    return path
