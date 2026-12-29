"""Read-only reconciliation of the selective arm, including the live fallback attempts."""

import json
import sqlite3
from collections import Counter
from itertools import islice
from pathlib import Path

from jdsl_harness.compiler.reuse import audit_bindings

from . import b18, b18_families, b19, b19_report, b20, grid, public
from .b18_report import check_usage, read_ledger, read_rows, require
from .b18_tinker import MODELS, SLUGS

PLAN_SHA = "76d5f3419f6d4073119f078d0161bdddf51c5d0cd5b6fb68550b873361ae6dae"


def metrics(direct, selective, training_usd):
    pair = b19_report.paired(direct, selective)
    require(pair["pairs"] == len(direct), "unexpected unexecuted pair")
    hits = {r["case"] for r in selective if r["route"] == "package"}

    def matched(rows, hit):
        return [r for r in rows if (r["case"] in hits) == hit]

    reused = b19_report.paired(matched(direct, True), matched(selective, True))
    fallback = b19_report.paired(matched(direct, False), matched(selective, False))
    count = len(hits)
    precision = reused["second"]["success"] / count if count else None
    n = len(direct)
    saved = None
    tasks = None
    if count and "usd" in reused["delta"]:
        # Attribute savings only to replacements. The two live fallbacks are independent draws.
        before = sum(round(r["usd"] * 1e9) for r in matched(direct, True))
        after = sum(round(r["usd"] * 1e9) for r in matched(selective, True))
        saved = (before - after) / 1e9
        if (
            before > after
            and training_usd is not None
            and reused["delta"]["success"] >= 0
            and reused["delta"]["incorrect_effects"] <= 0
        ):
            tasks = (round(training_usd * 1e9) * n + before - after - 1) // (before - after)
    return dict(
        all=pair,
        reused=reused,
        fallback=fallback,
        routing_precision=precision,
        coverage=count / n,
        replacement_usd_saved=saved,
        break_even_tasks=tasks,
        residual_calls=sum(r["calls"] for r in matched(selective, True)),
    )


def read(path):
    return json.loads(path.read_text())


def verify_training(folder, model, library):
    rows = []
    groups = {}
    for f in "DFS":
        roots, _ = b18_families.split(f)
        with (folder / f / "rows.jsonl").open() as stream:
            taken = [json.loads(line) for line in islice(stream, len(roots))]
        require(all(row["arm"] == "training" for row in taken), "evaluation in construction")
        index = {r["case"]: r for r in taken}
        for c in roots:
            row = index[c.name]
            rows.append(row)
            if row["success"]:
                marker = b20.key(f, row["request"])
                groups.setdefault(marker, []).append(b20.reconstruct(c, row).episode_id)
    require(library["model"] == model and public.digest(rows) == library["training_hash"], "training hash drift")
    require(b18._totals(rows) == library["training"], "construction accounting")
    require(set(groups) == set(library["groups"]), "missing group")
    for marker, ids in groups.items():
        require(library["groups"][marker]["episodes"] == ids, "missing or reordered training trajectory")


def verify_admission(root, library):
    for k, item in library["groups"].items():
        folder = root / "library" / k
        slot = read(folder / "freeze.json")
        require(dict(slot, key=k, interface=item["interface"]) == item, "slot drift")
        if slot["admitted"]:
            require(
                not audit_bindings(grid.load_package(folder / "A8.jdsl").ir.to_dict(), allowed=b19.CONTROL_VALUES),
                "unsafe dependency",
            )
            v = slot["verification"]
            require(
                v["structural_ok"]
                and v["status"] == "passed"
                and not v["counts"]["unknown"]
                and not v["counts"]["failed"]
                and v["counts"]["passed"] > 0,
                "incomplete verification",
            )


def verify_outcome(row, case, manifest, folder, slot):
    if row["route"] == "live":
        b19_report.replay(row, case, manifest)
    else:
        require(row["artifact"] == slot["artifact"], "changed artifact")
        if row["calls"] == 0:
            # Re-execute only the deterministic package, never a live residual.
            replay, _ = b18._attempt(
                case, "compiled", folder / slot["key"], None, slot, tools=tuple(b19.SCHEMAS[case.family]), limit=32
            )
            for field in ("audit", "effects", "calls", "success", "incorrect_effects"):
                require(replay[field] == row[field], "frozen execution changed")
        b19_report.replay(dict(row, arm="compiled"), case, manifest)
    host = case.fresh()
    for t in row["audit"]:
        try:
            host.call(t["name"], t["key"], t["value"])
        except Exception as exc:
            require(type(exc).__name__ == t.get("error"), "unrecorded tool failure")
    require(b18_families.incorrect(case, host) == row["incorrect_effects"], "effect verdict changed")


