"""Read-only reconstruction and paired public B18 pilot metrics."""

import json
import sqlite3
from collections import Counter
from math import ceil
from pathlib import Path

from . import b18, grid, public
from .b18_tinker import LIMIT, MODELS, RATES


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_usage(usage, ledger, seen, model):
    for u in usage:
        key = u["id"]
        require(key in ledger and key not in seen, "unreserved or repeated request")
        seen.add(key)
        m, inputs, outputs, charge = ledger[key]
        usd = None if charge is None else charge / 1e9
        require(
            (m, inputs, outputs, usd) == (model, u["input_tokens"], u["output_tokens"], u["usd"]),
            "provider record does not match reservation",
        )


def read_ledger(path):
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        entries = list(db.execute("SELECT id,model,inputs,max_output,reserved,outputs,charged FROM calls ORDER BY id"))
    ledger = {}
    paid = pending = 0
    for key, model, inputs, limit, reserved, outputs, charge in entries:
        a, b = RATES[model]
        require(reserved == inputs * a + limit * b and paid + pending + reserved <= LIMIT, "invalid reservation")
        if charge is None:
            require(outputs is None, "unsettled usage")
            pending += reserved
        else:
            require(0 <= outputs <= limit and charge == inputs * a + outputs * b, "price mismatch")
            paid += charge
        ledger[key] = model, inputs, outputs, charge
    return ledger, dict(
        requests=len(ledger),
        settled_usd=paid / 1e9,
        outstanding_usd=pending / 1e9,
        cumulative_upper_usd=(paid + pending) / 1e9,
    )


def compare(direct, compiled, construction_usd):
    result = dict(break_even=None, saved_tokens_fraction=None, saved_calls_fraction=None, saved_usd_fraction=None)
    n = direct["executed"]
    if not n or compiled["executed"] != n or not direct["success"] or compiled["success"] < direct["success"]:
        return result
    for k, fields in {"tokens": ("input_tokens", "output_tokens"), "calls": ("calls",), "usd": ("usd",)}.items():
        if any(arm[f] is None for arm in [direct, compiled] for f in fields):
            continue
        before, after = (sum(arm[f] for f in fields) for arm in (direct, compiled))
        if before:
            result["saved_" + k + "_fraction"] = 1 - after / before
        if k == "usd" and construction_usd is not None and before > after:
            result["break_even"] = ceil(n * construction_usd / (before - after))
    return result


def read_rows(folder):
    return [json.loads(line) for line in (folder / "rows.jsonl").read_text().splitlines()]


def replay(row, case):
    host = case.fresh()
    require(host.request == row["request"], "request drift")
    if not row["executed"]:
        require(
            not row["turns"] and row["success"] is None and not row["audit"] and not row["effects"],
            "invalid unexecuted row",
        )
        return
    if row["arm"] != "compiled":
        for action, turn in zip(row["audit"], row["turns"], strict=False):
            response = {"key": "", "value": None, **json.loads(turn["response"])}
            require(response == {k: action[k] for k in ("name", "key", "value")}, "unobserved tool invocation")
            if "result" in action:
                require(action["result"] == turn["observation"], "changed model observation")
        require(len(row["turns"]) in (len(row["audit"]), len(row["audit"]) + 1), "turn count")
    for entry in row["audit"]:
        try:
            host.call(entry["name"], entry["key"], entry["value"])
        except Exception as exc:
            require(entry.get("error") == type(exc).__name__, "unexpected replay failure")
    require(host.audit == row["audit"] and row["effects"] == host.effects, "trace or effect drift")
    require(public.FAMILIES[case.family][2](host) == row["success"], "checker verdict changed")


