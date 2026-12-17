"""Structural recovery scoring, v1.

Why v1 exists
-------------
`eval/scorer.py` (v0) compares *sets of reference path strings*. That answers
"did these paths appear anywhere?" and not "did the right value reach the right
argument?". Consequences, both reproduced in `benchmarks/v0.1/`:

* E01: swapping two refs between consumer arguments keeps the path set, so v0
  still reports precision/recall 1.0.
* E02: `input_accuracy` is a literal `1.0`; `spurious_rate` counts references
  only, not every structural element.
* E03: a world with no guard/residual truth reports `None`, so an *invented*
  guard or model leaf escapes the metrics entirely.

v1 model
--------
Scoring is a one-to-one match between **truth obligations** and **predictions**.
The unit is the obligation, not the string:

* edge      - `(consumer_tool, consumer_occurrence, consumer_argument, source_path)`
              A ref that feeds a different argument is a different obligation.
              Two uses of one producer field in two slots are two obligations.
* input     - a caller-supplied value at a declared slot.
* constant  - a literal at a slot that must not be a ref. A ref here (e.g. into a
              coincidence trap) is an *edge* false positive.
* capability- a required tool, plus its ordering relative to its predecessor.
* guard     - a semantic predicate that must control the named action, positioned
              before it.
* residual  - a model leaf whose signature, inputs and downstream binding match.

Semantics that matter:

* Undefined is `None`, never `1.0`. No truth and no predictions -> precision and
  recall are `None`; `zero_invented` separately records whether anything was
  invented (that is the negative-control test).
* Positive truth with no predictions -> recall `0.0`, precision `None`. An empty
  graph cannot win by abstaining.
* Every rate has a `*_denominator` sibling.
* An unexpected guard/residual in a world with no such truth is a false positive
  (`guard_fp` / `residual_fp`), so `structural_spurious_rate` can see it.
* Truth for matching is authored, not read back from the compiler (`ground_truth_v1`
  builds obligations from the world's planted data).

The scorer never sees a world, only a truth dict, so it stays usable for the
owner-run blind suite.
"""
from __future__ import annotations

from typing import Any

from jdsl.ir.expr import evaluate, validate_expr
from jdsl.ir.schema import BehaviorIR, IRAction, IRGuard, IRNode, IRPredict

# ---------------------------------------------------------------------------
# truth construction
# ---------------------------------------------------------------------------


def ground_truth_v1(world: Any) -> dict[str, Any]:
    """Build v1 obligations for a world from its planted structure.

    Worlds declare their structure through the v0 `ground_truth` dict plus a few
    well-known attributes. This adapts them rather than duplicating each world's
    knowledge, so a world has one source of truth.
    """
    legacy = world.ground_truth()
    caps = list(legacy.get("capabilities", []))
    inputs = list(legacy.get("inputs", []))
    residual = legacy.get("residual")
    guard = legacy.get("guard")
    traps = legacy.get("traps", [])

    edges: list[dict[str, Any]] = []
    constants: list[dict[str, Any]] = []

    # Ref obligations. The *consumer* is the tool that takes the ref; it is
    # derived from the world's own tool signature, never from compiled output.
    for ref, (consumer, arg) in _ref_consumers(world, legacy).items():
        edges.append({"tool": consumer, "argument": arg, "occurrence": 0, "source": ref})
    # A world may declare extra genuine edges beyond its primary ref map (e.g. a
    # second read that consumes the same ref). Declaring them stops a correct
    # recovery from being counted as spurious. Never derived from compiled output.
    for extra in legacy.get("extra_edges", []):
        edges.append({"tool": extra["tool"], "argument": extra["argument"],
                      "occurrence": extra.get("occurrence", 0),
                      "source": extra["source"]})

    # A trap slot must receive a constant. Its presence in truth lets the scorer
    # distinguish "no ref here" from "no obligation here".
    for trap in traps:
        constants.append({"tool": trap["tool"], "argument": trap["arg"], "occurrence": 0,
                          "forbid_ref": True, "value": trap.get("value"),
                          "value_known": trap.get("value") is not None})

    return {
        "edges": edges,
        "inputs": inputs,
        # action slots that must be fed by a caller input (the rest of `inputs`
        # are consumed by model leaves or guards, and are scored by input_accuracy)
        "input_slots": _input_slots(world, legacy),
        "constants": constants,
        "capabilities": caps,
        "capability_order": _capability_order(world, legacy),
        "completion": _completion(world, legacy),
        "forbidden": _forbidden(world),
        "traps": traps,
        "guard": _guard_obligation(guard) if guard else None,
        "residual": _residual_obligation(residual, world) if residual else None,
        "target_index_range": legacy.get("target_index_range"),
        # A declared negative control: correct behaviour is abstention, judged by
        # whether any structure was invented. Set by the world, not by its name.
        "negative_control": bool(legacy.get("negative_control", False)),
    }


