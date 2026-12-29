"""Derive paired rows and a fallback sensitivity analysis from the verified panel."""

import csv
import json
import math
import random
import sys
from pathlib import Path
from statistics import quantiles

from jdsl_harness.eval.workflows.b18_report import read_rows
from jdsl_harness.eval.workflows.b20_report import metrics


def analyze(direct, selective, training):
    live = metrics(direct, selective, training)
    by_case = {row["case"]: row for row in direct}
    held = [r if r["route"] == "package" else by_case[r["case"]] for r in selective]
    # Accounting sensitivity only. No additional scored arm or fabricated live requests.
    fixed = metrics(direct, held, training)

    def change(m):
        a, b = m["all"]["first"], m["all"]["second"]

        def saving(keys):
            if any(x[k] is None for k in keys for x in (a, b)):
                return None
            before, after = (sum(x[k] for k in keys) for x in (a, b))
            return (before - after) / before if before else None

        return dict(
            success_change=b["success"] - a["success"],
            incorrect_effect_change=b["incorrect_effects"] - a["incorrect_effects"],
            fraction_calls_saved=saving(["calls"]),
            fraction_tokens_saved=saving(["input_tokens", "output_tokens"]),
            fraction_usd_saved=saving(["usd"]),
        )

    rng = random.Random(20)
    groups = {}
    for r in selective:
        groups.setdefault(r["case"][:3], []).append(int(r["success"]) - int(by_case[r["case"]]["success"]))
    samples = [sum(sum(rng.choices(g, k=4)) for g in groups.values()) / 60 for _ in range(10000)]
    bounds = quantiles(samples, n=40, method="inclusive")
    observed_saving = live["all"]["delta"].get("usd")
    before = live["all"]["first"]
    after = live["all"]["second"]
    return dict(
        independent_live=change(live),
        held_fallback_accounting=change(fixed),
        paired_success_interval=[bounds[0], bounds[-1]],
        observed_mix_break_even_tasks=math.ceil(training * 60 / -observed_saving)
        if (
            observed_saving is not None
            and observed_saving < 0
            and live["reused"]["pairs"]
            and after["success"] >= before["success"]
            and after["incorrect_effects"] <= before["incorrect_effects"]
        )
        else None,
    )


def main(source, dest):
    result = {}
    with (dest / "pairs.csv").open("x") as stream:
        writer = csv.writer(stream, lineterminator="\n", quoting=csv.QUOTE_ALL)
        cols = ["success", "incorrect_effects", "calls", "input_tokens", "output_tokens", "usd", "seconds", "failure"]
        writer.writerow(
            ["model", "case", "input_hash", "route", "artifact"]
            + [a + "_" + c for a in ["direct", "selective"] for c in cols]
        )
        for model in ["deepseek", "qwen"]:
            rows = read_rows(source / model / "evaluation")
            library = json.loads((source / model / "library" / "library.json").read_text())
            first, second = ({r["case"]: r for r in rows if r["arm"] == a} for a in ("direct", "selective"))
            if not (len(rows) == 120 and len(first) == 60 and first.keys() == second.keys()):
                raise ValueError("paired coverage")
            keys = sorted(first)
            result[model] = analyze([first[k] for k in keys], [second[k] for k in keys], library["training"]["usd"])
            for case in keys:
                a, b = first[case], second[case]
                writer.writerow(
                    [model, case, a["input_hash"], b["route"], b["artifact"]] + [r.get(k) for r in [a, b] for k in cols]
                )
    with (dest / "sensitivity.json").open("x") as stream:
        json.dump(result, stream, indent=2)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
