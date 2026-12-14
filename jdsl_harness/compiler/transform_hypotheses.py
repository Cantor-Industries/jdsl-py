"""Deterministic transform hypotheses, evaluated before trusting a model leaf.

B07 asks two things of this step: try the cheap deterministic explanations before
synthesizing a semantic leaf, and *report* the model burden next to whatever a
transform could have done. This module is report-only -- it never edits the IR.
The restricted expression language cannot express these transforms today, so a
hypothesis that holds is recorded as "the IR would need a transform it does not
have"; growing the language is v0.2.

Two clearly separate things live here:

* ``TRANSFORMS`` -- the approved v0.1 vocabulary from the directive: field
  extraction, equality lookup / unique match, and min/max. These read *typed*
  values: a scalar in the context, a field on a candidate row. Nothing here
  parses prose.

  The directive also lists "simple comparison". It is deliberately absent: a
  threshold that leaves exactly one row on one side selects the maximum (or
  minimum) of the compared field, so every decision it can make min/max already
  makes, and adding it would make each such case ambiguous rather than the one
  clean answer it has. That is recorded as a property test rather than a
  transform, so the omission is a finding instead of an oversight.

* ``fixture_leaks_answer`` -- a diagnostic on the *evidence*, not a transform. If
  the recorded prompt already spells out which row was chosen, then a model that
  answers correctly proves it can copy, not that it can decide. That is a
  property of how the fixture was written, so it is reported as a benchmark
  warning and is never allowed to stand in for a model leaf.

Neither reads domain words such as catalogue/order names: an observation carries a
plain context mapping and a candidate list, and everything below is structural.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# A transform is `(context, items) -> index or None`. None means it abstains (it
# cannot decide from what it was given), which differs from deciding wrongly: only
# a wrong, non-abstaining answer is a counterexample.
Transform = Callable[[dict[str, Any], list[Any]], "int | None"]

_SUPPORTED = "supported"        # every train *and* dev observation agrees
_TRAIN_ONLY = "train_only"      # fits the training groups, fails an independent one
_TRAIN_UNCONFIRMED = "train_unconfirmed"   # fits train; no dev evidence to confirm
_UNSUPPORTED = "unsupported"    # contradicts at least one training observation
_ABSTAINED = "abstained"        # never contradicts, but never decides either
_AMBIGUOUS = "ambiguous"        # ties another supported transform; do not pick one


@dataclass
class Observation:
    """One decision as recorded: the trusted context, the list, and the pick.

    `context` holds the scalar inputs available at decision time (exactly what an
    inferred leaf would be allowed to see). `items` is the candidate collection and
    `chosen_index` the row the trace actually selected.
    """
    context: dict[str, Any]
    items: list[Any]
    chosen_index: int
    episode_id: str = ""
    split: str = "train"        # "train" | "dev"


@dataclass
class HypothesisResult:
    name: str
    status: str
    train_agree: int = 0
    train_decided: int = 0
    dev_agree: int = 0
    dev_decided: int = 0
    counterexamples: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "transform": self.name, "status": self.status,
            "train_agree": self.train_agree, "train_decided": self.train_decided,
            "dev_agree": self.dev_agree, "dev_decided": self.dev_decided,
            "counterexamples": list(self.counterexamples),
        }


# ---------------------------------------------------------------------------
# shared, typed helpers
# ---------------------------------------------------------------------------

def _same(a: Any, b: Any) -> bool:
    """Typed equality: bools never equal numbers (True is not 1)."""
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def _as_position(value: Any, items: list[Any]) -> int | None:
    """Interpret a context scalar as a position in `items`, when it is one.

    Accepts an int and a digit string (an untyped teacher may store its choice as
    text). A bool is never a position -- Python reads True as 1 -- and a negative
    number is not a row.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value < len(items) else None
    if isinstance(value, str) and value.isdigit():
        n = int(value)
        return n if 0 <= n < len(items) else None
    return None


def _numeric_field_values(item: Any) -> list[float]:
    """The numeric (non-bool) field values of a candidate row."""
    if not isinstance(item, dict):
        return []
    return [float(v) for v in item.values()
            if not isinstance(v, bool) and isinstance(v, (int, float))]


# ---------------------------------------------------------------------------
# the approved v0.1 vocabulary -- typed, general, no prose parsing
# ---------------------------------------------------------------------------

def _t_field_extraction(context: dict[str, Any], items: list[Any]) -> int | None:
    """A context field already holds the chosen position (a typed index input)."""
    for key in sorted(context):
        pos = _as_position(context[key], items)
        if pos is not None:
            return pos
    return None


