"""Isolated generated-Python A5 baseline.

Generated code is never replaced by a JDSL program. It runs once in a fresh
spawned child per attempt. Tools are JSON RPC calls back to the parent; its only
model operation is the common small-model ``infer`` selection. No world,
checker, model credential or truth field crosses into the worker.

The default boundary first asks the OS for a separate network namespace. If the
kernel refuses, arbitrary generated code stays unexecuted. Only an explicitly
labelled deterministic offline fixture may test under the weaker Python-level
socket shim. CPU/address-space/wall-time ceilings are child/parent enforced.
This is an evaluation boundary, not a general-purpose hostile-code sandbox.
"""

from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import resource
import time
from dataclasses import dataclass, field
from typing import Any

from jdsl.telemetry import InferenceRecord
from jdsl_harness.eval._sandbox_boundary import install_offline_transport_boundary
from jdsl_harness.eval.metrics import summarize_inference

GENERATED_CONTRACT = """Write Python defining exactly:
run(inputs: dict) -> dict.
Use tools.call(name, arguments_dict) for declared host capabilities.
Use infer(request: str, candidates: list|dict) for the one bounded semantic
candidate selection; it returns a full candidate dict or {"error": ...}.
Return {"status": "complete"|"abstained", "reason": str?, "state": dict?}.
Retain the observed target as state.order or state.ticket and any successful
cancellation as state.cancellation. Do not guess IDs or alter host authority.
"""


