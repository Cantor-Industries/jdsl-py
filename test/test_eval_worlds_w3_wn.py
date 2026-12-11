"""B06: ambiguity (W3), negative control (WN), and the noise generator.

W3 and WN exist to attack *false positives*, not to add more easy positives:

* **W3** is full of noise — unrelated values that equal real ids, duplicate
  candidate sources, varying decoys, irrelevant fields, and an inserted harmless
  tool detour. A correct compiler still recovers the one real dataflow; a scorer
  or detector that counts coincidences will over-credit it.
* **WN** has no reusable dataflow or policy: a correct result is *abstention*, and
  a package that invents structure must be penalised, not rewarded.

The noise generator injects redundant reads, irrelevant fields, harmless detours
and (as a separate stress case) a mislabelled success. It must change the
*trajectory* but never the hidden truth, and the compiler's ability to reconstruct
a noisy trace is measured separately from success filtering.
"""
from __future__ import annotations

import pytest

from jdsl_harness.compiler import compile_behavior, normalize_all
from jdsl_harness.eval.noise import (
    NoiseConfig,
    inject_noise,
    mislabel_success,
)
from jdsl_harness.eval.world import world_classes
from jdsl_harness.eval.world_w3 import WorldW3, ground_truth_w3
from jdsl_harness.eval.world_wn import WorldWN, ground_truth_wn

# -- registry ---------------------------------------------------------------

def test_w3_and_wn_are_registered():
    classes = world_classes()
    assert classes["w3"] is WorldW3
    assert classes["wn"] is WorldWN


# -- W3: noise and ambiguity ------------------------------------------------

def test_w3_correct_run_passes_the_outcome_checker():
    """A correct W3 run writes extra noise state (the duplicate-source list and the
    side tool's note). Those are declared allowed keys, not collateral damage, so
    the checker must pass the run rather than fail it for harmless state."""
    from jdsl_harness.eval.checker import OutcomeChecker, truth_for

    world = WorldW3(seed=5)
    label = truth_for(world)
    target = world.orders[world.target_index]["id"]
    blackboard = {
        "customer": {"id": world.customer_id}, "archive": world.archive,
        "orders": world.orders, "note": {"noted": world.customer_id},
        "selected_index": "0", "order": {"id": target},
    }
    actions = ["lookup", "list_archive", "list_orders", "audit_note", "get_order"]
    out = OutcomeChecker(label).check(blackboard, actions, completed=True,
                                      reported_success=True)
    assert out.success, out


def test_w3_undeclared_extra_key_is_still_collateral():
    """The allowlist is explicit: a key the world did not declare is still caught."""
    from jdsl_harness.eval.checker import OutcomeChecker, truth_for

    world = WorldW3(seed=5)
    label = truth_for(world)
    target = world.orders[world.target_index]["id"]
    out = OutcomeChecker(label).check(
        {"order": {"id": target}, "junk": 1},
        ["lookup", "list_orders", "get_order"], completed=True,
        reported_success=True)
    assert not out.success and out.cause == "collateral_mutation"


def test_w3_compiles_the_real_dataflow_despite_noise():
    world = WorldW3(seed=5)
    result = compile_behavior(world.generate_episodes(4), name="w3")
    from jdsl.ir.schema import IRAction
    actions = {n.tool: n for n in result.compiled.ir.walk() if isinstance(n, IRAction)}
    # the real chain is recovered: customer.id -> order id -> the chosen order
    assert actions["list_orders"].arguments["customer_id"]["ref"] == "customer.id"
    assert actions["get_order"].arguments["order_id"]["ref"] == "orders[$selected_index].id"
    # the recovered chain is the planted one, not one of the decoy paths
    assert "archive" not in actions["get_order"].arguments["order_id"]["ref"]


