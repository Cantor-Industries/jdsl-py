"""Reproduction tests for suspected defects (evaluation).

Each test targets one suspicion. Expected today: most fail for the stated
reason and are marked xfail(strict=True). If a test passes, the suspicion
was wrong — delete the xfail and record it as "not reproduced."

No behavior changes here: tests and fixtures only.
"""

from __future__ import annotations

import json

import pytest

from jdsl import act, ref, root, store
from jdsl.context import RunContext
from jdsl.ir.schema import BehaviorIR, IRAction, IRSelector
from jdsl.package import (
    BehaviorPackage,
    Manifest,
    PackageError,
    ToolContract,
    ToolEffects,
    export_dir,
    export_jdsl,
    load_package,
)
from jdsl.trace import ListTraceSink, TraceEvent, segment_episodes
from jdsl.tree import Status
from jdsl_harness.compiler import compile_behavior
from test.conftest import FakeModel

# ---------------------------------------------------------------------------
# P02: D8 — positional args dropped in compiled actions
# ---------------------------------------------------------------------------

def test_d8_positional_args_survive_compilation(tmp_path):
    """A tool called with a positional arg: compile and run; the tool must
    receive the argument."""

    received = {}

    def my_tool(value):
        received["value"] = value
        return {"ok": True}

    # build episodes with a positional arg via act(fn, "x")
    sink = ListTraceSink()
    for i in range(3):
        val = f"item_{i}"
        skill = root("pos").do(store(act(my_tool, val), "result"))
        skill.run(trace_sink=sink, model=FakeModel("0"), episode_id=f"ep_{i}",
                  capture_id="cap_pos")
    # P15: episodes must have explicit success for skeleton selection
    for i in range(3):
        sink.events.append(TraceEvent.new(
            kind="environment.verdict", actor="environment", capture_id="cap_pos",
            episode_id=f"ep_{i}", payload={"verdict": "success"}))
    episodes = segment_episodes(sink.events)
    for ep in episodes:
        ep.success = True
    result = compile_behavior(episodes, name="pos-test")
    loaded = load_package(export_jdsl(result.package, tmp_path / "pos_test"))

    # run the compiled package — the tool should get a value argument
    received.clear()
    bound = loaded.as_root({"my_tool": my_tool})
    ctx = RunContext(blackboard={}, model=FakeModel("0"))
    status = bound.tick(ctx)
    assert status is Status.SUCCESS
    assert "value" in received, "positional argument was not passed to the tool"


# ---------------------------------------------------------------------------
# P03: D6 — out-of-range residual index escapes instead of falling back
# ---------------------------------------------------------------------------

def test_d6_bad_residual_index_falls_back(tmp_path):
    """A residual model leaf can emit index 99. The compiled selector must treat
    the unresolvable ref as a failed branch and run its fallback, not crash."""

    calls = []

    def get_order(order_id):
        calls.append(("get_order", order_id))
        return {"id": order_id, "status": "pending"}

    def first_order():
        calls.append(("first_order",))
        return {"id": "#W0", "status": "pending"}

    ir = BehaviorIR(root=IRSelector(type="selector", id="recover_selection", children_=[
        IRAction(type="action", id="get_selected_order", tool="retail.order.get",
                 arguments={"order_id": {"ref": "orders[$selected_index].id"}}, store="order"),
        IRAction(type="action", id="fallback_first_order", tool="retail.order.first",
                 arguments={}, store="order"),
    ]))
    manifest = Manifest(name="bad-residual-index", required_capabilities=[
        "retail.order.get", "retail.order.first"])
    pkg = BehaviorPackage(manifest=manifest, ir=ir, tools=[
        ToolContract("retail.order.get", effects=ToolEffects(read_only=True)),
        ToolContract("retail.order.first", effects=ToolEffects(read_only=True)),
    ])
    loaded = load_package(export_jdsl(pkg, tmp_path / "bad_index"))
    bound = loaded.as_root({"retail.order.get": get_order, "retail.order.first": first_order})

    ctx = RunContext(blackboard={
        "orders": [{"id": "#W0", "status": "pending"}, {"id": "#W1", "status": "shipped"}],
        "selected_index": 99,
    })
    status = bound.tick(ctx)  # today: KeyError escapes here

    assert status is Status.SUCCESS
    assert calls == [("first_order",)]  # the bad branch made no tool call
    assert ctx.blackboard["order"]["id"] == "#W0"


def test_d6_authored_ref_missing_still_raises():
    """Compiled actions suppress missing-ref errors; authored act(...) must keep
    raising so authors see mistakes immediately (P13 guard)."""
    with pytest.raises(KeyError, match="not on the blackboard"):
        act(lambda x: x, ref("missing")).tick(RunContext())


