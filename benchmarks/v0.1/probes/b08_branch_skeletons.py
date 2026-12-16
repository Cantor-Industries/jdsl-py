"""B08 T2: divergent successful trajectories are explicit, not a modal guess.

Two defects are measured together:

* the staticizer picked a single modal successful tool sequence, so a minority
  observed branch silently disappeared from the package;
* when two sequences tied, the winner depended on episode order.

The repair keeps one sequence as before. A prefix-extension capture (two observed
sequences where the shorter is a prefix of the longer) is compiled as an explicit
two-branch plan: shared actions once, branch-specific actions once in a stable
order, branch support recorded, and the branch choice reported as unresolved until
evidence-backed guards exist (P38/T4). Any other divergence is rejected with a
note. One action never runs during this probe; compilation is offline.

    .venv/bin/python benchmarks/v0.1/probes/b08_branch_skeletons.py \
        > benchmarks/v0.1/raw/b08-branch-skeletons.txt
"""
from __future__ import annotations

from jdsl import act, ref, root, seq, store
from jdsl.ir.schema import IRAction, IRGuard
from jdsl.package.export import package_digest
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.world import get_world


def observe(seed: str) -> dict:
    return {"id": f"r-{seed}", "seed": seed}


def apply(record_id: str) -> dict:
    return {"applied": record_id}


def audit(record_id: str) -> dict:
    return {"audited": record_id}


_STORES = {"observe": "record", "apply": "applied", "audit": "audited"}


def _capture(specs: list[tuple[str, tuple[str, ...]]]) -> list:
    sink = ListTraceSink()
    for episode_id, tools in specs:
        steps = []
        for tool in tools:
            if tool == "observe":
                steps.append(store(act(observe, seed=ref("seed")), _STORES[tool]))
            elif tool == "apply":
                steps.append(store(act(apply, record_id=ref("record.id")), _STORES[tool]))
            elif tool == "audit":
                steps.append(store(act(audit, record_id=ref("record.id")), _STORES[tool]))
            else:
                raise AssertionError(f"unknown fixture tool {tool!r}")
        root("flow").do(seq(*steps)).run(
            trace_sink=sink, model=None, episode_id=episode_id,
            capture_id="cap-branches", seed=episode_id)
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="cap-branches", episode_id=episode_id,
            payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def _summary(result) -> tuple[list[str], list[dict], str, int]:
    actions = [n.tool for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
    guards = [n for n in result.compiled.ir.walk() if isinstance(n, IRGuard)]
    branches = result.compiled.stats.get("branches", [])
    return actions, branches, result.compiled.stats.get("note", ""), len(guards)


def main() -> None:
    print("Tier: offline. Deterministic. No model is called.\n")

    specs = [
        ("ep_a", ("observe",)),
        ("ep_b", ("observe", "apply")),
        ("ep_c", ("observe",)),
        ("ep_d", ("observe", "apply")),
    ]
    episodes = _capture(specs)
    forward = compile_behavior(episodes, name="branches")
    reversed_ = compile_behavior(list(reversed(episodes)), name="branches")
    actions, branches, note, guards = _summary(forward)
    print("== two observed prefix-compatible branches (2 episodes each) ==")
    print(f"   actions fwd/rev : {_summary(forward)[0]} / {_summary(reversed_)[0]}")
    print(f"   ir identical    : {forward.compiled.ir.to_dict() == reversed_.compiled.ir.to_dict()}")
    print(f"   stats identical : {forward.compiled.stats == reversed_.compiled.stats}")
    print(f"   digest identical: {package_digest(forward.package) == package_digest(reversed_.package)}")
    print(f"   shared actions  : {forward.compiled.stats['shared_actions']}")
    for branch in branches:
        print(f"   branch {branch['tool_sequence']}: support={branch['support']} "
              f"branch_actions={branch['branch_actions']} "
              f"completion={branch['expected_completion']}")
    print(f"   branch_choice   : {forward.compiled.stats['branch_choice']}")
    print(f"   guards emitted  : {guards} (T2 does not invent a predicate)\n")

    print("== W2 n=4: tied capture, previously compiled by whichever episode came first ==")
    w2 = get_world("w2", 1).generate_episodes(4)
    w2_forward = compile_behavior(w2, name="w2-branches")
    w2_reversed = compile_behavior(list(reversed(w2)), name="w2-branches")
    for label, result in (("forward", w2_forward), ("reversed", w2_reversed)):
        actions, branches, note, guards = _summary(result)
        support = [b["support"] for b in branches]
        print(f"   {label:8s} actions={actions} support={support} "
              f"choice={result.compiled.stats['branch_choice']['status']} "
              f"ok={result.verification.ok}")
    print(f"   ir identical: {w2_forward.compiled.ir.to_dict() == w2_reversed.compiled.ir.to_dict()}\n")

    print("== majority short branch no longer drops the observed branch action ==")
    majority = _capture([
        ("ep_0", ("observe",)),
        ("ep_1", ("observe",)),
        ("ep_2", ("observe",)),
        ("ep_3", ("observe",)),
        ("ep_4", ("observe", "apply")),
    ])
    for label, batch in (("forward", majority), ("reversed", list(reversed(majority)))):
        result = compile_behavior(batch, name="majority")
        actions, branches, note, guards = _summary(result)
        print(f"   {label:8s} actions={actions} support={[b['support'] for b in branches]}")
    print()

    print("== non-prefix divergence is rejected rather than modal-guessed ==")
    divergent = _capture([
        ("ep_a", ("observe", "apply")),
        ("ep_b", ("observe", "audit")),
    ])
    for label, batch in (("forward", divergent), ("reversed", list(reversed(divergent)))):
        result = compile_behavior(batch, name="divergent")
        actions, branches, note, guards = _summary(result)
        print(f"   {label:8s} actions={actions} note={note!r}")
        print(f"            divergent_sequences={result.compiled.stats['divergent_sequences']} "
              f"verification_ok={result.verification.ok} admission={result.verification.admission}")
    print()


if __name__ == "__main__":
    main()
