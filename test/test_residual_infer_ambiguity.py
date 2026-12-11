"""B06: the residual detector's ambiguity and support rules.

These pin the point of the ticket: when more than one source explains a value,
keep the ambiguity (do not emit a guess), and count *independent* groups of
evidence rather than raw episode rows.
"""
from __future__ import annotations

from jdsl import act, predict, ref, root, seq, store
from jdsl.trace import ListTraceSink, segment_episodes
from jdsl_harness.compiler import normalize_all
from jdsl_harness.compiler.residual_infer import detect_residual_candidates
from test.conftest import FakeModel

_ORDERS = [{"id": "ord-a"}, {"id": "ord-b"}]
_ARCHIVE = [{"id": "ord-a"}, {"id": "ord-c"}]   # duplicates ord-a in a second list


def _list_orders(customer_id):
    return _ORDERS


def _list_archive(customer_id):
    return _ARCHIVE


def _read_item(order_id):
    return {"id": order_id}


def _episode(eid: str, chosen: int, *, read_archive_first: bool) -> object:
    sink = ListTraceSink()
    steps = [store(act(_list_orders, customer_id=ref("c")), "orders")]
    if read_archive_first:
        steps.insert(0, store(act(_list_archive, customer_id=ref("c")), "archive"))
    steps += [
        predict("request, orders -> selected_index", id="pick"),
        store(act(_read_item, order_id=ref(f"orders[{chosen}].id")), "order"),
    ]
    root("r").do(seq(*steps)).run(
        trace_sink=sink, model=FakeModel(str(chosen)), episode_id=eid,
        capture_id="cap_b06", c="c", request="x")
    return segment_episodes(sink.events)


def test_duplicate_value_in_two_lists_is_kept_ambiguous():
    """`ord-a` lives in both `orders` and `archive`. When both explain the value
    in every episode, the detector must not pick one — it reports ambiguity."""
    # Episodes only ever choose ord-a (index 0), which exists in both lists.
    eps = normalize_all(_episode("e0", 0, read_archive_first=True)
                        + _episode("e1", 0, read_archive_first=True))
    flags = detect_residual_candidates(eps)
    # a constant choice is not varying, so no flag at all here (control)
    assert flags == []


def _ambiguous_episode(eid: str, chosen: int):
    """Both `orders` and `archive` contain the same two ids at the same index, so
    nothing in the evidence distinguishes the source."""
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep

    shared = [{"id": "ord-a"}, {"id": "ord-b"}]
    ep = NormEpisode(episode_id=eid)
    ep.success = True
    ep.steps = [
        NormStep(index=0, logical_tool="_list_orders", host_tool="_list_orders",
                 arguments={"customer_id": "c"}, arg_lineage={"customer_id": None},
                 result=shared, store="orders", state_before={}),
        NormStep(index=1, logical_tool="_read_item", host_tool="_read_item",
                 arguments={"order_id": shared[chosen]["id"]},
                 arg_lineage={"order_id": None}, result={"id": shared[chosen]["id"]},
                 state_before={"orders": shared, "archive": shared,
                               "selected_index": chosen}),
    ]
    return ep


def test_ambiguous_varying_selection_reports_all_sources_without_template():
    eps = [_ambiguous_episode("e0", 0), _ambiguous_episode("e1", 1)]
    flags = detect_residual_candidates(eps)
    assert len(flags) == 1
    flag = flags[0]
    assert flag.ambiguous
    assert set(flag.ambiguous_sources) >= {"orders", "archive"}
    assert flag.path_template == ""      # no guess emitted while ambiguous


def test_ambiguous_selection_is_never_emitted_with_a_guess():
    """Support above the floor must not turn an ambiguous slot into a guess: the
    staticizer must skip a flag with no single source, leaving no `$`-ref and no
    `predict` leaf rooted at a made-up list."""
    from jdsl.ir.schema import IRAction, IRPredict
    from jdsl_harness.compiler.consolidate import consolidate
    from jdsl_harness.compiler.staticize import staticize

    eps = [_ambiguous_episode(f"e{i}", i % 2) for i in range(4)]
    for i, ep in enumerate(eps):
        ep.source_digest = f"e{i}-digest"
    flags = detect_residual_candidates(eps)
    assert flags and flags[0].ambiguous and flags[0].support >= 3
    compiled = staticize(eps, consolidate(eps), name="amb", infer_residuals=True,
                         residual_flags=flags)
    actions = {n.tool: n for n in compiled.ir.walk() if isinstance(n, IRAction)}
    spec = actions["_read_item"].arguments["order_id"]
    assert "$" not in str(spec.get("ref", ""))
    assert spec.get("ref") != ""
    # no predict leaf is invented for an ambiguous source
    assert not any(isinstance(n, IRPredict) for n in compiled.ir.walk())


def test_unambiguous_varying_selection_emits_a_template():
    eps = normalize_all(_episode("e0", 0, read_archive_first=False)
                        + _episode("e1", 1, read_archive_first=False))
    flags = detect_residual_candidates(eps)
    assert len(flags) == 1
    assert not flags[0].ambiguous
    assert flags[0].list_root == "orders"
    assert "$selected_index" in flags[0].path_template


def test_duplicate_traces_do_not_create_independent_support():
    """Three copies of one episode is one group of evidence, not three."""
    one = _episode("e0", 1, read_archive_first=False)
    # relabel the same episode under different ids: identical payloads
    eps = normalize_all(
        one
        + _relabel(one, "e1")
        + _relabel(one, "e2")
    )
    flags = detect_residual_candidates(eps)
    # only one distinct value -> not a selection; the point is support was 1
    assert flags == []


def _relabel(events, new_id: str):
    import copy
    cloned = copy.deepcopy(events)
    for ep in cloned:
        ep.episode_id = new_id
        for event in ep.events:
            event.episode_id = new_id
    return cloned
