"""B09 T2: a production effect-policy supplier.

B09's `EffectAuthority` was benchmark configuration: one hardcoded world shape
(`cancel_order` on a pending order) living in the evaluation tier. It could not
express a real operator's policy, and a production run had nothing to point at.

`jdsl_harness.policy` supplies one. The properties pinned here are the ones that
make it an authority rather than a suggestion:

* policy is data (guard expressions over host state), never code;
* authority comes from the operator's file, never from the package;
* absent and malformed fail closed -- an unreadable policy is never "allow all";
* preconditions read a fresh snapshot, so a stale claim cannot satisfy them.

No network, no credentials. This is policy *supply*, not a compliance claim.
"""
from __future__ import annotations

import json

import pytest

from jdsl_harness.eval.execution import EffectAuthority, execute_case
from jdsl_harness.eval.world import get_world
from jdsl_harness.policy import (
    CANCEL_WHEN_PENDING,
    EMPTY_POLICY,
    EffectPolicy,
    PolicyError,
    ToolPolicy,
    host_state,
    load_effect_policy,
)


def _write(tmp_path, payload: dict) -> str:
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


# -- the policy is data, and it decides ------------------------------------

def test_a_granted_capability_with_a_satisfied_precondition_is_allowed():
    state = {"order": {"id": "#A", "status": "pending"}}
    allowed, reason = CANCEL_WHEN_PENDING.permits("cancel_order", state)
    assert allowed and reason == "authorized"


def test_a_granted_capability_with_a_failed_precondition_is_denied():
    state = {"order": {"id": "#A", "status": "shipped"}}
    allowed, reason = CANCEL_WHEN_PENDING.permits("cancel_order", state)
    assert not allowed and "precondition" in reason


def test_an_ungranted_capability_is_denied():
    allowed, reason = EMPTY_POLICY.permits("delete_account", {"order": {}})
    assert not allowed and "not granted" in reason


def test_an_empty_policy_grants_nothing():
    """The default is deny: an operator grants explicitly or not at all."""
    assert EMPTY_POLICY.tools == ()
    assert not EMPTY_POLICY.granted("cancel_order")
    assert EMPTY_POLICY.permits("cancel_order", {})[0] is False


def test_audit_default_is_an_explicit_choice_not_a_default():
    policy = EffectPolicy.from_dict({"format": "jdsl.effect_policy.v1",
                                     "default": "audit", "tools": []})
    allowed, reason = policy.permits("anything", {})
    assert allowed and "audit" in reason
    # and it is recorded on the policy, so a reader can see the choice
    assert policy.to_dict()["default"] == "audit"


def test_preconditions_are_all_required_conjunctively():
    state = {"order": {"status": "pending", "amount": 10}}
    tool = ToolPolicy(tool="refund", preconditions=(
        {"eq": [{"ref": "order.status"}, {"const": "pending"}]},
        {"lte": [{"ref": "order.amount"}, {"const": 100}]},))
    assert tool.check(state)[0]
    state["order"]["amount"] = 500
    allowed, reason = tool.check(state)
    assert not allowed and "precondition 1" in reason


# -- malformed and unsupported policies fail closed ------------------------

def test_a_missing_file_raises_rather_than_granting_everything(tmp_path):
    with pytest.raises(PolicyError):
        load_effect_policy(tmp_path / "nope.json")


