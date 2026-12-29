"""Read-only verification of the frozen B17 construction and recorded numerical calls."""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from finqa_divisor_audit import FAILURES, baseline, construction
from verified_operands import read, verify

from jdsl_harness.eval import finqa_probe as fp
from jdsl_harness.eval.workflows import grid


def require(condition, problem):
    if not condition:
        raise ValueError(problem)


def check(base, run):
    out = run / "package"
    identity = verify(out)
    before, after = (read(run / name) for name in ("audit.json", "audit-after.json"))
    construction_cases = construction(base)
    for key, value in baseline(base, construction_cases).items():
        require(before[key] == after[key] == value, "construction audit drift")
    require(set(before["orders"][0]["failures"]) == FAILURES, "incorrect counterexamples")
    prior = before["reproduced_checks"]
    require(prior["original"]["unknown"] == 252 and prior["observed"]["failed"] == 4, "baseline drift")
    report = read(out / "verification.json")
    require(report["counts"] == after["reproduced_checks"]["original"], "verification changed")
    require(
        report["structural_ok"] and report["counts"]["failed"] == report["counts"]["unknown"] == 0,
        "failed or incomplete verification",
    )
    require(len(identity["steps"]) == 2 and all(s["source_episodes"] == 84 for s in identity["steps"]), "provenance")
    seal = read(out / "prediction-seal.json")
    require(
        seal == dict(rows=grid.sha(out / "predictions.jsonl"), freeze=grid.sha(out / "freeze.json")), "prediction seal"
    )
    predictions = [json.loads(line) for line in (out / "predictions.jsonl").read_text().splitlines()]
    plan = read(out / "plan.json")
    evaluation = [r for r in fp.read(base / "finqa/dev.json") if not fp.training(r)]
    require([c["id"] for c in evaluation] == plan["order"], "evaluation identity")
    require(
        not set(map(fp.company, evaluation)).intersection(map(fp.company, construction_cases.values())),
        "issuer overlap",
    )
    scored = []
    operands = []
    summary = Counter()
    for i, (question, pred, case) in enumerate(zip(read(out / "questions.json"), predictions, evaluation, strict=True)):
        require(pred["index"] == i and pred["artifact"] == identity["artifact"], "attempt identity")
        require(
            question == dict(question=case["qa"]["question"], table=case["table"]), "changed question or leaked fields"
        )
        x = fp.select(**question)
        require(x == pred["request"], "selector mismatch")
        attempted = x is not None
        if attempted:
            diff = x["left"] - x["right"]
            answer = diff / x["divisor"]
            require(
                pred["operations"]
                == [
                    dict(operation="subtract", args=[x["left"], x["right"]], value=diff),
                    dict(operation="divide", args=[diff, x["divisor"]], value=answer),
                ]
                and pred["prediction"] == answer
                and pred["error"] is None,
                "incorrect runtime binding",
            )
            summary["all_executions"] += 1
        else:
            require(
                pred["error"] == "no_unambiguous_table_operands"
                and not pred["operations"]
                and pred["prediction"] is None,
                "unexpected missing prediction",
            )
        match = fp.TARGET.fullmatch(case["qa"]["program"])
        if match:
            ok = fp.correct(pred["prediction"], case["qa"]["exe_ans"])
            scored.append(dict(index=i, id=case["id"], correct=ok, attempted=attempted))
            summary.update(targets=1, attempted=attempted, correct=ok)
            if attempted:
                wrong = [
                    k
                    for k, v in zip(("left", "right", "divisor"), match.groups(), strict=True)
                    if float(fp.number(v)) != x[k]
                ]
                operands.append(dict(index=i, correct=ok, bound=True, wrong_selected_inputs=wrong))
                summary.update(wrong_divisor="divisor" in wrong, wrong_inputs=bool(wrong))
    require(scored == read(out / "score.json")["results"], "score mismatch")
    require(operands == read(out / "operand-results.json")["details"], "operand mismatch")
    print(identity["artifact"], len(predictions), "rows", dict(summary))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", type=Path, required=True)
    p.add_argument("--run", type=Path, required=True)
    options = p.parse_args()
    check(options.base, options.run)
