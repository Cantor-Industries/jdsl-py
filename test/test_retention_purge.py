"""B09 T1: retention and purge.

Real customer capture is forbidden until the redaction controls are paired with a
retention/purge policy. Redaction is opt-in and mitigates exposure; it does not
answer "how long is this kept" or "can it be removed on request". This module
pins the deletion contract.

The spool is append-only and each event's hash covers the one before it, so
per-event deletion would break every chain that follows. Purge therefore works at
*capture* granularity, which is also the unit a retention window or a data-use
agreement is about. What survives a purge is a tombstone -- id, time, reason,
size -- so "was this deleted, and when" is answerable without keeping content.
"""
from __future__ import annotations

import json

import pytest

from jdsl.trace.events import EventKind, TraceEvent
from jdsl_harness.capture import CaptureCoordinator
from jdsl_harness.store import HarnessStore


def _capture(store: HarnessStore, *, note: str = "", episodes: int = 2) -> str:
    session = CaptureCoordinator(store).start_session(note=note)
    sink = store.sink(session.capture_id)
    for index in range(episodes):
        for kind in (EventKind.USER_MESSAGE, EventKind.TOOL_CALL_COMPLETED,
                     EventKind.ENVIRONMENT_VERDICT):
            payload = {"text": f"episode {index}"} if kind == EventKind.USER_MESSAGE else {}
            if kind == EventKind.ENVIRONMENT_VERDICT:
                payload = {"verdict": "success"}
            sink.emit(TraceEvent.new(kind, session.capture_id, f"ep{index}",
                                     payload=payload))
    store.finish_capture(session.capture_id)
    return session.capture_id


# -- the basic contract ----------------------------------------------------

def test_purge_removes_the_spool_and_index_rows(tmp_path):
    store = HarnessStore(tmp_path / "h")
    capture_id = _capture(store)
    spool = store.spool_path(capture_id)
    assert spool.exists()
    assert store.capture_events(capture_id)

    report = store.purge_capture(capture_id)

    assert report["status"] == "purged"
    # 6 emitted here plus the `capture.started` event the session opens with
    assert report["events_indexed"] == 7
    assert report["spool_bytes"] > 0
    assert not spool.exists()
    assert store.capture_events(capture_id) == []
    assert store.capture_episodes(capture_id) == []
    # the capture is gone from listings, not merely emptied
    assert capture_id not in {c["capture_id"] for c in store.list_captures()}


def test_a_purged_capture_leaves_a_tombstone_without_content(tmp_path):
    store = HarnessStore(tmp_path / "h")
    capture_id = _capture(store, note="customer alice@example.com")
    store.purge_capture(capture_id, reason="dsar")

    log = store.purge_log()
    assert len(log) == 1
    entry = log[0]
    assert entry["capture_id"] == capture_id
    assert entry["reason"] == "dsar"
    assert entry["events_indexed"] == 7
    # the tombstone records that something was deleted, not what it said
    serialized = json.dumps(entry)
    assert "alice@example.com" not in serialized
    assert "episode 0" not in serialized


def test_purge_is_idempotent(tmp_path):
    store = HarnessStore(tmp_path / "h")
    capture_id = _capture(store)
    first = store.purge_capture(capture_id)
    second = store.purge_capture(capture_id)
    assert first["status"] == "purged"
    assert second["status"] == "already_purged"
    assert second["blobs_removed"] == 0
    # an idempotent second purge must not fabricate a second tombstone
    assert len(store.purge_log()) == 1


def test_purging_one_capture_does_not_touch_another(tmp_path):
    store = HarnessStore(tmp_path / "h")
    keep = _capture(store, note="keep me")
    drop = _capture(store, note="drop me")
    assert store.capture_events(keep) and store.capture_events(drop)

    store.purge_capture(drop)

    assert not store.spool_path(drop).exists()
    assert store.capture_events(keep)
    assert keep in {c["capture_id"] for c in store.list_captures()}


# -- retention windows -----------------------------------------------------