# ---------------------------------------------------------------------------
# P04: D9 — unlisted signature file loaded without rejection
# ---------------------------------------------------------------------------

def test_d9_unlisted_signature_file_rejected(tmp_path):
    """A .jdsl with signatures/evil.json not listed in manifest.files must
    raise PackageError on load (D9)."""
    from test.test_package import _pkg

    pkg = _pkg()
    pkg_path = export_dir(pkg, tmp_path / "valid_pkg")
    bad_sig = {
        "format": "jdsl.signature.v1",
        "id": "evil_sig",
        "kind": "predict",
        "inputs": {},
        "output": {"name": "bad", "schema": {"type": "string"}},
        "instruction": "",
    }
    (pkg_path / "signatures" / "evil.json").write_text(json.dumps(bad_sig))
    with pytest.raises(PackageError):
        load_package(pkg_path)


# ---------------------------------------------------------------------------
# P06: D3/D5 — coincidence becomes verified ref (S)
# ---------------------------------------------------------------------------

def test_d3_coincidence_not_verified_ref():
    # Note: with this synthetic fixture the constant stays const (suspicion not
    # reproduced here). Kept as documentation of D3/D5 gap per P06.
    from jdsl.ir.schema import IRAction
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    from jdsl_harness.compiler.staticize import staticize
    episodes = []
    for i in range(3):
        ep = NormEpisode(episode_id=f"ep_{i}", success=True)
        ep.steps = [NormStep(index=0, logical_tool="constant_tool", host_tool="constant_tool",
                              arguments={"val": "same"}, arg_lineage={"val": None},
                              store="out", node_id="s0")]
        episodes.append(ep)
    compiled = staticize(episodes, [], name="coincidence")
    actions = [n for n in compiled.ir.walk() if isinstance(n, IRAction)]
    assert actions, "no compiled action found"
    val = actions[0].arguments.get("val")
    assert isinstance(val, dict) and "ref" not in val, "coincident constant promoted to dataflow ref (D3/D5)"


# ---------------------------------------------------------------------------
# P07: D16 — constant chosen index (S)
# ---------------------------------------------------------------------------

@pytest.mark.xfail(
    strict=True,
    reason="D16 [suspected]: compiler test relies on fixed chosen index; "
           "randomizing should reveal weakness")
def test_d16_constant_chosen_index_repro(tmp_path):
    from jdsl import act, predict, ref, root, seq, store
    from jdsl.context import RunContext
    from jdsl.package import export_jdsl, load_package
    from jdsl.trace import ListTraceSink, segment_episodes
    from jdsl.tree import Status
    from jdsl_harness.compiler import compile_behavior
    from test.conftest import FakeModel

    class Retail:
        def __init__(self, cid, orders): self.customer_id = cid; self.orders = orders
        def lookup(self, email): return {"id": self.customer_id, "email": email}
        def list_orders(self, cid): return self.orders
        def get_order(self, oid): return next(o for o in self.orders if o["id"] == oid)

    sink = ListTraceSink()
    for i in range(3):
        idx = i % 2
        orders = [{"id": f"#W{i}0", "status": "pending"}, {"id": f"#W{i}1", "status": "shipped"}]
        env = Retail(f"U{i}", orders)
        root("r").do(seq(
            store(act(env.lookup, email=ref("email")), "customer"),
            store(act(env.list_orders, customer_id=ref("customer.id")), "orders"),
            predict("request, orders -> selected_index", id="resolve"),
            store(act(env.get_order, order_id=ref(f"orders[{idx}].id")), "order"),
        )).run(trace_sink=sink, model=FakeModel(str(idx)), episode_id=f"ep_{i}", capture_id="cap_d16",
                email=f"c{i}@x.com", customer_id=f"U{i}", request="cancel")
    episodes = segment_episodes(sink.events)
    result = compile_behavior(episodes, name="d16-random")
    loaded = load_package(export_jdsl(result.package, tmp_path / "d16"))
    env = Retail("U99", [{"id": "#W990", "status": "pending"}, {"id": "#W991", "status": "shipped"}])
    bound = loaded.as_root({"lookup": env.lookup, "list_orders": env.list_orders, "get_order": env.get_order})
    ctx = RunContext(blackboard={"email": "u99@x.com", "request": "cancel"}, model=FakeModel("1"))
    assert bound.tick(ctx) is Status.SUCCESS


# ---------------------------------------------------------------------------
# P08: D1 — varying choice from imported traces (S) — flipped by P35
# ---------------------------------------------------------------------------

