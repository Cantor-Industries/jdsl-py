"""External-A5 protocol fakes; these do not establish a genuine OS sandbox."""

from __future__ import annotations

import json
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest

from jdsl.provider import LanguageModel
from jdsl.telemetry import InferenceTelemetry
from jdsl_harness.eval.external_a5 import _encode_reply, _send, execute_external, load_launcher
from jdsl_harness.eval.generated import GeneratedArtifact


def _launcher(tmp_path: Path, body: str, *, revision="fake-revision"):
    """Local protocol child; never used as authenticated sandbox evidence."""
    runner = tmp_path / "external" / "child.py"
    runner.parent.mkdir(exist_ok=True)
    runner.write_text("""import json, os, socket, sys\n""" + body)
    launcher = tmp_path / "launcher.py"
    launcher.write_text(f"""import sys
adapter_revision = {revision!r}
def build_launch_command(**kwargs):
    return [sys.executable, {str(runner)!r}]

""")
    return launcher


class _Launcher:
    def __init__(self, path):
        import importlib.util

        spec = importlib.util.spec_from_file_location("fake_external_launcher", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.module = module
        self.adapter_revision = getattr(module, "adapter_revision", "unverified")
        self.kwargs = []

    def build_launch_command(self, **kwargs):
        self.kwargs.append(kwargs)
        return self.module.build_launch_command(**kwargs)


def _boundary(artifact):
    return {
        "source_sha256": artifact.digest,
        "proof_digest": "fake-proof",
        "adapter_revision": "fake-revision",
        "filesystem_isolation": "verified_external",
        "process_isolation": "verified_external",
    }


def _artifact(source, tmp_path):
    artifact = GeneratedArtifact("fake", source, "offline-test")
    from sys import executable

    return replace(
        artifact,
        external_execution={
            **_boundary(artifact),
            "reviewed_launch_argv": [executable, str(tmp_path / "external" / "child.py")],
        },
    )


def test_fake_child_executes_generated_source_not_a_jdsl_substitute(tmp_path, monkeypatch):
    monkeypatch.setenv("TINKER_API_KEY", "must-not-inherit")
    launcher = _Launcher(
        _launcher(
            tmp_path,
            """request = json.load(sys.stdin)
assert os.environ.get("TINKER_API_KEY") is None
assert request["boundary"]["adapter_revision"] == "fake-revision"
connection = socket.socket(fileno=request["broker_fd"])
stream = connection.makefile("rwb")
def rpc(message):
    stream.write((json.dumps(message) + "\\n").encode())
    stream.flush()
    return json.loads(stream.readline())["reply"]
namespace = {"tools": type("Tools", (), {"call": staticmethod(lambda name, arguments:
    rpc({"kind": "call", "call_id": name, "name": name, "arguments": arguments}).get("result"))}),
    "infer": lambda request, candidates: rpc({"kind": "infer", "call_id": "select",
    "request": request, "candidates": candidates})}
exec(compile(request["source"], "<fake-child>", "exec"), namespace)
result = namespace["run"](request["inputs"])
assert isinstance(result, dict)
response = {"schema": "jdsl.external_a5_result.v1", "source_sha256": request["source_sha256"],
 "adapter_revision": "fake-revision", "proof_digest": "fake-proof",
 "launcher_argv_sha256": request["boundary"]["launcher_argv_sha256"],
 "filesystem_isolation": True, "process_isolation": True, **result}
stream.write((json.dumps({"kind": "done", "source_sha256": request["source_sha256"],
 "result": response}) + "\\n").encode())
stream.flush()
""",
        )
    )
    artifact = _artifact(
        """def run(inputs):
    observed = tools.call("lookup", {"email": inputs["email"]})
    picked = infer("choose", [{"id": observed["id"]}])
    return {"status": "complete", "state": {"order": picked}}
""",
        tmp_path,
    )
    calls = []

    def lookup(**kwargs):
        calls.append(kwargs)
        return {"id": "observed"}

    class Semantic(LanguageModel):
        def __init__(self):
            super().__init__(telemetry=InferenceTelemetry())
            self.calls = 0

        def _infer(self, *args, **kwargs):
            self.calls += 1
            return "observed"

    model = Semantic()
    result = execute_external(
        artifact,
        bindings={"lookup": lookup},
        inputs={"email": "case@example"},
        small_model=model,
        small_model_id="fake",
        launcher=launcher,
        time_limit_seconds=5,
    )
    assert result.status == "success", result.reason
    assert result.final_state["order"]["id"] == "observed"
    assert calls == [{"email": "case@example"}]
    assert model.calls == 1
    assert launcher.kwargs[0]["time_limit_seconds"] == 5
    assert launcher.kwargs[0]["memory_limit_mb"] == 256


def test_load_launcher_exposes_immutable_revision_interface(tmp_path):
    (tmp_path / "repository").mkdir()
    path = _launcher(tmp_path, "")
    launcher = load_launcher(path, repository=tmp_path / "repository")
    assert launcher.adapter_revision == "fake-revision"
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    path = _launcher(legacy, "").read_text().replace("adapter_revision = 'fake-revision'", "revision = 'old'")
    path_obj = legacy / "legacy_launcher.py"
    path_obj.write_text(path)
    with pytest.raises(ValueError, match="adapter_revision"):
        load_launcher(path_obj, repository=tmp_path / "repository")


def test_bounded_reply_survives_short_nonblocking_sends():
    class ShortWriter:
        def __init__(self):
            self.received = bytearray()

        def send(self, data):
            self.received.extend(data[:7])
            return min(7, len(data))

    writer = ShortWriter()
    pending = _encode_reply("call", {"result": "complete"})
    assert _send(writer, pending) == 0
    assert pending
    while pending:
        _send(writer, pending)
        assert len(writer.received) < 500
    assert json.loads(writer.received) == {"kind": "reply", "call_id": "call", "reply": {"result": "complete"}}


def test_duplicate_call_id_is_a_protocol_failure_not_success(tmp_path):
    launcher = _Launcher(
        _launcher(
            tmp_path,
            """request = json.load(sys.stdin)
connection = socket.socket(fileno=request["broker_fd"])
message = {"kind": "call", "call_id": "same", "name": "missing", "arguments": {}}
connection.sendall(((json.dumps(message) + "\\n") * 2).encode())
connection.recv(65536)
response = {"schema": "jdsl.external_a5_result.v1", "source_sha256": request["source_sha256"],
 "adapter_revision": "fake-revision", "proof_digest": "fake-proof",
 "launcher_argv_sha256": request["boundary"]["launcher_argv_sha256"],
 "filesystem_isolation": True, "process_isolation": True, "status": "complete", "state": {}}
connection.sendall((json.dumps({"kind": "done", "source_sha256": request["source_sha256"],
 "result": response}) + "\\n").encode())
""",
        )
    )
    result = execute_external(
        _artifact("def run(inputs):\n    return {}\n", tmp_path),
        bindings={},
        inputs={},
        small_model=LanguageModel(),
        launcher=launcher,
        time_limit_seconds=2,
    )
    assert result.status == "failure" and "duplicate" in result.reason


@pytest.mark.parametrize("call_id", [None, "", " ", 7])
def test_invalid_call_id_is_a_protocol_failure(tmp_path, call_id):
    launcher = _Launcher(
        _launcher(
            tmp_path,
            f"""request = json.load(sys.stdin)
connection = socket.socket(fileno=request["broker_fd"])
connection.sendall((json.dumps({{"kind": "call", "call_id": {call_id!r},
 "name": "missing", "arguments": {{}}}}) + "\\n").encode())
connection.recv(65536)
""",
        )
    )
    result = execute_external(
        _artifact("def run(inputs):\n    return {}\n", tmp_path),
        bindings={},
        inputs={},
        small_model=LanguageModel(),
        launcher=launcher,
        time_limit_seconds=1,
    )
    assert result.status == "failure" and "call_id" in result.reason


def test_invalid_framing_is_rejected(tmp_path):
    launcher = _Launcher(
        _launcher(
            tmp_path,
            """request = json.load(sys.stdin)
connection = socket.socket(fileno=request["broker_fd"])
connection.sendall(b'[]\\n{"kind": "done"}\\n')
""",
        )
    )
    result = execute_external(
        _artifact("def run(inputs):\n    return {}\n", tmp_path),
        bindings={},
        inputs={},
        small_model=LanguageModel(),
        launcher=launcher,
        time_limit_seconds=1,
    )
    assert result.status == "failure" and "must be an object" in result.reason


def test_timeout_kills_entire_child_process_group(tmp_path):
    pid_file = tmp_path / "pids"
    launcher = _Launcher(
        _launcher(
            tmp_path,
            f"""import subprocess, time
request = json.load(sys.stdin)
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open({str(pid_file)!r}, "w") as stream:
    stream.write(f"{{os.getpid()}} {{grandchild.pid}}")
time.sleep(60)
""",
        )
    )
    result = execute_external(
        _artifact("def run(inputs):\n    return {}\n", tmp_path),
        bindings={},
        inputs={},
        small_model=LanguageModel(),
        launcher=launcher,
        time_limit_seconds=0.4,
    )
    pids = [int(value) for value in pid_file.read_text().split()]
    for pid in pids:
        for _ in range(30):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    assert result.status == "failure" and "timeout" in result.reason


def test_fatal_model_error_cannot_become_generated_completion(tmp_path):
    launcher = _Launcher(
        _launcher(
            tmp_path,
            """request = json.load(sys.stdin)
connection = socket.socket(fileno=request["broker_fd"])
connection.sendall((json.dumps({"kind": "infer", "call_id": "fatal", "request": "choose",
 "candidates": [{"id": "x"}]}) + "\\n").encode())
connection.recv(65536)
# A malicious/faulty worker could assert success; host process/accounting fault
# occurred and cannot become a GeneratedResult.success.
response = {"schema": "jdsl.external_a5_result.v1", "source_sha256": request["source_sha256"],
 "adapter_revision": "fake-revision", "proof_digest": "fake-proof",
 "launcher_argv_sha256": request["boundary"]["launcher_argv_sha256"],
 "filesystem_isolation": True, "process_isolation": True, "status": "complete", "state": {}}
connection.sendall((json.dumps({"kind": "done", "source_sha256": request["source_sha256"],
 "result": response}) + "\\n").encode())
""",
        )
    )
    artifact = _artifact("def run(inputs):\n    return infer('x', [])\n", tmp_path)

    class Failed:
        telemetry = InferenceTelemetry()

        def generate(self, **_):
            raise RuntimeError("durable accounting failed")

    result = execute_external(
        artifact,
        bindings={},
        inputs={},
        small_model=Failed(),
        small_model_id="fake",
        launcher=launcher,
        time_limit_seconds=2,
    )
    assert result.status == "failure"
    assert "durable accounting failed" in result.reason


def test_reviewed_argv_is_exactly_enforced(tmp_path):
    launcher = _Launcher(_launcher(tmp_path, ""))
    artifact = _artifact("def run(inputs):\n    return {}\n", tmp_path)
    artifact = replace(
        artifact,
        external_execution={**artifact.external_execution, "reviewed_launch_argv": ["different-sandbox", "--args"]},
    )
    result = execute_external(artifact, bindings={}, inputs={}, small_model=LanguageModel(), launcher=launcher)
    assert result.status == "failure" and "reviewed concrete argv" in result.reason


def test_missing_external_boundary_never_executes_generated_code(tmp_path):
    launcher = _Launcher(_launcher(tmp_path, "raise AssertionError('must not launch')\n"))
    artifact = _artifact("raise AssertionError('must not execute')\n", tmp_path)
    artifact = replace(artifact, external_execution=None)
    result = execute_external(artifact, bindings={}, inputs={}, small_model=LanguageModel(), launcher=launcher)
    assert result.status == "failure" and "external execution identity" in result.reason
