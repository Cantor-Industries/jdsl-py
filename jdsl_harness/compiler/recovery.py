"""Conservative joint inference over successful observed traces."""

import json

_MAX_TRACE_STEPS = 64
_MAX_BRANCH_EPISODES = 32
_MAX_TOTAL_STEPS = _MAX_TRACE_STEPS * _MAX_BRANCH_EPISODES


def stable(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def select_path(collections, targets):
    """Find one invariant discriminator across changing list positions."""
    if not collections or not all(
        isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows) for rows in collections
    ):
        return None
    choices = []
    for field, value in collections[0][0].items():
        if not isinstance(value, bool):
            continue
        for flag in (True, False):
            selected = [[(i, r) for i, r in enumerate(rows) if r.get(field) is flag] for rows in collections]
            if any(len(found) != 1 for found in selected) or (
                len(selected) > 1 and len({found[0][0] for found in selected}) < 2
            ):
                continue
            for attr in selected[0][0][1]:
                if all(
                    attr in found[0][1] and stable(found[0][1][attr]) == stable(target)
                    for found, target in zip(selected, targets, strict=True)
                ):
                    choices.append((field, flag, attr))
    return choices[0] if len(choices) == 1 else None


class Unsupported(ValueError):
    """There is no unique evidence-backed expression."""


class AmbiguousOperand(Unsupported):
    """Several varying producers agree on every observed call."""


def fields(path, values):
    yield path, values
    if all(isinstance(v, dict) for v in values):
        for k in sorted(set.intersection(*(set(v) for v in values))):
            if k.isidentifier():
                yield from fields(f"{path}.{k}", [v[k] for v in values])


def bind(values, sources):
    single = len(values) == 1
    if not single and len({stable(v) for v in values}) == 1:
        return {"const": values[0]}
    matches = []
    for name, column in sources.items():
        for path, items in fields(name, column):
            if stable(items) == stable(values) and (not single or values[0] is not None):
                matches.append(path)
            selected = select_path(items, values)
            if selected:
                field, flag, attr = selected
                if field.isidentifier() and attr.isidentifier():
                    matches.append(f"{path}[?{field}={str(flag).lower()}].{attr}")
    if len(matches) == 1:
        return {"ref": matches[0]}
    if len(matches) > 1 and not single:
        raise AmbiguousOperand("indistinguishable producer paths: " + ", ".join(sorted(matches)))
    if not matches and all(isinstance(v, dict) and v.keys() == values[0].keys() for v in values):
        return {"object": {k: bind([v[k] for v in values], sources) for k in values[0]}}
    if single and not matches:
        return {"const": values[0]}
    raise Unsupported("ambiguous or unsupported varying argument")


