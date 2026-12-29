"""Condition-stratified descriptive bootstrap of the paired public results."""

import csv
import json
import random
from pathlib import Path
from statistics import quantiles

base = Path(__file__).parent
with (base / "paired.csv").open() as stream:
    rows = list(csv.DictReader(stream))
results = {}
for model in ("deepseek", "qwen"):
    rng = random.Random(19)
    records = [r for r in rows if r["model"] == model]
    if len({r["case"] for r in records}) != 60 or len(records) != 60:
        raise ValueError("case count")
    groups = {}
    for r in records:
        groups.setdefault(r["case"][:3], []).append(int(r["b19_success"] == "True") - int(r["b18_success"] == "True"))
    if len(groups) != 15 or any(len(g) != 4 for g in groups.values()):
        raise ValueError("wrong root allocation")
    samples = [sum(sum(rng.choices(g, k=4)) for g in groups.values()) / 60 for _ in range(10000)]
    q = quantiles(samples, n=40, method="inclusive")
    result = results[model] = dict(
        gains=sum(g.count(1) for g in groups.values()),
        losses=sum(g.count(-1) for g in groups.values()),
        change=sum(map(sum, groups.values())) / 60,
        interval=[q[0], q[-1]],
    )
    for run in ("b18", "b19"):
        result[run] = dict(
            by_condition={
                k: sum(r[run + "_success"] == "True" for r in records if r["case"][:3] == k) for k in sorted(groups)
            },
            exact_tool_placeholder=sum(r[run + "_first"] == "tool" for r in records),
            success=sum(r[run + "_success"] == "True" for r in records),
            totals={
                k: round(sum(float(r[run + "_" + k]) for r in records), 9)
                for k in ("calls", "input_tokens", "output_tokens", "usd", "incorrect_effects", "seconds")
            },
        )
print(json.dumps(results, indent=2))
