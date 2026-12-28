"""Structural verification of the Behavior IR (loader rules).

These are the checks that must pass before a package is trusted, independent of
any trace evidence: every node type known, every ref/signature resolvable, guards
well-formed, loops bounded, ids unique, no forbidden construct. A downloaded
package is executable policy — the loader rejects a malformed one rather
than running it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jdsl.ir.expr import validate_expr
from jdsl.ir.schema import (
    VALID_NODE_TYPES,
    BehaviorIR,
    IRAction,
    IRCheck,
    IRComposite,
    IRDecorator,
    IRGuard,
    IRGuardCall,
    IRNode,
    IRPredict,
    IRReact,
    IRRepeat,
    Signature,
)

_MAX_REPEAT = 1000  # a compiled package must not ship an effectively unbounded loop
_MAX_REACT_STEPS = 100


@dataclass
class ValidationReport:
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def error(self, msg: str) -> None:
        self.problems.append(msg)

    def __bool__(self) -> bool:
        return self.ok


def validate_ir(ir: BehaviorIR, *, required_capabilities: set[str] | None = None) -> ValidationReport:
    """Validate an IR tree plus its signature table. When `required_capabilities`
    is given, every action tool / react tool must be in it (the manifest contract)."""
    report = ValidationReport()
    seen_ids: set[str] = set()
    caps: set[str] = set()

    for node in ir.walk():
        _validate_node(node, ir.signatures, report, seen_ids, caps)

    if required_capabilities is not None:
        for cap in sorted(caps):
            if cap not in required_capabilities:
                report.error(f"tool {cap!r} used but not declared in required_capabilities")

    for sig in ir.signatures.values():
        _validate_signature(sig, report)

    return report


def _validate_node(node: IRNode, signatures: dict[str, Signature], report: ValidationReport,
                   seen_ids: set[str], caps: set[str]) -> None:
    if node.type not in VALID_NODE_TYPES:
        report.error(f"forbidden/unknown node type {node.type!r}")
    if node.id is not None:
        if node.id in seen_ids:
            report.error(f"duplicate node id {node.id!r}")
        seen_ids.add(node.id)

    if isinstance(node, IRComposite) and not node.children_:
        report.error(f"{node.type} node {node.id!r} has no children")
    if isinstance(node, IRDecorator) and not isinstance(node, IRRepeat) and node.child is None:
        report.error(f"{node.type} node {node.id!r} has no child")

    if isinstance(node, IRRepeat):
        if node.child is None:
            report.error(f"repeat node {node.id!r} has no child")
        if not isinstance(node.max, int) or node.max < 1 or node.max > _MAX_REPEAT:
            report.error(f"repeat node {node.id!r} has an unbounded/invalid max={node.max!r}")

    if isinstance(node, IRAction):
        if not node.tool:
            report.error(f"action node {node.id!r} names no tool")
        else:
            caps.add(node.tool)
        for name, spec in node.arguments.items():
            if isinstance(spec, dict) and not _valid_argument(spec):
                report.error(f"action {node.id!r} argument {name!r} is neither a ref nor a const")
        for name, spec in node.requires.items():
            _validate_requirement(node, name, spec, report)

    if isinstance(node, IRGuard):
        for p in validate_expr(node.expression):
            report.error(f"guard {node.id!r}: {p}")

    if isinstance(node, IRCheck) and not node.key:
        report.error(f"check node {node.id!r} names no blackboard key")

    if isinstance(node, IRGuardCall) and not node.predicate:
        report.error(f"guard_call node {node.id!r} names no predicate")

    if isinstance(node, (IRPredict, IRReact)):
        if not node.signature:
            report.error(f"{node.type} node {node.id!r} names no signature")
        elif node.signature not in signatures:
            report.error(f"{node.type} node {node.id!r} references unknown signature {node.signature!r}")
        elif isinstance(node, IRReact):
            caps.update(signatures[node.signature].tools)
            if not isinstance(node.max_steps, int) or node.max_steps < 1 or node.max_steps > _MAX_REACT_STEPS:
                report.error(f"react node {node.id!r} has an invalid max_steps={node.max_steps!r}")


def _validate_requirement(node: IRAction, name: str, spec: Any,
                          report: ValidationReport) -> None:
    """An admissibility precondition is a nameable state fact with a comparison.

    The runtime refuses the call when the fact is absent or does not match, so a
    malformed requirement is not merely useless: it would refuse every run of the
    action. Reject it at load time instead. The shape is deliberately the same as an
    argument spec ({ref}/{const}) plus a bare literal, because it is the same kind of
    thing — a value, from the request or from the state — that must agree.
    """
    if not isinstance(name, str) or not name:
        report.error(f"action {node.id!r} has a requirement with no name")
        return
    if isinstance(spec, dict):
        if "ref" in spec and "const" in spec:
            report.error(f"action {node.id!r} requirement {name!r} is both a ref and a const")
        elif "ref" in spec:
            if not isinstance(spec["ref"], str):
                report.error(f"action {node.id!r} requirement {name!r} has a non-string ref")
        elif "const" not in spec:
            report.error(
                f"action {node.id!r} requirement {name!r} is neither a ref nor a const")


def _validate_signature(sig: Signature, report: ValidationReport) -> None:
    if sig.kind not in ("predict", "react"):
        report.error(f"signature {sig.id!r} has unknown kind {sig.kind!r}")
    if sig.output is None:
        report.error(f"signature {sig.id!r} has no output (typed output is required)")
    elif "type" not in sig.output.schema:
        report.error(f"signature {sig.id!r} output has no type in its schema")
    if sig.kind == "react" and not sig.tools:
        # a react leaf with zero tools should have been a predict
        report.error(f"react signature {sig.id!r} exposes no tools")


__all__ = ["ValidationReport", "validate_ir"]


def _valid_argument(spec):
    if not isinstance(spec, dict):
        return False
    if set(spec) == {"object"}:
        items = spec["object"]
        return isinstance(items, dict) and all(_valid_argument(item) for item in items.values())
    return set(spec) == {"const"} or (set(spec) == {"ref"} and isinstance(spec["ref"], str))
