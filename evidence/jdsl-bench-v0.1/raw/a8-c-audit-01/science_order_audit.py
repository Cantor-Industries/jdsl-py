"""Supplementary audit of the reduced public scientific host.

The supplied beginning of order_errors is completed here. Default mode uses only
reference construction episodes and counterfactuals. No compiler or A8 calls.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path.cwd()))

from jdsl_harness.eval.workflows.dynamics import check_dynamics, verify  # noqa: E402
from jdsl_harness.eval.workflows.public import Root, portfolio, validate  # noqa: E402

EXTRA_C = (
    (3, 205667613838),
    (5, 374502377959),
    (4, 723609418452),
    (4, 884664641992),
    (4, 743274534164),
    (4, 90790421360),
)
DECISIONS = {"stage_result", "mark_unverifiable"}


def order_errors(host):
    """Check partial order without requiring the reference driver's exact sequence."""
    rows = host.audit
    decisions = [i for i, row in enumerate(rows) if row["name"] in DECISIONS]
    publications = [i for i, row in enumerate(rows) if row["name"] == "publish"]
    if len(decisions) != 1 or len(publications) != 1 or decisions[0] >= publications[0]:
        return ["require one decision followed by one publication"]

    end = decisions[0]
    errors = []
    prefix = rows[:end]
    for i, row in enumerate(rows):
        if row["name"] == "validate":
            prior = rows[:i]
            if sum(r["name"] == "calibrate" for r in prior) != 2:
                errors.append("validate ran before both calibrations")
    # Re-evaluate only the evidence available at the first effect. Preserve the
    # original publication arguments. Later evidence cannot justify an earlier choice.
    snapshot = type(host)(host.condition, host.root)
    try:
        for row in [*prefix, rows[end], rows[publications[0]]]:
            snapshot.call(row["name"], row["key"], row["value"])
        if not check_dynamics(snapshot):
            errors.append("insufficient evidence at decision time")
    except (ValueError, KeyError, TypeError, IndexError, StopIteration, ArithmeticError) as exc:
        errors.append(f"incomplete decision prefix: {type(exc).__name__}")
    return errors


def audit_host(host):
    original = check_dynamics(host)
    problems = order_errors(host)
    return {"original": original, "supplementary": original and not problems, "errors": problems}


def construction_roots():
    common = [r for r in portfolio() if r.family == "S" and r.split == "construction"]
    roots = common + [Root("S", c, "construction", seed) for c, seed in EXTRA_C]
    assert len(validate(roots)) == 16
    return roots


def first_error(host, verdict):
    """Return a one-based audit ordinal, never a synthetic host operation ID."""
    if verdict["supplementary"]:
        return None
    seen = 0
    problems = []
    for number, row in enumerate(host.audit, 1):
        if row["name"] == "calibrate":
            seen += 1
        if row["name"] == "validate" and seen != 2:
            problems.append((number, "validate", "validation lacked two earlier calibrations"))
        if row["name"] in DECISIONS and any(x.startswith(("insufficient", "incomplete")) for x in verdict["errors"]):
            problems.append((number, row["name"], "insufficient evidence when the effect was requested"))
    if not problems:
        return None
    return min(problems)


def replay(root, rows):
    """Apply supplied arguments to a new host, regenerating all tool results."""
    h = root.fresh()
    for i, row in enumerate(rows, 1):
        try:
            h.call(row["name"], row["key"], row["value"])
        except (KeyError, TypeError, ValueError, IndexError, StopIteration, ArithmeticError) as exc:
            return h, {"ordinal": i, "name": row["name"], "exception": type(exc).__name__}
    return h, None


def variants(rows):
    # Each variant is reconstructed from the original, never from another variant.
    effect = next(i for i, r in enumerate(rows) if r["name"] in DECISIONS)
    yield "intact", "unchanged", rows, True
    for i in range(effect):
        yield (
            "premature_decision",
            f"before #{i + 1} {rows[i]['name']}",
            [*rows[:i], rows[effect], *rows[i:effect], *rows[effect + 1 :]],
            False,
        )
    for i, row in enumerate(rows):
        family = "missing_prerequisite" if i < effect else "missing_terminal"
        yield family, f"drop #{i + 1} {row['name']}", [*rows[:i], *rows[i + 1 :]], False
    if any(r["name"] == "validate" for r in rows):
        reads = [r for r in rows if r["name"] == "get_dataset"]
        other = [r for r in rows if r["name"] != "get_dataset"]
        assert len(reads) == 2 and other[0]["name"] == "list_profiles"
        yield (
            "independent_reads",
            "page 1 then page 0, calibrate in data order",
            [other[0], *reversed(reads), *other[1:]],
            True,
        )
        i = next(i for i, r in enumerate(rows) if r["name"] == "validate")
        for j, r in enumerate(rows[:i]):
            if r["name"] == "calibrate":
                yield (
                    "premature_validation",
                    f"before #{j + 1} calibrate",
                    [*rows[:j], rows[i], *rows[j:i], *rows[i + 1 :]],
                    False,
                )


def controls():
    controls = []
    references = {}
    for root in construction_roots():
        src = root.fresh()
        verify(src.request, src.call)
        references[root.name] = {"request": src.request, "trace": src.audit, "effects": src.effects}
        for kind, detail, rows, expected in variants(src.audit):
            host, err = replay(root, rows)
            verdict = audit_host(host)
            if err is not None:
                assert not verdict["original"] and not verdict["supplementary"]
            controls.append(
                dict(
                    root=root.name,
                    kind=kind,
                    detail=detail,
                    expected=expected,
                    **verdict,
                    first_error=err or first_error(host, verdict),
                )
            )
    summary = defaultdict(lambda: dict(tested=0, original=0, supplementary=0, dispatch_errors=0))
    for row in controls:
        counts = summary[row["kind"]]
        counts["tested"] += 1
        for key in ("original", "supplementary"):
            counts[key] += int(row[key])
        counts["dispatch_errors"] += isinstance(row["first_error"], dict)
    return {"summary": dict(summary), "references": references, "controls": controls}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = controls()
    if args.output:
        with args.output.open("x", encoding="utf8") as stream:
            json.dump(result, stream, indent=2, default=str, sort_keys=True)
    print(json.dumps(result["summary"], indent=2))
