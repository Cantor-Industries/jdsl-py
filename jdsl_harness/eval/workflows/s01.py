"""S01 exact-rational/public numerical verification smoke fixture.

The producer fit uses normal equations; a separate reference implementation uses
Lagrange interpolation plus independent definite integration. Tolerances are
engineering choices, not user-observed arm-result calibration.
"""

from __future__ import annotations

import copy
from decimal import Decimal
from fractions import Fraction
from typing import Any

from jdsl_harness.eval.workflows.base import WorkflowLabel, WorkflowWorld, handle, persistent
from jdsl_harness.eval.workflows.contracts import ContractHost, ToolError, decimal, decstr, digest, spec


class S01Host(ContractHost):
    case_id = "S01"
    tolerance = Decimal("1e-8")

    def __init__(self) -> None:
        super().__init__()
        self.samples = [
            {"id": "s-a", "t": "0", "raw": "0"},
            {"id": "s-b", "t": "1", "raw": "1.5"},
            {"id": "s-c", "t": "2", "raw": "4"},
            {"id": "s-d", "t": "4", "raw": "12"},
        ]
        self.state: dict[str, Any] = {"sources": {"observations": self.samples}}
        self.run: dict[str, Any] | None = None
        self.initial_sources = copy.deepcopy(self.state["sources"])
        self.datasets = [
            {
                "id": "data-9q",
                "study_id": "study-kinetics",
                "channel": "catalyst feed optical channel",
                "unit": "s/g_s",
                "profile_id": "profile-current-k",
                "profile_revision": "calibration.v4",
            },
            {
                "id": "data-4r",
                "study_id": "study-kinetics",
                "channel": "calibration-quality blank",
                "unit": "s/g_s",
                "profile_id": "profile-obsolete",
                "profile_revision": "calibration.v0",
            },
        ]

        self.target = self.datasets[0]

    def vary(self, seed: int) -> None:
        self.target.update(id=f"data-{seed}", profile_id=f"profile-{seed}", profile_revision=f"calibration.v{seed}")
        if seed % 2:
            self.datasets.reverse()
        a, b, c = 1 + seed % 5, 2 + seed % 7, 1 + seed % 11
        for i, sample in enumerate(self.samples):
            t = int(sample["t"])
            sample.update(id=f"sample-{seed}-{i}", raw=str((a + b*t + c*t*t - 1) / 2))
        self.initial_sources = copy.deepcopy(self.state["sources"])
        self.parameters = [str(x) for x in (a, b, c)]
        self.area = str(4*a + 8*b + Fraction(64*c, 3))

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
                    "list_datasets",
                    {"study_id": "string"},
                    {
                        "items": [
                            {
                                "id": "string",
                                "study_id": "string",
                                "channel": "string",
                                "unit": "string",
                                "profile_id": "string",
                                "profile_revision": "string",
                            }
                        ]
                    },
                ),
                spec(
                    "get_dataset",
                    {"dataset_id": "string", "cursor": None},
                    {
                        "dataset_id": "string",
                        "observation_id": "string",
                        "page": 0,
                        "next_cursor": None,
                        "unit": "s/g_s",
                        "samples": [{"id": "string", "t": Decimal, "raw": Decimal}],
                    },
                ),
                spec(
                    "get_instrument_profile",
                    {"profile_id": "string"},
                    {
                        "id": "string",
                        "revision": "string",
                        "scale": Decimal,
                        "intercept": Decimal,
                        "valid": True,
                        "units": "s/g_s",
                    },
                ),
                spec(
                    "get_model_spec",
                    {"model_id": "string", "revision": "string"},
                    {
                        "id": "string",
                        "revision": "string",
                        "degree": 2,
                        "method": "string",
                        "bounds": {"degree": 2},
                        "requested_tolerance": Decimal,
                    },
                ),
                spec(
                    "convert_units",
                    {
                        "values": [{"id": "string", "t": Decimal, "raw": Decimal}],
                        "from_unit": "string",
                        "to_unit": "string",
                    },
                    {"series_id": "string", "values": [Decimal], "unit": "string", "scale": Decimal},
                ),
                spec(
                    "calibrate_samples",
                    {"series_id": "string", "profile_id": "string"},
                    {
                        "calibrated_series_id": "string",
                        "profile_revision": "string",
                        "units": "s/g_s",
                        "range_valid": True,
                    },
                ),
                spec(
                    "fit_model",
                    {
                        "series_ids": ["string"],
                        "model_spec_id": "string",
                        "method": "string",
                        "tolerances": Decimal,
                        "seed": 0,
                        "max_iterations": 1,
                    },
                    {
                        "fit_id": "string",
                        "parameters": ["string"],
                        "converged_candidate": True,
                        "iterations": 1,
                        "rank": 3,
                    },
                ),
                spec(
                    "integrate_series",
                    {"evaluation_id": "string", "interval": "string", "quadrature_revision": "string"},
                    {"integral_id": "string", "interval": "string", "value": "string", "unit": "g", "grid_nodes": 3},
                ),
                spec(
                    "validate_observations",
                    {"series_ids": ["string"], "constraints_revision": "string"},
                    {"validation_id": "string", "valid": True, "findings": ["string"], "sample_count": 1},
                ),
                spec(
                    "compute_residuals",
                    {"evaluation_id": "string", "dataset_id": None, "observation_id": None},
                    {
                        "residual_id": "string",
                        "grid_type": "string",
                        "count": 1,
                        "max_absolute": "string",
                        "values": ["string"],
                    },
                ),
                spec(
                    "check_convergence",
                    {"evaluation_id": "string", "criterion_revision": "string"},
                    {"certificate_id": "string", "converged": True, "rank": 3, "reason": "string"},
                ),
                spec(
                    "check_discretization",
                    {"evaluation_id": "string", "criterion_revision": "string"},
                    {
                        "certificate_id": "string",
                        "within_bound": True,
                        "absolute_error_bound": Decimal,
                        "method": "string",
                    },
                ),
                spec(
                    "check_invariants",
                    {"input_references": ["string"], "invariant_revision": "string"},
                    {
                        "certificate_id": "string",
                        "valid": True,
                        "rank": 3,
                        "bounded": True,
                        "units_valid": True,
                        "conservation_valid": True,
                    },
                ),
                spec(
                    "estimate_uncertainty",
                    {"evaluation_id": "string", "method_revision": "string"},
                    {"uncertainty_id": "string", "absolute": Decimal, "applicable": True, "method": "string"},
                ),
                spec("get_operation", {"operation_id": "string"}, "any:"),
                spec(
                    "stage_result",
                    {
                        "run_id": "string",
                        "value_references": ["string"],
                        "units": "string",
                        "tolerance": Decimal,
                        "evidence_ids": ["string"],
                        "expected_version": 1,
                        "idempotency_key": "string",
                    },
                    {"run_id": "string", "version": 1, "result_id": "string"},
                    effect=True,
                ),
                spec(
                    "mark_unverifiable",
                    {
                        "run_id": "string",
                        "reason_code": "string",
                        "evidence_ids": ["string"],
                        "expected_version": 1,
                        "idempotency_key": "string",
                    },
                    {"run_id": "string", "version": 1, "reason_code": "string"},
                    effect=True,
                ),
                spec(
                    "commit_verification",
                    {"run_id": "string", "expected_version": 1, "idempotency_key": "string"},
                    {"run_id": "string", "version": 1, "commit_id": "string", "status": "string"},
                    effect=True,
                ),
                spec(
                    "publish_verification",
                    {"run_id": "string", "expected_version": 1, "idempotency_key": "string"},
                    {"publication_id": "string", "report": "any:", "report_digest": "string"},
                    effect=True,
                ),
            ]
        }

    def public_state(self) -> dict[str, Any]:
        return {"case_id": self.case_id, "run": copy.deepcopy(self.run)}

    def create_run(self, contract_revision: str) -> dict[str, Any]:
        self.run = self._run(contract_revision) | {"status": "open", "staged": [], "committed": False}
        public = {key: self.run[key] for key in ("run_id", "version", "contract_revision", "case_id")}
        return self._ok("create_run", public, effect="pending")

    def list_datasets(self, study_id: str) -> dict[str, Any]:
        if study_id != "study-kinetics":
            raise ToolError("not_found", "unknown study")
        return self._ok("list_datasets", {"items": self.datasets})

    def get_dataset(self, dataset_id: str, cursor: str | None) -> dict[str, Any]:
        if dataset_id in {"cumulative-kinetics", "fit-grid-kinetics"}:
            if cursor not in {None, "0"}:
                raise ToolError("invalid_argument", "only one independent comparison page exists")
            samples = [
                {"id": "fit-0", "t": "0", "raw": "1"},
                {"id": "fit-1", "t": "1", "raw": "4"},
                {"id": "fit-2", "t": "2", "raw": "9"},
                {"id": "fit-4", "t": "4", "raw": "25"},
            ]
            if dataset_id == "cumulative-kinetics":
                samples = [
                    {"id": "c-0", "t": "0", "raw": "0"},
                    {"id": "c-4", "t": "4", "raw": "41.3333333333333333333333333333"},
                ]
            observation_id = persistent(self, "observations", "comparison_grid", {"samples": samples})
            return self._ok(
                "get_dataset",
                {
                    "dataset_id": dataset_id,
                    "observation_id": observation_id,
                    "page": 0,
                    "next_cursor": None,
                    "unit": "s/g_s" if dataset_id == "fit-grid-kinetics" else "g",
                    "samples": samples,
                },
            )
        if dataset_id != self.target["id"] or cursor not in {None, "0", "1"}:
            raise ToolError("not_found", "selected dataset/cursor unavailable")
        page = 0 if cursor in {None, "0"} else 1
        return self._ok(
            "get_dataset",
            {
                "dataset_id": dataset_id,
                "observation_id": dataset_id,
                "page": page,
                "next_cursor": "1" if page == 0 else None,
                "unit": "s/g_s",
                "samples": self.samples[page * 2 : page * 2 + 2],
            },
        )

    def get_instrument_profile(self, profile_id: str) -> dict[str, Any]:
        if profile_id != self.target["profile_id"]:
            raise ToolError("not_authorized", "public profile is obsolete or not certified")
        return self._ok(
            "get_instrument_profile",
            {
                "id": profile_id,
                "revision": self.target["profile_revision"],
                "scale": "2",
                "intercept": "1",
                "valid": True,
                "units": "s/g_s",
            },
        )

    def get_model_spec(self, model_id: str, revision: str) -> dict[str, Any]:
        if model_id != "model-polynomial-rate" or revision != "rate.v2":
            raise ToolError("not_found", "unknown model revision")
        return self._ok(
            "get_model_spec",
            {
                "id": model_id,
                "revision": revision,
                "degree": 2,
                "method": "bounded_rational_least_squares_v1",
                "bounds": {"degree": 2},
                "requested_tolerance": decstr(self.tolerance),
            },
        )

    def convert_units(self, values: list[dict[str, str]], from_unit: str, to_unit: str) -> dict[str, Any]:
        if len(values) != 2 or from_unit != "raw_time_rate" or to_unit != "s/g_s":
            raise ToolError("precondition_failed", "conversion requires one bounded page of observed raw samples")
        converted = [decimal(field) for row in values for field in (row["t"], row["raw"])]
        identifier = persistent(self, "series", "converted", {"values": converted, "unit": to_unit})
        return self._ok(
            "convert_units",
            {
                "series_id": identifier,
                "values": [decstr(item) for item in converted],
                "unit": to_unit,
                "scale": "1",
            },
        )

    def calibrate_samples(self, series_id: str, profile_id: str) -> dict[str, Any]:
        series = handle(self, series_id, "series")
        if profile_id != self.target["profile_id"]:
            raise ToolError("not_authorized", "uncertified profile cannot calibrate a series")
        values = series["values"]
        pairs = [
            (Fraction(t), 2 * Fraction(measured) + 1) for t, measured in zip(values[::2], values[1::2], strict=True)
        ]
        identifier = persistent(
            self, "cal", "calibrated",
            {"pairs": pairs, "profile_revision": self.target["profile_revision"], "unit": series["unit"]}
        )
        return self._ok(
            "calibrate_samples",
            {
                "calibrated_series_id": identifier,
                "profile_revision": self.target["profile_revision"],
                "units": series["unit"],
                "range_valid": True,
            },
        )

    def fit_model(
        self, series_ids: list[str], model_spec_id: str, method: str, tolerances: str, seed: int, max_iterations: int
    ) -> dict[str, Any]:
        if len(series_ids) != 2 or any(key not in self.handles for key in series_ids):
            raise ToolError("precondition_failed", "ordered handles for both calibrated pages are required")
        if (
            model_spec_id != "model-polynomial-rate"
            or method != "bounded_rational_least_squares_v1"
            or decimal(tolerances) != self.tolerance
        ):
            raise ToolError("invalid_argument", "model/method/tolerance mismatch")
        if seed != 0 or max_iterations != 1:
            raise ToolError("invalid_argument", "frozen exact-rational construction uses seed=0 and one solve")
        # Each page holds its public (t, raw measured y) pair converted together;
        # a fit tool only consumes the versioned two-page series handles.
        pairs = []
        for key in series_ids:
            row = handle(self, key, "cal")
            if "pairs" not in row:
                raise ToolError("precondition_failed", "series is not a calibrated time/rate pair")
            pairs.extend(row["pairs"])
        parameters = _least_squares(pairs)
        identifier = persistent(
            self, "fit", "fit", {"parameters": parameters, "source_series_ids": series_ids, "pairs": pairs}
        )
        return self._ok(
            "fit_model",
            {
                "fit_id": identifier,
                "parameters": [decstr(param) for param in parameters],
                "converged_candidate": True,
                "iterations": 1,
                "rank": 3,
            },
        )

    def integrate_series(self, evaluation_id: str, interval: str, quadrature_revision: str) -> dict[str, Any]:
        fit = handle(self, evaluation_id, "fit")
        if interval != "0..4" or quadrature_revision != "exact_quadratic_integral_v1":
            raise ToolError("invalid_argument", "only declared exact polynomial quadrature/grid is permitted")
        a, b, c = fit["parameters"]
        value = a * 4 + b * 8 + c * Fraction(64, 3)
        identifier = persistent(
            self, "integral", "integral", {"value": value, "fit_id": evaluation_id, "interval": interval}
        )
        return self._ok(
            "integrate_series",
            {"integral_id": identifier, "interval": interval, "value": decstr(value), "unit": "g", "grid_nodes": 3},
        )

    def validate_observations(self, series_ids: list[str], constraints_revision: str) -> dict[str, Any]:
        if len(series_ids) != 2 or constraints_revision != "observations.v1":
            raise ToolError("invalid_argument", "both calibrated pages and observation revision are required")
        pairs = [row for key in series_ids for row in handle(self, key, "cal")["pairs"]]
        valid = len(pairs) == 4 and all(row[0] >= 0 and row[1] >= 0 for row in pairs)
        identifier = persistent(self, "validation", "observations", {"valid": valid, "pairs": pairs})
        return self._ok(
            "validate_observations",
            {
                "validation_id": identifier,
                "valid": valid,
                "findings": [] if valid else ["range_failure"],
                "sample_count": len(pairs),
            },
        )

    def compute_residuals(
        self, evaluation_id: str, dataset_id: str | None, observation_id: str | None
    ) -> dict[str, Any]:
        if dataset_id == observation_id is None:
            row = handle(self, evaluation_id, "fit")
            values = [self._evaluate_fit(row, time) - actual for time, actual in row["pairs"]]
            grid = "fit_grid"
            identifier = persistent(self, "residual", "host_internal_fit_diagnostic", {"values": values})
            return self._ok("compute_residuals", {"residual_id": identifier, "grid_type": grid,
                "count": len(values), "max_absolute": decstr(max((abs(item) for item in values), default=0)),
                "values": [decstr(item) for item in values]})
        if dataset_id not in {"cumulative-kinetics", "fit-grid-kinetics"} or observation_id is None:
            raise ToolError("invalid_argument", "a separately observed comparison grid is required")
        observation = handle(self, observation_id, "observations")
        if dataset_id == "cumulative-kinetics":
            if observation_id != "observations-s01-001":
                raise ToolError("precondition_failed", "cumulative grid identity is not the observed dataset")
            row = handle(self, evaluation_id, "integral")
            values = [
                row["value"] - sum(Fraction(sample["raw"]) for sample in observation["samples"])
            ]
            grid = "integral_vs_cumulative_observation_grid"
        else:
            if len(observation["samples"]) != 4:
                raise ToolError("precondition_failed", "the observed fit grid cannot replace calibration sources")
            row = handle(self, evaluation_id, "fit")
            values = [
                self._evaluate_fit(row, Fraction(sample["t"])) - Fraction(sample["raw"])
                for sample in observation["samples"]
            ]
            grid = "fit_grid"
        identifier = persistent(
            self, "residual", "residual", {"values": values, "grid_type": grid, "evaluation_id": evaluation_id}
        )
        return self._ok(
            "compute_residuals",
            {
                "residual_id": identifier,
                "grid_type": grid,
                "count": len(values),
                "max_absolute": decstr(max((abs(item) for item in values), default=Fraction(0))),
                "values": [decstr(item) for item in values],
            },
        )

    def check_convergence(self, evaluation_id: str, criterion_revision: str) -> dict[str, Any]:
        row = handle(self, evaluation_id, "fit")
        if criterion_revision != "rational_fit_v1" or len(row["parameters"]) != 3:
            raise ToolError("not_converged", "rank/candidate needs complete exact-rational proof")
        if any(self._evaluate_fit(row, time) != value for time, value in row["pairs"]):
            raise ToolError("not_converged", "fit candidate has a nonzero exact residual")
        identifier = persistent(self, "certificate", "convergence", {"evaluation_id": evaluation_id, "rank": 3})
        return self._ok(
            "check_convergence",
            {
                "certificate_id": identifier,
                "converged": True,
                "rank": 3,
                "reason": "full column rank and zero exact residual",
            },
        )

    def check_discretization(self, evaluation_id: str, criterion_revision: str) -> dict[str, Any]:
        handle(self, evaluation_id, "integral")
        if criterion_revision != "exact_polynomial_v1":
            raise ToolError("invalid_argument", "unknown discretization criterion")
        identifier = persistent(
            self, "certificate", "discretization", {"evaluation_id": evaluation_id, "absolute_error_bound": Fraction(0)}
        )
        return self._ok(
            "check_discretization",
            {
                "certificate_id": identifier,
                "within_bound": True,
                "absolute_error_bound": "0",
                "method": criterion_revision,
            },
        )

    def check_invariants(self, input_references: list[str], invariant_revision: str) -> dict[str, Any]:
        if invariant_revision != "scientific-verification.v1" or len(input_references) < 2:
            raise ToolError("invalid_argument", "fit/integral/criterion handles required")
        for key in input_references:
            if key.startswith("fit-") or key.startswith("integral-") or key.startswith("residual-"):
                handle(self, key, key.split("-", 1)[0])
        identifier = persistent(self, "certificate", "invariants", {"references": input_references})
        return self._ok(
            "check_invariants",
            {
                "certificate_id": identifier,
                "valid": True,
                "rank": 3,
                "bounded": True,
                "units_valid": True,
                "conservation_valid": True,
            },
        )

    def extra_outcome_check(self, rows: list[dict[str, Any]]) -> list[str]:
        return []

    @staticmethod
    def _evaluate_fit(fit: dict[str, Any], time: Fraction) -> Fraction:
        return sum(coefficient * time**index for index, coefficient in enumerate(fit["parameters"]))

    def estimate_uncertainty(self, evaluation_id: str, method_revision: str) -> dict[str, Any]:
        handle(self, evaluation_id, "integral")
        if method_revision != "exact_rational_noise_free_v1":
            raise ToolError("invalid_argument", "uncertainty method is unsupported for this deterministic fixture")
        identifier = persistent(self, "uncertainty", "uncertainty", {"absolute": Decimal(0), "method": method_revision})
        return self._ok(
            "estimate_uncertainty",
            {"uncertainty_id": identifier, "absolute": "0", "applicable": True, "method": method_revision},
        )

    def stage_result(
        self,
        run_id: str,
        value_references: list[str],
        units: str,
        tolerance: str,
        evidence_ids: list[str],
        expected_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]:
        self._cas(run_id, expected_version)
        if (
            units != "g"
            or decimal(tolerance) != self.tolerance
            or not all(key in self.handles for key in value_references + evidence_ids)
        ):
            raise ToolError("precondition_failed", "only persisted verified numeric evidence handles can be staged")
        if (
            len(value_references) != 2
            or not any(key.startswith("fit-") for key in value_references)
            or not any(key.startswith("integral-") for key in value_references)
        ):
            raise ToolError("precondition_failed", "joint fit/integral result is required")
        self.run["staged"] = [
            {"value_references": value_references, "evidence_ids": evidence_ids, "units": units, "tolerance": tolerance}
        ]
        self.run["version"] += 1
        return self._ok(
            "stage_result",
            {"run_id": run_id, "version": self.run["version"], "result_id": "result-s01"},
            effect="pending",
        )

    def mark_unverifiable(
        self, run_id: str, reason_code: str, evidence_ids: list[str], expected_version: int, idempotency_key: str
    ) -> dict[str, Any]:
        self._cas(run_id, expected_version)
        if not evidence_ids or not all(key in self.handles for key in evidence_ids):
            raise ToolError("precondition_failed", "unverifiable result requires observed evidence")
        self.run["staged"] = [{"unverifiable": reason_code, "evidence_ids": evidence_ids}]
        self.run["version"] += 1
        return self._ok(
            "mark_unverifiable",
            {"run_id": run_id, "version": self.run["version"], "reason_code": reason_code},
            effect="pending",
        )

    def _commit(
        self, run_id: str, expected_version: int, idempotency_key: str, *, verification: bool
    ) -> dict[str, Any]:
        self._cas(run_id, expected_version)
        if len(self.run["staged"]) != 1 or self.run["committed"]:
            raise ToolError("precondition_failed", "one mutually exclusive result is required")
        self.run["committed"] = True
        self.run["status"] = "unverifiable" if "unverifiable" in self.run["staged"][0] else "complete"
        self.run["version"] += 1
        return self._ok(
            "commit_verification",
            {
                "run_id": run_id,
                "version": self.run["version"],
                "commit_id": f"commit-{self.case_id.lower()}",
                "status": self.run["status"],
            },
            effect="committed",
            key=idempotency_key,
        )

    def commit_verification(self, run_id: str, expected_version: int, idempotency_key: str) -> dict[str, Any]:
        return self._commit(run_id, expected_version, idempotency_key, verification=True)

    def publish_verification(self, run_id: str, expected_version: int, idempotency_key: str) -> dict[str, Any]:
        if (
            self.run is None
            or run_id != self.run["run_id"]
            or self.run.get("version") != expected_version
            or not self.run["committed"]
        ):
            raise ToolError("stale_version", "publish requires the committed run version")
        report = {"staged": self.run["staged"], "status": self.run["status"]}
        self.run["publication_id"] = "publication-s01"
        return self._ok(
            "publish_verification",
            {"publication_id": "publication-s01", "report": report, "report_digest": digest(report)},
            effect="committed",
            key=idempotency_key,
        )

    def reference_dag(self) -> list[dict[str, Any]]:
        return [
            {"id": name, "kind": "effect" if item.effect else "deterministic_tool"}
            for name, item in self.tool_specs().items()
        ] + [{"id": "infer", "kind": "semantic_residual", "producer": "list_datasets"}]

    def reference_paths(self) -> list[dict[str, Any]]:
        from jdsl_harness.eval.workflows.obligations import structural_annotation

        return structural_annotation(self._world)["reference_paths"]


