"""Derive an action's admissibility precondition from recorded evidence.

The runtime can enforce `IRAction.requires`; something has to *choose* the
requirement. That choice is an inference, so it follows the same discipline as the
rest of this track: it is supported by independent observations or it is not
emitted, and it is never allowed to invent a rule the evidence does not show.

The concrete evidence shape: an episode where the action ran, and another episode of
the same action where it was *refused*. The difference has to be attributable to one
field. If exactly one field on the action's *own resolved arguments* holds a
consistent value wherever the action ran and never holds that value where it was
refused, that field is the candidate requirement.

"Did not run" is not the same as "was refused", and conflating them is how an
invented rule gets emitted. A tool can be absent from an episode because policy
denied it, or because an earlier step failed, or because the call itself errored,
or because the capture is truncated. Only the first is evidence; the rest are
recorded as `INTERRUPTED` and excluded from the contrast entirely.

Four refusals of the *output* matter more than the positive case:

* **no negative evidence** -- the action always ran, so nothing was ever refused
  and there is no contrast to learn from. Emitting a requirement here would invent
  a policy constraint from an absence of data.
* **the fields do not separate the cases** -- the allowed and refused runs agree on
  every field, so the difference is not visible in state and must not be guessed.
* **two fields both separate them** -- they are confounded, and picking either
  would be arbitrary. The result is marked ambiguous and nothing is emitted.
* **too little evidence to identify a field** -- with a single permitted run, any
  field unique to it separates. The mechanism reports the claim; the evidence bar
  (dev validation before emission) is P38's job, which is why `infer_admissibility`
  defaults to off.

The output is a plain `{path: {"const": value}}` mapping suitable for
`IRAction.requires`, plus a record of the evidence so a compile report can show
why an action was or was not fenced, and which episodes were set aside and why.

The requirement it returns can be enforced by the runtime, but setting
`IRAction.requires` from it is a separate, opt-in decision (`infer_admissibility`,
default off in `staticize`). B08 adds a second, independent route to the same
obligation -- a learned branch guard (`guard_contrast`), likewise default off -- and
the two are not meant to fire together for one obligation: the compiler should put
it in exactly one place so it is not counted twice.
"""
from __future__ import annotations

import copy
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
    # Episodes that settled nothing: a failed earlier step, a failed call, or a
    # truncated capture. Retained so a report can show what was set aside, rather
    # than silently treating an absence as a refusal.
    ignored: list[str] = field(default_factory=list)

    @property
    def emitted(self) -> bool:
        return self.verdict == SUPPORTED and bool(self.requires)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool, "verdict": self.verdict,
            "requires": self.requires, "separating": self.separating,
            "positives": self.positives, "negatives": self.negatives,
            "emitted": self.emitted, "evidence": self.evidence,
            "ignored": self.ignored,
        }


# What an episode says about whether the effect may run.
#
# PERMITTED: the action ran. It is evidence that the state admits it.
# REFUSED: the episode ran to the point of the action and did not run it, with
#          everything else succeeding. It is evidence that the state forbids it.
# INTERRUPTED: the action is absent for a reason unrelated to policy -- an earlier
#          step failed, the call itself errored, or the capture is truncated. It is
#          evidence of nothing, and pairing it against a permitted case manufactures
#          a contrast that does not exist.
PERMITTED = "permitted"
REFUSED = "refused"
INTERRUPTED = "interrupted"

_EVIDENCE = frozenset({PERMITTED, REFUSED})


@dataclass
class Observation:
    """One occurrence of a tool in one episode.

    `state` is the flat mapping of values the action's arguments resolved to when
    it ran (or would have run). Only what the action itself reads may be used: a
    requirement over an unrelated field would be an invented precondition.

    `outcome` says whether the episode permits the effect, refuses it, or settles
    nothing. Only permitted/refused are evidence. There is deliberately no boolean
    shortcut: collapsing ``INTERRUPTED`` into "not permitted" is exactly the defect
    this models, and a constructor offering it would re-open it quietly.
    """
    tool: str
    outcome: str
    state: dict[str, Any] = field(default_factory=dict)
    episode_id: str = ""

    def __post_init__(self) -> None:
        if self.outcome not in (PERMITTED, REFUSED, INTERRUPTED):
            raise ValueError(
                f"unknown observation outcome {self.outcome!r}; expected one of "
                f"{PERMITTED!r}, {REFUSED!r}, {INTERRUPTED!r}")

    @property
    def is_evidence(self) -> bool:
        return self.outcome in _EVIDENCE

    @property
    def permitted(self) -> bool:
        return self.outcome == PERMITTED