def _t_equality_lookup(context: dict[str, Any], items: list[Any]) -> int | None:
    """Exactly one candidate has a field equal to a scalar in the context.

    This is the directive's "equality lookup / unique match": it matches typed
    values, so it abstains when two rows share the value (an ambiguous match is
    not a lookup) and when no context scalar matches any field.
    """
    picks: set[int] = set()
    for key in sorted(context):
        wanted = context[key]
        if isinstance(wanted, (dict, list)):
            continue
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            if any(_same(v, wanted) for v in item.values()):
                picks.add(i)
    return picks.pop() if len(picks) == 1 else None


def _extreme(direction: str) -> Transform:
    """The row with the smallest / largest numeric field (min/max)."""
    def run(context: dict[str, Any], items: list[Any]) -> int | None:
        best: tuple[float, int] | None = None
        for i, item in enumerate(items):
            for value in _numeric_field_values(item):
                if best is None or (value > best[0] if direction == "max"
                                    else value < best[0]):
                    best = (value, i)
        return best[1] if best is not None else None
    return run


# Fixed order so reports are stable.
TRANSFORMS: dict[str, Transform] = {
    "field_extraction": _t_field_extraction,
    "equality_lookup": _t_equality_lookup,
    "max_field": _extreme("max"),
    "min_field": _extreme("min"),
}


# ---------------------------------------------------------------------------
# evidence diagnostic -- NOT a transform, never a substitute for a leaf
# ---------------------------------------------------------------------------

def _mentions_whole_token(text: str, value: str) -> bool:
    """`value` appears in `text` as a run of the same characters, not as a
    fragment of a longer word. `W1` must not be found inside `W11`."""
    if not value:
        return False
    start = 0
    while True:
        at = text.find(value, start)
        if at < 0:
            return False
        before = text[at - 1] if at else ""
        after = text[at + len(value)] if at + len(value) < len(text) else ""
        if not before.isalnum() and not after.isalnum():
            return True
        start = at + 1


def fixture_leaks_answer(observations: list[Observation]) -> dict[str, Any]:
    """Does the recorded prompt already give the answer away?

    This is a property of the fixture, not a capability of the package. Its purpose
    is narrow and adversarial: to stop a headline like "the model scores 6/6" from
    being read as competence when the prompt simply stated the answer.

    There are two ways a prompt can do that, and they are **not** equally
    diagnostic:

    * **position** -- the prompt names the chosen row's index ("cancel order 1").
      This is unambiguous copying, and it is what a fixture must not do.
    * **attribute** -- the prompt shares a value with the chosen row ("the order
      that is still pending"). This is usually the *intent*: naming the feature is
      how the task is posed, and no text-only check can tell a legitimate selection
      criterion from a leak, because a criterion that singles out one row is, by
      definition, enough to identify it. So this is reported as information, not as
      a verdict of copying.

    A deterministic transform that resolves the choice from the prompt (e.g. an
    exact identifier lookup) is already reported by `evaluate_hypotheses`; this
    function does not duplicate that judgement.
    """
    leaked_by_position = 0
    names_an_attribute = 0
    textful = [o for o in observations
               if any(isinstance(v, str) for v in o.context.values())]
    for obs in textful:
        texts = [v for v in obs.context.values() if isinstance(v, str)]
        if any(_mentions_whole_token(t, str(obs.chosen_index)) for t in texts):
            leaked_by_position += 1
            continue
        row = obs.items[obs.chosen_index] if 0 <= obs.chosen_index < len(obs.items) else None
        if isinstance(row, dict) and any(
                isinstance(v, (str, int)) and not isinstance(v, bool)
                and _mentions_whole_token(t, str(v))
                for v in row.values() for t in texts):
            names_an_attribute += 1
    total = len(textful)
    return {
        "observations_with_text": total,
        # the conclusive signal: the prompt states the position
        "answer_in_prompt_as_position": leaked_by_position,
        # informational: the prompt names a value the chosen row also has (intent)
        "names_an_attribute": names_an_attribute,
        "leaks": leaked_by_position,
        "conclusive": total > 0 and leaked_by_position == total,
    }


# ---------------------------------------------------------------------------
# evaluation
# ---------------------------------------------------------------------------

