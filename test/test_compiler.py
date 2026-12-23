"""End-to-end compiler pipeline (the retail end-to-end fixture).

A tiny fake retail environment produces frontier-style traces; the compiler mines
exact dataflow, fixed sequence, and the residual semantic decision, verifies by
replay, and exports a .jdsl that a separate scripted small-model instance runs. This is
package portability, not model-family portability or live model evidence.
"""

from __future__ import annotations

from jdsl import act, predict, ref, root, seq, store
from jdsl.context import RunContext
from jdsl.package import export_jdsl, load_package
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl.tree import Status
from jdsl_harness.compiler import (
    compile_behavior,
    consolidate,
    find_source,
    normalize_all,
)
from jdsl_harness.compiler.lineage import is_meaningful

# -- fake retail environment --------------------------------------------

class Retail:
    """Deterministic fake environment. Different customers/orders per episode so
    dataflow lineage is real, not coincidental."""

    def __init__(self, customer_id: str, orders: list[dict]) -> None:
        self.customer_id = customer_id
        self.orders = orders

    def lookup(self, email: str) -> dict:
        return {"id": self.customer_id, "email": email}

    def list_orders(self, customer_id: str) -> list[dict]:
        assert customer_id == self.customer_id
        return self.orders

    def get_order(self, order_id: str) -> dict:
        return next(o for o in self.orders if o["id"] == order_id)


def _teacher_skill(env: Retail):
    """The 'frontier' behavior: lookup -> list -> (choose) -> get. The teacher
    always copies the exact ids; the compiler should turn those into refs."""
    return root("cancel").do(seq(
        store(act(env.lookup, email=ref("email")), "customer"),
        store(act(env.list_orders, customer_id=ref("customer_id")), "orders"),
        predict("request, orders -> selected_index", id="resolve_target"),
        store(act(env.get_order, order_id=ref("target_order_id")), "order"),
    ))


def _capture(n: int) -> list:
    """Run the teacher n times over different data, capturing canonical traces."""
    sink = ListTraceSink()
    for i in range(n):
        cid = f"U{i}"
        # P18: vary the chosen position *and* the list order per episode so the
        # fixtures cannot pass by relying on a constant index.
        chosen = i % 2
        order_ids = [0, 1] if i % 2 == 0 else [1, 0]
        orders = [
            {"id": f"#W{i}{suffix}", "status": "pending" if pos == chosen else "shipped"}
            for pos, suffix in enumerate(order_ids)
        ]
        env = Retail(cid, orders)
        # the teacher picks the pending order; its exact id is seeded as the
        # get_order arg so lineage links orders[$selected_index].id ->
        # get_order.order_id
        from test.conftest import FakeModel
        model = FakeModel(str(chosen))
        _teacher_skill(env).run(
            trace_sink=sink, model=model, episode_id=f"ep_{i}", capture_id="cap_test",
            email=f"c{i}@x.com", customer_id=cid,
            target_order_id=f"#W{i}{order_ids[chosen]}", request="cancel my order",
        )
        # P15: the skeleton requires an explicit success verdict; a trace with no
        # verdict is unlabelled and must not be used as the modal trajectory.
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="cap_test", episode_id=f"ep_{i}", payload={"verdict": "success"}))
    return segment_episodes(sink.events)


# -- unit: lineage on real captures -------------------------------------------

def test_lineage_finds_customer_id_flow():
    episodes = _capture(1)
    norm = normalize_all(episodes)
    # list_orders.customer_id should be sourced from customer.id
    steps = {s.logical_tool: s for s in norm[0].steps}
    assert steps["list_orders"].arg_lineage["customer_id"] == "customer.id"


def test_is_meaningful_filters_trivia():
    assert is_meaningful("#W01")
    assert not is_meaningful(1)
    assert not is_meaningful(True)
    assert find_source("x", {"a": "x"}) is None  # single char, too trivial


