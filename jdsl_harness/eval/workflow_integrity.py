"""Offline v0.1 checker regressions on public construction worlds, without fitting any arm."""

import argparse
import hashlib
import json
import runpy
import subprocess
from collections import Counter
from copy import deepcopy
from pathlib import Path

from .workflows import public

AUDIT = Path("evidence/jdsl-bench-v0.1/raw/a8-c-audit-01/science_order_audit.py")
WRITES = {
    "D": {"stage_match", "stage_exception"},
    "F": {"stage_reconciliation", "mark_exception", "reverse_adjustment"},
}


def reference(root):
    _, run, checker = public.FAMILIES[root.family]
    host = root.fresh()
    run(host.request, host.call)
    if not checker(host):
        raise ValueError(f"intact reference failed: {root.name}")
    return host


def replay(root, rows):
    host = root.fresh()
    for row in rows:
        host.call(row["name"], row["key"], row["value"])
    return host


def review_controls():
    for root in public.portfolio():
        if root.split != "construction":
            continue
        family = root.family
        host = reference(root)
        rows = deepcopy(host.audit)
        if family in WRITES:
            i = next(i for i, r in enumerate(rows) if r["name"] in WRITES[family])
            if i <= 1:
                raise ValueError("no earlier call possible")
            rows.insert(1, rows.pop(i))
            detail = {"operation": rows[1]["name"], "from_call": i + 1, "to_call": 2}
        else:
            stage = next((r for r in rows if r["name"] == "stage_result"), None)
            if stage is None:
                continue
            observed = next(r["result"] for r in rows if r["name"] == "estimate_uncertainty")
            bound = 1.5 * host.request["tolerance"]
            if stage["value"]["bound"] != observed or observed == bound:
                raise ValueError("non-distinguishing bound control")
            stage["value"]["bound"] = bound
            detail = {"observed": observed, "staged": bound}
        error = None
        try:
            candidate = replay(root, rows)
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as exc:
            error = type(exc).__name__
            accepted = False
        else:
            if family in WRITES and candidate.effects != host.effects:
                raise ValueError("changed effects in an order-only control")
            accepted = public.FAMILIES[family][2](candidate)
        yield dict(root=root.name, family=family, detail=detail, expected=False, accepted=accepted, host_error=error)


def _variations(root, host):
    rows = host.audit
    if root.family == "S":
        other = root.fresh()
        public.FAMILIES["S"][1](other.request, other.call, method="log")
        yield "other_admissible_method", True, other.audit
        if any(r["name"] == "stage_result" for r in rows):
            altered = deepcopy(rows)
            idx = next(i for i, r in enumerate(rows) if r["name"] == "estimate_uncertainty")
            fit = max(i for i, r in enumerate(rows) if r["name"] == "compute_residuals" and r["key"] == "fit")
            altered.insert(fit + 1, altered.pop(idx))
            yield "uncertainty_before_solution", True, altered
            altered = deepcopy(rows)
            altered[idx]["value"] = 0.5 * host.request["tolerance"]
            altered[idx + 1]["value"]["bound"] = host.request["tolerance"] + altered[idx]["value"]
            yield "false_residual_matching_bound", False, altered
        return

    other = list(rows)
    if root.family == "D":
        after = next(i for i, r in enumerate(rows) if r["name"] == "normalize_record")
        other.insert(after, other.pop(1))
        first = next(i for i, r in enumerate(rows) if r["name"] == "fetch_records" and r["result"] != "timeout")
        altered = list(rows)
        altered[first : first + 2] = reversed(altered[first : first + 2])
        yield "cursor_before_discovery", False, altered
        for name, kind in (("get_crosswalk", "future_revision"), ("get_record", "undiscovered_registry_id")):
            idx = next(
                (i for i, r in enumerate(rows) if r["name"] == name and (name == "get_record" or r["value"] == 2)), None
            )
            if idx is not None:
                altered = list(rows)
                altered.insert(2, altered.pop(idx))
                yield kind, False, altered
    else:
        other[1], other[2] = other[2], other[1]
        if root.condition == 4:
            altered = [deepcopy(r) for r in rows if r["name"] != "get_operation"]
            next(r for r in altered if r["name"] == "commit")["key"] = ""
            yield "unknown_without_status", False, altered
        for replacement in (False, 0.0):
            altered = deepcopy(rows)
            posting = next((r for r in altered if r["name"] == "stage_reconciliation"), None)
            if posting and posting["value"]["entries"][1] == 0:
                posting["value"]["entries"][1] = replacement
                yield f"non_integer_fee_{type(replacement).__name__}", False, altered
        start = next(i for i, r in enumerate(rows) if r["name"] == "read_document" and r["key"] != rows[1]["key"])
        end = next(i for i, r in enumerate(rows) if r["name"] == "commit")
        yield "reverse_documents", True, [rows[0], *rows[start:end], *rows[1:start], *rows[end:]]
    yield "independent_reads", True, other

    # Move the first write on each key ahead of each individual successful
    # prerequisite. Keep every other row, including failures and retries.
    tested = set()
    for i, write in enumerate(rows):
        if write["name"] not in WRITES[root.family] or write["key"] in tested:
            continue
        tested.add(write["key"])
        if write["result"] == "conflict":
            altered = deepcopy(rows)
            altered[i]["value"]["delta"] = 10000
            yield "invalid_discarded_write", False, altered
        for j, prerequisite in enumerate(rows[:i]):
            relevant = prerequisite["key"] == write["key"] or (
                prerequisite["name"] == "get_record" and prerequisite["key"] == write["value"]["target"]
            )
            if not relevant or prerequisite["result"] == "timeout":
                continue
            altered = list(rows)
            # An uncertain write and its status lookup form a block.
            k = i + int(write["result"] == "unknown" and rows[i + 1]["name"] == "get_operation")
            altered.insert(k, altered.pop(j))
            yield f"late_{prerequisite['name']}_{j + 1}_after_{i + 1}", False, altered