def check_run(folder, cases, model, ledger, seen, *, original=False):
    rows = read_rows(folder)
    slot = json.loads((folder / "freeze.json").read_text())
    if slot.get("exported_sha256"):
        require(grid.sha(folder / "A8.jdsl") == slot["exported_sha256"], "changed package")
    if slot["admitted"]:
        require(slot["artifact"] == grid.sha(folder / "A8.jdsl"), "artifact mismatch")
        report = slot["verification"]
        require(report["status"] == "passed" and report["structural_ok"], "invalid admission")
    index = {case.name: case for case in cases}
    expected = {
        (c.name, a) for c in cases for a in (["training"] if c.split == "construction" else ["direct", "compiled"])
    }
    require({(r["case"], r["arm"]) for r in rows} == expected and len(rows) == len(expected), "incomplete product")
    parts = {a: [r for r in rows if r["arm"] == a] for a in ("training", "direct", "compiled")}
    require(slot["received"] == sum(r["success"] for r in parts["training"]), "training coverage")
    for row in rows:
        case = index[row["case"]]
        if original:
            h = case.fresh()
            marker = public.digest([h.request, h.ids, h.sources, sorted(h.maps.items()), h.registry, h.version])
        else:
            marker = public.validate([case])[case.name]
        require(marker == row["input_hash"], "input mismatch")
        if row["arm"] == "compiled":
            require(row["executed"] == slot["admitted"] and row["artifact"] == slot["artifact"], "bad routing")
        usage = row.get("usage", [])
        require(row["calls"] == len(usage), "wrong call count")
        check_usage(usage, ledger, seen, model)
        if row["executed"]:
            for field in ("input_tokens", "output_tokens", "usd"):
                total = sum(u[field] for u in usage) if all(u[field] is not None for u in usage) else None
                require(total == row[field], "usage mismatch")
        replay(row, case)

    result = {arm: b18._totals(part) for arm, part in parts.items()}
    result["comparison"] = compare(result["direct"], result["compiled"], result["training"]["usd"])
    result["artifact"] = slot["artifact"]
    result["build_failure"] = slot.get("failure")
    result["compile_seconds"] = slot["seconds"]
    result["failures"] = {
        arm: dict(Counter(r["failure"] for r in part if "failure" in r)) for arm, part in parts.items()
    }
    return result


TRIALS = {
    "deepseek": ("d01-deepseek", "deepseek-family-only/deepseek"),
    "qwen": ("d01-qwen-03", "families/qwen"),
}


def verify(base, ledger_path):
    ledger, metrics = read_ledger(ledger_path)
    seen = set()
    result = {"ledger": metrics, "initial": {}, "families": {}, "d01_followup": {}}
    for pending in ["d01-qwen", "d01-qwen-02"]:
        (row,) = read_rows(base / pending)
        check_usage(row["usage"], ledger, seen, MODELS[1])
        require(not row["success"] and row["usd"] is None, "incorrect uncertain attempt")
    for model, (label, (first, families)) in zip(MODELS, TRIALS.items(), strict=True):
        result["initial"][label] = check_run(base / first, b18.cases(), model, ledger, seen, original=True)
        root = base / families
        manifest = json.loads((root / "manifest.json").read_text())
        require(manifest["model"] == model and manifest["inputs"] == public.validate(public.portfolio()), "case drift")
        for module, sha in manifest["modules"].items():
            require(grid.sha(root.parent.parent / "family-source" / (module + ".py")) == sha, "changed family source")
        result["families"][label] = {
            family: check_run(root / family, [c for c in public.portfolio() if c.family == family], model, ledger, seen)
            for family in "DFS"
        }
        subset = json.loads((root / "D01/freeze.json").read_text())
        require(not subset["admitted"], "D01 requires evaluation")
        rows = [r for r in read_rows(root / "D") if r["case"].startswith("D01")]
        train = [r for r in rows if r["arm"] == "training"]
        require(
            sorted(train, key=lambda r: r["case"]) == sorted(read_rows(root / "D01"), key=lambda r: r["case"]),
            "D01 evidence mismatch",
        )
        require(subset["received"] == sum(row["success"] for row in train), "incorrect subset size")
        result["d01_followup"][label] = dict(
            training=b18._totals(train),
            direct=b18._totals([r for r in rows if r["arm"] == "direct"]),
            failure=subset["failure"],
            executed_compiled=0,
            planned_compiled=4,
        )
    require(seen == set(ledger), "unattributed reservation")
    return result


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = verify(args.base, args.ledger)
    if args.out:
        b18._write(args.out, result)
    print(result["ledger"])
    for model, families in result["families"].items():
        for family, r in families.items():
            print(
                model,
                family,
                r["training"]["success"],
                r["direct"]["success"],
                r["compiled"]["executed"],
                r["compiled"]["success"],
            )


if __name__ == "__main__":
    main()