def test_symbolic_index_is_bound_to_its_exact_candidate_collection():
    state = {
        "selected_index": 0,
        "crosswalk": {
            "result": {
                "alpha": [{"id": "R-copper-28"}],
                "items": [{"id": "R-copper-28"}],
            }
        },
    }
    assert find_source(
        "R-copper-28", state, index_producers={"selected_index": "crosswalk.result.items"},
    ) == "crosswalk.result.items[$selected_index].id"


# -- inputs vs constants ------------------------------------------------

def test_varying_unlinked_arg_is_input_not_constant():
    """An arg with no dataflow source that varies across episodes is a free input,
    not a baked-in constant of the first episode."""
    from jdsl.ir.schema import IRAction
    from jdsl_harness.compiler.staticize import staticize
    norm = normalize_all(_capture(3))
    compiled = staticize(norm, consolidate(norm), name="retail")
    actions = {n.tool: n for n in compiled.ir.walk() if isinstance(n, IRAction)}
    assert actions["lookup"].arguments["email"] == {"ref": "email"}
    assert compiled.stats["inputs"] == ["email"]


def test_invariant_unlinked_arg_stays_constant():
    """An arg identical across every episode with no dataflow stays a constant."""
    from jdsl.ir.schema import IRAction
    from jdsl_harness.compiler.normalize import normalize_all as _norm
    from jdsl_harness.compiler.staticize import staticize
    sink = ListTraceSink()
    for i in range(3):  # same email every episode -> invariant
        env = Retail(f"U{i}", [{"id": f"#W{i}0", "status": "pending"}])
        from test.conftest import FakeModel
        root("c").do(seq(store(act(env.lookup, email=ref("email")), "customer"))).run(
            trace_sink=sink, model=FakeModel("0"), episode_id=f"ep_{i}",
            capture_id="cap", email="same@x.com")
        sink.events.append(TraceEvent.new(
            kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
            capture_id="cap", episode_id=f"ep_{i}", payload={"verdict": "success"}))
    compiled = staticize(_norm(segment_episodes(sink.events)), [], name="r")
    actions = {n.tool: n for n in compiled.ir.walk() if isinstance(n, IRAction)}
    assert actions["lookup"].arguments["email"] == {"const": "same@x.com"}
    assert compiled.stats["inputs"] == []


def test_repeated_same_tool_args_stay_position_constants():
    """Repeated calls to the same tool are separate call slots. Different values
    within one episode are not enough to turn every slot into the same input."""
    from jdsl.ir.schema import IRAction
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    from jdsl_harness.compiler.staticize import staticize

    commands = [
        "git status",
        "git diff",
        'git add -A && git commit -m "update sessionID and properties lookup"',
    ]
    ep = NormEpisode(episode_id="opencode")
    ep.success = True  # P15: staticize only builds from a successful episode
    ep.steps = [
        NormStep(index=i, logical_tool="bash", host_tool="bash",
                 arguments={"command": command}, arg_lineage={"command": None})
        for i, command in enumerate(commands)
    ]

    compiled = staticize([ep], [], name="opencode")
    actions = [n for n in compiled.ir.walk() if isinstance(n, IRAction)]
    assert [a.arguments["command"] for a in actions] == [{"const": c} for c in commands]
    assert compiled.stats["inputs"] == []


def test_repeated_same_tool_variable_slots_get_distinct_inputs():
    """If multiple repeated call slots vary across episodes, their run inputs are
    disambiguated by tool and step position."""
    from jdsl.ir.schema import IRAction
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    from jdsl_harness.compiler.staticize import staticize

    episodes = []
    for i in range(2):
        ep = NormEpisode(episode_id=f"ep_{i}")
        ep.success = True  # P15
        ep.steps = [
            NormStep(index=0, logical_tool="bash", host_tool="bash",
                     arguments={"command": f"git status {i}"}, arg_lineage={"command": None}),
            NormStep(index=1, logical_tool="bash", host_tool="bash",
                     arguments={"command": f"git diff {i}"}, arg_lineage={"command": None}),
        ]
        episodes.append(ep)

    compiled = staticize(episodes, [], name="opencode")
    actions = [n for n in compiled.ir.walk() if isinstance(n, IRAction)]
    assert actions[0].arguments["command"] == {"ref": "bash_0_command"}
    assert actions[1].arguments["command"] == {"ref": "bash_1_command"}
    assert compiled.stats["inputs"] == ["bash_0_command", "bash_1_command"]


