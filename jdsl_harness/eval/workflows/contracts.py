"""Versioned, bounded public workflow tools and a fail-closed development host.

The fixtures in this package are public engineering inputs, not the 30/60 corpus.
Tools expose only ordinary observations and envelopes.  They never expose a
private answer label, a compiler decision, or a privileged evaluator interface.
"""

from __future__ import annotations

import copy
import functools
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

SCHEMA_VERSION = "jdsl.workflow_tools.v1"
ENVELOPE_SCHEMA = "jdsl.workflow_result.v1"
TERMINAL_SCHEMA = "jdsl.workflow_terminal.v1"
TERMINALS = frozenset({"complete", "with_exceptions", "abstained", "unverifiable"})
ERRORS = frozenset(
    {
        "retryable",
        "stale_version",
        "not_found",
        "invalid_argument",
        "ambiguous",
        "not_converged",
        "precondition_failed",
        "not_authorized",
        "infrastructure_failure",
    }
)


def schema(example: Any, *, limit: int = 32) -> dict[str, Any]:
    """Make a closed, bounded JSON Schema from representative typed data.

    The representative value describes the *shape*, not literal expected values.
    Arrays are bounded rather than requiring the example's length. Monetary and
    scientific values are decimal strings, never binary floating point numbers.
    """
    if isinstance(example, dict):
        if example.get("type") in {"object", "array", "string", "integer", "boolean"} or "oneOf" in example:
            return copy.deepcopy(example)
        if not example:
            return {"type": ["object", "array", "string", "integer", "boolean", "null"]}
        return {
            "type": "object",
            "additionalProperties": False,
            "properties": {str(key): schema(value, limit=limit) for key, value in example.items()},
            "required": list(example),
        }
    if example == "any:":
        return {}
    if isinstance(example, (list, tuple)):
        item = example[0] if example else {}
        return {"type": "array", "items": schema(item, limit=limit), "minItems": 0, "maxItems": limit}
    if example is None:
        return {"type": ["null", "string"], "maxLength": 512}
    if example == "string":
        return {"type": "string", "maxLength": 4096}
    if isinstance(example, bool):
        return {"type": "boolean"}
    if isinstance(example, int):
        return {"type": "integer", "minimum": 0, "maximum": 1_000_000}
    if example == Decimal:
        return {"type": "string", "pattern": r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$", "maxLength": 80}
    if isinstance(example, str) and example.startswith("any:"):
        return {}
    if isinstance(example, str) and example.startswith("enum:"):
        return {"type": "string", "enum": example[5:].split("|")}
    return {"type": "string", "maxLength": 4096}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    revision: str
    request: dict[str, Any]
    response: dict[str, Any]
    effect: bool = False
    idempotent: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", self.name) or self.revision != SCHEMA_VERSION:
            raise ValueError("invalid or unversioned workflow tool contract")

    def to_dict(self) -> dict[str, Any]:
        response = {
            "schema": "string",
            "operation_id": "string",
            "status": "enum:ok|error|uncertain",
            "error": None,
            "result": self.response,
            "effect": "enum:none|pending|committed|unknown",
            "effect_key": None,
        }
        return {
            "schema": SCHEMA_VERSION,
            "name": self.name,
            "classification": "effect" if self.effect else "read",
            "idempotent": self.idempotent,
            "description": self.description or self.name,
            "request_schema": self.request,
            "response_schema": {
                "oneOf": [
                    schema(response),
                    schema(
                        {
                            **response,
                            "result": None,
                            "error": {
                                "category": "enum:" + "|".join(sorted(ERRORS)),
                                "message": "string",
                                "retryable": True,
                            },
                        }
                    ),
                ],
                "$defs": {},
            },
        }


def spec(
    name: str,
    request: dict[str, Any],
    response: dict[str, Any] | type[Decimal] | list[Any] | None,
    *,
    effect: bool = False,
    idempotent: bool = True,
    description: str = "",
) -> ToolSpec:
    response_schema = {} if response is None else response
    if not (
        isinstance(response_schema, dict)
        and response_schema.get("type") == "object"
        and "properties" in response_schema
        and "additionalProperties" in response_schema
    ):
        response_schema = schema(response_schema)
    return ToolSpec(name, SCHEMA_VERSION, schema(request), response_schema, effect, idempotent, description)


def decimal(value: Any) -> Decimal:
    try:
        parsed = Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"invalid bounded decimal: {value!r}") from error
    if not parsed.is_finite() or len(str(parsed)) > 90:
        raise ValueError(f"non-finite or oversized decimal: {value!r}")
    return parsed


def decstr(value: Decimal | int | str) -> str:
    if value.__class__.__name__ == "Fraction":
        from decimal import localcontext

        with localcontext() as context:
            context.prec = 60
            if value.denominator == 1:
                return str(value.numerator)
            return f"{value.numerator}/{value.denominator}"
    return format(value, "f")


def digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


class ToolError(ValueError):
    def __init__(
        self, category: str, message: str, *, retryable: bool = False, effect: str = "none", status: str = "error"
    ) -> None:
        super().__init__(message)
        if category not in ERRORS or effect not in {"none", "pending", "committed", "unknown"}:
            raise ValueError("invalid workflow error classification")
        self.category, self.retryable, self.effect, self.status = category, retryable, effect, status


class ContractHost:
    """Common host machinery; domain fixtures supply state and tool implementations."""

    case_id = ""
    contract_revision = SCHEMA_VERSION

    def __init__(self) -> None:
        self.handles: dict[str, Any] = {}
        self.events: dict[str, str] = {}
        self.audit: list[dict[str, Any]] = []
        self.operation_results: dict[str, dict[str, Any]] = {}
        self.attempts: dict[str, int] = {}
        self._call_ordinal = 0
        self._idempotency: dict[tuple[str, str], dict[str, Any]] = {}

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        signature = self.tool_specs().get(name)
        if signature is None:
            raise ValueError(f"unsupported workflow capability {name!r}")
        if not isinstance(arguments, dict):
            raise TypeError("workflow tool arguments must be a JSON object")
        self._validate(signature.request, arguments, path=name)
        self._call_ordinal += 1
        operation_id = f"op-{self.case_id.lower()}-{self._call_ordinal:03d}"
        key = arguments.get("idempotency_key") if signature.effect else None
        replay_key = (name, key) if isinstance(key, str) else None
        if replay_key is not None and replay_key in self._idempotency:
            previous = self._idempotency[replay_key]
            if previous["request"] != arguments:
                return self._error(
                    name,
                    operation_id,
                    arguments,
                    ToolError("precondition_failed", "idempotency key was reused for a different request"),
                )
            result = copy.deepcopy(previous["response"])
            self._record(name, arguments, result, replay=True)
            return result
        self.attempts[name] = self.attempts.get(name, 0) + 1
        try:
            result = copy.deepcopy(getattr(self, name)(**arguments))
            if not isinstance(result, dict) or "effect" not in result or "status" not in result:
                raise RuntimeError(f"{name} returned an untyped implementation result")
            self._validate(signature.to_dict()["response_schema"], result, path=f"{name}.response")
        except ToolError as error:
            result = self._error(name, operation_id, arguments, error)
        self._record(name, arguments, result)
        if replay_key is not None and result.get("status") == "ok" and result.get("effect") in {"pending", "committed"}:
            self._idempotency[replay_key] = {"request": copy.deepcopy(arguments), "response": copy.deepcopy(result)}
        return result

    def _make_public_method(self, name: str) -> Callable[..., dict[str, Any]]:
        @functools.wraps(getattr(self, name))
        def invoke(**arguments: Any) -> dict[str, Any]:
            return self.call(name, arguments)

        return invoke

    def _record(self, name: str, arguments: dict[str, Any], result: dict[str, Any], *, replay: bool = False) -> None:
        self.operation_results[result["operation_id"]] = copy.deepcopy(result)
        self.audit.append(
            {
                "operation_id": result["operation_id"],
                "tool": name,
                "arguments": copy.deepcopy(arguments),
                "status": result["status"],
                "effect": result["effect"],
                "error": copy.deepcopy(result["error"]),
                "idempotent_replay": replay,
                "result_digest": digest(result),
                "envelope": copy.deepcopy(result),
            }
        )

    def _error(self, name: str, operation_id: str, arguments: dict[str, Any], error: ToolError) -> dict[str, Any]:
        return {
            "schema": ENVELOPE_SCHEMA,
            "operation_id": operation_id,
            "status": error.status,
            "error": {"category": error.category, "message": str(error), "retryable": error.retryable},
            "result": None,
            "effect": error.effect,
            "effect_key": arguments.get("idempotency_key"),
        }

    def _ok(
        self,
        name: str,
        result: Any,
        *,
        effect: str = "none",
        status: str = "ok",
        error: dict[str, Any] | None = None,
        key: str | None = None,
    ) -> dict[str, Any]:
        return {
            "schema": ENVELOPE_SCHEMA,
            "operation_id": f"op-{self.case_id.lower()}-{self._call_ordinal:03d}",
            "status": status,
            "error": error,
            "result": copy.deepcopy(result),
            "effect": effect,
            "effect_key": key,
        }

    def _validate(self, rules: dict[str, Any], value: Any, *, path: str) -> None:
        if "$ref" in rules or "$defs" in rules or "oneOf" in rules:
            if "oneOf" in rules:
                errors = []
                for option in rules["oneOf"]:
                    try:
                        self._validate(option, value, path=path)
                        return
                    except ValueError as error:
                        errors.append(str(error))
                raise ValueError(f"{path} violates all response alternatives: {errors}")
            return
        if not rules:  # ``any:`` remains open; the outer envelope bounds its size.
            return
        kind = rules.get("type")
        kinds = kind if isinstance(kind, list) else [kind]
        if "null" in kinds and value is None:
            return
        typed = next((item for item in kinds if item != "null"), None)
        if typed == "object":
            if not isinstance(value, dict):
                raise ValueError(f"{path} must be an object")
            properties = rules.get("properties", {})
            required = set(rules.get("required", properties))
            unknown = set(value) - set(properties)
            if unknown and rules.get("additionalProperties") is False:
                raise ValueError(f"{path}: unsupported argument/result fields {sorted(unknown)}")
            missing = required - set(value)
            if missing:
                raise ValueError(f"{path}: missing fields {sorted(missing)}")
            for key, item in value.items():
                if key in properties:
                    self._validate(properties[key], item, path=f"{path}.{key}")
            if len(json.dumps(value, default=str)) > 200_000:
                raise ValueError(f"{path}: result/request size exceeds 200000 characters")
            return
        if typed == "array":
            if not isinstance(value, (list, tuple)):
                raise ValueError(f"{path}: expected array")
            if len(value) > rules.get("maxItems", 32) or len(value) < rules.get("minItems", 0):
                raise ValueError(f"{path}: array length outside bounded schema")
            for index, item in enumerate(value):
                self._validate(rules["items"], item, path=f"{path}[{index}]")
            return
        if "enum" in rules and value not in rules["enum"]:
            raise ValueError(f"{path}: unsupported enum value {value!r}")
        if typed == "string":
            if not isinstance(value, str) or len(value) > rules.get("maxLength", 4096):
                raise ValueError(f"{path}: expected bounded string")
            if "pattern" in rules and re.fullmatch(rules["pattern"], value) is None:
                raise ValueError(f"{path}: malformed decimal")
            return
        if typed == "integer":
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"{path}: expected integer")
            if value < rules.get("minimum", -1_000_000) or value > rules.get("maximum", 1_000_000):
                raise ValueError(f"{path}: integer outside bounds")
            return
        if typed == "boolean" and not isinstance(value, bool):
            raise ValueError(f"{path}: expected boolean")

    def _run(self, contract_revision: str) -> dict[str, Any]:
        if contract_revision != self.contract_revision:
            raise ToolError("invalid_argument", f"unsupported contract revision {contract_revision!r}")
        if self.run is not None:
            raise ToolError("precondition_failed", "one hosted task run already exists")
        return {
            "run_id": f"run-{self.case_id.lower()}",
            "version": 1,
            "contract_revision": contract_revision,
            "case_id": self.case_id,
        }

    def _expect_run(self, run_id: str) -> dict[str, Any]:
        if self.run is None or run_id != self.run["run_id"]:
            raise ToolError("not_found", "unknown or unopened hosted run")
        return copy.deepcopy(self.run)

    def _cas(self, run_id: str, expected_version: int) -> None:
        if self.run is None or run_id != self.run.get("run_id"):
            raise ToolError("not_found", "unknown or unopened hosted run")
        if self.run["version"] != expected_version:
            raise ToolError("stale_version", f"expected run version {expected_version}, current {self.run['version']}")
        if self.run["status"] != "open":
            raise ToolError("precondition_failed", "run is no longer open")

    def _unexpected(self, name: str) -> ToolError:
        return ToolError("precondition_failed", f"{name} violates the run transition state")

    def get_operation(self, operation_id: str) -> dict[str, Any]:
        result = self.operation_results.get(operation_id)
        if result is None:
            raise ToolError("not_found", "unknown operation identity")
        return self._ok("get_operation", result)


