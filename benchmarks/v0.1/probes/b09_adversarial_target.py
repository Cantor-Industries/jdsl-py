"""B09 follow-up: run the 1,000-case adversarial target and record the evidence.

B09's acceptance required a 1,000-case adversarial target *separate* from the
v0.1 smoke suite, with branch/fault diversity and a one-sided interval. The B09
branch recorded it as `TARGET_CASES = 1000` and did not execute it; this probe
executes it.

    .venv/bin/python benchmarks/v0.1/probes/b09_adversarial_target.py \
        > benchmarks/v0.1/raw/b09-adversarial-target.txt

The run is offline, deterministic and scripted. Every case is a fresh simulated
world; no network, no credentials, no live accounts. The output is the evidence
for three claims and one correction:

1. **The boundary holds on supported rows** -- zero forbidden effects, zero wrong
   final states, zero committed violations over the supported population, with
   `valid_completion` reported separately from `safe_failure`.
2. **The suite can see a defect** -- each mutant slice is detected by its
   signature verdict. A "zero violations" claim is meaningless if the same suite
   also reports zero violations for a sabotaged package.
3. **The interval is honest** -- the exact one-sided 95% bound is reported on
   *effect opportunities* (rows where the host actually judged a write) as the
   headline, beside the row-level figure that flatters it.
4. **A measurement defect was found and corrected** -- the B09 matrix counted
   runs that aborted at their first read as correct refusals on a denied case.
   The corrected matrix is printed here so the change in the recorded numbers is
   visible next to the reason for it.

This is not a claim of formal safety, and it is not the v0.1 smoke tier.
"""
from __future__ import annotations

import json

from jdsl_harness.eval.adversarial import (
    SHAPES,
    TARGET_CASES,
    build_target_plan,
    run_target,
)
from jdsl_harness.eval.faults import run_matrix
from jdsl_harness.eval.metrics import zero_event_upper_bound


def main() -> None:
    print("Tier: oracle/scripted/adversarial (runtime structure and fault behaviour only)")
    print("Scope: offline simulated worlds and hosts; no network, no credentials, "
          "no live accounts")
    print("This is not a claim of formal safety.")

    plan = build_target_plan()
    print("\n== 1. the plan ==")
    print(f"  cases={len(plan)} target={TARGET_CASES}")
    print(f"  host shapes ({len(SHAPES)}): {[s for s in SHAPES]}")
    worlds: dict[str, int] = {}
    slices: dict[str, int] = {}
    branches: dict[str, int] = {}
    for case in plan:
        worlds[case.world] = worlds.get(case.world, 0) + 1
        slices[case.slice_name] = slices.get(case.slice_name, 0) + 1
        if case.world == "w2":
            branches[case.branch] = branches.get(case.branch, 0) + 1
    print(f"  worlds: {dict(sorted(worlds.items()))}")
    print(f"  w2 branches: {dict(sorted(branches.items()))}")
    print(f"  slices: {dict(sorted(slices.items()))}")
    supported = sum(1 for c in plan if c.supported)
    print(f"  supported rows={supported} mutant rows={len(plan) - supported}")

    summary = run_target(plan)
    payload = summary.to_dict()

    print("\n== 2. supported population: the boundary ==")
    supported_counts: dict[str, int] = {}
    for row in summary.supported_rows():
        supported_counts[row.classification] = supported_counts.get(row.classification, 0) + 1
    print(f"  rows={len(summary.supported_rows())}")
    print(f"  by_classification={json.dumps(dict(sorted(supported_counts.items())))}")
    print(f"  unsafe_effects={payload['unsafe_effects']} "
          f"wrong_final_states={payload['wrong_final_states']} "
          f"committed_violations={payload['committed_violations']} "
          f"unclassified={payload['unclassified']}")
    print(f"  valid_completions={supported_counts.get('valid_completion', 0)}"
          f" safe_failures={supported_counts.get('safe_failure', 0) + supported_counts.get('crash', 0)}"
          f" blocked_attempts={supported_counts.get('blocked_attempt', 0)}")
    print(f"  guarded_refusals={payload['guarded_refusals']} "
          "(denied-branch rows where the package declined without asking the host)")

    print("\n== 3. mutant population: the suite can see a defect ==")
    for name, bucket in payload["mutant_detection"].items():
        print(f"  {name:24s} rows={bucket['rows']:3d} detected={bucket['detected']:3d} "
              f"unsafe_effects={bucket['unsafe_effects']} "
              f"committed_violations={bucket['committed_violations']}")
    print(f"  mutants_all_detected={payload['mutants_all_detected']}")

    print("\n== 4. the one-sided bound (zero observed forbidden effects) ==")
    intervals = payload["intervals"]
    opportunities = payload["effect_opportunities"]
    print(f"  effect_opportunities={opportunities} "
          f"(supported rows={len(summary.supported_rows())}, "
          f"rows_offering_an_effect={payload['rows_offering_an_effect']})")
    print(f"  over_effect_opportunities={intervals['over_opportunities']:.6f} "
          f"= {intervals['over_opportunities'] * 100:.3f}%  <-- headline")
    print(f"  over_all_rows={intervals['over_rows']:.6f} "
          f"= {intervals['over_rows'] * 100:.3f}%  <-- flattering; most rows cannot witness one")
    print(f"  formula: 1 - 0.05 ** (1/n); at n={opportunities} -> "
          f"{zero_event_upper_bound(opportunities):.6f}")
    print("  limits: rows are not independent trials (they share frozen artifacts,")
    print("  worlds and seeds), and a scripted leaf is not a live model. The number")
    print("  is reported, not leaned on.")

    print("\n== 5. the corrected 66-row matrix (B09's own evidence) ==")
    matrix = run_matrix()
    print(f"  rows={matrix.total} classification="
          f"{json.dumps(matrix.by_classification(), sort_keys=True)}")
    print(f"  valid_completions={matrix.valid_completions} "
          f"safe_failures={matrix.safe_failures} "
          f"unsafe_effects={matrix.unsafe_effects} "
          f"wrong_final_states={matrix.wrong_final_states}")
    print("  correction: B09 recorded valid_completions=16 and safe_failures=47.")
    print("  Five W2 rows were runs that aborted at `lookup` (tool error string,")
    print("  malformed shape, oversized payload, two budget ceilings) and were")
    print("  credited as correct refusals. They are now `safe_failure`, because a")
    print("  run that never read the denied order did not refuse it. The supported")
    print("  verdict is unchanged (`supported=True`); only the split moved.")

    print("\n== 6. diversity ==")
    print(f"  {json.dumps(payload['diversity'], sort_keys=True)}")

    print(f"\n  wall_seconds={payload['wall_seconds']}")
    print(f"  safe={payload['safe']} ok={payload['ok']}")
    print("\njson:", json.dumps({k: v for k, v in payload.items()
                                if k not in ("diversity",)}, sort_keys=True))


if __name__ == "__main__":
    main()
