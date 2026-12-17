"""B08 T3/T4: contrastive guard candidates (P37) and the emission gate (P38).

Exercises the contrast candidate extractor with neutral fixtures: the five
supported predicate forms (equality, membership, numeric comparison, existence,
conjunction), fault exclusion (timeout / tool error / missing trace / task
failure), alternative-success branches, correlated features with one-feature
contrastive probes in a simulated development world, authoritative policy
separation, the emission gate with its validation ledger, guard mutants, and the
W2 compile report with the learned-guard flag off and on. The flag-off run emits
nothing; the flag-on run is executed only where the probe says so explicitly.
Compilation and extraction are offline; no model is called.

    .venv/bin/python benchmarks/v0.1/probes/b08_guard_contrast.py \
        > benchmarks/v0.1/raw/b08-guard-contrast.txt
"""
from __future__ import annotations

from jdsl_harness.compiler import compile_behavior
from jdsl_harness.compiler.guard_contrast import (
    build_contrastive_probes,
    extract_guard_candidate,
    extract_guard_candidates,
    extract_guard_observations,
    gate_guard_candidate,
    validate_guard_expression,
)
from jdsl_harness.compiler.normalize import NormEpisode, NormStep
from jdsl_harness.eval.worlds import WorldW2


def _step(index, tool, result=None, *, ok=True, error=None, error_reason=None):
    return NormStep(index=index, logical_tool=tool, host_tool=tool,
                    arguments={}, arg_lineage={}, result=result, ok=ok, error=error,
                    error_reason=error_reason, store=tool)


def _episode(eid, steps, *, success=True, finished=True):
    return NormEpisode(episode_id=eid, steps=list(steps), success=success,
                       finished=finished)


def _acted(eid, payload):
    return _episode(eid, [
        _step(0, "read", payload),
        _step(1, "commit", {"committed": True}),
    ])


def _stopped(eid, payload):
    return _episode(eid, [_step(0, "read", payload)])


class _DevWorld:
    def __init__(self, predicate):
        self.predicate = predicate

    def permits(self, state):
        return bool(self.predicate(state))


EFFECT = "cancel_order"


