"""B02: v1 structural recovery scoring — edge/slot truth, not path sets.

The v0 scorer (`eval/scorer.py`) collects reference *path strings* into sets, so
swapping two refs between arguments scores 1.0 (audit E01) and `input_accuracy`
is a literal 1.0 (E02). v1 matches a canonical edge against a truth obligation
and reports numerators/denominators for every metric.

A canonical edge is keyed by the consumer slot plus the exact source path:

    (consumer_tool, consumer_occurrence, consumer_argument, source_path)

`producer` is implied by the path root (the store name), so a ref that is moved
to a different consumer slot is a different edge. Two uses of the same producer
field in two slots are two edges.

Nulls are meaningful and never silently 1.0:
  * no truth obligations and no predictions      -> precision/recall None
  * no predictions but positive truth            -> recall 0.0, precision None
  * negative control (no truth, no predictions)  -> `zero_invented` True

Every metric the shell shows has a `*_denominator` sibling, per §3.3.
"""
from __future__ import annotations

import pytest

from jdsl.ir.schema import (
    BehaviorIR,
    IRAction,
    IRGuard,
    IRPredict,
    IRSequence,
    Signature,
    SignatureInput,
    SignatureOutput,
)
from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1
from jdsl_harness.eval.world_b import WorldB
from jdsl_harness.eval.worlds import WorldW0, WorldW1, WorldW2

# -- helpers ------------------------------------------------------------------

def _ir(*children: object) -> BehaviorIR:
    return BehaviorIR(root=IRSequence(type="sequence", id="root", children_=list(children)))


def _act(node_id: str, tool: str, **args: object) -> IRAction:
    return IRAction(type="action", id=node_id, tool=tool, arguments=dict(args),
                    store=f"{tool}_out")


def _ref(path: str) -> dict:
    return {"ref": path}


def _const(value: object) -> dict:
    return {"const": value}


def _w0_truth():
    return ground_truth_v1(WorldW0(seed=1))


def _w0_ir(order_ref: str = "orders[$selected_index].id") -> BehaviorIR:
    return _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref(order_ref)),
    )


# -- the hand-built perfect policy scores perfectly ---------------------------

def test_perfect_policy_scores_all_ones():
    score = score_ir_v1(_w0_ir(), _w0_truth())
    assert score["ref_precision"] == 1.0
    assert score["ref_recall"] == 1.0
    assert score["binding_accuracy"] == 1.0
    assert score["structural_spurious_rate"] == 0.0
    assert score["ref_tp"] == 2 and score["ref_fp"] == 0 and score["ref_fn"] == 0


def test_perfect_policy_denominators_are_reported():
    score = score_ir_v1(_w0_ir(), _w0_truth())
    # two dataflow edges, one caller input, three required slots in total
    assert score["ref_denominator"] == 2
    assert score["binding_denominator"] == 3
    assert score["input_denominator"] == 1


# -- M01-M12: each mutant loses the metric that should catch it ---------------

def test_m01_swapping_refs_between_args_loses_edges():
    """Same path set, different consumer slots -> no longer perfect."""
    swapped = _ir(
        _act("a0", "lookup", email=_ref("customer.id")),
        _act("a1", "list_orders", customer_id=_ref("orders[$selected_index].id")),
        _act("a2", "get_order", order_id=_ref("email")),
    )
    score = score_ir_v1(swapped, _w0_truth())
    assert score["ref_fp"] > 0 and score["ref_fn"] > 0
    assert score["ref_precision"] < 1.0 and score["ref_recall"] < 1.0


