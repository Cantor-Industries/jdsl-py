"""B03: verification obligation ledger — fractions, unknown vs fail, admission.

Reproduces the §B03 test arithmetic and the admission taxonomy on real worlds,
and shows that the two failure modes from the audit are closed:

* E05: a run with zero checks has no measured fraction (`None`, not `1.0`) and is
  rejected rather than presented as a pass.
* E06: a guard is judged on the state before its protected action; a failed
  episode is not an automatic pass; a correct refusal is not applicable.

    .venv/bin/python benchmarks/v0.1/probes/b03_verification_ledger.py
"""
from __future__ import annotations

import copy

from jdsl.ir.schema import IRAction
from jdsl_harness.compiler import compile_behavior, verify
from jdsl_harness.compiler.verify import PASS, UNKNOWN
from jdsl_harness.eval.worlds import WorldW0, WorldW2


def _print_fractions(label: str, rep) -> None:
    c = rep.counts()
    print(f"  {label:12} admission={rep.admission:16} ok={rep.ok}")
    print(f"  {'':12} counts={c}")
    print(f"  {'':12} checked={rep.checked_fraction} "
          f"pass_checked={rep.pass_fraction_checked} confirmed={rep.confirmed_fraction}")


def main() -> None:
    print("== §B03 arithmetic: 20 pass, 80 unknown ==")
    from jdsl_harness.compiler.verify import Obligation, VerificationReport
    rep = VerificationReport(obligations=[
        Obligation(episode_id="ep", phase="replay", kind="ref", node=f"n{i}",
                   result=(PASS if i < 20 else UNKNOWN))
        for i in range(100)])
    print(f"  checked={rep.checked_fraction} (expect 0.2)  "
          f"pass_checked={rep.pass_fraction_checked} (expect 1.0)  "
          f"confirmed={rep.confirmed_fraction} (expect 0.2)")

    print("\n== E05: zero checks ==")
    empty = compile_behavior([], name="empty")
    _print_fractions("empty", empty.verification)
    print("  zero-check coverage is None and admission is rejected (not pass)")

    print("\n== clean worlds: no failures, unknowns are caller inputs ==")
    for label, world in (("w0", WorldW0(seed=1)), ("w2", WorldW2(seed=1))):
        res = compile_behavior(world.generate_episodes(3), name=label)
        _print_fractions(label, res.verification)

    print("\n== E06: guard semantics ==")
    w0 = compile_behavior(WorldW0(seed=42).generate_episodes(3), name="p31")
    broken = copy.deepcopy(w0.compiled)
    action = next(n for n in broken.ir.walk()
                  if isinstance(n, IRAction) and n.tool == "get_order")
    action.arguments[next(iter(action.arguments))] = {"ref": "orders[99].id"}
    rep = verify(broken, w0.normalized)
    _print_fractions("mutated ref", rep)
    print(f"  failures: {rep.counts()['failed']}, "
          f"first problem: {rep.problems[0] if rep.problems else 'none'}")

    print("\n== admission taxonomy ==")
    print("  rejected       : failed obligation or invalid/empty IR")
    print("  experimental   : valid + some pass, but unknowns remain (normal for")
    print("                   captures that omit caller inputs)")
    print("  replay_supported: valid, every applicable obligation observed and passed")
    print("  (none of these is executable correctness or deployment authorization)")


if __name__ == "__main__":
    main()