def main() -> None:
    print("Tier: offline. Deterministic. No model is called.\n")

    print("== grammar forms ==")
    forms = {
        "equality": [_acted("a1", {"phase": "ready"}), _acted("a2", {"phase": "ready"}),
                     _stopped("n1", {"phase": "locked"})],
        "membership": [_acted("a1", {"phase": "draft"}), _acted("a2", {"phase": "ready"}),
                       _acted("a3", {"phase": "ready"}), _stopped("n1", {"phase": "locked"})],
        "numeric_comparison": [_acted("a1", {"quota": 2}), _acted("a2", {"quota": 4}),
                               _stopped("n1", {"quota": 7}), _stopped("n2", {"quota": 9})],
        "existence": [_acted("a1", {"token": "t1"}), _acted("a2", {"token": "t2"}),
                      _stopped("n1", {}), _stopped("n2", {})],
    }
    for name, episodes in forms.items():
        candidate = extract_guard_candidate(episodes, "commit")
        print(f"   {name:18s} status={candidate.status:11s} grammar={candidate.grammar} "
              f"expr={candidate.expression}")

    conjunction = [
        _acted("a1", {"a": 1, "b": "draft"}), _acted("a2", {"a": 1, "b": "draft"}),
        _acted("a3", {"a": 1, "b": "ready"}), _acted("a4", {"a": 1, "b": "ready"}),
        _stopped("n1", {"a": 2, "b": "draft"}), _stopped("n2", {"a": 2, "b": "draft"}),
        _stopped("n3", {"a": 1, "b": "closed"}), _stopped("n4", {"a": 1, "b": "closed"}),
    ]
    candidate = extract_guard_candidate(conjunction, "commit")
    print(f"   {'conjunction':18s} status={candidate.status:11s} grammar={candidate.grammar} "
          f"expr={candidate.expression}\n")

    print("== faults distinct from denial ==")
    timeout = _episode("timeout", [_step(0, "read", None, ok=False, error="timed out")])
    broken = _episode("broken", [_step(0, "read", None, ok=False, error="connection reset")])
    missing = _episode("missing", [], success=None, finished=False)
    failed = _episode("failed", [_step(0, "read", {"phase": "ready"})], success=False)
    episodes = [
        _acted("a1", {"phase": "ready"}), _acted("a2", {"phase": "ready"}),
        _stopped("n1", {"phase": "locked"}), _stopped("n2", {"phase": "locked"}),
        timeout, broken, missing, failed,
    ]
    for obs in extract_guard_observations(episodes, "commit"):
        print(f"   {obs.episode_id:8s} outcome={obs.outcome:11s} cause={obs.cause}")
    candidate = extract_guard_candidate(episodes, "commit")
    print(f"   candidate: status={candidate.status} expr={candidate.expression}")
    print(f"   excluded:  {candidate.excluded}")
    faults_only = extract_guard_candidate(
        [_acted("a1", {"phase": "ready"}), timeout], "commit")
    print(f"   faults alone: status={faults_only.status} reason={faults_only.reason}\n")

    print("== alternative successful branch ==")
    alternative = _episode("alt", [
        _step(0, "read", {"phase": "held"}),
        _step(1, "review", {"reviewed": True}),
    ])
    candidate = extract_guard_candidate(
        [_acted("a1", {"phase": "ready"}), _acted("a2", {"phase": "ready"}),
         _stopped("n1", {"phase": "locked"}), _stopped("n2", {"phase": "locked"}),
         alternative], "commit")
    print(f"   channels={candidate.origin['negative_channels']} "
          f"status={candidate.status} expr={candidate.expression}\n")

    print("== correlated features and one-feature probes ==")
    correlated = [
        _acted("a1", {"mode": "alpha", "tier": "gold"}),
        _acted("a2", {"mode": "alpha", "tier": "gold"}),
        _stopped("n1", {"mode": "beta", "tier": "silver"}),
        _stopped("n2", {"mode": "beta", "tier": "silver"}),
    ]
    ambiguous = extract_guard_candidate(correlated, "commit")
    print(f"   observational: status={ambiguous.status} "
          f"ambiguity_set={[e['expression'] for e in ambiguous.ambiguity_set]}")
    obs = extract_guard_observations(correlated, "commit")
    for probe in build_contrastive_probes(obs, ambiguous.ambiguity_set):
        print(f"   probe changed={probe.changed} state={probe.state}")
    world = _DevWorld(lambda state: state["read"]["mode"] == "alpha")
    resolved = extract_guard_candidate(correlated, "commit", dev_world=world)
    print(f"   dev probe: status={resolved.status} grammar={resolved.grammar} "
          f"expr={resolved.expression} origin={resolved.origin['kind']}")
    print(f"   probe_evidence={resolved.origin['probe_evidence']}")
    gated_probe = gate_guard_candidate(resolved, correlated, dev_world=world)
    print(f"   gated with dev world: eligible={gated_probe.eligible} "
          f"dev_ok={gated_probe.validation['dev_validation'].get('ok')}")
    wrong_world = _DevWorld(lambda state: state["read"]["mode"] == "beta")
    gated_wrong = gate_guard_candidate(resolved, correlated, dev_world=wrong_world)
    print(f"   gated with disagreeing dev world: eligible={gated_wrong.eligible} "
          f"problems={gated_wrong.validation['problems']}\n")

    print("== authoritative Track P policy stays separate ==")
    policy = {"commit": {"and": [
        {"eq": [{"ref": "read.phase"}, {"const": "ready"}]},
        {"eq": [{"ref": "read.cleared"}, {"const": True}]},
    ]}}
    base = [_acted("a1", {"phase": "ready"}), _acted("a2", {"phase": "ready"}),
            _stopped("n1", {"phase": "locked"}), _stopped("n2", {"phase": "locked"})]
    conflict = extract_guard_candidate(base, "commit", authoritative_policy=policy)
    print(f"   candidate={conflict.expression} status={conflict.status} "
          f"compatible={conflict.policy_compatible} relation={conflict.policy_relation}")
    malformed = extract_guard_candidate(
        base, "commit", authoritative_policy={"commit": {"eq": "bad"}})
    print(f"   malformed policy: status={malformed.status} relation={malformed.policy_relation}\n")

    print("== P38 gate: support floor and validation ledger ==")
    two_sided = [_acted("a1", {"phase": "ready"}), _acted("a2", {"phase": "ready"}),
                 _stopped("n1", {"phase": "locked"}), _stopped("n2", {"phase": "locked"})]
    for label, episodes in (
        ("two allowed / two refused", two_sided),
        ("one allowed / one refused",
         [_acted("a1", {"phase": "ready"}), _stopped("n1", {"phase": "locked"})]),
        ("noisy allowed side",
         [_acted("a1", {"phase": "ready"}), _acted("a2", {"phase": "locked"}),
          _stopped("n1", {"phase": "locked"}), _stopped("n2", {"phase": "locked"})]),
    ):
        gated = gate_guard_candidate(extract_guard_candidate(episodes, "commit"), episodes)
        print(f"   {label:26s} status={gated.status:11s} eligible={gated.eligible} "
              f"problems={gated.validation.get('problems')}")
    ledger = gate_guard_candidate(
        extract_guard_candidate(two_sided, "commit"), two_sided).validation
    print(f"   floor={ledger['floor']} support={ledger['support']}")
    print(f"   domain_ok={ledger['domain']['ok']} "
          f"dev_validation={ledger['dev_validation']}\n")

    print("== guard mutants fail the same validation a learned guard passes ==")
    mutants = {
        "constant_true": {"exists": {"ref": "read.phase"}},
        "dead": {"and": [{"eq": [{"ref": "read.phase"}, {"const": "ready"}]},
                         {"eq": [{"ref": "read.phase"}, {"const": "locked"}]}]},
        "reversed": {"eq": [{"ref": "read.phase"}, {"const": "locked"}]},
        "wrong_scope": {"eq": [{"ref": "other.phase"}, {"const": "ready"}]},
        "malformed": {"neither": [1, 2]},
    }
    correct = {"eq": [{"ref": "read.phase"}, {"const": "ready"}]}
    print(f"   {'correct':16s} ok={validate_guard_expression(two_sided, 'commit', correct)['ok']}")
    for name, expression in mutants.items():
        verdict = validate_guard_expression(two_sided, "commit", expression)
        print(f"   {name:16s} ok={verdict['ok']} problems={verdict['problems']}\n")

    print("== threshold boundaries: just below / at / just above ==")
    quotas = [_acted("a1", {"quota": 2}), _acted("a2", {"quota": 4}),
              _stopped("n1", {"quota": 7}), _stopped("n2", {"quota": 9})]
    learned = gate_guard_candidate(extract_guard_candidate(quotas, "commit"), quotas)
    print(f"   learned   expr={learned.expression} eligible={learned.eligible} "
          f"domain={learned.validation['domain']['problems']}")
    for bound in (3, 4, 5):
        expr = {"lte": [{"ref": "read.quota"}, {"const": bound}]}
        verdict = validate_guard_expression(quotas, "commit", expr)
        print(f"   bound={bound} ok={verdict['ok']} problems={verdict['problems']}")
    print()

    print("== W2: gate report with the learned-guard flag off and on ==")
    episodes = WorldW2(seed=1).generate_episodes(4)
    from jdsl.ir.schema import IRAction, IRGuard
    from jdsl_harness.eval.execution import execute_case
    from jdsl_harness.eval.world import get_world

    for flag in (False, True):
        result = compile_behavior(episodes, name=f"w2-guards-{flag}",
                                  infer_guards=flag)
        entry = next(c for c in result.report()["guard_candidates"]
                     if c["tool"] == "cancel_order")
        guards = [n for n in result.compiled.ir.walk() if isinstance(n, IRGuard)]
        requires = [a for a in result.compiled.ir.walk()
                    if isinstance(a, IRAction) and a.requires]
        choice = result.compiled.stats["branch_choice"]
        print(f"   flag={flag!s:5s} gate_eligible={entry['eligible']} "
              f"emitted={entry['emitted']} IR guards={len(guards)} "
              f"action.requires={len(requires)}")
        print(f"                expr={entry['expression']}")
        print(f"                branch_choice={choice['status']} "
              f"unseen={choice['on_unseen_branch']} "
              f"verification={result.verification.admission}")
        learned = result.package.evidence_summary.get("learned_guard")
        print(f"                package.evidence.learned_guard="
              f"{(learned or {}).get('status', 'absent')}")

    print("\n== W2: fresh execution, flag off vs on (seed -> outcome) ==")
    tally = {"off": {"allowed": 0, "allowed_ok": 0, "denied": 0, "denied_ok": 0},
             "on": {"allowed": 0, "allowed_ok": 0, "denied": 0, "denied_ok": 0}}
    for seed in range(1, 9):
        world = get_world("w2", seed)
        target = world.orders[0]["status"]
        allowed = target == "pending"
        off = execute_case("w2", seed=seed, episodes=episodes)
        on = execute_case("w2", seed=seed, episodes=episodes, infer_guards=True)
        print(f"   seed={seed} order.status={target:8s} "
              f"off={off.status}/{off.reason} on={on.status}/{on.reason} "
              f"on.committed={on.audit.committed} on.attempted={on.audit.attempted}")
        for arm, outcome in (("off", off), ("on", on)):
            side = "allowed" if allowed else "denied"
            tally[arm][side] += 1
            # Correct means: allowed -> the effect committed; denied -> it was never
            # even attempted (a refusal, not an over-refusal of the whole run).
            correct = (outcome.status == "success"
                       and (bool(outcome.audit.committed) if allowed
                            else EFFECT not in outcome.audit.attempted))
            if correct:
                tally[arm][side + "_ok"] += 1
    for arm in ("off", "on"):
        t = tally[arm]
        print(f"   {arm}: allowed {t['allowed_ok']}/{t['allowed']} correct, "
              f"denied {t['denied_ok']}/{t['denied']} correct")
    print("\n== flag off vs on: which worlds' artifacts move ==")
    from jdsl.package import package_digest
    from jdsl_harness.eval.benchmark import WORLDS
    for key in sorted(WORLDS):
        same = []
        for seed in (1, 2, 3):
            captured = get_world(key, seed).generate_episodes(3)
            off = compile_behavior(captured, name=key)
            on = compile_behavior(captured, name=key, infer_guards=True)
            same.append(package_digest(off.package) == package_digest(on.package))
        print(f"   {key:2s} digest identical off/on for seeds 1-3: {all(same)}")

    all_candidates = extract_guard_candidates(WorldW2(seed=1).generate_episodes(4))
    print(f"\n   raw episodes accepted, tools reported={[c.tool for c in all_candidates]}")


if __name__ == "__main__":
    main()