def recover(episodes, name, *, gates=None):
    """One bounded fork/join, with exact cross-example argument evidence."""
    from jdsl.ir.schema import BehaviorIR, IRAction, IRGuard, IRSelector, IRSequence
    from jdsl.package import NodeProvenance

    from .staticize import CompiledBehavior

    # Matching columns on a single route is linear in the recorded steps.
    # Keep the original maximum work while allowing more short observations.
    if not episodes or sum(len(e.steps) for e in episodes) > _MAX_TOTAL_STEPS:
        raise Unsupported("outside joint recovery step budget")
    if any(
        not e.success or not e.finished or e.decisions or not 1 <= len(e.steps) <= _MAX_TRACE_STEPS
        or any(not s.ok for s in e.steps)
        for e in episodes
    ):
        raise Unsupported("requires complete successful deterministic traces")
    if len({e.episode_id for e in episodes}) != len(episodes):
        raise Unsupported("duplicate episode identity")
    groups = {}
    for e in episodes:
        shape = tuple(s.logical_tool for s in e.steps)
        groups.setdefault(shape, []).append(e)
    if len(groups) > 1 and len(episodes) > _MAX_BRANCH_EPISODES:
        raise Unsupported("outside branch recovery episode budget")
    if len(groups) > 2 or len(episodes) > 1 and any(len(group) < 2 for group in groups.values()):
        raise Unsupported("insufficient repeated branch evidence")
    for group in groups.values():
        observations = {stable([e.inputs, [(s.arguments, s.result) for s in e.steps]]) for e in group}
        if len(episodes) > 1 and len(observations) < 2:
            raise Unsupported("duplicate observations cannot establish a branch")
    shapes = sorted(groups)
    n = min(map(len, shapes))
    prefix = 0
    while prefix < n and len({s[prefix] for s in shapes}) == 1:
        prefix += 1
    suffix = 0
    while suffix < n - prefix and len({s[-1 - suffix] for s in shapes}) == 1:
        suffix += 1
    if not prefix or any(len(s) == prefix + suffix for s in shapes) and len(groups) > 1:
        raise Unsupported("no shared prefix or empty alternative")
    common = set.intersection(*(set(e.inputs) for e in episodes))
    sources = {k: [e.inputs[k] for e in episodes] for k in sorted(common) if k.isidentifier()}
    provenance = []
    caps = set()

    def record(uid, group, reason):
        provenance.append(NodeProvenance(uid, source_episodes=[e.episode_id for e in group], rationale_summary=reason))

    def actions(group, indices, env, label):
        nodes = []
        for i in indices:
            steps = [e.steps[i] for e in group]
            s = steps[0]
            # Normalize capture-local names. Mutually exclusive arms use the same
            # output slots counted backwards from their continuation.
            store = (
                f"fork_out_{len(indices) - len(nodes)}" if label.startswith("branch_") else f"{label}_out_{len(nodes)}"
            )
            if any(t.arguments.keys() != s.arguments.keys() for t in steps) or store in env:
                raise Unsupported("incompatible action columns or shadowed store")
            args = {k: bind([t.arguments[k] for t in steps], env) for k in s.arguments}
            uid = f"{label}_{len(nodes)}"
            nodes.append(IRAction(type="action", id=uid, tool=s.logical_tool, arguments=args, store=store))
            env[store] = [t.result for t in steps]

            def dependencies(spec):
                if "ref" in spec:
                    yield spec["ref"]
                for value in spec.get("object", {}).values():
                    yield from dependencies(value)

            refs = {k: list(dependencies(spec)) for k, spec in args.items()}
            record(uid, group, "Observed producer paths: " + stable(refs))
            caps.add(s.logical_tool)
        return nodes

    accepted = []
    children = actions(episodes, range(prefix), sources, "common")
    if len(groups) > 1:
        partitions = []
        for path, values in sources.items():
            for field, column in fields(path, values):
                if not all(type(v) in (bool, str) for v in column):
                    continue
                by_shape = {}
                for e, v in zip(episodes, column, strict=True):
                    by_shape.setdefault(tuple(s.logical_tool for s in e.steps), set()).add(v)
                if all(len(v) == 1 for v in by_shape.values()) and len(set(column)) == len(groups):
                    partitions.append((field, by_shape))
        if len(partitions) != 1:
            raise Unsupported("no unique observable discriminator")
        field, partition = partitions[0]
        arms = []
        outputs = []
        for j, shape in enumerate(shapes):
            group = groups[shape]
            tag = f"branch_{j}"
            env = {
                k: [col[i] for i, e in enumerate(episodes) if tuple(t.logical_tool for t in e.steps) == shape]
                for k, col in sources.items()
            }
            expr = {"eq": [{"ref": field}, {"const": next(iter(partition[shape]))}]}
            if gates is not None:
                original = field
                for step_index in range(prefix):
                    store = group[0].steps[step_index].store
                    if store and field.split(".")[0] == f"common_out_{step_index}":
                        original = store + field[len(f"common_out_{step_index}") :]
                expected = {"eq": [{"ref": original}, expr["eq"][1]]}
                gate = next(
                    (
                        g
                        for g in gates
                        if g.eligible
                        and g.expression == expected
                        and g.tool == shape[prefix]
                        and g.occurrence == shape[:prefix].count(g.tool)
                        and g.origin.get("kind") == "categorical_partition"
                    ),
                    None,
                )
                if gate is None:
                    raise Unsupported("branch predicate did not pass the contrast gate")
                accepted.append(gate)
            guard = IRGuard(type="guard", id=tag + "_when", expression=expr)
            record(guard.id, episodes, "Observed partition: " + stable(expr))
            body = actions(group, range(prefix, len(shape) - suffix), env, tag)
            arms.append(IRSequence(type="sequence", id=tag, children_=[guard, *body]))
            outputs.append({k: dict(zip(map(id, group), env[k], strict=True)) for k in env.keys() - sources.keys()})
        children.append(IRSelector(type="selector", id="choice", children_=arms))
        for store in sorted(set.intersection(*(set(out) for out in outputs))):
            column = {key: value for out in outputs for key, value in out[store].items()}
            sources[store] = [column[id(e)] for e in episodes]
        children.extend(actions(episodes, range(-suffix, 0), sources, "join"))
    for gate in accepted:
        gate.emitted = True
    ir = BehaviorIR(root=IRSequence(type="sequence", id=name + "_flow", children_=children))
    return CompiledBehavior(
        ir=ir,
        provenance=provenance,
        required_capabilities=sorted(caps),
        stats=dict(inputs=sorted(common), joint_recovery=True, prefix=prefix, suffix=suffix, alternatives=len(groups)),
    )