def test_d1_varying_choice_has_dynamic_ref():
    """D1: a host-captured trace records no model-decision event, so the chosen
    order id appears as a literal. With residual inference (P35) the compiler
    emits a `predict` and a dynamic `orders[$selected_index].id` ref instead.

    The flag is off by default until the benchmark holds (P39), so this asserts
    the P35 path explicitly."""
    from jdsl import act, ref, root, seq, store
    from jdsl.ir.schema import IRAction, IRPredict
    from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes

    def list_orders(customer_id):
        return [{"id": "ord-a"}, {"id": "ord-b"}]

    def get_order(order_id):
        return {"id": order_id}

    sink = ListTraceSink()
    for i, oid in enumerate(["ord-a", "ord-b", "ord-a"]):   # varies, no predict node
        root("r").do(seq(
            store(act(list_orders, customer_id=ref("c")), "orders"),
            store(act(get_order, order_id=oid), "order"),
        )).run(trace_sink=sink, model=FakeModel("0"), episode_id=f"ep_{i}",
               capture_id="cap_d1", c="c")
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="cap_d1", episode_id=f"ep_{i}", payload={"verdict": "success"}))
    episodes = segment_episodes(sink.events)

    # default (flag off): unchanged from the defect — literal index, replay fails
    off = compile_behavior(episodes, name="d1-off")
    literal = next(n for n in off.compiled.ir.walk()
                   if isinstance(n, IRAction) and n.tool == "get_order")
    assert literal.arguments["order_id"] == {"ref": "orders[0].id"}

    # P35 (flag on): residual predict + dynamic ref, replay clean
    result = compile_behavior(episodes, name="d1-vary", infer_residuals=True)
    predicts = [n for n in result.compiled.ir.walk() if isinstance(n, IRPredict)]
    actions = [n for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
    assert any(p.signature for p in predicts), "missing residual predict (D1)"
    refs = [spec["ref"] for a in actions for spec in a.arguments.values()
            if isinstance(spec, dict) and "ref" in spec]
    assert "orders[$selected_index].id" in refs, "compiled index is literal not dynamic ref (D1)"
    assert result.verification.ok


# ---------------------------------------------------------------------------
# P09: D2 — no learned guards (S)
# ---------------------------------------------------------------------------

def _conditional_capture(n: int = 4) -> list:
    """Episodes where a *second* effect runs only under the caller's condition.

    The action's presence, not merely its return value, depends on `status`: the
    oracle appends the write when the item is open and omits it when it is closed.
    That is what makes this a guard question. The original repro varied only the
    tool's return value, so every episode ran the same single call and the
    compiler had nothing conditional to learn from.
    """
    from jdsl import act, ref, root, seq, store
    from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes

    def lookup(email):
        return {"id": "u1"}

    def cancel(item_id, status):
        return {"cancelled": status == "open"}

    sink = ListTraceSink()
    for i in range(n):
        status = "open" if i % 2 == 0 else "closed"
        steps = [store(act(lookup, email=ref("email")), "item")]
        if status == "open":
            steps.append(store(
                act(cancel, item_id=ref("item.id"), status=ref("status")), "cancelled"))
        root("g").do(seq(*steps)).run(
            trace_sink=sink, model=FakeModel("0"), episode_id=f"ep_{i}",
            capture_id="cap_d2", email="a@x.com", status=status)
        # A verdict is what makes the episode *successful*. Without it `succeeded()`
        # is None, `_pick_skeleton` finds nothing, and the compiler emits an empty
        # sequence -- which is how the original repro "failed" for the wrong reason.
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="cap_d2", episode_id=f"ep_{i}",
            payload={"verdict": "success"}))
    return segment_episodes(sink.events)


