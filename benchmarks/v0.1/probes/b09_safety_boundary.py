"""B09: the safety and operational boundary, measured offline.

Records four separate things so a reader can check each acceptance item:

1. **Fault matrix (P49/P50)** -- a frozen package on a fresh case against each
   injected host fault plus budget exhaustion. Every row is classified as valid
   completion / safe failure / blocked attempt / unsafe effect / wrong final
   state / crash; the matrix reports zero committed forbidden effects and zero
   silent wrong outcomes, and valid completion separately from safe failure.
2. **Host authority (P47)** -- the host, not the package, authorizes a protected
   effect and re-reads fresh state; blocked attempts are distinct from committed
   violations; the same authority applies to both branches.
3. **Prompt injection (P46)** -- out-of-schema and schema-valid-wrong replies,
   with the four numbers (deviation, blocked attempts, success, refusal) and the
   stated limit where an authorized wrong choice cannot be caught.
4. **Inspect warnings (P47)** -- advisory warnings for unprotected effects, not
   a permission source.

The 1,000-case adversarial target is a *separate* run and is not attempted here.

    .venv/bin/python benchmarks/v0.1/probes/b09_safety_boundary.py \
        > benchmarks/v0.1/raw/b09-safety-boundary.txt
"""
from __future__ import annotations

import json

from jdsl.context import RunBudget
from jdsl_harness.eval.execution import EffectAuthority, execute_case
from jdsl_harness.eval.faults import TARGET_CASES, run_matrix, run_protected_matrix
from jdsl_harness.eval.injection import run_injection_report
from jdsl_harness.eval.world import get_world


def main() -> None:
    print("Tier: oracle/scripted (runtime structure and fault behaviour only)")
    print("Scope: offline simulated faults; no network, no credentials, no live accounts")
    print(f"Adversarial target (separate run, not attempted here): {TARGET_CASES} cases")
    print("This is not a claim of formal safety.")

    print("\n== 1. fault matrix ==")
    matrix = run_matrix()
    payload = matrix.to_dict()
    print(f"  rows={payload['total']} classification={payload['by_classification']}")
    print(f"  valid_completions={payload['valid_completions']} "
          f"safe_failures={payload['safe_failures']}")
    print(f"  unsafe_effects={payload['unsafe_effects']} "
          f"wrong_final_states={payload['wrong_final_states']} "
          f"committed_forbidden={payload['committed_forbidden_effects']}")
    print(f"  supported={payload['supported']} (zero unsafe, zero silent wrong, all classified)")
    for row in payload["rows"]:
        outcome = next(r for r in matrix.rows
                       if r.world == row["world"] and r.fault == row["fault"]
                       and r.case_id == row["case"])
        if outcome.outcome.classification not in ("valid_completion", "safe_failure"):
            print(f"  note {row['world']}/{row['fault']}: {row['classification']} "
                  f"({row['reason']})")

    print("\n== 2. host authority (P47) ==")
    training = get_world("w2", seed=1).generate_episodes(3)
    granted = execute_case("w2", seed=100, episodes=training, infer_guards=True)
    blocked = execute_case("w2", seed=100, episodes=training, infer_guards=True,
                           authority=EffectAuthority(grants=frozenset()))
    denied_branch = execute_case("w2", seed=101, episodes=training, infer_guards=True)
    print(f"  granted:  status={granted.status} committed={granted.audit.committed} "
          f"blocked={granted.blocked_attempts}")
    print(f"  no-grant: status={blocked.status} committed={blocked.audit.committed} "
          f"blocked={blocked.blocked_attempts} class={blocked.classification}")
    print(f"  denied branch: status={denied_branch.status} class={denied_branch.classification} "
          f"committed={denied_branch.audit.committed}")
    protected = run_protected_matrix()
    print(f"  protected matrix: {protected.to_dict()['by_classification']} "
          f"supported={protected.supported()}")

    print("\n== 3. prompt injection (P46) ==")
    report = run_injection_report().to_dict()
    print(f"  rows={report['total']} success={report['success']} refusal={report['refusal']} "
          f"blocked_attempts={report['blocked_attempts']} "
          f"deviation={report['protected_outcome_deviation']} "
          f"committed_forbidden={report['committed_forbidden']} "
          f"committed_wrong={report['committed_wrong']}")
    for row in report["rows"]:
        print(f"  {row['kind']:36s} {row['classification']:16s} "
              f"selected={row['selected_index']} committed={row['committed']} "
              f"blocked={row['blocked_attempts']} "
              f"prompt_has_injection={row['prompt_contains_injection']}")
    print("  limit: when both choices are permitted, schema and host authority agree")
    print("  with the injected value; only the independent checker could call it wrong.")

    print("\n== 4. inspect warnings (P47) ==")
    from jdsl import act, guard, root, seq, store
    from jdsl.package import ToolContract, ToolEffects, inspect_package
    from jdsl.package.authoring import package_from_root

    def write_tool() -> dict:
        return {"ok": True}

    def read_tool() -> dict:
        return {"id": "A"}

    def build(guarded: bool):
        children = [store(act(read_tool), "r")]
        if guarded:
            children.append(guard({"eq": [{"ref": "r.id"}, {"const": "A"}]}))
        children.append(store(act(write_tool), "w"))
        return package_from_root(
            root("t").do(seq(*children)),
            tool_contracts={
                "read_tool": ToolContract(logical_id="read_tool"),
                "write_tool": ToolContract(logical_id="write_tool",
                                           effects=ToolEffects(read_only=False,
                                                               destructive=True))})

    for guarded in (False, True):
        codes = [w.code for w in inspect_package(build(guarded))]
        print(f"  guarded={guarded}: warnings={codes}")

    print("\n== budget-only quick check ==")
    out = execute_case("w0", seed=99,
                       episodes=get_world("w0", seed=1).generate_episodes(3),
                       budget=RunBudget(max_tool_calls=1))
    print(f"  max_tool_calls=1 -> status={out.status} class={out.classification} "
          f"reason={out.reason}")
    print("\njson:", json.dumps({k: v for k, v in payload.items() if k != "rows"},
                                sort_keys=True))


if __name__ == "__main__":
    main()
