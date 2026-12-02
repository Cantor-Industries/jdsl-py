"""P35: residual inference step 2 — emit a predict + dynamic ref.

P34 flags a varying list selection; P35 (behind `infer_residuals`, default off)
emits a residual `predict(... -> selected_index)` and rewrites the argument to a
dynamic `orders[$selected_index].id` ref. This flips D1/P08: host-captured traces
carry no model-decision event, so without inference the choice compiles to a
literal index and replay fails.
"""
from __future__ import annotations

from jdsl import act, ref, root, seq, store
from jdsl.context import RunContext
from jdsl.ir.lower import RuntimeBindings, lower
from jdsl.ir.schema import IRAction, IRPredict
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl.tree import Status
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.worlds import WorldW0, WorldW1
from test.conftest import FakeModel


def _list_orders(customer_id):
    return [{"id": "ord-a"}, {"id": "ord-b"}]


def _get_order(order_id):
    return {"id": order_id}


def _host_capture(order_ids: list[str], *, verdict: bool = True) -> list:
    """Host-style episodes: the agent picked each order_id directly — no jdsl
    predict node, so the trace records no model-decision event (D1)."""
    sink = ListTraceSink()
    for i, oid in enumerate(order_ids):
        root("r").do(seq(
            store(act(_list_orders, customer_id=ref("c")), "orders"),
            store(act(_get_order, order_id=oid), "order"),
        )).run(trace_sink=sink, model=FakeModel("0"), episode_id=f"ep_{i}", capture_id="cap_d1", c="c")
        if verdict:
            sink.events.append(TraceEvent.new(
                kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
                capture_id="cap_d1", episode_id=f"ep_{i}", payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def _ir_summary(result):
    return [
        (type(n).__name__, getattr(n, "tool", None),
         tuple(sorted((k, tuple(sorted(v.items())) if isinstance(v, dict) else v)
                      for k, v in n.arguments.items())) if isinstance(n, IRAction) else n.signature
         if isinstance(n, IRPredict) else None)
        for n in result.compiled.ir.walk()
    ]


# -- the flip: D1 / P08 --------------------------------------------------------

def test_host_capture_without_inference_is_literal_and_fails_replay():
    """Baseline (flag off): the varying choice compiles to a literal index and
    replay does not hold — this is exactly D1."""
    result = compile_behavior(_host_capture(["ord-a", "ord-b", "ord-a"]), name="d1-off")
    get_order = next(n for n in result.compiled.ir.walk()
                     if isinstance(n, IRAction) and n.tool == "_get_order")
    assert get_order.arguments["order_id"] == {"ref": "orders[0].id"}  # literal index
    assert not result.verification.ok
    assert not any(isinstance(n, IRPredict) for n in result.compiled.ir.walk())


def test_inference_emits_predict_and_dynamic_ref():
    result = compile_behavior(_host_capture(["ord-a", "ord-b", "ord-a"]), name="d1-on",
                              infer_residuals=True)
    predicts = [n for n in result.compiled.ir.walk() if isinstance(n, IRPredict)]
    assert predicts, "inference must emit a residual predict (flips P08/D1)"
    assert predicts[0].signature in result.compiled.ir.signatures

    get_order = next(n for n in result.compiled.ir.walk()
                     if isinstance(n, IRAction) and n.tool == "_get_order")
    assert get_order.arguments["order_id"] == {"ref": "orders[$selected_index].id"}
    # a dynamic ref over a model-decided index is not replayable from a host trace
    assert result.verification.ok
    assert result.compiled.stats["model_dependent_decisions"] == 1


def test_inferred_package_runs_on_a_fresh_case(tmp_path):
    """The emitted predict + dynamic ref actually drives the downstream value."""
    result = compile_behavior(_host_capture(["ord-a", "ord-b", "ord-a"]), name="d1-run",
                              infer_residuals=True)
    seen: dict[str, str] = {}

    def get_order(order_id):
        seen["order_id"] = order_id
        return {"id": order_id}

    tree = lower(result.compiled.ir, RuntimeBindings(
        tools={"_list_orders": _list_orders, "_get_order": get_order}))
    # a small model that chooses index 1 -> ord-b
    ctx = RunContext(blackboard={"c": "c"}, model=FakeModel("1"))
    assert tree.tick(ctx) is Status.SUCCESS
    assert seen["order_id"] == "ord-b"


# -- boundaries -----------------------------------------------------------------

def test_native_residual_trace_is_unchanged_by_the_flag():
    """A native predict trace already has a dynamic ref; inference must not
    double-emit. W1's IR is identical with the flag on or off."""
    episodes = WorldW1(seed=7).generate_episodes(3, capture_id="w1")
    off = compile_behavior(episodes, name="w1", infer_residuals=False)
    on = compile_behavior(episodes, name="w1", infer_residuals=True)
    assert _ir_summary(off) == _ir_summary(on)
    assert len([n for n in on.compiled.ir.walk() if isinstance(n, IRPredict)]) == 1


def test_w0_and_trap_worlds_are_unchanged_by_the_flag():
    """Negative control: a world whose target does not vary across episodes has
    nothing to infer, so the IR is identical with the flag on or off and no
    inferred (`infer_*`) predict is added."""
    for world in (WorldW0(seed=7), WorldW0(seed=7, coincidence_trap=True)):
        episodes = world.generate_episodes(3, capture_id="w0")
        off = compile_behavior(episodes, name="w0", infer_residuals=False)
        on = compile_behavior(episodes, name="w0", infer_residuals=True)
        assert _ir_summary(off) == _ir_summary(on)
        assert not any(n.id and n.id.startswith("infer_")
                       for n in on.compiled.ir.walk() if isinstance(n, IRPredict))


def test_default_is_off():
    """The flag defaults off (spec risk note): the library default does not emit."""
    import inspect
    sig = inspect.signature(compile_behavior)
    assert sig.parameters["infer_residuals"].default is False


def test_support_floor_blocks_a_two_episode_coincidence():
    """Two episodes is below the emit floor (INFER_MIN_SUPPORT); a 2-episode
    'selection' is not strong enough evidence and stays literal."""
    two = compile_behavior(_host_capture(["ord-a", "ord-b"]), name="two",
                           infer_residuals=True)
    get_order = next(n for n in two.compiled.ir.walk()
                     if isinstance(n, IRAction) and n.tool == "_get_order")
    assert get_order.arguments["order_id"] == {"ref": "orders[0].id"}
    assert not any(isinstance(n, IRPredict) for n in two.compiled.ir.walk())

    three = compile_behavior(_host_capture(["ord-a", "ord-b", "ord-a"]), name="three",
                             infer_residuals=True)
    assert any(isinstance(n, IRPredict) for n in three.compiled.ir.walk())
