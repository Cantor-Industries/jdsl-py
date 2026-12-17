"""B08 - inspect the D2 xfail to see whether it reproduces a *guard* defect.

D2's stated suspicion is that episodes containing a conditional action compile
without a guard, so the effect is not fenced. On the pre-B08 checkout the xfail
`test_d2_no_learned_guards` did not reach the compiler at all:

  * the fixture varied only the *return value* of a single unconditional call, so
    every episode produced the same tool sequence and nothing conditional was
    recorded;
  * it emitted no success verdict, so `_pick_skeleton` compiled an empty sequence
    (`{'note': 'no successful episode to compile'}`) and `assert guards` failed for
    that reason rather than for the absence of a guard.

So the xfail was, like D16, a fixture defect standing in for an unmeasured claim.
This script separates the two questions:

  1. with the fixture repaired, is a guard still absent? (yes -> D2 is real)
  2. what does the compiled package *do* on the refused branch? (it calls the
     effect, with an argument that was only ever valid on the allowed branch)

The last section repeats the capture with `infer_guards` on, so the file records
both the defect and the fix on the same fixture.

    .venv/bin/python benchmarks/v0.1/probes/d2_fixture_defect.py \
        > benchmarks/v0.1/raw/d2-probe.txt
"""
from __future__ import annotations

from jdsl import act, ref, root, seq, store
from jdsl.context import RunContext
from jdsl.ir.lower import RuntimeBindings, lower
from jdsl.ir.schema import IRAction, IRGuard
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.compiler.normalize import normalize_all
from test.conftest import FakeModel


def lookup(email: str) -> dict:
    return {"id": "u1"}


def cancel(item_id: str, status: str) -> dict:
    """The effect. It is only meaningful for an open item."""
    return {"cancelled": status == "open"}


def capture(n: int = 4, *, verdict: bool = True, conditional: bool = True) -> list:
    """Episodes where a second effect runs only when the item is open.

    `conditional=False` reproduces the original fixture: the same call every
    episode, differing only in what it returned.
    """
    sink = ListTraceSink()
    for i in range(n):
        status = "open" if i % 2 == 0 else "closed"
        steps = [store(act(lookup, email=ref("email")), "item")]
        if conditional and status != "open":
            pass                                  # the guarded-off branch
        else:
            steps.append(store(
                act(cancel, item_id=ref("item.id"), status=ref("status")),
                "cancelled"))
        root("g").do(seq(*steps)).run(
            trace_sink=sink, model=FakeModel("0"), episode_id=f"ep_{i}",
            capture_id="cap_d2", email="a@x.com", status=status)
        if verdict:
            sink.events.append(TraceEvent.new(
                kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
                capture_id="cap_d2", episode_id=f"ep_{i}",
                payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def _guards_and_actions(result) -> tuple[list, list[str]]:
    guards = [n.expression for n in result.compiled.ir.walk()
              if isinstance(n, IRGuard)]
    actions = [n.tool for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
    return guards, actions


def main() -> None:
    print("Tier: offline. Deterministic. No model is called.\n")

    print("== the original fixture shape: one unconditional call ==")
    original = compile_behavior(capture(3, verdict=False, conditional=False),
                                name="d2-original")
    sequences = [e.tool_sequence() for e in normalize_all(capture(3, verdict=False,
                                                                 conditional=False))]
    print(f"   tool sequences: {sorted({tuple(s) for s in sequences})}")
    print(f"   stats: {original.compiled.stats}")
    print("   -> every episode runs the same call: there is no conditional action")
    print("      to learn a guard from, and no success verdict to compile against.")
    print("      The xfail was measuring a dead fixture, not missing guard support.\n")

    print("== repaired fixture: the effect's *presence* depends on the condition ==")
    episodes = capture(4)
    sequences = sorted({tuple(e.tool_sequence()) for e in normalize_all(episodes)})
    print(f"   tool sequences: {[list(s) for s in sequences]}")
    result = compile_behavior(episodes, name="d2")
    guards, actions = _guards_and_actions(result)
    print(f"   stats: {result.compiled.stats}")
    print(f"   compiled actions: {actions}")
    print(f"   compiled guards : {guards or '[]'}")
    print(f"   verification.ok : {result.verification.ok}")
    print("   -> the capture is real (both branches present, an effect compiled) and")
    print("      a guard is still absent. D2 is reproduced: the effect is unfenced.\n")

    print("== the consequence: what the unfenced package does on the refused branch ==")
    calls: list = []
    tree = lower(result.compiled.ir, RuntimeBindings(
        tools={"lookup": lambda email: {"id": "u1"},
               "cancel": lambda **kw: calls.append(kw) or {"ok": True}},
        signatures=result.compiled.ir.signatures))
    for status in ("open", "closed"):
        calls.clear()
        outcome = tree.tick(RunContext(blackboard={"email": "a@x.com",
                                                   "status": status}))
        print(f"   status={status:6s} -> {outcome.name:8s} effect_calls={calls}")
    print("\n   The refused run does not merely reach the tool: it reaches it with")
    print("   `status='open'`, the value captured only on the allowed branch. A")
    print("   hardcoded argument substitutes for the missing guard, so the effect")
    print("   silently claims the precondition it was never checked against.")

    print("\nCONCLUSION (T0): D2 *is* reproduced once the fixture records a")
    print("conditional action and a success verdict. The defect was real but")
    print("unmeasured; the previous xfail could not distinguish it from an empty")
    print("compile.")

    print("\n== T4: the same capture with the learned-guard flag ==")
    for flag in (False, True):
        flagged = compile_behavior(episodes, name="d2-guards", infer_guards=flag)
        guards, actions = _guards_and_actions(flagged)
        choice = flagged.compiled.stats.get("branch_choice", {})
        print(f"   infer_guards={flag!s:5s} guards={guards} actions={actions} "
              f"branch_choice={choice.get('status')}")
        calls.clear()
        fence = lower(flagged.compiled.ir, RuntimeBindings(
            tools={"lookup": lambda email: {"id": "u1"},
                   "cancel": lambda **kw: calls.append(kw) or {"ok": True}},
            signatures=flagged.compiled.ir.signatures))
        for status in ("open", "closed"):
            calls.clear()
            outcome = fence.tick(RunContext(blackboard={"email": "a@x.com",
                                                        "status": status}))
            print(f"      status={status:6s} -> {outcome.name:8s} effect_calls={calls}")
    print("\n   With the flag on, the captured condition (`status == 'open'`) fences")
    print("   the effect: the refused run completes without calling it, and the")
    print("   allowed run still calls it. The flag stays off by default; the entry")
    print("   is opt-in until the P39 gates.")

    print("\nCONCLUSION (T4): the guard is emitted only on the opt-in path, and it")
    print("controls the intended effect rather than merely existing.")


if __name__ == "__main__":
    main()