def verify(out, previous, ledger_path):
    ledger, current = read_ledger(ledger_path)
    historic, prior = read_ledger(previous / "cumulative.sqlite")

    def past(path):
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            return db.execute("SELECT * FROM calls WHERE id<=3947 ORDER BY id").fetchall()

    require(len(historic) == 3947 and past(ledger_path) == past(previous / "cumulative.sqlite"), "prior usage changed")
    with sqlite3.connect(ledger_path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        owners = dict(db.execute("SELECT id,owner FROM calls WHERE id>3947"))
    seen = set(historic)
    report = dict(
        cumulative=current, prior=prior, added={k: round(current[k] - prior[k], 9) for k in current}, models={}
    )
    for model in MODELS:
        slug = SLUGS[model]
        plan, roots, library = b20.load_frozen(out, slug, PLAN_SHA)
        require(plan["prior"] == prior and roots == b20.panel(), "unexpected experiment population")
        require(read(out / slug / "evaluation/manifest.json")["plan"] == PLAN_SHA, "plan mismatch")
        verify_training(previous / slug, model, library)
        verify_admission(out / slug, library)
        rows = read_rows(out / slug / "evaluation")
        cases = {c.name: c for c in roots}
        expected = Counter((c.name, a) for c in roots for a in ("direct", "selective"))
        require(Counter((r["case"], r["arm"]) for r in rows) == expected, "incomplete product")
        manifest = dict(inputs=plan["inputs"], instructions={f: b19.prompt(f) for f in "DFS"})
        for row in rows:
            c = cases[row["case"]]
            require(row["executed"], "unexecuted row")
            slot = b20.choose(library, c.family, c.fresh().request)
            expected_hash = slot["artifact"] if slot else None
            require(plan["routes"][slug][c.name] == expected_hash, "plan routing mismatch")
            use = bool(slot and row["arm"] == "selective")
            require(row["route"] == ("package" if use else "live"), "routing error")
            require(row["artifact"] == (expected_hash if use else None), "wrong package")
            require(row["calls"] == len(row["usage"]) and (use or row["calls"] > 0), "invalid dispatch")
            check_usage(row["usage"], ledger, seen, model)
            for u in row["usage"]:
                require(owners[u["id"]] == f"B20/{slug}/{row['arm']}/{c.name}", "wrong provider record owner")
            for field in ["input_tokens", "output_tokens", "usd"]:
                values = [u[field] for u in row["usage"]]
                require(row[field] == (sum(values) if None not in values else None), "usage total changed")
            verify_outcome(row, c, manifest, out / slug / "library", slot)

        def group(arm, subset, rows=rows):
            return [r for r in rows if r["arm"] == arm and r["case"] in subset]

        groups = library["groups"]
        result = metrics(group("direct", cases), group("selective", cases), library["training"]["usd"])
        result["training"] = library["training"]
        result["build_seconds"] = sum(x["seconds"] for x in groups.values())
        result["admitted"] = sum(x["admitted"] for x in groups.values())
        result["group_count"] = len(groups)
        result["recovered_episodes"] = sum(x["received"] for x in groups.values() if x["admitted"])
        result["by_family"] = {}
        result["by_condition"] = {}
        for family in "DFS":
            for condition in [None, 1, 2, 3, 4, 5]:
                subset = {c.name for c in roots if c.family == family and (not condition or c.condition == condition)}
                key = f"{family}0{condition}" if condition else family
                table = result["by_condition"] if condition else result["by_family"]
                table[key] = b19_report.paired(group("direct", subset), group("selective", subset))
        result["failures"] = {
            arm: dict(Counter(row["failure"] for row in group(arm, cases) if "failure" in row))
            for arm in ("direct", "selective")
        }
        report["models"][slug] = result
    require(seen == set(ledger), "unattributed provider attempts")
    return report


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    result = verify(args.out, args.previous, args.out / "cumulative.sqlite")
    if args.save:
        b18._write(args.save, result)
    print(result["added"], result["cumulative"])
    for m, r in result["models"].items():
        print(m, "direct", r["all"]["first"], "selective", r["all"]["second"])
        print(
            "paired",
            r["all"]["gained"],
            r["all"]["lost"],
            "reused",
            r["reused"]["pairs"],
            r["routing_precision"],
            "break even",
            r["break_even_tasks"],
        )


if __name__ == "__main__":
    main()