def evaluate_hypotheses(
    observations: list[Observation],
    transforms: dict[str, Transform] | None = None,
) -> list[HypothesisResult]:
    """Run each approved transform over train/dev observations, independently.

    A transform is `supported` only when it decides every train observation
    correctly *and* every dev observation correctly. Fitting train but missing dev
    is `train_only` (overfit); fitting train with no independent check is
    `train_unconfirmed`; contradicting train is `unsupported`. Two or more that fit
    are marked `ambiguous`, because the evidence cannot tell them apart and picking
    one would be a guess.
    """
    transforms = TRANSFORMS if transforms is None else transforms
    train = [o for o in observations if o.split == "train"]
    dev = [o for o in observations if o.split == "dev"]

    results: list[HypothesisResult] = []
    for name in sorted(transforms):
        fn = transforms[name]
        result = HypothesisResult(name=name, status=_UNSUPPORTED)
        train_contradicted = False
        for obs in train:
            got = fn(obs.context, obs.items)
            if got is None:
                continue
            result.train_decided += 1
            if got == obs.chosen_index:
                result.train_agree += 1
            else:
                train_contradicted = True
                result.counterexamples.append(obs.episode_id or "train")
        for obs in dev:
            got = fn(obs.context, obs.items)
            if got is None:
                continue
            result.dev_decided += 1
            if got == obs.chosen_index:
                result.dev_agree += 1
            else:
                result.counterexamples.append(obs.episode_id or "dev")

        train_all = bool(train) and result.train_decided == len(train) \
            and result.train_agree == len(train)
        dev_all = bool(dev) and result.dev_decided == len(dev) \
            and result.dev_agree == len(dev)
        if train_contradicted:
            result.status = _UNSUPPORTED
        elif train_all and dev_all:
            result.status = _SUPPORTED
        elif train_all and dev:
            result.status = _TRAIN_ONLY
        elif train_all:
            result.status = _TRAIN_UNCONFIRMED
        elif result.train_decided == 0 and result.dev_decided == 0:
            result.status = _ABSTAINED
        else:
            result.status = _UNSUPPORTED
        results.append(result)

    candidates = [r for r in results if r.status in (_SUPPORTED, _TRAIN_UNCONFIRMED)]
    if len(candidates) > 1:
        for r in candidates:
            r.status = _AMBIGUOUS
    return results


# ---------------------------------------------------------------------------
# evidence assembly
# ---------------------------------------------------------------------------

def observations_from_residuals(episodes: list, flags: list,
                                context_key: str) -> list[Observation]:
    """Turn residual-flagged selections into (context, list, pick) observations.

    The bridge between what the detector found and what a transform can be tested
    against. It reads only what an inferred leaf would be allowed to see: the
    episode's recorded user text (if any, under `context_key`) and the list the
    flag names. The pick is recovered by locating the recorded argument value in
    that list, so a value that is not actually an element is dropped rather than
    coerced into a position.
    """
    out: list[Observation] = []
    for ep in episodes:
        for flag in flags:
            step = next((s for s in ep.steps if s.index == flag.index
                         and s.logical_tool == flag.tool), None)
            if step is None:
                continue
            chosen = step.arguments.get(flag.argument)
            listed = step.state_before.get(flag.list_root) if flag.list_root else None
            if not isinstance(listed, list):
                continue
            index = _locate(listed, chosen)
            if index is None:
                continue
            context: dict[str, Any] = {}
            request = getattr(ep, "user_request", None)
            if request:
                context[context_key] = request
            out.append(Observation(context=context, items=list(listed),
                                   chosen_index=index, episode_id=ep.episode_id))
    return out


def _locate(items: list[Any], chosen: Any) -> int | None:
    """The position of `chosen` in `items`, matching a dict by one of its scalar
    fields (the recorded argument is usually a field of the row, e.g. its id)."""
    if isinstance(chosen, dict):
        return next((i for i, row in enumerate(items) if row == chosen), None)
    hits = [i for i, row in enumerate(items)
            if isinstance(row, dict) and any(_same(v, chosen) for v in row.values())]
    return hits[0] if len(hits) == 1 else None


def summarise(results: list[HypothesisResult]) -> dict[str, Any]:
    """A compact verdict for a compile report: what the evidence supports.

    `verdict` is the single transform name when exactly one is supported, None
    when none is (the residual genuinely needs a decision), or a sorted list when
    several tie (ambiguity is preserved, never resolved by picking one).
    """
    selected = [r.name for r in results if r.status == _SUPPORTED]
    unconfirmed = [r.name for r in results if r.status == _TRAIN_UNCONFIRMED]
    tied = [r.name for r in results if r.status == _AMBIGUOUS]
    train_only = [r.name for r in results if r.status == _TRAIN_ONLY]
    if tied:
        verdict: Any = sorted(tied)
    elif len(selected) == 1:
        verdict = selected[0]
    elif len(unconfirmed) == 1:
        verdict = unconfirmed[0]
    else:
        verdict = None
    return {
        "deterministic_verdict": verdict,
        "confirmed": bool(selected) and not tied,
        "unconfirmed": sorted(unconfirmed),
        "ambiguous": sorted(tied),
        "train_only": sorted(train_only),
        "hypotheses": [r.to_dict() for r in results],
    }


__all__ = [
    "Observation", "HypothesisResult", "TRANSFORMS", "Transform",
    "evaluate_hypotheses", "fixture_leaks_answer", "observations_from_residuals",
    "summarise",
]