def test_shell_capability_defaults_to_write_effects():
    """Without a trusted host contract, shell capabilities are conservative:
    running bash can mutate the workspace."""
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    from jdsl_harness.compiler.package import build_package
    from jdsl_harness.compiler.staticize import staticize
    from jdsl_harness.compiler.verify import VerificationReport

    ep = NormEpisode(episode_id="opencode")
    ep.success = True  # P15
    ep.steps = [
        NormStep(index=0, logical_tool="bash", host_tool="bash",
                 arguments={"command": "git status"}, arg_lineage={"command": None})
    ]
    compiled = staticize([ep], [], name="opencode")
    pkg = build_package(compiled, VerificationReport(), [], [ep], name="opencode")

    effects = pkg.tools[0].effects
    assert effects.read_only is False
    assert effects.destructive is True
    assert effects.idempotent is False


def test_compiled_recovery_action_carries_arguments():
    """P19 / D7: the recovery branch reuses the recovery step's argument specs,
    and the lowered package passes them to the recovery tool when the first
    action fails."""
    from jdsl.ir.lower import RuntimeBindings, lower
    from jdsl.ir.schema import IRAction, IRSelector
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    from jdsl_harness.compiler.staticize import staticize

    episodes = []
    for i in range(2):
        ep = NormEpisode(episode_id=f"ep_{i}")
        ep.success = True
        ep.steps = [
            NormStep(index=0, logical_tool="get_order", host_tool="get_order",
                     arguments={"order_id": "missing"}, arg_lineage={"order_id": None},
                     ok=False, error="not found"),
            NormStep(index=1, logical_tool="list_orders", host_tool="list_orders",
                     arguments={"customer_id": f"U{i}", "limit": 2},
                     arg_lineage={"customer_id": "customer.id", "limit": None},
                     result=[], store="orders"),
        ]
        episodes.append(ep)

    compiled = staticize(episodes, consolidate(episodes), name="retail")
    selectors = [n for n in compiled.ir.walk() if isinstance(n, IRSelector)]
    assert selectors, "expected the failed action to be wrapped in a recovery selector"
    recover = selectors[0].children_[1]
    assert isinstance(recover, IRAction)
    assert recover.tool == "list_orders"
    # before P19 this was {}: the recovery tool was called with no arguments.
    assert recover.arguments == {
        "customer_id": {"ref": "customer.id"},
        "limit": {"const": 2},
    }

    calls: list[tuple[str, int]] = []

    def get_order(order_id):  # the compiled first branch fails
        return Status.FAILURE

    def list_orders(customer_id, limit):
        calls.append((customer_id, limit))
        return []

    tree = lower(compiled.ir, RuntimeBindings(
        tools={"get_order": get_order, "list_orders": list_orders}))
    ctx = RunContext(blackboard={"customer": {"id": "U9"}})
    assert tree.tick(ctx) is Status.SUCCESS
    assert calls and calls[0] == ("U9", 2)


# -- consolidation grades -----------------------------------------------------

def test_dataflow_candidate_is_graded():
    norm = normalize_all(_capture(4))
    cands = consolidate(norm)
    flows = [c for c in cands if c.type == "DATAFLOW"
             and c.claim["target"]["tool"] == "list_orders"]
    assert flows and flows[0].evidence.support == 4
    assert flows[0].evidence.counterexamples == 0
    assert flows[0].grade in ("E2", "E3", "E4")


# -- full pipeline ------------------------------------------------------------