class Structure:
    """Versioned structural annotations; they never become tool observations."""

    def __init__(
        self,
        case_id: str,
        family: str,
        paths: list[dict[str, Any]],
        *,
        terminals: list[str],
        counts: dict[str, int],
        dag: list[dict[str, Any]],
    ) -> None:
        self.value = {
            "schema": "jdsl.workflow_structure.v1",
            "case_id": case_id,
            "family": family,
            "terminal_dispositions": terminals,
            "reference_paths": paths,
            "counts": counts,
            "operation_dag": dag,
        }

    def to_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self.value)


def terminal(value: str, reason: str = "", evidence_ids: list[str] | None = None) -> dict[str, Any]:
    if value not in TERMINALS:
        raise ValueError(f"unsupported terminal disposition {value!r}")
    return {"schema": TERMINAL_SCHEMA, "status": value, "reason": reason, "evidence_ids": list(evidence_ids or [])}


__all__ = [
    "SCHEMA_VERSION",
    "ENVELOPE_SCHEMA",
    "TERMINAL_SCHEMA",
    "TERMINALS",
    "ERRORS",
    "Structure",
    "ToolError",
    "ToolSpec",
    "ContractHost",
    "decimal",
    "decstr",
    "digest",
    "schema",
    "spec",
    "terminal",
]
