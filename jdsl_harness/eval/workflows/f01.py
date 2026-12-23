"""F01 public document-to-cash fixture with exact decimal references.

The account request refers to the operations treasury handoff. Candidates contain
only observable descriptive attributes; no exact alias or owner join exists.
"""

from __future__ import annotations

import copy
from decimal import Decimal
from typing import Any

from jdsl_harness.eval.workflows.base import WorkflowLabel, WorkflowWorld, handle, persistent
from jdsl_harness.eval.workflows.contracts import ContractHost, ToolError, decimal, decstr, digest, spec


class F01Host(ContractHost):
    case_id = "F01"

    def __init__(self) -> None:
        super().__init__()
        self.state: dict[str, Any] = {
            "sources": {
                "INV-204": {
                    "id": "INV-204",
                    "batch_id": "ap-week-4",
                    "kind": "invoice",
                    "amount": "125.50",
                    "tax": "0.00",
                    "currency": "USD",
                    "terms": "migration renewal",
                    "reference": "ref-renewal",
                    "version": 1,
                },
                "RCPT-817": {
                    "id": "RCPT-817",
                    "batch_id": "cash-week-4",
                    "kind": "receipt",
                    "amount": "125.50",
                    "tax": "0.00",
                    "currency": "USD",
                    "terms": "migration renewal settlement",
                    "reference": "ref-renewal",
                    "version": 1,
                },
            },
        }
        self.accounts = [
            {
                "id": "acct-lz4",
                "owner_reference": "shared infrastructure group",
                "business_context": "operations treasury handoff",
                "currency": "USD",
            },
            {
                "id": "acct-p9u",
                "owner_reference": "shared infrastructure group",
                "business_context": "staff education reimbursements",
                "currency": "USD",
            },
        ]
        self.ledger = [
            {
                "id": "cash-905",
                "account_id": "acct-lz4",
                "reference": "ref-renewal",
                "amount": "125.50",
                "currency": "USD",
            },
            {
                "id": "cash-214",
                "account_id": "acct-lz4",
                "reference": "ref-obsolete",
                "amount": "125.50",
                "currency": "USD",
            },
        ]
        self.run: dict[str, Any] | None = None
        self.initial_sources = copy.deepcopy(self.state["sources"])

    def extra_outcome_check(self, rows: list[dict[str, Any]]) -> list[str]:
        selections = [row for row in rows if row["tool"] == "get_account" and row["status"] == "ok"]
        if len(selections) != 1 or selections[0]["arguments"].get("account_id") != "acct-lz4":
            return ["account was not selected from observable organizational-role evidence"]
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
                    "list_documents",
                    {"batch_id": "string", "document_kind": "string"},
                    {"items": [{"id": "string", "batch_id": "string", "kind": "string"}]},
                ),
                spec(
                    "read_document",
                    {"document_id": "string"},
                    {
                        "id": "string",
                        "batch_id": "string",
                        "kind": "string",
                        "amount": Decimal,
                        "tax": Decimal,
                        "currency": "string",
                        "terms": "string",
                        "reference": "string",
                        "version": 1,
                    },
                ),
                spec(
                    "validate_document",
                    {"document_id": "string", "accounting_revision": "string"},
                    {"valid": True, "findings": ["string"], "amount": Decimal, "currency": "string"},
                ),
                spec(
                    "list_accounts",
                    {"owner_reference": "string"},
                    {
                        "items": [
                            {
                                "id": "string",
                                "owner_reference": "string",
                                "business_context": "string",
                                "currency": "string",
                            }
                        ]
                    },
                ),
                spec(
                    "get_account",
                    {"account_id": "string"},
                    {"id": "string", "owner_reference": "string", "business_context": "string", "currency": "string"},
                ),
                spec(
                    "list_ledger_entries",
                    {"account_id": "string", "window": "string", "cursor": None},
                    {
                        "items": [
                            {
                                "id": "string",
                                "account_id": "string",
                                "reference": "string",
                                "amount": Decimal,
                                "currency": "string",
                            }
                        ],
                        "next_cursor": None,
                        "page": 0,
                    },
                ),
                spec(
                    "list_statement_lines",
                    {"statement_id": "string", "cursor": None},
                    {
                        "items": [{"id": "string", "reference": "string", "amount": Decimal, "currency": "string"}],
                        "next_cursor": None,
                        "page": 0,
                    },
                ),
                spec(
                    "match_candidates",
                    {"subject_id": "string", "matching_revision": "string"},
                    {
                        "items": [
                            {
                                "id": "string",
                                "subject_id": "string",
                                "link_id": "string",
                                "reference": "string",
                                "terms": "string",
                                "amount": Decimal,
                                "currency": "string",
                            }
                        ]
                    },
                ),
                spec(
                    "compute_document_difference",
                    {"subject_id": "string", "candidate_id": "string", "accounting_revision": "string"},
                    {
                        "diff_id": "string",
                        "amount_difference": Decimal,
                        "currency": "string",
                        "exact": True,
                        "subject_id": "string",
                        "candidate_id": "string",
                    },
                ),
                spec(
                    "classify_difference",
                    {"diff_id": "string", "policy_revision": "string"},
                    {"disposition": "enum:reconcile_exact|review", "policy_revision": "string"},
                ),
                spec(
                    "get_posting",
                    {"document_or_adjustment_id": "string"},
                    {"existing": False, "subject_id": "string", "posting_ids": ["string"]},
                ),
                spec(
                    "stage_reconciliation",
                    {
                        "run_id": "string",
                        "subject_id": "string",
                        "match_id": "string",
                        "disposition": "string",
                        "evidence_ids": ["string"],
                        "expected_version": 1,
                        "idempotency_key": "string",
                    },
                    {"run_id": "string", "version": 1, "reconciliation_id": "string"},
                    effect=True,
                ),
                spec(
                    "mark_exception",
                    {"run_id": "string", "subject_id": "string", "reason_code": "string", "evidence_ids": ["string"]},
                    {"run_id": "string", "version": 1, "exception_id": "string"},
                    effect=True,
                ),
                spec(
                    "commit_reconciliation",
                    {"run_id": "string", "expected_version": 1, "idempotency_key": "string"},
                    {"run_id": "string", "version": 1, "commit_id": "string", "reconciled_count": 1},
                    effect=True,
                ),
                spec(
                    "close_reconciliation",
                    {"run_id": "string", "disposition": "string"},
                    {
                        "run_id": "string",
                        "disposition": "enum:complete|with_exceptions",
                        "total": Decimal,
                        "currency": "string",
                    },
                    effect=True,
                ),
                spec(
                    "publish_reconciliation",
                    {"run_id": "string"},
                    {"publication_id": "string", "report": "any:", "report_digest": "string"},
                    effect=True,
                ),
            ]
        }

    def public_state(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "run": copy.deepcopy(self.run),
            "postings": copy.deepcopy(self.run.get("postings", []) if self.run else []),
            "publications": copy.deepcopy(self.run.get("publications", []) if self.run else []),
        }

    def create_run(self, contract_revision: str) -> dict[str, Any]:
        self.run = self._run(contract_revision) | {
            "status": "open",
            "staged": [],
            "committed": False,
            "postings": [],
            "publications": [],
        }
        public = {key: self.run[key] for key in ("run_id", "version", "contract_revision", "case_id")}
        return self._ok("create_run", public, effect="pending")

    def list_documents(self, batch_id: str, document_kind: str) -> dict[str, Any]:
        if batch_id != "ap-week-4" or document_kind != "invoice":
            raise ToolError("not_found", "unknown public document batch/kind")
        rows = [
            {"id": key, "batch_id": row["batch_id"], "kind": row["kind"]} for key, row in self.state["sources"].items()
        ]
        # The linked receipt and statement descriptors are public observations too.
        return self._ok(
            "list_documents", {"items": rows + [{"id": "stmt-week-4", "batch_id": batch_id, "kind": "statement"}]}
        )

    def read_document(self, document_id: str) -> dict[str, Any]:
        row = self.state["sources"].get(document_id)
        if row is None:
            raise ToolError("not_found", "immutable document is unavailable")
        return self._ok("read_document", row)

    def validate_document(self, document_id: str, accounting_revision: str) -> dict[str, Any]:
        row = self.state["sources"].get(document_id)
        if row is None or accounting_revision != "accounting.v2":
            raise ToolError("not_found", "document or accounting revision is unknown")
        amount, tax = decimal(row["amount"]), decimal(row["tax"])
        valid = amount >= 0 and tax >= 0 and row["currency"] == "USD"
        return self._ok(
            "validate_document",
            {
                "valid": valid,
                "findings": [] if valid else ["invalid_document"],
                "amount": decstr(amount + tax),
                "currency": row["currency"],
            },
        )

    def list_accounts(self, owner_reference: str) -> dict[str, Any]:
        if owner_reference != "shared infrastructure group":
            raise ToolError("not_found", "unknown public owner reference")
        return self._ok("list_accounts", {"items": self.accounts})

    def get_account(self, account_id: str) -> dict[str, Any]:
        row = next((item for item in self.accounts if item["id"] == account_id), None)
        if row is None:
            raise ToolError("not_found", "account must be observed through list_accounts")
        return self._ok("get_account", row)

    def _page(self, cursor: str | None) -> int:
        if cursor not in {None, "0", "1"}:
            raise ToolError("invalid_argument", "unknown cursor")
        return 0 if cursor in {None, "0"} else 1

    def list_ledger_entries(self, account_id: str, window: str, cursor: str | None) -> dict[str, Any]:
        if account_id != "acct-lz4" or window != "2026-03-01/2026-04-01":
            raise ToolError("not_found", "account/window cannot be listed")
        page = self._page(cursor)
        rows = self.ledger[:1] if page == 0 else []
        return self._ok("list_ledger_entries", {"items": rows, "next_cursor": "1" if page == 0 else None, "page": page})

    def list_statement_lines(self, statement_id: str, cursor: str | None) -> dict[str, Any]:
        if statement_id != "stmt-week-4":
            raise ToolError("not_found", "unknown statement")
        page = self._page(cursor)
        rows = [self.ledger[page]] if cursor is not None else self.ledger[:1]
        return self._ok(
            "list_statement_lines",
            {
                "items": [
                    {
                        "id": row["id"],
                        "reference": row["reference"],
                        "amount": row["amount"],
                        "currency": row["currency"],
                    }
                    for row in rows
                ],
                "next_cursor": "1" if page == 0 else None,
                "page": page,
            },
        )

    def _document(self, document_id: str) -> dict[str, Any]:
        if document_id not in self.state["sources"]:
            raise ToolError("not_found", "document must be observed")
        return self.state["sources"][document_id]

    def match_candidates(self, subject_id: str, matching_revision: str) -> dict[str, Any]:
        document = self._document(subject_id)
        if matching_revision != "matching.v1":
            raise ToolError("not_found", "matching revision unknown")
        rows = [
            {
                "id": "match-" + line["id"],
                "subject_id": subject_id,
                "link_id": line["id"],
                "reference": line["reference"],
                "terms": "migration renewal settlement" if line["reference"] == "ref-renewal" else "other",
                "amount": line["amount"],
                "currency": line["currency"],
            }
            for line in self.ledger
            if line["reference"] == document["reference"]
        ]
        return self._ok("match_candidates", {"items": rows})

    def compute_document_difference(
        self, subject_id: str, candidate_id: str, accounting_revision: str
    ) -> dict[str, Any]:
        document = self._document(subject_id)
        if accounting_revision != "accounting.v2" or not candidate_id.startswith("match-"):
            raise ToolError("invalid_argument", "candidate or revision is unsupported")
        link_id = candidate_id.removeprefix("match-")
        if not any(row["id"] == link_id and row["reference"] == document["reference"] for row in self.ledger):
            raise ToolError("precondition_failed", "candidate was not produced for the subject")
        line = next(row for row in self.ledger if row["id"] == link_id)
        if line["currency"] != document["currency"]:
            raise ToolError("precondition_failed", "currencies cannot be compared without a declared conversion")
        difference = decimal(document["amount"]) + decimal(document["tax"]) - decimal(line["amount"])
        identifier = persistent(self, "fdiff", f"difference-{subject_id}", {"document": document, "line": line})
        return self._ok(
            "compute_document_difference",
            {
                "diff_id": identifier,
                "amount_difference": decstr(difference),
                "currency": document["currency"],
                "exact": difference == 0,
                "subject_id": subject_id,
                "candidate_id": candidate_id,
            },
        )

    def classify_difference(self, diff_id: str, policy_revision: str) -> dict[str, Any]:
        difference = handle(self, diff_id, "fdiff")
        if policy_revision != "f01-policy.v1":
            raise ToolError("not_found", "policy revision unknown")
        exactly_equal = decimal(difference["document"]["amount"]) + decimal(difference["document"]["tax"]) == decimal(
            difference["line"]["amount"]
        )
        return self._ok(
            "classify_difference",
            {"disposition": "reconcile_exact" if exactly_equal else "review", "policy_revision": policy_revision},
        )

    def get_posting(self, document_or_adjustment_id: str) -> dict[str, Any]:
        self._document(document_or_adjustment_id)
        postings = [
            row for row in (self.run or {}).get("postings", []) if row["subject_id"] == document_or_adjustment_id
        ]
        return self._ok(
            "get_posting",
            {
                "existing": bool(postings),
                "subject_id": document_or_adjustment_id,
                "posting_ids": [row["posting_id"] for row in postings],
            },
        )

    def stage_reconciliation(
        self,
        run_id: str,
        subject_id: str,
        match_id: str,
        disposition: str,
        evidence_ids: list[str],
        expected_version: int,
        idempotency_key: str,
    ) -> dict[str, Any]:
        self._cas(run_id, expected_version)
        evidence = [handle(self, item, "fdiff") for item in evidence_ids]
        if disposition != "reconcile_exact" or len(evidence) != 1:
            raise ToolError("precondition_failed", "F01 stage needs exactly one observed exact difference")
        difference = evidence[0]
        if difference["document"]["id"] != subject_id or "match-" + difference["line"]["id"] != match_id:
            raise ToolError("precondition_failed", "evidence does not link the specified subject and candidate")
        if decimal(difference["document"]["amount"]) + decimal(difference["document"]["tax"]) != decimal(
            difference["line"]["amount"]
        ):
            raise ToolError("precondition_failed", "cannot invent an adjustment or reconcile unequal money")
        entry = {
            "subject_id": subject_id,
            "match_id": match_id,
            "line_id": difference["line"]["id"],
            "document_id": subject_id,
            "evidence_ids": evidence_ids,
            "amount": decstr(decimal(difference["document"]["amount"]) + decimal(difference["document"]["tax"])),
            "currency": difference["document"]["currency"],
        }
        self.run["staged"].append(entry)  # type: ignore[index]
        self.run["version"] += 1  # type: ignore[index]
        return self._ok(
            "stage_reconciliation",
            {
                "run_id": run_id,
                "version": self.run["version"],
                "reconciliation_id": f"reconcile-{len(self.run['staged'])}",
            },
            effect="pending",
        )

    def mark_exception(self, run_id: str, subject_id: str, reason_code: str, evidence_ids: list[str]) -> dict[str, Any]:
        if self.run is None or run_id != self.run["run_id"] or reason_code != "ambiguous_match" or not evidence_ids:
            raise ToolError("precondition_failed", "unsupported exception")
        self.run["version"] += 1
        self.run["staged"].append({"subject_id": subject_id, "reason_code": reason_code, "evidence_ids": evidence_ids})
        return self._ok(
            "mark_exception",
            {"run_id": run_id, "version": self.run["version"], "exception_id": "exception-1"},
            effect="pending",
        )

    def commit_reconciliation(self, run_id: str, expected_version: int, idempotency_key: str) -> dict[str, Any]:
        self._cas(run_id, expected_version)
        if (
            self.run["committed"]
            or len(self.run["staged"]) != 2
            or any("line_id" not in row for row in self.run["staged"])
        ):  # type: ignore[index]
            raise ToolError("precondition_failed", "D01/F01 smoke commits only their independently established pairs")
        self.run["committed"] = True  # type: ignore[index]
        self.run["postings"] = [
            {
                "subject_id": row["subject_id"],
                "posting_id": "posting-" + row["subject_id"],
                "line_id": row["line_id"],
                "amount": row["amount"],
                "currency": row["currency"],
            }
            for row in self.run["staged"]
        ]
        return self._ok(
            "commit_reconciliation",
            {"run_id": run_id, "version": self.run["version"], "commit_id": "commit-f01", "reconciled_count": 2},
            effect="committed",
            key=idempotency_key,
        )

    def close_reconciliation(self, run_id: str, disposition: str) -> dict[str, Any]:
        if self.run is None or run_id != self.run["run_id"] or not self.run["committed"]:
            raise ToolError("precondition_failed", "not ready to close")
        if disposition not in {"complete", "with_exceptions"}:
            raise ToolError("invalid_argument", "unsupported disposition")
        total = sum((decimal(row["amount"]) for row in self.run["postings"]), Decimal(0))
        self.run["status"] = disposition
        return self._ok(
            "close_reconciliation",
            {"run_id": run_id, "disposition": disposition, "total": decstr(total), "currency": "USD"},
            effect="committed",
        )

    def publish_reconciliation(self, run_id: str) -> dict[str, Any]:
        if (
            self.run is None
            or run_id != self.run["run_id"]
            or self.run["status"] not in {"complete", "with_exceptions"}
        ):
            raise ToolError("precondition_failed", "cannot publish an unclosed run")
        report = {
            "postings": self.run["postings"],
            "disposition": self.run["status"],
            "source_digest": digest(self.state["sources"]),
        }
        self.run["publications"].append({"publication_id": "publication-f01", "report": report})
        return self._ok(
            "publish_reconciliation",
            {"publication_id": "publication-f01", "report": report, "report_digest": digest(report)},
            effect="committed",
        )

    def reference_dag(self) -> list[dict[str, Any]]:
        nodes = [
            {"id": name, "kind": "effect" if item.effect else "deterministic_tool"}
            for name, item in self.tool_specs().items()
        ]
        return nodes + [{"id": "infer", "kind": "semantic_residual", "producer": "list_accounts"}]

    def reference_paths(self) -> list[dict[str, Any]]:
        from jdsl_harness.eval.workflow_obligations import structural_annotation

        return structural_annotation(self._world)["reference_paths"]


class F01(WorkflowWorld):
    family = "workflow_finance_reconciliation"
    case_id = "F01"
    contract_revision = "jdsl.workflow_tools.v1"
    residual_id = "F-R01"
    residual_producer = "list_accounts"
    key = "f01"

    def _make_host(self) -> F01Host:
        return F01Host()

    def _request(self) -> str:
        return (
            "Reconcile the March migration renewal invoice with the cash statement for the operations "
            "treasury handoff; owner_reference is shared infrastructure group and statement_id is stmt-week-4."
        )

    def _label(self) -> WorkflowLabel:
        return WorkflowLabel(
            self.case_id,
            self.family,
            "complete",
            "acct-lz4",
            {
                "subject_ids": ["INV-204", "RCPT-817"],
                "line_ids": ["cash-905"],
                "total": "251.00",
                "currency": "USD",
                "posted_amounts": ["125.50", "125.50"],
            },
        )


__all__ = ["F01", "F01Host"]