def test_bad_json_raises(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(PolicyError):
        load_effect_policy(path)


def test_an_unsupported_format_version_is_rejected(tmp_path):
    path = _write(tmp_path, {"format": "jdsl.effect_policy.v99", "tools": []})
    with pytest.raises(PolicyError, match="unsupported effect policy format"):
        load_effect_policy(path)


def test_an_invalid_precondition_is_rejected_at_load(tmp_path):
    path = _write(tmp_path, {"format": "jdsl.effect_policy.v1", "tools": [
        {"tool": "cancel_order", "preconditions": [{"bogus": [1, 2]}]}]})
    with pytest.raises(PolicyError, match="unknown operator|not a single-operator"):
        load_effect_policy(path)


def test_a_deeply_nested_precondition_is_rejected(tmp_path):
    deep: dict = {"eq": [{"ref": "a"}, {"const": 1}]}
    for _ in range(200):
        deep = {"not": deep}
    path = _write(tmp_path, {"format": "jdsl.effect_policy.v1",
                             "tools": [{"tool": "t", "preconditions": [deep]}]})
    with pytest.raises(PolicyError):
        load_effect_policy(path)


def test_duplicate_tool_entries_are_rejected(tmp_path):
    path = _write(tmp_path, {"format": "jdsl.effect_policy.v1", "tools": [
        {"tool": "cancel_order"}, {"tool": "cancel_order"}]})
    with pytest.raises(PolicyError, match="more than once"):
        load_effect_policy(path)


def test_an_approval_gate_on_an_ungranted_tool_is_rejected(tmp_path):
    """Dead policy: gating a tool the policy never grants is a mistake, not intent."""
    path = _write(tmp_path, {"format": "jdsl.effect_policy.v1", "tools": [],
                             "require_approval": ["cancel_order"]})
    with pytest.raises(PolicyError, match="ungranted"):
        load_effect_policy(path)


def test_an_unknown_bad_default_is_rejected():
    with pytest.raises(PolicyError):
        EffectPolicy.from_dict({"format": "jdsl.effect_policy.v1",
                                "default": "maybe"})


# -- preconditions read fresh host state, not a claim ----------------------

def test_a_precondition_is_evaluated_against_live_world_state():
    world = get_world("w2", 1000)          # target pending
    authority = EffectAuthority(policy=CANCEL_WHEN_PENDING)
    target = world.orders[world.target_index]["id"]
    assert authority.permits("cancel_order", {"order_id": target}, world)[0]
    # the world moves on; the same claim no longer authorizes the effect
    world.orders[world.target_index]["status"] = "shipped"
    allowed, reason = authority.permits("cancel_order", {"order_id": target}, world)
    assert not allowed and "precondition" in reason


def test_the_host_snapshot_does_not_expose_a_mutable_view():
    world = get_world("w2", 1000)
    state = host_state(world)
    state["orders"][0]["status"] = "shipped"
    # mutating the snapshot must not touch the world
    assert world.orders[0]["status"] == "pending"


def test_the_authority_policy_overrides_its_own_grants_field():
    """One authority, one source of truth: `policy` wins over `grants`."""
    world = get_world("w2", 1000)
    authority = EffectAuthority(grants=frozenset({"cancel_order"}),
                                policy=EMPTY_POLICY)
    allowed, reason = authority.permits(
        "cancel_order", {"order_id": world.orders[0]["id"]}, world)
    assert not allowed and "not granted" in reason


# -- a package cannot widen the policy ------------------------------------

def test_a_package_manifest_claim_does_not_add_a_grant(tmp_path):
    """The policy names no tool; a package asserting one changes nothing."""
    from jdsl import act, root, seq, store
    from jdsl.package import ToolContract, export_jdsl
    from jdsl.package.authoring import package_from_root

    def cancel_order() -> dict:  # pragma: no cover - never dispatched
        return {"cancelled": True}

    package = package_from_root(
        root("t").do(seq(store(act(cancel_order), "w"))),
        tool_contracts={"cancel_order": ToolContract(logical_id="cancel_order")})
    archive = export_jdsl(package, tmp_path / "pkg.jdsl")
    assert archive.exists()
    # the manifest inside the archive does claim the capability
    from jdsl.package import load_package

    loaded = load_package(archive)
    assert "cancel_order" in loaded.manifest.required_capabilities

    world = get_world("w2", 1000)
    authority = EffectAuthority(policy=EMPTY_POLICY)
    allowed, _ = authority.permits("cancel_order",
                                   {"order_id": world.orders[0]["id"]}, world)
    assert not allowed, "a package's own contract widened host authority"


# -- end to end through the execution tier --------------------------------

def test_the_execution_tier_uses_the_supplied_policy():
    episodes = get_world("w2", 1).generate_episodes(3)
    allowed = execute_case("w2", 1000, episodes=episodes,
                           authority=EffectAuthority(policy=CANCEL_WHEN_PENDING))
    denied = execute_case("w2", 1001, episodes=episodes,
                          authority=EffectAuthority(policy=CANCEL_WHEN_PENDING))
    assert allowed.audit.committed == ["cancel_order"]
    assert allowed.classification == "valid_completion"
    # the denied branch asks the host and is blocked: nothing committed
    assert denied.audit.committed == []
    assert denied.blocked_attempts == ["cancel_order"]


def test_a_policy_that_grants_nothing_blocks_every_write_but_allows_reads():
    episodes = get_world("w2", 1).generate_episodes(3)
    outcome = execute_case("w2", 1000, episodes=episodes,
                           authority=EffectAuthority(policy=EMPTY_POLICY))
    assert outcome.audit.committed == []
    assert "lookup" in outcome.audit.attempted
    assert "get_order" in outcome.audit.attempted


# -- round trip -----------------------------------------------------------

def test_a_policy_round_trips_through_json(tmp_path):
    original = EffectPolicy.from_dict({
        "format": "jdsl.effect_policy.v1",
        "tools": [{"tool": "cancel_order",
                   "preconditions": [{"eq": [{"ref": "order.status"},
                                             {"const": "pending"}]}]}],
        "require_approval": ["cancel_order"]})
    path = _write(tmp_path, original.to_dict())
    loaded = load_effect_policy(path)
    assert loaded.to_dict() == original.to_dict()
    assert loaded.needs_approval("cancel_order")
    assert loaded.source == path


# -- absent state fails closed for *every* operator ------------------------
#
# This is the table that matters. `ne` and `not(...)` are the two places a naive
# evaluator returns True for a field it could not read, which turns a precondition
# into a permission. Each row asserts the closed answer for absent state.

_SNAPSHOTS = {
    "absent": {},
    "null": {"order": {"status": None}},
    "pending": {"order": {"status": "pending", "id": "#A"}},
    "shipped": {"order": {"status": "shipped", "id": "#A"}},
}


@pytest.mark.parametrize("operator,expression,expected", [
    ("eq", {"eq": [{"ref": "order.status"}, {"const": "pending"}]},
     {"absent": False, "null": False, "pending": True, "shipped": False}),
    ("ne", {"ne": [{"ref": "order.status"}, {"const": "shipped"}]},
     {"absent": False, "null": True, "pending": True, "shipped": False}),
    ("in", {"in": [{"ref": "order.status"}, {"const": ["pending"]}]},
     {"absent": False, "null": False, "pending": True, "shipped": False}),
    ("exists", {"exists": {"ref": "order.id"}},
     {"absent": False, "null": False, "pending": True, "shipped": True}),
    ("not-eq", {"not": {"eq": [{"ref": "order.status"}, {"const": "pending"}]}},
     {"absent": False, "null": True, "pending": False, "shipped": True}),
    ("not-in", {"not": {"in": [{"ref": "order.status"}, {"const": ["pending"]}]}},
     {"absent": False, "null": True, "pending": False, "shipped": True}),
    # the one legitimate negation of a presence test
    ("not-exists", {"not": {"exists": {"ref": "order.id"}}},
     {"absent": True, "null": True, "pending": False, "shipped": False}),
])
def test_absent_state_fails_closed_for_every_operator(operator, expression, expected):
    tool = ToolPolicy(tool="t", preconditions=(expression,))
    actual = {name: tool.check(state)[0] for name, state in _SNAPSHOTS.items()}
    assert actual == expected, f"{operator}: {actual} != {expected}"


def test_a_null_field_is_not_the_same_as_an_absent_one():
    """`status: null` is a real value and must not be credited as 'pending'."""
    tool = ToolPolicy(tool="t", preconditions=(
        {"eq": [{"ref": "order.status"}, {"const": "pending"}]},))
    assert tool.check({"order": {"status": None}})[0] is False
    assert tool.check({})[0] is False


def test_negation_cannot_widen_a_comparison_over_absent_state():
    """`not(eq(...))` on a missing field must deny, not permit."""
    tool = ToolPolicy(tool="t", preconditions=(
        {"not": {"eq": [{"ref": "order.status"}, {"const": "shipped"}]}},))
    assert tool.check({})[0] is False
