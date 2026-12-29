"""Replay only the stored construction turns. Use a fresh destination."""

import json
import sys
from pathlib import Path

from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.workflows import b18, b19, public
from jdsl_harness.eval.workflows import b18_families as fam
from jdsl_harness.eval.workflows import b19_order as d
from jdsl_harness.eval.workflows.b18_report import read_rows


def previous(out):
    base = Path("evidence/jdsl-bench-v0.1-b18/b18-01/deepseek-family-only/deepseek")
    for scope in ["D01", "S"]:
        episodes = []
        hosts = []
        wanted = {c.name: c for c in fam.split(scope[0])[0]}
        for row in read_rows(base / scope):
            if row["arm"] != "training" or not row["success"]:
                continue
            c = wanted[row["case"]]
            host = c.fresh()
            for r in row["audit"]:
                assert host.call(r["name"], r["key"], r["value"]) == r["result"]
            hosts.append(host)
            episodes.append(b18.capture(c, host, row["turns"]))
        p = out / scope
        p.mkdir()
        slot = b19.freeze(p, episodes)
        assert not slot["admitted"]
        print(scope, slot["failure"][:300])
        if scope == "D01":
            diag = d.compare(*hosts)
            print({k: v for k, v in diag.items() if k != "traces"})
            b18._write(p / "order.json", diag)


def current(base, out):
    for f in "DFS":
        roots = {c.name: c for c in fam.split(f)[0]}
        episodes = []
        for row in sorted(
            read_rows(base / "deepseek" / f),
            key=lambda row: list(roots).index(row["case"]) if row["case"] in roots else 100,
        ):
            if row["arm"] != "training" or not row["success"]:
                continue
            case = roots[row["case"]]
            h = case.fresh()
            turns = []
            for turn in row["turns"]:
                action = turn["dispatched"]
                assert h.call(**action) == turn["observation"]
                turns.append(
                    dict(messages=turn["messages"], response=public.encode(action), observation=turn["observation"])
                )
            canonical = [
                dict(role="system", content=b19.prompt(f)),
                dict(role="user", content=public.encode(h.request)),
            ]
            for turn in turns:
                turn["messages"] = canonical.copy()
                canonical.extend(
                    [
                        dict(role="assistant", content=turn["response"]),
                        dict(role="user", content=public.encode(turn["observation"])),
                    ]
                )
            episodes.append(b18.capture(case, h, turns))
        assert [ep.episode_id for ep in episodes] == json.loads((base / "deepseek" / f / "freeze.json").read_text())[
            "episodes"
        ]
        result = compile_behavior(episodes, infer_guards=True, infer_residuals=True, name="A8_train")
        stats = result.compiled.stats
        print(
            f, stats.get("note"), stats.get("recovery_error"), len(result.guard_candidates), len(result.residual_flags)
        )
        p = out / ("after-" + f + ".json")
        with p.open("x") as s:
            json.dump(
                dict(
                    stats=stats,
                    verification=result.verification.to_dict(),
                    gates=[g.to_dict() for g in result.guard_candidates],
                    episodes=[ep.episode_id for ep in episodes],
                ),
                s,
                default=str,
                sort_keys=True,
            )

        folder = out / ("final-" + f)
        folder.mkdir()
        slot = b19.freeze(folder, episodes)
        print("final admission", f, slot["admitted"], slot.get("failure"))


if __name__ == "__main__":
    base = Path(sys.argv[1])
    out = Path(sys.argv[2])
    out.mkdir(exist_ok=False)
    previous(out)
    current(base, out)
