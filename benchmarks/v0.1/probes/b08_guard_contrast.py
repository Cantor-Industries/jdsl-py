"""B08 T3: report-only guard contrast candidates (P37).

Exercises the contrast candidate extractor with neutral fixtures: the five
supported predicate forms (equality, membership, numeric comparison, existence,
conjunction), fault exclusion (timeout / tool error / missing trace / task
failure), alternative-success branches, correlated features with one-feature
contrastive probes in a simulated development world, authoritative policy
separation, and the W2 compile report. Nothing is emitted into IR; the learned
guard flag stays off. One action never runs during this probe; compilation and
extraction are offline.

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
              f"expr={candidate.expression} emitted={candidate.emitted}")

    conjunction = [
        _acted("a1", {"a": 1, "b": "draft"}), _acted("a2", {"a": 1, "b": "draft"}),
        _acted("a3", {"a": 1, "b": "ready"}), _acted("a4", {"a": 1, "b": "ready"}),
        _stopped("n1", {"a": 2, "b": "draft"}), _stopped("n2", {"a": 2, "b": "draft"}),
        _stopped("n3", {"a": 1, "b": "closed"}), _stopped("n4", {"a": 1, "b": "closed"}),
    ]
    candidate = extract_guard_candidate(conjunction, "commit")
    print(f"   {'conjunction':18s} status={candidate.status:11s} grammar={candidate.grammar} "
          f"expr={candidate.expression} emitted={candidate.emitted}\n")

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
    print(f"   probe_evidence={resolved.origin['probe_evidence']}\n")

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

    print("== W2 compile report (report-only, guards not emitted) ==")
    episodes = WorldW2(seed=1).generate_episodes(4)
    result = compile_behavior(episodes, name="w2-contrast")
    for entry in result.report()["guard_candidates"]:
        print(f"   {entry['tool']:12s} occ={entry['occurrence']} status={entry['status']:8s} "
              f"grammar={str(entry['grammar']):8s} pos={entry['positive_support']} "
              f"neg={entry['negative_support']} emitted={entry['emitted']}")
    cancel = next(c for c in result.report()["guard_candidates"]
                  if c["tool"] == "cancel_order")
    print(f"   cancel_order expr={cancel['expression']}")
    from jdsl.ir.schema import IRAction, IRGuard
    guards = [n for n in result.compiled.ir.walk() if isinstance(n, IRGuard)]
    requires = [a for a in result.compiled.ir.walk()
                if isinstance(a, IRAction) and a.requires]
    print(f"   IR guards={len(guards)} action.requires={len(requires)} "
          f"verification={result.verification.admission}")
    all_candidates = extract_guard_candidates(WorldW2(seed=1).generate_episodes(4))
    print(f"   raw episodes accepted, tools reported={[c.tool for c in all_candidates]}")


if __name__ == "__main__":
    main()
