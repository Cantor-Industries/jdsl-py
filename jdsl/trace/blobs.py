"""Content-addressed blob storage.

Large content — database snapshots, big tool outputs, transcripts, source files —
should not sit inside the JSONL stream. Store it once under its sha256 digest and
reference the digest from events. Identical content dedupes to one blob.

A blob written through a store with a redactor (P43) is redacted *before* its
digest is computed, so the address describes the redacted bytes and two writes of
the same secret dedupe to one redacted blob rather than leaking a second copy.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from jdsl.trace.redaction import Redactor


class BlobStore:
    """Filesystem content-addressed store: `blobs/sha256/<digest>`."""

    def __init__(self, root: str | Path, *, redactor: Redactor | None = None) -> None:
        self.root = Path(root)
        self.redactor = redactor
        self._dir = self.root / "sha256"
        self._dir.mkdir(parents=True, exist_ok=True)

    @property
    def redaction_enabled(self) -> bool:
        return self.redactor is not None and bool(self.redactor.enabled)

    def put(self, data: bytes) -> str:
        """Store bytes, returning the `sha256:<digest>` ref. Idempotent."""
        if self.redaction_enabled:
            data = self._redact_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        path = self._dir / digest
        if not path.exists():
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        return f"sha256:{digest}"

    def put_json(self, value: Any) -> str:
        """Store a JSON-serializable value deterministically and return its ref."""
        if self.redaction_enabled:
            value = self.redactor.redact(value)  # type: ignore[union-attr]
        blob = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
        return self.put(blob.encode("utf-8"))

    def put_text(self, text: str) -> str:
        if self.redaction_enabled:
            text = self.redactor.redact_text(text)  # type: ignore[union-attr]
        return self.put(text.encode("utf-8"))

    def get(self, ref: str) -> bytes:
        return self._path(ref).read_bytes()

    def get_json(self, ref: str) -> Any:
        return json.loads(self.get(ref).decode("utf-8"))

    def has(self, ref: str) -> bool:
        return self._path(ref).exists()

    def remove(self, ref: str) -> bool:
        """Delete one blob. Returns whether a file was actually removed.

        Only the content-addressed file is deleted here; deciding that a blob is
        unreferenced is the caller's job (see `HarnessStore.purge_capture`).
        """
        path = self._path(ref)
        if not path.exists():
            return False
        path.unlink()
        return True

    def digests(self) -> list[str]:
        """Every stored digest as a `sha256:<hex>` ref, in sorted order."""
        if not self._dir.exists():
            return []
        return [f"sha256:{p.name}" for p in sorted(self._dir.iterdir()) if p.is_file()]

    def _redact_bytes(self, data: bytes) -> bytes:
        """Redact a byte blob without corrupting it.

        JSON blobs are redacted structurally; UTF-8 text is scanned as text; any
        other encoding is left intact (it cannot be scanned safely, so it is the
        caller's job not to store it through a redacting store).
        """
        assert self.redactor is not None
        try:
            return json.dumps(self.redactor.redact(json.loads(data)), sort_keys=True,
                              separators=(",", ":"), default=str).encode("utf-8")
        except (ValueError, TypeError, UnicodeDecodeError):
            pass
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return data
        return self.redactor.redact_text(text).encode("utf-8")

    def _path(self, ref: str) -> Path:
        digest = ref.split(":", 1)[1] if ref.startswith("sha256:") else ref
        return self._dir / digest


__all__ = ["BlobStore"]
