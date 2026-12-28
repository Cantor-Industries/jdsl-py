"""Lower the Behavior IR into the existing runtime `Node` classes.

The IR is model-neutral and refers to *logical* capabilities, predicate ids, and
signature ids. Lowering binds those to concrete runtime objects supplied by the
host (runtime binding): a missing capability makes lowering fail before any
execution, never silently at run time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from jdsl.context import Ref

if TYPE_CHECKING:
    from jdsl.package.manifest import ToolEffects
from jdsl.ir.schema import (
    BehaviorIR,
    IRAction,
    IRCheck,
    IRComposite,
    IRGuard,
    IRGuardCall,
    IRInvert,
    IRNode,
    IROptional,
    IRPredict,
    IRReact,
    IRRepeat,
    IRSelector,
    IRSequence,
    Signature,
)
from jdsl.tree import (
    Action,
    Check,
    Guard,
    GuardCall,
    Invert,
    Node,
    Optional,
    Predict,
    React,
    Repeat,
    Selector,
    Sequence,
)


class BindingError(ValueError):
    """A required capability / predicate / signature was not supplied at load."""


@dataclass
class RuntimeBindings:
    """What the host provides to run a package. Tools are keyed by
    logical capability id; predicates by guard-call id; signatures by id."""
    tools: dict[str, Any] = field(default_factory=dict)
    predicates: dict[str, Any] = field(default_factory=dict)
    signatures: dict[str, Signature] = field(default_factory=dict)
    effects: dict[str, ToolEffects] = field(default_factory=dict)

    def tool(self, logical_id: str) -> Any:
        if logical_id not in self.tools:
            raise BindingError(f"no tool bound for capability {logical_id!r}")
        return self.tools[logical_id]

    def predicate(self, pid: str) -> Any:
        if pid not in self.predicates:
            raise BindingError(f"no predicate bound for {pid!r}")
        return self.predicates[pid]

    def signature(self, sid: str) -> Signature:
        if sid not in self.signatures:
            raise BindingError(f"no signature named {sid!r}")
        return self.signatures[sid]


def lower(ir: BehaviorIR, bindings: RuntimeBindings) -> Node:
    """Lower a whole behavior IR to a runnable tree. Signatures come from
    `bindings` if present, else from the IR's own signature table."""
    merged = RuntimeBindings(tools=bindings.tools, predicates=bindings.predicates,
                             signatures={**ir.signatures, **bindings.signatures},
                             effects=bindings.effects)
    return lower_node(ir.root, merged)


def lower_node(node: IRNode, b: RuntimeBindings) -> Node:
    out = _lower_dispatch(node, b)
    if node.id is not None:
        out.node_id = node.id
    return out


def _lower_dispatch(node: IRNode, b: RuntimeBindings) -> Node:
    if isinstance(node, IRSequence):
        return Sequence(children=[lower_node(c, b) for c in node.children_])
    if isinstance(node, IRSelector):
        return Selector(children=[lower_node(c, b) for c in node.children_])
    if isinstance(node, IROptional):
        return Optional(child=lower_node(node.child, b))
    if isinstance(node, IRInvert):
        return Invert(child=lower_node(node.child, b))
    if isinstance(node, IRRepeat):
        return Repeat(child=lower_node(node.child, b),
                      until=lower_node(node.until, b) if node.until else None, max=node.max)
    if isinstance(node, IRAction):
        args_dict = _lower_args(node.arguments)
        # Positional placeholders (P12): extract ordered _argN as args tuple
        positional = {}
        keyword = {}
        for k, v in args_dict.items():
            if isinstance(k, str) and k.startswith("_arg"):
                try:
                    positional[int(k[len("_arg"):])] = v
                except ValueError:
                    keyword[k] = v
            else:
                keyword[k] = v
        args_tuple = tuple(positional[i] for i in sorted(positional)) if positional else ()
        act = Action(fn=b.tool(node.tool), args=args_tuple, kwargs=keyword,
                     store_as=node.store, raise_ref_error=False,
                     requires=_requirement_specs(node.requires),
                     effects=b.effects.get(node.tool))
        return act
    if isinstance(node, IRGuard):
        return Guard(expression=node.expression)
    if isinstance(node, IRCheck):
        return Check(key=node.key, equals=node.equals)
    if isinstance(node, IRGuardCall):
        return GuardCall(predicate=b.predicate(node.predicate), predicate_id=node.predicate,
                         arguments=_lower_args(node.arguments))
    if isinstance(node, IRPredict):
        return _lower_predict(b.signature(node.signature))
    if isinstance(node, IRReact):
        return _lower_react(b.signature(node.signature), b, max_steps=node.max_steps)
    if isinstance(node, IRComposite):  # unknown composite -> sequence
        return Sequence(children=[lower_node(c, b) for c in node.children_])
    raise BindingError(f"cannot lower IR node of type {node.type!r}")


def _lower_args(arguments: dict[str, Any]) -> dict[str, Any]:
    """Turn IR argument specs ({ref}/{const}) into runtime kwargs (Ref/literal)."""
    def resolve(spec: Any) -> Any:
        if isinstance(spec, dict) and set(spec) == {"object"}:
            return _lower_args(spec["object"])
        if isinstance(spec, dict) and set(spec) == {"ref"}:
            return Ref(spec["ref"])
        if isinstance(spec, dict) and set(spec) == {"const"}:
            return spec["const"]
        if isinstance(spec, dict):
            return {key: resolve(item) for key, item in spec.items()}
        if isinstance(spec, list):
            return [resolve(item) for item in spec]
        return spec

    return {name: resolve(spec) for name, spec in arguments.items()}


def _requirement_specs(requires: dict[str, Any]) -> dict[str, Any]:
    """Preconditions stay as data: `Action` resolves the {ref} against the live
    blackboard at call time, so a requirement is checked against the state the
    effect actually sees, not a snapshot taken when the tree was lowered."""
    return dict(requires or {})


def _lower_predict(sig: Signature) -> Predict:
    inputs = tuple(sig.inputs)
    sources = {alias: item.source for alias, item in sig.inputs.items()}
    outputs = (sig.output.name,) if sig.output else ()
    schemas = {sig.output.name: sig.output.schema} if sig.output else None
    context_system = sig.context_policy.get("system")
    return Predict(inputs=inputs, outputs=outputs, instructions=sig.instruction or None,
                   context_system=context_system if isinstance(context_system, str) else None,
                   output_schemas=schemas, signature_id=sig.id,
                   input_sources=sources, examples=sig.examples,
                   allow_abstain=bool(sig.context_policy.get("allow_abstain", False)),
                   bound_to=sig.context_policy.get("bound_to"))


def _lower_react(sig: Signature, b: RuntimeBindings, *, max_steps: int = 6) -> React:
    inputs = tuple(sig.inputs)
    sources = {alias: item.source for alias, item in sig.inputs.items()}
    outputs = (sig.output.name,) if sig.output else ("answer",)
    tools = [b.tool(t) for t in sig.tools]
    context_system = sig.context_policy.get("system")
    return React(inputs=inputs, outputs=outputs, tools=tools, instructions=sig.instruction or None,
                 context_system=context_system if isinstance(context_system, str) else None,
                 max_steps=max_steps,
                 input_sources=sources, examples=sig.examples)


__all__ = ["RuntimeBindings", "BindingError", "lower", "lower_node"]
