"""Common public fixture mechanics, immutable handles, and outcome evidence."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from jdsl.package.manifest import ToolContract, ToolEffects
from jdsl_harness.eval.workflows.contracts import (
    ToolError,
    ToolSpec,
    digest,
)

PUBLIC_SCOPE = "public_engineering_smoke_non_credit"


@dataclass
class WorkflowLabel:
    """Public engineering expectations; no held-out or checker-only material exists here."""

    case_id: str
    family: str
    terminal: str
    selected: str
    evidence: dict[str, Any]
    revision: str = "engineering-reference.v1"

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope": PUBLIC_SCOPE,
            "case_id": self.case_id,
            "family": self.family,
            "terminal": self.terminal,
            "selected": self.selected,
            "evidence": copy.deepcopy(self.evidence),
            "revision": self.revision,
        }


class WorkflowWorld:
    """A seeded world protocol implementation for ordinary generic tool hosts."""

    def __init__(self, seed: int) -> None:
        self.seed = seed
        self.host = self._make_host()
        self.host._world = self
        for name in self.host.tool_specs():
            setattr(self, name, self.host._make_public_method(name))
        # Source and policy snapshots are trusted independently of tool results.
        self.initial_data = copy.deepcopy(self.host.state["sources"])
        self.initial_public = self.host.public_state()
        self.request = self._request()
        self._training_plan: list[tuple[str, dict[str, Any]]] = []

    def _make_host(self) -> Any:
        raise NotImplementedError

    def _request(self) -> str:
        raise NotImplementedError

    def request_for(self, episode_index: int = 0) -> str:
        return self.request

    def snapshot(self) -> dict[str, Any]:
        return self.initial_snapshot()

    def initial_snapshot(self) -> dict[str, Any]:
        data = copy.deepcopy(self.initial_public)
        # A host that declares distinct per-case inputs binds them into the
        # paired identity; single-realization fixtures keep their original bytes.
        if getattr(self.host, "snapshot_includes_case", False) and hasattr(self.host, "case_snapshot"):
            data.update(copy.deepcopy(self.host.case_snapshot()))
        return data

    def final_snapshot(self) -> dict[str, Any]:
        return self.host.public_state()

    def ground_truth(self) -> dict[str, Any]:
        contracts = self.tool_specs()
        return {
            "scope": PUBLIC_SCOPE,
            "family": self.family,
            "case_id": self.case_id,
            "capabilities": list(contracts),
            "effects": [name for name, item in contracts.items() if item.effect],
            "inputs": ["request"],
            "contracts": {name: item.to_dict() for name, item in contracts.items()},
            "annotation": self.annotation(),
        }

    def tool_specs(self) -> dict[str, ToolSpec]:
        return self.host.tool_specs()

    def tool_contracts(self) -> dict[str, ToolContract]:
        result = {}
        for name, item in self.tool_specs().items():
            document = item.to_dict()
            result[name] = ToolContract(
                name,
                document["request_schema"],
                document["response_schema"],
                ToolEffects(read_only=not item.effect, idempotent=item.idempotent),
                item.description,
            )
        return result

    def bindings(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.tool_specs()}

    def residual_selection(self, candidates: Any) -> int:
        """Oracle diagnostic selector; independent outcome truth never imports this choice."""
        rows = candidates.get("items", []) if isinstance(candidates, dict) else candidates
        target = self._label().selected
        return next(index for index, row in enumerate(rows) if row.get("id") == target)

    def extra_outcome_check(self, rows: list[dict[str, Any]]) -> list[str]:
        return self.host.extra_outcome_check(rows)

    def _label(self) -> WorkflowLabel:
        raise NotImplementedError

    def generate_episodes(self, n: int = 3, capture_id: str | None = None) -> list[Any]:
        """Capture no more than three substantive independent construction episodes.

        This public fixture has a nominal and alternate realization; repeat requests
        are rejected instead of being presented as new scenario evidence.
        """
        from jdsl_harness.eval.workflows.training import capture_fixture_episodes

        return capture_fixture_episodes(self, n, capture_id or self.case_id)

    def reference_plan(self, *, alternate: bool = False, episode: int = 0) -> list[dict[str, Any]]:
        """Publicly reviewable realization; no expectation is supplied to an arm."""
        # A subclass reports names/arguments while deriving them from public inputs
        # and ordinary reference tools, not from private expected answers.
        raise NotImplementedError

    def annotation(self) -> dict[str, Any]:
        from jdsl_harness.eval.workflows.obligations import structural_annotation

        document = structural_annotation(self)
        document["public_request_digest"] = digest(self.request)
        document["initial_state_digest"] = digest(self.initial_public)
        return document


def persistent(host: Any, kind: str, name: str, body: Any) -> str:
    identifier = f"{kind}-{host.case_id.lower()}-{len(host.handles) + 1:03d}"
    host.handles[identifier] = copy.deepcopy(body)
    host.events[name] = identifier
    return identifier


def handle(host: Any, identifier: str, kind: str) -> Any:
    if not isinstance(identifier, str) or not identifier.startswith(kind + "-") or identifier not in host.handles:
        raise ToolError("not_found", f"unobserved or wrong-type {kind} handle")
    return copy.deepcopy(host.handles[identifier])


def list_items(value: dict[str, Any]) -> list[dict[str, Any]]:
    return value.get("items", [])


def require_status(response: dict[str, Any], expected: str = "ok") -> None:
    if response.get("status") != expected:
        raise ToolError(
            (response.get("error") or {}).get("category", "infrastructure_failure"),
            f"unexpected {response.get('status')} tool result",
        )


def effect_count(audit: list[dict[str, Any]], name: str) -> int:
    return sum(row["tool"] == name and row["effect"] == "committed" and not row["idempotent_replay"] for row in audit)


def observed_result(host: Any, operation_id: str) -> dict[str, Any]:
    result = host.operation_results.get(operation_id)
    if result is None:
        raise ToolError("not_found", "result handle is not an observed operation")
    return result


def pair_digest(value: Any) -> str:
    return digest(value).removeprefix("sha256:")[:16]


__all__ = ["WorkflowWorld", "WorkflowLabel", "PUBLIC_SCOPE", "persistent", "handle", "pair_digest"]