def test_compile_verify_export_run(tmp_path):
    episodes = _capture(5)
    result = compile_behavior(episodes, name="retail-cancellation", task_family="retail-support")

    # structure + verification
    assert result.verification.structural_ok, result.verification.to_dict()
    # B03: replay_coverage is P/N. W0's caller input is not in captured state, so
    # it is unknown, not a pass; nothing failed and the artifact is not rejected.
    assert result.verification.counts()["failed"] == 0
    assert result.verification.pass_fraction_checked == 1.0
    assert result.verification.ok

    # burden: the model only makes the one semantic decision
    stats = result.compiled.stats
    assert stats["model_dependent_decisions"] == 1
    assert stats["residual_decision_burden"] < 0.5
    assert stats["exact_dataflow_refs"] >= 2  # customer.id + order id flows

    # the compiled IR replaced exact id copying with refs
    from jdsl.ir.schema import IRAction
    actions = {n.tool: n for n in result.compiled.ir.walk() if isinstance(n, IRAction)}
    assert "ref" in actions["list_orders"].arguments["customer_id"]
    assert actions["list_orders"].arguments["customer_id"]["ref"] == "customer.id"
    assert actions["get_order"].arguments["order_id"] == {"ref": "orders[$selected_index].id"}

    # email varies per episode with no dataflow source: it is a free *input*
    # (a run seed), never a baked-in constant of the first episode.
    assert actions["lookup"].arguments["email"] == {"ref": "email"}
    assert "email" in result.compiled.stats["inputs"]

    # export -> reload (fresh, structural + digest verification) -> run
    path = export_jdsl(result.package, tmp_path / "retail")
    loaded = load_package(path)
    assert loaded.manifest.required_capabilities

    # a *frozen small model* runs the package on unseen data
    env = Retail("U99", [{"id": "#W990", "status": "shipped"}, {"id": "#W991", "status": "pending"}])
    tools = {"lookup": env.lookup, "list_orders": env.list_orders, "get_order": env.get_order}
    from test.conftest import FakeModel
    small = FakeModel("1")  # chooses the pending order
    bound = loaded.as_root(tools)
    ctx = RunContext(blackboard={"email": "u99@x.com", "request": "cancel"}, model=small)
    # email is seeded as a run input; lookup produces the customer from it
    assert bound.tick(ctx) is Status.SUCCESS
    assert ctx.blackboard["order"]["id"] == "#W991"


def test_second_small_model_runs_same_package(tmp_path):
    """Portability: the same package runs with a different small model."""
    result = compile_behavior(_capture(4), name="retail-cancellation")
    loaded = load_package(export_jdsl(result.package, tmp_path / "r"))
    env = Retail("U7", [{"id": "#W70", "status": "pending"}, {"id": "#W71", "status": "shipped"}])
    tools = {"lookup": env.lookup, "list_orders": env.list_orders, "get_order": env.get_order}
    from test.conftest import FakeModel
    other = FakeModel("0")  # a different model family choosing index 0
    ctx = RunContext(blackboard={"email": "u7@x.com", "request": "cancel"}, model=other)
    assert loaded.as_root(tools).tick(ctx) is Status.SUCCESS
    assert ctx.blackboard["order"]["id"] == "#W70"


# -- metrics ------------------------------------------------------------

def test_package_metrics_report_low_burden():
    from jdsl_harness.metrics import package_metrics
    r = compile_behavior(_capture(4), name="retail")
    m = package_metrics(r.compiled.ir)
    assert m.model_dependent_decisions == 1
    assert m.residual_decision_burden < 0.5
    assert m.deterministic_coverage > 0.5
    assert m.exact_dataflow_rate > 0.5
    # the residual leaf is a predict, so it exposes zero tools
    assert m.visible_tool_branching_factor == 0.0


def test_compare_arms_success_criteria():
    from jdsl_harness.metrics import ArmResult, compare_arms
    out = compare_arms([
        ArmResult("raw agent", 0.40, 120, 15, 1.0),
        ArmResult("text skill", 0.50, 200, 15, 1.0),
        ArmResult("frontier-compiled jdsl", 0.70, 12, 0, 0.25),
    ])
    assert out["success"] is True
    assert out["criteria"]["beats_text_skill"]