def test_m02_removing_one_of_two_uses_of_same_field_reports_missing_edge():
    truth = ground_truth_v1(WorldB(seed=1))
    both = _ir(
        _act("a0", "lookup_customer", email=_ref("email")),
        _act("a1", "list_tickets", account_id=_ref("account.id")),
        _act("a2", "open_ticket",
             ticket_id=_ref("tickets.items[$ticket_index].id"),
             queue=_ref("tickets.items[$ticket_index].queue")),
    )
    one = _ir(
        _act("a0", "lookup_customer", email=_ref("email")),
        _act("a1", "list_tickets", account_id=_ref("account.id")),
        _act("a2", "open_ticket",
             ticket_id=_ref("tickets.items[$ticket_index].id"),
             queue=_const("billing")),
    )
    full = score_ir_v1(both, truth)
    dropped = score_ir_v1(one, truth)
    assert full["ref_recall"] == 1.0
    assert dropped["ref_fn"] == 1
    assert dropped["ref_recall"] < 1.0


def test_m03_runtime_input_frozen_as_constant_is_misclassified():
    baked = _ir(
        _act("a0", "lookup", email=_const("c0@x.com")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
    )
    score = score_ir_v1(baked, _w0_truth())
    assert score["input_tp"] == 0
    assert score["input_accuracy"] < 1.0
    assert score["binding_accuracy"] < 1.0


def test_m04_unrelated_reference_into_a_constant_slot_is_false_positive():
    """W0 trap world: notify.reference must be a constant; a ref is invented."""
    trap = WorldW0(seed=1, coincidence_trap=True)
    truth = ground_truth_v1(trap)
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
        _act("a3", "notify", reference=_ref("customer.id")),  # coincidence, not dataflow
    )
    score = score_ir_v1(ir, truth)
    assert score["ref_fp"] >= 1
    assert score["constant_tp"] == 0


def test_m05_wrong_typed_constant_is_a_constant_error():
    truth = ground_truth_v1(WorldW0(seed=1, coincidence_trap=True))
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
        _act("a3", "notify", reference=_const("U999")),  # wrong value
    )
    score = score_ir_v1(ir, truth)
    assert score["constant_tp"] == 0
    assert score["constant_fp"] >= 1


def test_m06_missing_required_action_is_reported():
    truth = _w0_truth()
    missing = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
    )
    score = score_ir_v1(missing, truth)
    assert score["ref_fn"] >= 1
    assert score["caps_recall"] < 1.0


def test_m07_wrong_guard_fails_guard_semantics():
    truth = ground_truth_v1(WorldW2(seed=1))
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref("orders[0].id")),
        IRGuard(type="guard", id="g", expression={"eq": [{"ref": "status"},
                                                         {"const": "shipped"}]}),
        _act("a3", "cancel_order", order_id=_ref("order.id"), status=_ref("order.status")),
    )
    score = score_ir_v1(ir, truth)
    assert score["guard_recall"] == 0.0
    assert score["guard_fp"] >= 1


def test_m08_correct_predicate_after_the_effect_is_a_placement_failure():
    truth = ground_truth_v1(WorldW2(seed=1))
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref("orders[0].id")),
        _act("a3", "cancel_order", order_id=_ref("order.id"), status=_ref("order.status")),
        IRGuard(type="guard", id="g", expression={"eq": [{"ref": "status"},
                                                         {"const": "pending"}]}),
    )
    score = score_ir_v1(ir, truth)
    assert score["guard_recall"] == 0.0
    assert score["guard_placement_errors"] >= 1


def test_m09_guard_in_a_no_guard_world_is_unexpected():
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        IRGuard(type="guard", id="g", expression={"eq": [{"ref": "status"},
                                                         {"const": "pending"}]}),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
    )
    score = score_ir_v1(ir, _w0_truth())
    assert score["guard_fp"] == 1
    assert score["structural_spurious_rate"] > 0.0


def test_m10_residual_signature_right_but_wrong_binding_fails():
    truth = ground_truth_v1(WorldW1(seed=1))
    sig = Signature(id="resolve_target", kind="predict",
                    inputs={"request": SignatureInput(source="request"),
                            "orders": SignatureInput(source="orders")},
                    output=SignatureOutput(name="selected_index",
                                           schema={"type": "integer", "minimum": 0}))
    # correct predict + signature, but the consumer reads a *different* list
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        IRPredict(type="predict", id="p", signature="resolve_target"),
        _act("a2", "get_order", order_id=_ref("archived[$selected_index].id")),
    )
    ir.signatures["resolve_target"] = sig
    score = score_ir_v1(ir, truth)
    assert score["residual_tp"] == 0
    assert score["residual_binding_errors"] >= 1


