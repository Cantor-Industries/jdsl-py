"""Local manifest rehearsal only. Never authorizes requests or opens private paths."""

import hmac
from decimal import Decimal

from .public import digest, encode

REQUIRED = (
    "workflow_authorization",
    "independent_domain_review",
    "independent_checker_review",
    "independent_mutation_review",
    "independent_a4_review",
    "owner_roots",
    "isolation_evidence",
    "provider_revision",
    "tokenizer_revision",
    "measured_context",
    "prices",
    "call_cap",
    "spend_cap",
    "artifact_freeze",
    "roles",
    "review_decisions",
    "private_custody",
)


def unmet(manifest):
    return [k for k in REQUIRED if not manifest.get(k)]


def signature(data, key):
    return hmac.digest(key, encode(data).encode(), "sha256").hex()


def rehearse(manifest, artifacts, keys, ledger):
    if unmet(manifest):
        raise ValueError(unmet(manifest))
    data = dict(manifest)
    signatures = data.pop("workflow_authorization")
    roles = data["roles"]
    if set(roles) != {"owner", "supplier"} or len(set(roles.values())) != 2 or len(set(keys.values())) != 2:
        raise ValueError("role separation")
    for role in roles:
        if not keys.get(role) or not hmac.compare_digest(signature(data, keys[role]), signatures.get(role, "")):
            raise ValueError("workflow signature")
    if data.get("scope") != "synthetic-workflow-rehearsal":
        raise ValueError("cannot grant live authority")
    if len(artifacts) != 12 or data["artifact_freeze"] != digest(artifacts):
        raise ValueError("artifact freeze")
    if data["isolation_evidence"] != digest([artifacts[f + "A5"] for f in "DFS"]):
        raise ValueError("A5 isolation mismatch")
    costs = [Decimal(r["usd"]) for r in ledger]
    limit = Decimal(data["spend_cap"])
    if not limit.is_finite() or limit <= 0 or any(not c.is_finite() or c < 0 for c in costs):
        raise ValueError("invalid price")
    if len(costs) > data["call_cap"] or sum(costs) > limit:
        raise ValueError("over budget")
    return dict(status="synthetic_only", calls=len(costs), usd=str(sum(costs)), live=False)


def verify_owner_ledger(path, prices, call_cap, spend_cap):
    from jdsl_harness.eval.checkpoint import restore_records

    restored = restore_records(path, prices)
    records = [record for group in restored.values() for record in group]
    if any(record.estimated_cost_usd is None for record in records):
        raise ValueError("unknown spend")
    total = sum((Decimal(str(record.estimated_cost_usd)) for record in records), Decimal(0))
    limit = Decimal(str(spend_cap))
    if not limit.is_finite() or total > limit or sum(record.attempts for record in records) > call_cap:
        raise ValueError("workflow checkpoint exceeds authorized limits")
    return total


def phase_payload(document, roots, prices, attachments):
    """Bind synthetic workflow phases without invoking pilot credentials or registry."""
    from jdsl_harness.eval.live import approval_payload

    if document.get("scope") != "synthetic-workflow-rehearsal":
        raise ValueError("wrong scope")
    if len(roots) != 90 or len(set(roots)) != 90:
        raise ValueError("invalid synthetic roots")
    if set(attachments) != {"review", "isolation"}:
        raise ValueError("missing external proof")
    payload = approval_payload(document, roots, prices, attachments=attachments)
    payload["schema"] = "jdsl.workflow_rehearsal.v0.1"
    return payload
