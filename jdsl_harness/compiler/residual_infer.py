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


@dataclass
class ResidualFlag:
    """A call slot whose argument variant looks like a list-selection decision."""
    tool: str
    argument: str
    index: int
    list_root: str                       # the earlier list the value is an element of
    index_ref: str | None                # symbolic variable inside `[...]`, e.g. "$selected_index"
    distinct_values: int
    support: int
    path_template: str = ""              # the element path with `$<index_var>` substituted
    episodes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool, "argument": self.argument, "index": self.index,
            "list_root": self.list_root, "index_ref": self.index_ref,
            "path_template": self.path_template,
            "distinct_values": self.distinct_values, "support": self.support,
            "episodes": self.episodes,
        }


# P35: the plain name given to a synthesized selection index when the capture
# never recorded one (host traces carry no model-decision event, D1).
SYNTH_INDEX_VAR = "selected_index"


def detect_residual_candidates(episodes: list[NormEpisode]) -> list[ResidualFlag]:
    """Flag argument slots whose values vary across episodes and are elements of
    an earlier list. Pure structural analysis: no model, deterministic."""
    # slot -> episode_id -> (value_repr, list_root, index_ref, element_path)
    slots: dict[tuple[int, str, str], dict[str, tuple]] = {}
    for ep in episodes:
        for step in ep.steps:
            for arg, value in step.arguments.items():
                if arg.startswith("_arg"):
                    continue
                paths = [p for p in find_all_sources(value, step.state_before) if "[" in p]
                if not paths:
                    continue  # not an element of any earlier list
                path = paths[0]  # find_all_sources prefers generalizing ($) paths
                root, ref = _list_root_and_ref(path)
                key = (step.index, step.logical_tool, arg)
                slots.setdefault(key, {})[ep.episode_id] = (repr(value), root, ref, path)

    flags: list[ResidualFlag] = []
    for (index, tool, arg), per_ep in sorted(slots.items()):
        distinct = {v[0] for v in per_ep.values()}
        if len(distinct) < _MIN_DISTINCT or len(per_ep) < _MIN_SUPPORT:
            continue
        # the earlier list must be the same one across episodes
        roots = {v[1] for v in per_ep.values()}
        if len(roots) != 1:
            continue
        refs = {v[2] for v in per_ep.values() if v[2]}
        index_ref = next(iter(refs)) if len(refs) == 1 else None
        # P35: a path template that always carries an index variable — reuse the
        # captured one (`$selected_index`) or synthesize the standard name for a
        # host trace that never recorded a decision event (D1).
        var = index_ref or f"${SYNTH_INDEX_VAR}"
        template = per_ep[sorted(per_ep)[0]][3]
        path_template = _substitute_index(template, var)
        flags.append(ResidualFlag(
            tool=tool, argument=arg, index=index, list_root=roots.pop(),
            index_ref=index_ref, distinct_values=len(distinct), support=len(per_ep),
            path_template=path_template, episodes=sorted(per_ep),
        ))
    return flags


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


__all__ = ["ResidualFlag", "detect_residual_candidates", "SYNTH_INDEX_VAR", "INFER_MIN_SUPPORT"]
