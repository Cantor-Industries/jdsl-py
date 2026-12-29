"""Run against cb7b32d only. Change copies of the construction argument exclusively."""

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from jdsl_harness.eval.execution import freeze_execution
from jdsl_harness.eval.trace_probe import admit
from jdsl_harness.eval.workflows import b18, public
from jdsl_harness.eval.workflows import b18_families as family
from jdsl_harness.eval.workflows.b18_report import read_rows

base = Path("evidence/jdsl-bench-v0.1-b18/b18-01")
deep = base / "deepseek-family-only/deepseek"
for f in "DFS":
    rows = [r for r in read_rows(base / "families/qwen" / f) if r["arm"] == "direct"]
    print(f, "literal tool", sum(bool(r["audit"]) and r["audit"][0]["name"] == "tool" for r in rows))
for r in read_rows(deep / "D01"):
    print(
        r["case"],
        len(r["audit"]),
        [a["name"] for a in r["audit"] if a["name"] in ("get_manifest", "stage_match", "commit")],
    )
(case,) = [r for r in read_rows(deep / "S") if r["arm"] == "training" and r["success"]]
train, ev = family.split("S")
c = next(t for t in train if t.name == case["case"])
for exact, residual in ((False, True), (False, False), (True, True), (True, False)):
    h = c.fresh()
    turns = deepcopy(case["turns"])
    for turn in turns:
        action = json.loads(turn["response"])
        if action["name"] == "integrate":
            estimate = turn["observation"]
        if action["name"] == "stage_result" and exact:
            action["value"]["estimate"] = estimate
            turn["response"] = public.encode(action)
        h.call(**action)
    episode = b18.capture(c, h, turns)
    with TemporaryDirectory() as tmp:
        out = Path(tmp)
        frozen = freeze_execution(
            [episode], key="A8", directory=out, infer_guards=True, infer_residuals=residual, verify_only=True
        )
        slot = dict(artifact=admit(frozen), admitted=True)
        rows = [b18._attempt(e, "compiled", out, None, slot, tools=family.TOOLS["S"], limit=32)[0] for e in ev]
        print(
            exact,
            residual,
            sum(r["success"] for r in rows[:4]),
            sum(r["success"] for r in rows[4:]),
            sum(r["incorrect_effects"] for r in rows),
            sum(r["incorrect_effects"] for r in rows[4:]),
            estimate,
        )
