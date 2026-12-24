"""Deterministic trajectory normalization.

Raw traces carry surface variation; the compiler needs symbolic structure. This
stage turns a canonical `Episode` into a `NormEpisode`: an ordered list of action
steps whose arguments are annotated with exact dataflow lineage and whose
instance-specific values are replaced with symbolic references. No model
is used — every decision here is structural and reproducible.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from jdsl.trace.events import EventKind
from jdsl.trace.replay import Episode
from jdsl_harness.compiler.lineage import find_source


def slug(tool: str) -> str:
    """A blackboard-safe identifier for a logical tool name."""
    return re.sub(r"[^0-9a-zA-Z]+", "_", tool).strip("_")


def synth_store(tool: str, index: int) -> str:
    """The store name assigned to a tool result that had no explicit store. Shared
    by the normalizer, staticizer, and verifier so refs stay consistent."""
    return f"{slug(tool)}_out_{index}"


def synth_node_id(tool: str, index: int) -> str:
    return f"{slug(tool)}_{index}"


@dataclass
class NormStep:
    """One normalized action step (a tool call) with lineage-annotated arguments."""
    index: int
    logical_tool: str
    host_tool: str | None
    arguments: dict[str, Any]
    arg_lineage: dict[str, str | None]      # argname -> ref path in prior state, or None
    result: Any = None
    ok: bool = True
    error: Any = None
    error_reason: str | None = None  # runtime-classified fault, when the host records one
    store: str | None = None
    node_id: str | None = None
    state_before: dict[str, Any] = field(default_factory=dict)  # trusted state at call time

    def symbolic_args(self) -> dict[str, Any]:
        """Arguments with lineaged values replaced by `$ref(path)` markers."""
        out: dict[str, Any] = {}
        for k, v in self.arguments.items():
            path = self.arg_lineage.get(k)
            out[k] = {"ref": path} if path else {"const": v}
        return out


@dataclass
class ModelDecision:
    """A residual semantic decision observed in the trace (react/predict leaf)."""
    index: int
    node_id: str | None
    inputs: list[str]
    outputs: list[str]
    kind: str = "predict"           # predict | react


@dataclass
class NormEpisode:
    episode_id: str
    steps: list[NormStep] = field(default_factory=list)
    decisions: list[ModelDecision] = field(default_factory=list)
    success: bool | None = None
    outcome: dict[str, Any] | None = None
    source_digest: str | None = None    # last event hash: a stable episode fingerprint
    user_request: str | None = None     # the user's ask, when the capture recorded one
    inputs: dict[str, Any] = field(default_factory=dict)  # caller inputs at episode start
    finished: bool = True   # False when the capture has no episode.finished event

    def tool_sequence(self) -> list[str]:
        return [s.logical_tool for s in self.steps]


def normalize_episode(episode: Episode, *, canonical: dict[str, str] | None = None) -> NormEpisode:
    """Normalize one episode. `canonical` maps host tool names to logical ids
    (tool canonicalization); unmapped tools keep their host name."""
    canonical = canonical or {}
    norm = NormEpisode(episode_id=episode.episode_id, finished=False)
    env: dict[str, Any] = {}          # cumulative blackboard before the current step
    index_producers: dict[str, str] = {}  # output index -> exact observed candidate path
    pending: dict[str, NormStep] = {}  # started tool calls awaiting result, by event id
    pending_models: dict[str, dict[str, str]] = {}
    known_indexes: set[str] = set()
    index = 0
    for e in episode.ordered():
        if e.kind == EventKind.EPISODE_STARTED:
            # The caller's inputs are the state a policy is a rule *over*. A tool
            # that ran in one episode and not another differs here, so this is where
            # an admissibility requirement can be supported by evidence.
            norm.inputs = dict(e.payload.get("inputs") or {})
        elif e.kind == EventKind.BLACKBOARD_WRITE:
            key = e.payload["key"]
            env[key] = e.payload.get("value")
        elif e.kind == EventKind.USER_MESSAGE:
            # Host adapters and the JSONL importer record the user's ask as
            # `user.message`. Keeping it matters for residual inference: in a host
            # capture the chosen argument is a literal, and the only evidence of
            # *why* it was chosen is usually this text.
            text = (e.payload.get("text") or "").strip()
            if text:
                norm.user_request = text
        elif e.kind == EventKind.MODEL_REQUESTED:
            # The declaration is captured before this response's writes. Whether
            # it takes effect depends on the corresponding successful response.
            requested = _observe_index_producers(e.payload, env)
            for name in e.payload.get("output_fields") or []:
                index_producers.pop(str(name), None)
            known_indexes.update(requested)
            pending_models[e.event_id] = requested
        elif e.kind == EventKind.MODEL_RESPONDED:
            requested = pending_models.get(e.parent_event_id or "", {})
            if e.payload.get("status") == "success":
                for name, source in requested.items():
                    index_producers[name] = source
        elif e.kind == EventKind.TOOL_CALL_STARTED:
            tool = e.payload.get("tool", {})
            host = tool.get("host_name")
            logical = tool.get("logical_id") or canonical.get(host or "", host or "unknown")
            arguments = dict(e.payload.get("arguments", {}) or {})
            producers = {name: index_producers.get(name) for name in known_indexes} if known_indexes else None
            lineage = {
                key: find_source(
                    value, env, index_producers=producers,
                    allow_containers=isinstance(value, (dict, list)),
                )
                for key, value in arguments.items()
            }
            step = NormStep(index=index, logical_tool=logical, host_tool=host,
                            arguments=arguments, arg_lineage=lineage,
                            store=e.payload.get("store"), node_id=e.payload.get("node_id"),
                            state_before=copy.deepcopy(env))
            norm.steps.append(step)
            pending[e.event_id] = step
            index += 1
        elif e.kind == EventKind.TOOL_CALL_COMPLETED:
            step = pending.get(e.parent_event_id or "") or (norm.steps[-1] if norm.steps else None)
            if step is not None:
                step.result = e.payload.get("result")
                # register the result under its store name so later steps can
                # reference it (the symbolic $var of the ref form); also feed env. When the
                # trace carried no store name (gateway/imported calls), synthesize a
                # stable one the staticizer/verifier reuse.
                name = e.payload.get("store") or step.store or synth_store(step.logical_tool, step.index)
                step.store = name
                env[name] = step.result
        elif e.kind == EventKind.TOOL_CALL_FAILED:
            step = pending.get(e.parent_event_id or "") or (norm.steps[-1] if norm.steps else None)
            if step is not None:
                step.ok = False
                step.error = e.payload.get("error")
                step.error_reason = e.payload.get("error_reason")
        elif e.kind == EventKind.REACT_STARTED:
            norm.decisions.append(ModelDecision(
                index=index, node_id=e.payload.get("node_id"),
                inputs=e.payload.get("inputs", []), outputs=e.payload.get("outputs", []), kind="react"))
        elif e.kind == EventKind.NODE_ENTER and e.payload.get("type") == "predict":
            ins, outs = _parse_predict_label(e.payload.get("label", ""))
            norm.decisions.append(ModelDecision(
                index=index, node_id=e.payload.get("node_id"), inputs=ins, outputs=outs, kind="predict"))
        elif e.kind == EventKind.EPISODE_FINISHED:
            # A capture that stops early (a crash, a dropped stream) must not be
            # read as "the run decided not to act". Absence only means refusal when
            # the episode actually ran to completion.
            norm.finished = True
        elif e.kind in (EventKind.ENVIRONMENT_REWARD, EventKind.ENVIRONMENT_VERDICT):
            norm.outcome = e.payload

    norm.success = episode.succeeded()
    ordered = episode.ordered()
    norm.source_digest = ordered[-1].event_hash if ordered else None
    return norm


def resolve_by_path(path: str, value: Any) -> Any:
    current = value
    tokens = re.findall(r"([^.[\]]+)|\[([^\]]+)\]", path)
    for key, index in tokens:
        if not key:
            if not isinstance(current, list) or not index.isdigit() or not 0 <= int(index) < len(current):
                return None
            current = current[int(index)]
        elif not isinstance(current, dict) or key not in current:
            return None
        else:
            current = current[key]
    return current


def _observe_index_producers(payload: dict[str, Any], env: dict[str, Any]) -> dict[str, str]:
    """Bind outputs only when one declared candidate collection is observed.

    Recognized envelopes are direct lists, ``items`` bodies, and versioned
    ``schema``/``result`` bodies. Other nested dictionaries are never searched
    for a convenient matching list.
    """
    supplied = payload.get("inputs") or {}
    fields = payload.get("input_fields") or list(supplied)
    matches: set[str] = set()
    for name in fields:
        source = str(name).removeprefix("blackboard.")
        if source == "request" or name not in supplied:
            continue
        stored_value = env[source] if source in env else resolve_by_path(source, env)
        if stored_value is None:
            continue
        stored = _candidate_collections(stored_value)
        observed = _candidate_collections(supplied[name])
        supplied_paths = [source + suffix for suffix, candidate in stored
                          if any(candidate == item for _, item in observed)]
        if stored_value == supplied[name] and len(stored) == 1:
            matches.add(stored[0][0] and source + stored[0][0] or source)
        else:
            matches.update(supplied_paths)
    if len(matches) != 1:
        return {}
    source = next(iter(matches))
    return {str(name): source for name in payload.get("output_fields") or []}


def _candidate_collections(value: Any) -> list[tuple[str, Any]]:
    """Return lists, not the envelopes or request-shaped objects containing them."""
    if isinstance(value, list):
        return [("", value)]
    if not isinstance(value, dict):
        return []
    if set(value).issuperset({"schema", "result"}):
        return [(".result" + path, item) for path, item in _candidate_collections(value["result"])]
    if isinstance(value.get("items"), list):
        return [(".items", value["items"])]
    return []


def _parse_predict_label(label: str) -> tuple[list[str], list[str]]:
    """Parse a predict label `predict(a, b -> c)` into (inputs, outputs)."""
    inner = label[label.find("(") + 1:label.rfind(")")] if "(" in label else ""
    if "->" not in inner:
        return [], []
    lhs, rhs = inner.split("->", 1)
    ins = [s.strip() for s in lhs.split(",") if s.strip()]
    outs = [s.strip() for s in rhs.split(",") if s.strip()]
    return ins, outs


def normalize_all(episodes: list[Episode], *, canonical: dict[str, str] | None = None) -> list[NormEpisode]:
    return [normalize_episode(e, canonical=canonical) for e in episodes]


__all__ = ["NormStep", "ModelDecision", "NormEpisode", "normalize_episode", "normalize_all"]
