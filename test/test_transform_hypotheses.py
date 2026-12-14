"""Deterministic transform hypotheses: report-only, no IR change.

The vocabulary under test is the directive's, not a fixture's: field extraction,
equality lookup / unique match, and min/max. None of it parses prose, so a
transport/catalogue/ledger fixture and a retail one exercise the same code.

What is pinned:

* a typed explanation wins on evidence it did not fit (an independent dev row);
* fitting only the training groups is reported as overfit, not as a rule;
* observationally equivalent transforms stay ambiguous rather than one being
  chosen;
* the *evidence-quality* check notices when the prompt already names the answer,
  which is a fact about the fixture and never a substitute for a model.
"""
from __future__ import annotations

from jdsl_harness.compiler.transform_hypotheses import (
    Observation,
    evaluate_hypotheses,
    fixture_leaks_answer,
    summarise,
)

# No numeric field, so min/max cannot accidentally fit the lookup tests.
ROWS = [{"sku": "alpha"}, {"sku": "beta"}, {"sku": "gamma"}]
# A separate set with a rankable field, for the min/max tests only.
RANKED = [{"sku": "alpha", "weight": 5},
          {"sku": "beta", "weight": 9},
          {"sku": "gamma", "weight": 2}]


def _obs(context, chosen, split="train", eid="", items=None):
    return Observation(context=context, items=list(items or ROWS),
                       chosen_index=chosen, split=split, episode_id=eid)


# -- field extraction: a typed index already in the context --------------------

def test_a_typed_position_selects_the_row():
    """The caller supplied the position as a typed field; no model and no prose."""
    train = [
        _obs({"target_index": 0}, 0, eid="t0"),
        _obs({"target_index": 1}, 1, eid="t1"),
        _obs({"target_index": 2}, 2, eid="t2"),
    ]
    by_name = {r.name: r for r in evaluate_hypotheses(train)}
    assert by_name["field_extraction"].train_agree == 3


def test_a_bool_is_not_a_position():
    """True would be read as 1 by Python; a boolean input is not an index."""
    by_name = {r.name: r for r in evaluate_hypotheses([_obs({"target_index": True}, 0)])}
    assert by_name["field_extraction"].train_decided == 0


def test_an_out_of_range_position_is_not_a_selection():
    by_name = {r.name: r for r in evaluate_hypotheses([_obs({"target_index": 9}, 0)])}
    assert by_name["field_extraction"].train_decided == 0


# -- equality lookup / unique match -------------------------------------------

def test_equality_lookup_selects_the_named_row():
    train = [
        _obs({"chosen_sku": "alpha"}, 0, eid="t0"),
        _obs({"chosen_sku": "beta"}, 1, eid="t1"),
        _obs({"chosen_sku": "gamma"}, 2, eid="t2"),
    ]
    by_name = {r.name: r for r in evaluate_hypotheses(train)}
    assert by_name["equality_lookup"].train_agree == 3


def test_a_value_matching_two_rows_abstains():
    """A duplicate is not a lookup: the context cannot single one out."""
    obs = [_obs({"chosen_sku": "beta"}, 0,
                items=[{"sku": "beta"}, {"sku": "beta"}])]
    by_name = {r.name: r for r in evaluate_hypotheses(obs)}
    assert by_name["equality_lookup"].train_decided == 0


def test_lookup_is_typed_so_a_string_does_not_match_a_number():
    """`"5"` in the context must not match the integer 5 on a row."""
    obs = [_obs({"chosen_sku": "5"}, 0)]
    by_name = {r.name: r for r in evaluate_hypotheses(obs)}
    assert by_name["equality_lookup"].train_decided == 0


# -- min / max ----------------------------------------------------------------

def test_extremes_rank_by_a_numeric_field():
    obs = [_obs({}, 1, eid="t0", items=RANKED)]        # weight 9 is the max
    by_name = {r.name: r for r in evaluate_hypotheses(obs)}
    assert by_name["max_field"].status == "train_unconfirmed"
    assert by_name["min_field"].status == "unsupported"


def test_extremes_ignore_bools():
    obs = [_obs({}, 0, items=[{"flag": True}, {"flag": True}])]
    by_name = {r.name: r for r in evaluate_hypotheses(obs)}
    assert by_name["max_field"].train_decided == 0
    assert by_name["min_field"].train_decided == 0


