"""Check public routing and record external gates without enabling live evaluation."""

import argparse
import json
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from jdsl_harness.eval.workflows import grid, owner, public  # noqa: E402


def tamper_test(folder, family):
    # Exercise the seal independently on disposable rows. Never reseal altered data.
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "grid"
        shutil.copytree(folder, copy)
        path = copy / "runs.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row in rows:
            if row["arm"] != "A1" or row["family"] != family:
                continue
            effect = row["effects"][0]
            if family == "D" and effect["delta"] == 0:
                effect["delta"] = False
            elif family == "F" and 0 in effect["entries"]:
                effect["entries"][effect["entries"].index(0)] = False
            else:
                continue
            path.write_text("".join(public.encode(item) + "\n" for item in rows))
            try:
                grid.verify_run(copy, public.portfolio())
            except ValueError as exc:
                if "runs.jsonl" not in str(exc):
                    raise
                return dict(case=row["case_id"], rejected=str(exc))
            raise ValueError("seal failed to detect mutation")
    raise ValueError("no mutable effect")


def inspect_grid(folder):
    if grid.verify_run(folder, public.portfolio()) != 360:
        raise ValueError("wrong product")
    rows = [json.loads(line) for line in (folder / "runs.jsonl").read_text().splitlines()]
    roles = {
        "A0": "unexecuted offline",
        "A1": "scripted driver",
        "A2": "same driver plus offline procedure",
        "A4": "local JDSL fixture",
        "A5": "trusted script fixture",
        "A8": "production compiler",
    }
    summaries = {}
    for arm, role in roles.items():
        group = [r for r in rows if r["arm"] == arm]
        ran = [r for r in group if r["latency"] is not None]
        summaries[arm] = dict(
            role=role,
            planned=len(group),
            executed=len(ran),
            correct=sum(r["success"] is True for r in ran) if ran else None,
            model_calls=sum(r["model_calls"] for r in group),
            causes=Counter(r["cause"] for r in group if r["cause"]),
        )
    pairs = 0
    for seed in {r["seed"] for r in rows}:
        traces = [r["audit"] for r in rows if r["seed"] == seed and r["arm"] in ("A1", "A2", "A5")]
        pairs += int(len(traces) == 3 and len(set(map(public.encode, traces))) == 1)
    return dict(
        arms=summaries,
        shared_audits=pairs,
        resume=json.loads((folder / "resume.json").read_text()),
        sealed_tamper_tests={family: tamper_test(folder, family) for family in "DF"},
        errors={
            family: json.loads((folder / family / "slots.json").read_text())["A8"].get("error") for family in "DFS"
        },
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--grid", type=Path, default=Path(__file__).parent / "public-routing")
    args = parser.parse_args()
    result = dict(
        scope="public development",
        live=False,
        owner_evidence="not supplied",
        prerequisites=owner.unmet({}),
        contract=grid.contract(),
        grid=inspect_grid(args.grid),
    )
    print(result["grid"]["arms"])
    print(result["grid"]["sealed_tamper_tests"])
    if args.output:
        with args.output.open("x") as stream:
            json.dump(result, stream, indent=2, sort_keys=True)


if __name__ == "__main__":
    main()
