"""Launcher contract for externally isolated generated A5 Python.

An independently reviewed adapter supplies an isolated child process. This host
module brokers only declared tools and bounded semantic selection through an
inherited anonymous local socket pair. Public inputs and frozen source cross
stdin; provider keys and model handles never enter the child. Limits are passed
to the trusted adapter and enforced by this protocol; this module is not an OS
sandbox itself.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import selectors
import signal
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

from jdsl import ToolCall
from jdsl_harness.eval.comparison import model_semantic
from jdsl_harness.eval.generated import GeneratedArtifact, GeneratedResult
from jdsl_harness.eval.metrics import summarize_inference

TRANSPORT_LIMIT = 16 * 1024 * 1024


def load_launcher(path: str | Path, *, repository: str | Path):
    path = Path(path).resolve(strict=True)
    root = Path(repository).resolve(strict=True)
    if path.is_relative_to(root) or not path.is_file():
        raise ValueError("the A5 sandbox launcher must be an external regular Python file")
    spec = importlib.util.spec_from_file_location("jdsl_external_a5_launcher", path)
    if spec is None or spec.loader is None:
        raise ValueError("cannot load the external A5 sandbox launcher")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "build_launch_command", None)):
        raise ValueError("external A5 adapter needs build_launch_command()")
    revision = module.__dict__.get("adapter_revision")
    if not isinstance(revision, str) or not revision.strip():
        raise ValueError("external A5 adapter needs a non-empty immutable adapter_revision string")
    # A frozen string, not a callback or mutable revision object. live_cli will
    # verify it against the separately approved boundary proof.
    module.adapter_revision = revision
    return module


def execute_external(
    artifact: GeneratedArtifact,
    *,
    bindings: dict[str, Any],
    inputs: dict[str, Any],
    small_model: Any,
    small_model_id: str | None = None,
    step_limit: int = 20,
    context_chars: int = 30_000,
    time_limit_seconds: float = 30.0,
    memory_limit_mb: int = 256,
    launcher: Any,
) -> GeneratedResult:
    """Execute generated Python only in the adapter-supplied child process."""
    started = time.monotonic()
    boundary = None
    phases = []
    deadline = started + time_limit_seconds
    telemetry = getattr(small_model, "telemetry", None)
    baseline = len(telemetry.records) if telemetry is not None else 0
    process = None
    broker = child = selector = None
    try:
        if time_limit_seconds <= 0 or memory_limit_mb <= 0:
            raise ValueError("external A5 time and memory limits must be positive")
        boundary = artifact.external_execution
        if not boundary or boundary.get("source_sha256") != artifact.digest:
            raise ValueError("generated source is not bound to its external execution identity")
        if any(
            not isinstance(boundary.get(key), str) or not boundary[key] for key in ("adapter_revision", "proof_digest")
        ):
            raise ValueError("external A5 needs non-empty adapter and proof identities")
        command = launcher.build_launch_command(
            source_sha256=artifact.digest,
            memory_limit_mb=memory_limit_mb,
            time_limit_seconds=time_limit_seconds,
            step_limit=step_limit,
            context_chars=context_chars,
        )
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(value, str) or not value for value in command)
        ):
            raise ValueError("external A5 adapter must return a non-empty argv list")
        if boundary.get("reviewed_launch_argv") != command:
            raise ValueError("external A5 launch differs from its reviewed concrete argv")
        broker, child = socket.socketpair()
        child_fd = child.fileno()
        boundary = {**boundary, "launcher_argv_sha256": sha256(json.dumps(command).encode())}
        request = json.dumps(
            {
                "schema": "jdsl.external_a5_request.v1",
                "source": artifact.source,
                "source_sha256": artifact.digest,
                "inputs": inputs,
                "step_limit": step_limit,
                "context_chars": context_chars,
                "boundary": boundary,
                "broker_fd": child_fd,
                "time_limit_seconds": time_limit_seconds,
                "memory_limit_mb": memory_limit_mb,
            },
            allow_nan=False,
        ).encode()
        if len(request) > TRANSPORT_LIMIT:
            raise ValueError("external A5 request exceeds its transport limit")
        # PATH is needed only to resolve a command without an absolute executable.
        # No provider or approval credential is inherited by generated code.
        environment = {"PATH": os.environ.get("PATH", ""), "LANG": "C.UTF-8"}
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=environment,
            pass_fds=(child_fd,),
            start_new_session=True,
            close_fds=True,
        )
        child.close()
        os.set_blocking(process.stdin.fileno(), False)
        broker.setblocking(False)
        selector = selectors.DefaultSelector()
        selector.register(process.stdin, selectors.EVENT_WRITE, "stdin")
        selector.register(broker, selectors.EVENT_READ, "broker")
        selector.register(process.stderr, selectors.EVENT_READ, "stderr")
        _check_deadline(deadline)
        buffers, calls, terminal = {"stderr": b"", "broker": b""}, 0, None
        seen_call_ids: set[str] = set()
        outgoing = bytearray()
        request_pending = memoryview(request)
        while terminal is None:
            _check_deadline(deadline)
            events = selector.select(min(0.05, max(deadline - time.monotonic(), 0)))
            _check_deadline(deadline)
            for key, event in events:
                channel = key.data
                if channel == "stdin":
                    sent = os.write(process.stdin.fileno(), request_pending[:65536])
                    if sent <= 0:
                        raise RuntimeError("external A5 stdin send made no progress")
                    request_pending = request_pending[sent:]
                    if not request_pending:
                        selector.unregister(process.stdin)
                        process.stdin.close()
                    continue
                if channel == "broker" and event & selectors.EVENT_WRITE:
                    if outgoing:
                        sent = broker.send(outgoing)
                        if sent <= 0:
                            raise RuntimeError("external A5 reply send made no progress")
                        del outgoing[:sent]
                    if not outgoing:
                        selector.modify(broker, selectors.EVENT_READ, "broker")
                if channel == "broker" and not event & selectors.EVENT_READ:
                    continue
                _check_deadline(deadline)
                data = broker.recv(65536) if channel == "broker" else os.read(key.fileobj.fileno(), 65536)
                if not data:
                    selector.unregister(key.fileobj)
                    if channel == "broker":
                        raise RuntimeError("external A5 broker closed before a terminal result")
                    continue
                buffers[channel] += data
                if len(buffers[channel]) > TRANSPORT_LIMIT:
                    raise ValueError("external A5 transport exceeded 16 MB")
                if channel != "broker":
                    continue
                while b"\n" in buffers["broker"]:
                    encoded, buffers["broker"] = buffers["broker"].split(b"\n", 1)
                    if not encoded or len(encoded) > TRANSPORT_LIMIT:
                        raise ValueError("external A5 message is empty or exceeds its limit")
                    message = json.loads(encoded)
                    if not isinstance(message, dict):
                        raise ValueError("external A5 broker message must be an object")
                    if message.get("kind") == "done":
                        terminal = message
                        break
                    call_id = _request_call_id(message, seen_call_ids)
                    if message["kind"] not in ("call", "infer") or calls >= step_limit:
                        reply = {"error": "semantic/tool step limit exhausted or invalid operation"}
                    else:
                        calls += 1
                        if message["kind"] == "call":
                            try:
                                name, arguments = message.get("name"), message.get("arguments")
                                if not isinstance(name, str) or not isinstance(arguments, dict):
                                    raise TypeError("tools.call needs name and dict arguments")
                                function = bindings.get(name)
                                if function is None:
                                    raise ValueError(f"unknown capability {name!r}")
                                reply = {"result": function(**arguments)}
                            except Exception as error:
                                reply = {"error": f"{type(error).__name__}: {error}"}
                        else:
                            # Provider/admission/accounting faults escape to the
                            # attempt handler. A later generated success is invalid.
                            semantic_request = message.get("request")
                            candidates = message.get("candidates")
                            if not isinstance(semantic_request, str) or not isinstance(candidates, (list, dict)):
                                reply = {"error": "infer needs request text and candidate collection"}
                            else:
                                reply = model_semantic(
                                    small_model,
                                    ToolCall(
                                        "a5-external",
                                        "infer",
                                        {"request": semantic_request, "candidates": candidates},
                                    ),
                                    small_model_id,
                                    context_chars,
                                )
                    _check_deadline(deadline)
                    pending = _encode_reply(call_id, reply)
                    if outgoing:
                        outgoing.extend(pending)
                        selector.modify(broker, selectors.EVENT_READ | selectors.EVENT_WRITE, "broker")
                    elif not _send(broker, pending):
                        # _send consumed only the unsent suffix; preserve it once.
                        outgoing.extend(pending)
                        selector.modify(broker, selectors.EVENT_READ | selectors.EVENT_WRITE, "broker")
                if terminal is not None:
                    break
        if terminal is None:
            raise RuntimeError("external A5 terminated without a result")
        if set(terminal) != {"kind", "source_sha256", "result"} or terminal.get("source_sha256") != artifact.digest:
            raise ValueError("external A5 terminal frame is not for this generated source")
        result = terminal.get("result")
        if not isinstance(result, dict):
            raise ValueError("external A5 result must be an object")
        if result.get("schema") != "jdsl.external_a5_result.v1" or result.get("source_sha256") != artifact.digest:
            raise ValueError("external A5 result lacks its exact source identity")
        if (
            result.get("adapter_revision") != boundary.get("adapter_revision")
            or result.get("proof_digest") != boundary.get("proof_digest")
            or result.get("launcher_argv_sha256") != boundary["launcher_argv_sha256"]
        ):
            raise ValueError("external A5 result does not match its approved adapter/proof/launch command")
        if result.get("filesystem_isolation") is not True or result.get("process_isolation") is not True:
            raise ValueError("external A5 did not execute within its declared isolation boundary")
        if result.get("status") == "failure":
            raise RuntimeError(str(result.get("reason") or "external generated-code failure"))
        if result.get("status") not in ("complete", "abstained"):
            raise ValueError("invalid external A5 result")
        final = result.get("state", {})
        if not isinstance(final, dict):
            raise ValueError("external A5 state must be an object")
        inference = (
            summarize_inference(telemetry.records[baseline:]) if telemetry else {"measurement_status": "uninstrumented"}
        )
        phases = [
            {
                "arm": "A5",
                "phase": "external_os_sandbox",
                "tool_and_semantic_steps": calls,
                "runtime_seconds": max(time.monotonic() - started, 0.0),
                "boundary": {key: value for key, value in boundary.items() if key != "phases"},
            }
        ]
        return GeneratedResult(
            "success" if result["status"] == "complete" else "abstained",
            final,
            result.get("reason") or "external_generated_terminal",
            inference,
            phases,
        )
    except Exception as error:
        inference = (
            summarize_inference(telemetry.records[baseline:]) if telemetry else {"measurement_status": "uninstrumented"}
        )
        phases = [{"arm": "A5", "phase": "external_os_sandbox", "error": repr(error)}]
        if boundary is not None:
            phases[0]["boundary"] = {key: value for key, value in boundary.items() if key != "phases"}
        return GeneratedResult(
            "failure",
            {},
            f"{'timeout' if isinstance(error, TimeoutError) else 'crash'}: {type(error).__name__}: {error}",
            inference,
            phases,
        )
    finally:
        if boundary is not None:
            boundary["phases"] = phases if "phases" in locals() else [{"arm": "A5", "phase": "external_os_sandbox"}]
        _stop_process(process, deadline)
        if selector is not None:
            selector.close()
        if process is not None:
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
        for connection in (broker, child):
            if connection is not None:
                connection.close()


def _check_deadline(deadline: float) -> None:
    if time.monotonic() >= deadline:
        raise TimeoutError("external A5 exceeded its parent deadline")


def _request_call_id(message: dict[str, Any], seen: set[str]) -> str:
    if not {"kind", "call_id"} <= set(message):
        raise ValueError("external A5 request needs kind and call_id")
    call_id = message["call_id"]
    if not isinstance(call_id, str) or not call_id.strip() or "\n" in call_id:
        raise ValueError("external A5 request call_id must be a non-empty single-line string")
    if call_id in seen:
        raise ValueError(f"duplicate external A5 request call_id {call_id!r}")
    seen.add(call_id)
    return call_id


def _encode_reply(call_id: str, reply: Any) -> bytearray:
    message = json.dumps({"kind": "reply", "call_id": call_id, "reply": reply}, allow_nan=False).encode()
    if len(message) + 1 > TRANSPORT_LIMIT:
        raise ValueError("external A5 reply exceeds its transport limit")
    return bytearray(message + b"\n")


def _send(connection: socket.socket, message: bytearray) -> int:
    """Start one complete buffered reply; a short nonblocking send retains the rest."""
    sent = connection.send(message)
    if sent <= 0:
        raise RuntimeError("external A5 reply send made no progress")
    if sent < len(message):
        del message[:sent]
        return 0
    message.clear()
    return sent


def _stop_process(process: subprocess.Popen | None, deadline: float) -> None:
    if process is None:
        return
    # The leader may have exited while descendants still own the process group.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            process.kill()
        except ProcessLookupError:
            pass
    try:
        # Reap zombies even if the common execution deadline has just elapsed.
        process.wait(timeout=max(0.1, min(1.0, deadline - time.monotonic())))
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                process.kill()
            except ProcessLookupError:
                pass
        process.wait(timeout=1)


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


__all__ = ["execute_external", "load_launcher"]
