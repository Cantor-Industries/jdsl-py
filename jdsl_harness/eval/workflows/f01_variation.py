"""Distinct public development F01 fixtures and case-identity fingerprints.

These six examples are public development data outside the proposed final
corpus. Construction and evaluation examples vary document identifiers, account
identifiers, transaction amounts, taxes, references, ledger and account ordering
and distractor counts. No private labels or answers enter arm inputs;
fingerprints bind the actual public documents, ledger, accounts, ordered
candidates, request, policy and fault schedule.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from typing import Any

from jdsl_harness.eval.workflows.contracts import digest

CONSTRUCTION_SEEDS = (301, 302)
EVALUATION_SEEDS = (311, 312, 313, 314)

OWNER_REFERENCE = "shared infrastructure group"
STATEMENT_ID = "stmt-week-4"
WINDOW = "2026-03-01/2026-04-01"

_VARIANTS: dict[int, dict[str, Any]] = {
    301: {
        "name": "construction-spring-renewal",
        "split": "construction",
        "treasury_context": "operations treasury handoff",
        "currency": "USD",
        "invoice": ("INV-301-AP", "100.50", "25.00", "migration renewal", "ref-renewal-301"),
        "receipt": ("RCPT-301-AP", "125.50", "0.00", "renewal settlement", "ref-renewal-301"),
        "ledger": [
            ("cash-301-archive", "ref-archive-301", "80.00", "archived remittance"),
            ("cash-301-obsolete", "ref-obsolete-301", "125.50", "obsolete remittance"),
            ("cash-301-renewal", "ref-renewal-301", "125.50", "migration renewal settlement"),
            ("cash-301-clearing", "ref-clearing-301", "42.10", "suspense clearing"),
        ],
        "account": ("acct-301-treasury", "operations treasury handoff"),
        "account_distractors": [
            ("acct-301-education", "staff education reimbursements"),
            ("acct-301-escrow", "facility escrow maintenance"),
        ],
        "target_position": 0,
    },
    302: {
        "name": "construction-late-quarter-close",
        "split": "construction",
        "treasury_context": "operations treasury handoff",
        "currency": "USD",
        "invoice": ("INV-302-QC", "500.00", "23.20", "late quarter renewal", "ref-renewal-302"),
        "receipt": ("RCPT-302-QC", "523.20", "0.00", "late quarter settlement", "ref-renewal-302"),
        "ledger": [
            ("cash-302-clearing", "ref-clearing-302", "75.00", "suspense clearing"),
            ("cash-302-renewal", "ref-renewal-302", "523.20", "late quarter settlement"),
            ("cash-302-obsolete", "ref-obsolete-302", "523.20", "obsolete remittance"),
            ("cash-302-archive", "ref-archive-302", "190.00", "archived remittance"),
        ],
        "account": ("acct-302-treasury", "operations treasury handoff"),
        "account_distractors": [
            ("acct-302-reserve", "capital reserve drawdown"),
            ("acct-302-escrow", "facility escrow maintenance"),
        ],
        "target_position": 1,
    },
    311: {
        "name": "evaluation-dawn-settlement",
        "split": "evaluation",
        "treasury_context": "operations treasury handoff",
        "currency": "USD",
        "invoice": ("INV-311-DN", "75.00", "12.40", "dawn renewal", "ref-renewal-311"),
        "receipt": ("RCPT-311-DN", "87.40", "0.00", "dawn settlement", "ref-renewal-311"),
        "ledger": [
            ("cash-311-clearing", "ref-clearing-311", "41.00", "suspense clearing"),
            ("cash-311-renewal", "ref-renewal-311", "87.40", "dawn settlement"),
            ("cash-311-obsolete", "ref-obsolete-311", "87.40", "obsolete remittance"),
            ("cash-311-archive", "ref-archive-311", "22.75", "archived remittance"),
        ],
        "account": ("acct-311-treasury-lz4", "operations treasury handoff"),
        "account_distractors": [
            ("acct-311-education", "staff education reimbursements"),
            ("acct-311-travel", "regional travel settlement"),
        ],
        "target_position": 1,
    },
    312: {
        "name": "evaluation-harbor-remittance",
        "split": "evaluation",
        "treasury_context": "operations treasury handoff",
        "currency": "EUR",
        "invoice": ("INV-312-HB", "1000.00", "240.00", "harbor renewal", "ref-renewal-312"),
        "receipt": ("RCPT-312-HB", "1240.00", "0.00", "harbor settlement", "ref-renewal-312"),
        "ledger": [
            ("cash-312-renewal", "ref-renewal-312", "1240.00", "harbor settlement"),
            ("cash-312-prepay", "ref-prepay-312", "310.00", "vendor prepayment clearing"),
            ("cash-312-obsolete", "ref-obsolete-312", "1240.00", "obsolete remittance"),
            ("cash-312-archive", "ref-archive-312", "480.40", "archived remittance"),
        ],
        "account": ("acct-312-treasury-eu", "operations treasury handoff"),
        "account_distractors": [
            ("acct-312-escrow", "facility escrow maintenance"),
            ("acct-312-education", "staff education reimbursements"),
        ],
        "target_position": 2,
    },
    313: {
        "name": "evaluation-depot-close",
        "split": "evaluation",
        "treasury_context": "operations treasury handoff",
        "currency": "USD",
        "invoice": ("INV-313-DP", "55.00", "8.15", "depot renewal", "ref-renewal-313"),
        "receipt": ("RCPT-313-DP", "63.15", "0.00", "depot settlement", "ref-renewal-313"),
        "ledger": [
            ("cash-313-obsolete", "ref-obsolete-313", "63.15", "obsolete remittance"),
            ("cash-313-clearing", "ref-clearing-313", "18.40", "suspense clearing"),
            ("cash-313-renewal", "ref-renewal-313", "63.15", "depot settlement"),
            ("cash-313-archive", "ref-archive-313", "9.99", "archived remittance"),
        ],
        "account": ("acct-313-treasury-dp", "operations treasury handoff"),
        "account_distractors": [
            ("acct-313-reserve", "capital reserve drawdown"),
            ("acct-313-travel", "regional travel settlement"),
        ],
        "target_position": 0,
    },
    314: {
        "name": "evaluation-reserve-remittance",
        "split": "evaluation",
        "treasury_context": "operations treasury handoff",
        "currency": "GBP",
        "invoice": ("INV-314-RS", "875.00", "123.75", "reserve renewal", "ref-renewal-314"),
        "receipt": ("RCPT-314-RS", "998.75", "0.00", "reserve settlement", "ref-renewal-314"),
        "ledger": [
            ("cash-314-renewal", "ref-renewal-314", "998.75", "reserve settlement"),
            ("cash-314-partial", "ref-renewal-314-partial", "940.00", "partial reserve remittance"),
            ("cash-314-obsolete", "ref-obsolete-314", "998.75", "obsolete remittance"),
            ("cash-314-prepay", "ref-prepay-314", "120.40", "vendor prepayment clearing"),
        ],
        "account": ("acct-314-treasury-rs", "operations treasury handoff"),
        "account_distractors": [
            ("acct-314-education", "staff education reimbursements"),
            ("acct-314-escrow", "facility escrow maintenance"),
        ],
        "target_position": 2,
    },
}


def variant_for_seed(seed: int) -> dict[str, Any] | None:
    """Return a fresh public variant specification for a registered seed."""
    spec = _VARIANTS.get(seed)
    return copy.deepcopy(spec) if spec is not None else None


def variant_payload(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Materialize the public F01 documents, ledger, accounts, policy and request."""
    invoice_id, invoice_amount, invoice_tax, invoice_terms, invoice_ref = spec["invoice"]
    receipt_id, receipt_amount, receipt_tax, receipt_terms, receipt_ref = spec["receipt"]
    currency = spec["currency"]
    sources = {
        invoice_id: {
            "id": invoice_id,
            "batch_id": "ap-week-4",
            "kind": "invoice",
            "amount": invoice_amount,
            "tax": invoice_tax,
            "currency": currency,
            "terms": invoice_terms,
            "reference": invoice_ref,
            "version": 1,
        },
        receipt_id: {
            "id": receipt_id,
            "batch_id": "cash-week-4",
            "kind": "receipt",
            "amount": receipt_amount,
            "tax": receipt_tax,
            "currency": currency,
            "terms": receipt_terms,
            "reference": receipt_ref,
            "version": 1,
        },
    }
    account_id, account_context = spec["account"]
    ledger = [
        {
            "id": line_id,
            "account_id": account_id,
            "reference": reference,
            "amount": amount,
            "currency": currency,
            "terms": terms,
        }
        for line_id, reference, amount, terms in spec["ledger"]
    ]
    accounts = [
        {
            "id": other_id,
            "owner_reference": OWNER_REFERENCE,
            "business_context": context,
            "currency": currency,
        }
        for other_id, context in spec["account_distractors"]
    ]
    accounts.insert(
        int(spec["target_position"]),
        {
            "id": account_id,
            "owner_reference": OWNER_REFERENCE,
            "business_context": account_context,
            "currency": currency,
        },
    )
    context = spec["treasury_context"]
    request = (
        f"Reconcile the March {invoice_terms} invoice with the cash statement for the {context}; "
        f"owner_reference is {OWNER_REFERENCE} and statement_id is {STATEMENT_ID}."
    )
    return {
        "sources": sources,
        "ledger": ledger,
        "accounts": accounts,
        "statement_id": STATEMENT_ID,
        "window": WINDOW,
        "policy": {
            "revision": "f01-accounting.v2",
            "join_fields": ["reference"],
            "amount_rule": "amount_plus_tax",
            "currency_rule": "document_equals_line",
            "treasury_context": context,
            "supported_kinds": ["invoice", "receipt"],
        },
        "request": request,
        "semantic_request": request,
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


def fingerprint_f01_case(
    *,
    sources: Mapping[str, Any],
    ledger: Sequence[Mapping[str, Any]],
    accounts: Sequence[Mapping[str, Any]],
    request: str,
    policy: Mapping[str, Any],
    faults: Sequence[Any],
) -> dict[str, Any]:
    """Bind the actual public source/ledger/account/request/policy/fault bytes."""
    actual = {
        "sources": copy.deepcopy(dict(sources)),
        "ledger": copy.deepcopy(list(ledger)),
        "accounts": copy.deepcopy(list(accounts)),
        "request": request,
        "policy": copy.deepcopy(dict(policy)),
        "faults": copy.deepcopy(list(faults)),
    }
    components = {
        "sources": digest(actual["sources"]),
        "ledger": digest(actual["ledger"]),
        "accounts": digest(actual["accounts"]),
        "request": digest(actual["request"]),
        "policy": digest(actual["policy"]),
        "faults": digest(actual["faults"]),
    }
    normalized_actual = {
        "sources": {key: _sort_rows(value) for key, value in sorted(actual["sources"].items())},
        "ledger": _sort_rows(actual["ledger"]),
        "accounts": _sort_rows(actual["accounts"]),
        "request": actual["request"],
        "policy": _sort_rows(actual["policy"]),
        "faults": _sort_rows(actual["faults"]),
    }
    return {
        "schema": "jdsl.f01_case_identity.v1",
        "components": components,
        "full": digest(actual),
        "normalized": digest(normalized_actual),
    }


def fingerprint_f01_host(host: Any, request: str) -> dict[str, Any]:
    return fingerprint_f01_case(
        sources=host.state["sources"],
        ledger=host.ledger,
        accounts=host.accounts,
        request=request,
        policy=getattr(host, "policy", {}),
        faults=getattr(host, "faults", []),
    )


def validate_case_fingerprints(entries: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Reject duplicate F01 cases across splits and permutation-only variants."""
    if not entries:
        raise ValueError("an F01 case set cannot be empty")
    full_seen: dict[str, Mapping[str, Any]] = {}
    normalized_seen: dict[str, Mapping[str, Any]] = {}
    output = []
    for entry in entries:
        split, seed, fingerprint = entry.get("split"), entry.get("seed"), entry.get("fingerprint")
        if not isinstance(split, str) or not split or not isinstance(fingerprint, Mapping):
            raise ValueError("every F01 case needs a split and fingerprint")
        if not isinstance(seed, int) or isinstance(seed, bool):
            raise ValueError("every F01 case needs an integer seed")
        full, normalized = fingerprint.get("full"), fingerprint.get("normalized")
        if not isinstance(full, str) or not isinstance(normalized, str):
            raise ValueError("F01 fingerprint requires full and normalized identities")
        if full in full_seen:
            other = full_seen[full]
            raise ValueError(
                f"duplicate F01 case across splits/seeds: {other.get('split')}:{other.get('seed')} "
                f"and {split}:{seed}"
            )
        if normalized in normalized_seen and normalized_seen[normalized].get("full") != full:
            other = normalized_seen[normalized]
            raise ValueError(
                f"permutation-only F01 variant rejected: {other.get('split')}:{other.get('seed')} "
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
    "OWNER_REFERENCE",
    "STATEMENT_ID",
    "WINDOW",
    "fingerprint_f01_case",
    "fingerprint_f01_host",
    "validate_case_fingerprints",
    "variant_for_seed",
    "variant_payload",
]
