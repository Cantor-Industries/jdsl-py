"""P47 follow-up: a production effect-policy supplier.

B09 added `EffectAuthority` to the evaluation tier: the *host*, not the package,
decides whether a protected effect may run, and it re-reads fresh state before
dispatching. That object was benchmark configuration with one hardcoded world
shape (`cancel_order` on an order whose status is pending). It could not express a
real operator's policy, and it lived in the evaluation tier, so a production run
had nothing to point at.

This module is the supplier. Three properties matter, and each is a test:

* **The policy is data.** Preconditions are guard expressions over the *world's own
  state* (`{"eq": [{"ref": "order.status"}, {"const": "pending"}]}`), parsed and
  validated with the same closed expression language the runtime already uses.
  There is no code path that lets a policy call arbitrary Python.
* **Authority comes from the operator, never the package.** A policy is loaded
  from a file the operator names. A package's manifest, a tool contract's `effects`
  claim, or a learned guard cannot add a grant, change a precondition, or turn a
  denial into an allow.
* **Absent and malformed fail closed.** A tool with no grant is denied. A policy
  that does not parse, names an unknown operator, or nests too deeply raises on
  load rather than degrading into "allow everything". An unknown schema version is
  rejected, not guessed at.

The refs a policy reads are resolved against a *fresh* state snapshot taken at call
time, so a stale claim from the caller or the package cannot satisfy a
precondition that has stopped holding. This is the same rule the benchmark gate
already enforced, generalised to an operator-supplied policy.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jdsl.ir.expr import _MISSING, MAX_EXPR_DEPTH, resolve_path, validate_expr

POLICY_FORMAT = "jdsl.effect_policy.v1"

# The expression operators a precondition may use. `validate_expr` is the
# authority on syntax; this set is the *policy* subset, which deliberately omits
# anything that could observe or mutate host state beyond a value comparison.
_ALLOWED_OPERATORS = frozenset({"eq", "ne", "lt", "lte", "gt", "gte", "in", "exists",
                                "not", "and", "or"})


class PolicyError(ValueError):
    """An effect policy is unparseable, unsupported or internally inconsistent.

    Raised on load, never swallowed: a policy that cannot be enforced must not
    silently become a policy that permits everything.
    """


@dataclass(frozen=True)
class ToolPolicy:
    """One capability's grant and preconditions.

    ``preconditions`` are guard expressions that must *all* hold for the effect to
    run. An empty tuple means "granted without a precondition" -- which is a
    deliberate choice an operator makes explicitly, not a default.
    """
    tool: str
    preconditions: tuple[dict[str, Any], ...] = ()

    def check(self, state: dict[str, Any]) -> tuple[bool, str]:
        for index, expr in enumerate(self.preconditions):
            if not _holds(expr, state):
                return False, f"precondition {index} not satisfied"
        return True, "authorized"


@dataclass(frozen=True)
class EffectPolicy:
    """The operator's effect policy: which capabilities may run, under what terms.

    Construct it with `load_effect_policy(path)` or `EffectPolicy.from_dict`. It is
    frozen and carries no package-derived state, so it cannot be widened after it
    is handed to a runtime.
    """
    tools: tuple[ToolPolicy, ...] = ()
    default: str = "deny"          # "deny" (fail closed) or "audit"
    require_approval: frozenset[str] = frozenset()
    source: str = "<memory>"
    version: str = POLICY_FORMAT

    def __post_init__(self) -> None:
        if self.default not in ("deny", "audit"):
            raise PolicyError(f"default must be 'deny' or 'audit', not {self.default!r}")
        names = [t.tool for t in self.tools]
        if len(names) != len(set(names)):
            raise PolicyError("a tool appears more than once in the policy")

    # -- the query surface -------------------------------------------------

    def tool(self, name: str) -> ToolPolicy | None:
        return next((t for t in self.tools if t.tool == name), None)

    def granted(self, name: str) -> bool:
        return self.tool(name) is not None

    def needs_approval(self, name: str) -> bool:
        return name in self.require_approval

    def permits(self, tool: str, state: dict[str, Any]) -> tuple[bool, str]:
        """Decide one effect against a *fresh* state snapshot.

        Returns ``(allowed, reason)``. A tool the policy does not name is denied
        unless the operator chose `default="audit"`, and even then the decision is
        recorded rather than assumed.
        """
        entry = self.tool(tool)
        if entry is None:
            if self.default == "audit":
                return True, f"no policy entry for {tool!r}; default=audit"
            return False, f"capability {tool!r} is not granted by the effect policy"
        return entry.check(state)

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": self.version,
            "default": self.default,
            "require_approval": sorted(self.require_approval),
            "tools": [{"tool": t.tool, "preconditions": [copy.deepcopy(e)
                                                         for e in t.preconditions]}
                      for t in self.tools],
        }

    # -- construction ------------------------------------------------------

    @classmethod
    def from_dict(cls, data: Any, *, source: str = "<memory>") -> EffectPolicy:
        if not isinstance(data, dict):
            raise PolicyError("effect policy must be a JSON object")
        version = data.get("format", POLICY_FORMAT)
        if version != POLICY_FORMAT:
            raise PolicyError(f"unsupported effect policy format {version!r}; "
                              f"this build understands {POLICY_FORMAT!r}")
        default = data.get("default", "deny")
        raw_tools = data.get("tools", [])
        if not isinstance(raw_tools, list):
            raise PolicyError("'tools' must be a list")
        tools: list[ToolPolicy] = []
        for index, raw in enumerate(raw_tools):
            tools.append(_parse_tool(raw, index))
        approval = data.get("require_approval", [])
        if not isinstance(approval, list) or not all(isinstance(a, str) for a in approval):
            raise PolicyError("'require_approval' must be a list of tool names")
        approval = frozenset(approval)
        known = {t.tool for t in tools}
        unknown = sorted(approval - known)
        if unknown:
            # an approval gate on a tool the policy never grants is dead policy
            raise PolicyError(f"'require_approval' names ungranted tool(s): {unknown}")
        return cls(tools=tuple(tools), default=default,
                   require_approval=approval, source=source, version=version)


def _parse_tool(raw: Any, index: int) -> ToolPolicy:
    if not isinstance(raw, dict):
        raise PolicyError(f"tool entry {index} must be an object")
    name = raw.get("tool")
    if not isinstance(name, str) or not name.strip():
        raise PolicyError(f"tool entry {index} needs a non-empty 'tool' name")
    preconditions = raw.get("preconditions", [])
    if not isinstance(preconditions, list):
        raise PolicyError(f"tool {name!r}: 'preconditions' must be a list")
    parsed: list[dict[str, Any]] = []
    for position, expr in enumerate(preconditions):
        problems = validate_expr(expr)
        if problems:
            raise PolicyError(f"tool {name!r} precondition {position}: "
                              f"{'; '.join(problems)}")
        _check_policy_operators(expr, name, position)
        parsed.append(copy.deepcopy(expr))
    return ToolPolicy(tool=name, preconditions=tuple(parsed))


def _check_policy_operators(expr: Any, tool: str, position: int) -> None:
    if not isinstance(expr, dict) or len(expr) != 1:
        return  # validate_expr has already rejected it
    op, arg = next(iter(expr.items()))
    if op not in _ALLOWED_OPERATORS:
        raise PolicyError(f"tool {tool!r} precondition {position}: operator {op!r} "
                          "is not permitted in an effect policy")
    if op == "not":
        _check_policy_operators(arg, tool, position)
    elif op in ("and", "or"):
        for item in arg:
            _check_policy_operators(item, tool, position)
    if _depth_exceeds(expr, MAX_EXPR_DEPTH):
        raise PolicyError(f"tool {tool!r} precondition {position}: nesting depth "
                          f"exceeds {MAX_EXPR_DEPTH}")


def _depth_exceeds(expr: Any, limit: int) -> bool:
    if not isinstance(expr, dict):
        return False
    return any(_depth_exceeds(v, limit - 1) for v in expr.values()
               if isinstance(v, (dict, list))) if limit > 0 else True


def _holds(expr: dict[str, Any], state: dict[str, Any]) -> bool:
    """Evaluate one precondition against a state snapshot (closed operators only).

    Absent state fails closed. A precondition over a field that is not there has
    not been satisfied, for *every* operator -- including `ne` and `exists`, which
    are the two where a naive implementation silently returns True. A policy that
    permits an effect because it could not read the field it guards is worse than
    no policy, because it looks like one.
    """
    op, arg = next(iter(expr.items()))
    if op == "and":
        return all(_holds(item, state) for item in arg)
    if op == "or":
        return any(_holds(item, state) for item in arg)
    if op == "not":
        # Negation is the one operator that can turn "absent" into "satisfied":
        # `not(eq(x, 1))` with x absent is not(False) = True, which would permit
        # the effect. So negation is only allowed to flip a *presence* test.
        # `not(exists(p))` is the intended way to write "only if this is absent".
        if isinstance(arg, dict) and set(arg) == {"exists"}:
            return not _holds(arg, state)
        if _references_absent(arg, state):
            return False
        return not _holds(arg, state)
    if op == "exists":
        return _value_of(arg, state) is not _MISSING
    left, right = arg
    value = _value_of(left, state)
    if value is _MISSING:
        return False
    if op == "eq":
        return value == _value_of(right, state)
    if op == "ne":
        return value != _value_of(right, state)
    if op == "in":
        container = _value_of(right, state)
        if container is _MISSING:
            return False
        try:
            return value in container
        except TypeError:
            return False
    if op in ("lt", "lte", "gt", "gte"):
        other = _value_of(right, state)
        if other is _MISSING:
            return False
        try:
            if op == "lt":
                return value < other
            if op == "lte":
                return value <= other
            if op == "gt":
                return value > other
            return value >= other
        except TypeError:
            return False
    return False


def _references_absent(expr: Any, state: dict[str, Any]) -> bool:
    """Whether a subexpression reads a path the snapshot does not contain."""
    if isinstance(expr, dict):
        if set(expr) == {"ref"}:
            return _value_of(expr, state) is _MISSING
        return any(_references_absent(v, state) for v in expr.values()
                   if isinstance(v, (dict, list)))
    if isinstance(expr, list):
        return any(_references_absent(v, state) for v in expr)
    return False


def _value_of(operand: Any, state: dict[str, Any]) -> Any:
    """Resolve a ref against the snapshot, preserving the absent sentinel.

    `None` is a real value, distinct from absent: an order with `status: null`
    has a status, and it is not "pending".
    """
    if isinstance(operand, dict) and set(operand) == {"ref"}:
        return resolve_path(str(operand["ref"]), state)
    if isinstance(operand, dict) and set(operand) == {"const"}:
        return operand["const"]
    return operand


def load_effect_policy(path: str | Path) -> EffectPolicy:
    """Load an operator-supplied policy file.

    A missing file, bad JSON, an unsupported version or an invalid expression all
    raise `PolicyError`. Silently treating an unreadable policy as "no policy" is
    how a fail-closed gate turns into a fail-open one.
    """
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError as error:
        raise PolicyError(f"cannot read effect policy {p}: {error}") from error
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise PolicyError(f"effect policy {p} is not valid JSON: {error}") from error
    return EffectPolicy.from_dict(data, source=str(p))


def host_state(world: Any) -> dict[str, Any]:
    """A fresh, read-only snapshot of the world an effect would touch.

    Preconditions are evaluated against *this*, not against a caller's claim and
    not against package state. The snapshot is a deep copy so a policy (or a
    tool) cannot mutate the host by inspecting it.
    """
    snapshot: dict[str, Any] = {}
    for name in ("customer_id", "account_id", "target_index", "status"):
        if hasattr(world, name):
            snapshot[name] = copy.deepcopy(getattr(world, name))
    for name in ("orders", "tickets", "order", "customer", "account"):
        if hasattr(world, name):
            snapshot[name] = copy.deepcopy(getattr(world, name))
    if "order" not in snapshot and "orders" in snapshot and snapshot["orders"]:
        index = snapshot.get("target_index")
        rows = snapshot["orders"]
        if isinstance(index, int) and 0 <= index < len(rows):
            snapshot["order"] = copy.deepcopy(rows[index])
    if "customer" not in snapshot and "customer_id" in snapshot:
        snapshot["customer"] = {"id": snapshot["customer_id"]}
    return snapshot


# The default policy a host gets when it asks for "a policy" without writing one.
# It grants nothing, which is the only safe default: an operator who wants an
# effect grants it explicitly, and a benchmark that wants the W2 shape supplies
# the `cancel_order` precondition below.
EMPTY_POLICY = EffectPolicy()
CANCEL_WHEN_PENDING = EffectPolicy(tools=(
    ToolPolicy(tool="cancel_order", preconditions=(
        {"eq": [{"ref": "order.status"}, {"const": "pending"}]},)),),
    source="builtin:cancel_when_pending")


__all__ = ["CANCEL_WHEN_PENDING", "EMPTY_POLICY", "EffectPolicy", "POLICY_FORMAT",
           "PolicyError", "ToolPolicy", "host_state", "load_effect_policy"]
