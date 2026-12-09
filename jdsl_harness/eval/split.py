"""B04: dataset separation — canonical identity, grouping, split validation.

Random UUIDs are not a split. Splitting on a hash of the episode id puts two
copies of the same payload on opposite sides of the train/test line (E07), and a
paraphrase with the same scenario identity leaks just as badly. This module keys
a dataset by *normalized instance identity* (tool sequence + the argument values
that are not the target label) and validates a split before the compiler runs.

Splits are by group, never by row, so a group cannot appear on both sides.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from jdsl_harness.compiler.normalize import NormEpisode

TRAIN = "train"
DEV = "dev"
FINAL = "final"
SPLITS = (TRAIN, DEV, FINAL)

# Fields that are reserved for the checker and must never reach a compiler.
#
# Deliberately excludes `verdict`/`success`: those are the environment's own
# recorded outcome (the training label), which a real trace legitimately carries.
# A reserved field is an *answer key* the checker would consult to decide
# correctness, not an observation of what happened.
RESERVED_CHECKER_FIELDS = frozenset({
    "expected_outcome", "oracle_answer", "hidden_truth", "answer_key",
    "checker", "target_value",
})


class SplitError(ValueError):
    """A dataset split is invalid and must not be compiled on."""


@dataclass
class Leak:
    kind: str          # "duplicate" | "near_duplicate" | "reserved_field" | "shared_label" | "seed_reuse"
    detail: str
    episodes: list[str] = field(default_factory=list)


@dataclass
class ValidationResult:
    ok: bool
    leaks: list[Leak] = field(default_factory=list)

    def raise_for_leaks(self) -> None:
        if not self.ok:
            details = "; ".join(f"{leak.kind}: {leak.detail}" for leak in self.leaks)
            raise SplitError(f"dataset split rejected before compile: {details}")


# ---------------------------------------------------------------------------
# canonical identity
# ---------------------------------------------------------------------------

def canonical_payload(episode: NormEpisode) -> dict[str, Any]:
    """The part of an episode that defines its scenario, independent of id.

    Tool names in call order, plus each call's arguments with volatile values
    removed. This is what makes two ids that carry the same payload collide.
    """
    steps = []
    for step in episode.steps:
        steps.append({
            "tool": step.logical_tool,
            "args": _stable(step.arguments),
        })
    return {"steps": steps, "success": episode.success}


def _stable(value: Any) -> Any:
    return json.loads(json.dumps(value, sort_keys=True, default=repr))


def canonical_hash(episode: NormEpisode) -> str:
    """Deterministic hash of the canonical payload (not the episode id)."""
    blob = json.dumps(canonical_payload(episode), sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def scenario_identity(episode: NormEpisode, *, normalize: Callable[[Any], Any] | None) -> str:
    """Normalized instance identity: tool sequence + entity/target-free args.

    `normalize` lets a world collapse instance-specific literals (ids, names)
    so that a paraphrase of the same scenario shares an identity.
    """
    normalize = normalize or (lambda v: v)
    steps = []
    for step in episode.steps:
        steps.append({
            "tool": step.logical_tool,
            "args": {k: normalize(v) for k, v in sorted(step.arguments.items())},
        })
    return hashlib.sha256(
        json.dumps(steps, sort_keys=True, default=repr).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# grouping
# ---------------------------------------------------------------------------

@dataclass
class Group:
    group_id: str
    episodes: list[NormEpisode] = field(default_factory=list)


def group_by_identity(episodes: list[NormEpisode], *,
                      normalize: Callable[[Any], Any] | None = None,
                      label_key: Callable[[NormEpisode], str] | None = None) -> dict[str, Group]:
    """Group episodes by scenario identity (default: exact canonical payload)."""
    groups: dict[str, Group] = {}
    for episode in episodes:
        if label_key is not None:
            identity = label_key(episode)
        else:
            identity = scenario_identity(episode, normalize=normalize)
        groups.setdefault(identity, Group(group_id=identity)).episodes.append(episode)
    return groups


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------

def reserved_fields_present(episode: NormEpisode) -> list[str]:
    """Checker-only keys that leaked into the compiler-visible payload."""
    found = set()
    for step in episode.steps:
        found |= RESERVED_CHECKER_FIELDS & set(step.arguments)
        found |= RESERVED_CHECKER_FIELDS & set(step.state_before)
    found |= RESERVED_CHECKER_FIELDS & set(episode.outcome or {})
    return sorted(found)


def validate_split(split: dict[str, list[NormEpisode]], *,
                   normalize: Callable[[Any], Any] | None = None,
                   label_key: Callable[[NormEpisode], str] | None = None,
                   seed_of: Callable[[NormEpisode], Any] | None = None,
                   target_of: Callable[[NormEpisode], str | None] | None = None,
                   family_of: Callable[[NormEpisode], str] | None = None,
                   ) -> ValidationResult:
    """Reject a split that leaks across train/dev/final, before any compile.

    Checks:
    * exact canonical duplicates across splits (different ids, same payload);
    * near duplicates sharing a scenario identity across splits;
    * a group whose episodes straddle two splits;
    * reserved checker fields in any compiler-visible payload;
    * a shared entity label whose value appears as the target on both sides;
    * generator-seed reuse across splits (same seed => same planted instance);
    * a scenario family/branch straddling splits where branches are excluded.
    """
    leaks: list[Leak] = []
    unknown = set(split) - set(SPLITS)
    if unknown:
        leaks.append(Leak("invalid_split", f"unknown split names {sorted(unknown)}"))

    # reserved checker fields anywhere in the compiler payload
    for name, episodes in split.items():
        for episode in episodes:
            bad = reserved_fields_present(episode)
            if bad:
                leaks.append(Leak("reserved_field",
                                  f"{name}:{episode.episode_id} carries {bad}",
                                  [episode.episode_id]))

    # exact duplicates across splits
    by_hash: dict[str, dict[str, list[str]]] = {}
    for name, episodes in split.items():
        for episode in episodes:
            digest = canonical_hash(episode)
            by_hash.setdefault(digest, {}).setdefault(name, []).append(episode.episode_id)
    for digest, where in by_hash.items():
        if len(where) > 1:
            leaks.append(Leak("duplicate", f"identical payload in {sorted(where)}: {digest[:12]}",
                              [eid for ids in where.values() for eid in ids]))

    # near duplicates / group straddle by scenario identity
    by_identity: dict[str, set[str]] = {}
    for name, episodes in split.items():
        for episode in episodes:
            identity = (label_key(episode) if label_key
                        else scenario_identity(episode, normalize=normalize))
            by_identity.setdefault(identity, set()).add(name)
    for identity, names in by_identity.items():
        if len(names) > 1:
            kind = "near_duplicate" if len(names) >= 2 else "group_straddle"
            leaks.append(Leak(kind, f"scenario {identity[:12]} appears in {sorted(names)}"))

    # generator-seed reuse: one seed plants one instance, so reusing it on both
    # sides leaks the exact same entity/target values even if ids differ.
    if seed_of is not None:
        by_seed: dict[Any, set[str]] = {}
        for name, episodes in split.items():
            for episode in episodes:
                by_seed.setdefault(seed_of(episode), set()).add(name)
        for seed, names in by_seed.items():
            if len(names) > 1:
                leaks.append(Leak("seed_reuse",
                                  f"generator seed {seed!r} appears in {sorted(names)}"))

    # shared entity/target label across splits
    if target_of is not None:
        targets: dict[str, set[str]] = {}
        for name, episodes in split.items():
            for episode in episodes:
                value = target_of(episode)
                if value is not None:
                    targets.setdefault(value, set()).add(name)
        for value, names in targets.items():
            if len(names) > 1:
                leaks.append(Leak("shared_label",
                                  f"target {value!r} appears in {sorted(names)}"))

    # branch/family overlap where branches are meant to be held out
    if family_of is not None:
        by_family: dict[str, set[str]] = {}
        for name, episodes in split.items():
            for episode in episodes:
                by_family.setdefault(family_of(episode), set()).add(name)
        for family, names in by_family.items():
            if len(names) > 1:
                leaks.append(Leak("branch_overlap",
                                  f"family {family!r} appears in {sorted(names)}"))

    return ValidationResult(ok=not leaks, leaks=leaks)


def id_hash_partition(episode: NormEpisode, *, buckets: int = 2) -> int:
    """Historical replay partition by episode id.

    Kept for reproducibility of an *old* run (the same id always lands in the
    same bucket). It is **not** a valid train/test split: two ids carrying the
    same payload land in arbitrary buckets (E07). Use `freeze` + `validate_split`
    for anything that claims to be blind.
    """
    digest = hashlib.sha256(episode.episode_id.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % max(buckets, 1)


def freeze(split: dict[str, list[NormEpisode]], *, seed_range: list[int],
           world_keys: list[str], config: dict[str, Any]) -> dict[str, Any]:
    """A frozen manifest: content hashes, not a verbal assurance.

    Everything that could change a result is recorded and hashed so a later run
    can prove it used the same data, seeds and config.
    """
    dataset = {
        name: {episode.episode_id: canonical_hash(episode) for episode in episodes}
        for name, episodes in split.items()
    }
    payload = {"dataset": dataset, "seeds": seed_range, "worlds": world_keys,
               "config": config}
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=repr).encode("utf-8")).hexdigest()
    return {**payload, "split_hash": digest}


__all__ = [
    "TRAIN", "DEV", "FINAL", "SPLITS", "SplitError", "Leak", "ValidationResult",
    "canonical_payload", "canonical_hash", "scenario_identity", "Group",
    "group_by_identity", "reserved_fields_present", "validate_split", "freeze",
    "id_hash_partition",
]
