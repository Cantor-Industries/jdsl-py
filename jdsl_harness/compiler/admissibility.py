"""Derive an action's admissibility precondition from recorded evidence.

The runtime can enforce `IRAction.requires`; something has to *choose* the
requirement. That choice is an inference, so it follows the same discipline as the
rest of this track: it is supported by independent observations or it is not
emitted, and it is never allowed to invent a rule the evidence does not show.

The concrete evidence shape: an episode where the action ran, and another episode
of the same action where it did not. The difference has to be attributable to one
field. If exactly one field on the action's *own resolved arguments* holds a
consistent value wherever the action ran and never holds that value where it was
skipped, that field is the candidate requirement.

Three refusals matter more than the positive case:

* **no negative evidence** -- the action always ran, so nothing was ever refused
  and there is no contrast to learn from. Emitting a requirement here would invent
  a policy constraint from an absence of data.
* **the fields do not separate the cases** -- both episodes agree on every field,
  so the difference is not visible in state and must not be guessed.
* **two fields both separate them** -- they are confounded, and picking either
  would be arbitrary. The result is marked ambiguous and nothing is emitted.

The output is a plain `{path: {"const": value}}` mapping suitable for
`IRAction.requires`, plus a record of the evidence so a compile report can show
why an action was or was not fenced.

This is report-only in the sense that `compile_behavior` does not yet call it: the
policy world's oracle already encodes its rule in how it behaves, and wiring an
inferred requirement into the shipped package is a B08 decision (learned guards
stay off). What this module establishes is that the *mechanism* is reachable from
evidence, and the cases where it must stay silent.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# The verdicts. Only SUPPORTED produces a requirement.
SUPPORTED = "supported"
NO_NEGATIVE_EVIDENCE = "no_negative_evidence"
NO_SEPARATING_FIELD = "no_separating_field"
AMBIGUOUS = "ambiguous"
NO_EVIDENCE = "no_evidence"


@dataclass
class AdmissibilityClaim:
    """One inference about when a tool may run."""
    tool: str
    verdict: str
    requires: dict[str, Any] = field(default_factory=dict)
    separating: list[str] = field(default_factory=list)   # every field that separated
    positives: int = 0
    negatives: int = 0
    evidence: list[str] = field(default_factory=list)     # episode ids, for audit

    @property
    def emitted(self) -> bool:
        return self.verdict == SUPPORTED and bool(self.requires)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool, "verdict": self.verdict,
            "requires": self.requires, "separating": self.separating,
            "positives": self.positives, "negatives": self.negatives,
            "emitted": self.emitted, "evidence": self.evidence,
        }


@dataclass
class Observation:
    """One occurrence of a tool in one episode.

    `state` is the flat mapping of values the action's arguments resolved to when
    it ran (or would have run). Only what the action itself reads may be used: a
    requirement over an unrelated field would be an invented precondition.
    """
    tool: str
    acted: bool                  # True: the tool ran. False: it was skipped/refused
    state: dict[str, Any]
    episode_id: str = ""


def _flat(state: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested dicts to dotted paths so a field can be compared directly."""
    out: dict[str, Any] = {}
    for key, value in state.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            out.update(_flat(value, prefix=f"{path}."))
        else:
            out[path] = value
    return out


def _same(a: Any, b: Any) -> bool:
    """Equality that keeps `True` from matching `1`: at a policy boundary a flag
    and a number are not interchangeable."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def observations_from_episodes(episodes: list[Any], tool: str) -> list[Observation]:
    """Turn recorded episodes into one admissibility observation per occurrence.

    The signal is whether the tool ran in an episode and what the episode's
    *caller inputs* were. That is the right place to look: a policy is a rule over
    the state the caller supplied, not over an argument the tool was handed — the
    arguments of a refused call do not even exist.

    This deliberately reports one observation per episode, not per tool call, and
    only for episodes where the tool appears at all (running or not). An episode in
    which the tool was never reachable would otherwise be an unexplained negative.
    """
    out: list[Observation] = []
    for episode in episodes:
        inputs: dict[str, Any] = {}
        ran = False
        for event in episode.ordered():
            if getattr(event, "kind", None) == "episode.started":
                inputs = dict(event.payload.get("inputs") or {})
            elif getattr(event, "kind", None) == "tool.call.started":
                if (event.payload.get("tool") or {}).get("host_name") == tool:
                    ran = True
        if not inputs:
            continue
        out.append(Observation(tool=tool, acted=ran, state=inputs,
                               episode_id=getattr(episode, "episode_id", "")))
    return out


def derive_requirement(observations: list[Observation], tool: str) -> AdmissibilityClaim:
    """Infer the precondition that separates an action's admissibility.

    `observations` may mix tools; only those for `tool` are used.
    """
    relevant = [o for o in observations if o.tool == tool]
    if not relevant:
        return AdmissibilityClaim(tool=tool, verdict=NO_EVIDENCE)

    positives = [o for o in relevant if o.acted]
    negatives = [o for o in relevant if not o.acted]
    claim = AdmissibilityClaim(
        tool=tool, verdict="", positives=len(positives), negatives=len(negatives),
        evidence=[o.episode_id for o in relevant if o.episode_id])

    if not positives or not negatives:
        # Nothing was ever refused, or nothing ever ran: there is no contrast, and
        # a requirement derived from one side alone is not evidence.
        claim.verdict = NO_NEGATIVE_EVIDENCE
        return claim

    flat_pos = [_flat(o.state) for o in positives]
    flat_neg = [_flat(o.state) for o in negatives]

    # a field is separating when it is constant across the positives and never
    # takes that value in the negatives
    separating: dict[str, Any] = {}
    for field_name in sorted(set().union(*flat_pos, *flat_neg)):
        values = [f.get(field_name, _ABSENT) for f in flat_pos]
        if any(v is _ABSENT for v in values):
            # the allowed runs do not all carry the field, so it cannot be the
            # condition that admitted them
            continue
        # The refused runs must positively hold a *different* value. A field they
        # do not carry at all is not evidence of separation: absence is not a value,
        # and a requirement over it would pass or fail for the wrong reason.
        refused = [f.get(field_name, _ABSENT) for f in flat_neg]
        if any(v is _ABSENT for v in refused):
            continue
        first = values[0]
        if not all(_same(v, first) for v in values):
            continue          # not constant where the action was allowed
        if any(_same(v, first) for v in refused):
            continue          # also holds where it was refused, so it does not separate
        separating[field_name] = first

    claim.separating = sorted(separating)
    if not separating:
        claim.verdict = NO_SEPARATING_FIELD
        return claim
    if len(separating) > 1:
        # Confounded: both fields explain the data equally well. Choosing one
        # would be arbitrary, so nothing is emitted and the ambiguity is retained.
        claim.verdict = AMBIGUOUS
        return claim

    (path, value), = separating.items()
    claim.verdict = SUPPORTED
    claim.requires = {path: {"const": value}}
    return claim


class _Absent:
    def __repr__(self) -> str: return "<absent>"


_ABSENT = _Absent()


__all__ = ["AdmissibilityClaim", "Observation", "derive_requirement",
           "observations_from_episodes",
           "SUPPORTED", "NO_NEGATIVE_EVIDENCE", "NO_SEPARATING_FIELD", "AMBIGUOUS",
           "NO_EVIDENCE"]
