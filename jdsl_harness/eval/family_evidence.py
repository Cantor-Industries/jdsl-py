"""Public development study of construction coverage across workflow families."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from functools import partial
from pathlib import Path

from . import science_evidence as science
from .trace_probe import write
from .workflows import grid, public

VERSION = "workflow-evidence-v0.1-dev-01"
HISTORY = Path("evidence/jdsl-bench-v0.1/raw/a8-c-audit-01/panel/overlap.json")


def history():
    data = json.loads(HISTORY.read_text())
    cohorts = data["cohorts"]
    roots = {
        entry["name"]: public.Root(**entry["root"])
        for group in ("portfolio", "construction_B", "construction_C", "earlier_eight", "saved_evaluation")
        for entry in cohorts[group]
    }
    roots.update({entry["name"]: public.Root(**entry["root"]) for entry in data["panel"]})
    prior = list(roots.values())
    if public.validate(prior) != data["validated_fingerprints"]:
        raise ValueError("historical inputs changed")
    return prior, set(data["seeds"]) | {r.seed for r in prior}


def path_of(trace):
    """Classify reference behavior without generated identities or numerical values."""
    parts = []
    for row in trace:
        name = row["name"]
        if name == "mark_unverifiable":
            name += "/" + row["key"]
        elif name == "stage_exception":
            name += "/" + row["value"]["target"]
        elif isinstance(row["result"], str) and row["result"] in {
            "timeout",
            "committed",
            "absent",
            "unknown",
            "interrupted",
            "conflict",
        }:
            name += "/" + row["result"]
        parts.append(name)
    return " ".join(parts)


def _draw(universe, reserved, rejected, family, condition, group, count):
    """Reserve distinct input shapes before looking at any reference decisions."""
    split = "evaluation" if group == "evaluation" else "construction"
    chosen = []
    for i in range(128):
        seed = int(public.digest([VERSION, family, condition, group, i])[:10], 16)
        root = public.Root(family, condition, split, seed)
        try:
            if root.seed in reserved:
                raise ValueError(f"duplicate public root {root.name}")
            public.validate([*universe, root])
        except ValueError as exc:
            if str(exc) != f"duplicate public root {root.name}":
                raise
            if rejected is not None:
                rejected.append(dict(group=group, index=i, root=asdict(root), reason=str(exc)))
            continue
        universe.append(root)
        chosen.append(root)
        if len(chosen) == count:
            return chosen
    raise ValueError("distinct public seed pool exhausted")


def _reference_path(root):
    return path_of(public.capture(root)[1]["trace"])


def panels(candidates=None, rejected=None):
    """Predeclare whole roots, filtering duplicates before reference classification."""
    prior = public.portfolio()
    result = {}
    universe, reserved = history()
    for family in "DFS":
        a = [r for r in prior if r.family == family and r.split == "construction"]
        draw = partial(_draw, universe, reserved, rejected, family)
        evaluation = [r for i in range(1, 6) for r in draw(i, "evaluation", 4)]
        if family == "S":
            b, c = science.additions(1), science.additions(2)
            if any(r not in universe for r in a + b + c):
                raise ValueError("scientific construction differs from saved inputs")
        else:
            b = [r for i in (3, 4, 5) for r in draw(i, "B", 2)]
            c = []
            for condition in (3, 4, 5):
                counts = Counter(_reference_path(r) for r in a if r.condition == condition)
                pool = draw(condition, "C", 16)
                paths = [_reference_path(r) for r in pool]
                for _ in range(2):
                    idx = min((i for i, r in enumerate(pool) if r not in c), key=lambda i: counts[paths[i]])
                    c.append(pool[idx])
                    counts[paths[idx]] += 1
                if candidates is not None:
                    candidates.extend(
                        dict(root=asdict(r), path=p, selected=r in c) for r, p in zip(pool, paths, strict=True)
                    )
        result[family] = {"A": a, "B": a + b, "C": a + c, "evaluation": evaluation}
    public.validate(universe)
    return result


def examples_for(roots):
    """Only a fresh, opaque episode per construction root may enter the compiler."""
    if len({r.family for r in roots}) != 1 or any(r.split != "construction" for r in roots):
        raise ValueError("need one construction family")
    public.validate(roots)
    examples = []
    for root in roots:
        (episode,), record = public.capture(root)
        examples.append((root, science.opaque(episode), record))
    return examples


def _policy():
    from jdsl_harness.compiler.guard_contrast import (
        _MIN_INDEPENDENT_EPISODES,
        GUARD_MIN_NEGATIVE,
        GUARD_MIN_POSITIVE,
    )

    return dict(
        version=VERSION,
        policy=grid.contract(),
        admission="trace_probe.admit",
        thresholds=[GUARD_MIN_POSITIVE, GUARD_MIN_NEGATIVE, _MIN_INDEPENDENT_EPISODES],
        history=grid.sha(HISTORY),
        dependencies=grid.sha(Path("uv.lock")),
    )


def _inputs(groups):
    return [
        public.Root(**r)
        for group in groups.values()
        for r in (group["A"] + group["B"][10:] + group["C"][10:] + group["evaluation"])
    ]


def prepare(out):
    """Lock public roots, policy, checker version and working tree before any build."""
    out.mkdir(parents=True, exist_ok=False)
    identity, patch = science.source()
    (out / "source.patch").write_bytes(patch)
    candidates, excluded = [], []
    groups = {
        f: {k: [asdict(r) for r in roots] for k, roots in sets.items()}
        for f, sets in panels(candidates, excluded).items()
    }
    manifest = dict(
        **_policy(),
        source=identity,
        groups=groups,
        candidates=candidates,
        exclusions=excluded,
        sampling={
            "A": "Original two public construction roots per condition",
            "B": "A plus first two distinct roots per D/F condition 3-5. S replicates saved B.",
            "C": "A plus least represented reference paths within each D/F condition 3-5, "
            "two draws from sixteen per condition, ties by draw order. S replicates saved C.",
            "evaluation": "First four distinct public inputs per condition, paired across A/B/C",
        },
        fingerprints=public.validate(_inputs(groups)),
    )
    write(out / "manifest.json", manifest)
    (out / "manifest.sha256").write_text(grid.sha(out / "manifest.json") + "\n")
    return manifest


def frozen_plan(out):
    path = out / "manifest.json"
    if grid.sha(path) != (out / "manifest.sha256").read_text().strip():
        raise ValueError("manifest digest mismatch")
    plan = json.loads(path.read_text())
    if grid.sha(out / "source.patch") != plan["source"]["diff_sha256"]:
        raise ValueError("source patch mismatch")
    if any(plan.get(k) != v for k, v in _policy().items()):
        raise ValueError("checker or policy changed")
    if public.validate(_inputs(plan["groups"])) != plan["fingerprints"]:
        raise ValueError("input fingerprint mismatch")
    return plan


def check_rows(path, plan, summary, family):
    """Replay retained calls on clean hosts without loading or executing an arm."""
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    roots = {d["seed"]: public.Root(**d) for d in plan["evaluation"]}
    if len(rows) != 20 or len(roots) != 20 or set(roots) != {row["seed"] for row in rows}:
        raise ValueError("incomplete or duplicate case product")
    admitted = summary["hash"] is not None
    for row in rows:
        root = roots[row["seed"]]
        if (
            row["family"] != family
            or row["arm"] != "A8"
            or row["condition"] != root.name[:3]
            or row["initial_state_hash"] != plan["fingerprints"][root.name]
            or row["artifact"] != summary["hash"]
            or row["executed"] is not admitted
            or row["tool_calls"] != len(row["audit"])
            or row["model_calls"] != 0
        ):
            raise ValueError(f"invalid pairing {root.name}")
        if not admitted:
            if row["cause"] != "construction_failure" or row["audit"] or row["effects"] or row["success"]:
                raise ValueError(f"invalid unexecuted row {root.name}")
            continue
        host = root.fresh()
        for call in row["audit"]:
            try:
                host.call(call["name"], call["key"], call["value"])
            except Exception as exc:
                if call.get("error") != type(exc).__name__:
                    raise
        if public.encode([host.audit, host.effects]) != public.encode([row["audit"], row["effects"]]):
            raise ValueError(f"audit mismatch {root.name}")
        checked = public.FAMILIES[family][2](host)
        if row["success"] is not (checked and row["cause"] is None):
            raise ValueError(f"checker mismatch {root.name}")
    return rows


def _evaluation(plan, family):
    return dict(evaluation=plan["groups"][family]["evaluation"], fingerprints=plan["fingerprints"])


def _validate_cases(out, plan):
    checks = list(public.mutations(_inputs(plan["groups"])))
    write(out / "mutations.json", checks)
    if {c["case"] for c in checks} != set(plan["fingerprints"]) or any(c["expected"] != c["observed"] for c in checks):
        raise ValueError("invalid benchmark controls, see mutations.json")


def _build_all(out, plan):
    # Complete every slot before the runner can load any package on evaluation data.
    builds = {}
    for family in "DFS":
        for group in "ABC":
            folder = out / family / group
            folder.mkdir(parents=True)
            roots = [public.Root(**r) for r in plan["groups"][family][group]]
            examples = examples_for(roots)
            slot, artifact = science.build(folder, examples, path_key=path_of)
            builds[family, group] = examples, slot, artifact
    write(out / "slots.json", {f + k: slot for (f, k), (_, slot, _) in builds.items()})
    return builds


def run(out):
    plan = frozen_plan(out)
    if science.source()[0] != plan["source"]:
        raise ValueError("working tree changed since freeze")
    (out / "started").touch(exist_ok=False)
    _validate_cases(out, plan)
    builds = _build_all(out, plan)
    summaries = {}
    for (family, group), (examples, slot, artifact) in builds.items():
        folder = out / family / group
        summary = science.score(folder, _evaluation(plan, family), examples, slot, artifact)
        summaries[family + group] = summary
        print(family + group, summary["executed"], "executed,", summary["accuracy"], "accuracy", flush=True)
    write(out / "summary.json", summaries)
    for (family, group), (examples, _, artifact) in builds.items():
        if artifact is None:
            science.reproduce(out / family / group, examples)
    after = science.source()[0]
    write(out / "after.json", after)
    if after != plan["source"]:
        raise ValueError("working tree changed during experiment")
    seal(out)
    verify(out)


def _files(out):
    # Only benchmark products are part of the evidence seal.
    main = (
        "manifest.json",
        "manifest.sha256",
        "source.patch",
        "started",
        "mutations.json",
        "slots.json",
        "summary.json",
        "after.json",
    )
    for name in main:
        yield out / name
    for f in "DFS":
        for g in "ABC":
            for name in (
                "records.json",
                "paths.json",
                "support.json",
                "freeze.json",
                "verification.json",
                "A8.jdsl",
                "grid/runs.jsonl",
                "rejection-details.json",
                "witnesses.json",
            ):
                yield out / f / g / name


def seal(out):
    write(out / "hashes.json", {str(p.relative_to(out)): grid.sha(p) for p in _files(out) if p.is_file()})


def check_seal(out):
    hashes = json.loads((out / "hashes.json").read_text())
    actual = {str(p.relative_to(out)): grid.sha(p) for p in _files(out) if p.is_file()}
    if hashes != actual:
        changed = sorted(k for k in hashes.keys() | actual.keys() if hashes.get(k) != actual.get(k))
        raise ValueError(f"changed evidence {changed}")


def _check_slot(folder, group, summary):
    records = json.loads((folder / "records.json").read_text())
    gates = json.loads((folder / "support.json").read_text())
    paths = json.loads((folder / "paths.json").read_text())
    names = [public.Root(**r).name for r in group]
    if (
        [r["root"] for r in records] != names
        or len({r["episode"] for r in records}) != len(names)
        or public.digest([r["record"] for r in records]) != summary["evidence"]
        or summary["roots"] != len(names)
        or sorted(r for members in paths.values() for r in members) != sorted(names)
        or any(r["root"] not in paths[path_of(r["record"]["trace"])] for r in records)
        or summary["paths"] != len(paths)
        or summary["gates"] != len(gates)
        or summary["eligible"] != sum(g["eligible"] for g in gates)
    ):
        raise ValueError(f"invalid construction evidence {folder}")
    for gate in gates:
        roots = gate["positive"] + gate["negative"]
        if len(set(roots)) != len(roots) or not set(roots) <= set(names):
            raise ValueError(f"invalid independent support {folder}")
    if summary["hash"] is not None:
        report = json.loads((folder / "verification.json").read_text())
        if grid.sha(folder / "A8.jdsl") != summary["hash"] or report["status"] != "passed":
            raise ValueError(f"invalid package {folder}")
    elif not summary.get("error"):
        raise ValueError(f"missing rejection {folder}")


def verify(out):
    check_seal(out)
    plan = frozen_plan(out)
    if json.loads((out / "after.json").read_text()) != plan["source"]:
        raise ValueError("source drift")
    checks = json.loads((out / "mutations.json").read_text())
    if list(public.mutations(_inputs(plan["groups"]))) != checks:
        raise ValueError("mutation verdicts changed")
    slots = json.loads((out / "slots.json").read_text())
    summaries = json.loads((out / "summary.json").read_text())
    if set(slots) != {f + k for f in "DFS" for k in "ABC"} or set(slots) != set(summaries):
        raise ValueError("missing or extra construction slot")
    total = 0
    for key, summary in sorted(summaries.items()):
        f, k = key
        folder = out / f / k
        if json.loads((folder / "freeze.json").read_text()) != slots[key]:
            raise ValueError(f"changed construction slot {key}")
        _check_slot(folder, plan["groups"][f][k], summary)
        rows = check_rows(folder / "grid/runs.jsonl", _evaluation(plan, f), summary, f)
        n = sum(r["executed"] for r in rows)
        total += n
        expected = dict(
            **slots[key],
            executed=n,
            unexecuted=20 - n,
            accuracy=sum(r["success"] is True for r in rows) / n if n else None,
            completions=sum(r["success"] is True and r["terminal"] == "complete" for r in rows),
            refusals=sum(r["success"] is True and r["terminal"] == "unverifiable" for r in rows),
            wrong_effects=sum(bool(r["effects"]) and r["success"] is False for r in rows),
        )
        if expected != summary:
            raise ValueError(f"summary mismatch {key}")
    print(f"{len(checks)} checker controls, 9 slots, 180 rows, {total} executed")


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    for command in ("prepare", "run", "verify"):
        options.add_argument("--" + command, type=Path)
    args = parser.parse_args()
    if args.prepare:
        plan = prepare(args.prepare)
        print("Frozen manifest", grid.sha(args.prepare / "manifest.json"), len(plan["fingerprints"]), "unique roots")
    elif args.run:
        run(args.run)
    else:
        verify(args.verify)


if __name__ == "__main__":
    main()