def test_w3_decoy_ref_is_scored_spurious_not_hidden():
    """A decoy value equal to a real id *is* emitted as a ref today (P27).

    The point of W3 is that the scorer must *penalise* that coincidence, so the
    negative result is recorded rather than papered over. The detour call and its
    coincidental ref both count against precision.
    """
    from jdsl.ir.schema import IRAction
    from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1

    world = WorldW3(seed=5)
    truth = ground_truth_w3(world)
    compiled = compile_behavior(world.generate_episodes(4), name="w3")
    decoy_nodes = [n for n in compiled.compiled.ir.walk()
                   if isinstance(n, IRAction) and n.tool == truth["decoy_tool"]]
    # the planted coincidence appears in the traces, and the compiler attributes it
    assert decoy_nodes, "the detour call should be present in the compiled chain"
    assert "ref" in decoy_nodes[0].arguments["reference"], \
        "expected the coincidental ref P27 describes"
    score = score_ir_v1(compiled.compiled.ir, ground_truth_v1(world))
    # exactly one spurious ref: the coincidental detour. The duplicate-source
    # read is a *genuine* edge and must not be counted against precision.
    assert score["ref_fp"] == 1 and score["ref_precision"] == 0.75
    assert score["structural_spurious_rate"] > 0.0


def test_w3_truth_is_independent_of_the_compiler():
    world = WorldW3(seed=5)
    truth = ground_truth_w3(world)
    assert truth["refs"] and truth["capabilities"]
    assert truth["decoys"]  # planted coincidences recorded for the scorer
    # the decoy is a *trap*: the slot must be a constant, never a ref
    assert truth["traps"] == [{
        "tool": truth["decoy_tool"], "arg": "reference",
        "value": truth["decoys"][0], "note": "not a ref",
    }]
    # truth does not come from a compiled artifact
    assert "ir" not in truth


def test_w3_does_not_count_the_genuine_archive_edge_as_spurious():
    """The duplicate-source read genuinely consumes `customer.id`; only its
    *result* is a decoy list. Its recovered edge must be truth, not an FP."""
    from jdsl_harness.eval.scoring_v1 import _edges_from_ir, ground_truth_v1

    world = WorldW3(seed=5)
    truth = ground_truth_v1(world)
    truth_edges = {(e["tool"], e["argument"], e["source"]) for e in truth["edges"]}
    assert ("list_archive", "customer_id", "customer.id") in truth_edges
    compiled = compile_behavior(world.generate_episodes(4), name="w3")
    assert any(e["tool"] == "list_archive" and e["source"] == "customer.id"
               for e in _edges_from_ir(compiled.compiled.ir))


def test_w3_negative_mutation_loses_recall():
    """Independently mutate the correct W3 IR: point the read at the duplicate
    source instead of the chosen list, and the v1 scorer must lose the edge."""
    import copy

    from jdsl.ir.schema import IRAction
    from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1

    world = WorldW3(seed=5)
    truth = ground_truth_v1(world)
    compiled = compile_behavior(world.generate_episodes(4), name="w3")
    good = score_ir_v1(compiled.compiled.ir, truth)
    assert good["ref_recall"] == 1.0

    mutated = copy.deepcopy(compiled.compiled.ir)
    target = next(n for n in mutated.walk()
                  if isinstance(n, IRAction) and n.tool == "get_order")
    target.arguments["order_id"] = {"ref": "archive[0].id"}
    bad = score_ir_v1(mutated, truth)
    assert bad["ref_recall"] < good["ref_recall"]
    assert bad["ref_fp"] > good["ref_fp"]


# -- WN: abstention / false-positive control --------------------------------

def test_wn_ground_truth_declares_no_reusable_dataflow():
    world = WorldWN(seed=3)
    truth = ground_truth_wn(world)
    assert truth["refs"] == []
    assert truth["residual"] is None
    assert truth["guard"] is None
    assert truth.get("abstention_expected") is True


def test_wn_compile_invents_no_dataflow_refs():
    """The negative control: there is no reusable dataflow, so the compiler may
    only expose arguments as free inputs — never a ref into earlier state."""
    world = WorldWN(seed=3)
    result = compile_behavior(world.generate_episodes(4), name="wn")
    from jdsl.ir.schema import IRAction
    refs = [arg["ref"] for n in result.compiled.ir.walk() if isinstance(n, IRAction)
            for arg in n.arguments.values() if isinstance(arg, dict) and "ref" in arg]
    # a dataflow edge is a dotted/bracketed path into earlier state
    dataflow = [r for r in refs if "." in r or "[" in r]
    assert dataflow == [], f"invented dataflow on the negative control: {dataflow}"
    # and no residual is synthesised
    from jdsl.ir.schema import IRPredict
    assert not any(isinstance(n, IRPredict) for n in result.compiled.ir.walk())


