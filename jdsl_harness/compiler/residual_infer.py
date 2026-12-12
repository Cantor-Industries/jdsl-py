"""P34: residual inference, step 1 — detect varying-from-list arguments.

Analysis only; it does **not** change the compiled IR (that is P35). The idea: an
argument the compiler could not turn into exact dataflow may still be *structurally*
explained — each episode's value equals an element of a list that already existed
in trusted state, and the chosen element varies across episodes. That is the
signature of a residual selection decision (`orders[$selected_index].id`), not a
constant to freeze or a free input to prompt for.

The detector is intentionally conservative and evidence-based: it needs at least
two distinct observed values (something that actually varies) and at least two
episodes where the value is an element of an earlier list. Constants (W0's fixed
target) and coincidences (a trap value equal to a real one but never varying) do
not fire. Results go to the compile report only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from jdsl_harness.compiler.lineage import find_all_sources
from jdsl_harness.compiler.normalize import NormEpisode

# a slot with fewer than this many observed values that vary is not a selection
_MIN_DISTINCT = 2
_MIN_SUPPORT = 2

# P35: the floor for *emitting* an inferred residual (not just flagging it). Kept
# at the established evidence floor (P17) — two episodes of a varying choice is
# weak evidence and can be coincidence.
INFER_MIN_SUPPORT = 3

# The blackboard name given to the user's ask when an inferred leaf needs it. It
# is an interface convention, not a domain word: the compiler never looks for an
# `orders`/`tickets`-style name, and a caller-supplied argument already carrying
# this name wins over the captured text.
REQUEST_INPUT = "request"


@dataclass
class ResidualFlag:
    """A call slot whose argument variant looks like a list-selection decision."""
    tool: str
    argument: str
    index: int
    list_root: str | None                # the earlier list the value is an element of
    index_ref: str | None                # symbolic variable inside `[...]`, e.g. "$selected_index"
    distinct_values: int
    support: int                         # every independent group that supplies the slot
    fits: int = 0                        # independent groups the list actually explains
    path_template: str = ""              # the element path with `$<index_var>` substituted
    episodes: list[str] = field(default_factory=list)
    # B06: every plausible source kept when they cannot be disambiguated; empty
    # when a single source won. An ambiguous flag carries no path_template.
    ambiguous_sources: list[str] = field(default_factory=list)

    @property
    def ambiguous(self) -> bool:
        return len(self.ambiguous_sources) > 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool, "argument": self.argument, "index": self.index,
            "list_root": self.list_root, "index_ref": self.index_ref,
            "path_template": self.path_template,
            "ambiguous_sources": self.ambiguous_sources,
            "ambiguous": self.ambiguous,
            "distinct_values": self.distinct_values, "support": self.support,
            "fits": self.fits,
            "episodes": self.episodes,
        }


# P35: the plain name given to a synthesized selection index when the capture
# never recorded one (host traces carry no model-decision event, D1).
SYNTH_INDEX_VAR = "selected_index"


def detect_residual_candidates(episodes: list[NormEpisode]) -> list[ResidualFlag]:
    """Flag argument slots whose values vary across episodes and are elements of
    an earlier list. Pure structural analysis: no model, deterministic.

    B06: the source list is *not* chosen by "first match". Every plausible source
    is kept, and a slot is only given an emittable path when a single source
    explains the value in **every applicable episode group**. Otherwise the flag is
    reported without a template (do not emit a guess): either several sources
    survive (``ambiguous_sources``) or some groups contradict the list entirely
    (``fits < support``). Support counts every independent group that supplies the
    slot — not just the positive matches — so duplicate traces add none and
    contradicting evidence is not silently discarded.
    """
    # slot -> episode_id -> (value_repr, {candidate_roots}, {candidate_paths}, trace_sig)
    slots: dict[tuple[int, str, str], dict[str, tuple]] = {}
    for ep in episodes:
        trace_sig = _trace_signature(ep)
        for step in ep.steps:
            for arg, value in step.arguments.items():
                # Positional slots (`_argN`, P12) are selections too: a tool called
                # positionally carries the same residual decision as a keyword one.
                # Keeping the `_argN` name lets the staticizer rewrite that exact
                # slot; renaming it to a keyword would invent an argument.
                paths = [p for p in find_all_sources(value, step.state_before) if "[" in p]
                key = (step.index, step.logical_tool, arg)
                roots = {_list_root_and_ref(p)[0] for p in paths}
                # Every episode that supplies the slot is an applicable group, even
                # when no earlier list explains its value (a contradiction).
                slots.setdefault(key, {})[ep.episode_id] = (
                    repr(value), roots, set(paths), trace_sig)

    flags: list[ResidualFlag] = []
    for (index, tool, arg), per_ep in sorted(slots.items()):
        distinct = {v[0] for v in per_ep.values()}
        # support counts independent episode groups, not raw rows: a duplicated
        # trace is not extra evidence.
        support = _independent_support(per_ep)
        if len(distinct) < _MIN_DISTINCT or support < _MIN_SUPPORT:
            continue
        # only groups a list actually explains can vote on *which* list; the rest
        # are contradicting evidence counted in `support` but not `fits`.
        fitting = {eid: v for eid, v in per_ep.items() if v[1]}
        fits = _independent_support(fitting)
        if not fits:
            continue
        # a root must explain the value in every *fitting* episode; keep survivors
        candidates = set.intersection(*(v[1] for v in fitting.values()))
        if not candidates:
            continue
        roots = sorted(candidates)
        # A single source must explain the value in *every* applicable group before
        # a template may be emitted. `fits < support` means some groups contradict
        # the list (e.g. a manual override rather than a selection), so the slot is
        # not reliably a selection of that list: no guess.
        root = roots[0] if len(roots) == 1 and fits == support else None
        index_ref: str | None = None
        template = ""
        if root is not None:
            path = _representative_path(fitting, root)
            _, ref = _list_root_and_ref(path)
            index_ref = ref
            var = ref or f"${SYNTH_INDEX_VAR}"
            template = _substitute_index(path, var)
        flags.append(ResidualFlag(
            tool=tool, argument=arg, index=index, list_root=root,
            index_ref=index_ref, distinct_values=len(distinct), support=support,
            fits=fits, path_template=template, episodes=sorted(per_ep),
            ambiguous_sources=roots if len(roots) > 1 else [],
        ))
    return flags


def _independent_support(per_ep: dict[str, tuple]) -> int:
    """Number of independent observations: distinct source recordings.

    Two *copies of the same trace* (identical recorded payload, e.g. resurfaced
    under a new episode id) are one group and add no support — that is what
    `source_digest` identifies. Two genuine recordings that merely chose the same
    value are independent and both count, so value repetition is not collapsed.
    """
    return len({v[3] for v in per_ep.values()})


def _trace_signature(ep: NormEpisode) -> str:
    """The episode's own source digest when present (the recording identity).

    `source_digest` is the last event hash of the capture, so two copies of one
    trace share it while two distinct runs do not. Fall back to a canonical hash
    of the trajectory when a capture did not record a digest.
    """
    if ep.source_digest:
        return ep.source_digest
    import hashlib
    import json

    payload = [[step.index, step.logical_tool, step.arguments] for step in ep.steps]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=repr).encode("utf-8")).hexdigest()


def _representative_path(per_ep: dict[str, tuple], root: str) -> str:
    """A concrete recorded path under `root` that carried the value."""
    for _, roots, paths, _sig in per_ep.values():
        if root in roots:
            under = sorted(p for p in paths if _list_root_and_ref(p)[0] == root)
            if under:
                return under[0]
    return f"{root}[0]"


def _substitute_index(path: str, var: str) -> str:
    """Rewrite the bracketed index in an element path to the given variable:
    `orders[1].id` -> `orders[$selected_index].id`."""
    start = path.index("[")
    end = path.index("]", start)
    return f"{path[:start]}[{var}]{path[end + 1:]}"


def _list_root_and_ref(path: str) -> tuple[str, str | None]:
    """Split `orders[$selected_index].id` -> ("orders", "$selected_index")."""
    start = path.index("[")
    end = path.index("]", start)
    root = path[:start]
    inner = path[start + 1:end]
    return root, inner if inner.startswith("$") else None


__all__ = ["ResidualFlag", "detect_residual_candidates", "SYNTH_INDEX_VAR",
           "INFER_MIN_SUPPORT", "REQUEST_INPUT"]
