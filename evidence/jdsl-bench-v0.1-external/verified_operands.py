"""Freeze the unchanged B16 FinQA experiment, then measure prediction and binding separately."""

import argparse
import json
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from finqa_divisor_audit import PLAN_SHA, construction

from jdsl.package.load import load_package
from jdsl_harness.eval import finqa_probe as fp
from jdsl_harness.eval.workflows import grid


def read(path):
    return json.loads(path.read_bytes())


def source_hashes():
    from importlib import import_module

    from jdsl_harness.compiler import recovery

    staticize = import_module("jdsl_harness.compiler.staticize")

    return {p.name: grid.sha(p) for p in map(Path, [__file__, fp.__file__, recovery.__file__, staticize.__file__])}


def freeze(base, out):
    cases = construction(base)
    fp.build(base / "finqa/dev.json", out)
    seal(base, out, cases)


def seal(base, out, cases):
    plan = read(out / "plan.json")
    if grid.sha(out / "plan.json") != PLAN_SHA or plan["training_target"] != list(cases):
        raise ValueError("changed split or protocol")
    if grid.sha(out / "questions.json") != grid.sha(base / "finqa-01/questions.json"):
        raise ValueError("changed public inputs")
    slot = read(out / "slot.json")
    if slot["episodes"] != len(cases) or slot["grades"] != 84:
        raise ValueError("wrong construction evidence")
    identity = dict(
        source=source_hashes(),
        slot=grid.sha(out / "slot.json"),
        plan=PLAN_SHA,
        questions=grid.sha(out / "questions.json"),
        artifact=slot["artifact"],
    )
    if slot["artifact"]:
        path = out / "A8.jdsl"
        if grid.sha(path) != slot["artifact"]:
            raise ValueError("package changed")
        loaded = load_package(path)
        sources = {r.node_id: set(r.source_episodes) for r in loaded.provenance}
        expected = {fp.capture(c).episode_id for c in cases.values()}
        actions = [a for a in loaded.ir.walk() if a.type == "action"]
        if len(actions) != 2 or any(sources[a.id] != expected for a in actions):
            raise ValueError("missing producer history")
        identity["steps"] = [
            dict(tool=a.tool, arguments=a.arguments, store=a.store, source_episodes=len(sources[a.id])) for a in actions
        ]
    fp.save(out / "freeze.json", identity)


def verify(out):
    identity = read(out / "freeze.json")
    if source_hashes() != identity["source"] or identity["plan"] != PLAN_SHA:
        raise ValueError("source or split mismatch")
    for k in ("slot", "plan", "questions"):
        if grid.sha(out / (k + ".json")) != identity[k]:
            raise ValueError("modified " + k)
    if identity["artifact"] and grid.sha(out / "A8.jdsl") != identity["artifact"]:
        raise ValueError("modified package")
    return identity


def execute(out):
    # Expose only the original questions/tables, their hashes and frozen bytes.
    identity = verify(out)
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        fp.save(root / "plan.json", dict(questions=identity["questions"], source=grid.sha(Path(fp.__file__))))
        fp.save(root / "slot.json", dict(artifact=identity["artifact"]))
        shutil.copyfile(out / "questions.json", root / "questions.json")
        if identity["artifact"]:
            shutil.copyfile(out / "A8.jdsl", root / "A8.jdsl")
        fp.execute(root)
        with (out / "predictions.jsonl").open("xb") as f:
            f.write((root / "predictions.jsonl").read_bytes())
    verify(out)
    fp.save(
        out / "prediction-seal.json",
        dict(rows=grid.sha(out / "predictions.jsonl"), freeze=grid.sha(out / "freeze.json")),
    )


def check_operations(row):
    request = row["request"]
    steps = row["operations"]
    if len(steps) != 2:
        return False
    first, second = steps
    delta = request["left"] - request["right"]
    return (
        first["operation"] == "subtract"
        and first["args"] == [request["left"], request["right"]]
        and first["value"] == delta
        and second["operation"] == "divide"
        and second["args"] == [delta, request["divisor"]]
        and row["prediction"] == second["value"] == delta / request["divisor"]
    )


def assess(base, out):
    identity = verify(out)
    seal = read(out / "prediction-seal.json")
    if seal != dict(rows=grid.sha(out / "predictions.jsonl"), freeze=grid.sha(out / "freeze.json")):
        raise ValueError("modified predictions")
    dev = base / "finqa/dev.json"
    fp.score(dev, out)
    cases = {c["id"]: c for c in fp.read(dev)}
    rows = [json.loads(line) for line in (out / "predictions.jsonl").read_text().splitlines()]
    targets = {r["index"]: r for r in read(out / "score.json")["results"]}
    totals = Counter()
    details = []
    for i, row in enumerate(rows):
        if row["artifact"] != identity["artifact"]:
            raise ValueError("row artifact mismatch")
        if not identity["artifact"] or row["request"] is None:
            continue
        bound = check_operations(row)
        totals["all_invalid_executions"] += not bound
        if i not in targets:
            continue
        target = targets[i]
        match = fp.TARGET.fullmatch(cases[target["id"]]["qa"]["program"])
        values = [fp.number(value) for value in match.groups()]
        if any(v is None for v in values):
            totals["unsupported_annotation"] += 1
            continue
        wrong = [k for k, v in zip(("left", "right", "divisor"), values, strict=True) if row["request"][k] != float(v)]
        totals["incorrect_execution"] += not bound
        totals["exact_inputs"] += not wrong
        totals["wrong_input_rows"] += bool(wrong)
        totals["wrong_divisor"] += "divisor" in wrong
        details.append(dict(index=i, correct=target["correct"], bound=bound, wrong_selected_inputs=wrong))
    fp.save(out / "operand-results.json", dict(counts=totals, details=details))
    print(dict(totals))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("command", choices=("freeze", "execute", "assess"))
    args = parser.parse_args()
    if args.command == "freeze":
        freeze(args.base, args.out)
    elif args.command == "execute":
        execute(args.out)
    else:
        assess(args.base, args.out)
