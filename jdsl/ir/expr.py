"""The restricted guard-expression language.

Compiled packages must not ship arbitrary Python. Guards are instead a
small, safe, JSON expression tree evaluated against the blackboard. Operators are
a fixed set; operands are literals, refs, or simple JSON paths. Anything a package
can express here is reviewable and sandbox-safe by construction.

Expression grammar (all nodes are JSON objects with a single operator key)::

    {"exists": <operand>}
    {"eq": [<operand>, <operand>]}      # also neq, lt, lte, gt, gte
    {"in": [<operand>, <operand>]}      # membership: left in right
    {"and": [<expr>, ...]}              # also or
    {"not": <expr>}

An <operand> is either:
    {"ref": "customer.id"}              # resolved from the blackboard by path
    {"const": <json literal>}           # a literal value
    <bare json literal>                 # shorthand for {"const": ...}

Paths support dotted keys and bracket indexing, and a `$name` index is itself a
blackboard lookup (so `orders[$selected_index].id` works). A list index must be
non-negative: it is a row number, not a from-the-end offset::

    order.status
    orders[0].id
    orders[$selected_index].id
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

_MISSING = object()


class ExprError(ValueError):
    """A malformed guard expression (raised at validate/lower time, not runtime)."""


_PATH_TOKEN = re.compile(r"[^.\[\]]+|\[[^\]]*\]")

# operators that compare two ordered operands
_BINARY = {
    "eq": lambda a, b: a == b,
    "neq": lambda a, b: a != b,
    "lt": lambda a, b: a < b,
    "lte": lambda a, b: a <= b,
    "gt": lambda a, b: a > b,
    "gte": lambda a, b: a >= b,
}

VALID_OPERATORS = frozenset({"exists", "in", "and", "or", "not", *_BINARY})

# P45: compiled packages and learned guards are untrusted expressions. Bound the
# nesting depth before recursive evaluation or JSON-to-IR construction can hit
# Python's recursion limit; the expression language itself never needs this depth.
MAX_EXPR_DEPTH = 64


class RefError(KeyError):
    """A ref that could not be resolved, classified by cause.

    Subclasses `KeyError` so existing callers that catch the runtime's historical
    error keep working (authored `ref(...)` raises, and tests assert on `KeyError`).
    """

    reason = "unresolved"

    def __init__(self, path: str, detail: str = "") -> None:
        super().__init__(detail or f"ref({path!r}) could not be resolved")
        self.path = path
        self.detail = detail

    def __str__(self) -> str:
        return self.args[0] if self.args else self.reason

    @staticmethod
    def classify(path: str, blackboard: dict[str, Any]) -> RefError | None:
        """Explain why `path` does not resolve, or return None when it does.

        The path is walked step by step, so the failure is attributed to the step
        that actually broke rather than guessed from the path's shape (which cannot
        tell `rows[9]` on a present list from `rows[0]` on an absent one). The
        distinction matters to whoever reads the trace: a caller-supplied index
        that was never seeded, an out-of-range or negative index, and a missing
        field on a correctly selected row are fixed in different places.
        """
        if resolve_path(path, blackboard) is not _MISSING:
            return None
        cur: Any = _MISSING
        first = True
        for tok in _PATH_TOKEN.findall(path):
            if tok.startswith("["):
                index_expr = tok[1:-1].strip()
                index = _resolve_index(index_expr, blackboard)
                if index is _MISSING:
                    return RefUnresolved(
                        path,
                        f"index {index_expr.lstrip('$')!r} is not on the blackboard yet. Seed "
                        "it as a run() input or produce it in an earlier node (e.g. store(...)).")
                cur = _index_into(cur, index)
                if cur is _MISSING:
                    return RefInvalid(
                        path, "the selection index does not identify an element")
            elif first:
                cur = blackboard.get(tok, _MISSING)
                if cur is _MISSING:
                    return RefUnresolved(
                        path,
                        f"{tok!r} is not on the blackboard yet. Seed it as a run() input or "
                        "produce it in an earlier node (e.g. store(...)).")
            else:
                cur = _index_into(cur, tok)
                if cur is _MISSING:
                    return RefUnresolved(
                        path, f"field {tok!r} is absent on the selected element")
            first = False
        return RefUnresolved(
            path,
            f"ref({path!r}) is not on the blackboard yet. Seed it as a run() input or "
            "produce it in an earlier node (e.g. store(...)).")


class RefUnresolved(RefError):
    """The path (or its index variable) is simply not present yet."""
    reason = "unresolved"


class RefInvalid(RefError):
    """The path is present but the selection it names is not a valid element."""
    reason = "invalid_selection"


class RefStale(RefError):
    """The selection was made against a different version of the collection."""
    reason = "stale_selection"


def fingerprint(value: Any) -> str:
    """A stable identity for a collection's *contents*.

    Used to bind a selection to the version of the list it was chosen from. Two
    fetches of unchanged data produce the same fingerprint (a refresh is not a
    change); a reordering, insertion or removal produces a different one. Falls
    back to a repr hash for values JSON cannot encode, so it never raises.
    """
    try:
        payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=repr)
    except (TypeError, ValueError):
        payload = repr(value)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def candidate_collection(value: Any) -> Any:
    """Unwrap the declared workflow result/items envelope, without guessing keys."""
    if isinstance(value, dict) and set(value).issuperset({"schema", "result"}):
        value = value.get("result")
    if isinstance(value, dict) and "items" in value:
        return value.get("items")
    return value


def resolve_or_raise(path: str, blackboard: dict[str, Any],
                     bindings: dict[str, dict[str, str]] | None = None) -> Any:
    """`resolve_path`, but raise a classified `RefError` instead of returning the
    sentinel. Used by compiled actions so a bad ref becomes a named failure.

    `bindings` (output variable -> {collection path: fingerprint}) makes the
    resolution *version-aware*: a selection recorded against one version of a
    list is refused once that list has been replaced with different contents."""
    if bindings:
        stale = binding_conflicts(path, blackboard, bindings)
        if stale is not None:
            raise stale
    value = resolve_path(path, blackboard)
    if value is _MISSING:
        raise RefError.classify(path, blackboard) or RefUnresolved(path, "unresolved ref")
    return value


def binding_conflicts(path: str, blackboard: dict[str, Any],
                      bindings: dict[str, dict[str, str]]) -> RefStale | None:
    """Return a `RefStale` if `path` indexes with a variable whose selection no
    longer refers to the same row. `None` when the path uses no bound variable, or
    every bound collection still holds the same rows up to and including the chosen
    one.

    What a position depends on is the *prefix* through the index, not the whole
    list. `rows[$i]` names one row, and that row is determined by everything at or
    before `i`; rows appended after it cannot change which row was chosen. So the
    leaf records the fingerprint of `collection[:index+1]` and the check recomputes
    the same prefix. Rebinding the whole list would refuse correct work — appending
    a row to a list does not invalidate a selection made earlier in it.

    A list that has since shrunk below the index has no row at that position. That
    is an ordinary unresolved ref rather than a stale version, and it is reported by
    the resolver instead, so it is not a conflict here.

    The check is on the *prefix* the selection was made against, so it works for
    a nested selection too (`items[$i]` binds `groups[$g].items`). A prefix that
    is itself unresolvable is left to ordinary resolution, which reports it as
    unresolved rather than stale.
    """
    for match in _PATH_TOKEN.finditer(path):
        tok = match.group(0)
        if tok.startswith("[") and tok[1:-1].strip().startswith("$"):
            # the collection is everything before this bracket, sliced from the
            # original path so nested selectors keep their exact spelling
            # (`groups[0].items` — rebuilding from tokens would lose the dot).
            collection = path[:match.start()]
            var = tok[1:-1].strip()[1:]
            expected = bindings.get(var, {}).get(collection)
            if expected is None:
                continue
            index = resolve_path(var, blackboard)
            if not isinstance(index, int) or isinstance(index, bool):
                continue
            current = candidate_collection(resolve_path(collection, blackboard))
            if current is _MISSING or not isinstance(current, (list, tuple)):
                continue
            if not 0 <= index < len(current):
                continue        # no row at that position: unresolved, not stale
            if fingerprint(current[:index + 1]) != expected:
                return RefStale(
                    path, "the collection changed after the selection was made")
    return None


def resolve_path(path: str, blackboard: dict[str, Any]) -> Any:
    """Resolve a dotted/bracketed path against the blackboard. Returns `_MISSING`
    (a sentinel) if any step is absent, so `exists` can distinguish absent from a
    stored `None`."""
    if path in blackboard:
        return blackboard[path]
    cur: Any = _MISSING
    first = True
    for tok in _PATH_TOKEN.findall(path):
        if tok.startswith("["):
            index_expr = tok[1:-1].strip()
            if index_expr.startswith("unique:"):
                cur = unique_row(cur,index_expr)
                first = False
                if cur is _MISSING:
                    return _MISSING
                continue
            match = re.fullmatch(r"\?([a-zA-Z_]\w*)=(true|false)", index_expr)
            if match and isinstance(cur, (list, tuple)):
                field, flag = match.groups()
                hits = [row for row in cur if isinstance(row, dict) and row.get(field) is (flag == "true")]
                if len(hits) != 1:
                    return _MISSING
                cur = hits[0]
                first = False
                continue
            index = _resolve_index(index_expr, blackboard)
            cur = _index_into(cur, index)
        elif first:
            cur = blackboard.get(tok, _MISSING)
        else:
            cur = _index_into(cur, tok)
        first = False
        if cur is _MISSING:
            return _MISSING
    return cur


def _resolve_index(expr: str, blackboard: dict[str, Any]) -> Any:
    if expr.startswith("$"):
        return blackboard.get(expr[1:], _MISSING)
    if expr.lstrip("-").isdigit():
        return int(expr)
    return expr.strip("'\"")


def _index_into(cur: Any, key: Any) -> Any:
    if cur is _MISSING or key is _MISSING:
        return _MISSING
    try:
        if isinstance(cur, dict):
            return cur.get(key, _MISSING)
        if isinstance(cur, (list, tuple)):
            # a digit string indexing a list is coerced to int: a `$var` index may
            # hold text ("1") when it came from an untyped model output.
            if isinstance(key, str) and (key.isdigit() or (key[:1] == "-" and key[1:].isdigit())):
                key = int(key)
            # A selection index is a row number, never a from-the-end offset.
            # Python's negative indexing would silently resolve -1 to the last
            # element and hand a protected action the wrong row, so it is
            # rejected here rather than trusted to the model.
            if isinstance(key, int) and not isinstance(key, bool):
                return cur[key] if 0 <= key < len(cur) else _MISSING
    except (TypeError, KeyError, IndexError):
        return _MISSING
    return _MISSING


def _operand(spec: Any, blackboard: dict[str, Any]) -> Any:
    if isinstance(spec, dict) and set(spec) == {"ref"}:
        # Preserve the absence sentinel: collapsing it to `None` makes a missing
        # field indistinguishable from a stored null, so a guard comparing against
        # `None` would pass on data it never checked. Comparisons treat `_MISSING`
        # as not-comparable (see `_compare`), and only `exists` may inspect it.
        return resolve_path(spec["ref"], blackboard)
    if isinstance(spec, dict) and set(spec) == {"const"}:
        return spec["const"]
    return spec  # bare literal


def _compare(op: str, a: Any, b: Any) -> bool:
    """Apply a comparison, treating an unresolved operand as not-comparable.

    A missing value satisfies no comparison and fails no comparison: both
    `eq(absent, x)` and `neq(absent, x)` are False, because "the field is not
    there" is not evidence about what the field holds. `exists` is the operator
    that asks the question directly.
    """
    if a is _MISSING or b is _MISSING:
        return False
    try:
        return bool(_BINARY[op](a, b))
    except TypeError:
        return False


def evaluate(expr: Any, blackboard: dict[str, Any]) -> bool:
    """Evaluate a guard expression to a bool against the blackboard.

    Depth is bounded (P45) before recursive evaluation: an untrusted package or
    learned guard must not overflow Python's recursion limit. A malformed or
    over-deep expression raises `ExprError`; callers at a policy boundary fail
    closed (see `tree.Guard`)."""
    if _expr_depth_exceeds(expr, MAX_EXPR_DEPTH):
        raise ExprError(f"expression nesting depth exceeds {MAX_EXPR_DEPTH}")
    return _evaluate(expr, blackboard)


def _evaluate(expr: Any, blackboard: dict[str, Any]) -> bool:
    if not isinstance(expr, dict) or len(expr) != 1:
        raise ExprError(f"expression must be a single-operator object, got {expr!r}")
    op, arg = next(iter(expr.items()))
    if op == "exists":
        return resolve_path(_ref_of(arg), blackboard) is not _MISSING
    if op == "not":
        return not _evaluate(arg, blackboard)
    if op in ("and", "or"):
        if not isinstance(arg, list):
            raise ExprError(f"{op!r} needs a list of expressions")
        results = (_evaluate(e, blackboard) for e in arg)
        return all(results) if op == "and" else any(results)
    if op == "in":
        left, right = _pair(op, arg)
        container = _operand(right, blackboard)
        if container is _MISSING:
            return False
        try:
            return _operand(left, blackboard) in container
        except TypeError:
            return False
    if op in _BINARY:
        left, right = _pair(op, arg)
        return _compare(op, _operand(left, blackboard), _operand(right, blackboard))
    raise ExprError(f"unknown operator {op!r}; allowed: {sorted(VALID_OPERATORS)}")


def _expr_depth_exceeds(expr: Any, limit: int) -> bool:
    """True when expression nesting (not/and/or) exceeds `limit`."""
    stack: list[tuple[Any, int]] = [(expr, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > limit:
            return True
        if not isinstance(current, dict) or len(current) != 1:
            continue
        op, arg = next(iter(current.items()))
        if op == "not":
            stack.append((arg, depth + 1))
        elif op in ("and", "or") and isinstance(arg, list):
            stack.extend((child, depth + 1) for child in arg)
    return False


def _pair(op: str, arg: Any) -> tuple[Any, Any]:
    if not isinstance(arg, list) or len(arg) != 2:
        raise ExprError(f"{op!r} needs exactly two operands, got {arg!r}")
    return arg[0], arg[1]


def _ref_of(arg: Any) -> str:
    if isinstance(arg, dict) and "ref" in arg:
        return arg["ref"]
    if isinstance(arg, str):
        return arg
    raise ExprError(f"exists needs a ref/path, got {arg!r}")


def validate_expr(expr: Any) -> list[str]:
    """Static-check an expression tree without a blackboard. Returns a list
    of problems; empty means well-formed."""
    problems: list[str] = []
    if _expr_depth_exceeds(expr, MAX_EXPR_DEPTH):
        return [f"expression nesting depth exceeds {MAX_EXPR_DEPTH}"]
    _validate(expr, problems)
    return problems


def _validate(expr: Any, problems: list[str]) -> None:
    if not isinstance(expr, dict) or len(expr) != 1:
        problems.append(f"not a single-operator object: {expr!r}")
        return
    op, arg = next(iter(expr.items()))
    if op not in VALID_OPERATORS:
        problems.append(f"unknown operator {op!r}")
        return
    if op == "exists":
        try:
            _ref_of(arg)
        except ExprError as e:
            problems.append(str(e))
    elif op == "not":
        _validate(arg, problems)
    elif op in ("and", "or"):
        if not isinstance(arg, list):
            problems.append(f"{op!r} needs a list")
        else:
            for e in arg:
                _validate(e, problems)
    elif op == "in" or op in _BINARY:
        if not isinstance(arg, list) or len(arg) != 2:
            problems.append(f"{op!r} needs two operands")


__all__ = ["evaluate", "resolve_path", "resolve_or_raise", "binding_conflicts",
           "fingerprint", "RefError", "RefUnresolved", "RefInvalid", "RefStale",
           "validate_expr", "ExprError", "VALID_OPERATORS", "MAX_EXPR_DEPTH"]

def unique_row(rows, expression):
    """Typed cardinality fact. Missing metadata is never evidence for zero matches."""
    spec = re.fullmatch(r"unique:([a-zA-Z_]\w*)=(true|false)&([a-zA-Z_]\w*)=([a-zA-Z_]\w*)",expression)
    if not spec or not isinstance(rows,list):
        return _MISSING
    flag,expected,field,tag=spec.groups()
    count=0
    for row in rows:
        if not isinstance(row,dict) or type(row.get(flag)) is not bool or not isinstance(row.get(field),str):
            return _MISSING
        count+=row[flag] is (expected=="true") and row[field]==tag
    return count==1
