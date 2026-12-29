"""Company-disjoint, exploratory FinQA development probe. No model or downloaded code."""

import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

REVISION = "0f16e2867befa6840783e58be38c9efb9229d742"
DEV_SHA = "a847fb7e0d61a3125a1e2909852df6b89f1ee64d2c5ff1bf689e332214deee51"
TOLERANCE = Decimal("0.0000051")
TARGET = re.compile(r"subtract\(([^()]+?), ([^()]+?)\), divide\(#0, ([^()]+?)\)")
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")


def company(case):
    return case["id"].split("/")[0]


def training(case):
    seed = hashlib.sha256(("jdsl-external-v1:" + company(case)).encode()).hexdigest()
    return int(seed, 16) % 3 == 0


def number(raw):
    s = str(raw).lower().strip().removeprefix("const_").replace(",", "")
    s = s.replace("$", "").replace("%", "").replace(" ", "")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    if not re.fullmatch(r"-?(?:\d+(?:\.\d+)?|\.\d+)", s):
        return None
    return Decimal(s)


def select(question, table):
    """Fixed lexical baseline for a single quantity across years. No report IDs or labels."""
    years = list(dict.fromkeys(YEAR.findall(question)))
    if not years or len(years) > 2 or len(table) < 2:
        return None
    old, new = years if len(years) == 2 else (str(int(years[0]) - 1), years[0])
    tokens = set(re.findall(r"[a-z]{3,}", question.lower()))

    def score(label):
        return len(tokens & set(re.findall(r"[a-z]{3,}", str(label).lower())))

    def columns(labels):
        return {year: i for i, label in enumerate(labels) for year in YEAR.findall(str(label))}

    choices = []
    for rows in (table, list(zip(*table, strict=False))):
        if not rows:
            continue
        idx = columns(rows[0])
        if old not in idx or new not in idx:
            continue
        for row in rows[1:]:
            if len(row) <= max(idx[old], idx[new]):
                continue
            a, b = number(row[idx[new]]), number(row[idx[old]])
            if a is not None and b:
                choices.append((score(row[0]), a, b))
    if not choices:
        return None
    best = max(s for s, _, _ in choices)
    values = {(a, b) for s, a, b in choices if s == best}
    if len(values) != 1:
        return None
    a, b = values.pop()
    return dict(left=float(a), right=float(b), divisor=float(b))


def read(path):
    blob = path.read_bytes()
    if hashlib.sha256(blob).hexdigest() != DEV_SHA:
        raise ValueError("FinQA source digest mismatch")
    return json.loads(blob)


def run_math(name, a, b):
    if name == "subtract":
        return a - b
    if name == "divide":
        return a / b
    raise ValueError("unknown primitive")


def correct(value, answer):
    return (
        value is not None
        and type(answer) in (float, int)
        and abs(Decimal(str(value)) - Decimal(str(answer))) <= TOLERANCE
    )


def capture(case):
    """Execute a two-operation expert annotation. Only training operands enter the capture."""
    from jdsl import EventKind as K
    from jdsl import ListTraceSink, TraceEvent, segment_episodes

    matched = TARGET.fullmatch(case["qa"]["program"])
    left, right, divisor = [float(number(s)) for s in matched.groups()]
    inputs = dict(left=left, right=right, divisor=divisor)
    sink = ListTraceSink()
    key = hashlib.sha256(case["id"].encode()).hexdigest()

    def emit(kind, payload, parent=None, actor="system"):
        return sink.emit(TraceEvent.new(kind, key, key + "-0", payload=payload, parent_event_id=parent, actor=actor))

    def invoke(i, name, a, b):
        store = f"step_{i}"
        info = dict(node_id=store, store=store, tool=dict(host_name=name, logical_id=name))
        event = emit(K.TOOL_CALL_STARTED, dict(**info, arguments=dict(key=a, value=b)), actor="tool")
        result = run_math(name, a, b)
        emit(K.TOOL_CALL_COMPLETED, dict(**info, result=result), parent=event.event_id, actor="tool")
        emit(K.BLACKBOARD_WRITE, dict(key=store, value=result))
        return result

    emit("capture.started", {})
    emit(K.EPISODE_STARTED, dict(inputs=dict(request=inputs)))
    result = invoke(1, "divide", invoke(0, "subtract", left, right), divisor)
    ok = correct(result, case["qa"]["exe_ans"])
    emit(K.ENVIRONMENT_VERDICT, dict(verdict="success" if ok else "failure"), actor="environment")
    emit(K.EPISODE_FINISHED, dict(status="success" if ok else "failure"))
    emit("capture.finished", {})
    (episode,) = segment_episodes(sink.events)
    if episode.succeeded() != ok:
        raise ValueError("grade mismatch")
    return episode


def save(path, value):
    with path.open("x") as f:
        json.dump(value, f, sort_keys=True, indent=2, allow_nan=False)


