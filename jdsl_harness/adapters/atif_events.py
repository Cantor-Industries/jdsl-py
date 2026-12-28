"""Project sealed harness events onto ATIF v2 event records, without calling tools."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import replace
from pathlib import Path
from urllib.parse import quote

from jdsl.trace.events import EventKind as K
from jdsl.trace.events import TraceEvent

NAMESPACE = "org.jdsl.trace"
EVENT_HEADER = {"type": "meta", "meta": {"schema_version": "ATIF-v2.0", "document_type": "events"}}
_OWN_HEADER = {"type": "meta", "meta": {**EVENT_HEADER["meta"], "extensions": {NAMESPACE: {"writer": 1}}}}


def extension_record(row: TraceEvent, scope: dict) -> dict:
    """Represent a native observation without manufacturing an agent action."""
    data = {
        "event_id": row.event_id,
        "timestamp": row.timestamp,
        "kind": row.kind,
        "payload": row.payload,
        "parent_event_id": row.parent_event_id,
    }
    return {"type": "extension", **scope, "extension": {"namespace": NAMESPACE, "data": data}}


def _output(result):
    if isinstance(result, str):
        return [{"text": result}]
    if isinstance(result, dict):
        return [{"data": result}]
    return [{"data": {"value": result}, "extensions": {NAMESPACE: {"wrapped_value": True}}}]


def _action(row):
    payload = row.payload
    tool = payload.get("tool") or {}
    name = tool.get("host_name") or tool.get("logical_id")
    args = payload.get("arguments") or {}
    if not name or not isinstance(args, dict):
        raise ValueError("tool call requires a name and an argument object")
    action = {"type": "tool", "action_id": row.event_id, "name": name, "arguments": args, "start_time": row.timestamp}
    native = {"store": payload.get("store"), "node_id": payload.get("node_id"), "logical_id": tool.get("logical_id")}
    if any(native.values()):
        action["extensions"] = {NAMESPACE: {k: v for k, v in native.items() if v}}
    if name in {"Bash", "bash", "exec_command", "run_terminal_cmd", "shell_command"}:
        command = args.get("command") or args.get("cmd")
        cwd = args.get("cwd") or args.get("workdir")
        if isinstance(command, str):
            shell = {"command": command}
            if isinstance(cwd, str):
                shell["cwd"] = cwd
            action["canonical"] = {"shell_command": shell}
    return action


def _model_step(row, requested_model):
    payload = row.payload
    step = {"source": "agent"}
    model = payload.get("model_id") or requested_model or row.source.model
    if model:
        step["model"] = {"name": model}
    usage = payload.get("usage") or {}
    metrics = {}
    for key in (
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "reasoning_tokens",
        "cost_usd",
        "retry_count",
    ):
        value = usage.get(key, payload.get(key))
        if value is not None:
            metrics[key] = value
    if payload.get("elapsed_ms") is not None:
        metrics["duration_ms"] = payload["elapsed_ms"]
    if metrics:
        step["metrics"] = metrics
    if payload.get("status") == "failure":
        step["error"] = {"message": str(payload.get("error") or "model failed")}
        step["stop_reason"] = "errored"
    elif "parsed_output" in payload or "raw_output" in payload:
        result = payload.get("raw_output")
        step["content"] = _output(result if result is not None else payload.get("parsed_output"))
    return step


class AtifEventWriter:
    """Append one line at a time to a fresh stream. Use after the store's redactor."""

    def __init__(self, path: Path, *, resume: bool = False, redactor=None):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._redactor = redactor
        self._started = set()
        self._pending = {}
        self._models = {}
        self.failure: Exception | None = None
        if resume:
            self._file = open(self.path, "a+b", opener=lambda p, flags: os.open(p, flags & ~os.O_CREAT))
        else:
            self._file = open(self.path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600))
        try:
            if resume:
                self._restore()
            else:
                self._write(_OWN_HEADER)
        except BaseException:
            self._file.close()
            raise

    def _restore(self):
        """Rebuild open correlations from this writer's intact log, never truncating a torn row."""
        from jdsl_harness.atif import read_atif

        self._file.seek(0)
        header = self._file.readline(65536)
        if not header.endswith(b"\n") or json.loads(header) != _OWN_HEADER:
            raise ValueError("resume requires a JDSL ATIF event stream")
        read_atif(self.path)
        for line in self._file:
            if not line.endswith(b"\n"):
                raise ValueError("cannot resume a stream with an incomplete last line")
            row = json.loads(line)
            tid = row.get("trajectory_id")
            event = row.get("event", {})
            if "trajectory" in event:
                self._started.add(tid)
            for action in event.get("step", {}).get("actions", []):
                self._pending[tid, action["action_id"]] = "canonical" in action
            if "action" in event:
                self._pending.pop((tid, event["action"]["action_id"]), None)
            data = row.get("extension", {}).get("data", {})
            if data.get("kind") == K.MODEL_REQUESTED:
                self._models[tid, data["event_id"]] = data["payload"].get("model_id")
            if "response_id" in event:
                self._models.pop((tid, event["response_id"]), None)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        self.close()
        if exc_type is None and self.failure is not None:
            raise RuntimeError("ATIF event stream interrupted") from self.failure

    def close(self):
        with self._lock:
            self._file.close()

    def _write(self, record):
        data = json.dumps(record, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        self._file.write((data + "\n").encode())
        self._file.flush()

    def emit(self, row: TraceEvent) -> TraceEvent:
        with self._lock:
            try:
                if self._redactor is not None:
                    row = replace(row, payload=self._redactor.redact(row.payload))
                self._emit(row)
            except Exception as exc:
                self.failure = exc
                raise
        return row

    def _emit(self, row):
        tid = quote(row.capture_id, safe="") + "/" + quote(row.episode_id, safe="")
        scope = {"session_id": row.capture_id, "trajectory_id": tid}
        meta = {"event_id": row.event_id, "timestamp": row.timestamp}
        kind, payload = row.kind, row.payload

        def send(**fields):
            if "step" in fields and payload.get("response_id"):
                fields["response_id"] = payload["response_id"]
            self._write({"type": "event", **scope, "event": {**meta, **fields}})

        if kind in (K.CAPTURE_STARTED, K.CAPTURE_FINISHED):
            # CaptureCoordinator uses a sentinel episode for session metadata.
            # It has no agent steps and must not become its own trajectory.
            del scope["trajectory_id"]
            key = "start" if kind == K.CAPTURE_STARTED else "finish"
            send(session={"extensions": {NAMESPACE: {key: payload}}})
            return

        if tid not in self._started:
            agent = {"name": row.source.host or "jdsl"}
            if row.source.model:
                agent["model"] = {"name": row.source.model}
            start = {"agent": agent}
            if kind == K.EPISODE_STARTED:
                start["extensions"] = {NAMESPACE: {"inputs": payload.get("inputs", {})}}
                if isinstance(payload.get("skill"), str):
                    start["title"] = payload["skill"]
            event_id = row.event_id if kind == K.EPISODE_STARTED else f"start:{row.event_id}"
            send(event_id=event_id, trajectory=start)
            self._started.add(tid)
            if kind == K.EPISODE_STARTED:
                return

        if kind in (K.USER_MESSAGE, K.ASSISTANT_MESSAGE):
            source = "user" if kind == K.USER_MESSAGE else "agent"
            send(step={"source": source, "content": [{"text": payload.get("text", "")}]})
        elif kind == K.MODEL_RESPONDED:
            requested_model = self._models.pop((tid, row.parent_event_id), None)
            send(
                step=_model_step(row, requested_model),
                response_id=payload.get("response_id") or row.parent_event_id or row.event_id,
            )
        elif kind == K.TOOL_CALL_STARTED:
            action = _action(row)
            send(step={"source": "agent", "content": [{"action_id": row.event_id}], "actions": [action]})
            self._pending[tid, row.event_id] = "canonical" in action
        elif kind in (K.TOOL_CALL_COMPLETED, K.TOOL_CALL_FAILED) and (tid, row.parent_event_id) in self._pending:
            update = {"action_id": row.parent_event_id, "end_time": row.timestamp}
            if kind == K.TOOL_CALL_FAILED:
                update.update(errored=True, error={"message": str(payload.get("error") or "tool failed")})
            if "result" in payload:
                result = payload["result"]
                update["output"] = _output(result)
                if (
                    self._pending[tid, row.parent_event_id]
                    and isinstance(result, dict)
                    and type(result.get("exit_code")) is int
                ):
                    update["canonical"] = {"shell_command": {"exit_code": result["exit_code"]}}
                    if result["exit_code"] != 0:
                        update["errored"] = True
            send(action=update)
            del self._pending[tid, row.parent_event_id]
        elif kind == K.EPISODE_FINISHED:
            status = payload.get("status") or "completed"
            status = {"success": "completed", "failure": "failed"}.get(status, status)
            send(trajectory={"status": status})
        else:
            # Preserve unmatched results and runtime observations without inventing agent turns.
            if kind == K.MODEL_REQUESTED:
                self._models[tid, row.event_id] = payload.get("model_id")
            self._write(extension_record(row, scope))
