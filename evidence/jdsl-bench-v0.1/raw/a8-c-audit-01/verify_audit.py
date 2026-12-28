"""Read-only audit verification. Host reconstruction only. Never executes a package."""

import argparse
import csv
import io
from collections import Counter
from pathlib import Path

from facts import assess
from once import FROZEN_SHA, prepare
from original import checked_package, integrity, match_ir, same, wire
from provenance import BASE, EXPECTED, HERE, dump, load, require, sha, source_check
from science_order_audit import Root, replay


def check_controls(data):
    results = data["controls"]
    for kind, stats in data["summary"].items():
        rows = [r for r in results if r["kind"] == kind]
        require(stats["tested"] == len(rows), "wrong control rows")
        for field in ("original", "supplementary"):
            require(stats[field] == sum(r[field] for r in rows), "wrong verdict counts")
    return data["summary"]


def classify_report(table):
    return {
        "cases": len(table),
        "operations": sum(r["calls"] for r in table),
        "completed": sum(r["terminal"] == "complete" for r in table),
        "refused": sum(r["terminal"] == "unverifiable" for r in table),
        "observed_paths": Counter(r["actual_path"] for r in table),
        "original_passes": sum(r["original"] for r in table),
        "supplementary_passes": sum(r["supplementary"] for r in table),
        "verdict_changes": [r["root"] for r in table if r["original"] != r["supplementary"]],
        "negative_findings": [r["root"] for r in table if r["issues"]],
        "max_error": max((r["absolute_error"] for r in table if r["absolute_error"] is not None), default=None),
    }


def verify_set(tag, records, model, roots, targets=None):
    table = []
    details = []
    for root in roots:
        row = records[root.name]
        original = tag == "retained"
        if original:
            require(row["seed"] == root.seed and row["condition"] == root.name[:3], "root mismatch")
            require(row["artifact"] == EXPECTED["C/A8.jdsl"], "prior artifact mismatch")
            terminal = row["terminal"]
        else:
            require(row["package_before"] == row["package_after"] == EXPECTED["C/A8.jdsl"], "new artifact mismatch")
            require(row["plan"] == FROZEN_SHA and row["attempt"] == 1, "unstable execution")
            require(
                row["initial"] == targets[root.name]["initial"] and row["request"] == targets[root.name]["request"],
                "wrong panel inputs",
            )
            terminal = row["audit"][-1].get("result") if row["audit"] else None
        h, exception = replay(root, row["audit"])
        errors = integrity(h, row["audit"], row["effects"], terminal, row.get("tool_calls"))
        if exception:
            errors.append(exception)
        require(not errors, f"retained replay disagreement {root.name}: {errors}")
        route = match_ir(model, h.request, row["audit"])
        outcome = assess(h)
        require(
            row["success"] == outcome["original"] if original else same(outcome, row["assessment"]),
            f"recorded check mismatch {root.name}",
        )
        issues = outcome["negative_findings"] + outcome["errors"]
        if row["model_calls"] != 0:
            issues.append("nonzero model calls")
        if not original:
            truth = targets[root.name]
            if row["termination"] != "SUCCESS":
                issues.append("execution failure")
            if outcome["path"] != truth["assessment"]["path"]:
                issues.append("different reference path")
            if row["effects"] != truth["effects"]:
                issues.append("different reference effect")
            if terminal != truth["terminal"]:
                issues.append("different reference terminal")
        if not outcome["supplementary"]:
            issues.append("supplementary rejection")

        def sequence(key, outcome=outcome):
            return ",".join(map(str, outcome[key]))

        number = outcome["numerical"] or {}
        table.append(
            dict(
                panel=tag,
                root=root.name,
                actual_path=outcome["path"],
                terminal=terminal,
                original=outcome["original"],
                supplementary=outcome["supplementary"],
                calls=len(h.audit),
                calibrations=sequence("calibrations"),
                validation=sequence("validations"),
                fits=sequence("fits"),
                decision=outcome["decision_ordinal"],
                effects=len(h.effects),
                profile=outcome["profile_subtype"],
                value=(h.effects[0]["value"] or {}).get("estimate"),
                exact=number.get("truth"),
                absolute_error=number.get("absolute_error"),
                first_offense=outcome["first_offense"],
                issues=", ".join(issues),
            )
        )
        details.append(dict(root=root.name, panel=tag, assessment=outcome, action_identity=route, limitations=issues))
    return table, details


def verify_all(folder):
    original = load(folder / "original.json")
    provenance = load(folder / "provenance.json")
    require(same(provenance["git"], source_check()), "current source differs from audited source")
    for field in ("verifier_opened", "supplemental_read"):
        for path, digest in provenance[field].items():
            require(sha(Path(path)) == digest, f"changed evidence {path}")
    require(sha(BASE / "C/grid/runs.jsonl") == original["sha256"], "changed rows")
    counts = check_controls(load(folder / "controls.json"))
    model = checked_package()
    roots = [Root(**r) for r in load(BASE / "manifest.json")["evaluation"]]
    import json

    records = {
        r["condition"] + "-" + str(r["seed"]): r
        for r in map(json.loads, (BASE / "C/grid/runs.jsonl").read_text().splitlines())
    }
    saved, first = verify_set("retained", records, model, roots)
    require(len(saved) == 20 and len(original["rows"]) == 20, "saved panel length")
    retained_meta = {r["root"]: r for r in original["rows"]}
    for item in first:
        old = retained_meta[item["root"]]
        require(
            not old["reconstruction_errors"]
            and same(old["action_map"], item["action_identity"]["action_map"])
            and item["assessment"]["supplementary"] == old["supplementary"],
            "retained mapping differs",
        )
    panel = folder / "panel"
    _, fresh, _ = prepare(panel)
    references = load(panel / "references.json")
    complete = load(panel / "execution" / "complete.json")
    require(len(complete) == len(fresh) == 16 and set(complete) == set(references), "missing new cases")
    for name, digest in complete.items():
        require(sha(panel / "execution" / (name + ".json")) == digest, "execution file differs")
    new = {name: load(panel / "execution" / (name + ".json")) for name in complete}
    diagnostic, second = verify_set("new", new, model, fresh, references)
    require(all(r["root"] == k for k, r in new.items()), "case identity mismatch")
    summary = {
        "artifact": EXPECTED["C/A8.jdsl"],
        "controls": counts,
        "retained": classify_report(saved),
        "new": classify_report(diagnostic),
    }
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=saved[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(saved + diagnostic)
    return wire(summary), stream.getvalue(), wire(first + second)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=HERE)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    folder = args.directory
    summary, csv_output, details = verify_all(folder)
    if args.save:
        dump(folder / "summary.json", summary)
        dump(folder / "checks.json", details)
        with (folder / "cases.csv").open("x", encoding="utf8", newline="") as stream:
            stream.write(csv_output)
    elif (folder / "summary.json").is_file():
        require(load(folder / "summary.json") == summary, "summary differs")
        require(load(folder / "checks.json") == details, "checks differ")
        require((folder / "cases.csv").read_text() == csv_output, "CSV differs")
    for label in ("retained", "new"):
        print(label, summary[label])
