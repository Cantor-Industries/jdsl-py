"""Verify the saved journal by matching its calls to IR and replaying host calls only."""

import json
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from provenance import ARTIFACT, BASE, EXPECTED, dump, load, require, sha
from science_order_audit import DECISIONS, audit_host, construction_roots, first_error, replay

from jdsl.ir.expr import evaluate, resolve_or_raise
from jdsl.package import load_package
from jdsl_harness.eval.workflows import public


def wire(x):
    return json.loads(public.encode(x))


def same(x, y):
    return public.encode(x) == public.encode(y)


def checked_package():
    require(sha(ARTIFACT) == EXPECTED["C/A8.jdsl"], "unexpected package bytes")
    return load_package(ARTIFACT)


def argument(spec, state):
    if set(spec) == {"const"}:
        return spec["const"]
    if set(spec) == {"ref"}:
        return resolve_or_raise(spec["ref"], state)
    if set(spec) == {"object"}:
        return {k: argument(v, state) for k, v in spec["object"].items()}
    raise ValueError("unexpected argument structure")


def match_ir(model, request, audit):
    """Identify action nodes from the saved path. No tools, execution, or new observations."""
    state = {"request": request}
    ops = []
    guards = []

    def visit(node):
        if node.type == "sequence":
            for item in node.children_:
                visit(item)
        elif node.type == "selector":
            choices = []
            for arm in node.children_:
                guard = arm.children_[0]
                require(guard.type == "guard", "unguarded selector")
                held = evaluate(guard.expression, state)
                guards.append(dict(before=len(ops) + 1, node=guard.id, held=held))
                if held:
                    choices.append(arm)
            require(len(choices) == 1, f"#{len(ops) + 1}: {len(choices)} active alternatives")
            for item in choices[0].children_[1:]:
                visit(item)
        elif node.type == "action":
            i = len(ops)
            require(i < len(audit), f"missing call #{i + 1}")
            row = audit[i]
            args = {k: argument(v, state) for k, v in node.arguments.items()}
            require(
                row["name"] == node.tool and same(args, {"key": row["key"], "value": row["value"]}),
                f"#{i + 1}: arguments or name disagree with {node.id}",
            )
            require(node.store not in state, f"#{i + 1}: shadowed result")
            state[node.store] = wire(row["result"])
            ops.append(
                dict(
                    ordinal=i + 1, action_node=node.id, tool=node.tool, store=node.store, call_digest=public.digest(row)
                )
            )
        else:
            raise ValueError("unexpected node type " + node.type)

    visit(model.ir.root)
    require(len(ops) == len(audit), "trailing operations")
    return dict(action_map=ops, guards=guards)


def classify(host):
    if len(host.effects) != 1:
        return "invalid"
    effect = host.effects[0]
    if effect["tool"] == "mark_unverifiable":
        return {
            "fit": "fit exhaustion",
            "solver": "solver exhaustion",
            "profile": "profile refusal",
            "rank": "rank refusal",
            "domain": "domain refusal",
        }.get(effect["reason"], "other")
    if effect["tool"] != "stage_result":
        return "invalid"
    tools = Counter(r["name"] for r in host.audit)
    if tools["integrate"]:
        return "rate completion"
    if tools["solve_dynamics"] == 2:
        return "successful restart"
    return "decay completion"


def numeric(host):
    effect = host.effects[0]
    if effect["tool"] != "stage_result":
        return None
    rates = {s["t"]: 2 * Fraction(s["raw"]) + 1 for s in host.samples}
    if host.request["model"] == "rate":
        truth = Fraction(4, 6) * (rates[0] + 4 * rates[2] + rates[4])
        operation = "integrate"
    else:
        truth = rates[0] * (rates[1] / rates[0]) ** 4
        operation = "solve_dynamics"
    final = {row["name"]: row for row in host.audit}
    value = effect["value"]
    tol = host.request["tolerance"]
    error = abs(Fraction(value["estimate"]) - truth)
    fit = [row for row in host.audit if row["name"] == "compute_residuals" and row["key"] == "fit"][-1]
    return dict(
        truth=str(truth),
        absolute_error=float(error),
        tolerance=tol,
        unit=effect["reason"],
        within_tolerance=error <= tol,
        bound_in_range=tol <= value["bound"] <= 2 * tol,
        current_estimate=same(value["estimate"], final[operation]["result"]),
        bound_equals_observation=same(value["bound"], final["estimate_uncertainty"]["result"]),
        uncertainty_uses_fit_residual=same(fit["result"], final["estimate_uncertainty"]["value"]),
    )


