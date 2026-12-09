"""B02: legacy-v0 vs v1 structural recovery scoring, on identical compiles.

Reproduces the audit findings the v1 scorer addresses (E01–E04) and records the
side-by-side numbers for seeds 1–3, n=3, all four worlds. Offline and
deterministic; writes nothing outside stdout.

Key checks
----------
* E01: swap two refs between consumer arguments -> v0 keeps precision/recall at
  1.0 (same path set), v1 reports edge FP/FN > 0.
* E02: v0's `input_accuracy` was a literal 1.0 with no denominator; v1 reports a
  measured numerator/denominator.
* E03: a guard or model leaf in a world with no such truth escapes v0
  (`guard_recovered=None`), but v1 reports `guard_fp` / `residual_fp`, so
  `structural_spurious_rate` rises.
* E04: `run_benchmark` now accepts `infer_residuals` and emits v1 columns plus
  per-world `n_rows`.
"""
from __future__ import annotations

from jdsl.ir.schema import (
    BehaviorIR,
    IRAction,
    IRGuard,
    IRSequence,
)
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.benchmark import _FIELDS, _V0_FIELDS, run_benchmark, summarise
from jdsl_harness.eval.scorer import score_ir
from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1
from jdsl_harness.eval.worlds import WorldW0, WorldW2


def _ir(*children):
    return BehaviorIR(root=IRSequence(type="sequence", id="root", children_=list(children)))


def _act(node_id, tool, store, **args):
    return IRAction(type="action", id=node_id, tool=tool, arguments=dict(args), store=store)


def _ref(path):
    return {"ref": path}


def _w0_policy(order_ref="orders[$selected_index].id"):
    return _ir(
        _act("a0", "lookup", "customer", email=_ref("email")),
        _act("a1", "list_orders", "orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", "order", order_id=_ref(order_ref)),
    )


def main() -> None:
    print("== E01: ref swapped between consumer arguments ==")
    gt0 = WorldW0(seed=1).ground_truth()
    truth0 = ground_truth_v1(WorldW0(seed=1))
    correct = _w0_policy()
    swapped = _ir(
        _act("a0", "lookup", "customer", email=_ref("customer.id")),
        _act("a1", "list_orders", "orders", customer_id=_ref("orders[$selected_index].id")),
        _act("a2", "get_order", "order", order_id=_ref("email")),
    )
    for label, ir in (("correct", correct), ("swapped", swapped)):
        v0 = score_ir(ir, gt0)
        v1 = score_ir_v1(ir, truth0)
        print(f"  {label:8} v0 precision={v0['ref_precision']:.2f} recall={v0['ref_recall']:.2f}"
              f" | v1 tp={v1['ref_tp']} fp={v1['ref_fp']} fn={v1['ref_fn']}"
              f" precision={v1['ref_precision']} recall={v1['ref_recall']}")
    print("  => v0 cannot see the swap; v1 collapses to 0.")

    print("\n== E02: input accuracy is measured, not literal ==")
    frozen = _ir(
        _act("a0", "lookup", "customer", email={"const": "c0@x.com"}),
        _act("a1", "list_orders", "orders", customer_id=_ref("customer.id")),
        _act("a2", "get_order", "order", order_id=_ref("orders[$selected_index].id")),
    )
    v1 = score_ir_v1(frozen, truth0)
    print(f"  constant in an input slot: input_tp={v1['input_tp']} input_fn={v1['input_fn']}"
          f" accuracy={v1['input_accuracy']} denominator={v1['input_denominator']}")

    print("\n== E03: no-truth constructs become false positives ==")
    stray_guard = _ir(
        _act("a0", "lookup", "customer", email=_ref("email")),
        _act("a1", "list_orders", "orders", customer_id=_ref("customer.id")),
        IRGuard(type="guard", id="g",
                expression={"eq": [{"ref": "status"}, {"const": "pending"}]}),
        _act("a2", "get_order", "order", order_id=_ref("orders[$selected_index].id")),
    )
    v0 = score_ir(stray_guard, gt0)
    v1 = score_ir_v1(stray_guard, truth0)
    print(f"  guard in a no-guard world: v0 guard_recovered not scored,"
          f" spurious_rate={v0['spurious_rate']:.3f}"
          f" | v1 guard_fp={v1['guard_fp']}"
          f" ref_spurious={v1['ref_spurious_rate']:.3f}"
          f" structural={v1['structural_spurious_rate']:.3f}")

    print("\n== E04: runner flags, v1 columns, denominators ==")
    print(f"  v0 columns ({len(_V0_FIELDS)}): {_V0_FIELDS}")
    print(f"  all columns ({len(_FIELDS)}): {_FIELDS}")
    off = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w1"], infer_residuals=False)
    on = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w1"], infer_residuals=True)
    print(f"  w1 flag off: residual_recovered={[r['residual_recovered'] for r in off['results']]}")
    print(f"  w1 flag on : residual_recovered={[r['residual_recovered'] for r in on['results']]}")

    print("\n== v1 rows: seeds 1-3, n=3, all worlds ==")
    rows = run_benchmark([1, 2, 3], n_episodes=3, worlds=["w0", "w1", "w2", "wb"])["results"]
    for row in rows:
        print(f"  {row['world']} seed={row['seed']}"
              f" v0(ref {row['ref_precision']:.2f}/{row['ref_recall']:.2f})"
              f" v1(ref {row['v1_ref_precision']}/{row['v1_ref_recall']}"
              f" bind={row['v1_binding_accuracy']}"
              f" struct_spur={row['v1_structural_spurious_rate']:.3f}"
              f" guard_recall={row['v1_guard_recall']}"
              f" resid_recall={row['v1_residual_recall']})")
    print("\n  summary n_rows per world:",
          {w: v["n_rows"] for w, v in summarise(rows).items()})

    print("\n== W2 guard gap is unchanged (D2) ==")
    w2 = WorldW2(seed=1)
    compiled = compile_behavior(w2.generate_episodes(3), name="w2")
    v1 = score_ir_v1(compiled.compiled.ir, ground_truth_v1(w2))
    print(f"  guard_recall={v1['guard_recall']} guard_denominator={v1['guard_denominator']}"
          f" guard_fn={v1['guard_fn']}  (D2 open)")


if __name__ == "__main__":
    main()