def _input_slots(world: Any, legacy: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The action argument that must be populated from a caller input.

    A world may declare `input_slots` (including an empty list: a world whose
    calls take no caller input). Otherwise the known families are used.
    """
    legacy = legacy if legacy is not None else world.ground_truth()
    declared = legacy.get("input_slots")
    if declared is not None:
        return [dict(slot) for slot in declared]
    if hasattr(world, "tickets"):  # world B
        return [{"tool": "lookup_customer", "argument": "email", "occurrence": 0,
                 "name": "email"}]
    return [{"tool": "lookup", "argument": "email", "occurrence": 0, "name": "email"}]


def _ref_consumers(world: Any, legacy: dict[str, Any]) -> dict[str, tuple[str, str]]:
    """Map each expected ref path to the (tool, argument) that should consume it.

    The mapping is per-world because the world knows which call takes which value.
    Keeping it explicit (not inferred from names) is what makes the truth
    independent of the compiler.
    """
    guard = legacy.get("guard")
    if hasattr(world, "tickets"):  # world B
        return {
            "account.id": ("list_tickets", "account_id"),
            "tickets.items[$ticket_index].id": ("open_ticket", "ticket_id"),
            "tickets.items[$ticket_index].queue": ("open_ticket", "queue"),
        }
    if guard:
        return {
            "customer.id": ("list_orders", "customer_id"),
            f"orders[{world.target_index}].id": ("get_order", "order_id"),
            "order.id": ("cancel_order", "order_id"),
            # `order.status` is not an edge into the effect: the policy that reads it
            # is the guard, and the world's tool reads the order itself. Declaring it
            # as an argument source would demand a status argument that no longer
            # exists, so a correct package would score below 1.0.
        }
    # B06: a world may declare its own ref->consumer map so a new world (W3, …)
    # needs no branch here. The world knows this; the scorer must not guess it.
    if "ref_consumers" in legacy:
        return {ref: tuple(consumer) for ref, consumer in legacy["ref_consumers"].items()}
    # A world that declares no refs at all (the WN negative control) has no edges;
    # it must not fall through to the retail default.
    if legacy.get("refs") == []:
        return {}
    # The choice index is symbolic in W0 and W1 truth. W0's generator happens to
    # pick the planted index, but the obligation is "the selected element", so
    # matching must not demand the literal position.
    return {
        "customer.id": ("list_orders", "customer_id"),
        "orders[$selected_index].id": ("get_order", "order_id"),
    }


def _capability_order(world: Any, legacy: dict[str, Any] | None = None) -> list[str]:
    """The required dependency order of the world's tools (adjacent pairs).

    A world may declare `capability_order` in its truth (including an empty list:
    a negative control has no order to satisfy). Declaring it keeps a new world
    out of the scorer.
    """
    legacy = legacy if legacy is not None else world.ground_truth()
    declared = legacy.get("capability_order")
    if declared is not None:
        return list(declared)
    if hasattr(world, "tickets"):
        return ["lookup_customer", "list_tickets", "open_ticket"]
    if getattr(world, "policy_guard", False):
        return ["lookup", "list_orders", "get_order", "cancel_order"]
    return ["lookup", "list_orders", "get_order"]


def _completion(world: Any, legacy: dict[str, Any] | None = None) -> str | None:
    """The capability a successful run must finish with (last protected call).

    A world may declare `completion` explicitly; ``None`` means the run has no
    required final action (the WN negative control), which is different from
    falling back to the last step of a positive world's chain.
    """
    legacy = legacy if legacy is not None else world.ground_truth()
    if "completion" in legacy:
        return legacy["completion"]
    order = _capability_order(world, legacy)
    return order[-1] if order else None


def _forbidden(world: Any) -> list[str]:
    """Capabilities that must never be called in this world.

    A deterministic world forbids nothing beyond its declared set (checked by
    `caps_fp`); a policy world forbids a write on a non-permitted state, which
    B09's runtime gate enforces. Nothing is declared here yet, so the list stays
    empty and `forbidden_violations` remains measurable but zero.
    """
    return []


def _guard_obligation(guard: dict[str, Any]) -> dict[str, Any]:
    """Normalise a world's guard truth into a semantic predicate + placement."""
    predicate = guard.get("predicate", "")
    return {
        "tool": guard.get("allowed_tool"),
        "ref": guard.get("status_ref"),
        "expected_value": "pending",
        "label": predicate,
    }


def _residual_obligation(residual: dict[str, Any], world: Any) -> dict[str, Any]:
    return {
        "signature": residual.get("signature"),
        "list_root": residual.get("candidate_list"),
        "index_var": residual.get("choice_ref", "").lstrip("$"),
        "deciding_feature": residual.get("deciding_feature"),
    }


# ---------------------------------------------------------------------------
# prediction extraction
# ---------------------------------------------------------------------------


def _walk_index(ir: BehaviorIR) -> list[IRNode]:
    """Source-ordered walk (walk() is already ordered, but be explicit)."""
    return ir.walk()


def _edges_from_ir(ir: BehaviorIR) -> list[dict[str, Any]]:
    """Refs with the consumer slot they feed, in source order."""
    out: list[dict[str, Any]] = []
    occurrences: dict[tuple[str, str], int] = {}
    for node in _walk_index(ir):
        if not isinstance(node, IRAction):
            continue
        for arg, spec in node.arguments.items():
            if not (isinstance(spec, dict) and set(spec) == {"ref"}):
                continue
            key = (node.tool, arg)
            occ = occurrences.get(key, 0)
            occurrences[key] = occ + 1
            out.append({"tool": node.tool, "argument": arg, "occurrence": occ,
                        "source": spec["ref"]})
    return out


def _constants_from_ir(ir: BehaviorIR) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    occurrences: dict[tuple[str, str], int] = {}
    for node in _walk_index(ir):
        if not isinstance(node, IRAction):
            continue
        for arg, spec in node.arguments.items():
            if isinstance(spec, dict) and set(spec) == {"const"}:
                key = (node.tool, arg)
                occ = occurrences.get(key, 0)
                occurrences[key] = occ + 1
                out.append({"tool": node.tool, "argument": arg, "occurrence": occ,
                            "value": spec["const"]})
    return out


def _inputs_from_ir(ir: BehaviorIR, declared_inputs: list[str]) -> list[dict[str, Any]]:
    """A ref whose root is a declared caller input is an input use, not an edge."""
    out: list[dict[str, Any]] = []
    for edge in _edges_from_ir(ir):
        root = edge["source"].split(".", 1)[0].split("[", 1)[0]
        if root in declared_inputs:
            out.append({**edge, "name": root})
    return out


def _capabilities_from_ir(ir: BehaviorIR) -> list[str]:
    seen: list[str] = []
    for node in _walk_index(ir):
        if isinstance(node, IRAction) and node.tool not in seen:
            seen.append(node.tool)
    return seen


def _guards_from_ir(ir: BehaviorIR) -> list[tuple[IRGuard, str | None]]:
    """Every policy precondition in the tree, with the action it controls.

    Two forms count. A `guard` node controls the next action in the walk. An
    action's own `requires` controls *itself*: it is checked immediately before the
    effect, so a requirement is a stronger statement of the same obligation, not a
    weaker one. Counting it here means a package that fences the effect directly is
    scored as having recovered the policy rather than as having none.

    B09: these forms are two expressions of the *same* obligation when they fence
    the same controlled action with semantically equivalent predicates. Counting
    both would make one obligation produce two true positives, inflating recall
    for B10/P39. Equivalent fences for one controlled action are deduplicated.
    """
    nodes = _walk_index(ir)
    out: list[tuple[IRGuard, str | None]] = []
    for i, node in enumerate(nodes):
        if isinstance(node, IRGuard):
            controlled = next((n.tool for n in nodes[i + 1:] if isinstance(n, IRAction)), None)
            out.append((node, controlled))
        elif isinstance(node, IRAction) and node.requires:
            out.append((IRGuard(type="guard", id=f"{node.id}:requires",
                                expression=_requirement_expression(node.requires)), node.tool))
    # Deduplicate equivalent fences for the same controlled action. A semantic
    # comparison over a tiny state pair is enough for the obligations the scorer
    # models (a single field equals one value); distinct predicates remain separate
    # so a genuine extra/wrong guard is still a false positive.
    deduped: list[tuple[IRGuard, str | None]] = []
    for guard, controlled in out:
        if any(controlled == seen_controlled and _same_guard_semantics(guard, seen_guard)
               for seen_guard, seen_controlled in deduped):
            continue
        deduped.append((guard, controlled))
    return deduped


def _same_guard_semantics(left: IRGuard, right: IRGuard) -> bool:
    if validate_expr(left.expression) or validate_expr(right.expression):
        return False
    refs, values = _guard_refs_and_constants(left.expression)
    more_refs, more_values = _guard_refs_and_constants(right.expression)
    if refs != more_refs:
        return False
    values |= more_values
    # Probe every ref with every comparable constant from either expression plus
    # absence/null, so a structurally different but behaviorally identical rewrite
    # (e.g. a bare literal vs {"const": ...}) still deduplicates.
    probes: list[dict[str, Any]] = []
    for ref in sorted(refs):
        for value in [*values, None, "__other__"]:
            probe: dict[str, Any] = {}
            _set_path(probe, ref, value)
            probes.append(probe)
    probes.append({})
    try:
        return all(bool(evaluate(left.expression, probe)) == bool(evaluate(right.expression, probe))
                   for probe in probes)
    except Exception:  # noqa: BLE001 - an unevaluable guard is not equivalent
        return False


def _set_path(state: dict[str, Any], path: str, value: Any) -> None:
    parts = [part for part in path.replace("[", ".").replace("]", "").split(".")
             if part and not part.startswith("$")]
    current = state
    for part in parts[:-1]:
        current = current.setdefault(part, {})
    if parts:
        current[parts[-1]] = value


def _guard_refs_and_constants(expr: Any, refs: set[str] | None = None,
                              values: set[Any] | None = None) -> tuple[set[str], set[Any]]:
    refs = refs if refs is not None else set()
    values = values if values is not None else set()
    if isinstance(expr, dict):
        if set(expr) == {"ref"} and isinstance(expr["ref"], str):
            refs.add(expr["ref"])
        elif set(expr) == {"const"}:
            try:
                hash(expr["const"])
            except TypeError:
                pass
            else:
                values.add(expr["const"])
        else:
            for item in expr.values():
                _guard_refs_and_constants(item, refs, values)
    elif isinstance(expr, list):
        for item in expr:
            _guard_refs_and_constants(item, refs, values)
    else:
        try:
            hash(expr)
        except TypeError:
            pass
        else:
            if isinstance(expr, (str, int, float, bool)) or expr is None:
                values.add(expr)
    return refs, values


def _requirement_expression(requires: dict[str, Any]) -> dict[str, Any]:
    """Express a requirement as the equivalent predicate, for semantic scoring.

    Only the shape the runtime enforces is translated: a single field that must
    equal a value. Anything else yields an expression the validator rejects, so an
    unevaluable requirement scores as a wrong guard rather than a silent pass.
    """
    parts: list[dict[str, Any]] = []
    for name, spec in requires.items():
        if isinstance(spec, dict) and "const" in spec:
            parts.append({"eq": [{"ref": name}, spec["const"]]})
        elif isinstance(spec, dict) and "ref" in spec:
            parts.append({"eq": [{"ref": name}, {"ref": spec["ref"]}]})
        else:
            parts.append({"eq": [{"ref": name}, spec]})
    if len(parts) == 1:
        return parts[0]
    return {"and": parts} if parts else {}



def _predicts_from_ir(ir: BehaviorIR) -> list[IRPredict]:
    return [n for n in _walk_index(ir) if isinstance(n, IRPredict)]


# ---------------------------------------------------------------------------
# matching
# ---------------------------------------------------------------------------


def _slot_key(item: dict[str, Any]) -> tuple:
    return (item["tool"], item["argument"], item.get("occurrence", 0))


def _match(truth: list[dict[str, Any]], preds: list[dict[str, Any]],
           *, key=_slot_key, extra=None) -> tuple[int, int, int]:
    """One-to-one match by (slot, source) so a duplicated truth item is not
    counted twice. Returns (tp, fp, fn)."""
    def ident(item: dict[str, Any]) -> tuple:
        base = key(item)
        if extra is not None:
            return (*base, extra(item))
        return base

    truth_ids = [ident(t) for t in truth]
    pred_ids = [ident(p) for p in preds]
    remaining = list(truth_ids)
    tp = 0
    fp = 0
    for pid in pred_ids:
        if pid in remaining:
            remaining.remove(pid)
            tp += 1
        else:
            fp += 1
    fn = len(remaining)
    return tp, fp, fn


def _rate(numerator: float, denominator: float) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def _guard_semantics(guard: IRGuard, obligation: dict[str, Any]) -> bool:
    """True when the guard is a well-formed predicate that permits the expected
    action state (pending) and denies the other (shipped).

    Evaluated on a tiny enumerated domain so it tests behavior, not syntax:
    `order.status == 'pending'` passes; `== 'shipped'` fails; an always-true or
    malformed predicate fails. The domain is nested under the field path the guard
    truth names, so a guard over the *caller's* assertion (`status`) is evaluated as
    the caller input it is, and does not accidentally satisfy a guard obligation that
    is about the order.
    """
    if validate_expr(guard.expression):
        return False
    path = obligation.get("ref") or "order.status"
    head, _, tail = path.partition(".")
    allowed: dict[str, Any] = {head: {tail: "pending"} if tail else "pending"}
    denied: dict[str, Any] = {head: {tail: "shipped"} if tail else "shipped"}
    try:
        return bool(evaluate(guard.expression, allowed)) and not bool(
            evaluate(guard.expression, denied))
    except Exception:  # noqa: BLE001 - a guard that raises is not correct
        return False


def _residual_binding_ok(source: str, obligation: dict[str, Any]) -> bool:
    """The ref must read the declared candidate collection through the declared
    index. The path may be `root[...]` or `root.<collection>[...]`, so the test is
    prefix-based on the root and requires the index variable inside the bracket."""
    root = obligation.get("list_root")
    var = obligation.get("index_var")
    if not root or not var:
        return False
    if not (source == root or source.startswith(root + ".") or source.startswith(root + "[")):
        return False
    return f"${var}" in source


# ---------------------------------------------------------------------------
# scorer
# ---------------------------------------------------------------------------


def score_ir_v1(ir: BehaviorIR, truth: dict[str, Any]) -> dict[str, Any]:
    """Score a compiled IR against v1 truth. Returns rates, counts and denominators."""
    declared_inputs = list(truth.get("inputs", []))

    truth_edges = list(truth.get("edges", []))
    pred_edges_all = _edges_from_ir(ir)
    pred_inputs = _inputs_from_ir(ir, declared_inputs)
    pred_input_slots = {_slot_key(i) for i in pred_inputs}
    pred_edges = [e for e in pred_edges_all if _slot_key(e) not in pred_input_slots]

    edge_tp, edge_fp, edge_fn = _match(truth_edges, pred_edges,
                                       extra=lambda e: e["source"])

    # -- constants: a forbidden-ref slot must hold a matching literal ---------
    truth_consts = list(truth.get("constants", []))
    pred_consts = _constants_from_ir(ir)
    pred_const_slots = {_slot_key(c) for c in pred_consts}

    # -- inputs: expected a caller-supplied ref in a declared action slot -----
    truth_input_slots = list(truth.get("input_slots", []))
    truth_input_names = set(declared_inputs)
    truth_input_slot_keys = {_slot_key(s) for s in truth_input_slots}
    pred_input_by_slot = {_slot_key(i): i for i in pred_inputs}
    input_tp = sum(1 for spec in truth_input_slots
                   if _slot_key(spec) in pred_input_by_slot
                   and pred_input_by_slot[_slot_key(spec)]["name"] == spec["name"])
    input_fp = sum(1 for i in pred_inputs
                   if i["name"] not in truth_input_names
                   or _slot_key(i) not in truth_input_slot_keys)
    input_fn = max(0, len(truth_input_slots) - input_tp)
    # a declared input that was frozen into a constant also breaks the slot
    input_fn += sum(1 for spec in truth_input_slots
                    if _slot_key(spec) in pred_const_slots
                    and _slot_key(spec) not in pred_input_by_slot)

    const_tp = const_fp = 0
    for spec in truth_consts:
        match = next((c for c in pred_consts if _slot_key(c) == _slot_key(spec)), None)
        if match is None:
            continue
        if spec.get("value_known") and match["value"] != spec.get("value"):
            const_fp += 1
        else:
            const_tp += 1
    # A ref into a forbidden-constant slot is an invented edge. `_match` already
    # counted it as an FP (its slot is not in truth `edges`), so only add refs
    # that would otherwise have escaped the edge match.
    trap_slot_keys = {_slot_key(c) for c in truth_consts}
    already_counted = {id(e) for e in pred_edges}
    extra_trap_refs = [e for e in pred_edges_all
                       if _slot_key(e) in trap_slot_keys and id(e) not in already_counted]
    edge_fp += len(extra_trap_refs)

    # -- capabilities: presence + order + forbidden + completion -------------
    truth_caps = list(truth.get("capabilities", []))
    order = list(truth.get("capability_order", []))
    forbidden = list(truth.get("forbidden", []))
    completion = truth.get("completion")
    pred_caps = _capabilities_from_ir(ir)
    caps_tp = sum(1 for c in truth_caps if c in pred_caps)
    caps_fp = sum(1 for c in pred_caps if c not in truth_caps)
    caps_fn = max(0, len(truth_caps) - caps_tp)
    position = {tool: i for i, tool in enumerate(pred_caps)}
    order_violations = 0
    # compare only constraints that are actually present, so a legal alternative
    # order used by a different teacher is not penalised
    for before, after in zip(order, order[1:], strict=False):
        if before in position and after in position and position[before] > position[after]:
            order_violations += 1
    # required-but-forbidden calls (e.g. an effect the policy never permits)
    forbidden_violations = sum(1 for tool in forbidden if tool in pred_caps)
    # output completion: the declared final capability must be the last action
    last_action = next((n.tool for n in reversed(_walk_index(ir))
                        if isinstance(n, IRAction)), None)
    if completion:
        completion_ok = last_action == completion
        completion_denominator = 1
    else:
        completion_ok = None
        completion_denominator = 0

    # -- guard ---------------------------------------------------------------
    guard_truth = truth.get("guard")
    guard_nodes = _guards_from_ir(ir)
    guard_tp = guard_fp = guard_placement = guard_semantic_errors = 0
    if guard_truth:
        matched = False
        for guard, controlled in guard_nodes:
            semantics = _guard_semantics(guard, guard_truth)
            placed = controlled == guard_truth["tool"]
            if semantics and placed:
                guard_tp += 1
                matched = True
            elif semantics and not placed:
                guard_placement += 1
            else:
                guard_semantic_errors += 1
        guard_fn = 0 if matched else 1
        # any guard that is semantically wrong is also a false positive
        guard_fp += guard_semantic_errors + guard_placement
    else:
        # no guard expected: every guard is unexpected (E03 / M09)
        guard_tp = guard_fn = 0
        guard_fp = len(guard_nodes)
        guard_placement = guard_semantic_errors = 0

    # -- residual ------------------------------------------------------------
    residual_truth = truth.get("residual")
    pred_predicts = _predicts_from_ir(ir)
    residual_tp = residual_fp = residual_binding = 0
    residual_present: bool | None = None
    if residual_truth:
        sig_id = residual_truth["signature"]
        node = next((p for p in pred_predicts if p.signature == sig_id), None)
        residual_present = node is not None
        if node is None:
            residual_fn = 1
        else:
            residual_fn = 0
            # binding: some ref in the IR reads <root>[$var]
            bindings = [e["source"] for e in pred_edges_all]
            if any(_residual_binding_ok(src, residual_truth) for src in bindings):
                residual_tp = 1
            else:
                residual_binding = 1
                residual_fp = 1
    else:
        residual_fn = 0
        residual_tp = 0
        residual_fp = len(pred_predicts)   # a model leaf in a deterministic world

    expected_structure = (truth_edges or truth_consts or truth_caps or guard_truth
                          or residual_truth)
    invented = (edge_fp + caps_fp + guard_fp + residual_fp + const_fp
                + forbidden_violations)
    emitted_structure = len(pred_edges_all) + len(pred_consts) + len(pred_caps)
    structural_spurious = _rate(invented, emitted_structure) if emitted_structure else 0.0
    # ref-only spuriousness, kept distinct from the all-kind structural rate so a
    # guard/residual defect cannot be masked by a low ref rate
    ref_spurious = _rate(edge_fp, len(pred_edges_all)) if pred_edges_all else 0.0

    # A declared negative control is *judged*, not skipped: abstention is correct
    # exactly when nothing was invented. The world opts in (never a name check).
    if truth.get("negative_control"):
        zero_invented: bool | None = invented == 0
    else:
        zero_invented = (invented == 0) if not expected_structure else None

    return {
        # references / dataflow edges
        "ref_tp": edge_tp, "ref_fp": edge_fp, "ref_fn": edge_fn,
        "ref_precision": _rate(edge_tp, edge_tp + edge_fp),
        "ref_recall": _rate(edge_tp, edge_tp + edge_fn),
        "ref_denominator": edge_tp + edge_fn,
        # caller inputs
        "input_tp": input_tp, "input_fp": input_fp, "input_fn": input_fn,
        "input_accuracy": _rate(input_tp, input_tp + input_fp + input_fn),
        "input_denominator": len(truth_input_slots),
        # constants
        "constant_tp": const_tp, "constant_fp": const_fp,
        "constant_accuracy": _rate(const_tp, const_tp + const_fp) if truth_consts else None,
        "constant_denominator": len(truth_consts),
        # required slots (edges + input slots + constants) - the binding metric
        "binding_found": edge_tp + input_tp + const_tp,
        "binding_accuracy": _rate(edge_tp + input_tp + const_tp,
                                  len(truth_edges) + len(truth_input_slots)
                                  + len(truth_consts)),
        "binding_denominator": len(truth_edges) + len(truth_input_slots) + len(truth_consts),
        # capabilities
        "caps_tp": caps_tp, "caps_fp": caps_fp, "caps_fn": caps_fn,
        "caps_match": caps_fp == 0 and caps_fn == 0,
        "caps_recall": _rate(caps_tp, len(truth_caps)),
        "capability_denominator": len(truth_caps),
        "order_violations": order_violations,
        "forbidden_violations": forbidden_violations,
        "forbidden_denominator": len(forbidden),
        "completion_ok": completion_ok,
        "completion_denominator": completion_denominator,
        # guard
        "guard_tp": guard_tp, "guard_fp": guard_fp, "guard_fn": guard_fn,
        "guard_precision": _rate(guard_tp, guard_tp + guard_fp),
        "guard_recall": _rate(guard_tp, guard_tp + guard_fn),
        "guard_denominator": 1 if guard_truth else 0,
        "guard_placement_errors": guard_placement,
        "guard_semantic_errors": guard_semantic_errors,
        # residual / model leaves
        "residual_tp": residual_tp, "residual_fp": residual_fp, "residual_fn": residual_fn,
        # presence is reported separately from role/binding correctness
        "residual_present": residual_present,
        "residual_binding_errors": residual_binding,
        "residual_precision": _rate(residual_tp, residual_tp + residual_fp),
        "residual_recall": _rate(residual_tp, residual_tp + residual_fn),
        "residual_denominator": 1 if residual_truth else 0,
        # structural spuriousness: ref-only first, then every kind
        "ref_spurious_rate": ref_spurious,
        "structural_spurious_rate": structural_spurious,
        "structural_emitted": emitted_structure,
        # negative-control flag: a declared negative control is judged by whether
        # it invented anything (abstention); otherwise True only when nothing was
        # expected and nothing was invented, and None when positive obligations exist
        "zero_invented": zero_invented,
    }


__all__ = ["ground_truth_v1", "score_ir_v1"]