def extended_controls():
    for root in public.portfolio():
        if root.split != "construction":
            continue
        host = reference(root)
        checker = public.FAMILIES[root.family][2]
        for kind, expected, rows in _variations(root, host):
            error = None
            try:
                candidate = replay(root, rows)
            except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as exc:
                error = type(exc).__name__
                accepted = False
            else:
                accepted = checker(candidate)
            yield dict(root=root.name, kind=kind, expected=expected, accepted=accepted, host_error=error)


def saved_science():
    """Recheck the public C package, keeping both historical panels separate from new trials."""
    from .workflows import grid

    base = AUDIT.parent.parent / "a8-evidence-01"
    panel = AUDIT.parent / "panel"
    artifact = base / "C/A8.jdsl"
    tools = json.loads((base / "C/freeze.json").read_text())["tools"]
    digest = "c8844d1e70e20fd1bb31b654393f46e81047c44fb5cbff2cc068bd8599612d87"
    saved = [json.loads(x) for x in (base / "C/grid/runs.jsonl").read_text().splitlines()]
    by_seed = {row["seed"]: row for row in saved}
    original = [public.Root(**r) for r in json.loads((base / "manifest.json").read_text())["evaluation"]]
    extra = [public.Root(**item["root"]) for _, item in json.loads((panel / "predeclared.json").read_text())["cases"]]
    if (len(original), len(extra), len(by_seed)) != (20, 16, 20):
        raise ValueError("unexpected historical allocation")
    rows = []
    for root in original + extra:
        if grid.sha(artifact) != digest:
            raise ValueError("saved C package changed")
        old = (
            by_seed[root.seed]
            if root in original
            else json.loads((panel / "execution" / f"{root.name}.json").read_text())
        )
        host = root.fresh()
        error = None
        try:
            grid.package(artifact, tools, host.request, host.call)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        same = public.encode(host.audit) == public.encode(old["audit"])
        effects = public.encode(host.effects) == public.encode(old["effects"])
        rows.append(
            dict(
                root=root.name,
                panel="original" if root in original else "additional",
                accepted=error is None and public.FAMILIES["S"][2](host),
                operation_match=same,
                effects_match=effects,
                operations=len(host.audit),
                error=error,
                audit=host.audit,
                effects=host.effects,
                closed=host.closed,
            )
        )
    if grid.sha(artifact) != digest:
        raise ValueError("saved C package changed during replay")
    return dict(package=digest, policy=grid.contract(), rows=rows)


def audit():
    controls = list(review_controls())
    if Counter(row["family"] for row in controls) != {"D": 10, "F": 10, "S": 5}:
        raise ValueError("unexpected review control coverage")
    legacy = runpy.run_path(str(AUDIT))["controls"]()
    counts = {}
    for family in "DFS":
        rows = [r for r in controls if r["family"] == family]
        counts[family] = dict(
            tested=len(rows),
            accepted=sum(bool(r["accepted"]) for r in rows),
            host_rejected=sum(bool(r["host_error"]) for r in rows),
        )
    order = legacy["controls"]
    counts["order"] = dict(tested=len(order), mismatches=sum(r["original"] != r["expected"] for r in order))
    hashes = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            AUDIT,
            *(Path(public.__file__).with_name(f"{n}.py") for n in ("cash", "delivery", "dynamics")),
        )
    }
    extra = list(extended_controls())
    counts["additional"] = dict(
        tested=len(extra),
        valid=sum(r["expected"] for r in extra),
        host_rejected=sum(bool(r["host_error"]) for r in extra),
        mismatches=sum(r["expected"] != r["accepted"] for r in extra),
    )
    return dict(
        head=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        sources=hashes,
        counts=counts,
        controls=controls,
        order=legacy,
        additional=extra,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--saved-science", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    result = audit()
    failed = False
    if args.saved_science:
        result["saved"] = saved_science()
        stats = Counter()
        for row in result["saved"]["rows"]:
            ok = row["accepted"] and row["operation_match"] and row["effects_match"]
            stats[row["panel"]] += ok
            stats["operations"] += row["operations"]
            failed |= not ok
        print(dict(stats))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, default=str, sort_keys=True)
    print(result["counts"])
    raise SystemExit(
        int(
            failed
            or any(r["accepted"] for r in result["controls"])
            or any(count.get("mismatches") for count in result["counts"].values())
        )
    )
