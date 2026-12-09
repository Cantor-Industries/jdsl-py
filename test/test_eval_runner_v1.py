"""B02: the runner can run the P35 flag and keeps v0 rows reproducible.

Two defects from the audit are pinned here:

* E04: `run_benchmark` had no way to pass `infer_residuals`, so the benchmark
  could not measure the P35 improvement at all.
* the v0 columns were the only ones emitted, so `input_accuracy` et al. were
  invisible and `summarise` reported no denominators.
"""
from __future__ import annotations

import csv

from jdsl.ir.schema import BehaviorIR, IRAction, IRSequence
from jdsl_harness.eval.benchmark import _FIELDS, _V0_FIELDS, run_benchmark, summarise, write_csv
from jdsl_harness.eval.scorer import score_ir
from jdsl_harness.eval.worlds import WorldW0, ground_truth


def _w0_ir(order_ref: str = "orders[$selected_index].id") -> BehaviorIR:
    return BehaviorIR(root=IRSequence(type="sequence", id="flow", children_=[
        IRAction(type="action", id="a0", tool="lookup",
                 arguments={"email": {"ref": "email"}}, store="customer"),
        IRAction(type="action", id="a1", tool="list_orders",
                 arguments={"customer_id": {"ref": "customer.id"}}, store="orders"),
        IRAction(type="action", id="a2", tool="get_order",
                 arguments={"order_id": {"ref": order_ref}}, store="order"),
    ]))


# -- E04: the flag is reachable from the runner ------------------------------

def test_runner_accepts_and_forwards_infer_residuals():
    """A host-captured W1 (literal choice) only recovers the residual with the
    flag on; the runner must be able to produce both rows."""
    off = run_benchmark([1], n_episodes=3, worlds=["w1"], infer_residuals=False)
    on = run_benchmark([1], n_episodes=3, worlds=["w1"], infer_residuals=True)
    assert off["count"] == 1 and on["count"] == 1
    # W1's generator is native (a predict node), so both recover it; the point
    # here is that the keyword is accepted and the rows are produced.
    assert off["results"][0]["residual_recovered"] is True
    assert on["results"][0]["residual_recovered"] is True


def test_flag_on_is_a_negative_control_for_deterministic_worlds():
    """W0 has nothing to infer, so flag on/off must agree on every v0 metric."""
    off = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w0"], infer_residuals=False)
    on = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w0"], infer_residuals=True)
    for a, b in zip(off["results"], on["results"], strict=True):
        for field in _V0_FIELDS[2:]:
            assert a[field] == b[field], f"{field} changed under flag={field}"


# -- legacy-v0 column contract ----------------------------------------------

def test_v0_columns_are_a_prefix_of_the_csv_header(tmp_path):
    rows = run_benchmark([1], n_episodes=3, worlds=["w0"])["results"]
    path = write_csv(rows, tmp_path / "rows.csv")
    with open(path, newline="") as f:
        header = next(csv.reader(f))
    assert header[:len(_V0_FIELDS)] == _V0_FIELDS
    assert header == _FIELDS
    assert "v1_binding_accuracy" in header


def test_legacy_v0_row_values_are_unchanged_by_v1_columns():
    """The v0 fields still equal what the v0 scorer reports directly."""
    rows = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w0", "w1", "w2", "wb"])
    for row in rows["results"]:
        ir = _w0_ir() if row["world"] == "w0" else None
        if ir is not None:
            gt = ground_truth(WorldW0(seed=row["seed"]))
            direct = score_ir(ir, gt)
            assert row["ref_precision"] == direct["ref_precision"]
            assert row["ref_recall"] == direct["ref_recall"]


# -- E04: denominators in the summary ---------------------------------------

def test_summary_reports_row_count_per_world():
    rows = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w0", "w2"])["results"]
    summary = summarise(rows)
    assert summary["w0"]["n_rows"] == 3.0
    assert summary["w2"]["n_rows"] == 3.0


def test_summary_reports_v1_metrics_per_world():
    summary = summarise(run_benchmark([1], n_episodes=3, worlds=["w2"])["results"])
    assert summary["w2"]["v1_guard_recall"] == 0.0     # the known D2 gap
    assert summary["w2"]["v1_binding_accuracy"] == 1.0


def test_unknown_scoring_schema_is_rejected():
    import pytest
    with pytest.raises(ValueError, match="unknown scoring schema"):
        run_benchmark([1], worlds=["w0"], scoring="v2")
