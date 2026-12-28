"""Offline development probe, separate from family construction and scoring."""

import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from jdsl.package import PackageError
from jdsl_harness.eval.execution import freeze_execution
from jdsl_harness.eval.workflows import public
from jdsl_harness.eval.workflows.dynamics import check_dynamics
from jdsl_harness.eval.workflows.grid import package

# Fixed independently of the original public corpus. Do not resample failures.
SEEDS = ((80000121, 80000122, 80000123, 80000124), (90000211, 90000212, 90000213, 90000214))


def admit(frozen):
    report = frozen.metadata.get("compiler_verification", {})
    counts = report.get("counts", {})
    if (
        not frozen.retained
        or report.get("status") != "passed"
        or not report.get("structural_ok")
        or counts.get("unknown") != 0
        or counts.get("failed") != 0
        or not counts.get("passed")
    ):
        raise PackageError("verification incomplete or failed")
    sources = {record.node_id: record.source_episodes for record in frozen.loaded.provenance}
    if any(not sources.get(node.id) for node in frozen.loaded.ir.walk() if node.type in ("action", "guard")):
        raise PackageError("missing producer provenance")
    return hashlib.sha256(frozen.bytes).hexdigest()


def write(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, default=str, sort_keys=True, indent=2)


def execute(path, expected_sha, tools, case):
    host = case.fresh()
    row = {"root": case.name, "success": False, "sha256": expected_sha}
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha:
        raise PackageError("frozen bytes changed")
    try:
        ctx = package(path, tools, host.request, host.call)
        row["termination"] = ctx.status.name
    except Exception as exc:
        row["failure"] = f"{type(exc).__name__}: {exc}"
    row.update(effects=host.effects, audit=host.audit)
    try:
        row["checker"] = check_dynamics(host)
        if row["checker"]:
            value = host.effects[0]["value"]
            branch = "integrate" if case.condition == 1 else "solve_dynamics"
            by_tool = {r["name"]: r["result"] for r in host.audit}
            row["lineage"] = (
                value["estimate"] == by_tool[branch]
                and value["bound"] == by_tool["estimate_uncertainty"]
                and all(
                    r["key"] == next(p["id"] for p in host.profiles if p["valid"])
                    for r in host.audit
                    if r["name"] == "calibrate"
                )
            )
            row["success"] = (
                row["lineage"]
                and row.get("termination") == "SUCCESS"
                and host.closed
                and len(host.effects) == 1
                and len(host.audit) == 14
                and host.audit[-1]["result"] == "complete"
            )
    except Exception as exc:
        row["evaluation_error"] = str(exc)
    return row


def run(output):
    output.mkdir(parents=True)
    roots = public.portfolio()
    train = [r for r in roots if r.family == "S" and r.condition in (1, 2) and r.split == "construction"]
    fresh = [public.Root("S", i, "evaluation", s) for i, seeds in enumerate(SEEDS, 1) for s in seeds]
    write(
        output / "plan.json",
        dict(
            training=[asdict(r) for r in train],
            evaluation=[asdict(r) for r in fresh],
            infer_guards=True,
            infer_residuals=False,
            infer_admissibility=False,
        ),
    )
    public.validate(roots + fresh)
    captured = [public.capture(r) for r in train]
    episodes = [e for group, _ in captured for e in group]
    if len(train) != 4 or len(episodes) != 4:
        raise ValueError("wrong evidence count")
    tools = {row["name"] for _, rec in captured for row in rec["trace"]}
    write(output / "training.json", [rec for _, rec in captured])
    admitted = {}
    for name, examples in [("primary", episodes), ("reverse", episodes[::-1])]:
        try:
            frozen = freeze_execution(examples, key=name, directory=output, infer_guards=True, verify_only=True)
            report = frozen.metadata["compiler_verification"]
            write(output / (name + "-verification.json"), report)
            admitted[name] = admit(frozen)
            write(output / (name + "-ir.json"), frozen.loaded.ir.to_dict())
            write(output / (name + "-provenance.json"), [asdict(p) for p in frozen.loaded.provenance])
        except Exception as exc:
            write(output / (name + "-error.json"), dict(error=f"{type(exc).__name__}: {exc}"))
            print(name, exc)
    write(output / "freeze.json", admitted)
    for name, sha in admitted.items():
        rows = [execute(output / (name + ".jdsl"), sha, tools, r) for r in fresh]
        write(output / (name + "-rows.json"), rows)
        print(name, sha, [sum(r["success"] for r in rows if r["root"].startswith(route)) for route in ("S01", "S02")])
    if len(admitted) != 2:
        raise PackageError("incomplete construction")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