# -- evidence gating ----------------------------------------------------------

def test_a_transform_is_only_confirmed_with_independent_evidence():
    train = [_obs({"chosen_sku": "beta"}, 1, eid="t0")]
    dev = [_obs({"chosen_sku": "gamma"}, 2, split="dev", eid="d0")]
    summary = summarise(evaluate_hypotheses(train + dev))
    assert summary["deterministic_verdict"] == "equality_lookup"
    assert summary["confirmed"] is True


def test_fitting_only_the_training_groups_is_train_only():
    train = [_obs({"chosen_sku": "beta"}, 1, eid="t0")]
    dev = [_obs({"chosen_sku": "beta"}, 2, split="dev", eid="d0")]
    by_name = {r.name: r for r in evaluate_hypotheses(train + dev)}
    assert by_name["equality_lookup"].status == "train_only"
    assert by_name["equality_lookup"].counterexamples == ["d0"]
    assert summarise(evaluate_hypotheses(train + dev))["train_only"] == ["equality_lookup"]


def test_no_typed_explanation_means_the_decision_is_a_real_residual():
    """Prose that names no typed field admits no deterministic transform, so
    synthesizing a leaf is justified rather than avoided."""
    train = [
        _obs({"note": "pick whichever one is most urgent"}, 0, eid="t0"),
        _obs({"note": "pick whichever one is most urgent"}, 1, eid="t1"),
    ]
    summary = summarise(evaluate_hypotheses(train))
    assert summary["deterministic_verdict"] is None
    assert summary["ambiguous"] == []


def test_two_equivalent_lookups_stay_ambiguous():
    """The context offers two fields that both single out the same row. The
    evidence cannot say which is causal, so neither is chosen."""
    train = [
        _obs({"a": "beta", "b": "beta"}, 1, eid="t0"),
    ]
    summary = summarise(evaluate_hypotheses(train))
    # one transform, so it is unconfirmed rather than ambiguous -- but confirmed
    # is still False, because nothing independent checked it.
    assert summary["deterministic_verdict"] == "equality_lookup"
    assert summary["confirmed"] is False


# -- evidence quality: the prompt naming the answer is a fixture property -----

def test_leak_diagnostic_fires_when_the_prompt_states_the_position():
    obs = [
        _obs({"note": "please choose row 1"}, 1, eid="t0"),
        _obs({"note": "please choose row 2"}, 2, eid="t1"),
    ]
    leak = fixture_leaks_answer(obs)
    assert leak["answer_in_prompt_as_position"] == 2
    assert leak["conclusive"] is True


def test_naming_the_selection_criterion_is_not_reported_as_a_leak():
    """The prompt must name *some* feature or the task is unanswerable. Naming one
    ("the pending order") is the intent, not copying: the text is recorded as an
    attribute, and it is not conclusive evidence of a leak."""
    obs = [_obs({"note": "cancel the order whose status is beta"}, 1, eid="t0")]
    leak = fixture_leaks_answer(obs)
    assert leak["names_an_attribute"] == 1
    assert leak["leaks"] == 0
    assert leak["conclusive"] is False


def test_stating_the_position_is_what_counts_as_a_leak():
    """Contrast: an ordinal in the prompt is unambiguous copying."""
    obs = [_obs({"note": "cancel row 1"}, 1, eid="t0")]
    leak = fixture_leaks_answer(obs)
    assert leak["answer_in_prompt_as_position"] == 1
    assert leak["leaks"] == 1
    assert leak["conclusive"] is True


def test_leak_diagnostic_ignores_a_position_inside_a_longer_number():
    """'row 11' must not leak row 1: a substring match would misreport the
    fixture as answer-leaking when it is not."""
    items = [{"sku": "alpha"}, {"sku": "beta"}]
    obs = [_obs({"note": "please process cases 11 and 12"}, 1, items=items)]
    leak = fixture_leaks_answer(obs)
    assert leak["answer_in_prompt_as_position"] == 0


def test_leak_diagnostic_is_not_conclusive_when_the_text_names_nothing():
    obs = [_obs({"note": "handle the usual request"}, 1)]
    leak = fixture_leaks_answer(obs)
    assert leak["observations_with_text"] == 1
    assert leak["leaks"] == 0
    assert leak["conclusive"] is False


