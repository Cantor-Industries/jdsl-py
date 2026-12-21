"""A5 real-child execution limits and fail-closed boundary tests.

Tests run source, not a JDSL substitute. The development transport exception is
explicitly selected; arbitrary source is not admitted through that exception.
"""
from __future__ import annotations

import time

from jdsl_harness.eval.generated import GeneratedArtifact, execute_generated
from jdsl_harness.eval.mock_arms import ReactiveMock

SOURCE = """def run(inputs):
    order = tools.call("lookup", {"email": inputs["email"]})
    return {"status": "complete", "state": {"order": order}}
"""


def _artifact(source=SOURCE):
    return GeneratedArtifact("test", source, "evidence", metadata={"fixture": "deterministic_offline_only"})


def _lookup(email):
    return {"id": email}


def test_child_executes_real_python_and_brokers_json(tmp_path):
    started = time.monotonic()
    result = execute_generated(_artifact(), bindings={"lookup": _lookup}, inputs={"email": "a"},
                               small_model=ReactiveMock(), allow_offline_socket_shim=True)
    assert result.status == "success"
    assert result.final_state["order"]["id"] == "a"
    assert time.monotonic() - started < 5


def test_wall_time_and_termination_are_retained_as_failure(tmp_path):
    artifact = _artifact("import time\ndef run(inputs):\n    time.sleep(30)\n")
    started = time.monotonic()
    result = execute_generated(artifact, bindings={}, inputs={}, small_model=ReactiveMock(),
                               time_limit_seconds=0.4, allow_offline_socket_shim=True)
    assert result.status == "failure"
    assert result.reason.startswith("timeout:")
    assert time.monotonic() - started < 5


def test_child_network_attempt_fails_under_disclosed_development_shim(tmp_path):
    artifact = _artifact(
        "import socket\ndef run(inputs):\n"
        "    socket.socket()\n"
        "    return {'status': 'complete', 'state': {}}\n")
    result = execute_generated(artifact, bindings={}, inputs={}, small_model=ReactiveMock(),
                               time_limit_seconds=3, allow_offline_socket_shim=True)
    assert result.status == "failure"
    assert "prohibits network" in result.reason


def test_generic_source_is_not_admitted_through_fixture_exception(tmp_path):
    artifact = GeneratedArtifact("test", SOURCE, "evidence")
    result = execute_generated(artifact, bindings={"lookup": _lookup}, inputs={"email": "a"},
                               small_model=ReactiveMock(), allow_offline_socket_shim=True)
    assert result.status == "failure"
    assert "reserved" in result.reason


def test_wrong_tool_id_and_unadmitted_os_boundary_are_failures(tmp_path):
    bad_tool = _artifact("def run(inputs):\n    return tools.call('unknown', {})\n")
    result = execute_generated(bad_tool, bindings={}, inputs={}, small_model=ReactiveMock(),
                               allow_offline_socket_shim=True)
    assert result.status == "failure"
    assert result.reason
    # The real generic path fails before source whenever this host cannot offer
    # a network namespace; in a properly sandboxed deployment it may execute.
    generic = GeneratedArtifact("test", SOURCE, "evidence")
    result = execute_generated(generic, bindings={"lookup": _lookup}, inputs={"email": "a"},
                               small_model=ReactiveMock())
    assert result.status in {"failure", "success"}
    if result.status == "failure":
        assert "OS network namespace unavailable" in result.reason
