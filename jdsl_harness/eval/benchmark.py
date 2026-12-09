"""P26/P30: Recovery benchmark runner for W0, W1 (residual) and W2 (guard).

For each seed and world it generates episodes, compiles them, scores the compiled
IR, and returns one row per (world, seed). The runner is offline and deterministic:
the same config always yields the same rows.

B02: each row now carries a second, independent score produced by
`eval.scoring_v1` (`score_ir_v1`). The v0 columns keep their names, order and
meaning so `legacy-v0` results stay reproducible; the v1 columns are additive and
named `v1_*`. A consumer that reads v0 fields is unaffected; a consumer that wants
slot/edge truth reads the `v1_*` columns or calls `score_ir_v1` directly.
"""
from __future__ import annotations

import csv
from pathlib import Path

from jdsl.ir.schema import IRGuard, IRPredict
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.scorer import score_ir
from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1
from jdsl_harness.eval.world import get_world, world_classes

# The available worlds come from the registry, so adding a world (e.g. world B)
# never means editing the runner (design §3.3).
WORLDS = world_classes()
# v0 columns: frozen order, never reordered (legacy-v0 reproducibility, B02).
_V0_FIELDS = ["world", "seed", "compile_ok", "replay_coverage",
              "ref_precision", "ref_recall", "spurious_rate", "caps_match",
              "residual_recovered", "guard_recovered"]
# v1 columns: additive, emitted after the v0 block.
_V1_FIELDS = ["v1_ref_precision", "v1_ref_recall",
              "v1_binding_accuracy", "v1_input_accuracy",
              "v1_structural_spurious_rate",
              "v1_guard_recall", "v1_guard_precision",
              "v1_residual_recall", "v1_residual_precision", "v1_zero_invented"]
_FIELDS = _V0_FIELDS + _V1_FIELDS


def run_benchmark(seeds: list[int], n_episodes: int = 3,
                  worlds: list[str] | None = None,
                  *, infer_residuals: bool = False, scoring: str = "v0") -> dict:
    """Compile and score every (world, seed); return rows plus a summary.

    `infer_residuals` passes the P35 flag through to the compiler (E04: the v0
    runner previously had no way to run the flag on). `scoring` selects which
    columns are populated: "v0" (default, backwards compatible) also computes the
    v1 fields, while "v1" is an alias for the same behaviour kept for callers
    that want to be explicit.
    """
    if scoring not in {"v0", "v1"}:
        raise ValueError(f"unknown scoring schema {scoring!r}")
    rows = []
    for key in (worlds or ["w0"]):
        for s in seeds:
            world = get_world(key, s)
            episodes = world.generate_episodes(n_episodes)
            compiled = compile_behavior(episodes, name=f"{key}_s{s}",
                                        infer_residuals=infer_residuals)
            gt = world.ground_truth()
            nodes = compiled.compiled.ir.walk()
            score = score_ir(compiled.compiled.ir, gt)
            v1 = score_ir_v1(compiled.compiled.ir, ground_truth_v1(world))
            rows.append({
                "world": key,
                "seed": s,
                "compile_ok": compiled.verification.ok,
                "replay_coverage": compiled.verification.replay_coverage,
                **score,
                # P30: the ref metrics above do not measure whether the residual
                # decision or the guard predicate was actually recovered.
                "residual_recovered": _residual_recovered(nodes, gt),
                "guard_recovered": _guard_recovered(nodes, gt),
                # B02: v1 slot/edge truth (additive).
                "v1_ref_precision": v1["ref_precision"],
                "v1_ref_recall": v1["ref_recall"],
                "v1_binding_accuracy": v1["binding_accuracy"],
                "v1_input_accuracy": v1["input_accuracy"],
                "v1_structural_spurious_rate": v1["structural_spurious_rate"],
                "v1_guard_recall": v1["guard_recall"],
                "v1_guard_precision": v1["guard_precision"],
                "v1_residual_recall": v1["residual_recall"],
                "v1_residual_precision": v1["residual_precision"],
                "v1_zero_invented": v1["zero_invented"],
            })
    return {"results": rows, "count": len(rows), "scoring": scoring}


def _residual_recovered(nodes: list, gt: dict) -> bool | None:
    residual = gt.get("residual")
    if not residual:
        return None
    return any(isinstance(n, IRPredict) and n.signature == residual["signature"]
               for n in nodes)


def _guard_recovered(nodes: list, gt: dict) -> bool | None:
    if not gt.get("guard"):
        return None
    return any(isinstance(n, IRGuard) for n in nodes)


def summarise(rows: list[dict]) -> dict[str, dict[str, float]]:
    """Mean of each metric per world, for the committed results note.

    B02: also reports `n_rows`, the number of distinct seeds contributing to each
    world's means, so an average is never read without its population (§3.3).
    """
    acc: dict[str, dict[str, list[float]]] = {}
    for row in rows:
        bucket = acc.setdefault(row["world"], {})
        for field in _FIELDS[2:]:
            value = row.get(field)
            if isinstance(value, bool):
                value = 1.0 if value else 0.0
            if value is None:
                continue
            bucket.setdefault(field, []).append(float(value))
    out: dict[str, dict[str, float]] = {}
    for world, metrics in acc.items():
        out[world] = {field: sum(vals) / len(vals) for field, vals in metrics.items()}
        out[world]["n_rows"] = float(len({r["seed"] for r in rows if r["world"] == world}))
    return out


def write_csv(results: list[dict], path: str) -> Path:
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(_FIELDS)
        for r in results:
            writer.writerow([r.get(field) for field in _FIELDS])
    return Path(path)


__all__ = ["run_benchmark", "summarise", "write_csv", "WORLDS"]