def _flat(state: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested dicts to dotted paths so a field can be compared directly.

    Only scalars become candidates. A list or other composite is not a predicate: a
    requirement of the form `orders == <this whole list>` is snapshot equality, and
    it "separates" the cases only because the changed row lives inside it. It would
    also fail the moment any unrelated row moved, so it is not a policy and must not
    compete with one for the ambiguity verdict.
    """
    out: dict[str, Any] = {}
    for key, value in state.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            out.update(_flat(value, prefix=f"{path}."))
        elif isinstance(value, (list, tuple, set)):
            continue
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

    The signal is whether the tool ran in an episode and what the *pre-action state*
    was. State, not the caller's inputs: a policy is a fact about the thing being
    acted on, and a rule over what the caller asserted is the request restated. The
    arguments of a refused call do not exist, so the comparable slice is the state
    built by the steps that did run.

    Absence is classified, not assumed. A tool missing from an episode counts as a
    refusal only when the episode ran cleanly to the end without it: something else
    decided not to call it. If an earlier step failed, if the capture is truncated,
    or if the call itself errored, the episode says nothing about admissibility and
    is recorded as `INTERRUPTED`. Without that distinction an unrelated fault looks
    exactly like a policy denial, and the deriver will happily explain the
    difference using whichever field happens to vary.

    One observation per episode, not per call: an episode with several calls to the
    same tool still answers the single question "was this effect permitted here?".
    """
    out: list[Observation] = []
    for episode in episodes:
        steps = getattr(episode, "steps", None)
        if steps is not None:
            calls = [s for s in steps if s.logical_tool == tool]
            outcome = _classify(calls, steps, finished=getattr(episode, "finished", True))
            state = _pre_action_state(steps, calls)
        else:
            state, outcome = _classify_events(episode, tool)
        if not state and outcome != INTERRUPTED:
            # nothing was read and the run settled something: there is no state to
            # describe, so the episode cannot contribute a comparable observation
            continue
        out.append(Observation(tool=tool, outcome=outcome, state=state,
                               episode_id=getattr(episode, "episode_id", "")))
    return out


def _pre_action_state(steps: list[Any], calls: list[Any]) -> dict[str, Any]:
    """The state built by the steps up to the effect, keyed by store name.

    Identical in shape for an allowed and a refused episode, which is what makes a
    contrast possible: both ran the reads, only one ran the effect. Reading the
    stores rather than the caller's inputs keeps the candidate about the data.
    """
    stop = calls[0].index if calls else None
    state: dict[str, Any] = {}
    for step in steps:
        if stop is not None and step.index >= stop:
            break
        if not step.ok:
            continue
        name = step.store or step.logical_tool
        state[name] = step.result
    return state


def _classify(calls: list[Any], steps: list[Any], *, finished: bool) -> str:
    """Whether one episode permits, refuses, or settles nothing about the effect."""
    if calls:
        # reached the action: it ran, unless the call itself failed
        return PERMITTED if all(s.ok for s in calls) else INTERRUPTED
    if not finished:
        return INTERRUPTED          # truncated capture: the action may be missing
    if any(not s.ok for s in steps):
        return INTERRUPTED          # an earlier step failed before the action
    return REFUSED                  # ran to the end cleanly and did not call it


def _classify_events(episode: Any, tool: str) -> tuple[dict[str, Any], str]:
    """Classify a raw episode and capture the state that existed before the effect.

    The state comes from the blackboard writes the episode recorded, not from the
    caller's inputs. Both branches run the same reads, so the accumulated state has
    the same shape either way and the contrast is over data.
    """
    state: dict[str, Any] = {}
    started: list[str] = []
    failed: set[str] = set()
    any_failed = False
    finished = False
    at_effect: dict[str, Any] | None = None

    for event in episode.ordered():
        kind = getattr(event, "kind", None)
        payload = event.payload or {}
        if kind == "episode.finished":
            finished = True
        elif kind == "tool.call.started":
            name = (payload.get("tool") or {}).get("host_name")
            if name == tool:
                # the state as it stood immediately before the effect was dispatched
                started.append(event.event_id)
                if at_effect is None:
                    at_effect = copy.deepcopy(state)
        elif kind == "blackboard.write":
            key = payload.get("key")
            if key is not None:
                state[key] = payload.get("value")
        elif kind == "tool.call.failed":
            any_failed = True
            if event.parent_event_id in started:
                failed.add(event.parent_event_id)

    snapshot = at_effect if at_effect is not None else state
    if started:
        return snapshot, PERMITTED if not failed else INTERRUPTED
    if not finished or any_failed:
        return snapshot, INTERRUPTED
    return snapshot, REFUSED


def derive_requirement(observations: list[Observation], tool: str) -> AdmissibilityClaim:
    """Infer the precondition that separates an action's admissibility.

    `observations` may mix tools; only those for `tool` are used. Observations whose
    outcome settles nothing (`INTERRUPTED`) are dropped *before* the contrast is
    built: including them as negatives is what let a timed-out read look like a
    policy refusal.
    """
    relevant = [o for o in observations if o.tool == tool]
    if not relevant:
        return AdmissibilityClaim(tool=tool, verdict=NO_EVIDENCE)

    evidence = [o for o in relevant if o.is_evidence]
    if not evidence:
        claim = AdmissibilityClaim(tool=tool, verdict=NO_NEGATIVE_EVIDENCE)
        claim.ignored = [o.episode_id for o in relevant if o.episode_id]
        return claim

    positives = [o for o in evidence if o.permitted]
    negatives = [o for o in evidence if not o.permitted]
    claim = AdmissibilityClaim(
        tool=tool, verdict="", positives=len(positives), negatives=len(negatives),
        evidence=[o.episode_id for o in evidence if o.episode_id])
    claim.ignored = [o.episode_id for o in relevant
                     if not o.is_evidence and o.episode_id]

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
