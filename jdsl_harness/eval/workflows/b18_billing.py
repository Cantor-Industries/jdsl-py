"""Read-only reconciliation. Keep only aggregate usage for explicitly tagged B18 sessions."""

from decimal import Decimal

from .b18_tinker import MODELS


def reconcile(events, tagged):
    relevant = [e for e in events if e.get("session_id") in tagged and e.get("base_model") in MODELS]
    costs = [e.get("estimated_cost_usd") for e in relevant]
    amount = str(sum(Decimal(str(c)) for c in costs)) if costs and None not in costs else None
    return dict(tagged_sessions=len(tagged), priced_events=sum(c is not None for c in costs), estimated_usd=amount,
                billed_tokens=sum(e["event_info"].get("token_count", 0) for e in relevant))


async def tagged_sessions(client):
    """Return only owner session identifiers carrying the B18 experiment tag."""
    from tinker import types

    page = await client.get("/api/v1/sessions",
                            options={"params": {"limit": 8, "offset": 0, "access_scope": "owned"}},
                            cast_to=types.ListSessionsResponse)
    tagged = set()
    for sid in page.sessions:
        session = await client.get(f"/api/v1/sessions/{sid}", cast_to=types.GetSessionResponse)
        if "jdsl-b18" in (getattr(session, "tags", None) or []):
            tagged.add(sid)
    return tagged