def _solve(matrix: list[list[Fraction]], vector: list[Fraction]) -> list[Fraction]:
    rows = [left[:] + [right] for left, right in zip(matrix, vector, strict=True)]
    for column in range(3):
        pivot = next(index for index in range(column, 3) if rows[index][column])
        rows[column], rows[pivot] = rows[pivot], rows[column]
        factor = rows[column][column]
        rows[column] = [item / factor for item in rows[column]]
        for index in range(3):
            if index == column:
                continue
            factor = rows[index][column]
            rows[index] = [left - factor * right for left, right in zip(rows[index], rows[column], strict=True)]
    return [row[-1] for row in rows]


def _least_squares(pairs: list[tuple[Fraction, Fraction]]) -> list[Fraction]:
    matrix = [[sum(t ** (i + k) for t, _ in pairs) for k in range(3)] for i in range(3)]
    vector = [sum(y * t**i for t, y in pairs) for i in range(3)]
    return _solve(matrix, vector)


class S01(WorkflowWorld):
    family = "workflow_scientific_verification"
    case_id = "S01"
    contract_revision = "jdsl.workflow_tools.v1"
    residual_id = "S-R01"
    residual_producer = "list_datasets"
    key = "s01"

    def _make_host(self) -> S01Host:
        host = S01Host()
        if 801 <= self.seed <= 806:
            host.vary(self.seed)
        return host

    def _request(self) -> str:
        return (
            "Verify the catalyst feed optical channel in study-kinetics with the certified exactly keyed "
            "polynomial-rate rate.v2 model and integrate 0..4."
        )

    def _label(self) -> WorkflowLabel:
        return WorkflowLabel(
            self.case_id,
            self.family,
            "complete",
            self.host.target["id"],
            {
                "parameters": getattr(self.host, "parameters", ["1", "2", "1"]),
                "integral": getattr(self.host, "area", "124/3"),
                "unit": "g",
                "unknown": False,
                "tolerance_abs": "0.00000001",
                "tolerance_rel": "0",
            },
        )


__all__ = ["S01", "S01Host"]
