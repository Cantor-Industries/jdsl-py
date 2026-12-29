"""Construction-only FinQA audit. Never execute a rejected package or score evaluation questions."""

import argparse
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from jdsl.package.load import load_package
from jdsl_harness.eval import finqa_probe as fp

PLAN_SHA = "53538c58916700778b3bbea368812102ae3fcfd4ec25e651ac63160f396389dd"
FAILURES = {"CDNS/2012/page_30.pdf-4", "JPM/2018/page_110.pdf-4", "AES/2017/page_175.pdf-1", "ETR/2011/page_376.pdf-3"}


def construction(base):
    payload = (base / "finqa-01/plan.json").read_bytes()
    if hashlib.sha256(payload).hexdigest() != PLAN_SHA:
        raise ValueError("frozen construction plan changed")
    plan = json.loads(payload)
    ids = plan["training_target"]
    cases = {r["id"]: r for r in fp.read(base / "finqa/dev.json") if r["id"] in ids}
    if list(cases) != ids or len(cases) != 84 or not all(fp.training(c) for c in cases.values()):
        raise ValueError("unexpected construction roots")
    return cases


def comparison(cases):
    values = {}
    for key, case in cases.items():
        left, right, divisor = map(fp.number, fp.TARGET.fullmatch(case["qa"]["program"]).groups())
        assert abs((left - right) / divisor - Decimal(str(case["qa"]["exe_ans"]))) <= fp.TOLERANCE
        values[key] = dict(left=left, right=right, divisor=divisor, step_0=left - right)
    return {k: [key for key, row in values.items() if row[k] != row["divisor"]] for k in next(iter(values.values()))}


def replay(cases):
    from jdsl_harness.compiler.package import compile_behavior
    from jdsl_harness.eval.finqa_lineage import observe

    raw = [fp.capture(c) for c in cases.values()]
    observed = [observe(ep, ("left", "right", "divisor")) for ep in raw]
    counts = {}
    for label, episodes in (("original", raw), ("observed", observed)):
        package = compile_behavior(episodes, name="A8_train", infer_guards=True)
        counts[label] = package.verification.to_dict()["counts"]
    # Re-running on a changed compiler must leave the six saved rejections intact.
    if any(record["applicable"] < 4 * len(cases) for record in counts.values()):
        raise ValueError("incomplete replay")
    return counts


def review(cases):
    annotations = {
        "CDNS": "The stated ROI uses a base of 100. The program uses 1000. The dates need review.",
        "JPM": "The decrease uses the initial HTM balance, the first operand. Rounding agrees.",
        "AES": "The first operand is total receivables. The second is overdue. Rounding agrees.",
        "ETR": "721 GWh is correct. Monetary conversion requires multiplication to match the written answer.",
    }
    rows = []
    for key in sorted(FAILURES):
        qa = cases[key]["qa"]
        a, b, c = map(fp.number, fp.TARGET.fullmatch(qa["program"]).groups())
        label = key.split("/")[0]
        rows.append(
            dict(
                case=key,
                observed_inputs=dict(left=str(a), right=str(b), divisor=str(c)),
                denominator_source="left" if a == c else "separate",
                program=qa["program"],
                written=qa["answer"],
                executable=qa["exe_ans"],
                bound_to_right=str((a - b) / b),
                source_calculation=str(
                    a * b / c if label == "ETR" else (a - b) / b if label == "CDNS" else (a - b) / c
                ),
                evidence_keys=list(qa["gold_inds"]),
                assessment=annotations[label],
            )
        )
    return rows


def baseline(base, cases):
    mismatch = comparison(cases)
    runs = []
    for i in range(6):
        path = base / "finqa-lineage-01" / f"order{i}.jdsl"
        ir = load_package(path).ir.to_dict()["root"]["children"]
        recorded = json.loads((base / "finqa-lineage-01" / f"{i}.json").read_text())
        bindings = [n["arguments"] for n in ir]
        if bindings != recorded["references"] or recorded["admitted"] or recorded["training"] != len(cases):
            raise ValueError("unexpected historical order diagnostic")
        if bindings[0] != {"key": {"ref": "left"}, "value": {"ref": "right"}} or bindings[1]["key"] != {
            "ref": "step_0"
        }:
            raise ValueError("unexpected first three references")
        selected = bindings[1]["value"]["ref"]
        bad = mismatch[selected]
        if set(bad) != FAILURES or len(bad) != recorded["checks"]["failed"]:
            raise ValueError("unreproduced counterexamples")
        runs.append(
            dict(
                order=recorded["order"],
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                selected=selected,
                failures=bad,
            )
        )
    return dict(
        plan=PLAN_SHA,
        ids=list(cases),
        candidates={k: dict(matches=len(cases) - len(v), failures=v) for k, v in mismatch.items()},
        orders=runs,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--expect-baseline", action="store_true")
    args = parser.parse_args()
    cases = construction(args.base)
    result = baseline(args.base, cases)
    result["reproduced_checks"] = replay(cases)
    if args.expect_baseline:
        checks = result["reproduced_checks"]
        if checks["original"]["unknown"] != 252 or checks["observed"]["failed"] != 4:
            raise ValueError("run this control against the frozen B16 source")
    result["counterexamples"] = review(cases)
    print(result["reproduced_checks"])
    print({k: v["matches"] for k, v in result["candidates"].items()})
    print(result["orders"][0]["failures"])
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        fp.save(args.output, result)
