"""Bounded decision points in ordered, successful tool histories."""

from .recovery import Unsupported


def partition(group, index):
    choices = {}
    for example in group:
        key = example.steps[index].logical_tool if len(example.steps) > index else None
        choices.setdefault(key, []).append(example)
    return choices


def forks(examples):
    """Keep occurrence and preceding path, including retries and short exits."""
    if len(examples) > 32 or any(len(e.steps) > 64 for e in examples):
        raise Unsupported("decision tree exceeds trace limits")

    def walk(group, index):
        choices = partition(group, index)
        if len(choices) > 1:
            yield index, group
        for name in sorted(k for k in choices if k is not None):
            yield from walk(choices[name], index + 1)

    yield from walk(examples, 0)


def _predicates(group, index):
    """Use inputs and the latest completed producer only, never a fitted numeric cutoff."""
    from .recovery import fields

    common = set.intersection(*(set(e.inputs) for e in group))
    bounds = []
    for key in sorted(common):
        for path, values in fields(key, [e.inputs[key] for e in group]):
            if all(type(v) in (int, float) for v in values):
                bounds.append(path)
            elif all(type(v) in (str, bool) for v in values):
                for v in sorted(set(values), key=str):
                    yield {"eq": [{"ref": path}, {"const": v}]}
    if not index:
        return
    steps = [e.steps[index - 1] for e in group]
    store = steps[0].store
    if not store or any(s.store != store for s in steps):
        return
    if all(isinstance(s.result, list) for s in steps):
        rows = [row for s in steps for row in s.result]
        if rows and all(isinstance(r, dict) for r in rows):
            keys = sorted(k for k in rows[0] if k.isidentifier())
            for flag in keys:
                if not all(type(r.get(flag)) is bool for r in rows):
                    continue
                for field in keys:
                    if not all(
                        isinstance(r.get(field), str) and r[field].isascii() and r[field].isidentifier() for r in rows
                    ):
                        continue
                    tags = set.intersection(*({r[field] for r in s.result} for s in steps))
                    for tag in sorted(tags):
                        for value in ("true", "false"):
                            path = f"{store}[unique:{flag}={value}&{field}={tag}]"
                            for expected in (True, False):
                                yield {"eq": [{"ref": path}, {"const": expected}]}
    for path, values in fields(store, [s.result for s in steps]):
        if all(type(v) in (int, float) for v in values):
            for bound in bounds:
                for op in ("gt", "lte"):
                    yield {op: [{"ref": path}, {"ref": bound}]}
        if all(type(v) in (str, bool, int) for v in values):
            for v in sorted(set(values), key=str):
                yield {"eq": [{"ref": path}, {"const": v}]}


def decision_gates(examples, *, dev_world=None, authoritative_policy=None):
    """Test local branches through the normal support and semantic-domain checks."""
    from dataclasses import replace

    from jdsl.ir.expr import evaluate

    from .guard_contrast import CANDIDATE, GuardCandidate, _apply_policy, gate_guard_candidate

    gates = []
    for i, group in forks(examples):
        if i == 0 or any(len(e.steps) <= i for e in group):
            continue
        # Project the actual observed histories through the next operation.
        # A later use of the same tool must not count as taking it here.
        windows = [replace(e, steps=e.steps[: i + 1]) for e in group]
        states = [{**e.inputs, **e.steps[i].state_before} for e in group]
        predicates = list(_predicates(group, i))
        for tool, positives in partition(group, i).items():
            occurrence = sum(s.logical_tool == tool for s in group[0].steps[:i])
            matches = [
                p
                for p in predicates
                if all(
                    evaluate(p, state) == (e.steps[i].logical_tool == tool)
                    for e, state in zip(group, states, strict=True)
                )
            ]
            if not matches:
                import itertools

                for a, b in itertools.combinations(predicates, 2):
                    if "eq" not in a or "eq" not in b:
                        continue
                    compound = {"and": [a, b]}
                    if all(
                        evaluate(compound, state) == (e.steps[i].logical_tool == tool)
                        for e, state in zip(group, states, strict=True)
                    ):
                        matches.append(compound)
            origin = dict(kind="observed_fork", index=i, episodes=sorted(e.episode_id for e in group))
            candidate = GuardCandidate(
                tool,
                occurrence=occurrence,
                origin=origin,
                positive_support=len(positives),
                negative_support=len(group) - len(positives),
            )
            if len(matches) == 1:
                candidate.status = CANDIDATE
                candidate.expression = matches[0]
                candidate.grammar = "equality" if "eq" in matches[0] else "numeric_comparison"
                if "and" in matches[0]:
                    candidate.grammar = "conjunction"
                if "[unique:" in str(matches[0]):
                    candidate.grammar = "unique_row"
            else:
                candidate.reason = "ambiguous" if matches else "missing discriminator"
            candidate = _apply_policy(candidate, authoritative_policy)
            gates.append(gate_guard_candidate(candidate, windows, dev_world=dev_world))
    return gates