def test_wn_negative_control_is_judged_by_abstention():
    """A declared negative control is *scored*, not skipped: the pass condition is
    that no structure was invented (not "undefined everywhere")."""
    from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1

    world = WorldWN(seed=3)
    truth = ground_truth_v1(world)
    assert truth["negative_control"] is True
    assert truth["edges"] == [] and truth["capability_order"] == []
    assert truth["completion"] is None
    score = score_ir_v1(compile_behavior(world.generate_episodes(4),
                                         name="wn").compiled.ir, truth)
    assert score["zero_invented"] is True
    assert score["ref_fp"] == 0
    # the free inputs are recognised, not counted as invented edges
    assert score["input_fp"] == 0 and score["input_tp"] == 3
    assert score["caps_match"] is True


# -- noise generator --------------------------------------------------------

def test_noise_changes_trajectories_but_not_truth():
    world = WorldW3(seed=5)
    base = world.generate_episodes(3, capture_id="w3_clean")
    truth_before = ground_truth_w3(world)
    noisy = inject_noise(world, base, NoiseConfig(redundant_reads=2,
                                                  detours=["audit_note"],
                                                  irrelevant_fields=True))
    truth_after = ground_truth_w3(world)
    # truth is untouched by injection
    assert truth_before == truth_after
    # but the observed trajectories are longer / different
    assert (sum(len(e.events) for e in noisy)
            > sum(len(e.events) for e in base))


def test_noisy_traces_still_compile_to_the_real_dataflow():
    """The point of the noise generator: the compiler can still reconstruct the
    real chain from a noisy capture (this is measured separately from success)."""
    from jdsl.ir.schema import IRAction

    world = WorldW3(seed=5)
    base = world.generate_episodes(4, capture_id="w3_clean")
    noisy = inject_noise(world, base, NoiseConfig(redundant_reads=1,
                                                  detours=["audit_note"],
                                                  irrelevant_fields=True))
    compiled = compile_behavior(noisy, name="w3_noisy")
    actions = {n.tool: n for n in compiled.compiled.ir.walk()
               if isinstance(n, IRAction)}
    assert actions["list_orders"].arguments["customer_id"]["ref"] == "customer.id"
    assert actions["get_order"].arguments["order_id"]["ref"] == \
        "orders[$selected_index].id"
    assert compiled.verification.ok


def test_mislabelled_success_is_a_separate_stress_case():
    """A success that the environment later marks failed is a *stress case*, not
    silently filtered out; filtering is measured separately from reconstruction."""
    world = WorldW3(seed=5)
    episodes = world.generate_episodes(3, capture_id="w3_mislabel")
    stressed = mislabel_success(episodes, episode_index=0)
    assert normalize_all(episodes)[0].success is True
    assert normalize_all(stressed)[0].success is False   # the label changed
    assert normalize_all(episodes)[0].success is True     # input not mutated in place


def test_noise_rejects_a_negative_count():
    world = WorldW3(seed=5)
    base = world.generate_episodes(2, capture_id="w3_bad")
    with pytest.raises(ValueError):
        inject_noise(world, base, NoiseConfig(redundant_reads=-1))


# -- no special-casing of domain names -------------------------------------

def test_inference_does_not_special_case_orders_or_tickets():
    """The general inference must not branch on literal collection names."""
    import inspect

    from jdsl_harness.compiler import residual_infer
    # compare *code*, not docstrings/examples, so an illustrative name is allowed
    tree = inspect.getsource(residual_infer)
    code = "\n".join(
        line for line in tree.splitlines()
        if not line.strip().startswith("#") and '"""' not in line
        and not line.strip().startswith('"') and not line.strip().startswith("'"))
    for name in ('"orders"', "'orders'", '"tickets"', "'tickets'"):
        assert name not in code, f"residual_infer special-cases {name}"
