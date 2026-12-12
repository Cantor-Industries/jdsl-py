"""Inferred residual leaves must see the feature that decides the choice.

A host capture records the chosen argument as a literal and no decision event, so
the compiler infers a ``predict`` leaf for the slot. The choice in these traces is
driven by the user's request ("cancel order 1"), but the request is only present
in a ``user.message`` event, which normalization used to drop. The leaf was then
built from the free *arguments* alone (``email``, ``orders``) and a real model had
no way to resolve the choice: on unseen seeds with a reversed candidate order it
answered "index 0" every time and scored 1/6.

These tests pin the repair: the request survives normalization, and an inferred
leaf declares it as an input. They are offline and deterministic; the live number
is re-measured separately.
"""
from __future__ import annotations

from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.compiler.normalize import NormEpisode, NormStep, normalize_all
from jdsl_harness.compiler.package import compile_behavior
from jdsl_harness.compiler.staticize import staticize


def _raw_episodes(requests: list[str], chosen: list[int]):
    """Three host-style episodes: literal choice, no decision event, one request."""
    sink = ListTraceSink()
    orders = [{"id": "#W0", "status": "pending"}, {"id": "#W1", "status": "pending"},
              {"id": "#W2", "status": "pending"}]
    for i, (request, idx) in enumerate(zip(requests, chosen, strict=True)):
        eid = f"ep_{i}"
        sink.events.extend([
            TraceEvent.new(EventKind.USER_MESSAGE, actor="user", capture_id="c",
                           episode_id=eid, sequence=0, payload={"text": request}),
            TraceEvent.new(EventKind.TOOL_CALL_STARTED, actor="model", capture_id="c",
                           episode_id=eid, sequence=1, payload={
                               "tool": {"host_name": "list_orders"},
                               "store": "orders",
                               "arguments": {"customer_id": "#C1"}}),
            TraceEvent.new(EventKind.TOOL_CALL_COMPLETED, actor="tool", capture_id="c",
                           episode_id=eid, sequence=2,
                           payload={"tool": {"host_name": "list_orders"}, "result": orders}),
            # what a stored result looks like downstream: the list is on the
            # blackboard, which is where a later argument is resolved from.
            TraceEvent.new(EventKind.BLACKBOARD_WRITE, actor="system", capture_id="c",
                           episode_id=eid, sequence=3,
                           payload={"key": "orders", "value": orders}),
            TraceEvent.new(EventKind.TOOL_CALL_STARTED, actor="model", capture_id="c",
                           episode_id=eid, sequence=4, payload={
                               "tool": {"host_name": "get_order"},
                               "arguments": {"order_id": orders[idx]["id"]}}),
            TraceEvent.new(EventKind.TOOL_CALL_COMPLETED, actor="tool", capture_id="c",
                           episode_id=eid, sequence=5,
                           payload={"tool": {"host_name": "get_order"},
                                    "result": orders[idx]}),
            TraceEvent.new(EventKind.ENVIRONMENT_VERDICT, actor="environment", capture_id="c",
                           episode_id=eid, sequence=6, payload={"verdict": "success"}),
        ])
    return segment_episodes(sink.events)


def test_user_request_survives_normalization():
    episodes = normalize_all(_raw_episodes(["cancel order 0", "cancel order 1", "cancel order 0"],
                                           [0, 1, 0]))
    assert [ep.user_request for ep in episodes] == [
        "cancel order 0", "cancel order 1", "cancel order 0"]


def test_episode_without_a_user_message_has_no_request():
    ep = NormEpisode(episode_id="x", success=True)
    ep.steps = [NormStep(index=0, logical_tool="t", host_tool="t", arguments={},
                         arg_lineage={}, store="out")]
    assert ep.user_request is None


def test_inferred_leaf_declares_the_request_as_an_input():
    """The deciding feature must reach the prompt, not just the candidate list."""
    # three *independent* trajectories: the choice pattern must differ, because a
    # repeated pattern is the same recording and adds no support.
    episodes = _raw_episodes(
        ["cancel order 0", "cancel order 1", "cancel order 2",
         "cancel order 0", "cancel order 1", "cancel order 2"],
        [0, 1, 2, 0, 1, 2])
    result = compile_behavior(episodes, name="host", infer_residuals=True)
    predicts = [n for n in result.compiled.ir.walk() if n.type == "predict"]
    assert predicts, "no inferred leaf was emitted"
    sig = result.compiled.ir.signatures[predicts[0].signature]
    assert "request" in sig.inputs, (
        f"the inferred leaf sees {list(sig.inputs)} but not the feature that decides "
        "the choice, so no model can resolve it")


