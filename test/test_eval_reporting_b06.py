"""B06: per-world and per-capture-tier reporting, with experimental flags."""
from __future__ import annotations

import csv

from jdsl_harness.eval.benchmark import (
    _B06_FIELDS,
    _FIELDS,
    _V0_FIELDS,
    run_benchmark,
    summarise,
    summarise_by_flag,
    summarise_by_tier,
    write_csv,
)


def test_rows_carry_tier_and_flag_columns():
    result = run_benchmark([1], n_episodes=3, worlds=["w0", "w3", "wn"])
    for row in result["results"]:
        # a *native* world (it records a model-decision event) is labelled as such
        assert row["capture_tier"] == "native"
        assert row["infer_residuals"] is False
    assert set(_B06_FIELDS) <= set(_FIELDS)


def test_rows_label_a_host_imported_capture_as_host():
    """The tier column must reflect the *capture*, not be hard-coded: a world whose
    episodes carry no model-decision event is a host-import capture and is labelled
    separately so its metrics cannot blend with a native world's."""
    from jdsl_harness.eval.worlds import WorldW1

    host_episodes = {
        1: _host_w1_episodes(WorldW1(seed=1)),
    }
    result = run_benchmark([1], n_episodes=3, worlds=["w1"],
                           episodes_by_seed=host_episodes)
    row = result["results"][0]
    assert row["capture_tier"] == "host_import"
    assert row["world"] == "w1"
    # and the native baseline for the same world is still labelled native
    native = run_benchmark([1], n_episodes=3, worlds=["w1"])["results"][0]
    assert native["capture_tier"] == "native"


def _host_w1_episodes(world) -> list:
    """W1's tools over a host capture: literal chosen id, no predict event (D1).

    Built through the real record importer, so the events genuinely carry a host
    source rather than the runtime's own ``jdsl`` source.
    """
    from jdsl.trace.replay import segment_episodes
    from jdsl_harness.adapters.import_jsonl import import_records
    from jdsl_harness.eval.worlds import residual_choice

    events = []
    for i in range(3):
        chosen = residual_choice(world, i)
        records = [
            {"tool": "lookup", "arguments": {"email": f"c{i}@x.com"},
             "result": world.lookup(f"c{i}@x.com")},
            {"tool": "list_orders", "arguments": {"customer_id": world.customer_id},
             "result": world.list_orders(world.customer_id)},
            {"tool": "get_order", "arguments": {"order_id": world.orders[chosen]["id"]},
             "result": world.get_order(world.orders[chosen]["id"])},
        ]
        events += import_records(records, capture_id="w1_host", episode_id=f"ep_{i}",
                                 host="claude-code", adapter="claude-code",
                                 outcome={"verdict": "success"})
    return segment_episodes(events)


def test_v0_columns_remain_a_strict_prefix_with_b06_columns(tmp_path):
    result = run_benchmark([1], n_episodes=3, worlds=["w0"])
    path = write_csv(result["results"], tmp_path / "out.csv")
    with open(path) as f:
        header = next(csv.reader(f))
    assert header[:len(_V0_FIELDS)] == _V0_FIELDS
    assert header == _FIELDS
    assert "capture_tier" in header


def test_summarise_does_not_try_to_average_labels():
    rows = run_benchmark([1, 2], n_episodes=3, worlds=["w0", "w3"])["results"]
    summary = summarise(rows)
    for _world, metrics in summary.items():
        assert "capture_tier" not in metrics
        assert metrics["n_rows"] == 2.0


def test_summarise_by_tier_splits_each_world():
    rows = run_benchmark([1], n_episodes=3, worlds=["w0", "w3", "wn"])["results"]
    by_tier = summarise_by_tier(rows)
    assert set(by_tier) == {"w0", "w3", "wn"}
    for world in by_tier:
        assert "native" in by_tier[world]


def test_flag_off_and_on_both_run_and_are_labelled_per_row():
    """The experimental flag must be exercised both ways and labelled per row.

    For *native* W1 the trace already carries a decision event, so the flag is an
    honest no-op there (the residual is present either way). The flag's effect is
    on host-import captures, measured in B05 / the host-import probe. We assert
    the labelling and that neither arm crashes, not a fabricated difference.
    """
    off = run_benchmark([1], n_episodes=3, worlds=["w1"], infer_residuals=False)
    on = run_benchmark([1], n_episodes=3, worlds=["w1"], infer_residuals=True)
    assert off["results"][0]["infer_residuals"] is False
    assert on["results"][0]["infer_residuals"] is True
    # native W1 recovers the residual with or without the flag (no regression)
    assert off["results"][0]["compile_ok"] and on["results"][0]["compile_ok"]
    assert off["results"][0]["v1_residual_recall"] == on["results"][0]["v1_residual_recall"]


def test_flag_report_splits_off_and_on_on_a_host_capture():
    """On a host capture the flag is *not* a no-op: it turns the baked literal
    index into a dynamic ``$selected_index`` selection.

    Two honest limitations are reported, not hidden: (1) the generic record
    importer carries no store names, so the recovered ref roots are
    ``lookup_out_0``/``list_orders_out_1`` and v1 ref-recall is 0 on this tier in
    *both* arms; (2) the residual is named ``infer_*``, not the world's planted
    ``resolve_target`` signature, so ``residual_recall`` also stays 0 (B07). The
    flag report still keeps the two arms apart, and the emitted-ref change is
    measured directly on the IR.
    """
    from jdsl.ir.schema import IRAction
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.worlds import WorldW1

    host = {1: _host_w1_episodes(WorldW1(seed=1))}
    off = run_benchmark([1], n_episodes=3, worlds=["w1"],
                        episodes_by_seed=host, infer_residuals=False)
    on = run_benchmark([1], n_episodes=3, worlds=["w1"],
                       episodes_by_seed=host, infer_residuals=True)
    assert off["results"][0]["capture_tier"] == "host_import"
    assert on["results"][0]["capture_tier"] == "host_import"
    report = summarise_by_flag(off["results"] + on["results"])
    assert set(report["w1"]["host_import"]) == {"off", "on"}
    # the flag report keeps the two arms distinct (no blended average)
    assert (report["w1"]["host_import"]["off"]["v1_residual_recall"]
            == report["w1"]["host_import"]["on"]["v1_residual_recall"] == 0.0)

    def ref_of(ir) -> str:
        node = next(n for n in ir.walk()
                    if isinstance(n, IRAction) and n.tool == "get_order")
        return node.arguments["order_id"]["ref"]

    host_eps = host[1]
    off_ir = compile_behavior(host_eps, name="h", infer_residuals=False).compiled.ir
    on_ir = compile_behavior(host_eps, name="h", infer_residuals=True).compiled.ir
    assert "[$selected_index]" not in ref_of(off_ir)   # baked literal index
    assert "[$selected_index]" in ref_of(on_ir)        # dynamic selection


def test_w3_costs_precision_that_w0_does_not():
    """The ambient noise must actually tax *precision*: W3 emits one coincidental
    ref (the decoy) that W0 never does, so its ref precision is lower while recall
    stays perfect. (The blended structural rate divides by all emitted structure,
    so it is not comparable across worlds with different call counts.)"""
    rows = {r["world"]: r for r in
            run_benchmark([1, 2], n_episodes=3, worlds=["w0", "w3"])["results"]}
    assert rows["w3"]["v1_ref_precision"] < rows["w0"]["v1_ref_precision"]
    assert rows["w3"]["v1_ref_recall"] == rows["w0"]["v1_ref_recall"] == 1.0
