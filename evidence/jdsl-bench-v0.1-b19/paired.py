"""Write a case-matched CSV using only retained live evaluation rows."""

import csv
import sys
from pathlib import Path

from jdsl_harness.eval.workflows.b18 import _totals
from jdsl_harness.eval.workflows.b18_report import TRIALS, read_rows
from jdsl_harness.eval.workflows.b19_report import BASE

root = Path(sys.argv[1])
out = Path(sys.argv[2])
metrics = ["success", "incorrect_effects", "calls", "input_tokens", "output_tokens", "seconds", "usd"]
with (out / "paired.csv").open("x", newline="") as stream:
    # Failure messages can end with significant spaces, including in the last column.
    w = csv.writer(stream, lineterminator="\n", quoting=csv.QUOTE_ALL)
    w.writerow(
        ["model", "case", "input_hash"]
        + [f"{k}_{field}" for k in ("b18", "b19") for field in metrics + ["first", "failure"]]
    )
    for model, (_, folder) in TRIALS.items():
        old = []
        new = []
        for f in "DFS":

            def direct(path, f=f):
                return {r["case"]: r for r in read_rows(path / f) if r["arm"] == "direct"}

            a = direct(BASE / "b18-01" / folder)
            b = direct(root / model)
            assert a.keys() == b.keys() and len(a) == 20
            for k in sorted(a):
                assert a[k]["input_hash"] == b[k]["input_hash"]
                w.writerow(
                    [model, k, a[k]["input_hash"]]
                    + [
                        v
                        for r in (a[k], b[k])
                        for v in [
                            *[r[m] for m in metrics],
                            r["audit"][0]["name"] if r["audit"] else None,
                            r.get("failure"),
                        ]
                    ]
                )
            old.extend(a.values())
            new.extend(b.values())
        for items in [old, new]:
            print(
                model,
                _totals(items),
                "no valid first",
                sum(not r["audit"] or "error" in r["audit"][0] for r in items),
                "tool",
                sum(bool(r["audit"]) and r["audit"][0]["name"] == "tool" for r in items),
            )