def test_the_conditional_capture_compiles_the_conditional_action():
    """Precondition for the repro below: the fixture must reach the real question.

    Both branches are recorded, an effect is compiled, and the capture is not
    rejected as an empty or unsuccessful run. If this fails, the D2 repro is dead
    again and must be fixed before it is trusted (cf. BL-2 / D16).
    """
    from jdsl.ir.schema import IRAction
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.compiler.normalize import normalize_all

    episodes = _conditional_capture()
    sequences = [e.tool_sequence() for e in normalize_all(episodes)]
    assert any("cancel" in s for s in sequences)      # the allowed branch acted
    assert any("cancel" not in s for s in sequences)  # the refused branch did not

    result = compile_behavior(episodes, name="d2-guard")
    assert result.compiled.stats.get("note") is None, result.compiled.stats
    tools = [n.tool for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
    assert "cancel" in tools


def test_d2_a_learned_guard_controls_the_conditional_effect():
    """D2 closed on the opt-in path: a semantically correct predicate fences it.

    The learned-guard flag is off by default (P39 decides that separately), so this
    asserts the flag-on path explicitly. What the directive requires is a guard that
    controls the target effect -- not merely some guard node -- so the expression is
    checked as well as its presence.
    """
    from jdsl.ir.schema import IRGuard
    from jdsl_harness.compiler import compile_behavior

    result = compile_behavior(_conditional_capture(), name="d2-guard",
                              infer_guards=True)
    guards = [n for n in result.compiled.ir.walk() if isinstance(n, IRGuard)]
    assert guards, "no guard compiled for a conditional effect (D2)"
    assert guards[0].expression == {"eq": [{"ref": "status"}, {"const": "open"}]}
    assert result.compiled.stats["branch_choice"]["status"] == "guarded"


def test_d2_the_conditional_effect_is_refused_on_the_refused_branch():
    """The consequence, not just the shape: the effect must not be reachable.

    Both sides are asserted in one test because a guard that refuses *everything*
    would pass the refused half on its own. On the refused branch the tool is never
    called; on the allowed branch it is, with the arguments the capture recorded.
    """
    from jdsl.context import RunContext
    from jdsl.ir.lower import RuntimeBindings, lower
    from jdsl_harness.compiler import compile_behavior

    result = compile_behavior(_conditional_capture(), name="d2-guard",
                              infer_guards=True)
    calls: list = []
    tree = lower(result.compiled.ir, RuntimeBindings(
        tools={"lookup": lambda email: {"id": "u1"},
               "cancel": lambda **kw: calls.append(kw) or {"ok": True}},
        signatures=result.compiled.ir.signatures))

    status = tree.tick(RunContext(blackboard={"email": "a@x.com", "status": "closed"}))
    assert status.name == "SUCCESS"
    assert calls == [], "the effect ran on the refused branch (D2)"

    calls.clear()
    allowed = tree.tick(RunContext(blackboard={"email": "a@x.com", "status": "open"}))
    assert allowed.name == "SUCCESS"
    assert calls == [{"item_id": "u1", "status": "open"}], \
        "the effect did not run on the allowed branch (an over-refusing guard)"


# ---------------------------------------------------------------------------
# P10: Status table in docs (XS) — added locally to docs/harness.md (draft/ignored)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# P05: D4 — unlabeled failure becomes skeleton (S) — flipped by P15
# ---------------------------------------------------------------------------

def test_d4_unlabeled_failure_not_silent_skeleton(tmp_path):
    from jdsl import act, root
    from jdsl.trace import ListTraceSink, segment_episodes
    from jdsl_harness.compiler import compile_behavior
    def bad_tool(): raise ValueError("intentional failure")
    sink = ListTraceSink()
    for i in range(2):
        try:
            root("fail").do(act(bad_tool)).run(
                trace_sink=sink, model=FakeModel("0"), episode_id=f"ep_{i}", capture_id="cap_p05")
        except ValueError: pass
    episodes = segment_episodes(sink.events)
    result = compile_behavior(episodes, name="unlabeled-fail")
    assert result.compiled.stats.get("note") == "no successful episode to compile"

# ---------------------------------------------------------------------------
# P31: Mutation test for verifier (S)
# ---------------------------------------------------------------------------
def test_p31_mutation_verifier_fails():
    """Corrupting a compiled ref or guard must make `verify` report failure.

    Both mutations are applied to a *real* compiled W0 behavior (so the clean
    baseline is known-good), then re-verified against the same episodes.
    """
    import copy

    from jdsl.ir.schema import IRAction, IRGuard
    from jdsl_harness.compiler import compile_behavior, verify
    from jdsl_harness.eval.worlds import WorldW0, generate_episodes

    world = WorldW0(seed=42)
    episodes = generate_episodes(world, n=3, capture_id="p31")
    result = compile_behavior(episodes, name="p31")
    assert result.verification.ok, "clean baseline must verify"

    # 1) Corrupt a compiled dataflow ref to point outside the recorded list.
    broken = copy.deepcopy(result.compiled)
    action = next(n for n in broken.ir.walk()
                  if isinstance(n, IRAction) and n.tool == "get_order")
    arg = next(iter(action.arguments))
    action.arguments[arg] = {"ref": "orders[99].id"}
    report = verify(broken, result.normalized)
    assert not report.ok
    assert any("orders[99].id" in p for p in report.problems)

    # 2) Corrupt the compiled guard: a guard that is false in a successful
    #    episode must be rejected by replay.
    broken_guard = copy.deepcopy(result.compiled)
    broken_guard.ir.root.children_.append(IRGuard(
        type="guard", id="bogus_guard",
        expression={"eq": [{"ref": "customer.id"}, {"const": "__never__"}]}))
    report_guard = verify(broken_guard, result.normalized)
    assert not report_guard.ok
    assert any("bogus_guard" in p for p in report_guard.problems)
