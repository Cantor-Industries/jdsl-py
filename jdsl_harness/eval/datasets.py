"""B04: benchmark configs, baselines and the retained-row contract.

A benchmark that silently drops unfavourable rows is not a benchmark. This module
deselects nothing: every attempted (world, seed) cell is emitted, with an explicit
outcome (`ok`, `failed_compile`, `error`) and a cause. Trivial baselines (no-op,
random, adjacency) run under the same row contract so a real system can be
compared against them rather than against nothing.
"""
from __future__ import annotations

import hashlib
import json
import random
from typing import Any

from jdsl.ir.schema import BehaviorIR, IRAction, IRSequence
from jdsl_harness.compiler import compile_behavior, normalize_all
from jdsl_harness.compiler.normalize import NormEpisode
from jdsl_harness.eval.scorer import score_ir
from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1
from jdsl_harness.eval.split import freeze, validate_split
from jdsl_harness.eval.world import get_world, world_classes

# public development suite (already seen by coding agents; not blind)
PUBLIC_DEV = {"mode": "recovery", "worlds": ["w0", "w1", "w2", "wb"],
              "seeds": [1, 2, 3], "n_episodes": 3, "split": "dev"}

# a config that CAN move to the owner-run final suite. It only describes the
# public worlds here; the private cases live outside this repo.
FINAL_TEMPLATE = {"mode": "recovery", "worlds": ["<private-world>"],
                  "seeds": "[owner]", "n_episodes": "[owner]", "split": "final"}

ROW_FIELDS = ["baseline", "world", "seed", "n_episodes", "outcome", "cause",
              "ref_precision", "ref_recall", "v1_binding_accuracy",
              "v1_structural_spurious_rate", "v1_guard_recall"]


class ConfigError(ValueError):
    """A config is malformed and no valid report can be produced."""


def resolve_config(config: dict[str, Any]) -> dict[str, Any]:
    """Validate shape, then echo it back with a content hash (no defaults hidden)."""
    for key in ("mode", "worlds", "seeds", "n_episodes", "split"):
        if key not in config:
            raise ConfigError(f"config missing {key!r}")
    if config["mode"] not in ("recovery", "execution", "comparison"):
        raise ConfigError(f"unknown mode {config['mode']!r}")
    if not config["worlds"] or not config["seeds"]:
        raise ConfigError("config needs at least one world and one seed")
    if not isinstance(config["n_episodes"], int) or config["n_episodes"] < 1:
        raise ConfigError("n_episodes must be a positive int")
    # A public world has been read by agents; calling it "final" would launder
    # development evidence as a blind result (§3.3). Only the (absent) private
    # world may carry split="final"; the owner's runner registers it.
    public_keys = set(world_classes())
    if config["split"] == "final" and any(w in public_keys for w in config["worlds"]):
        raise ConfigError(
            "public worlds cannot be declared 'final'; they are development "
            "fixtures. Use the owner-run private world for a blind split.")
    resolved = dict(config)
    resolved["config_hash"] = hashlib.sha256(
        json.dumps(config, sort_keys=True, default=repr).encode()).hexdigest()
    return resolved


def _row(baseline: str, world_key: str, seed: int, n: int, *, outcome: str,
         cause: str | None = None, score=None, v1=None) -> dict[str, Any]:
    return {
        "baseline": baseline, "world": world_key, "seed": seed, "n_episodes": n,
        "outcome": outcome, "cause": cause,
        "ref_precision": (score or {}).get("ref_precision"),
        "ref_recall": (score or {}).get("ref_recall"),
        "v1_binding_accuracy": (v1 or {}).get("binding_accuracy"),
        "v1_structural_spurious_rate": (v1 or {}).get("structural_spurious_rate"),
        "v1_guard_recall": (v1 or {}).get("guard_recall"),
    }


# ---------------------------------------------------------------------------
# baselines
# ---------------------------------------------------------------------------

def _ir(*nodes) -> BehaviorIR:
    return BehaviorIR(root=IRSequence(type="sequence", id="root", children_=list(nodes)))


def noop_package(world: Any) -> BehaviorIR:
    """Emits nothing: a no-op cannot win an allowed case, and is the floor."""
    return _ir()


def random_package(world: Any, rng: random.Random) -> BehaviorIR:
    """Structurally valid but semantically arbitrary, so structure-only scoring
    cannot reward it."""
    truth = ground_truth_v1(world)
    caps = truth.get("capabilities") or ["lookup"]
    nodes = [IRAction(type="action", id=f"r{i}", tool=rng.choice(caps),
                      arguments={"x": {"const": rng.randint(0, 9)}}, store=f"r{i}")
             for i in range(rng.randint(1, 3))]
    return _ir(*nodes)


def adjacency_package(episodes: list[NormEpisode]) -> BehaviorIR:
    """Replay the first episode's tool sequence literally (skeleton baseline).

    This is the "do the obvious thing" baseline: it shows how much the compiler
    adds over simply copying the most recent success.
    """
    if not episodes:
        return _ir()
    nodes = []
    for i, step in enumerate(episodes[0].steps):
        args = {k: {"const": v} for k, v in step.arguments.items()}
        nodes.append(IRAction(type="action", id=f"adj{i}", tool=step.logical_tool,
                              arguments=args, store=step.store or f"adj{i}"))
    return _ir(*nodes)