def integrity(host, audit, effects, terminal, count):
    errors = []
    for i, (actual, saved) in enumerate(zip(host.audit, audit, strict=False), 1):
        if not same(actual, saved):
            errors.append(
                dict(
                    ordinal=i,
                    fields=[
                        k
                        for k in sorted(set(actual) | set(saved))
                        if k not in actual or k not in saved or not same(actual[k], saved[k])
                    ],
                )
            )
    if not len(host.audit) == len(audit) == count:
        errors.append(dict(ordinal=min(len(host.audit), len(audit), count) + 1, fields=["length"]))
    if not same(host.effects, effects):
        errors.append(
            dict(ordinal=next((i for i, r in enumerate(audit, 1) if r["name"] in DECISIONS), None), fields=["effects"])
        )
    if not host.closed or not host.audit or host.audit[-1].get("result") != terminal:
        errors.append(dict(ordinal=len(host.audit), fields=["publication"]))
    return errors


def retained(model):
    manifest = load(BASE / "manifest.json")
    roots = {r["seed"]: public.Root(**r) for r in manifest["evaluation"]}
    hashes = public.validate(list(roots.values()))
    saved = [json.loads(line) for line in (BASE / "C/grid/runs.jsonl").read_text().splitlines()]
    require(len(saved) == 20 and {r["seed"] for r in saved} == set(roots), "different root set")
    verdicts = []
    for row in saved:
        root = roots[row["seed"]]
        require(
            row["run_id"] == f"S:s01:{root.seed}:A8:0"
            and row["condition"] == root.name[:3]
            and row["branch"] == row["condition"]
            and row["initial_state_hash"] == hashes[root.name]
            and row["artifact"] == sha(ARTIFACT),
            "row identity mismatch",
        )
        host, err = replay(root, row["audit"])
        errors = integrity(host, row["audit"], row["effects"], row["terminal"], row["tool_calls"])
        if err:
            errors.append(err)
        try:
            mapping = match_ir(model, host.request, row["audit"])
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            errors.append(dict(ir_error=str(exc)))
            mapping = {}
        verdict = audit_host(host)
        verdicts.append(
            dict(
                root=root.name,
                run_id=row["run_id"],
                terminal=row["terminal"],
                saved=row["success"],
                **verdict,
                first_error=first_error(host, verdict),
                reconstruction_errors=errors,
                path=classify(host),
                numerical=numeric(host),
                effects=host.effects,
                **mapping,
            )
        )
    return wire(verdicts)


def training_alignment(model, controls):
    """Compare per-action and per-guard support to the saved capture indices."""
    records = load(BASE / "C/records.json")
    by_root = {r["root"]: r for r in records}
    require(set(by_root) == set(controls["references"]) == {r.name for r in construction_roots()}, "different C roots")
    source = defaultdict(set)
    coverage = defaultdict(lambda: {True: set(), False: set()})
    for name, ref in controls["references"].items():
        record = by_root[name]
        require(same(record["record"], {"request": ref["request"], "trace": ref["trace"]}), "reference differs " + name)
        matches = match_ir(model, ref["request"], ref["trace"])
        for action in matches["action_map"]:
            source[action["action_node"]].add(record["episode"])
        for item in matches["guards"]:
            source[item["node"]].add(record["episode"])
            coverage[item["node"]][item["held"]].add(name)
    require(
        dict(source) == {p.node_id: set(p.source_episodes) for p in model.provenance}, "per-node provenance mismatch"
    )
    ledger = load(BASE / "C/support.json")
    checked = []
    for n in model.ir.walk():
        if n.type != "guard":
            continue
        found = [
            entry
            for entry in ledger
            if entry["expression"] == n.expression
            and set(entry["positive"]) == coverage[n.id][True]
            and set(entry["negative"]) == coverage[n.id][False]
        ]
        require(len(found) == 1, "guard ledger mismatch " + n.id)
        checked.append(
            dict(
                node=n.id,
                after=found[0]["after"],
                tool=found[0]["tool"],
                positive=len(coverage[n.id][True]),
                negative=len(coverage[n.id][False]),
            )
        )
    return dict(matching_records=len(records), per_node_evidence=len(source), guards=checked)


def run(controls):
    model = checked_package()
    training = training_alignment(model, controls)
    rows = retained(model)
    return dict(
        source=str(BASE / "C/grid/runs.jsonl"),
        sha256=sha(BASE / "C/grid/runs.jsonl"),
        method="recorded inputs replayed on matching hosts, IR correspondence checked without ticking A8",
        training=training,
        rows=rows,
        counts={
            "recorded": sum(r["saved"] for r in rows),
            "original": sum(r["original"] for r in rows),
            "supplementary": sum(r["supplementary"] for r in rows),
            "integrity_errors": sum(bool(r["reconstruction_errors"]) for r in rows),
            "matched_actions": sum(len(r.get("action_map", [])) for r in rows),
        },
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("controls", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = run(load(args.controls))
    dump(args.output, result)
    print(result["counts"])