def recover_tree(examples, name, gates):
    """Emit only complete bounded trees. A failed path never becomes a shorter success."""
    from jdsl.ir.schema import BehaviorIR, IRAction, IRGuard, IRSelector, IRSequence
    from jdsl.package import NodeProvenance

    from .recovery import bind, stable
    from .staticize import CompiledBehavior

    if (
        len(examples) > 32
        or len({e.episode_id for e in examples}) != len(examples)
        or any(
            not e.finished or not e.success or e.decisions or len(e.steps) > 64 or any(not s.ok for s in e.steps)
            for e in examples
        )
    ):
        raise Unsupported("incomplete, duplicated or non-deterministic history")
    decisions = [g for g in gates if g.origin.get("kind") == "observed_fork"]
    blocked = [
        f"{g.origin['index']}:{g.tool} ({','.join(g.validation['problems'])})" for g in decisions if not g.eligible
    ]
    if blocked:
        raise Unsupported("unsupported transitions: " + "; ".join(blocked))
    used = []
    tools = set()
    provenance = []

    def record(node, group, reason):
        provenance.append(
            NodeProvenance(node.id, source_episodes=sorted(e.episode_id for e in group), rationale_summary=reason)
        )
        return node

    def walk(group, index, label, depth):
        if depth > 8:
            raise Unsupported("fork nesting limit")
        nodes = []
        while True:
            choices = partition(group, index)
            if None in choices:
                if len(choices) != 1:
                    raise Unsupported("unobserved stop predicate")
                return nodes
            uid = f"{label}_{index}"
            if len(choices) > 1:
                arms = []
                ids = sorted(e.episode_id for e in group)
                for j, tool in enumerate(sorted(choices)):
                    gate = next(
                        (
                            g
                            for g in decisions
                            if g.origin["index"] == index and g.tool == tool and g.origin["episodes"] == ids
                        ),
                        None,
                    )
                    if not gate:
                        raise Unsupported("missing branch evidence")
                    tag = f"{uid}_case{j}"
                    guard = IRGuard(type="guard", id=tag + "_when", expression=gate.expression)
                    used.append(gate)
                    body = walk(choices[tool], index, tag, depth + 1)
                    arms.append(
                        IRSequence(
                            type="sequence", id=tag, children_=[record(guard, group, "pre-dispatch contrast"), *body]
                        )
                    )
                nodes.append(IRSelector(type="selector", id=uid, children_=arms))
                return nodes
            if len({stable([(s.arguments, s.result) for s in e.steps]) for e in group}) < 2:
                raise Unsupported("insufficient independent producer observations")
            inputs = set.intersection(*(set(e.inputs) for e in group))
            sources = {k: [e.inputs[k] for e in group] for k in inputs}
            for j in range(index):
                store = group[0].steps[j].store
                if (
                    not store
                    or not store.isidentifier()
                    or store in sources
                    or any(e.steps[j].store != store for e in group)
                ):
                    raise Unsupported("ambiguous producer identity")
                sources[store] = [e.steps[j].result for e in group]
            step = group[0].steps[index]
            if any(e.steps[index].arguments.keys() != step.arguments.keys() for e in group):
                raise Unsupported("argument shape divergence")
            args = {k: bind([e.steps[index].arguments[k] for e in group], sources) for k in step.arguments}
            action = IRAction(type="action", id=uid, tool=step.logical_tool, arguments=args, store=step.store)
            nodes.append(record(action, group, "joint binding from observed prior stores"))
            tools.add(step.logical_tool)
            index += 1

    root = IRSequence(type="sequence", id=name + "_flow", children_=walk(examples, 0, "tree", 0))
    for g in used:
        g.emitted = True
    return CompiledBehavior(
        ir=BehaviorIR(root=root),
        provenance=provenance,
        required_capabilities=sorted(tools),
        stats=dict(joint_recovery=True, decisions=len(used), inputs=sorted(examples[0].inputs)),
    )
