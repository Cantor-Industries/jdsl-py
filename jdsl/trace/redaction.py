"""Redaction of sensitive values before durable persistence.

The harness may see secrets, customer data, and identifiers. Redaction happens
*before* events are written or shown to a compiler model: redact before durable
persistence when possible, and never upload secrets to a compiler model merely
because the trace contains them.

The default `Redactor` covers common secret patterns and configurable JSON paths.
It is deliberately conservative and deterministic — the same input always redacts
to the same placeholder, so redacted traces still support exact dataflow mining on
non-secret values.

Keyed pseudonyms (P43). A plain placeholder erases equality: every redacted email
becomes the same string, so two different customers are indistinguishable and
lineage over redacted identifiers breaks. When a `key` is supplied, each matched
value is replaced by a deterministic *keyed* pseudonym instead:

    «redacted:9f2c1e4a7b8d0c31»

The pseudonym is an HMAC-SHA256 over the value, truncated to 64 bits. The same
value in the same store/tenant maps to the same pseudonym (so exact lineage still
works), while a different key maps it to an unrelated one (so captures from
different tenants cannot be correlated). The key is never derived from the value,
so a low-entropy value such as an email address cannot be recovered by hashing a
candidate list without the key.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

# common secret-ish token shapes; conservative, matches whole values
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9]{16,}"),            # OpenAI-style keys
    re.compile(r"sk-ant-[A-Za-z0-9\-_]{16,}"),      # Anthropic keys
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),      # GitHub tokens
    re.compile(r"AKIA[0-9A-Z]{16}"),                # AWS access key id
    re.compile(r"AIza[0-9A-Za-z\-_]{20,}"),         # Google API key
    re.compile(r"xox[baprs]-[A-Za-z0-9\-]{10,}"),   # Slack tokens
    re.compile(r"eyJ[A-Za-z0-9\-_]{10,}\.[A-Za-z0-9\-_]{10,}\.[A-Za-z0-9\-_]{10,}"),  # JWT
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    # P42: identifiers that must not reach a log, prompt or package by default.
    re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"),  # email address
    re.compile(r"\b\d{13,19}\b"),                   # card-like long digit run
)

_REDACTED = "«redacted»"
_PSEUDONYM_PREFIX = "«redacted:"
_PSEUDONYM_SUFFIX = "»"
_PSEUDONYM_BYTES = 8  # 64 bits of the HMAC: enough to avoid collisions, short enough to read


@dataclass
class Redactor:
    """Redacts secrets from arbitrary JSON-ish structures.

    - `patterns`: regexes whose matches inside strings are replaced.
    - `key_names`: object keys whose *values* are fully redacted (case-insensitive
      substring match), e.g. "password", "api_key", "token", "secret".
    - `json_paths`: dotted paths (e.g. "customer.email") to redact wherever they
      occur at any depth.
    - `key`: when set, matched values become keyed pseudonyms instead of a single
      placeholder. Use one key per capture/tenant; persist it with the store so
      read-back values stay consistent.
    """

    patterns: tuple[re.Pattern[str], ...] = _SECRET_PATTERNS
    key_names: tuple[str, ...] = ("password", "secret", "api_key", "apikey", "token", "authorization")
    json_paths: tuple[str, ...] = ()
    placeholder: str = _REDACTED
    enabled: bool = True
    key: bytes | str | None = None

    @property
    def pseudonymized(self) -> bool:
        return self.key is not None

    def redact(self, value: Any, _path: str = "") -> Any:
        if not self.enabled:
            return value
        if isinstance(value, dict):
            out: dict[str, Any] = {}
            for k, v in value.items():
                child_path = f"{_path}.{k}" if _path else str(k)
                if self._key_is_secret(k) or self._path_is_secret(child_path):
                    out[k] = self._replacement(_identity(v))
                else:
                    out[k] = self.redact(v, child_path)
            return out
        if isinstance(value, (list, tuple)):
            return [self.redact(v, _path) for v in value]
        if isinstance(value, str):
            return self._redact_string(value)
        return value

    def redact_text(self, text: str) -> str:
        """Redact a bare string that is not part of a JSON path (a log line, a
        prompt, a capture note)."""
        if not self.enabled:
            return text
        return self._redact_string(text)

    def _key_is_secret(self, key: Any) -> bool:
        k = str(key).lower()
        return any(name in k for name in self.key_names)

    def _path_is_secret(self, path: str) -> bool:
        return any(path == p or path.endswith("." + p) for p in self.json_paths)

    def _redact_string(self, s: str) -> str:
        for pat in self.patterns:
            s = pat.sub(lambda match: self._replacement(match.group(0)), s)
        return s

    def _replacement(self, identity: str) -> str:
        if self.key is None:
            return self.placeholder
        key = self.key.encode("utf-8") if isinstance(self.key, str) else self.key
        digest = hmac.new(key, identity.encode("utf-8"), hashlib.sha256).digest()
        return f"{_PSEUDONYM_PREFIX}{digest[:_PSEUDONYM_BYTES].hex()}{_PSEUDONYM_SUFFIX}"


def _identity(value: Any) -> str:
    """A stable string identity for a matched value.

    Strings keep their exact text. Other scalars are JSON-encoded so `1` and
    `true` do not collide; containers are canonicalized so the same structure
    yields the same pseudonym.
    """
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        return repr(value)


def with_paths(paths: Iterable[str], **kwargs: Any) -> Redactor:
    """Convenience: a default redactor plus extra JSON paths to strip."""
    return Redactor(json_paths=tuple(paths), **kwargs)


__all__ = ["Redactor", "with_paths"]
