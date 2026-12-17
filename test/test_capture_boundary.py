"""B09 P40/P41: the local ingest boundary.

The ingest server is loopback-only and token-protected, but a host must not be
able to confuse DNS rebinding with an allowed Host, and a dropped event must not
leave a capture claiming complete fidelity. These tests pin the hostile input
boundary, cross-capture isolation, and the dropped-event ledger.
"""
from __future__ import annotations

import http.client
import json
import urllib.request
from urllib.error import HTTPError

from jdsl.trace.events import EventKind, TraceEvent
from jdsl_harness.capture import CaptureCoordinator
from jdsl_harness.server import IngestServer
from jdsl_harness.store import HarnessStore


def _post(url: str, body: dict, *, headers: dict[str, str] | None = None) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read())
    except HTTPError as error:
        return json.loads(error.read())


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return json.loads(resp.read())


def test_hostile_host_header_is_rejected(tmp_path):
    """DNS rebinding sends a loopback connection with an attacker Host name."""
    store = HarnessStore(tmp_path / "h")
    session = CaptureCoordinator(store).start_session()
    auth = {"X-JDSL-Capture-Token": session.token}
    event = TraceEvent.new(EventKind.USER_MESSAGE, session.capture_id, "ep",
                           payload={"text": "hi"})
    with IngestServer(store, port=0) as server:
        evil = _post(server.url + "/ingest", event.to_dict(),
                     headers={**auth, "Host": "evil.example"})
        wrong_port = _post(server.url + "/ingest", event.to_dict(),
                           headers={**auth, "Host": f"localhost:{server.port + 1}"})
        # a normal loopback Host still works
        ok = _post(server.url + "/ingest", event.to_dict(), headers=auth)
    assert evil["ok"] is False and "host" in evil["error"]
    assert wrong_port["ok"] is False and "host" in wrong_port["error"]
    assert ok["ok"] is True


def test_http_1_1_request_without_host_is_rejected(tmp_path):
    store = HarnessStore(tmp_path / "h")
    session = CaptureCoordinator(store).start_session()
    with IngestServer(store, port=0) as server:
        conn = http.client.HTTPConnection(server.host, server.port, timeout=5)
        body = json.dumps({
            "kind": EventKind.USER_MESSAGE, "capture_id": session.capture_id,
            "episode_id": "ep", "payload": {"text": "hi"}})
        # http.client adds Host automatically, so speak raw HTTP/1.1 instead.
        conn.putrequest("POST", "/ingest", skip_host=True)
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Content-Length", str(len(body)))
        conn.putheader("X-JDSL-Capture-Token", session.token)
        conn.endheaders(body.encode())
        response = conn.getresponse()
        payload = json.loads(response.read())
        conn.close()
    assert payload["ok"] is False
    assert "host" in payload["error"]


def test_a_capture_token_cannot_write_to_another_capture(tmp_path):
    store = HarnessStore(tmp_path / "h")
    coord = CaptureCoordinator(store)
    a = coord.start_session()
    b = coord.start_session()
    b_event = TraceEvent.new(EventKind.USER_MESSAGE, b.capture_id, "ep_b",
                             payload={"text": "belongs to b"})
    with IngestServer(store, port=0) as server:
        # A's token against B's capture id (both query and body paths)
        query_attempt = _post(
            server.url + f"/hook/claude?cap={b.capture_id}",
            {"hook_event_name": "SessionStart", "session_id": "ep_x"},
            headers={"X-JDSL-Capture-Token": a.token})
        body_attempt = _post(
            server.url + "/ingest", b_event.to_dict(),
            headers={"X-JDSL-Capture-Token": a.token})
    assert query_attempt["ok"] is False
    assert body_attempt["ok"] is False
    assert all(e.episode_id != "ep_b" for e in store.capture_events(b.capture_id))
    assert all(e.episode_id != "ep_x" for e in store.capture_events(b.capture_id))
    assert all(e.episode_id != "ep_b" for e in store.capture_events(a.capture_id))


def test_dropped_events_are_recorded_and_fidelity_is_unknown(tmp_path):
    """A rejected host event is a loss of observation, not proof of no action."""
    store = HarnessStore(tmp_path / "h")
    session = CaptureCoordinator(store).start_session()
    auth = {"X-JDSL-Capture-Token": session.token}
    with IngestServer(store, port=0, rate_limit=1, rate_window_seconds=60) as server:
        good = _post(server.url + f"/hook/claude?cap={session.capture_id}",
                     {"hook_event_name": "SessionStart", "session_id": "ep"},
                     headers=auth)
        # second call is rate limited -> dropped
        limited = _post(server.url + f"/hook/claude?cap={session.capture_id}",
                        {"hook_event_name": "SessionStart", "session_id": "ep"},
                        headers=auth)
        # wrong token -> dropped
        bad = _post(server.url + f"/hook/claude?cap={session.capture_id}",
                    {"hook_event_name": "SessionStart", "session_id": "ep"},
                    headers={"X-JDSL-Capture-Token": "wrong"})
        summary = _get(server.url + f"/capture/{session.capture_id}/summary")
    assert good["ok"] is True
    assert limited["ok"] is False and bad["ok"] is False
    assert summary["dropped_events"] >= 2
    assert summary["fidelity"] == "unknown"
    # the ledger never claims a dropped event's contents as observed evidence
    assert all(e.kind != "host.dropped" for e in store.capture_events(session.capture_id))


def test_ingest_reply_stays_fail_open_on_internal_error(tmp_path):
    """A bad event never turns into a 500/connection failure for the host hook."""
    store = HarnessStore(tmp_path / "h")
    session = CaptureCoordinator(store).start_session()
    auth = {"X-JDSL-Capture-Token": session.token}
    with IngestServer(store, port=0) as server:
        resp = _post(server.url + "/ingest", {"kind": None}, headers=auth)
    assert resp["ok"] is False