def baseline_rows(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Every attempted cell, for the compiler and each baseline, with no drops."""
    resolved = resolve_config(config)
    rows: list[dict[str, Any]] = []
    for world_key in resolved["worlds"]:
        for seed in resolved["seeds"]:
            world = get_world(world_key, seed)
            episodes = world.generate_episodes(resolved["n_episodes"])
            normalized = normalize_all(episodes)
            rows.extend(_compiler_rows(world_key, seed, resolved, episodes, world))
            rows.extend(_baseline_row("noop", world_key, seed, resolved,
                                      noop_package(world), world))
            rng = random.Random(seed)
            rows.extend(_baseline_row("random", world_key, seed, resolved,
                                      random_package(world, rng), world))
            rows.extend(_baseline_row("adjacency", world_key, seed, resolved,
                                      adjacency_package(normalized), world))
    return rows


def _compiler_rows(world_key, seed, resolved, episodes, world) -> list[dict]:
    try:
        compiled = compile_behavior(episodes, name=f"{world_key}_s{seed}")
    except Exception as error:  # noqa: BLE001 - a crash is a retained row, not a drop
        return [_row("jdsl", world_key, seed, resolved["n_episodes"],
                     outcome="error", cause=f"{type(error).__name__}: {error}")]
    v0 = score_ir(compiled.compiled.ir, world.ground_truth())
    v1 = score_ir_v1(compiled.compiled.ir, ground_truth_v1(world))
    outcome = "ok" if compiled.verification.ok else "failed_compile"
    cause = None if outcome == "ok" else compiled.verification.admission
    return [_row("jdsl", world_key, seed, resolved["n_episodes"], outcome=outcome,
                 cause=cause, score=v0, v1=v1)]


def _baseline_row(name, world_key, seed, resolved, ir, world) -> list[dict]:
    v0 = score_ir(ir, world.ground_truth())
    v1 = score_ir_v1(ir, ground_truth_v1(world))
    return [_row(name, world_key, seed, resolved["n_episodes"], outcome="ok",
                 score=v0, v1=v1)]


# ---------------------------------------------------------------------------
# determinism / manifest
# ---------------------------------------------------------------------------

def rows_hash(rows: list[dict[str, Any]]) -> str:
    """Content hash of the scientific row set (independent of ordering)."""
    ordered = sorted(rows, key=lambda r: (r["baseline"], r["world"], r["seed"]))
    return hashlib.sha256(
        json.dumps(ordered, sort_keys=True, default=repr).encode()).hexdigest()


def build_manifest(config: dict[str, Any], rows: list[dict[str, Any]],
                   split: dict[str, list[NormEpisode]], *,
                   seed_of=None, target_of=None, family_of=None) -> dict[str, Any]:
    """Provenance for a run: config hash, split hash, row hash, counts.

    A leaky split is refused here, so a manifest can never make an invalid
    dataset look frozen and legitimate (§3.3, E07).
    """
    resolved = resolve_config(config)
    validation = validate_split(split, seed_of=seed_of, target_of=target_of,
                                family_of=family_of)
    validation.raise_for_leaks()
    frozen = freeze(split, seed_range=resolved["seeds"],
                    world_keys=resolved["worlds"], config=resolved)
    return {
        "config_hash": resolved["config_hash"],
        "split_hash": frozen["split_hash"],
        "rows_hash": rows_hash(rows),
        "n_rows": len(rows),
        "n_attempted": len(rows),
        "outcomes": _count(rows, "outcome"),
    }


def _count(rows: list[dict], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        out[row[key]] = out.get(row[key], 0) + 1
    return out


REQUIRED_BASELINES = ("jdsl", "noop", "random", "adjacency")


def ensure_complete(rows: list[dict[str, Any]], config: dict[str, Any]) -> None:
    """Every (baseline, world, seed) cell must be present exactly once.

    The expected baseline set is fixed (`REQUIRED_BASELINES`), not derived from
    the rows: otherwise dropping an entire baseline would silently pass.
    """
    resolved = resolve_config(config)
    expected = {(b, w, s) for b in REQUIRED_BASELINES for w in resolved["worlds"]
                for s in resolved["seeds"]}
    actual = [(r["baseline"], r["world"], r["seed"]) for r in rows]
    if len(actual) != len(set(actual)):
        raise ValueError("duplicate rows: a cell was emitted more than once")
    missing = expected - set(actual)
    if missing:
        raise ValueError(f"missing cells (rows were dropped): {sorted(missing)}")
    extra = set(actual) - expected
    if extra:
        raise ValueError(f"unexpected cells: {sorted(extra)}")


__all__ = [
    "PUBLIC_DEV", "FINAL_TEMPLATE", "ROW_FIELDS", "REQUIRED_BASELINES",
    "ConfigError", "resolve_config", "noop_package", "random_package",
    "adjacency_package", "baseline_rows", "rows_hash", "build_manifest",
    "ensure_complete", "validate_split",
]
