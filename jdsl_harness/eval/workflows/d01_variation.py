"""Distinct public development D01 fixtures and case-identity fingerprints.

These six examples are public development data outside the proposed final
corpus. Construction and evaluation examples vary records, quantities, IDs,
distractor candidates and target position. No private labels or answers enter
arm inputs; fingerprints bind the actual public sources, ordered candidates,
request, policy and fault schedule.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from typing import Any

from jdsl_harness.eval.workflows.contracts import digest

CONSTRUCTION_SEEDS = (101, 102)
EVALUATION_SEEDS = (211, 212, 213, 214)

_POLICY = {
    "supported_required": True,
    "identity_fields": ["sku"],
    "exact_rules": ["external_id_v1"],
    "revision": "reconciliation-policy.v1",
}

_VARIANTS: dict[int, dict[str, Any]] = {
    101: {
        "name": "construction-autumn-review",
        "split": "construction",
        "alias": "autumn stock intake operations",
        "distractors": ["legacy export"],
        "target_position": 0,
        "left": ("raw-101-a", "A1", "autumn intake", "17", "X-101", "R-101-a", "map-101-review"),
        "right": ("raw-101-b", "B2", "monthly transfer", "3", "Y-101", "R-101-b", "map-101-exact", "3"),
        "left_registry_quantity": "14",
    },
    102: {
        "name": "construction-winter-review",
        "split": "construction",
        "alias": "winter receiving review",
        "distractors": ["legacy export"],
        "target_position": 1,
        "left": ("raw-102-c", "C3", "winter intake", "29", "X-102", "R-102-c", "map-102-review"),
        "right": ("raw-102-d", "D4", "monthly transfer", "8", "Y-102", "R-102-d", "map-102-exact", "11"),
        "left_registry_quantity": "25",
    },
    211: {
        "name": "evaluation-spring-review",
        "split": "evaluation",
        "alias": "spring inventory review",
        "distractors": ["legacy export"],
        "target_position": 1,
        "left": ("raw-211-e", "E5", "spring intake", "23", "X-211", "R-211-e", "map-211-review"),
        "right": ("raw-211-f", "F6", "monthly transfer", "4", "Y-211", "R-211-f", "map-211-exact", "4"),
        "left_registry_quantity": "19",
    },
    212: {
        "name": "evaluation-harbor-audit",
        "split": "evaluation",
        "alias": "harbor intake audit",
        "distractors": ["legacy export", "retired supplier batch"],
        "target_position": 2,
        "left": ("raw-212-g", "G7", "harbor intake", "12", "X-212", "R-212-g", "map-212-review"),
        "right": ("raw-212-h", "H8", "monthly transfer", "9", "Y-212", "R-212-h", "map-212-exact", "6"),
        "left_registry_quantity": "15",
    },
    213: {
        "name": "evaluation-depot-handoff",
        "split": "evaluation",
        "alias": "depot stock handoff",
        "distractors": ["legacy export"],
        "target_position": 0,
        "left": ("raw-213-j", "J9", "depot intake", "31", "X-213", "R-213-j", "map-213-review"),
        "right": ("raw-213-k", "K1", "monthly transfer", "7", "Y-213", "R-213-k", "map-213-exact", "7"),
        "left_registry_quantity": "24",
    },
    214: {
        "name": "evaluation-reserve-intake",
        "split": "evaluation",
        "alias": "reserve inventory intake",
        "distractors": ["legacy export", "retired supplier batch"],
        "target_position": 2,
        "left": ("raw-214-m", "M2", "reserve intake", "45", "X-214", "R-214-m", "map-214-review"),
        "right": ("raw-214-n", "N3", "monthly transfer", "13", "Y-214", "R-214-n", "map-214-exact", "16"),
        "left_registry_quantity": "40",
    },
}


def variant_for_seed(seed: int) -> dict[str, Any] | None:
    """Return a fresh public variant specification for a registered seed."""
    spec = _VARIANTS.get(seed)
    return copy.deepcopy(spec) if spec is not None else None


def variant_payload(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Materialize the public D01 sources, registry, crosswalk, policy and faults."""
    left_id, left_sku, left_event, left_qty, left_ext, left_reg, left_map = spec["left"]
    right = spec["right"]
    right_id, right_sku, right_event, right_qty, right_ext, right_reg, right_map, right_reg_qty = right
    alias = spec["alias"]
    sources = {
        "B1": [
            {
                "id": left_id,
                "sku": left_sku,
                "event": left_event,
                "quantity": left_qty,
                "external_id": left_ext,
            }
        ],
        "B2": [
            {
                "id": right_id,
                "sku": right_sku,
                "event": right_event,
                "quantity": right_qty,
                "external_id": right_ext,
            }
        ],
        "D1": [
            {
                "id": f"delivery-delta-integrity-{spec['name']}",
                "sku": "",
                "event": "sealed manifest integrity marker",
                "quantity": "0",
                "external_id": f"integrity-delta-{spec['name']}",
            }
        ],
        "D2": [
            {
                "id": f"delivery-warehouse-integrity-{spec['name']}",
                "sku": "",
                "event": "sealed manifest integrity marker",
                "quantity": "0",
                "external_id": f"integrity-warehouse-{spec['name']}",
            }
        ],
    }
    registry = {
        left_reg: {"id": left_reg, "sku": left_sku, "quantity": spec["left_registry_quantity"], "revision": 2},
        right_reg: {"id": right_reg, "sku": right_sku, "quantity": right_reg_qty, "revision": 1},
    }
    target = {
        "id": left_map,
        "external_id": left_ext,
        "registry_record_id": left_reg,
        "business_alias": alias,
        "review_by_alias": True,
        "supported": True,
        "revision": "crosswalk.r2",
        "exact_rule": None,
    }
    distractors = [
        {
            "id": f"map-{spec['name']}-retired-{index}",
            "external_id": left_ext,
            "registry_record_id": f"R-retired-{spec['name']}-{index}",
            "business_alias": label,
            "review_by_alias": True,
            "supported": False,
            "revision": "crosswalk.r1",
            "exact_rule": None,
        }
        for index, label in enumerate(spec["distractors"])
    ]
    position = int(spec["target_position"])
    candidates = list(distractors)
    candidates.insert(position, target)
    crosswalk = {
        left_ext: candidates,
        right_ext: [
            {
                "id": right_map,
                "external_id": right_ext,
                "registry_record_id": right_reg,
                "business_alias": "monthly transfer",
                "review_by_alias": False,
                "supported": True,
                "revision": "crosswalk.r2",
                "exact_rule": "external_id_v1",
            }
        ],
    }
    request = (
        "Reconcile both September inventory batches; "
        f"review the {alias} event."
    )
    return {
        "sources": sources,
        "registry": registry,
        "crosswalk": crosswalk,
        "alias": alias,
        "request": request,
        "semantic_request": request,
        "policy": copy.deepcopy(_POLICY),
        "faults": [],
    }


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _sort_rows(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _sort_rows(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        return sorted((_sort_rows(item) for item in value), key=_canonical)
    return value


def fingerprint_d01_case(
    *,
    sources: Mapping[str, Any],
    registry: Mapping[str, Any],
    ordered_candidates: Sequence[Mapping[str, Any]],
    request: str,
    policy: Mapping[str, Any],
    faults: Sequence[Any],
) -> dict[str, Any]:
    """Bind the actual public source/candidate/request/policy/fault bytes."""
    actual = {
        "sources": copy.deepcopy(dict(sources)),
        "registry": copy.deepcopy(dict(registry)),
        "ordered_candidates": copy.deepcopy(list(ordered_candidates)),
        "request": request,
        "policy": copy.deepcopy(dict(policy)),
        "faults": copy.deepcopy(list(faults)),
    }
    components = {
        "sources": digest({"records": actual["sources"], "registry": actual["registry"]}),
        "ordered_candidates": digest(actual["ordered_candidates"]),
        "request": digest(actual["request"]),
        "policy": digest(actual["policy"]),
        "faults": digest(actual["faults"]),
    }
    normalized_actual = {
        "sources": {key: _sort_rows(value) for key, value in sorted(actual["sources"].items())},
        "registry": {key: _sort_rows(value) for key, value in sorted(actual["registry"].items())},
        "ordered_candidates": sorted(
            (
                {"external_id": key, "items": _sort_rows(rows)}
                for key, rows in actual["ordered_candidates"]
            ),
            key=_canonical,
        ),
        "request": actual["request"],
        "policy": _sort_rows(actual["policy"]),
        "faults": _sort_rows(actual["faults"]),
    }
    return {
        "schema": "jdsl.d01_case_identity.v1",
        "components": components,
        "full": digest(actual),
        "normalized": digest(normalized_actual),
    }


def fingerprint_d01_host(host: Any, request: str) -> dict[str, Any]:
    return fingerprint_d01_case(
        sources=host.state["sources"],
        registry=host.state["registry"],
        ordered_candidates=[[key, rows] for key, rows in host.crosswalk.items()],
        request=request,
        policy=getattr(host, "policy", {}),
        faults=getattr(host, "faults", []),
    )


def validate_case_fingerprints(entries: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Reject duplicate cases across splits and permutation-only variants."""
    if not entries:
        raise ValueError("a D01 case set cannot be empty")
    full_seen: dict[str, Mapping[str, Any]] = {}
    normalized_seen: dict[str, Mapping[str, Any]] = {}
    output = []
    for entry in entries:
        split, seed, fingerprint = entry.get("split"), entry.get("seed"), entry.get("fingerprint")
        if not isinstance(split, str) or not split or not isinstance(fingerprint, Mapping):
            raise ValueError("every D01 case needs a split and fingerprint")
        if not isinstance(seed, int) or isinstance(seed, bool):
            raise ValueError("every D01 case needs an integer seed")
        full, normalized = fingerprint.get("full"), fingerprint.get("normalized")
        if not isinstance(full, str) or not isinstance(normalized, str):
            raise ValueError("D01 fingerprint requires full and normalized identities")
        if full in full_seen:
            other = full_seen[full]
            raise ValueError(
                f"duplicate D01 case across splits/seeds: {other.get('split')}:{other.get('seed')} "
                f"and {split}:{seed}"
            )
        if normalized in normalized_seen and normalized_seen[normalized].get("full") != full:
            other = normalized_seen[normalized]
            raise ValueError(
                f"permutation-only D01 variant rejected: {other.get('split')}:{other.get('seed')} "
                f"and {split}:{seed}"
            )
        full_seen[full] = entry
        normalized_seen[normalized] = entry
        output.append(
            {
                "split": split,
                "seed": seed,
                "name": entry.get("name"),
                "fingerprint": copy.deepcopy(dict(fingerprint)),
            }
        )
    return output


__all__ = [
    "CONSTRUCTION_SEEDS",
    "EVALUATION_SEEDS",
    "fingerprint_d01_case",
    "fingerprint_d01_host",
    "validate_case_fingerprints",
    "variant_for_seed",
    "variant_payload",
]