def test_retention_purges_only_captures_older_than_the_window(tmp_path):
    store = HarnessStore(tmp_path / "h")
    old = _capture(store)
    fresh = _capture(store)
    # age the first capture by rewriting its created_at, not by sleeping
    store._conn().execute(
        "UPDATE captures SET created_at='2020-01-01T00:00:00.000Z' WHERE capture_id=?",
        (old,))
    store._conn().commit()

    reports = store.purge_expired(older_than_days=30)

    assert [r["capture_id"] for r in reports] == [old]
    assert not store.spool_path(old).exists()
    assert store.spool_path(fresh).exists()


def test_a_zero_day_window_purges_everything(tmp_path):
    store = HarnessStore(tmp_path / "h")
    ids = {_capture(store) for _ in range(3)}
    reports = store.purge_expired(older_than_days=0)
    assert {r["capture_id"] for r in reports} == ids
    assert store.list_captures() == []


def test_explicit_purge_accepts_a_capture_set(tmp_path):
    store = HarnessStore(tmp_path / "h")
    ids = [_capture(store) for _ in range(3)]
    reports = store.purge_captures([ids[0], ids[2]], reason="agreement")
    assert {r["capture_id"] for r in reports} == {ids[0], ids[2]}
    assert {c["capture_id"] for c in store.list_captures()} == {ids[1]}


# -- blobs: a shared digest survives while anything still uses it ----------

def test_blobs_are_removed_when_the_last_referencing_capture_is_purged(tmp_path):
    store = HarnessStore(tmp_path / "h")
    a = _capture(store)
    b = _capture(store)
    ref = store.blobs.put_text("shared payload")
    # both captures reference the same digest
    for capture_id in (a, b):
        store.sink(capture_id).emit(TraceEvent.new(
            EventKind.TOOL_CALL_COMPLETED, capture_id, "ep0",
            payload={"note": "with a blob"}, blob_refs=[ref]))
    assert store.blobs.has(ref)

    store.purge_capture(a)
    # still referenced by b, so it must survive
    assert store.blobs.has(ref), "a blob still in use was deleted"

    store.purge_capture(b)
    assert not store.blobs.has(ref), "an unreferenced blob was left behind"


def test_purge_reports_blobs_removed(tmp_path):
    store = HarnessStore(tmp_path / "h")
    capture_id = _capture(store)
    ref = store.blobs.put_text("only used here")
    store.sink(capture_id).emit(TraceEvent.new(
        EventKind.TOOL_CALL_COMPLETED, capture_id, "ep0", payload={}, blob_refs=[ref]))
    report = store.purge_capture(capture_id)
    assert report["blobs_removed"] == 1
    assert not store.blobs.has(ref)


def test_orphaned_blobs_can_be_found_without_purging(tmp_path):
    store = HarnessStore(tmp_path / "h")
    _capture(store)
    orphan = store.blobs.put_text("never referenced")
    assert store.blobs.digests()
    assert store.orphaned_blobs() == [orphan]


# -- determinism and safety of the window itself ---------------------------

def test_purge_expired_sorts_its_work(tmp_path):
    """Deterministic order: a report is reproducible, not filesystem-dependent."""
    store = HarnessStore(tmp_path / "h")
    ids = [_capture(store) for _ in range(4)]
    reports = store.purge_expired(older_than_days=0)
    assert [r["capture_id"] for r in reports] == sorted(ids)


def test_an_unparseable_timestamp_is_treated_as_expired(tmp_path):
    """Fail closed: a capture whose age cannot be established is not kept forever."""
    store = HarnessStore(tmp_path / "h")
    capture_id = _capture(store)
    store._conn().execute(
        "UPDATE captures SET created_at='not-a-date' WHERE capture_id=?", (capture_id,))
    store._conn().commit()
    reports = store.purge_expired(older_than_days=30)
    assert [r["capture_id"] for r in reports] == [capture_id]


