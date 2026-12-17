"""Pre-binding inspection: what a package claims versus what it can prove.

A `.jdsl` is data, and a package's own manifest/tool-contract claims are *not*
authority. This module turns the parts a host should look at into explicit
warnings before any tool is bound:

* a **destructive/effectful capability with no controlling precondition** -- the
  action can run whenever its branch runs, so a host cannot tell "the package
  decided this was safe" from "the package never considered it";
* an effectful action that is not dominated by a guard or a `requires` check even
  though one exists elsewhere in the package (a guard in a dead branch, after the
  write, or on an unrelated subtree is not protection);
* a signature with no output schema, so a model reply is stored unvalidated;
* a manifest that claims verification the loader did not establish.

Warnings are advisory and never grant permission. The runtime gate lives in the
host binding layer (``EffectAuthority`` in ``jdsl_harness.eval.execution``): the
host decides whether a protected effect may run, and no package claim can widen
that decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from jdsl.ir.schema import IRAction, IRComposite, IRGuard, IRGuardCall, IRNode, IRSequence


@dataclass(frozen=True)
class InspectionWarning:
    code: str
    message: str
    node_id: str | None = None
    capability: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message,
                "node_id": self.node_id, "capability": self.capability}

    def __str__(self) -> str:
        where = f" [{self.node_id}]" if self.node_id else ""
        return f"{self.code}: {self.message}{where}"


def _effectful_contracts(package: Any) -> dict[str, Any]:
    return {t.logical_id: t for t in package.tools if not getattr(t.effects, "read_only", True)}


def _guarded_actions(root: IRNode) -> tuple[set[int], set[int]]:
    """Node identities that are dominated by a guard, and those that are not.

    A guard protects what runs *after* it in the same sequence, and everything
    nested under the sequence that follows. A guard in a sibling branch, after the
    action, or under `invert` does not protect anything here: the walk only marks
    later siblings of a guard (and their descendants), which is the ordering the
    tree actually executes.
    """
    guarded: set[int] = set()
    seen: set[int] = set()

    def walk(node: IRNode, protected: bool) -> None:
        seen.add(id(node))
        if protected:
            guarded.add(id(node))
        if isinstance(node, IRSequence):
            active = protected
            for child in node.children_:
                walk(child, active)
                if isinstance(child, (IRGuard, IRGuardCall)):
                    active = True  # everything after a guard in this sequence
            return
        if isinstance(node, IRComposite):
            for child in node.children_:
                walk(child, protected)
            return
        for child in node.children():
            walk(child, protected)

    walk(root, False)
    return guarded, seen


def _declared_permissions(package: Any) -> dict[str, list[str]]:
    """Reads/writes from the package's tool contracts.

    Works for an in-memory `BehaviorPackage` (which has no `permissions()` helper)
    and a `LoadedPackage` (which does), so the same inspection runs before or after
    a round trip.
    """
    permissions = getattr(package, "permissions", None)
    if callable(permissions):
        return permissions()
    tools = list(getattr(package, "tools", []))
    reads = sorted(t.logical_id for t in tools if getattr(t.effects, "read_only", True))
    writes = sorted(t.logical_id for t in tools if not getattr(t.effects, "read_only", True))
    return {"reads": reads, "writes": writes}


def inspect_package(package: Any) -> list[InspectionWarning]:
    """Return advisory warnings for a loaded package, in stable order."""
    warnings: list[InspectionWarning] = []
    effectful = _effectful_contracts(package)
    guarded, _seen = _guarded_actions(package.ir.root)

    for node in package.ir.walk():
        if not isinstance(node, IRAction):
            continue
        contract = effectful.get(node.tool)
        if contract is None:
            continue
        if node.requires:
            continue
        if id(node) in guarded:
            continue
        destructive = bool(getattr(contract.effects, "destructive", False))
        kind = "destructive" if destructive else "effectful"
        warnings.append(InspectionWarning(
            code="unprotected_effect",
            message=(f"{kind} capability {node.tool!r} is called without an "
                     "admissibility precondition or a guard that dominates the call"),
            node_id=node.id, capability=node.tool))

    for signature in package.ir.signatures.values():
        if signature.output is None or not signature.output.schema:
            warnings.append(InspectionWarning(
                code="unvalidated_output",
                message=(f"signature {signature.id!r} declares no output schema; "
                         "a model reply is stored without type/enum/range validation"),
                node_id=signature.id))

    status = (package.manifest.verification or {}).get("status", "unverified")
    if status in (None, "", "unverified"):
        warnings.append(InspectionWarning(
            code="unverified",
            message=("manifest does not claim verification; a digest check proves "
                     "integrity, not origin or correctness")))

    declared = _declared_permissions(package)
    missing = sorted(set(declared["writes"]) - set(package.manifest.required_capabilities))
    for capability in missing:
        warnings.append(InspectionWarning(
            code="write_not_declared",
            message=(f"write capability {capability!r} is present in tool contracts "
                     "but absent from required_capabilities"),
            capability=capability))

    return warnings


__all__ = ["InspectionWarning", "inspect_package"]
