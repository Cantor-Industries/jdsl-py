"""An absent field must not satisfy a guard that tests it.

`resolve_path` reports "no such path" and a stored `None` differently — `_MISSING`
versus the value — which is what lets `exists` tell them apart. `_operand`, the
helper every comparison uses, collapsed that distinction to `None` so a comparison
would not raise. The collapse makes an absent field indistinguishable from a null
one, and guards that compare against `None` then pass on missing data:

    {"eq": [{"ref": "order.status"}, None]}      absent field -> True
    {"in": [{"ref": "order.status"}, [None]]}    absent field -> True

That is a fail-*open* guard. It matters for protected effects: P38 requires
absent or malformed fields to fail closed, and a guard that admits a missing
`order.status` is exactly the case that must refuse. `HeuristicCompilerModel`
really does propose such a guard — it reads the common value of a field across
positive states and can emit `{"eq": [{"ref": ...}, None]}`.

`exists` is the only operator that may look at absence, and it already does. So the
fix is to make `_operand` preserve `_MISSING` and let the comparison operators
treat "either side missing" as not-comparable, which they already handle by
returning False on a TypeError.

What must not change: an authored guard that compares a *present* `None` still
works, `neq` against a present value still works, and `not`/`and`/`or` combine the
same way. A guard that silently passes on missing data is the one behaviour that
moves, and it moves to refusing.
"""
from __future__ import annotations

import pytest

from jdsl.ir.expr import _MISSING, evaluate, validate_expr

STATE = {"order": {"status": None}, "orders": [{"id": "a"}, {"id": "b"}]}


# -- the hazard ---------------------------------------------------------------

@pytest.mark.parametrize("expr", [
    {"eq": [{"ref": "order.status"}, None]},
    {"in": [{"ref": "order.status"}, [None]]},
    {"gte": [{"ref": "order.status"}, None]},
])
def test_an_absent_field_does_not_satisfy_a_null_comparison(expr):
    """`order` has no `status`, so nothing about `status` is true — including
    "it is null". A guard that answers True here admits a protected action on
    data it never checked."""
    assert evaluate(expr, {"order": {}}) is False


def test_an_absent_field_does_not_fail_a_null_comparison_either():
    """`neq` is the mirror case: absent must be *inconclusive*, not "different".
    Reading absence as inequality would let `neq(..., None)` admit the same
    unchecked action."""
    assert evaluate({"neq": [{"ref": "order.status"}, None]}, {"order": {}}) is False


# -- present values are unchanged ---------------------------------------------

def test_a_present_null_still_satisfies_a_null_comparison():
    assert evaluate({"eq": [{"ref": "order.status"}, None]}, STATE) is True


def test_a_present_value_still_satisfies_its_comparison():
    assert evaluate({"eq": [{"ref": "order.status"}, "pending"]},
                    {"order": {"status": "pending"}}) is True
    assert evaluate({"neq": [{"ref": "order.status"}, "pending"]},
                    {"order": {"status": "shipped"}}) is True
    assert evaluate({"gte": [{"ref": "order.total"}, 10]},
                    {"order": {"total": 12}}) is True


def test_membership_of_a_present_value_is_unchanged():
    assert evaluate({"in": [{"ref": "order.status"}, ["pending", "held"]]},
                    {"order": {"status": "pending"}}) is True
    assert evaluate({"in": [{"ref": "order.status"}, ["pending"]]},
                    {"order": {"status": "shipped"}}) is False


# -- exists is the operator that may look at absence --------------------------

def test_exists_distinguishes_absent_from_null():
    assert evaluate({"exists": {"ref": "order.status"}}, {"order": {}}) is False
    assert evaluate({"exists": {"ref": "order.status"}}, STATE) is True


def test_not_exists_still_negates_correctly():
    assert evaluate({"not": {"exists": {"ref": "order.status"}}}, {"order": {}}) is True


# -- combinators keep their meaning -------------------------------------------

def test_and_fails_closed_when_one_side_is_absent():
    expr = {"and": [{"exists": {"ref": "order.status"}},
                    {"eq": [{"ref": "order.status"}, None]}]}
    assert evaluate(expr, {"order": {}}) is False
    assert evaluate(expr, STATE) is True


def test_or_does_not_turn_absence_into_a_pass():
    """The absent comparison is False, so `or` needs the other branch to carry it."""
    expr = {"or": [{"eq": [{"ref": "order.status"}, None]},
                   {"eq": [{"ref": "order.kind"}, "gift"]}]}
    assert evaluate(expr, {"order": {}}) is False
    assert evaluate(expr, {"order": {"kind": "gift"}}) is True


def test_a_guard_on_a_missing_element_of_a_list_fails_closed():
    assert evaluate({"eq": [{"ref": "orders[9].id"}, None]}, {"orders": [{"id": "a"}]}) is False
    assert evaluate({"eq": [{"ref": "orders[-1].id"}, None]}, {"orders": [{"id": "a"}]}) is False


# -- the heuristic proposer can emit the hazard -------------------------------

def test_the_heuristic_guard_proposer_cannot_admit_missing_data():
    """This is not hypothetical: the proposer derives a guard from a field that is
    None across positives, and that guard must not pass when the field is absent."""
    from jdsl_harness.compiler.model import HeuristicCompilerModel

    positives = [{"order": {"status": None}}, {"order": {"status": None}}]
    negatives = [{"order": {"status": "shipped"}}]
    guard = HeuristicCompilerModel().propose_guard(
        {"positive_states": positives, "negative_states": negatives})
    assert guard is not None
    assert evaluate(guard, {"order": {"status": None}}) is True
    assert evaluate(guard, {"order": {}}) is False


# -- structural invariants ----------------------------------------------------

def test_the_missing_sentinel_is_still_not_a_value():
    assert _MISSING is not None


def test_the_expression_language_still_validates():
    assert validate_expr({"eq": [{"ref": "order.status"}, None]}) == []
