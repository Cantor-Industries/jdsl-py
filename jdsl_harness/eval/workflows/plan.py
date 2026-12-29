"""One deterministic public route for D01/F01/S01 offline plumbing.

The tasks are public engineering inputs, not performance evidence. Tools return
versioned envelopes; references below resolve to unwrapped result bodies.
Semantic calls receive only the declared descriptive request and observed rows.
A separately owned reference/checker (local, pending sign-off) judges host state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from jdsl import Predict, Sequence
from jdsl.dsl import Tool
from jdsl_harness.eval.workflows.obligations import ROUTE_COUNTS

CONTRACT_REVISION = "jdsl.workflow_tools.v1"
TERMINAL = {"status": "complete", "reason": "public route executed; host independently checked"}
SEMANTIC_REQUESTS = {
    "D01": "September stock intake operations",
    "F01": "operations treasury handoff",
    "S01": "catalyst feed optical channel",
}
SCIENTIFIC_EVIDENCE = [
    "observations.validation_id",
    "residual-fit.residual_id",
    "convergence.certificate_id",
    "discretization.certificate_id",
    "invariants.certificate_id",
    "uncertainty.uncertainty_id",
]


@dataclass(frozen=True)
class Operation:
    tool: str
    arguments: dict[str, Any]
    store: str
    semantic: str | None = None
    versioned: bool = False

    def semantic_node(self, request: str) -> Predict:
        leaf = Predict(
            inputs=("request", self.semantic or ""),
            outputs=("selected_index",),
            instructions="Select the observed candidate matching the public descriptive intent.",
            output_schemas={"selected_index": {"type": "integer", "minimum": 0}},
            allow_abstain=True,
            bound_to=f"{self.semantic}.result.items",
            signature_id="select_candidate",
            input_sources={"request": "request", self.semantic: f"{self.semantic}.result"},
        )
        leaf.node_id = f"select_candidate.{self.store}"
        return leaf

    def tree(self, bindings: dict[str, Any], version_source: str | None = None) -> Sequence:
        # Operation names are fixed by the public case registry; the semantics
        # request does not become a candidate or hidden answer in these artifacts.
        nodes = [self.semantic_node("")] if self.semantic else []
        # A single frozen tool identity per declared logical capability is reused
        # at each action; no Python source or world object enters a package.
        fn = bindings[self.tool]
        wrapped = Tool(fn=fn, name=self.tool, description=f"Dispatch {self.tool}")
        nodes.append(
            __import__("jdsl").store(
                __import__("jdsl").act(wrapped, **self.references(version_source), id=self.store), self.store
            )
        )
        return Sequence(children=[node for node in nodes if node is not None])

    def references(self, version_source: str | None = None) -> dict[str, Any]:
        from jdsl import ref as reference

        def convert(value: Any) -> Any:
            if isinstance(value, dict) and set(value) == {"$ref"}:
                store_name, separator, suffix = value["$ref"].partition(".")
                return reference(store_name + ".result" + separator + suffix)
            if isinstance(value, dict):
                return {key: convert(item) for key, item in value.items()}
            if isinstance(value, list):
                return [convert(item) for item in value]
            if value == "run_version" and version_source is not None:
                return reference(version_source)
            if isinstance(value, str):
                store_name, separator, attribute = value.partition(".")
                first_attribute = attribute.split(".", 1)[0].split("[", 1)[0]
                if first_attribute in ROUTE_FIELDS.get(store_name, ()):
                    return reference(store_name + ".result." + attribute)
            return value

        return {key: convert(value) for key, value in self.arguments.items()}


def ref(path: str) -> dict[str, str]:
    return {"$ref": path}


def operation(
    tool: str, arguments: dict[str, Any], store: str, *, semantic: str | None = None, versioned: bool = False
) -> Operation:
    return Operation(tool, arguments, store, semantic, versioned)


def calls(case_id: str) -> list[Operation]:
    create = operation("create_run", {"contract_revision": CONTRACT_REVISION}, "run", versioned=True)
    if case_id == "D01":
        entries = [
            create,
            operation("list_batches", {"kind": "inventory_delta", "window": "2026-09-01/2026-10-01"}, "batches"),
            operation("get_manifest", {"batch_id": "batch-delta"}, "manifest-0"),
            operation("get_manifest", {"batch_id": "batch-warehouse"}, "manifest-1"),
            operation(
                "get_schema", {"schema_id": "manifest-0.schema_id", "revision": "manifest-0.schema_revision"}, "schema"
            ),
        ]
        for index, batch in enumerate(("batch-delta", "batch-warehouse", "delivery-delta", "delivery-warehouse")):
            entries.append(operation("fetch_records", {"batch_id": batch, "cursor": None, "limit": 1}, f"page-{index}"))
        for index in range(2):
            record, mapping, diff = f"page-{index}.records[0]", f"crosswalk-{index}", f"diff-{index}"
            selected = "[$selected_index]" if index == 0 else "[0]"
            entries.extend(
                [
                    operation(
                        "validate_record",
                        {
                            "record": ref(record),
                            "schema_id": "manifest-0.schema_id",
                            "mapping_revision": "manifest-0.crosswalk_revision",
                        },
                        f"valid-{index}",
                    ),
                    operation(
                        "normalize_record",
                        {"record": ref(record), "mapping_revision": "manifest-0.crosswalk_revision"},
                        f"normalized-{index}",
                    ),
                    operation(
                        "get_crosswalk",
                        {"system": "inventory", "external_id": record + ".external_id", "as_of": "2026-09-30"},
                        mapping,
                    ),
                    operation(
                        "get_record",
                        {"registry_or_record_id": mapping + ".items" + selected + ".registry_record_id"},
                        f"registry-{index}",
                        semantic="crosswalk-0" if index == 0 else None,
                    ),
                    operation(
                        "compute_field_difference",
                        {
                            "left_id": record + ".id",
                            "right_id": f"registry-{index}.id",
                            "comparison_revision": "schema.comparison_revision",
                        },
                        diff,
                    ),
                    operation(
                        "classify_difference",
                        {"diff_id": diff + ".diff_id", "policy_revision": "reconciliation-policy.v1"},
                        f"classification-{index}",
                    ),
                    operation(
                        "get_batch_state", {"batch_id": ("batch-delta", "batch-warehouse")[index]}, f"state-{index}"
                    ),
                    operation(
                        "stage_match",
                        {
                            "run_id": "run.run_id",
                            "left_id": record + ".id",
                            "right_id": f"registry-{index}.id",
                            "basis_id": diff + ".diff_id",
                            "expected_version": "run_version",
                            "idempotency_key": f"d01-stage-{index}",
                        },
                        f"staged-{index}",
                        versioned=True,
                    ),
                ]
            )
        entries.extend(
            [
                operation(
                    "commit_reconciliation",
                    {"run_id": "run.run_id", "expected_version": "run_version", "idempotency_key": "d01-commit"},
                    "commit",
                    versioned=True,
                ),
                operation("close_run", {"run_id": "run.run_id", "disposition": "complete"}, "closed"),
                operation("publish_reconciliation", {"run_id": "run.run_id"}, "published"),
            ]
        )
    elif case_id == "F01":
        entries = [
            create,
            operation("list_documents", {"batch_id": "ap-week-4", "document_kind": "invoice"}, "documents"),
            operation("list_accounts", {"owner_reference": "shared infrastructure group"}, "accounts"),
            operation(
                "get_account", {"account_id": "accounts.items[$selected_index].id"}, "account", semantic="accounts"
            ),
        ]
        for page in (0, 1):
            entries.extend(
                [
                    operation(
                        "list_ledger_entries",
                        {
                            "account_id": "accounts.items[$selected_index].id",
                            "window": "2026-03-01/2026-04-01",
                            "cursor": str(page),
                        },
                        f"ledger-{page}",
                    ),
                    operation(
                        "list_statement_lines",
                        # The host appends the statement descriptor last, so the route
                        # follows the observed identity instead of a fixed constant.
                        {"statement_id": "documents.items[2].id", "cursor": str(page)},
                        f"statement-{page}",
                    ),
                ]
            )
        # Observed document identities come from the case itself; no fixed IDs.
        for index in range(2):
            doc, candidates, diff = f"document-{index}", f"candidates-{index}", f"diff-{index}"
            subject = f"documents.items[{index}].id"
            entries.extend(
                [
                    operation("read_document", {"document_id": subject}, doc),
                    operation(
                        "validate_document",
                        {"document_id": doc + ".id", "accounting_revision": "accounting.v2"},
                        f"valid-{index}",
                    ),
                    operation(
                        "match_candidates", {"subject_id": doc + ".id", "matching_revision": "matching.v1"}, candidates
                    ),
                    operation(
                        "compute_document_difference",
                        {
                            "subject_id": doc + ".id",
                            "candidate_id": candidates + ".items[0].id",
                            "accounting_revision": "accounting.v2",
                        },
                        diff,
                    ),
                    operation(
                        "classify_difference",
                        {"diff_id": diff + ".diff_id", "policy_revision": "f01-policy.v1"},
                        f"classification-{index}",
                    ),
                    operation("get_posting", {"document_or_adjustment_id": doc + ".id"}, f"posting-{index}"),
                ]
            )
            keys = {"idempotency_key": f"f01-stage-{index}"}
            entries.append(
                operation(
                    "stage_reconciliation",
                    {
                        "run_id": "run.run_id",
                        "subject_id": doc + ".id",
                        "match_id": candidates + ".items[0].id",
                        "disposition": "reconcile_exact",
                        "evidence_ids": [diff + ".diff_id"],
                        "expected_version": "run_version",
                        **keys,
                    },
                    f"staged-{index}",
                    versioned=True,
                )
            )
        entries.extend(
            [
                operation(
                    "commit_reconciliation",
                    {"run_id": "run.run_id", "expected_version": "run_version", "idempotency_key": "f01-commit"},
                    "commit",
                    versioned=True,
                ),
                operation("close_reconciliation", {"run_id": "run.run_id", "disposition": "complete"}, "closed"),
                operation("publish_reconciliation", {"run_id": "run.run_id"}, "published"),
            ]
        )
    elif case_id == "S01":
        dataset = "datasets.items[$selected_index]"
        entries = [
            create,
            operation("list_datasets", {"study_id": "study-kinetics"}, "datasets"),
            operation(
                "get_instrument_profile", {"profile_id": dataset + ".profile_id"}, "profile", semantic="datasets"
            ),
        ]
        for page in (0, 1):
            entries.extend(
                [
                    operation("get_dataset", {"dataset_id": dataset + ".id", "cursor": str(page)}, f"samples-{page}"),
                    operation(
                        "convert_units",
                        {"values": ref(f"samples-{page}.samples"), "from_unit": "raw_time_rate", "to_unit": "s/g_s"},
                        f"series-{page}",
                    ),
                    operation(
                        "calibrate_samples",
                        {"series_id": f"series-{page}.series_id", "profile_id": "profile.id"},
                        f"cal-{page}",
                    ),
                ]
            )
        calibrated = ["cal-0.calibrated_series_id", "cal-1.calibrated_series_id"]
        entries.extend(
            [
                operation(
                    "fit_model",
                    {
                        "series_ids": calibrated,
                        "model_spec_id": "model-polynomial-rate",
                        "method": "bounded_rational_least_squares_v1",
                        "tolerances": "0.00000001",
                        "seed": 0,
                        "max_iterations": 1,
                    },
                    "fit",
                ),
                operation("get_model_spec", {"model_id": "model-polynomial-rate", "revision": "rate.v2"}, "model"),
                operation(
                    "integrate_series",
                    {
                        "evaluation_id": "fit.fit_id",
                        "interval": "0..4",
                        "quadrature_revision": "exact_quadratic_integral_v1",
                    },
                    "integral-1",
                ),
                operation(
                    "validate_observations",
                    {"series_ids": calibrated, "constraints_revision": "observations.v1"},
                    "observations",
                ),
                operation(
                    "compute_residuals",
                    {"evaluation_id": "fit.fit_id", "dataset_id": None, "observation_id": None},
                    "residual-fit",
                ),
                operation(
                    "check_convergence",
                    {"evaluation_id": "fit.fit_id", "criterion_revision": "rational_fit_v1"},
                    "convergence",
                ),
                operation(
                    "check_discretization",
                    {"evaluation_id": "integral-1.integral_id", "criterion_revision": "exact_polynomial_v1"},
                    "discretization",
                ),
                operation(
                    "check_invariants",
                    {
                        "input_references": ["fit.fit_id", "integral-1.integral_id"],
                        "invariant_revision": "scientific-verification.v1",
                    },
                    "invariants",
                ),
                operation(
                    "estimate_uncertainty",
                    {"evaluation_id": "integral-1.integral_id", "method_revision": "exact_rational_noise_free_v1"},
                    "uncertainty",
                ),
                operation(
                    "stage_result",
                    {
                        "run_id": "run.run_id",
                        "value_references": ["fit.fit_id", "integral-1.integral_id"],
                        "units": "g",
                        "tolerance": "0.00000001",
                        "evidence_ids": SCIENTIFIC_EVIDENCE,
                        "expected_version": "run_version",
                        "idempotency_key": "s01-stage",
                    },
                    "staged",
                    versioned=True,
                ),
                operation(
                    "commit_verification",
                    {"run_id": "run.run_id", "expected_version": "run_version", "idempotency_key": "s01-commit"},
                    "commit",
                    versioned=True,
                ),
                operation(
                    "publish_verification",
                    {"run_id": "run.run_id", "expected_version": "run_version", "idempotency_key": "s01-publish"},
                    "published",
                ),
            ]
        )
    else:
        raise ValueError(f"unsupported public fixture {case_id!r}")
    return entries


OPERATION_STORES = frozenset(item.store for case in ("D01", "F01", "S01") for item in calls(case))
# Exact declared output fields. This prevents argument strings that merely
# share a store prefix (for example ``observations.v1``) becoming accidental refs.
ROUTE_FIELDS = {
    "run": {"run_id", "version", "contract_revision", "case_id"},
    "manifest-0": {"schema_id", "schema_revision", "crosswalk_revision"},
    "schema": {"comparison_revision"},
    "page-0": {"records"}, "page-1": {"records"},
    "crosswalk-0": {"items"}, "crosswalk-1": {"items"},
    "accounts": {"items"}, "datasets": {"items"}, "documents": {"items"},
    "document-0": {"id"}, "document-1": {"id"},
    "diff-0": {"diff_id"}, "diff-1": {"diff_id"},
    "registry-0": {"id"}, "registry-1": {"id"},
    "candidates-0": {"items"}, "candidates-1": {"items"},
    "series-0": {"series_id"}, "series-1": {"series_id"},
    "profile": {"id"}, "cal-0": {"calibrated_series_id"}, "cal-1": {"calibrated_series_id"},
    "fit": {"fit_id"}, "integral-1": {"integral_id"},
    "fit-grid": {"observation_id"}, "cumulative-grid": {"observation_id"},
    "observations": {"validation_id"}, "residual-fit": {"residual_id"},
    "residual-integral": {"residual_id"}, "convergence": {"certificate_id"},
    "discretization": {"certificate_id"}, "invariants": {"certificate_id"},
    "uncertainty": {"uncertainty_id"},
}


def resolve(value: Any, context: dict[str, Any]) -> Any:
    from jdsl.ir.expr import _MISSING, resolve_path

    if isinstance(value, dict) and set(value) == {"$ref"}:
        value = value["$ref"]
    if isinstance(value, dict):
        return {key: resolve(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item, context) for item in value]
    if isinstance(value, str) and (
        value == "run_version" or any(value == key or value.startswith(key + ".") for key in context)
    ):
        resolved = resolve_path(value, context)
        if resolved is _MISSING:
            raise KeyError(f"unresolved public workflow lineage: {value}")
        return resolved
    return value


def observed(call: Any, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    envelope = call(tool, arguments)
    if not isinstance(envelope, dict) or envelope.get("status") != "ok" or not isinstance(envelope.get("result"), dict):
        raise ValueError(f"tool returned {envelope!r}")
    return envelope["result"]


def semantic_request(world: Any) -> str:
    spec = getattr(getattr(world, "host", None), "spec", None)
    if isinstance(spec, dict) and isinstance(spec.get("semantic_request"), str):
        return spec["semantic_request"]
    return SEMANTIC_REQUESTS[world.case_id]


def execute(world: Any, call: Any, infer: Any) -> dict[str, Any]:
    context: dict[str, Any] = {}
    operations = calls(world.case_id)
    request = semantic_request(world)
    for item in operations:
        if item.semantic:
            rows = context[item.semantic]["items"]
            selected = infer(request, rows)
            if not isinstance(selected, dict) or selected.get("error") or selected not in rows:
                raise ValueError("semantic selection did not identify an observed candidate")
            context["selected_index"] = rows.index(selected)
        context[item.store] = observed(call, item.tool, resolve(item.arguments, context))
        if item.versioned:
            context["run_version"] = context[item.store]["version"]
    expected_dispatches = sum(ROUTE_COUNTS[world.case_id].values()) - ROUTE_COUNTS[world.case_id]["infer"]
    if len(world.host.audit) != expected_dispatches:
        raise AssertionError("public route no longer matches its annotated operation counts")
    return context


def authored_tree(world: Any) -> Any:
    from jdsl import act, ref, root, seq, store, tool

    @tool(name="workflow_version", description="Record a host-observed CAS version")
    def version_envelope(version: int) -> dict[str, Any]:
        return {"version": version}

    nodes = []
    used: set[str] = set()
    version_source = None
    for item in calls(world.case_id):
        nodes.extend(item.tree(world.bindings(), version_source).children)
        used.add(item.tool)
        if item.versioned:
            version_source = f"{item.store}-version.version"
            nodes.append(store(
                act(version_envelope, version=ref(f"{item.store}.result.version")), f"{item.store}-version"
            ))
    used.add("workflow_version")
    tree = root(f"public-fixture-{world.case_id.lower()}").do(seq(*nodes))
    tree.contracts = {name: world.tool_contracts()[name] for name in sorted(used - {"workflow_version"})}
    from jdsl.package.manifest import ToolContract

    tree.contracts["workflow_version"] = ToolContract("workflow_version")
    tree.required_capabilities = sorted(used)
    return tree


def generated_source(case_id: str) -> str:
    return rf"""def run(inputs):
    context = {{}}

    def call(tool, arguments):
        envelope = tools.call(tool, arguments)
        if isinstance(envelope, dict) and set(envelope) == {{"error"}}:
            raise RuntimeError(envelope["error"])
        if not isinstance(envelope, dict) or envelope.get("status") != "ok":
            raise ValueError("tool returned " + repr(envelope))
        return envelope["result"]

    def resolve(value):
        import re
        missing = object()

        def path(expression):
            current = context
            tokens = re.findall(r"([^.\[\]]+)|\[([^\]]+)\]", expression)
            for field, index in tokens:
                if field:
                    if not isinstance(current, dict) or field not in current:
                        return missing
                    current = current[field]
                else:
                    key = index[1:] if index.startswith("$") else index
                    item = context.get(key, missing) if index.startswith("$") else int(index)
                    if item is missing or not isinstance(current, (list, tuple)):
                        return missing
                    if item < 0 or item >= len(current):
                        return missing
                    current = current[item]
            return current

        if isinstance(value, dict) and set(value) == {{"$ref"}}:
            value = value["$ref"]
        if isinstance(value, dict):
            return {{key: resolve(item) for key, item in value.items()}}
        if isinstance(value, list):
            return [resolve(item) for item in value]
        if isinstance(value, str) and (value == "run_version" or any(
                value == key or value.startswith(key + ".") for key in context)):
            resolved = path(value)
            if resolved is missing:
                raise ValueError("unresolved public lineage: " + value)
            return resolved
        return value

    def infer_at(request, candidates):
        selected = infer(request, candidates)
        if isinstance(selected, dict) and set(selected) == {{"error"}}:
            raise RuntimeError(selected["error"])
        if not isinstance(selected, dict) or selected not in candidates:
            raise ValueError("semantic selection was not observed")
        return candidates.index(selected)

    {_generated_body(case_id)}
    return {{"status": "complete", "schema": "jdsl.workflow_terminal.v1",
             "reason": "deterministic public fixture only", "state": {{}}}}
"""


def _generated_body(case_id: str) -> str:
    lines = []
    for item in calls(case_id):
        if item.semantic:
            selection = (
                f'infer_at(inputs.get("request") or {SEMANTIC_REQUESTS[case_id]!r}, '
                f'context[{item.semantic!r}]["items"])'
            )
            lines.append(f'context["selected_index"] = {selection}')
        lines.append(f"context[{item.store!r}] = call({item.tool!r}, resolve({item.arguments!r}))")
        if item.versioned:
            lines.append(f'context["run_version"] = context[{item.store!r}]["version"]')
    return "\n    ".join(lines)


__all__ = [
    "Operation",
    "calls",
    "execute",
    "ref",
    "generated_source",
    "resolve",
    "CONTRACT_REVISION",
    "TERMINAL",
    "SEMANTIC_REQUESTS",
    "semantic_request",
]