def prepare(path, out):
    rows = read(path)
    out.mkdir(mode=0o700, exist_ok=False, parents=True)
    train = [r for r in rows if training(r)]
    test = [r for r in rows if not training(r)]
    if set(map(company, train)) & set(map(company, test)):
        raise ValueError("overlapping companies")
    questions = [dict(question=r["qa"]["question"], table=r["table"]) for r in test]
    save(out / "questions.json", questions)
    selected = [r for r in train if TARGET.fullmatch(r["qa"]["program"])]
    save(
        out / "plan.json",
        dict(
            revision=REVISION,
            sha256=DEV_SHA,
            selector="fixed lexical table rule",
            source=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            tolerance=str(TOLERANCE),
            train=len(train),
            test=len(test),
            training_companies=len(set(map(company, train))),
            evaluation_companies=len(set(map(company, test))),
            order=[r["id"] for r in test],
            questions=hashlib.sha256((out / "questions.json").read_bytes()).hexdigest(),
            training_target=[r["id"] for r in selected],
        ),
    )
    print("split", len(train), len(test), "target training", len(selected))
    return selected


def build(path, out):
    from jdsl_harness.eval.execution import freeze_execution
    from jdsl_harness.eval.trace_probe import admit

    selected = prepare(path, out)
    episodes = [capture(c) for c in selected]
    slot = dict(episodes=len(episodes), grades=sum(ep.succeeded() is True for ep in episodes), artifact=None)
    try:
        frozen = freeze_execution(episodes, key="A8", directory=out, verify_only=True, infer_guards=True)
        report = frozen.metadata["compiler_verification"]
        save(out / "verification.json", report)
        slot.update(verification=report["status"], checks=report["counts"])
        slot["artifact"] = admit(frozen)
    except Exception as exc:
        slot["failure"] = type(exc).__name__ + ": " + str(exc)[:500]
    save(out / "slot.json", slot)
    print(slot)


def execute(out):
    from jdsl_harness.eval.workflows import grid

    plan = json.loads((out / "plan.json").read_text())
    if grid.sha(Path(__file__)) != plan["source"] or grid.sha(out / "questions.json") != plan["questions"]:
        raise ValueError("frozen input changed")
    questions = json.loads((out / "questions.json").read_text())
    artifact = json.loads((out / "slot.json").read_text())["artifact"]
    with (out / "predictions.jsonl").open("x") as f:
        for i, q in enumerate(questions):
            attempts = []

            def call(name, key, value, log=attempts):
                answer = run_math(name, float(key), float(value))
                log.append(dict(operation=name, args=[key, value], value=answer))
                return answer

            request = select(**q)
            result = None
            error = None
            if artifact is None:
                error = "construction_failure"
            elif request is None:
                error = "no_unambiguous_table_operands"
            else:
                if grid.sha(out / "A8.jdsl") != artifact:
                    raise ValueError("artifact mismatch")
                try:
                    grid.package(out / "A8.jdsl", ["subtract", "divide"], request, call)
                    if [r["operation"] for r in attempts] != ["subtract", "divide"]:
                        raise ValueError("wrong operation count or order")
                    result = attempts[-1]["value"]
                except Exception as exc:
                    error = type(exc).__name__
            f.write(
                json.dumps(
                    dict(
                        index=i, request=request, artifact=artifact, operations=attempts, prediction=result, error=error
                    ),
                    allow_nan=False,
                )
                + "\n"
            )
            f.flush()


def score(path, out):
    from collections import Counter

    from jdsl_harness.eval.workflows import grid

    cases = read(path)
    plan = json.loads((out / "plan.json").read_text())
    if grid.sha(Path(__file__)) != plan["source"]:
        raise ValueError("changed source")
    evaluation = [r for r in cases if not training(r)]
    if [r["id"] for r in evaluation] != plan["order"]:
        raise ValueError("changed order")
    predictions = [json.loads(line) for line in (out / "predictions.jsonl").read_text().splitlines()]
    if [r["index"] for r in predictions] != list(range(plan["test"])):
        raise ValueError("incomplete predictions")
    totals = Counter()
    results = []
    for i, (case, pred) in enumerate(zip(evaluation, predictions, strict=True)):
        target = TARGET.fullmatch(case["qa"]["program"])
        if not target:
            continue
        totals["target"] += 1
        executed = pred["artifact"] is not None and pred["request"] is not None
        totals["attempted"] += executed
        totals["returned"] += pred["prediction"] is not None
        ok = correct(pred["prediction"], case["qa"]["exe_ans"])
        totals["correct"] += ok
        totals[pred["error"] or ("matched" if ok else "numeric_mismatch")] += 1
        results.append(dict(index=i, id=case["id"], correct=ok, attempted=executed))
    matches = [c for c in cases if TARGET.fullmatch(c["qa"]["program"])]
    all_two = sum(bool(re.fullmatch(r"subtract\([^()]+\), divide\([^()]+\)", c["qa"]["program"])) for c in cases)
    summary = dict(
        total=len(cases),
        subtract_divide=all_two,
        intermediate_numerator=len(matches),
        target_companies=len(set(map(company, matches))),
        evaluation_companies=len({company(r) for r in evaluation if TARGET.fullmatch(r["qa"]["program"])}),
        predictions=len(predictions),
        all_attempts=sum(r["request"] is not None and r["artifact"] is not None for r in predictions),
        target_results=totals,
    )
    save(out / "score.json", dict(summary=summary, results=results))
    print(summary)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "execute", "score"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--dev", type=Path)
    args = parser.parse_args()
    if args.mode == "execute":
        if args.dev:
            parser.error("execution only accepts projected questions")
        execute(args.folder)
    elif not args.dev:
        parser.error("expected --dev")
    elif args.mode == "build":
        build(args.dev, args.folder)
    else:
        score(args.dev, args.folder)