def test_the_retention_window_rejects_a_nonsense_value(tmp_path):
    store = HarnessStore(tmp_path / "h")
    _capture(store)
    with pytest.raises(ValueError):
        store.purge_expired(older_than_days=-1.0)


# -- and the CLI surface ---------------------------------------------------

def test_cli_purge_is_available_and_reports_the_tombstone(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from jdsl import cli

    store = HarnessStore(tmp_path / "h")
    capture_id = _capture(store)
    monkeypatch.setenv("JDSL_HARNESS_HOME", str(tmp_path / "h"))
    result = CliRunner().invoke(cli.app, ["capture", "purge", capture_id, "--yes"])
    assert result.exit_code == 0, result.output
    assert "purged" in result.output.lower()
    assert not store.spool_path(capture_id).exists()


def test_cli_purge_requires_confirmation_without_yes(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from jdsl import cli

    store = HarnessStore(tmp_path / "h")
    _capture(store)
    monkeypatch.setenv("JDSL_HARNESS_HOME", str(tmp_path / "h"))
    result = CliRunner().invoke(cli.app, ["capture", "purge", "--all"], input="n\n")
    assert result.exit_code != 0
    assert store.list_captures(), "a declined purge deleted data anyway"


# -- deletion means the bytes are gone, not the rows ------------------------

def _disk_contains(root, needle: bytes) -> list[str]:
    """Every file under `root` whose bytes contain `needle`."""
    hits = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if needle in data:
            hits.append(path.name)
    return hits


def test_purge_erases_the_content_from_disk_not_just_from_the_index(tmp_path):
    """Deleting rows is not deleting bytes.

    SQLite keeps freed pages in the database file and recent content in the WAL,
    so a purge that only runs DELETEs leaves the text greppable. This is the test
    that separates "purged" from "hidden".
    """
    root = tmp_path / "h"
    store = HarnessStore(root)
    session = CaptureCoordinator(store).start_session(note="CANARY-NOTE-77")
    sink = store.sink(session.capture_id)
    sink.emit(TraceEvent.new(EventKind.USER_MESSAGE, session.capture_id, "ep0",
                             payload={"text": "CANARY-BODY-77"}))
    ref = store.blobs.put_text("CANARY-BLOB-77")
    sink.emit(TraceEvent.new(EventKind.TOOL_CALL_COMPLETED, session.capture_id, "ep0",
                             payload={"note": "CANARY-BODY-77"}, blob_refs=[ref]))

    # it is really there first, or the assertion below proves nothing
    assert _disk_contains(root, b"CANARY-BODY-77")
    assert _disk_contains(root, b"CANARY-BLOB-77")

    report = store.purge_capture(session.capture_id)
    assert report["status"] == "purged"

    assert _disk_contains(root, b"CANARY-BODY-77") == []
    assert _disk_contains(root, b"CANARY-BLOB-77") == []


def test_a_batch_purge_also_erases_content_from_disk(tmp_path):
    root = tmp_path / "h"
    store = HarnessStore(root)
    ids = []
    for index in range(3):
        session = CaptureCoordinator(store).start_session()
        store.sink(session.capture_id).emit(TraceEvent.new(
            EventKind.USER_MESSAGE, session.capture_id, "ep",
            payload={"text": f"CANARY-BATCH-{index}"}))
        ids.append(session.capture_id)
    assert _disk_contains(root, b"CANARY-BATCH-0")

    reports = store.purge_captures(ids)

    assert all(r["status"] == "purged" for r in reports)
    for index in range(3):
        assert _disk_contains(root, f"CANARY-BATCH-{index}".encode()) == []


def test_compaction_reports_what_it_reclaimed(tmp_path):
    store = HarnessStore(tmp_path / "h")
    capture_id = _capture(store, episodes=8)
    compaction = store.purge_capture(capture_id)["compaction"]
    assert compaction["db_bytes_before"] >= compaction["db_bytes_after"]
    # the WAL is truncated, not left holding the rewrite
    assert compaction["wal_bytes"] == 0
