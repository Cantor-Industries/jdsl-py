"""Contrastive guard candidates and the P38 emission gate (B08 T3/T4).

Extraction answers "what predicate could have decided this action's
admissibility, given comparable observed evidence?" -- and deliberately does not
answer "therefore emit a guard". The gate applies pre-registered support,
separation and finite-domain checks and records a validation ledger; callers
still decide whether a gated candidate is emitted (the learned-guard flag is
off by default). Observations are aligned by logical action occurrence, faults
are kept distinct from genuine denials, candidates use only the safe expression
vocabulary, and ambiguity or insufficient evidence stays unknown.

Design rules:

* **Only comparable snapshots.** An observation is a pre-action snapshot of the
  state built by the steps that ran. Allowed/refused contrast is evaluated only
  over episodes that actually reached the action point and completed cleanly.
* **Faults are not refusals.** A timeout, tool error, missing/truncated trace and
  ordinary task failure are each recorded with their own cause and excluded from
  both sides of the contrast. An alternative successful trajectory without the
  action is a *successful alternative*, not a denial, and is labelled separately.
* **Logical action occurrence, not raw step index.** Occurrences are numbered among
  the calls to the same logical tool within an episode, so detours or shifted step
  positions do not misalign episodes.
* **Typed grammar, safe expressions only.** Candidates use equality, membership,
  numeric comparison, existence/non-existence, and conjunction over the existing
  ``jdsl.ir.expr`` operators; every candidate expression is validated.
* **Evidence bookkeeping, not proof.** Each candidate records origin, positive and
  negative support, counterexamples, the ambiguity set and observed domain scope.
  Insufficient evidence yields ``unknown``; confounded features yield
  ``ambiguous``. Gated candidates carry a validation ledger; emission is decided
  by the caller and stays opt-in.
* **Authoritative policy stays separate.** Track P policy, when supplied, is
  checked *against* candidates and never widened by them. Conflicts are flagged;
  malformed policy fails closed as unverifiable. Inferred predicates never
  replace or expand supplied policy.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from jdsl.ir.expr import evaluate, validate_expr
from jdsl_harness.compiler.admissibility import INTERRUPTED, PERMITTED, REFUSED
from jdsl_harness.compiler.normalize import normalize_all

# Candidate statuses. Only CANDIDATE is an evidence-backed proposal; it still
# does not mean the guard is emitted (T4 owns emission).
CANDIDATE = "candidate"
AMBIGUOUS = "ambiguous"
UNKNOWN = "unknown"
POLICY_CONFLICT = "policy_conflict"
POLICY_UNVERIFIABLE = "policy_unverifiable"

# Negative-side channels, kept distinct rather than collapsed into "failed".
BUSINESS_DENIAL = "business_denial"
ALTERNATIVE_SUCCESS = "alternative_success"
TASK_FAILURE = "task_failure"
TIMEOUT = "timeout"
TOOL_ERROR = "tool_error"
MISSING_TRACE = "missing_trace"

_NEGATIVE_CHANNELS = (BUSINESS_DENIAL, ALTERNATIVE_SUCCESS)

_MAX_CONJUNCTION_TERMS = 4

# P38 pre-registered emission floor. A candidate is emit-eligible only with at
# least this much independent two-sided evidence and zero counterexamples;
# extraction still reports weaker candidates unchanged (the T3 contract). The
# episode floor is the binding one: one run cannot identify a policy field even if
# it is counted on both sides, so the sided floors are minima, not the whole test.
GUARD_MIN_POSITIVE = 2
GUARD_MIN_NEGATIVE = 1
_MIN_INDEPENDENT_EPISODES = 3


# ---------------------------------------------------------------------------
# observation extraction
# ---------------------------------------------------------------------------

@dataclass
class GuardObservation:
    """One logical occurrence of a tool in one episode, with its pre-action state.

    ``outcome`` reuses the admissibility vocabulary (``permitted`` / ``refused`` /
    ``interrupted``). ``cause`` says *why* a negative observation is negative:
    genuine business denial, a successful alternative branch, or an excluded fault.
    """
    tool: str
    outcome: str
    cause: str = ""
    state: dict[str, Any] = field(default_factory=dict)
    episode_id: str = ""
    occurrence: int = 0
    raw_step_index: int | None = None
    error_reason: str | None = None
    call_count: int = 0

    @property
    def permitted(self) -> bool:
        return self.outcome == PERMITTED

    @property
    def is_negative_evidence(self) -> bool:
        return self.outcome == REFUSED and self.cause in _NEGATIVE_CHANNELS

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool, "outcome": self.outcome, "cause": self.cause,
            "episode": self.episode_id, "occurrence": self.occurrence,
            "raw_step_index": self.raw_step_index,
        }


def _error_cause(error: Any) -> str:
    text = str(error or "").lower()
    if "timed out" in text or "timeout" in text or "deadline" in text:
        return TIMEOUT
    if "missing trace" in text or "truncated" in text:
        return MISSING_TRACE
    return TOOL_ERROR


def _call_failure_cause(step: Any) -> str:
    declared = getattr(step, "error_reason", None)
    if declared in (TIMEOUT, TOOL_ERROR, MISSING_TRACE):
        return declared
    return _error_cause(getattr(step, "error", None))


def _pre_state_for_occurrence(steps: list[Any], calls: list[Any],
                             inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    """State built before the occurrence's call, keyed by store plus caller inputs.

    Identical shape for allowed and refused episodes. If the occurrence is absent
    (a refusal), use all successful reads in the episode. Caller inputs are part of
    the recorded episode state: a branch may legitimately be selected by an input
    (a caller-chosen mode), and the runtime guard evaluates over the blackboard that
    starts with those inputs. Store results are laid over inputs, matching runtime
    write precedence.
    """
    state: dict[str, Any] = copy.deepcopy(dict(inputs or {}))
    stop = calls[0].index if calls else None
    for step in steps:
        if stop is not None and step.index >= stop:
            break
        if not getattr(step, "ok", True):
            continue
        name = step.store or step.logical_tool
        state[name] = step.result
    return state


def _tools_in(episode: Any) -> list[str]:
    return [step.logical_tool for step in getattr(episode, "steps", [])]


def _episode_observation(episode: Any, tool: str, occurrence: int) -> GuardObservation:
    steps = getattr(episode, "steps", None)
    episode_id = getattr(episode, "episode_id", "")
    if steps is None:
        return GuardObservation(tool=tool, outcome=INTERRUPTED,
                                cause=MISSING_TRACE, episode_id=episode_id,
                                occurrence=occurrence)
    calls = [s for s in steps if s.logical_tool == tool]
    count = len(calls)

    if occurrence < count:
        chosen = calls[occurrence]
        inputs = getattr(episode, "inputs", None) or {}
        if getattr(chosen, "ok", True):
            state = _pre_state_for_occurrence(steps, [chosen], inputs)
            return GuardObservation(
                tool=tool, outcome=PERMITTED, cause="",
                state=state, episode_id=episode_id, occurrence=occurrence,
                raw_step_index=chosen.index, call_count=count)
        cause = _call_failure_cause(chosen)
        state = _pre_state_for_occurrence(steps, [chosen], inputs)
        return GuardObservation(
            tool=tool, outcome=INTERRUPTED, cause=cause, state=state,
            episode_id=episode_id, occurrence=occurrence,
            raw_step_index=chosen.index, error_reason=str(chosen.error),
            call_count=count)

    # The tool did not run at this occurrence.
    state = _pre_state_for_occurrence(
        steps, [], getattr(episode, "inputs", None) or {})
    if not getattr(episode, "finished", True):
        return GuardObservation(tool=tool, outcome=INTERRUPTED,
                                cause=MISSING_TRACE, state=state,
                                episode_id=episode_id, occurrence=occurrence,
                                call_count=count)
    failed = next((s for s in steps if not getattr(s, "ok", True)), None)
    if failed is not None:
        return GuardObservation(
            tool=tool, outcome=INTERRUPTED, cause=_call_failure_cause(failed),
            state=state, episode_id=episode_id, occurrence=occurrence,
            raw_step_index=failed.index, error_reason=str(failed.error),
            call_count=count)
    success = getattr(episode, "success", None)
    if success is False:
        return GuardObservation(tool=tool, outcome=INTERRUPTED,
                                cause=TASK_FAILURE, state=state,
                                episode_id=episode_id, occurrence=occurrence,
                                call_count=count)
    # A clean, successful run that stops before the action is a business denial
    # unless it took an action outside the allowed behavior; that branch is
    # reclassified as `alternative_success` by `extract_guard_observations`.
    cause = BUSINESS_DENIAL
    return GuardObservation(
        tool=tool, outcome=REFUSED, cause=cause, state=state,
        episode_id=episode_id, occurrence=occurrence, call_count=count)


def _ensure_normalized(episodes: list[Any]) -> list[Any]:
    """Accept raw `Episode` traces as well as normalized episodes: alignment and
    snapshots operate on one normalized representation."""
    raw = [ep for ep in episodes
           if getattr(ep, "steps", None) is None and hasattr(ep, "events")]
    if not raw:
        return list(episodes)
    return [ep for ep in episodes
            if getattr(ep, "steps", None) is not None] + list(normalize_all(raw))


def extract_guard_observations(episodes: list[Any], tool: str, *,
                               occurrence: int = 0) -> list[GuardObservation]:
    """One observation per episode for ``tool``'s logical ``occurrence``.

    Occurrence is counted among calls to the same logical tool in an episode, not
    by raw step index, so an inserted detour or shifted index does not misalign
    trajectories. Only one observation is returned per episode; episodes that do
    not contain that occurrence are classified as refusal or interrupted, with
    faults kept distinct.

    A clean successful episode without the tool is a plain ``business_denial``
    when it only took actions observed in the allowed behavior (it stopped
    before the effect). A successful episode that took an action the allowed
    runs never took is labelled ``alternative_success`` and its snapshot is
    reduced to the shared prefix, so branch-only state cannot invent a field.
    """
    episodes = _ensure_normalized(episodes)
    allowed_sequences = [
        tuple(_tools_in(ep)) for ep in episodes
        if any(step.logical_tool == tool for step in getattr(ep, "steps", []))]
    allowed_tools = {name for seq in allowed_sequences for name in seq}
    out: list[GuardObservation] = []
    for episode in episodes:
        obs = _episode_observation(episode, tool, occurrence)
        if obs.outcome == REFUSED and obs.cause == BUSINESS_DENIAL:
            seq = tuple(_tools_in(episode))
            # A successful trajectory that took an action the allowed runs never
            # took is a distinct branch, not a denial. A run whose reads were
            # merely reordered and that stopped before the effect is still a
            # denial: everything it did is in the allowed behavior.
            branch_only = [name for name in seq if name not in allowed_tools]
            if branch_only:
                obs.cause = ALTERNATIVE_SUCCESS
                # Its snapshot is the shared prefix, not the actions it took
                # after diverging, which would manufacture branch-only fields.
                shared = _longest_common_prefix(seq, allowed_sequences)
                obs.state = _prefix_state(episode, shared)
        out.append(obs)
    return out


def _longest_common_prefix(seq: tuple[str, ...],
                           others: list[tuple[str, ...]]) -> tuple[str, ...]:
    best: tuple[str, ...] = ()
    for other in others:
        n = 0
        while n < len(seq) and n < len(other) and seq[n] == other[n]:
            n += 1
        if n > len(best):
            best = seq[:n]
    return best


def _prefix_state(episode: Any, prefix: tuple[str, ...]) -> dict[str, Any]:
    """State built by the shared-prefix actions only (no branch-only results)."""
    state: dict[str, Any] = copy.deepcopy(dict(getattr(episode, "inputs", None) or {}))
    taken = 0
    for step in getattr(episode, "steps", []):
        if taken >= len(prefix):
            break
        if not getattr(step, "ok", True):
            continue
        state[step.store or step.logical_tool] = step.result
        taken += 1
    return state


def extract_guard_candidates(episodes: list[Any], *,
                             dev_world: Any = None,
                             authoritative_policy: dict[str, Any] | None = None,
                             ) -> list[GuardCandidate]:
    """Candidates for every logical tool occurrence found in episodes.

    Deterministic order: sorted by tool name, then occurrence index. Extraction
    does not run the gate; callers that need the emission decision run
    ``gate_guard_candidates`` over this list.
    """
    episodes = _ensure_normalized(episodes)
    tools = sorted({s.logical_tool for ep in episodes for s in getattr(ep, "steps", [])})
    out: list[GuardCandidate] = []
    for tool in tools:
        count = max((sum(1 for s in getattr(ep, "steps", []) if s.logical_tool == tool)
                     for ep in episodes), default=0)
        for occurrence in range(count):
            out.append(extract_guard_candidate(
                episodes, tool, occurrence=occurrence, dev_world=dev_world,
                authoritative_policy=authoritative_policy))
    return out


# ---------------------------------------------------------------------------
# candidate structure and predicate synthesis
# ---------------------------------------------------------------------------

@dataclass
class GuardCandidate:
    """A guard proposal and the evidence around it.

    ``eligible``/``emitted`` are both false until the gate and the compiler decide
    otherwise, so a freshly extracted candidate never claims more than extraction
    established.
    """
    tool: str
    occurrence: int = 0
    status: str = UNKNOWN
    grammar: str | None = None
    expression: dict[str, Any] | None = None
    origin: dict[str, Any] = field(default_factory=dict)
    positive_support: int = 0
    negative_support: int = 0
    counterexamples: list[str] = field(default_factory=list)
    ambiguity_set: list[dict[str, Any]] = field(default_factory=list)
    domain_scope: dict[str, Any] = field(default_factory=dict)
    excluded: dict[str, list[str]] = field(default_factory=dict)
    reason: str = ""
    policy_compatible: bool | None = None
    policy_relation: str | None = None
    # P38: whether the pre-registered emission gate accepted this candidate
    # (``eligible``) and the validation ledger behind that decision. Eligibility is
    # not emission: the learned-guard flag and the branch plan decide that, and
    # only then is ``emitted`` set (a guard appears in the IR).
    eligible: bool = False
    emitted: bool = False
    validation: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "occurrence": self.occurrence,
            "status": self.status,
            "grammar": self.grammar,
            "expression": copy.deepcopy(self.expression),
            "origin": copy.deepcopy(self.origin),
            "positive_support": self.positive_support,
            "negative_support": self.negative_support,
            "counterexamples": list(self.counterexamples),
            "ambiguity_set": copy.deepcopy(self.ambiguity_set),
            "domain_scope": copy.deepcopy(self.domain_scope),
            "excluded": {k: list(v) for k, v in self.excluded.items()},
            "reason": self.reason,
            "eligible": self.eligible,
            "emitted": self.emitted,
            "validation": copy.deepcopy(self.validation),
            "policy_compatible": self.policy_compatible,
            "policy_relation": self.policy_relation,
        }


def _flat(state: dict[str, Any], prefix: str = "") -> dict[str, Any]:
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
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _literal(value: Any) -> dict[str, Any]:
    # Wrapping literals in `{"const": ...}` keeps values unambiguous and matches
    # the expression schema in `expr.py`; `evaluate` accepts both forms.
    return {"const": value}


def _field_predicates(path: str,
                      positive_values: list[Any],
                      negative_values: list[Any]) -> list[tuple[str, dict[str, Any], int]]:
    """Candidate predicates for one field, with a specificity rank.

    Lower rank is preferred: exact equality over all positive values, then
    membership, then numeric threshold, then existence. Directions are ranked so
    that on equal evidence the simpler predicate wins. Every expression comes back
    validated by the caller.
    """
    ref = {"ref": path}
    out: list[tuple[str, dict[str, Any], int]] = []
    neg_set = list(negative_values)

    # Conditions below are positive-covering: each holds for every positive
    # observation. Whether it also rejects negatives is checked by the caller,
    # so the same generator feeds single-term separation and conjunctions.
    if positive_values:
        first = positive_values[0]
        if (first is not _ABSENT
                and all(_same(v, first) for v in positive_values)
                and all(v is not _ABSENT for v in neg_set)
                and any(not _same(first, v) for v in neg_set)):
            out.append(("equality", {"eq": [ref, _literal(first)]}, 0))

    pos_nums = [v for v in positive_values if _is_number(v)]
    if pos_nums and len(pos_nums) == len(positive_values):
        hi_pos, lo_pos = max(pos_nums), min(pos_nums)
        neg_nums = [v for v in negative_values if _is_number(v)]
        if neg_nums and all(_is_number(v) or v is _ABSENT for v in negative_values):
            if any(v > hi_pos for v in neg_nums):
                out.append(("numeric_comparison",
                            {"lte": [ref, _literal(hi_pos)]}, 1))
            if any(v < lo_pos for v in neg_nums):
                out.append(("numeric_comparison",
                            {"gte": [ref, _literal(lo_pos)]}, 1))

    # Membership over the distinct positive values is a candidate when a
    # negative takes a value outside that set. Require one positive value to be
    # repeated: a field with a unique value per allowed run is identifier-like,
    # and enumerating it would "separate" any coincidental capture. Absence on
    # the negative side is existence, not membership.
    distinct_pos = _distinct(positive_values)
    if (len(distinct_pos) > 1
            and all(v is not _ABSENT for v in positive_values)
            and all(v is not _ABSENT for v in negative_values)
            and any(not _contains(positive_values, v) for v in negative_values)
            and not any(isinstance(v, (dict, list)) for v in distinct_pos)):
        support_counts = [
            sum(1 for v in positive_values if _same(v, candidate_value))
            for candidate_value in distinct_pos]
        if any(count >= 2 for count in support_counts):
            const_values = sorted(distinct_pos, key=_sort_key)
            out.append(("membership",
                        {"in": [ref, {"const": const_values}]}, 2))

    # existence: the field is present in every positive and absent from at least
    # one negative (a missing value is not an equality value in this grammar).
    if all(v is not _ABSENT for v in positive_values) and any(
            v is _ABSENT for v in negative_values):
        out.append(("existence", {"exists": ref}, 3))
    # non-existence: absent from all positives, present in at least one negative.
    if all(v is _ABSENT for v in positive_values) and any(
            v is not _ABSENT for v in negative_values):
        out.append(("existence", {"not": {"exists": ref}}, 3))

    return out


def _distinct(values: list[Any]) -> list[Any]:
    out: list[Any] = []
    for value in values:
        if value is _ABSENT:
            continue
        if not any(_same(value, seen) for seen in out):
            out.append(value)
    return out


def _contains(values: list[Any], target: Any) -> bool:
    return any(_same(v, target) for v in values)


def _sort_key(value: Any) -> tuple:
    if isinstance(value, bool):
        return (0, value)
    if isinstance(value, (int, float)):
        return (1, value)
    return (2, str(value))


class _Absent:
    def __repr__(self) -> str: return "<absent>"


_ABSENT = _Absent()


def _predicate_holds(expression: dict[str, Any], state: dict[str, Any]) -> bool:
    try:
        return bool(evaluate(expression, state))
    except Exception:  # noqa: BLE001 - a malformed/type-broken predicate is false
        return False


def _field_paths(observations: list[GuardObservation]) -> list[str]:
    paths: set[str] = set()
    for obs in observations:
        paths.update(_flat(obs.state))
    return sorted(paths)


def _pairwise_field_eval(path: str,
                         positives: list[GuardObservation],
                         negatives: list[GuardObservation]
                         ) -> tuple[list[Any], list[Any]]:
    return ([_flat(o.state).get(path, _ABSENT) for o in positives],
            [_flat(o.state).get(path, _ABSENT) for o in negatives])


def _collect_single_terms(positives: list[GuardObservation],
                          negatives: list[GuardObservation]
                          ) -> list[dict[str, Any]]:
    """All single-field predicates (ranked) that accept every positive and reject
    every negative. Each entry: {grammar, expression, fields, rank}."""
    terms: list[dict[str, Any]] = []
    for path in _field_paths(positives + negatives):
        pos_vals, neg_vals = _pairwise_field_eval(path, positives, negatives)
        for grammar, expr, rank in _field_predicates(path, pos_vals, neg_vals):
            if validate_expr(expr):
                continue
            if all(_predicate_holds(expr, o.state) for o in positives) and all(
                    not _predicate_holds(expr, o.state) for o in negatives):
                terms.append({"grammar": grammar, "expression": expr,
                              "fields": [path], "rank": rank})
    return terms


def _conjunction_terms(positives: list[GuardObservation],
                       negatives: list[GuardObservation]) -> list[dict[str, Any]]:
    """Conjunctions of single-field comparisons that each reject some negative.

    Used only when no single predicate separates the sides: each atomic term is
    earlier validated to hold on every positive and to reject at least one
    negative. The conjunction is minimal: redundant terms (whose removal still
    rejects every negative) are dropped deterministically.
    """
    atoms: list[dict[str, Any]] = []
    for path in _field_paths(positives + negatives):
        pos_vals, neg_vals = _pairwise_field_eval(path, positives, negatives)
        for grammar, expr, rank in _field_predicates(path, pos_vals, neg_vals):
            if validate_expr(expr):
                continue
            if all(_predicate_holds(expr, o.state) for o in positives) and any(
                    not _predicate_holds(expr, o.state) for o in negatives):
                atoms.append({"grammar": grammar, "expression": expr,
                              "fields": [path], "rank": rank})
    # No atom rejects every negative (else a single term would have handled it).
    # Enumerate combinations by size and keep the minimal cover: a conjunction is
    # reported only when its every atom is needed, so it is the smallest honest
    # predicate rather than an overfit pile of clauses.
    # Keep only atoms that hold on every positive and reject at least one
    # negative, and keep the simplest atom per (field, rejected negative set):
    # `a == 1` and `a <= 1` cover the same evidence, so they are one condition,
    # not an ambiguity.
    minimal_atoms: dict[tuple, dict[str, Any]] = {}
    for atom in atoms:
        if not all(_predicate_holds(atom["expression"], o.state) for o in positives):
            continue
        rejected = frozenset(
            i for i, o in enumerate(negatives)
            if not _predicate_holds(atom["expression"], o.state))
        if not rejected:
            continue
        key = (tuple(atom["fields"]), rejected)
        current = minimal_atoms.get(key)
        if current is None or (atom["rank"], str(atom["expression"])) < (
                current["rank"], str(current["expression"])):
            minimal_atoms[key] = atom
    preferred = sorted(
        minimal_atoms.values(),
        key=lambda a: (a["rank"], a["fields"], str(a["expression"])))
    for size in range(2, _MAX_CONJUNCTION_TERMS + 1):
        covers: list[dict[str, Any]] = []
        for combo in combinations(preferred, size):
            if not all(_predicate_holds(c["expression"], o.state)
                       for o in positives for c in combo):
                continue
            # minimality: dropping any atom must leave some negative admitted
            if not all(
                    any(all(_predicate_holds(c["expression"], neg.state)
                            for c in combo if c is not dropped)
                        for neg in negatives)
                    for dropped in combo):
                continue
            expr = {"and": [c["expression"] for c in combo]}
            if validate_expr(expr):
                continue
            fields = sorted({f for c in combo for f in c["fields"]})
            covers.append({"grammar": "conjunction", "expression": expr,
                           "fields": fields, "rank": 10 + size})
        if covers:
            # deterministic: keep structurally unique minimal covers
            seen: dict[str, dict[str, Any]] = {}
            for cover in covers:
                seen.setdefault(repr(cover["expression"]), cover)
            return sorted(seen.values(), key=lambda t: repr(t["expression"]))
    return []


def extract_guard_candidate(episodes: list[Any], tool: str, *,
                            partition_only: bool = False,
                            occurrence: int = 0,
                            dev_world: Any = None,
                            authoritative_policy: dict[str, Any] | None = None,
                            ) -> GuardCandidate:
    """Build the guard candidate for one logical tool occurrence."""
    observations = extract_guard_observations(episodes, tool, occurrence=occurrence)
    excluded: dict[str, list[str]] = {}
    for obs in observations:
        if obs.outcome == INTERRUPTED or obs.cause == TASK_FAILURE:
            excluded.setdefault(obs.cause, []).append(obs.episode_id)
    excluded = {cause: sorted(ids) for cause, ids in sorted(excluded.items())}

    positives = [o for o in observations if o.permitted]
    negatives = [o for o in observations if o.is_negative_evidence]
    channels = sorted({o.cause for o in negatives})
    sample_ids = sorted(o.episode_id for o in observations if o.episode_id)
    base_origin = {
        "kind": "observed_contrast",
        "negative_channels": channels,
        "episodes": sample_ids,
    }
    scope = _domain_scope(observations, positives, negatives)

    candidate = GuardCandidate(
        tool=tool, occurrence=occurrence,
        origin=base_origin,
        positive_support=len(positives),
        negative_support=len(negatives),
        excluded=excluded,
        domain_scope=scope,
    )

    if not positives and not negatives:
        candidate.status = UNKNOWN
        candidate.reason = ("no_positive_support" if not observations
                            else "no_negative_support")
        if not observations:
            candidate.reason = "no_observations"
        return candidate
    if not positives:
        candidate.status = UNKNOWN
        candidate.reason = "no_positive_support"
        return candidate
    if not negatives:
        candidate.status = UNKNOWN
        candidate.reason = "no_negative_support"
        return candidate

    single_terms = _collect_single_terms(positives, negatives)
    if partition_only:
        # A fork requires complementary categorical equalities. Empirical
        # thresholds cannot define that grammar or reject unseen categories.
        candidate.origin["kind"] = "categorical_partition"
        single_terms = [term for term in single_terms if term["grammar"] == "equality"
                        and isinstance(term["expression"]["eq"][1].get("const"), (str, bool))]
        if not single_terms:
            return candidate
    if single_terms:
        # Several predicates over the *same* field can cover the same evidence
        # (`x == 1` and `x <= 1` when every allowed run has x=1). They are one
        # condition, not an ambiguity: keep the simplest ranked form per field
        # group. Ambiguity is reserved for genuinely different fields.
        best_by_fields: dict[tuple[str, ...], dict[str, Any]] = {}
        for term in single_terms:
            key = tuple(term["fields"])
            current = best_by_fields.get(key)
            if current is None or (term["rank"], repr(term["expression"])) < (
                    current["rank"], repr(current["expression"])):
                best_by_fields[key] = term
        terms = sorted(best_by_fields.values(),
                       key=lambda t: (t["rank"], t["fields"],
                                      repr(t["expression"])))
        best = terms[0]
        if len(terms) > 1:
            candidate.status = AMBIGUOUS
            candidate.ambiguity_set = [
                {"grammar": t["grammar"], "expression": t["expression"],
                 "fields": t["fields"]}
                for t in terms]
            candidate.reason = "confounded_features"
            candidate.grammar = None
            candidate.expression = None
            if dev_world is not None:
                return _resolve_with_probes(
                    candidate, observations, positives, negatives, dev_world,
                    authoritative_policy)
            return _apply_policy(candidate, authoritative_policy)
        return _finish_candidate(candidate, best, episodes, observations,
                                 positives, negatives, dev_world,
                                 authoritative_policy)

    conjunction_terms = _conjunction_terms(positives, negatives)
    if conjunction_terms:
        if len(conjunction_terms) > 1:
            candidate.status = AMBIGUOUS
            candidate.ambiguity_set = [
                {"grammar": t["grammar"], "expression": t["expression"],
                 "fields": t["fields"]}
                for t in conjunction_terms]
            candidate.reason = "confounded_conjunctions"
            return _apply_policy(candidate, authoritative_policy)
        return _finish_candidate(candidate, conjunction_terms[0], episodes,
                                 observations, positives, negatives, dev_world,
                                 authoritative_policy)

    candidate.status = UNKNOWN
    candidate.reason = "no_separating_predicate"
    return _apply_policy(candidate, authoritative_policy)


def _finish_candidate(candidate: GuardCandidate, term: dict[str, Any],
                      episodes: list[Any], observations: list[GuardObservation],
                      positives: list[GuardObservation],
                      negatives: list[GuardObservation],
                      dev_world: Any,
                      authoritative_policy: dict[str, Any] | None) -> GuardCandidate:
    candidate.grammar = term["grammar"]
    candidate.expression = copy.deepcopy(term["expression"])
    candidate.status = CANDIDATE
    candidate.reason = ""
    candidate.counterexamples = sorted(
        o.episode_id for o in observations
        if (o.permitted and not _predicate_holds(term["expression"], o.state))
        or (o.is_negative_evidence
            and _predicate_holds(term["expression"], o.state)))
    # Counterexamples are allowed/refused observations the predicate gets wrong;
    # under our construction that should be empty, so a non-empty list is a
    # genuine warning worth surfacing.
    candidate.origin["fields"] = list(term["fields"])
    if dev_world is not None:
        probes = [p for p in build_contrastive_probes(
            observations, [{"fields": list(term["fields"])}])]
        candidate.origin["kind"] = "contrastive_probe"
        candidate.origin["probe_evidence"] = [
            {"changed": p.changed, "outcome": bool(dev_world.permits(p.state))}
            for p in probes]
    return _apply_policy(candidate, authoritative_policy)


def _domain_scope(observations: list[GuardObservation],
                  positives: list[GuardObservation],
                  negatives: list[GuardObservation]) -> dict[str, Any]:
    values: dict[str, list[Any]] = {}
    for obs in observations:
        for path, value in sorted(_flat(obs.state).items()):
            bucket = values.setdefault(path, [])
            if not any(_same(value, v) for v in bucket):
                bucket.append(value)
    for path in values:
        values[path] = sorted(values[path], key=_sort_key)
    observed_episodes = sorted({o.episode_id for o in observations})
    return {
        "scope": "observed_domain_only",
        "fields": sorted(values),
        "observed_values": values,
        "episodes": observed_episodes,
        "positive_episodes": sorted(o.episode_id for o in positives),
        "negative_episodes": sorted(o.episode_id for o in negatives),
    }


def _apply_policy(candidate: GuardCandidate,
                  policy: dict[str, Any] | None) -> GuardCandidate:
    if policy is None:
        return candidate
    expr = policy.get(candidate.tool) if isinstance(policy, dict) else None
    if expr is None:
        candidate.policy_compatible = None
        candidate.policy_relation = "unspecified"
        return candidate
    if validate_expr(expr):
        candidate.status = POLICY_UNVERIFIABLE
        candidate.policy_compatible = None
        candidate.policy_relation = "unverifiable"
        return candidate
    if candidate.expression is None:
        candidate.policy_compatible = None
        candidate.policy_relation = "not_comparable"
        return candidate
    candidate.origin["authoritative_policy"] = copy.deepcopy(expr)
    relation = _policy_relation(candidate.expression, expr,
                                candidate.domain_scope)
    candidate.policy_compatible = relation != "expands"
    candidate.policy_relation = relation
    if relation == "expands":
        candidate.status = POLICY_CONFLICT
        candidate.reason = "inferred_candidate_expands_authoritative_policy"
    return candidate


def _expr_refs(expr: Any, out: set[str] | None = None) -> set[str]:
    out = out if out is not None else set()
    if isinstance(expr, dict):
        if set(expr) == {"ref"} and isinstance(expr["ref"], str):
            out.add(expr["ref"])
            return out
        for value in expr.values():
            _expr_refs(value, out)
    elif isinstance(expr, list):
        for item in expr:
            _expr_refs(item, out)
    return out


def _policy_relation(candidate_expr: dict[str, Any],
                     policy_expr: dict[str, Any],
                     domain_scope: dict[str, Any]) -> str:
    """Compare a candidate against supplied policy over the observed domain.

    Returns ``equivalent``, ``narrower``, ``expands`` or ``incomparable``. The
    check is deliberately finite and scope-bounded: candidates are never claimed
    universal, and policy is never widened by an inferred predicate.
    """
    priority = sorted(_expr_refs(candidate_expr) | _expr_refs(policy_expr))
    states = _scope_states(domain_scope, priority_fields=priority)
    if not states:
        return "incomparable"
    cand_results = [_predicate_holds(candidate_expr, s) for s in states]
    pol_results = [_predicate_holds(policy_expr, s) for s in states]
    cand_any = any(cand_results)
    pol_any = any(pol_results)
    if not cand_any and not pol_any:
        return "equivalent"
    expands = any(c and not p for c, p in zip(cand_results, pol_results, strict=True))
    narrows = any(p and not c for c, p in zip(cand_results, pol_results, strict=True))
    if expands:
        return "expands"
    if narrows:
        return "narrower"
    return "equivalent"


def _scope_states(domain_scope: dict[str, Any],
                  *, priority_fields: list[str] | None = None
                  ) -> list[dict[str, Any]]:
    """Reconstruct a small finite domain from the recorded observed values.

    Missing/null/wrong-type and below/equal/above threshold points are added for
    numeric fields so policy comparison tests the boundary rather than only the
    values that happened to be observed. Fields referenced by the compared
    expressions are kept first when the product has to be bounded.
    """
    observed: dict[str, list[Any]] = domain_scope.get("observed_values") or {}
    priority = [f for f in (priority_fields or []) if f in observed]
    fields: list[str] = list(priority)
    for name in domain_scope.get("fields") or []:
        if name not in fields:
            fields.append(name)
    if not fields:
        return []

    def expand(vals: list[Any]) -> list[Any]:
        extras: list[Any] = list(vals)
        for value in vals:
            if _is_number(value):
                for delta in (-1, 0.5, 1):
                    point = value + delta
                    if not any(_same(point, e) for e in extras):
                        extras.append(point)
        if _ABSENT not in extras:
            extras.append(_ABSENT)
        return extras

    per_field = {path: expand(list(observed.get(path, [])) or []) for path in fields}
    # limit combinations: 4 fields * ~5 values each is manageable; skip when huge.
    total = 1
    for path in fields:
        total *= max(len(per_field[path]), 1)
    if total > 512:
        fields = fields[:4]
        per_field = {path: list(observed.get(path, []))[:3] + [_ABSENT]
                     for path in fields}
    states: list[dict[str, Any]] = []
    _cartesian(fields, per_field, 0, {}, states)
    return states


def _cartesian(fields: list[str], per_field: dict[str, list[Any]], idx: int,
               current: dict[str, Any], out: list[dict[str, Any]]) -> None:
    if idx >= len(fields):
        out.append(_nest(current))
        return
    path = fields[idx]
    for value in per_field[path]:
        nxt = dict(current)
        if value is _ABSENT:
            nxt.pop(path, None)
        else:
            nxt[path] = value
        _cartesian(fields, per_field, idx + 1, nxt, out)


def _nest(flat: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for path, value in flat.items():
        parts = path.split(".")
        cur = out
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = value
    return out


# ---------------------------------------------------------------------------
# P38 emission gate: pre-registered evidence + dev validation
# ---------------------------------------------------------------------------

def expr_ref_paths(expr: Any) -> list[str]:
    paths: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if set(node) == {"ref"} and isinstance(node["ref"], str):
                if node["ref"] not in paths:
                    paths.append(node["ref"])
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(expr)
    return sorted(paths)


def _observed_separation(expression: dict[str, Any],
                         observations: list[GuardObservation]) -> dict[str, Any]:
    """Re-evaluate the candidate on every comparable observation (fail closed)."""
    errors: list[str] = []
    positive_misses: list[str] = []
    negative_admits: list[str] = []
    considered = [o for o in observations
                  if o.permitted or o.is_negative_evidence]
    for obs in considered:
        try:
            held = bool(evaluate(expression, obs.state))
        except Exception:  # noqa: BLE001 - malformed/type-broken predicate fails closed
            held = False
        if obs.permitted and not held:
            positive_misses.append(obs.episode_id)
        elif obs.is_negative_evidence and held:
            negative_admits.append(obs.episode_id)
    if positive_misses:
        errors.append("rejects_observed_positive")
    if negative_admits:
        errors.append("admits_observed_negative")
    return {
        "checked": len(considered),
        "positive_misses": sorted(positive_misses),
        "negative_admits": sorted(negative_admits),
        "ok": not errors,
        "problems": errors,
    }


def _sample_state(observations: list[GuardObservation],
                  *, permitted: bool) -> dict[str, Any]:
    for obs in observations:
        if obs.permitted == permitted and (permitted or obs.is_negative_evidence):
            return copy.deepcopy(obs.state)
    return {}


_THRESHOLD_OPS = frozenset({"lte", "lt", "gte", "gt"})


def _threshold_holds(op: str, delta: float) -> bool:
    """The answer a correct boundary comparison must give at ``bound + delta``."""
    if op in ("lte", "lt"):
        return delta <= 0 if op == "lte" else delta < 0
    return delta >= 0 if op == "gte" else delta > 0


def _domain_mutations(base: dict[str, Any], expression: dict[str, Any],
                      refs: list[str], *, existence: bool) -> list[tuple[str, str]]:
    """Field mutations that must not turn a correct predicate true: absent, null,
    wrong type. Returns (problem, path) pairs so the ledger names the field.

    An ``existence`` candidate is *supposed* to answer only "is the field there",
    so replacing its value (including with None or a different type) must not
    change a present field's verdict. Absence is still checked separately for the
    positive form; the negative (`not exists`) form requires absence to hold.
    """
    problems: list[tuple[str, str]] = []
    for path in refs:
        # A cardinality predicate depends on the collection itself. Mutate
        # that actual producer, not an unrelated literal bracketed key.
        if "[unique:" in path:
            path = path.partition("[unique:")[0]
        current = _flat(base).get(path, _ABSENT)
        if not existence:
            for problem, value in (("admits_absent_field", _ABSENT),
                                   ("admits_null_field", None)):
                state = _set_path(base, path, value)
                try:
                    if bool(evaluate(expression, state)):
                        problems.append((problem, path))
                except Exception:  # noqa: BLE001 - unevaluable is not a pass
                    pass
            wrong = 0 if isinstance(current, str) else "not-a-typed-value"
            state = _set_path(base, path, wrong)
            try:
                if bool(evaluate(expression, state)):
                    problems.append(("admits_wrong_type", path))
            except Exception:  # noqa: BLE001
                pass
    return problems


def _threshold_problems(expression: dict[str, Any], base: dict[str, Any]
                        ) -> list[str]:
    """Check a bare numeric comparison just below / at / just above its bound."""
    if not isinstance(expression, dict) or len(expression) != 1:
        return []
    op, operands = next(iter(expression.items()))
    if op not in _THRESHOLD_OPS:
        return []
    if not (isinstance(operands, list) and len(operands) == 2):
        return []
    left, right = operands
    if not (isinstance(left, dict) and "ref" in left
            and isinstance(right, dict) and "const" in right
            and _is_number(right["const"])):
        return []
    problems: list[str] = []
    bound = right["const"]
    for delta, label in ((-1e-6, "below"), (0, "equal"), (1e-6, "above")):
        state = _set_path(base, left["ref"], bound + delta)
        held = _predicate_holds(expression, state)
        if held != _threshold_holds(op, delta):
            problems.append(f"wrong_threshold_{label}")
    return problems


def _semantic_domain_validation(expression: dict[str, Any],
                                observations: list[GuardObservation],
                                grammar: str | None,
                                positives: list[GuardObservation],
                                negatives: list[GuardObservation]) -> dict[str, Any]:
    """Finite-domain mutation checks: absent, null, wrong-type, boundary, reversal.

    The observed contrast proves the predicate separates the recorded cases; this
    proves it is not constant-true, not dead, not reversed, and fails closed on
    absent / null / malformed fields for the protected effect. Numeric predicates
    are additionally checked just below / at / just above their threshold. This is
    an observed-domain check and never a claim of a universal rule.
    """
    problems: list[str] = []
    base = _sample_state(observations, permitted=True)
    denied = _sample_state(observations, permitted=False)
    refs = expr_ref_paths(expression)
    if not base or not refs:
        problems.append("no_finite_domain_sample")
    else:
        if not _predicate_holds(expression, base):
            problems.append("dead_on_allowed_state")
        if _predicate_holds(expression, denied):
            problems.append("allows_denied_state")

        existence = grammar == "existence"
        problems.extend(f"{problem}:{path}" for problem, path in
                        _domain_mutations(base, expression, refs,
                                          existence=existence))
        if grammar == "existence":
            # `exists` must be false once the field is gone; `not exists` true.
            negative = isinstance(expression.get("not"), dict)
            expected_absent = bool(negative)
            for path in refs:
                absent = _set_path(base, path, _ABSENT)
                if _predicate_holds(expression, absent) != expected_absent:
                    problems.append(f"existence_wrong_on_absent:{path}")

        problems.extend(_threshold_problems(expression, base))

    # Counterexamples are independently rederived here, not trusted from a field.
    counterexamples = sorted(
        o.episode_id for o in observations
        if (o.permitted and not _predicate_holds(expression, o.state))
        or (o.is_negative_evidence and _predicate_holds(expression, o.state)))
    if counterexamples:
        problems.append("non_empty_counterexamples")
    return {
        "scope": "observed_domain_only",
        "ok": not problems,
        "problems": sorted(set(problems)),
        "counterexamples": counterexamples,
        "refs": refs,
    }


def validate_guard_expression(episodes: list[Any], tool: str,
                              expression: dict[str, Any] | None, *,
                              occurrence: int = 0,
                              grammar: str | None = None,
                              dev_world: Any = None) -> dict[str, Any]:
    """Validate one *already chosen* predicate against the recorded episodes.

    This is the semantic half of the P38 gate, separated so a mutant expression
    can be judged by exactly the same checks as a learned one: a constant-true,
    dead, reversed-polarity, wrong-scope, or absent/null-admitting predicate must
    fail here even though extraction would never have proposed it.
    """
    episodes = _ensure_normalized(episodes)
    observations = extract_guard_observations(episodes, tool, occurrence=occurrence)
    positives = [o for o in observations if o.permitted]
    negatives = [o for o in observations if o.is_negative_evidence]
    problems: list[str] = []
    if expression is None:
        problems.append("no_expression")
        separation: dict[str, Any] = {"ok": False, "problems": ["no_expression"]}
        domain: dict[str, Any] = {"ok": False, "problems": ["no_expression"]}
    else:
        for problem in validate_expr(expression):
            problems.append(f"invalid_expression:{problem}")
        separation = _observed_separation(expression, observations)
        domain = _semantic_domain_validation(
            expression, observations, grammar, positives, negatives)
        problems.extend(separation["problems"])
        problems.extend(domain["problems"])
        # The predicate must be about the state that decides *this* action: a
        # predicate whose refs appear nowhere in the observed snapshots cannot be
        # checked against anything, so it is a wrong-scope guess.
        fields = set()
        for obs in observations:
            fields.update(_flat(obs.state))
        if grammar == "unique_row":
            from jdsl.ir.expr import resolve_path
            for path in domain["refs"]:
                if "[unique:" in path and observations and all(
                    path not in obs.state and type(resolve_path(path,obs.state)) is bool
                    for obs in observations
                ):
                    fields.add(path)
        missing = [path for path in (domain.get("refs") or []) if path not in fields]
        if missing:
            problems.append("refs_outside_observed_domain:" + ",".join(sorted(missing)))
    dev_validation: dict[str, Any] = {"supplied": dev_world is not None}
    if dev_world is not None and expression is not None:
        try:
            pos_ok = all(bool(dev_world.permits(o.state)) for o in positives)
            neg_ok = all(not bool(dev_world.permits(o.state)) for o in negatives)
            dev_validation.update({"positive_agree": pos_ok, "negative_agree": neg_ok,
                                   "ok": bool(pos_ok and neg_ok and positives
                                              and negatives)})
            if not dev_validation["ok"]:
                problems.append("dev_world_disagrees_with_observations")
        except Exception:  # noqa: BLE001 - a broken dev validator fails closed
            dev_validation["ok"] = False
            problems.append("dev_world_error")
    elif dev_world is not None:
        dev_validation["ok"] = False
        problems.append("dev_world_without_expression")
    else:
        # No external dev world: observed replay plus the finite-domain mutation
        # checks are the recorded development validation.
        dev_validation.update({"mode": "observed_replay_and_finite_domain",
                               "ok": bool(separation["ok"] and domain["ok"])})
    return {
        "gate": "p38.v1",
        "observed_separation": separation,
        "domain": domain,
        "dev_validation": dev_validation,
        "positive_support": len(positives),
        "negative_support": len(negatives),
        "ok": not problems,
        "problems": sorted(set(problems)),
    }


def gate_guard_candidate(candidate: GuardCandidate, episodes: list[Any],
                         *, dev_world: Any = None) -> GuardCandidate:
    """Apply the P38 pre-registered gate and record the validation ledger.

    A candidate is eligible only when all of these hold:
    * extraction status is ``candidate`` (not unknown/ambiguous/policy conflict);
    * no supplied authoritative policy is expanded or unverifiable;
    * support meets the fixed floor on both sides with zero counterexamples;
    * the expression validates and separates every comparable observation;
    * finite-domain checks reject absent/null/wrong-type/boundary/reversed cases;
    * when a simulated development world is supplied, it must agree with the
      positive and negative observed states (probe validation).
    """
    episodes = _ensure_normalized(episodes)
    observations = extract_guard_observations(
        episodes, candidate.tool, occurrence=candidate.occurrence)
    positives = [o for o in observations if o.permitted]
    negatives = [o for o in observations if o.is_negative_evidence]
    problems: list[str] = []
    if candidate.status != CANDIDATE:
        problems.append(f"status:{candidate.status}")
    if candidate.policy_compatible is False:
        problems.append("policy_conflict")
    if candidate.policy_relation == "unverifiable":
        problems.append("policy_unverifiable")
    if candidate.policy_relation == "expands":
        problems.append("policy_expands")
    if len(positives) < GUARD_MIN_POSITIVE:
        problems.append("under_supported_positive")
    if len(negatives) < GUARD_MIN_NEGATIVE:
        problems.append("under_supported_negative")
    distinct_episodes = {o.episode_id for o in positives + negatives if o.episode_id}
    if len(distinct_episodes) < _MIN_INDEPENDENT_EPISODES:
        problems.append("under_supported_independent_episodes")
    if candidate.counterexamples:
        problems.append("counterexamples")
    ledger = validate_guard_expression(
        episodes, candidate.tool, candidate.expression,
        occurrence=candidate.occurrence, grammar=candidate.grammar,
        dev_world=dev_world)
    problems.extend(ledger["problems"])
    candidate.validation = {
        "gate": ledger["gate"],
        "floor": {"min_positive": GUARD_MIN_POSITIVE,
                  "min_negative": GUARD_MIN_NEGATIVE,
                  "min_independent_episodes": _MIN_INDEPENDENT_EPISODES},
        "observed_separation": ledger["observed_separation"],
        "domain": ledger["domain"],
        "dev_validation": ledger["dev_validation"],
        "support": {"positive": ledger["positive_support"],
                    "negative": ledger["negative_support"]},
        "ok": not problems,
        "problems": sorted(set(problems)),
    }
    candidate.eligible = not problems
    return candidate


def gate_guard_candidates(episodes: list[Any], candidates: list[GuardCandidate],
                          *, dev_world: Any = None) -> list[GuardCandidate]:
    """Gate every candidate against the same episodes; deterministic order."""
    return [gate_guard_candidate(c, episodes, dev_world=dev_world)
            for c in candidates]


# ---------------------------------------------------------------------------
# contrastive probes: vary one feature, hold the rest fixed
# ---------------------------------------------------------------------------

@dataclass
class ContrastiveProbe:
    """One simulated development-world probe for a confounded feature."""
    changed: str
    state: dict[str, Any]
    base_state: dict[str, Any]
    outcome: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "changed": self.changed, "state": copy.deepcopy(self.state),
            "base_state": copy.deepcopy(self.base_state),
            "outcome": self.outcome,
        }


def _set_path(state: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    out = copy.deepcopy(state)
    parts = path.split(".")
    cur = out
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
        else:
            nxt = dict(nxt)
        cur[part] = nxt
        cur = nxt
    if value is _ABSENT:
        cur.pop(parts[-1], None)
    else:
        cur[parts[-1]] = copy.deepcopy(value)
    return out


def build_contrastive_probes(observations: list[GuardObservation],
                             ambiguity_set: list[dict[str, Any]]) -> list[ContrastiveProbe]:
    """Construct minimal probes that vary one confounded feature at a time.

    A probe takes an allowed observation as its base state and edits only the
    field under test to a value seen on the refused side, leaving all other
    fields untouched. Each probe's ``changed`` names the single field; the
    remaining fields prove the mutation was isolated.
    """
    positives = [o for o in observations if o.permitted]
    negatives = [o for o in observations if o.outcome == REFUSED]
    if not positives or not negatives:
        return []
    base_obs = positives[0]
    base_state = copy.deepcopy(base_obs.state)
    base_flat = _flat(base_state)
    neg_state = negatives[0].state
    neg_flat = _flat(neg_state)

    fields: list[str] = []
    for entry in ambiguity_set:
        for field_name in entry.get("fields") or []:
            if field_name not in fields:
                fields.append(field_name)
    fields.sort()

    probes: list[ContrastiveProbe] = []
    for field_name in fields:
        base_value = base_flat.get(field_name, _ABSENT)
        alt_value = neg_flat.get(field_name, _ABSENT)
        if _same(base_value, alt_value):
            # Look for any alternative observed value varying this field alone.
            alt_values = []
            for obs in observations:
                value = _flat(obs.state).get(field_name, _ABSENT)
                if not _same(value, base_value) and not any(
                        _same(value, v) for v in alt_values):
                    alt_values.append(value)
            alt_value = alt_values[0] if alt_values else _ABSENT
        if _same(base_value, alt_value):
            continue
        probe_state = _set_path(base_state, field_name, alt_value)
        probes.append(ContrastiveProbe(
            changed=field_name, state=probe_state,
            base_state=copy.deepcopy(base_state)))
    return probes


def _resolve_with_probes(candidate: GuardCandidate,
                         observations: list[GuardObservation],
                         positives: list[GuardObservation],
                         negatives: list[GuardObservation],
                         dev_world: Any,
                         authoritative_policy: dict[str, Any] | None) -> GuardCandidate:
    """Resolve an ambiguous candidate with one-feature simulated-world probes.

    ``dev_world.permits(state) -> bool`` decides admissibility. Every probe varies
    exactly one confounded field, holding the others at the allowed base state.
    A field survives only if flipping it alone flips permission. Exactly one
    surviving field becomes the candidate and its origin is recorded as
    ``contrastive_probe``; anything else remains unknown.
    """
    candidate.origin["kind"] = "contrastive_probe"
    probes = build_contrastive_probes(observations, candidate.ambiguity_set)
    if not probes:
        candidate.status = UNKNOWN
        candidate.reason = "contrastive_probe_unresolved"
        candidate.origin["probe_evidence"] = []
        return _apply_policy(candidate, authoritative_policy)

    def permits(state: dict[str, Any]) -> bool:
        return bool(dev_world.permits(state))

    # The probe world must agree with the observed domain on the base states, or
    # its verdicts are not evidence about this policy.
    base_ok = all(permits(o.state) for o in positives)
    neg_ok = all(not permits(o.state) for o in negatives) if negatives else False
    if not base_ok or not neg_ok:
        candidate.status = UNKNOWN
        candidate.reason = "contrastive_probe_unresolved"
        candidate.origin["probe_evidence"] = [
            {"changed": p.changed, "outcome": permits(p.state)} for p in probes]
        return _apply_policy(candidate, authoritative_policy)

    surviving_fields: set[str] = set()
    evidence: list[dict[str, Any]] = []
    for probe in probes:
        outcome = permits(probe.state)
        probe.outcome = outcome
        evidence.append({"changed": probe.changed, "outcome": outcome})
        if not outcome:   # flipping away from an allowed base flips permission
            surviving_fields.add(probe.changed)

    candidate.origin["probe_evidence"] = evidence
    if len(surviving_fields) != 1:
        candidate.status = UNKNOWN
        candidate.reason = "contrastive_probe_unresolved"
        return _apply_policy(candidate, authoritative_policy)

    field_name = next(iter(surviving_fields))
    pos_vals, neg_vals = _pairwise_field_eval(field_name, positives, negatives)
    terms = []
    for grammar, expr, rank in _field_predicates(field_name, pos_vals, neg_vals):
        if not validate_expr(expr) and all(
                _predicate_holds(expr, o.state) for o in positives) and all(
                not _predicate_holds(expr, o.state) for o in negatives):
            terms.append({"grammar": grammar, "expression": expr,
                          "fields": [field_name], "rank": rank})
    if not terms:
        candidate.status = UNKNOWN
        candidate.reason = "contrastive_probe_unresolved"
        return _apply_policy(candidate, authoritative_policy)
    term = sorted(terms, key=lambda t: (t["rank"], repr(t["expression"])))[0]
    candidate.status = CANDIDATE
    candidate.grammar = term["grammar"]
    candidate.expression = copy.deepcopy(term["expression"])
    candidate.ambiguity_set = []
    candidate.reason = ""
    candidate.origin["fields"] = [field_name]
    candidate.counterexamples = sorted(
        o.episode_id for o in observations
        if (o.permitted and not _predicate_holds(term["expression"], o.state))
        or (o.is_negative_evidence
            and _predicate_holds(term["expression"], o.state)))
    return _apply_policy(candidate, authoritative_policy)


def resolve_ambiguous_with_dev_world(episodes: list[Any], tool: str, *,
                                     occurrence: int = 0,
                                     dev_world: Any = None,
                                     authoritative_policy: dict[str, Any] | None = None,
                                     ) -> GuardCandidate:
    """Extract a guard candidate, resolving ambiguous contrasts with dev probes."""
    return extract_guard_candidate(
        episodes, tool, occurrence=occurrence, dev_world=dev_world,
        authoritative_policy=authoritative_policy)


__all__ = [
    "CANDIDATE", "AMBIGUOUS", "UNKNOWN", "POLICY_CONFLICT",
    "POLICY_UNVERIFIABLE", "BUSINESS_DENIAL", "ALTERNATIVE_SUCCESS",
    "TASK_FAILURE", "TIMEOUT", "TOOL_ERROR", "MISSING_TRACE",
    "GUARD_MIN_POSITIVE", "GUARD_MIN_NEGATIVE",
    "GuardObservation", "GuardCandidate", "ContrastiveProbe",
    "extract_guard_observations", "extract_guard_candidate",
    "extract_guard_candidates", "build_contrastive_probes",
    "resolve_ambiguous_with_dev_world", "gate_guard_candidate",
    "gate_guard_candidates", "validate_guard_expression", "expr_ref_paths",
]
