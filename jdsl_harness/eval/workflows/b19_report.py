"""Read-only B19 checks and paired differences for the same public inputs."""

import json
import sqlite3
from collections import Counter
from copy import deepcopy
from pathlib import Path

from jdsl_harness.compiler.reuse import audit_bindings

from . import b18, b18_families, b18_report, b19, grid, public
from .b18_report import check_usage, read_ledger, read_rows, require
from .b18_tinker import MODELS, SLUGS

BASE = Path("evidence/jdsl-bench-v0.1-b18")


def paired(first, second):
    def index(rows):
        data = {r["case"]: r for r in rows}
        require(len(data) == len(rows), "duplicate case")
        return data

    a, b = index(first), index(second)
    require(a.keys() == b.keys(), "mismatched allocation")
    both = []
    for key, r in a.items():
        other = b[key]
        require(other["input_hash"] == r["input_hash"], "case identity changed")
        if r["executed"] and other["executed"]:
            both.append((r, other))
    left = b18._totals([r for r, _ in both])
    right = b18._totals([s for _, s in both])
    delta = (
        {
            key: right[key] - left[key]
            for key in left
            if key not in ("planned", "executed") and None not in (left[key], right[key])
        }
        if both
        else None
    )
    return dict(
        pairs=len(both),
        gained=sum((not r["success"]) and s["success"] for r, s in both),
        lost=sum(r["success"] and not s["success"] for r, s in both),
        delta=delta,
        first=left,
        second=right,
    )


def replay(row, case, manifest):
    normalized = deepcopy(row)
    require(row["input_hash"] == manifest["inputs"][case.name], "input mismatch")
    if row["arm"] != "compiled":
        history = [
            dict(role="system", content=manifest["instructions"][case.family]),
            dict(role="user", content=public.encode(row["request"])),
        ]
        for i, t in enumerate(normalized["turns"]):
            require(t["messages"] == history, "changed message history")
            if "dispatched" in t:
                name, key, value = b19.parse(case.family, t["response"])
                require(t["dispatched"] == dict(name=name, key=key, value=value), "schema mismatch")
                if "observation" in t:
                    history += [
                        dict(role="assistant", content=t["response"]),
                        dict(role="user", content=public.encode(t["observation"])),
                    ]
                t["response"] = public.encode(t["dispatched"])
            else:
                require(i == len(row["turns"]) - 1 and not row["success"], "unexplained missing action")
    b18_report.replay(normalized, case)


def compare_family(folder, baseline, f, manifest, ledger, seen):
    rows = read_rows(folder)
    train, ev = b18_families.split(f)
    cases = {c.name: c for c in train + ev}
    slot = json.loads((folder / "freeze.json").read_text())
    parts = {a: [r for r in rows if r["arm"] == a] for a in ("training", "direct", "compiled")}
    require(len(rows) == 50 and sum(r["success"] for r in parts["training"]) == slot["received"], "coverage drift")
    if "exported_sha256" in slot:
        require(slot["exported_sha256"] == grid.sha(folder / "A8.jdsl"), "modified package")
    if slot["admitted"]:
        report = slot["verification"]
        require(
            slot["artifact"] == slot["exported_sha256"]
            and report["status"] == "passed"
            and report["structural_ok"]
            and not report["counts"]["unknown"]
            and not report["counts"]["failed"],
            "unverified artifact",
        )
        ir = grid.load_package(folder / "A8.jdsl").ir.to_dict()
        require(not audit_bindings(ir, allowed=b19.CONTROL_VALUES), "unsafe binding")
    comparisons = {}
    for arm, group in parts.items():
        expected = train if arm == "training" else ev
        require(Counter(r["case"] for r in group) == Counter(c.name for c in expected), "product mismatch")
        for r in group:
            if arm == "compiled":
                require(r["executed"] == slot["admitted"] and r["artifact"] == slot["artifact"], "wrong admission")
            else:
                require(r["executed"], "missing execution")
            usage = r.get("usage", [])
            require(r["calls"] == len(usage), "call count drift")
            check_usage(usage, ledger, seen, manifest["model"])
            if r["executed"]:
                for field in ("input_tokens", "output_tokens", "usd"):
                    values = [u[field] for u in usage]
                    require(r[field] == (sum(values) if None not in values else None), "usage total drift")
            replay(r, cases[r["case"]], manifest)
        comparisons[arm] = paired([r for r in baseline if r["arm"] == arm], group)
    return dict(
        b18_to_b19=comparisons,
        build=slot,
        totals={k: b18._totals(v) for k, v in parts.items()},
        failure_counts={a: dict(Counter(r["failure"] for r in group if "failure" in r)) for a, group in parts.items()},
        direct_to_compiled=paired(parts["direct"], parts["compiled"]),
    )


def verify(base, ledger_path):
    ledger, metrics = read_ledger(ledger_path)
    prior, initial = read_ledger(BASE / "b18-spend.sqlite")

    def historical(path):
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            return db.execute("select * from calls where id<=1516 order by id").fetchall()

    require(len(prior) == 1516 and historical(ledger_path) == historical(BASE / "b18-spend.sqlite"), "B18 ledger drift")
    seen = set(prior)
    results = dict(cumulative=metrics, incremental={k: round(metrics[k] - initial[k], 9) for k in metrics}, models={})
    for model in MODELS:
        slug = SLUGS[model]
        folder = base / slug
        baseline = BASE / "b18-01" / b18_report.TRIALS[slug][1]
        manifest = json.loads((folder / "manifest.json").read_text())
        require(manifest["model"] == model and manifest["inputs"] == public.validate(public.portfolio()), "root drift")
        require(
            manifest["instructions"] == {k: b19.prompt(k) for k in "DFS"} and manifest["schemas"] == b19.SCHEMAS,
            "prompt or schema drift",
        )
        require(manifest["sources"] == grid.contract()["sources"], "environment drift")
        for module, sha in manifest["modules"].items():
            here = Path(__file__).parent
            source = here.parents[1] / "compiler" / module if module in ("reuse.py", "staticize.py") else here / module
            require(grid.sha(source) == sha, "source drift " + module)
        families = results["models"][slug] = {}
        for f in "DFS":
            families[f] = compare_family(folder / f, read_rows(baseline / f), f, manifest, ledger, seen)
    require(set(ledger) == seen, "unattributed ledger entries")
    return results


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = verify(args.base, args.ledger)
    if args.out:
        b18._write(args.out, report)
    print(report["cumulative"], report["incremental"])
    for model, families in report["models"].items():
        for f, r in families.items():
            paired_direct = r["b18_to_b19"]["direct"]
            print(
                model,
                f,
                r["build"]["received"],
                r["totals"]["direct"]["success"],
                paired_direct["gained"],
                paired_direct["lost"],
                r["totals"]["compiled"]["executed"],
                r["totals"]["compiled"]["success"],
            )


if __name__ == "__main__":
    main()