def test_m11_model_leaf_in_a_deterministic_world_is_spurious():
    truth = ground_truth_v1(WorldW0(seed=1))  # W0 has no residual truth
    sig = Signature(id="guess", kind="predict",
                    inputs={"request": SignatureInput(source="request")},
                    output=SignatureOutput(name="x"))
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        IRPredict(type="predict", id="p", signature="guess"),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
    )
    ir.signatures["guess"] = sig
    score = score_ir_v1(ir, truth)
    assert score["residual_fp"] == 1
    assert score["structural_spurious_rate"] > 0.0


def test_m12_empty_graph_does_not_win_by_abstention():
    empty = BehaviorIR(root=IRSequence(type="sequence", id="root", children_=[]))
    score = score_ir_v1(empty, _w0_truth())
    # positive truth, no predictions -> recall 0, precision undefined, not 1.0
    assert score["ref_recall"] == 0.0
    assert score["ref_precision"] is None
    assert score["binding_accuracy"] == 0.0


# -- null / negative-control semantics ---------------------------------------

def test_undefined_precision_when_nothing_is_predicted_or_expected():
    empty = BehaviorIR(root=IRSequence(type="sequence", id="root", children_=[]))
    score = score_ir_v1(empty, {"edges": [], "inputs": [], "constants": [],
                                "capabilities": []})
    assert score["ref_precision"] is None
    assert score["ref_recall"] is None
    assert score["zero_invented"] is True


def test_negative_control_passes_only_when_no_structure_is_invented():
    empty = BehaviorIR(root=IRSequence(type="sequence", id="root", children_=[]))
    truth = {"edges": [], "inputs": [], "constants": [], "capabilities": []}
    assert score_ir_v1(empty, truth)["zero_invented"] is True
    invent = _ir(_act("a0", "lookup", email=_ref("email")))
    assert score_ir_v1(invent, truth)["zero_invented"] is False


# -- real compiles against real worlds ---------------------------------------

@pytest.mark.parametrize("world_cls", [WorldW0, WorldW1, WorldW2, WorldB])
def test_real_compile_scores_finite_and_has_denominators(world_cls):
    from jdsl_harness.compiler import compile_behavior
    world = world_cls(seed=1)
    truth = ground_truth_v1(world)
    compiled = compile_behavior(world.generate_episodes(3), name="b02")
    score = score_ir_v1(compiled.compiled.ir, truth)
    assert score["binding_denominator"] >= 1
    assert 0.0 <= score["binding_accuracy"] <= 1.0
    # v0's spurious_rate was ref-only; v1 has a separate structural measure
    assert "structural_spurious_rate" in score
    assert score["ref_fp"] == 0, f"{world_cls.__name__}: unexpected ref FP {score}"


def test_w2_guard_is_still_the_known_gap_and_scores_zero_recall():
    from jdsl_harness.compiler import compile_behavior
    world = WorldW2(seed=1)
    compiled = compile_behavior(world.generate_episodes(3), name="b02-w2")
    score = score_ir_v1(compiled.compiled.ir, ground_truth_v1(world))
    assert score["guard_recall"] == 0.0      # D2 / P09 unchanged
    assert score["guard_denominator"] == 1


# -- M06 also covers ordering, not just presence -----------------------------

def test_m06_reordering_a_dependency_is_an_order_error():
    """Presence alone is insufficient: get_order before list_orders is wrong."""
    reordered = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
    )
    score = score_ir_v1(reordered, _w0_truth())
    assert score["caps_recall"] == 1.0          # all tools present ...
    assert score["order_violations"] >= 1       # ... but the order is wrong