@dataclass(frozen=True)
class GeneratedArtifact:
    """Frozen generated source plus its equal-evidence construction ledger."""

    family: str
    source: str
    evidence_digest: str
    repair_rounds: int = 0
    review_seconds: float = 0.0
    verification_seconds: float = 0.0
    maintenance_seconds: float = 0.0
    construction_seconds: float = 0.0
    construction_usd: float | None = None
    external_execution: dict[str, Any] | None = None
    teacher_model_id: str | None = None
    teacher_calls: int = 0
    teacher_usage: dict[str, Any] | None = None
    inference: tuple[InferenceRecord, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.source.strip() or len(self.source.encode()) > 1_000_000:
            raise ValueError("generated source must be non-empty and at most 1 MB")
        if not self.family.replace("_", "").replace("-", "").isalnum():
            raise ValueError("generated family must be a simple identifier")

    @property
    def digest(self) -> str:
        return "sha256:" + hashlib.sha256(self.source.encode()).hexdigest()


class GeneratedInfrastructureError(RuntimeError):
    """The generated-code boundary itself could not be started or reached.

    This is evaluation infrastructure, not evidence about the generated
    program's behaviour, so callers must retain the row as non-evaluable.
    """


@dataclass
class GeneratedResult:
    status: str
    final_state: dict[str, Any]
    reason: str
    inference: dict[str, Any]
    phases: list[dict[str, Any]] = field(default_factory=list)
    semantic_calls: int = 0


def execute_generated(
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
    allow_offline_socket_shim: bool = False,
) -> GeneratedResult:
    """Execute one source digest in an isolated child and route real usage once."""
    methods = ("spawn", "forkserver")
    context = None
    for method in methods:
        try:
            context = mp.get_context(method)
            break
        except ValueError:
            continue
    if context is None:
        raise RuntimeError("generated Python requires spawn or forkserver multiprocessing")
    offline_fixture = artifact.metadata.get("fixture") == "deterministic_offline_only"
    if allow_offline_socket_shim and not offline_fixture:
        return _failure(PermissionError("socket shim is reserved for deterministic offline fixtures"), None)
    try:
        connection, child_connection = context.Pipe(duplex=True)
        # A CPU ceiling well below the configured wall limit is a real child-bound
        # timeout even when generated code sleeps or busy-loops. It is not telemetry.
        cpu_seconds = max(1, int(time_limit_seconds))
        process = context.Process(
            target=_generated_process,
            args=(
                artifact.source,
                child_connection,
                dict(inputs),
                memory_limit_mb,
                cpu_seconds,
                allow_offline_socket_shim,
            ),
            name=f"jdsl-a5-{artifact.family}",
        )
        process.start()
    except Exception as error:  # noqa: BLE001 - the worker never ran, so no program behaviour exists
        # A refused/local spawn (daemonic parent, bootstrapping phase, resource
        # shortage) means no generated instruction executed. Scoring that as a
        # program crash would blame the artifact for an evaluation-environment
        # failure, so it is retained as infrastructure instead.
        raise GeneratedInfrastructureError(
            f"generated worker could not start: {type(error).__name__}: {error}"
        ) from error
    # Both ends are JSON strings, including early OS-isolation failures.
    # Keeping a single transport encoding avoids deadlocking an admitted worker
    # after an otherwise correctly reported boundary refusal.
    child_connection.close()
    calls = 0
    terminal = None
    error = None
    deadline = time.monotonic() + time_limit_seconds
    telemetry = getattr(small_model, "telemetry", None)
    semantic_calls = 0
    baseline = len(telemetry.records) if telemetry is not None else 0
    try:
        while True:
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("generated worker exceeded its wall-time limit")
                if not connection.poll(min(remaining, 0.05)):
                    continue
                message = json.loads(connection.recv())
                if not isinstance(message, dict):
                    raise ValueError("generated broker message is not an object")
            except EOFError:
                break
            kind = message.get("kind")
            if kind == "ready":
                _send(connection, {"kind": "source", "source": artifact.source})
                continue
            if kind == "done":
                terminal = message
                break
            if kind == "call":
                if calls >= step_limit:
                    reply = {"error": "tool step limit exhausted"}
                else:
                    calls += 1
                    name, arguments = message.get("name"), message.get("arguments")
                    function = bindings.get(name)
                    try:
                        if function is None:
                            raise ValueError(f"unknown capability {name!r}")
                        reply = {"result": function(**arguments)}
                    except Exception as exc:  # tool errors are returned to code
                        reply = {"error": f"{type(exc).__name__}: {exc}"}
                _send(connection, {"kind": "reply", "reply": reply, "call_id": message.get("call_id")})
            elif kind == "infer":
                if calls >= step_limit:
                    reply = {"error": "semantic/tool step limit exhausted"}
                else:
                    calls += 1
                    semantic_calls += 1
                    reply = _infer(small_model, message, small_model_id, context_chars)
                _send(connection, {"kind": "reply", "reply": reply, "call_id": message.get("call_id")})
            else:
                _send(
                    connection,
                    {
                        "kind": "reply",
                        "reply": {"error": "unknown broker operation"},
                        "call_id": message.get("call_id"),
                    },
                )
    except BaseException as exc:
        error = exc
    finally:
        # Do not let a blocked interpreter thread delay termination of its
        # spawned worker after a timeout or provider/tool exception.
        if process.is_alive():
            process.terminate()
        process.join(timeout=1.0)
        if process.is_alive():
            process.terminate()
            process.join(timeout=1.0)
            if process.is_alive() and hasattr(process, "kill"):
                process.kill()
                process.join(timeout=1.0)
        connection.close()
    if error is not None:
        return _failure(error, terminal, _inference(small_model, baseline))
    if process.exitcode not in (0, None) and terminal is None:
        timed_out = time.monotonic() >= deadline
        exit_error = (
            TimeoutError(f"generated worker exceeded its execution limit; exit code {process.exitcode}")
            if timed_out
            else RuntimeError(f"generated worker exited with code {process.exitcode}; crash may apply")
        )
        return _failure(exit_error, terminal, _inference(small_model, baseline))
    if terminal is None:
        return _failure(
            TimeoutError("generated worker terminated without a terminal outcome"),
            terminal,
            _inference(small_model, baseline),
        )
    if terminal.get("status") != "ok":
        return _failure(
            RuntimeError(str(terminal.get("error", "generated worker failure"))),
            terminal,
            _inference(small_model, baseline),
        )
    result = terminal.get("result")
    if not isinstance(result, dict) or result.get("status") not in ("complete", "abstained"):
        return _failure(ValueError("generated run() must return a complete/abstained contract"), terminal)
    final = result.get("state", {})
    if not isinstance(final, dict):
        return _failure(TypeError("generated state must be a dict"), terminal)
    terminal_status = result["status"]
    return GeneratedResult(
        status="success" if terminal_status == "complete" else "abstained",
        final_state=final,
        reason=result.get("reason") or "generated_terminal",
        inference=_inference(small_model, baseline),
        phases=[{"arm": "A5", "phase": "run", "tool_and_semantic_steps": calls}],
        semantic_calls=semantic_calls,
    )


def _failure(
    error: BaseException, terminal: dict[str, Any] | None, inference: dict[str, Any] | None = None
) -> GeneratedResult:
    classification = "timeout" if isinstance(error, TimeoutError) else "crash"
    return GeneratedResult(
        status="failure",
        final_state={},
        reason=f"{classification}: {type(error).__name__}: {error}",
        inference=inference or {"measurement_status": "unavailable"},
        phases=[{"arm": "A5", "phase": "run", "error": repr(error)}],
    )


def _infer(model: Any, message: dict[str, Any], model_id: str | None, context_chars: int) -> Any:
    try:
        # Identical payload path used by the reactive semantic broker.
        from jdsl import ToolCall
        from jdsl_harness.eval.comparison import model_semantic

        result = model_semantic(
            model,
            ToolCall("a5-infer", "infer", {"request": message["request"], "candidates": message["candidates"]}),
            model_id,
            context_chars,
        )
        return result if isinstance(result, dict) else {"id": result}
    except Exception as error:  # original error remains attributable at parent row
        return {"error": f"{type(error).__name__}: {error}"}


def _send(connection: Any, message: dict[str, Any]) -> None:
    if len(json.dumps(message, default=str)) > 16 * 1024 * 1024:
        raise ValueError("broker message exceeds 16 MB")
    connection.send(json.dumps(message, allow_nan=False))


def _generated_process(
    source: str,
    connection: Any,
    inputs: dict[str, Any],
    memory_limit_mb: int,
    cpu_seconds: int,
    allow_offline_socket_shim: bool = False,
) -> None:
    if not allow_offline_socket_shim:
        try:
            if not hasattr(os, "unshare"):
                raise PermissionError("Python lacks OS network-namespace controls")
            os.unshare(os.CLONE_NEWNET)
        except (AttributeError, PermissionError, OSError) as error:
            try:
                _send(
                    connection,
                    {
                        "kind": "done",
                        "status": "error",
                        "error": "OS network namespace unavailable before generated code: "
                        f"{type(error).__name__}: {error}; generated code was not executed; "
                        "supply a container/network sandbox or explicit deterministic offline fixture",
                    },
                )
            finally:
                connection.close()
            return
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        memory = memory_limit_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1024 * 1024, 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (OSError, ValueError):
        _send(connection, {"kind": "done", "status": "error", "error": "unable to install resource limits"})
        return

    def broker(kind: str, **message: Any) -> Any:
        identifier = f"worker-{kind}-{message.get('name', 'selection')}"
        _send(connection, {"kind": kind, "call_id": identifier, **message})
        response = json.loads(connection.recv())
        if response.get("kind") == "stop" or response.get("call_id") != identifier:
            raise RuntimeError("generated broker stopped or returned a mismatched response")
        reply = response.get("reply", {})
        if isinstance(reply, dict) and "error" in reply:
            return reply
        return reply.get("result") if kind == "call" else reply

    class ToolBroker:
        @staticmethod
        def call(name: str, arguments: dict[str, Any]) -> Any:
            if type(name) is not str or type(arguments) is not dict:
                raise TypeError("tools.call requires a string name and dict arguments")
            return broker("call", name=name, arguments=arguments)

    def infer(request: str, candidates: Any) -> Any:
        if type(request) is not str or not isinstance(candidates, (list, dict)):
            raise TypeError("infer requires a string request and list/dict candidates")
        return broker("infer", request=request, candidates=candidates)

    tools = ToolBroker()
    # This code imports only from the installed environment supplied to spawn.
    # Network disabling happens before untrusted code executes.
    try:
        if allow_offline_socket_shim:
            install_offline_transport_boundary()
        namespace = {"tools": tools, "infer": infer, "__name__": "jdsl_generated"}
        exec(compile(source, "<jdsl-generated-a5>", "exec"), namespace)  # noqa: S102
        function = namespace.get("run")
        if not callable(function):
            raise TypeError("generated source must define callable run(inputs)")
        result = function(json.loads(json.dumps(inputs)))
        _send(connection, {"kind": "done", "status": "ok", "result": result})
    except BaseException as error:
        _send(connection, {"kind": "done", "status": "error", "error": f"{type(error).__name__}: {error}"})
    finally:
        connection.close()


def _inference(model: Any, baseline: int = 0) -> dict[str, Any]:
    telemetry = getattr(model, "telemetry", None)
    if telemetry is None:
        measurement = summarize_inference([])
        measurement["measurement_status"] = "uninstrumented"
        return measurement
    measurement = summarize_inference(telemetry.records[baseline:])
    measurement["measurement_status"] = "observed"
    return measurement


__all__ = [
    "GENERATED_CONTRACT",
    "GeneratedArtifact",
    "GeneratedInfrastructureError",
    "GeneratedResult",
    "execute_generated",
]