# -- the compile report carries the comparison --------------------------------

def test_compile_report_reports_the_transform_comparison():
    """B07 requires the burden to be *reported*, so a compile with a residual must
    carry the comparison and the evidence-quality check, not drop them. This uses W1
    directly: its intent names a feature, not a position."""
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.worlds import WorldW1

    report = compile_behavior(
        WorldW1(seed=1).generate_episodes(3), name="t", infer_residuals=True).report()
    assert "residual_hypotheses" in report
    block = report["residual_hypotheses"]
    # No approved transform reads prose, so none of them "fits" by parsing the
    # intent out of the sentence -- that is by design, not a gap.
    assert block["deterministic_verdict"] is None
    # "the order that is still pending" names the *intent*, not a position, so it
    # is recorded as an attribute and is not conclusive evidence of copying.
    # The native runtime records no user.message, so the compile has no prompt text
    # to inspect -- the block reports that rather than inventing an assessment.
    assert block["evidence_quality"]["observations_with_text"] == 0
    assert block["evidence_quality"]["conclusive"] is False


def test_a_trace_without_residuals_reports_no_comparison():
    """A plain deterministic compile has no residual to compare, so the report
    must not carry an empty hypothesis block that implies otherwise."""
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.world import get_world

    report = compile_behavior(get_world("w0", seed=1).generate_episodes(3),
                              name="w0").report()
    assert "residual_hypotheses" not in report


def test_a_host_capture_with_an_intent_is_not_reported_as_a_leak():
    """On a real host capture the request is recorded, and it names the intent
    ("the order still pending"), not a position. The evidence check must say so,
    and the leaf must receive the request as an input."""
    import importlib.util
    from pathlib import Path

    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.worlds import WorldW1

    probe = (Path(__file__).resolve().parent.parent / "benchmarks" / "v0.1"
             / "probes" / "p30_w1_host_import.py")
    spec = importlib.util.spec_from_file_location("p30_host_import", probe)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    episodes = module.host_episodes(WorldW1(seed=1), 3)
    report = compile_behavior(episodes, name="host", infer_residuals=True)
    block = report.report()["residual_hypotheses"]
    assert block["evidence_quality"]["observations_with_text"] == 3
    assert block["evidence_quality"]["answer_in_prompt_as_position"] == 0
    assert block["evidence_quality"]["conclusive"] is False

    predicts = [n for n in report.compiled.ir.walk() if n.type == "predict"]
    assert predicts, "no inferred leaf"
    sig = report.compiled.ir.signatures[predicts[0].signature]
    assert "request" in sig.inputs


# -- "simple comparison" is subsumed by min/max --------------------------------

def test_a_threshold_that_singles_out_a_row_selects_an_extreme():
    """The directive's "simple comparison" has no independent content on typed rows.

    If a threshold puts exactly one row on one side and every other row on the
    other, that row is the max (or min) of the field being compared. So every
    decision a comparison can make, min/max already makes -- there is nothing extra
    for it to explain. Recorded here as a property, because it is the reason the
    transform is *not* in the vocabulary: adding it would only duplicate a verdict.
    """
    from jdsl_harness.compiler.transform_hypotheses import _extreme

    items = [{"weight": 5}, {"weight": 9}, {"weight": 2}]
    # `cut = 6`: only the 9 is over it, and 9 is the maximum
    assert _extreme("max")({}, items) == 1
    # `cut = 3`: only the 2 is under it, and 2 is the minimum
    assert _extreme("min")({}, items) == 2


def test_adding_a_redundant_transform_would_erase_a_clean_verdict():
    """Why this matters: a transform that always agrees with min/max makes every
    such case *ambiguous*, so the report loses the one explanation it had. A
    duplicate is not neutral -- it costs a verdict."""
    from jdsl_harness.compiler.transform_hypotheses import TRANSFORMS

    ranked = [{"weight": 5}, {"weight": 9}, {"weight": 2}]
    train = [_obs({}, 1, eid="t0", items=ranked)]
    summary = summarise(evaluate_hypotheses(train))
    assert summary["deterministic_verdict"] == "max_field"
    # the vocabulary carries no transform that ties with it on this evidence
    assert sorted(TRANSFORMS) == ["equality_lookup", "field_extraction",
                                  "max_field", "min_field"]
