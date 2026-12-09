"""B01.3 - the `infer_residuals=True` counterpart to the legacy v0 run.

Originally written because `run_benchmark` accepted no compiler flags (E04).
B02 added `infer_residuals`, but this probe is kept as the independent
direct-API check: it replays the runner's loop by hand so the flag-on rows do not
depend on the runner's plumbing. Retaining both is the B02 cross-check.

    .venv/bin/python benchmarks/v0.1/probes/p30_infer_residuals_on.py \
        > benchmarks/v0.1/raw/p30-infer-residuals-on.json

`ir_identical_to_flag_off` records whether the flag changed the artifact at all,
which is the negative-control signal for W0/W2 (it should be True there).
"""
from __future__ import annotations

import json

from jdsl.ir.schema import IRAction, IRGuard, IRPredict
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.scorer import score_ir
from jdsl_harness.eval.world import get_world

WORLDS = ["w0", "w1", "w2", "wb"]
SEEDS = [1, 2, 3]


def ir_summary(ir) -> list:
    out = []
    for node in ir.walk():
        if isinstance(node, IRAction):
            out.append(("action", node.tool, json.dumps(node.arguments, sort_keys=True)))
        elif isinstance(node, IRPredict):
            out.append(("predict", node.signature))
        elif isinstance(node, IRGuard):
            out.append(("guard", repr(node.expression)))
        else:
            out.append((type(node).__name__,))
    return out


def main() -> None:
    rows = []
    for key in WORLDS:
        for seed in SEEDS:
            world = get_world(key, seed)
            episodes = world.generate_episodes(3)
            truth = world.ground_truth()
            off = compile_behavior(episodes, name=f"{key}_s{seed}")
            on = compile_behavior(episodes, name=f"{key}_s{seed}", infer_residuals=True)
            nodes = on.compiled.ir.walk()
            rows.append({
                "world": key, "seed": seed, "infer_residuals": True,
                "compile_ok": on.verification.ok,
                "replay_coverage": on.verification.replay_coverage,
                **score_ir(on.compiled.ir, truth),
                "residual_recovered": (
                    None if not truth.get("residual") else
                    any(isinstance(n, IRPredict) and n.signature == truth["residual"]["signature"]
                        for n in nodes)),
                "guard_recovered": (
                    None if not truth.get("guard") else
                    any(isinstance(n, IRGuard) for n in nodes)),
                "ir_identical_to_flag_off": ir_summary(off.compiled.ir) == ir_summary(on.compiled.ir),
            })
    print(json.dumps({"schema": "legacy-v0+flag-on", "seeds": SEEDS,
                      "n_episodes": 3, "worlds": WORLDS, "rows": rows}, indent=2, default=str))


if __name__ == "__main__":
    main()
