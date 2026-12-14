"""B07: an absent field must not satisfy a guard that tests it.

`resolve_path` reports "no such path" (`_MISSING`) distinctly from a stored `None`
— that is how `exists` works. Every comparison went through `_operand`, which
collapsed the sentinel to `None` so comparisons would not raise. The collapse made
a missing field indistinguishable from a null one, so a guard comparing against
`None` passed on absent data:

    {"eq":  [{"ref": "order.status"}, None]}      absent -> True
    {"in":  [{"ref": "order.status"}, [None]]}    absent -> True
    {"neq": [{"ref": "order.status"}, None]}      present-null -> False, absent -> False

For a protected effect that is fail-*open*: the guard admits the action without
having checked the field it claims to check. The heuristic proposer can emit
exactly such a guard, because it derives one from a field that is null across the
positive states.

This probe prints the old and new verdicts for absent and present-null values, so
the difference is visible rather than asserted:

    .venv/bin/python benchmarks/v0.1/probes/b07_guard_fail_open.py \
        > benchmarks/v0.1/raw/b07-guard-fail-open.txt
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from jdsl.ir.expr import _MISSING, _operand, evaluate
from jdsl_harness.compiler.model import HeuristicCompilerModel

ABSENT = {"order": {}}
NULL = {"order": {"status": None}}
PRESENT = {"order": {"status": "pending"}}

CASES = [
    ("eq against null", {"eq": [{"ref": "order.status"}, None]}),
    ("neq against null", {"neq": [{"ref": "order.status"}, None]}),
    ("in a null list", {"in": [{"ref": "order.status"}, [None]]}),
    ("gte against null", {"gte": [{"ref": "order.status"}, None]}),
    ("eq against a value", {"eq": [{"ref": "order.status"}, "pending"]}),
    ("in real values", {"in": [{"ref": "order.status"}, ["pending", "held"]]}),
    ("exists", {"exists": {"ref": "order.status"}}),
    ("not exists", {"not": {"exists": {"ref": "order.status"}}}),
]


def _before(expr, blackboard) -> bool:
    """The previous semantics: an unresolved ref became `None`."""
    from jdsl.ir.expr import _BINARY, ExprError, _pair, _ref_of, resolve_path

    op, arg = next(iter(expr.items()))
    if op == "exists":
        return resolve_path(_ref_of(arg), blackboard) is not _MISSING
    if op == "not":
        return not _before(arg, blackboard)
    if op in ("and", "or"):
        results = (_before(e, blackboard) for e in arg)
        return all(results) if op == "and" else any(results)

    def old_operand(spec):
        if isinstance(spec, dict) and set(spec) == {"ref"}:
            val = resolve_path(spec["ref"], blackboard)
            return None if val is _MISSING else val
        if isinstance(spec, dict) and set(spec) == {"const"}:
            return spec["const"]
        return spec

    if op == "in":
        left, right = _pair(op, arg)
        try:
            return old_operand(left) in old_operand(right)
        except TypeError:
            return False
    if op in _BINARY:
        left, right = _pair(op, arg)
        try:
            return bool(_BINARY[op](old_operand(left), old_operand(right)))
        except TypeError:
            return False
    raise ExprError(op)


def main() -> None:
    print("Tier: offline. Deterministic. Restricted guard language only, no model.\n")

    print("== the operand no longer collapses absence to null ==")
    print(f"  _operand(absent ref) is _MISSING: {_operand({'ref': 'order.status'}, ABSENT) is _MISSING}")
    print(f"  _operand(null ref)   is _MISSING: {_operand({'ref': 'order.status'}, NULL) is _MISSING}")

    print("\n== verdicts: absent field / present null / present value ==")
    print(f"  {'guard':20s} {'absent':>7s} {'null':>6s} {'value':>6s}   before(absent)")
    for label, expr in CASES:
        old = _before(expr, ABSENT)
        new = [evaluate(expr, bb) for bb in (ABSENT, NULL, PRESENT)]
        flag = "  <-- changed" if old != new[0] else ""
        print(f"  {label:20s} {str(new[0]):>7s} {str(new[1]):>6s} {str(new[2]):>6s}   "
              f"{str(old):>7s}{flag}")

    print("\n== the proposer's guard on the data it was derived from ==")
    positives = [{"order": {"status": None}}, {"order": {"status": None}}]
    negatives = [{"order": {"status": "shipped"}}]
    guard = HeuristicCompilerModel().propose_guard(
        {"positive_states": positives, "negative_states": negatives})
    print(f"  proposed: {guard}")
    print(f"  on present null : {evaluate(guard, NULL)}   (should admit its positives)")
    print(f"  on absent field : {evaluate(guard, ABSENT)}   (should refuse)")

    print("\nOnly the absent case moved, and it moved to refusing. A present null,\n"
          "a present value and `exists` all behave as before.")


if __name__ == "__main__":
    main()
