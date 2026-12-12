"""P34: residual inference step 1 — detect varying-from-list arguments.

Analysis only: flags go to the compile report, never into the compiled IR. The
key properties are the positives (a genuinely varying list selection) and the
negative controls (a constant target, and a coincidence trap must not fire).
"""
from __future__ import annotations

from jdsl import act, predict, ref, root, seq, store
from jdsl.ir.schema import IRAction
from jdsl.trace import ListTraceSink, segment_episodes
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.compiler.residual_infer import detect_residual_candidates
from jdsl_harness.eval.world_b import WorldB
from jdsl_harness.eval.worlds import WorldW0, WorldW1
from test.conftest import FakeModel

# -- detector unit (no world needed) --------------------------------------------

def _list_all(customer_id):
    return _VALUES


def _read_item(order_id):
    return {"id": order_id}


def _note(reference):
    return {"n": reference}


_VALUES = [{"id": "ord-a"}, {"id": "ord-b"}]


def _episode(episode_id: str, chosen: int, *, trap: str | None = None) -> object:
    """One canonical episode: list a collection, choose an element by index, read
    it. `trap` (if given) is a later literal that equals a list element but is not
    derived from it — a coincidence the detector must ignore."""
    sink = ListTraceSink()
    steps = [
        store(act(_list_all, customer_id=ref("c")), "orders"),
        predict("request, orders -> selected_index", id="resolve_target"),
        store(act(_read_item, order_id=ref(f"orders[{chosen}].id")), "order"),
    ]
    if trap is not None:
        steps.append(store(act(_note, reference=trap), "notification"))
    root("r").do(seq(*steps)).run(
        trace_sink=sink, model=FakeModel(str(chosen)), episode_id=episode_id,
        capture_id="cap_p34", c="c", request="x")
    return segment_episodes(sink.events)


def test_detector_flags_a_varying_list_selection():
    from jdsl_harness.compiler import normalize_all
    episodes = normalize_all(_episode("ep_0", 0) + _episode("ep_1", 1))
    flags = detect_residual_candidates(episodes)
    assert len(flags) == 1
    flag = flags[0]
    assert flag.tool == "_read_item"
    assert flag.argument == "order_id"
    assert flag.list_root == "orders"
    assert flag.index_ref == "$selected_index"
    assert flag.distinct_values == 2
    assert flag.support == 2


def test_detector_ignores_a_constant_target():
    from jdsl_harness.compiler import normalize_all
    # same index every episode: nothing varies -> not a residual selection
    episodes = normalize_all(_episode("ep_0", 0) + _episode("ep_1", 0))
    assert detect_residual_candidates(episodes) == []


def test_detector_ignores_a_coincidence_trap():
    from jdsl_harness.compiler import normalize_all
    # the trap literal equals a real element but never varies -> no flag
    episodes = normalize_all(
        _episode("ep_0", 0, trap="ord-a") + _episode("ep_1", 0, trap="ord-a"))
    assert detect_residual_candidates(episodes) == []


# -- through the compile report (world-driven) ----------------------------------

def _flags(world) -> list[dict]:
    return compile_behavior(world.generate_episodes(3, capture_id="p34"),
                            name="p34").report()["residual_candidates"]


def test_report_flags_fire_on_w1():
    flags = _flags(WorldW1(seed=7))
    assert len(flags) == 1
    assert flags[0]["tool"] == "get_order"
    assert flags[0]["argument"] == "order_id"
    assert flags[0]["list_root"] == "orders"
    assert flags[0]["index_ref"] == "$selected_index"


def test_report_flags_absent_on_w0_and_trap():
    assert _flags(WorldW0(seed=7)) == []
    assert _flags(WorldW0(seed=7, coincidence_trap=True)) == []


def test_report_flags_fire_on_world_b():
    """World B is an independent domain; its varying ticket choice must flag too."""
    flags = _flags(WorldB(seed=7))
    slots = {(f["tool"], f["argument"]) for f in flags}
    assert ("open_ticket", "ticket_id") in slots
    assert all(f["list_root"] == "tickets.items" for f in flags)


# -- analysis is report-only: the IR is unchanged -------------------------------

def test_flags_do_not_change_the_compiled_ir():
    """P34 emits nothing: every dynamic `$` ref in the compiled IR is attributable
    to the lineage the pipeline already had, not to the detector. (W1's dynamic ref
    is not new — it comes from the `orders[$selected_index].id` lineage; P34 only
    *reports* the same pattern for cases lineage cannot yet turn into a ref.)"""
    episodes = WorldW1(seed=7).generate_episodes(3, capture_id="p34")
    result = compile_behavior(episodes, name="p34")
    assert result.residual_flags  # something was flagged...

    # refs that lineage already established, per (tool, argument)
    lineage_refs = {
        (step.index, step.logical_tool, arg): path
        for ep in result.normalized for step in ep.steps
        for arg, path in step.arg_lineage.items() if path
    }
    for node in result.compiled.ir.walk():
        if not isinstance(node, IRAction):
            continue
        for arg, spec in node.arguments.items():
            if isinstance(spec, dict) and "ref" in spec and "$selected_index" in spec["ref"]:
                # the ref must already exist in lineage — the detector added nothing
                assert any(
                    path == spec["ref"] and tool == node.tool and a == arg
                    for (_i, tool, a), path in lineage_refs.items()
                ), f"detector introduced a ref {spec['ref']} not present in lineage"

    # and the detector is pure: repeating it yields the same flags, same IR shape
    from jdsl_harness.compiler.residual_infer import detect_residual_candidates
    again = detect_residual_candidates(result.normalized)
    assert [f.to_dict() for f in again] == [f.to_dict() for f in result.residual_flags]


# -- positional arg selection --------------------------------------------------

def _positional_episodes():
    """Tool calls delivered positionally: the pipeline stores them as `_arg0`,
    so the detector must not skip a positional selection (B06 required test)."""
    from jdsl.trace import ListTraceSink, TraceEvent, segment_episodes
    from jdsl_harness.compiler import normalize_all

    values = [{"id": "ord-a"}, {"id": "ord-b"}, {"id": "ord-c"}]

    def _list_orders(customer_id):
        return values

    def _read_item(order_id):
        return {"id": order_id}

    sink = ListTraceSink()
    for i, chosen in enumerate([0, 1, 2]):
        root("r").do(seq(
            store(act(_list_orders, customer_id=ref("c")), "orders"),
            store(act(_read_item, ref(f"orders[{chosen}].id")), "order"),
        )).run(trace_sink=sink, model=FakeModel(str(chosen)), episode_id=f"ep_{i}",
               capture_id="cap_pos", c="c")
        sink.events.append(TraceEvent.new(
            kind="environment.verdict", actor="environment", capture_id="cap_pos",
            episode_id=f"ep_{i}", payload={"verdict": "success"}))
    return normalize_all(segment_episodes(sink.events))


def test_positional_arg_selection_is_flagged_with_its_slot_name():
    """A positional selection arrives as `_arg0` (P12). It is the same residual
    decision as a keyword one and must be reported under that exact slot name, so
    the staticizer can rewrite it without inventing a keyword."""
    episodes = _positional_episodes()
    assert any("_arg0" in step.arguments for ep in episodes for step in ep.steps)
    flags = detect_residual_candidates(episodes)
    assert len(flags) == 1
    flag = flags[0]
    assert flag.tool == "_read_item"
    assert flag.argument == "_arg0"
    assert flag.list_root == "orders"
    assert "$selected_index" in flag.path_template