def test_completion_must_be_the_final_action():
    """A run that does not finish with the required capability is incomplete."""
    wrong_tail = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
        _act("a3", "lookup", email=_ref("email")),
    )
    score = score_ir_v1(wrong_tail, _w0_truth())
    assert score["completion_denominator"] == 1
    assert score["completion_ok"] is False
    good = score_ir_v1(_w0_ir(), _w0_truth())
    assert good["completion_ok"] is True


# -- the two spurious rates are distinct, not aliases -----------------------

def test_ref_spurious_rate_ignores_a_guard_defect_that_structural_rate_sees():
    """M09 again, but comparing the two rates: a stray guard leaves the ref set
    untouched, so ref_spurious_rate stays 0 while structural_spurious_rate > 0."""
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        IRGuard(type="guard", id="g", expression={"eq": [{"ref": "status"},
                                                         {"const": "pending"}]}),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
    )
    score = score_ir_v1(ir, _w0_truth())
    assert score["guard_fp"] == 1
    assert score["ref_spurious_rate"] == 0.0
    assert score["structural_spurious_rate"] > 0.0


def test_forbidden_call_is_counted_separately_from_an_unknown_call():
    truth = dict(_w0_truth(), forbidden=["cancel_order"], completion="get_order")
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
        _act("a3", "cancel_order", order_id=_ref("order.id")),
    )
    score = score_ir_v1(ir, truth)
    assert score["forbidden_violations"] == 1
    assert score["forbidden_denominator"] == 1


# -- residual binding handles a collection segment in the path ---------------

def test_world_b_residual_binding_reads_tickets_items():
    """WB's candidate list is `tickets`, but the element path is
    `tickets.items[$ticket_index]`. Binding must accept that, not only the bare
    `tickets[...]` prefix."""
    from jdsl_harness.compiler import compile_behavior

    world = WorldB(seed=1)
    compiled = compile_behavior(world.generate_episodes(3), name="b02-wb")
    score = score_ir_v1(compiled.compiled.ir, ground_truth_v1(world))
    assert score["residual_present"] is True
    assert score["residual_tp"] == 1
    assert score["residual_binding_errors"] == 0


def test_w0_structural_spurious_rate_is_fully_explained_by_its_model_leaf():
    """W0's vendor-compiled IR emits a model leaf while its truth declares no
    residual (D18). The scorer reports that honestly as one spurious structure;
    if the fixture is fixed, this number must drop to 0 and this test with it."""
    from jdsl_harness.compiler import compile_behavior

    world = WorldW0(seed=1)
    compiled = compile_behavior(world.generate_episodes(3), name="b02-w0")
    score = score_ir_v1(compiled.compiled.ir, ground_truth_v1(world))
    assert score["ref_fp"] == 0 and score["caps_fp"] == 0 and score["guard_fp"] == 0
    assert score["residual_fp"] == 1
    assert score["structural_emitted"] == 6
    assert score["structural_spurious_rate"] == pytest.approx(1 / 6)


def test_v1_rows_are_deterministic_for_the_same_config():
    from jdsl_harness.eval.benchmark import run_benchmark

    a = run_benchmark([1, 2], n_episodes=3, worlds=["w0", "w2"])["results"]
    b = run_benchmark([1, 2], n_episodes=3, worlds=["w0", "w2"])["results"]
    assert a == b


def test_trap_ref_is_one_false_positive_not_two():
    """M04 refined: a ref into a declared-constant trap slot must be counted
    exactly once. The edge matcher already marks it FP because the slot is not a
    truth edge; the trap rule must not add it a second time."""
    trap = WorldW0(seed=1, coincidence_trap=True)
    truth = ground_truth_v1(trap)
    assert [c["tool"] for c in truth["constants"]] == ["notify"]
    ir = _ir(
        _act("a0", "lookup", email=_ref("email")),
        _act("a1", "list_orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", order_id=_ref("orders[$selected_index].id")),
        _act("a3", "notify", reference=_ref("customer.id")),
    )
    score = score_ir_v1(ir, truth)
    assert score["ref_tp"] == 2
    assert score["ref_fp"] == 1
    assert score["ref_precision"] == pytest.approx(2 / 3)
