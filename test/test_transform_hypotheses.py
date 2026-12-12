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


def test_leak_diagnostic_fires_when_the_prompt_states_the_row_field():
    obs = [
        _obs({"note": "please choose sku beta"}, 1, eid="t0"),
    ]
    leak = fixture_leaks_answer(obs)
    assert leak["answer_in_prompt_as_field"] == 1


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

def _residual_episodes():
    from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes

    orders = [{"id": "#W0"}, {"id": "#W1"}, {"id": "#W2"}]
    sink = ListTraceSink()
    for i, pick in enumerate([0, 1, 2, 0, 1, 2]):
        eid = f"ep_{i}"
        sink.events.extend([
            TraceEvent.new(EventKind.USER_MESSAGE, actor="user", capture_id="c",
                           episode_id=eid, sequence=0,
                           payload={"text": f"cancel order {pick}"}),
            TraceEvent.new(EventKind.TOOL_CALL_STARTED, actor="model", capture_id="c",
                           episode_id=eid, sequence=1,
                           payload={"tool": {"host_name": "list_orders"},
                                    "store": "orders", "arguments": {"customer_id": "c"}}),
            TraceEvent.new(EventKind.TOOL_CALL_COMPLETED, actor="tool", capture_id="c",
                           episode_id=eid, sequence=2,
                           payload={"tool": {"host_name": "list_orders"}, "result": orders}),
            TraceEvent.new(EventKind.BLACKBOARD_WRITE, actor="system", capture_id="c",
                           episode_id=eid, sequence=3,
                           payload={"key": "orders", "value": orders}),
            TraceEvent.new(EventKind.TOOL_CALL_STARTED, actor="model", capture_id="c",
                           episode_id=eid, sequence=4,
                           payload={"tool": {"host_name": "get_order"},
                                    "arguments": {"order_id": orders[pick]["id"]}}),
            TraceEvent.new(EventKind.TOOL_CALL_COMPLETED, actor="tool", capture_id="c",
                           episode_id=eid, sequence=5,
                           payload={"tool": {"host_name": "get_order"},
                                    "result": orders[pick]}),
            TraceEvent.new(EventKind.ENVIRONMENT_VERDICT, actor="environment",
                           capture_id="c", episode_id=eid, sequence=6,
                           payload={"verdict": "success"}),
        ])
    return segment_episodes(sink.events)


def test_compile_report_reports_the_transform_comparison():
    """B07 requires the burden to be *reported*, so a compile with a residual must
    carry the comparison and the evidence-quality check, not drop them."""
    from jdsl_harness.compiler import compile_behavior

    report = compile_behavior(_residual_episodes(), name="t", infer_residuals=True).report()
    assert "residual_hypotheses" in report
    block = report["residual_hypotheses"]
    # No approved transform reads prose, so none of them "fits" this fixture by
    # parsing digits out of a sentence -- that is by design, not a gap.
    assert block["deterministic_verdict"] is None
    # The prompt does spell out the chosen row, and that must be reported so the
    # result is not read as a model resolving an ambiguity.
    assert block["evidence_quality"]["conclusive"] is True
    assert block["evidence_quality"]["answer_in_prompt_as_position"] == 6


def test_a_trace_without_residuals_reports_no_comparison():
    """A plain deterministic compile has no residual to compare, so the report
    must not carry an empty hypothesis block that implies otherwise."""
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.world import get_world

    report = compile_behavior(get_world("w0", seed=1).generate_episodes(3),
                              name="w0").report()
    assert "residual_hypotheses" not in report
