"""Harness storage.

Boring storage first: SQLite for metadata, JSONL for the append-only event stream,
a content-addressed blob store on the filesystem. The source of truth for raw
execution is the append-only events + blobs; the SQLite tables are a rebuildable
index over them. No vector DB, no server dependency.

Layout under `root/`::

    harness.db SQLite metadata (captures, episodes, event_index, packages)
    captures/<capture_id>.jsonl append-only canonical event spool
    blobs/sha256/<digest> content-addressed blobs

Redaction (P42/P43) is opt-in. `HarnessStore(root, redactor=Redactor(key=...))`
applies the shared `Redactor` to every durable write this class owns: the JSONL
spool, the SQLite index and capture notes, and blob content. Redaction happens
*before* the event hash chain is sealed, so a stored hash still verifies against
what was stored. Keyed pseudonyms keep equal identifiers equal, so exact lineage
survives redaction; a different key per store/tenant prevents cross-capture
correlation. `HarnessStore.with_redaction(root, ...)` enables it and creates a
per-store key (mode 0600) if one is not supplied.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from jdsl.trace.blobs import BlobStore
from jdsl.trace.events import EventKind, TraceEvent
from jdsl.trace.jsonl import JsonlTraceSink, iter_events
from jdsl.trace.redaction import Redactor
from jdsl.trace.replay import Episode, segment_episodes
from jdsl.trace.sink import _Chainer

_SCHEMA = """
CREATE TABLE IF NOT EXISTS captures (
    capture_id   TEXT PRIMARY KEY,
    host         TEXT,
    adapter      TEXT,
    status       TEXT,
    created_at   TEXT,
    finished_at  TEXT,
    note         TEXT,
    token_hash   TEXT,
    dropped_events INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS episodes (
    episode_id   TEXT PRIMARY KEY,
    capture_id   TEXT,
    outcome      TEXT,
    reward       REAL,
    event_count  INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS event_index (
    capture_id   TEXT,
    episode_id   TEXT,
    sequence     INTEGER,
    kind         TEXT,
    event_hash   TEXT
);
CREATE TABLE IF NOT EXISTS packages (
    name         TEXT,
    version      TEXT,
    digest       TEXT,
    status       TEXT,
    created_at   TEXT,
    path         TEXT,
    PRIMARY KEY (name, version)
);
CREATE INDEX IF NOT EXISTS ix_events_capture ON event_index(capture_id);
CREATE INDEX IF NOT EXISTS ix_episodes_capture ON episodes(capture_id);
"""

_REDACTION_KEY_FILE = "redaction.key"


class HarnessStore:
    """Metadata + event spool + blob store for one harness instance."""

    def __init__(self, root: str | Path, *, redactor: Redactor | None = None) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "captures").mkdir(exist_ok=True)
        self.redactor = redactor
        self.blobs = BlobStore(self.root / "blobs", redactor=redactor)
        self._db_path = self.root / "harness.db"
        self._local = threading.local()
        self._chainers: dict[str, _Chainer] = {}
        self._lock = threading.Lock()
        self._init_db()

    @classmethod
    def with_redaction(cls, root: str | Path, *, json_paths: Iterable[str] = (),
                       key: bytes | str | None = None,
                       key_names: Iterable[str] | None = None) -> HarnessStore:
        """A store that redacts before every durable write, with keyed pseudonyms.

        The pseudonym key is loaded from `root/redaction.key`, or created with
        restrictive permissions on first use. It scopes pseudonyms to this store:
        the same value in a different store with a different key is unrelated, so
        captures cannot be correlated across stores, while a value repeated inside
        one store keeps one pseudonym (lineage still works).
        """
        resolved = key if key is not None else _load_or_create_key(Path(root))
        kwargs: dict[str, Any] = {"key": resolved, "json_paths": tuple(json_paths)}
        if key_names is not None:
            kwargs["key_names"] = tuple(key_names)
        return cls(root, redactor=Redactor(**kwargs))

    # -- redaction ------------------------------------------------------------

    @property
    def redaction_enabled(self) -> bool:
        return self.redactor is not None and bool(self.redactor.enabled)

    def redaction_policy(self) -> dict[str, Any]:
        """A serializable description of what was applied, stored with a capture."""
        if not self.redaction_enabled:
            return {"enabled": False}
        assert self.redactor is not None
        return {
            "enabled": True,
            "pseudonymized": self.redactor.pseudonymized,
            "key_names": list(self.redactor.key_names),
            "json_paths": list(self.redactor.json_paths),
            "patterns": [pattern.pattern for pattern in self.redactor.patterns],
            "surfaces": ["jsonl_spool", "sqlite_index", "capture_note", "blobs"],
        }

    def redact_value(self, value: Any) -> Any:
        return value if not self.redaction_enabled else self.redactor.redact(value)  # type: ignore[union-attr]

    def redact_text(self, text: str) -> str:
        return text if not self.redaction_enabled else self.redactor.redact_text(text)  # type: ignore[union-attr]

    def redact_event(self, event: TraceEvent) -> TraceEvent:
        """Return a copy of `event` with its payload and state refs redacted.

        Copying matters: the caller may still hold the raw event (tests assert on
        it, and a fanout sink may serialize it elsewhere), while only the redacted
        copy is chained and written. Redacting here, before `inner.emit`, means the
        stored hash covers the redacted body.
        """
        if not self.redaction_enabled:
            return event
        copy_event = copy.deepcopy(event)
        copy_event.payload = self.redact_value(copy_event.payload)
        for field_name in ("state_before_ref", "state_after_ref"):
            value = getattr(copy_event, field_name)
            if isinstance(value, str):
                setattr(copy_event, field_name, self.redact_text(value))
        return copy_event

    # -- db plumbing ----------------------------------------------------------

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn = conn
        return conn

    def _init_db(self) -> None:
        conn = self._conn()
        conn.executescript(_SCHEMA)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(captures)")}
        if "token_hash" not in columns:
            conn.execute("ALTER TABLE captures ADD COLUMN token_hash TEXT")
        if "dropped_events" not in columns:
            conn.execute("ALTER TABLE captures ADD COLUMN dropped_events INTEGER DEFAULT 0")
        if "redaction_policy" not in columns:
            conn.execute("ALTER TABLE captures ADD COLUMN redaction_policy TEXT")
        conn.commit()

    # -- captures -------------------------------------------------------------

    def spool_path(self, capture_id: str) -> Path:
        return self.root / "captures" / f"{capture_id}.jsonl"

    def start_capture(self, capture_id: str, *, host: str = "jdsl", adapter: str = "runtime",
                      note: str = "", token: str | None = None) -> None:
        from jdsl.trace.events import _now_iso
        conn = self._conn()
        policy = self.redaction_policy()
        conn.execute(
            "INSERT OR REPLACE INTO captures(capture_id, host, adapter, status, created_at, note, "
            "token_hash, redaction_policy) VALUES(?,?,?,?,?,?,?,?)",
            (capture_id, host, adapter, "recording", _now_iso(), self.redact_text(note),
             _token_hash(token) if token else None, json.dumps(policy, sort_keys=True)))
        conn.commit()

    def authorize_capture(self, capture_id: str, token: str | None) -> bool:
        """Return whether a capture exists and its session token matches."""
        if not token:
            return False
        row = self._conn().execute(
            "SELECT token_hash FROM captures WHERE capture_id=?", (capture_id,)).fetchone()
        stored = row["token_hash"] if row else None
        return bool(stored and hmac.compare_digest(stored, _token_hash(token)))

    def record_drop(self, capture_id: str, reason: str = "rejected") -> None:
        """Count an event the ingest boundary rejected.

        A dropped observation is not evidence that nothing happened: it makes
        capture fidelity unknown rather than silently complete.
        """
        from jdsl.trace.events import _now_iso
        conn = self._conn()
        conn.execute(
            "INSERT OR IGNORE INTO captures(capture_id, host, adapter, status, created_at, dropped_events) "
            "VALUES(?,?,?,?,?,0)",
            (capture_id, "jdsl", "runtime", "recording", _now_iso()))
        conn.execute(
            "UPDATE captures SET dropped_events = COALESCE(dropped_events, 0) + 1 "
            "WHERE capture_id=?", (capture_id,))
        conn.commit()

    def finish_capture(self, capture_id: str) -> None:
        from jdsl.trace.events import _now_iso
        conn = self._conn()
        conn.execute("UPDATE captures SET status='finished', finished_at=? WHERE capture_id=?",
                     (_now_iso(), capture_id))
        conn.commit()

    def sink(self, capture_id: str) -> JsonlTraceSink:
        """A trace sink that appends to this capture's spool and indexes each event.
        Reuses one hash-chainer per capture so sequences/hashes stay consistent."""
        with self._lock:
            chain = self._chainers.setdefault(capture_id, _Chainer())
        return _IndexingSink(self, capture_id, JsonlTraceSink(self.spool_path(capture_id), chain=chain))

    def ingest(self, event: TraceEvent) -> TraceEvent:
        """Record a single already-formed event (used by adapters/ingest server)."""
        return self.sink(event.capture_id).emit(event)

    def _index(self, event: TraceEvent) -> None:
        from jdsl.trace.events import _now_iso
        conn = self._conn()
        # ensure a capture row exists even for events that arrived via ingest
        # (adapters/hooks) rather than an explicit start_capture.
        conn.execute(
            "INSERT OR IGNORE INTO captures(capture_id, host, adapter, status, created_at, redaction_policy) "
            "VALUES(?,?,?,?,?,?)",
            (event.capture_id, event.source.host, event.source.adapter, "recording", _now_iso(),
             json.dumps(self.redaction_policy(), sort_keys=True)))
        conn.execute(
            "INSERT INTO event_index(capture_id, episode_id, sequence, kind, event_hash) VALUES(?,?,?,?,?)",
            (event.capture_id, event.episode_id, event.sequence, event.kind, event.event_hash))
        conn.execute(
            "INSERT OR IGNORE INTO episodes(episode_id, capture_id) VALUES(?,?)",
            (event.episode_id, event.capture_id))
        conn.execute("UPDATE episodes SET event_count = event_count + 1 WHERE episode_id=?",
                     (event.episode_id,))
        if event.kind in (EventKind.ENVIRONMENT_REWARD, EventKind.ENVIRONMENT_VERDICT):
            reward = event.payload.get("reward")
            conn.execute("UPDATE episodes SET outcome=?, reward=? WHERE episode_id=?",
                         (self.redact_text(str(event.payload.get("verdict") or event.payload.get("reward"))),
                          float(reward) if isinstance(reward, (int, float)) else None,
                          event.episode_id))
        conn.commit()

    # -- reads ----------------------------------------------------------------

    def dropped_events(self, capture_id: str) -> int:
        row = self._conn().execute(
            "SELECT dropped_events FROM captures WHERE capture_id=?", (capture_id,)).fetchone()
        return int(row["dropped_events"] or 0) if row else 0

    def list_captures(self) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT c.*, (SELECT COUNT(*) FROM episodes e WHERE e.capture_id=c.capture_id) AS episodes "
            "FROM captures c ORDER BY created_at").fetchall()
        return [dict(r) for r in rows]

    def capture_events(self, capture_id: str) -> list[TraceEvent]:
        path = self.spool_path(capture_id)
        return list(iter_events(path)) if path.exists() else []

    def capture_episodes(self, capture_id: str) -> list[Episode]:
        return segment_episodes(self.capture_events(capture_id))

    def iter_capture(self, capture_id: str) -> Iterator[TraceEvent]:
        path = self.spool_path(capture_id)
        if path.exists():
            yield from iter_events(path)

    def record_package(self, name: str, version: str, digest: str, *, status: str = "built",
                       path: str = "") -> None:
        from jdsl.trace.events import _now_iso
        conn = self._conn()
        conn.execute(
            "INSERT OR REPLACE INTO packages(name, version, digest, status, created_at, path) "
            "VALUES(?,?,?,?,?,?)", (name, version, digest, status, _now_iso(), path))
        conn.commit()

    def list_packages(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._conn().execute(
            "SELECT * FROM packages ORDER BY created_at").fetchall()]


class _IndexingSink:
    """Wraps the JSONL sink to also index each event in SQLite."""

    def __init__(self, store: HarnessStore, capture_id: str, inner: JsonlTraceSink) -> None:
        self.store = store
        self.capture_id = capture_id
        self.inner = inner

    def emit(self, event: TraceEvent) -> TraceEvent:
        # Redact first: the stored hash must cover exactly what is stored.
        event = self.store.redact_event(event)
        event = self.inner.emit(event)
        self.store._index(event)
        return event


def _load_or_create_key(root: Path) -> bytes:
    """Read a store's pseudonym key, or create a fresh random one (mode 0600)."""
    root.mkdir(parents=True, exist_ok=True)
    path = root / _REDACTION_KEY_FILE
    if path.exists():
        return bytes.fromhex(path.read_text(encoding="utf-8").strip())
    key = secrets.token_bytes(32)
    # Create with restrictive permissions from the start; never chmod after write.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, key.hex().encode("utf-8"))
    finally:
        os.close(fd)
    return key


__all__ = ["HarnessStore"]


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