def test_request_is_not_injected_when_inference_is_off():
    """The default pipeline keeps its previous behaviour: no synthesized leaf and
    therefore no synthesized request input."""
    episodes = _raw_episodes(
        ["cancel order 0", "cancel order 1", "cancel order 0"], [0, 1, 0])
    result = compile_behavior(episodes, name="host")
    assert not [n for n in result.compiled.ir.walk() if n.type == "predict"]


def test_staticize_omits_request_when_no_episode_has_one():
    """A trace with no user message (a tool-only replay) must not gain a phantom
    `request` input that would then resolve to None at runtime."""
    episodes = []
    orders = [{"id": "#W0"}, {"id": "#W1"}]
    for i, idx in enumerate([0, 1, 0, 1, 0, 1]):
        ep = NormEpisode(episode_id=f"ep_{i}", success=True)
        ep.source_digest = f"digest-{i}"   # distinct recordings, not duplicates
        ep.steps = [
            NormStep(index=0, logical_tool="list_orders", host_tool="list_orders",
                     arguments={"customer_id": "c"}, arg_lineage={"customer_id": None},
                     result=orders, store="orders"),
            NormStep(index=1, logical_tool="get_order", host_tool="get_order",
                     arguments={"order_id": orders[idx]["id"]},
                     arg_lineage={"order_id": None}, result=orders[idx], store="order",
                     state_before={"orders": orders}),
        ]
        episodes.append(ep)
    from jdsl_harness.compiler.residual_infer import detect_residual_candidates
    flags = detect_residual_candidates(episodes)
    compiled = staticize(episodes, [], name="toolonly", infer_residuals=True,
                         residual_flags=flags)
    predicts = [n for n in compiled.ir.walk() if n.type == "predict"]
    assert predicts, "expected an inferred leaf from the varying literal choice"
    sig = compiled.ir.signatures[predicts[0].signature]
    assert "request" not in sig.inputs


def test_works_for_a_domain_with_no_retail_vocabulary():
    """The inference must not look for `orders`/`tickets`/`request`-shaped names.

    Same shape, entirely different vocabulary: a ledger picks one of several
    receipts. If the compiler were keyed to the retail fixture, no leaf would be
    emitted or the input would not be declared."""
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    from jdsl_harness.compiler.residual_infer import REQUEST_INPUT, detect_residual_candidates

    receipts = [{"rid": "R-0"}, {"rid": "R-1"}, {"rid": "R-2"}]
    episodes = []
    for i, pick in enumerate([0, 1, 2, 0, 1, 2]):
        ep = NormEpisode(episode_id=f"ledger-{i}", success=True)
        ep.source_digest = f"ledger-digest-{i}"
        ep.user_request = f"file receipt {pick}"
        ep.steps = [
            NormStep(index=0, logical_tool="list_receipts", host_tool="list_receipts",
                     arguments={"owner": "acme"}, arg_lineage={"owner": None},
                     result=receipts, store="receipts"),
            NormStep(index=1, logical_tool="archive_receipt", host_tool="archive_receipt",
                     arguments={"receipt_id": receipts[pick]["rid"]},
                     arg_lineage={"receipt_id": None}, result=receipts[pick],
                     store="archived", state_before={"receipts": receipts}),
        ]
        episodes.append(ep)

    flags = detect_residual_candidates(episodes)
    assert flags, "no selection detected outside the retail vocabulary"
    compiled = staticize(episodes, [], name="ledger", infer_residuals=True,
                         residual_flags=flags)
    predicts = [n for n in compiled.ir.walk() if n.type == "predict"]
    assert predicts, "the compiler did not infer a leaf for a non-retail domain"
    sig = compiled.ir.signatures[predicts[0].signature]
    assert REQUEST_INPUT in sig.inputs
    assert any("receipt" in name for name in sig.inputs), list(sig.inputs)
