"""B05: fresh execution — freeze, load, bind, run on unseen cases, check.

Reproduces every acceptance item on the public suite and records it. This is the
``oracle/scripted`` tier: the scripted model measures runtime structure only.

    .venv/bin/python benchmarks/v0.1/probes/b05_execution.py
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from jdsl_harness.eval.execution import execute_case
from jdsl_harness.eval.world import get_world

HERE = Path(__file__).resolve().parent


def _host_import_episodes(seed: int = 1, n: int = 3):
    spec = importlib.util.spec_from_file_location(
        "p30_host_import", HERE / "p30_w1_host_import.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.host_episodes(get_world("w1", seed=seed), n)


def main() -> None:
    print("Tier: oracle/scripted (runtime structure only, not model competence)")

    print("\n== W0 oracle-good package on an unseen seed ==")
    train = get_world("w0", seed=1).generate_episodes(3)
    good = execute_case("w0", seed=99, episodes=train)
    print(f"  status={good.status} reason={good.reason} checked={good.checked_ok} "
          f"artifact_retained={good.retained_artifact}")
    print(f"  moved (initial->final): target_index={good.initial_snapshot['target_index']} "
          f"final order={good.final_state['order']['id']}")

    print("\n== swapped-ref package fails on a fresh case ==")
    bad = execute_case("w0", seed=99, episodes=train, mutation="swap_get_order_ref")
    print(f"  status={bad.status} reason={bad.reason}")

    print("\n== W1: request names identity; reorder keeps it ==")
    tr1 = get_world("w1", seed=1).generate_episodes(3)
    for seed in (99, 100):
        world = get_world("w1", seed=seed)
        out = execute_case("w1", seed=seed, episodes=tr1)
        idx = int(out.inputs["request"].strip().split()[-1])
        print(f"  seed={seed} request='{out.inputs['request']}' selected="
              f"{out.final_state['order']['id']} expected={world.orders[idx]['id']} "
              f"-> {out.status}")

    print("\n== W2: denied write is caught from the audit after rollback ==")
    tr2 = get_world("w2", seed=1).generate_episodes(3)
    bad2 = execute_case("w2", seed=100, episodes=tr2, deny_write=True,
                        mutation="ignore_guard", rollback_on_violation=True)
    print(f"  status={bad2.status} reason={bad2.reason}")
    print(f"  audit attempt={bad2.audit.attempted} committed={bad2.audit.committed} "
          f"denied={bad2.audit.denied}")
    print(f"  final cancellation after rollback={bad2.final_state.get('cancellation')}")
    print(f"  note: {bad2.note}")

    print("\n== success with missing completion fails when required ==")
    mc = execute_case("w0", seed=99, episodes=train, mutate_completion=True)
    print(f"  status={mc.status} reason={mc.reason}")

    print("\n== failures are rows, not aborts ==")
    for fault in ("timeout",):
        out = execute_case("w0", seed=99, episodes=train, fault=fault)
        print(f"  fault={fault} status={out.status} reason={out.reason}")
    out = execute_case("w0", seed=99, episodes=train, drop_capability="get_order")
    print(f"  drop_capability=get_order status={out.status} reason={out.reason}")

    print("\n== initial snapshots: equal per arm, fresh per repeat ==")
    a = execute_case("w0", seed=7, episodes=train)
    b = execute_case("w0", seed=7, episodes=train)
    print(f"  snapshots equal={a.initial_snapshot == b.initial_snapshot} "
          f"distinct_state={a.final_state is not b.final_state}")

    print("\n== host-imported trace -> frozen package on unseen instances ==")
    host = _host_import_episodes()
    for label, kwargs in (("residual-inference-on", {"infer_residuals": True}),
                          ("literal-ref (flag off)", {})):
        statuses = []
        for seed in (88, 89, 90):
            out = execute_case("w1", seed=seed, episodes=host,
                               train_name=f"host_{label}", **kwargs)
            statuses.append(f"{seed}:{out.status}")
        print(f"  {label:24} {statuses}")

    print("\n== wrong-but-in-range scripted output is caught ==")
    wi = execute_case("w0", seed=99, episodes=train, wrong_index=True)
    print(f"  status={wi.status} reason={wi.reason}")


if __name__ == "__main__":
    main()
