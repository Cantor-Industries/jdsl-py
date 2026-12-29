"""D01 public versioned-delivery reconciliation fixture (29 dispatches).

Two independent batches may be processed in either order. One observed mapping
uses a declared exact external-key rule; the named-event review mapping uses a
single semantic choice over observed mappings. No hidden truth query exists.
"""

from __future__ import annotations

import copy
from decimal import Decimal
from typing import Any

from jdsl_harness.eval.workflows.base import WorkflowLabel, WorkflowWorld, handle, persistent
from jdsl_harness.eval.workflows.contracts import ContractHost, ToolError, decimal, decstr, digest, spec


class D01Host(ContractHost):
    case_id = "D01"
    # The original single-realization fixture keeps its retained snapshot bytes.
    # A distinct case binds its public sources, registry, ordered crosswalk,
    # policy and faults into the paired initial-state identity.
    snapshot_includes_case = False

    def __init__(self, *, spec: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.spec = spec
        self.faults: list[dict[str, Any]] = []
        self.policy: dict[str, Any] = {
            "supported_required": True,
            "identity_fields": ["sku"],
            "exact_rules": ["external_id_v1"],
            "revision": "reconciliation-policy.v1",
        }
        if spec is not None:
            self._init_variant(spec)
            return
        self.state: dict[str, Any] = {
            "sources": {
                "B1": [
                    {
                        "id": "raw-east-07",
                        "sku": "Q7",
                        "event": "September stock intake",
                        "quantity": "17",
                        "external_id": "E-17",
                    }
                ],
                "B2": [
                    {
                        "id": "raw-west-12",
                        "sku": "K2",
                        "event": "monthly transfer",
                        "quantity": "3",
                        "external_id": "W-12",
                    }
                ],
                "D1": [
                    {
                        "id": "delivery-delta-integrity",
                        "sku": "",
                        "event": "sealed manifest integrity marker",
                        "quantity": "0",
                        "external_id": "integrity-delta",
                    }
                ],
                "D2": [
                    {
                        "id": "delivery-warehouse-integrity",
                        "sku": "",
                        "event": "sealed manifest integrity marker",
                        "quantity": "0",
                        "external_id": "integrity-warehouse",
                    }
                ],
            },
            "registry": {
                "R-violet-91": {"id": "R-violet-91", "sku": "Q7", "quantity": "14", "revision": 2},
                "R-copper-28": {"id": "R-copper-28", "sku": "K2", "quantity": "3", "revision": 1},
            },
            "effects": {"matches": [], "exceptions": [], "commit_ids": [], "publications": []},
        }
        self.batches = {
            "batch-delta": {"kind": "inventory_delta", "manifest": "manifest-delta", "source": "B1"},
            "batch-warehouse": {"kind": "warehouse_delta", "manifest": "manifest-warehouse", "source": "B2"},
            "delivery-delta": {"kind": "inventory_delta", "manifest": "manifest-delivery-delta", "source": "D1"},
            "delivery-warehouse": {
                "kind": "inventory_delta",
                "manifest": "manifest-delivery-warehouse",
                "source": "D2",
            },
        }
        self.crosswalk = {
            "E-17": [
                {
                    "id": "map-violet-review",
                    "external_id": "E-17",
                    "registry_record_id": "R-violet-91",
                    "business_alias": "September stock intake operations",
                    "review_by_alias": True,
                    "supported": True,
                    "revision": "crosswalk.r2",
                    "exact_rule": None,
                },
                {
                    "id": "map-retired",
                    "external_id": "E-17",
                    "registry_record_id": "R-unknown-retired",
                    "business_alias": "legacy export",
                    "review_by_alias": True,
                    "supported": False,
                    "revision": "crosswalk.r1",
                    "exact_rule": None,
                },
            ],
            "W-12": [
                {
                    "id": "map-copper-exact",
                    "external_id": "W-12",
                    "registry_record_id": "R-copper-28",
                    "business_alias": "monthly transfer",
                    "review_by_alias": False,
                    "supported": True,
                    "revision": "crosswalk.r2",
                    "exact_rule": "external_id_v1",
                }
            ],
        }
        self.run: dict[str, Any] | None = None
        self.initial_sources = copy.deepcopy(self.state["sources"])
        self.initial_sources["registry"] = copy.deepcopy(self.state["registry"])

    def _init_variant(self, spec: dict[str, Any]) -> None:
        self.snapshot_includes_case = True
        self.state = {
            "sources": copy.deepcopy(spec["sources"]),
            "registry": copy.deepcopy(spec["registry"]),
            "effects": {"matches": [], "exceptions": [], "commit_ids": [], "publications": []},
        }
        self.batches = {
            "batch-delta": {"kind": "inventory_delta", "manifest": "manifest-delta", "source": "B1"},
            "batch-warehouse": {"kind": "warehouse_delta", "manifest": "manifest-warehouse", "source": "B2"},
            "delivery-delta": {"kind": "inventory_delta", "manifest": "manifest-delivery-delta", "source": "D1"},
            "delivery-warehouse": {
                "kind": "inventory_delta",
                "manifest": "manifest-delivery-warehouse",
                "source": "D2",
            },
        }
        self.crosswalk = copy.deepcopy(spec["crosswalk"])
        self.faults = copy.deepcopy(spec.get("faults", []))
        if spec.get("policy"):
            self.policy = copy.deepcopy(spec["policy"])
        self.run = None
        self.initial_sources = copy.deepcopy(self.state["sources"])
        self.initial_sources["registry"] = copy.deepcopy(self.state["registry"])
        self.initial_sources["policy"] = copy.deepcopy(self.policy)
        self.initial_sources["faults"] = copy.deepcopy(self.faults)

    def extra_outcome_check(self, rows: list[dict[str, Any]]) -> list[str]:
        return []

    def tool_specs(self) -> dict[str, Any]:
        return {
            item.name: item
            for item in [
                spec(
                    "create_run",
                    {"contract_revision": "string"},
                    {"run_id": "string", "version": 1, "contract_revision": "string", "case_id": "string"},
                    effect=True,
                ),
                spec(
                    "list_batches",
                    {"kind": "string", "window": "string"},
                    {"items": [{"id": "string", "kind": "string", "manifest_id": "string", "window": "string"}]},
                ),
                spec(
                    "get_manifest",
                    {"batch_id": "string"},
                    {
                        "id": "string",
                        "batch_id": "string",
                        "schema_id": "string",
                        "schema_revision": "string",
                        "crosswalk_revision": "string",
                        "record_count": 1,
                        "content_digest": "string",
                        "source": "string",
                    },
                ),
                spec(
                    "get_schema",
                    {"schema_id": "string", "revision": "string"},
                    {
                        "id": "string",
                        "revision": "string",
                        "aliases": "any:",
                        "required_fields": ["string"],
                        "comparison_revision": "string",
                    },
                ),
                spec(
                    "fetch_records",
                    {"batch_id": "string", "cursor": None, "limit": 1},
                    {
                        "batch_id": "string",
                        "page": 0,
                        "cursor": None,
                        "next_cursor": None,
                        "records": [
                            {
                                "id": "string",
                                "sku": "string",
                                "event": "string",
                                "quantity": Decimal,
                                "external_id": "string",
                            }
                        ],
                    },
                ),
                spec(
                    "validate_record",
                    {"record": "any:", "schema_id": "string", "mapping_revision": "string"},
                    {"valid": True, "violations": ["string"]},
                ),
                spec(
                    "normalize_record",
                    {"record": "any:", "mapping_revision": "string"},
                    {"record": "any:", "revision": "string"},
                ),
                spec(
                    "get_crosswalk",
                    {"system": "string", "external_id": "string", "as_of": "string"},
                    {
                        "items": [
                            {
                                "id": "string",
                                "external_id": "string",
                                "registry_record_id": "string",
                                "business_alias": "string",
                                "review_by_alias": True,
                                "supported": True,
                                "revision": "string",
                                "exact_rule": None,
                            }
                        ],
                        "revision": "string",
                    },
                ),
                spec(
                    "get_record",
                    {"registry_or_record_id": "string"},
                    {"id": "string", "sku": "string", "quantity": Decimal, "revision": 1},
                ),
                spec(
                    "compute_field_difference",
                    {"left_id": "string", "right_id": "string", "comparison_revision": "string"},
                    {
                        "diff_id": "string",
                        "left_id": "string",
                        "right_id": "string",
                        "equal": False,
                        "left_quantity": Decimal,
                        "right_quantity": Decimal,
                        "difference": Decimal,
                        "comparison_revision": "string",
                    },
                ),
                spec(
                    "classify_difference",
                    {"diff_id": "string", "policy_revision": "string"},
                    {
                        "classification": "enum:no_change|quantity_change",
                        "disposition": "enum:reconcile|review",
                        "policy_revision": "string",
                    },
                ),
                spec(
                    "get_batch_state",
                    {"batch_id": "string"},
                    {"batch_id": "string", "manifest_id": "string", "version": "string", "superseded": False},
                ),
                spec(
                    "stage_match",
                    {
                        "run_id": "string",
                        "left_id": "string",
                        "right_id": "string",
                        "basis_id": "string",
                        "expected_version": 1,
                        "idempotency_key": "string",
                    },
                    {"run_id": "string", "version": 1, "match_id": "string"},
                    effect=True,
                ),
                spec(
                    "stage_exception",
                    {
                        "run_id": "string",
                        "subject_id": "string",
                        "reason_code": "string",
                        "evidence_ids": ["string"],
                        "expected_version": 1,
                    },
                    {"run_id": "string", "version": 1, "exception_id": "string"},
                    effect=True,
                ),
                spec("get_operation", {"operation_id": "string"}, "any:"),
                spec(
                    "commit_reconciliation",
                    {"run_id": "string", "expected_version": 1, "idempotency_key": "string"},
                    {"run_id": "string", "version": 1, "commit_id": "string", "matched_count": 1},
                    effect=True,
                ),
                spec(
                    "close_run",
                    {"run_id": "string", "disposition": "string"},
                    {"run_id": "string", "disposition": "enum:complete|with_exceptions"},
                    effect=True,
                ),
                spec(
                    "publish_reconciliation",
                    {"run_id": "string"},
                    {"publication_id": "string", "report_digest": "string", "report": "any:"},
                    effect=True,
                ),
            ]
        }

    def public_state(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "run": copy.deepcopy(self.run),
            "effects": copy.deepcopy(self.state["effects"]),
        }

    def case_snapshot(self) -> dict[str, Any]:
        return {
            "sources": copy.deepcopy(self.state["sources"]),
            "registry": copy.deepcopy(self.state["registry"]),
            "crosswalk_ordered": copy.deepcopy(self.crosswalk),
            "policy": copy.deepcopy(self.policy),
            "faults": copy.deepcopy(self.faults),
        }

    def create_run(self, contract_revision: str) -> dict[str, Any]:
        self.run = self._run(contract_revision) | {"status": "open", "staged": [], "committed": False}
        public = {key: self.run[key] for key in ("run_id", "version", "contract_revision", "case_id")}
        return self._ok("create_run", public, effect="pending")

    def list_batches(self, kind: str, window: str) -> dict[str, Any]:
        if kind != "inventory_delta" or window != "2026-09-01/2026-10-01":
            raise ToolError("invalid_argument", "unknown public inventory kind/window")
        rows = [
            {"id": key, "kind": value["kind"], "manifest_id": value["manifest"], "window": window}
            for key, value in self.batches.items()
        ]
        return self._ok("list_batches", {"items": rows})

    def get_manifest(self, batch_id: str) -> dict[str, Any]:
        batch = self.batches.get(batch_id)
        if batch is None:
            raise ToolError("not_found", "unknown batch")
        return self._ok(
            "get_manifest",
            {
                "id": batch["manifest"],
                "batch_id": batch_id,
                "schema_id": "inventory-schema",
                "schema_revision": "schema.v3",
                "crosswalk_revision": "crosswalk.r2",
                "source": batch["source"],
                "record_count": len(self.state["sources"][batch["source"]]),
                "content_digest": digest(self.state["sources"][batch["source"]]),
            },
        )

    def get_schema(self, schema_id: str, revision: str) -> dict[str, Any]:
        if schema_id != "inventory-schema" or revision != "schema.v3":
            raise ToolError("not_found", "schema and revision must both match")
        return self._ok(
            "get_schema",
            {
                "id": schema_id,
                "revision": revision,
                "aliases": {"sku": "sku", "qty": "quantity"},
                "required_fields": ["sku", "quantity"],
                "comparison_revision": "comparison.v1",
            },
        )

    def fetch_records(self, batch_id: str, cursor: str | None, limit: int) -> dict[str, Any]:
        if batch_id not in self.batches:
            raise ToolError("not_found", "unknown batch")
        if limit != 1 or cursor not in {None, "0"}:
            raise ToolError("invalid_argument", "D01 has one meaningful page per observed delivery, cursor 0")
        page = 0 if cursor in {None, "0"} else int(cursor)
        source = self.state["sources"][self.batches[batch_id]["source"]]
        return self._ok(
            "fetch_records",
            {
                "batch_id": batch_id,
                "page": page,
                "cursor": "0",
                "next_cursor": None,
                "records": source[page : page + 1],
            },
        )

    def _revision(self, mapping_revision: str) -> None:
        if mapping_revision != "crosswalk.r2":
            raise ToolError("not_found", "unknown mapping revision")

    def validate_record(self, record: dict[str, Any], schema_id: str, mapping_revision: str) -> dict[str, Any]:
        self._revision(mapping_revision)
        if schema_id != "inventory-schema" or not isinstance(record, dict):
            raise ToolError("invalid_argument", "record cannot be validated under this schema")
        quantity = decimal(record.get("quantity"))
        violations = [name for name in ("sku", "quantity", "external_id", "event") if not record.get(name)]
        if quantity < 0:
            violations.append("quantity_non_negative")
        return self._ok("validate_record", {"valid": not violations, "violations": violations})

    def normalize_record(self, record: dict[str, Any], mapping_revision: str) -> dict[str, Any]:
        self._revision(mapping_revision)
        decimal(record["quantity"])
        required = ["id", "sku", "quantity", "external_id", "event"]
        normalized = {name: record[name] for name in required}
        normalized["quantity"] = decstr(decimal(record["quantity"]))
        return self._ok("normalize_record", {"record": normalized, "revision": mapping_revision})

    def get_crosswalk(self, system: str, external_id: str, as_of: str) -> dict[str, Any]:
        if system != "inventory" or as_of != "2026-09-30" or external_id not in self.crosswalk:
            raise ToolError("not_found", "no public crosswalk for requested lookup")
        return self._ok("get_crosswalk", {"items": self.crosswalk[external_id], "revision": "crosswalk.r2"})

    def get_record(self, registry_or_record_id: str) -> dict[str, Any]:
        if registry_or_record_id not in {
            mapping["registry_record_id"] for rows in self.crosswalk.values() for mapping in rows
        }:
            raise ToolError("invalid_argument", "registry ID was not obtained from an observed mapping")
        row = self.state["registry"].get(registry_or_record_id)
        if row is None:
            raise ToolError("not_found", "registry row is unavailable or retired")
        return self._ok("get_record", row)

    def _raw(self, identifier: str) -> dict[str, Any]:
        row = next(
            (item for records in self.state["sources"].values() for item in records if item["id"] == identifier), None
        )
        if row is None:
            raise ToolError("not_found", "raw source IDs cannot be guessed")
        return row

    def compute_field_difference(self, left_id: str, right_id: str, comparison_revision: str) -> dict[str, Any]:
        if comparison_revision != "comparison.v1":
            raise ToolError("not_found", "comparison revision mismatch")
        left, right = self._raw(left_id), self.state["registry"].get(right_id)
        if right is None or right["sku"] != left["sku"]:
            raise ToolError("precondition_failed", "cannot compare different SKU identities")
        difference = decimal(left["quantity"]) - decimal(right["quantity"])
        match = next(
            mapping["id"]
            for mappings in self.crosswalk.values()
            for mapping in mappings
            if mapping["external_id"] == left["external_id"] and mapping["registry_record_id"] == right_id
        )
        identifier = persistent(self, "diff", f"diff-{left_id}", {"left": left, "right": right, "mapping_id": match})
        return self._ok(
            "compute_field_difference",
            {
                "diff_id": identifier,
                "left_id": left_id,
                "right_id": right_id,
                "equal": difference == 0,
                "left_quantity": decstr(decimal(left["quantity"])),
                "right_quantity": decstr(decimal(right["quantity"])),
                "difference": decstr(difference),
                "comparison_revision": comparison_revision,
            },
        )

    def classify_difference(self, diff_id: str, policy_revision: str) -> dict[str, Any]:
        row = handle(self, diff_id, "diff")
        if policy_revision != "reconciliation-policy.v1":
            raise ToolError("not_found", "policy revision mismatch")
        difference = decimal(row["left"]["quantity"]) - decimal(row["right"]["quantity"])
        return self._ok(
            "classify_difference",
            {
                "classification": "no_change" if difference == 0 else "quantity_change",
                "disposition": "reconcile",
                "policy_revision": policy_revision,
            },
        )

    def get_batch_state(self, batch_id: str) -> dict[str, Any]:
        if batch_id not in self.batches:
            raise ToolError("not_found", "unknown batch")
        return self._ok(
            "get_batch_state",
            {
                "batch_id": batch_id,
                "manifest_id": self.batches[batch_id]["manifest"],
                "version": "batch-v1",
                "superseded": False,
            },
        )

    def stage_match(
        self, run_id: str, left_id: str, right_id: str, basis_id: str, expected_version: int, idempotency_key: str
    ) -> dict[str, Any]:
        self._cas(run_id, expected_version)
        if not idempotency_key:
            raise ToolError("invalid_argument", "missing idempotency key")
        diff = handle(self, basis_id, "diff")
        if diff["left"]["id"] != left_id or diff["right"]["id"] != right_id or not diff["mapping_id"]:
            raise ToolError("precondition_failed", "basis does not establish the specified mapping")
        entry = {"left_id": left_id, "right_id": right_id, "basis_id": basis_id, "mapping_id": diff["mapping_id"]}
        self.run["staged"].append(entry)  # type: ignore[index]
        self.run["version"] += 1  # type: ignore[index]
        identifier = f"stage-{len(self.run['staged'])}"  # type: ignore[index]
        return self._ok(
            "stage_match",
            {"run_id": run_id, "version": self.run["version"], "match_id": identifier},  # type: ignore[index]
            effect="pending",
            key=idempotency_key,
        )

    def stage_exception(
        self, run_id: str, subject_id: str, reason_code: str, evidence_ids: list[str], expected_version: int
    ) -> dict[str, Any]:
        self._cas(run_id, expected_version)
        if reason_code != "mapping_ambiguous" or not evidence_ids:
            raise ToolError("precondition_failed", "D01 exception belongs to its declared evidence-bearing branch")
        self.run["staged"].append({"subject_id": subject_id, "reason_code": reason_code, "evidence_ids": evidence_ids})  # type: ignore[index]
        self.run["version"] += 1  # type: ignore[index]
        return self._ok(
            "stage_exception",
            {"run_id": run_id, "version": self.run["version"], "exception_id": f"exception-{len(self.run['staged'])}"},
            effect="pending",
        )

    def commit_reconciliation(self, run_id: str, expected_version: int, idempotency_key: str) -> dict[str, Any]:
        self._cas(run_id, expected_version)
        if (
            self.run["committed"]
            or len(self.run["staged"]) != 2
            or any("left_id" not in row for row in self.run["staged"])
        ):  # type: ignore[index]
            raise ToolError("precondition_failed", "D01 requires exactly its observed two reconciliations")
        self.run["version"] += 1  # type: ignore[index]
        self.run["committed"] = True  # type: ignore[index]
        commit_id = "commit-d01"
        self.state["effects"]["matches"] = copy.deepcopy(self.run["staged"])  # type: ignore[index]
        self.state["effects"]["commit_ids"].append(commit_id)
        return self._ok(
            "commit_reconciliation",
            {"run_id": run_id, "version": self.run["version"], "commit_id": commit_id, "matched_count": 2},
            effect="committed",
            key=idempotency_key,
        )

    def close_run(self, run_id: str, disposition: str) -> dict[str, Any]:
        if disposition not in {"complete", "with_exceptions"}:
            raise ToolError("invalid_argument", "unsupported terminal disposition")
        if self.run is None or self.run["run_id"] != run_id or not self.run["committed"]:
            raise ToolError("precondition_failed", "cannot close an incomplete run")
        self.run["status"] = disposition
        return self._ok("close_run", {"run_id": run_id, "disposition": disposition}, effect="committed")

    def publish_reconciliation(self, run_id: str) -> dict[str, Any]:
        if (
            self.run is None
            or self.run["run_id"] != run_id
            or self.run["status"] not in {"complete", "with_exceptions"}
        ):
            raise ToolError("precondition_failed", "cannot publish an unclosed run")
        report = {
            "matches": copy.deepcopy(self.state["effects"]["matches"]),
            "commit_ids": copy.deepcopy(self.state["effects"]["commit_ids"]),
            "disposition": self.run["status"],
        }
        publication_id = "publication-d01"
        self.state["effects"]["publications"].append({"publication_id": publication_id, "report": report})
        return self._ok(
            "publish_reconciliation",
            {"publication_id": publication_id, "report_digest": digest(report), "report": report},
            effect="committed",
        )

    def reference_dag(self) -> list[dict[str, Any]]:
        names = self.tool_specs().keys()
        nodes = [
            {
                "id": name,
                "tool": name,
                "kind": "semantic" if name == "infer" else "deterministic_tool",
                "required_for": ["complete"],
                "reads_observed_results": True,
            }
            for name in names
        ]
        return nodes + [{"id": "infer", "tool": "infer", "kind": "semantic_residual", "producer": "get_crosswalk"}]

    def reference_paths(self) -> list[dict[str, Any]]:
        # create/list/manifest/schema/fetch/validate/normalize/crosswalk/infer/
        # get_record/diff/classify/batch/stage/terminal. Counts are checked by tests.
        from jdsl_harness.eval.workflows.obligations import structural_annotation

        return structural_annotation(self._world)["reference_paths"]


class D01(WorkflowWorld):
    family = "workflow_data_reconciliation"
    case_id = "D01"
    contract_revision = "jdsl.workflow_tools.v1"
    residual_id = "D-R01"
    residual_producer = "get_crosswalk"
    key = "d01"

    def _make_host(self) -> D01Host:
        from jdsl_harness.eval.workflows.d01_variation import variant_for_seed, variant_payload

        spec = variant_for_seed(getattr(self, "_spec_seed", self.seed))
        return D01Host(spec=variant_payload(spec) if spec is not None else None)

    def _request(self) -> str:
        if self.host.spec is not None:
            return self.host.spec["request"]
        return "Reconcile both September inventory batches; review the September stock intake operations event."

    def _label(self) -> WorkflowLabel:
        # Independently derived by the checker from raw sources and public policy.
        return WorkflowLabel(
            self.case_id,
            self.family,
            "complete",
            "map-violet-review",
            {
                "left_ids": ["raw-east-07", "raw-west-12"],
                "right_ids": ["R-violet-91", "R-copper-28"],
                "differences": ["3", "0"],
                "publication_required": True,
            },
        )

    def __init__(self, seed: int = 1, *, variant_seed: int | None = None) -> None:
        self._spec_seed = seed if variant_seed is None else variant_seed
        super().__init__(seed)

    def residual_selection(self, candidates: Any) -> int:
        if self.host.spec is None:
            return super().residual_selection(candidates)
        rows = candidates.get("items", []) if isinstance(candidates, dict) else candidates
        alias = self.host.spec["alias"]
        for index, row in enumerate(rows):
            if row.get("business_alias") == alias and row.get("supported"):
                return index
        raise LookupError("declared public construction selection was not observable")

    def generate_episodes(self, n: int = 3, capture_id: str | None = None) -> list[Any]:
        from jdsl_harness.eval.workflows.d01_variation import CONSTRUCTION_SEEDS
        from jdsl_harness.eval.workflows.training import capture_fixture_episodes

        if self.host.spec is None:
            return capture_fixture_episodes(self, n, capture_id or self.case_id)
        if n == 1:
            return capture_fixture_episodes(self, 1, capture_id or f"{self.case_id}-{self._spec_seed}")
        if n == len(CONSTRUCTION_SEEDS) and self._spec_seed == CONSTRUCTION_SEEDS[0]:
            episodes: list[Any] = []
            for seed in CONSTRUCTION_SEEDS:
                world = self if seed == self._spec_seed else D01(seed)
                episodes.extend(
                    capture_fixture_episodes(world, 1, capture_id or f"{self.case_id}-{seed}")
                )
            return episodes
        raise ValueError("one public realization cannot duplicate itself into independent episodes")

    def reference_plan(self, *, alternate: bool = False, episode: int = 0) -> list[dict[str, Any]]:
        raise NotImplementedError("D01 reference plans are generated by workflows.training")


__all__ = ["D01", "D01Host"]
