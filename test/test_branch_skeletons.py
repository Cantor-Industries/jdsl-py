"""B08 T2: divergent successful trajectories are handled explicitly.

The staticizer used to pick the single modal successful tool sequence and compile
only that. Two problems followed:

* a minority (or tied) observed branch silently disappeared from the package; and
* when two sequences had equal support, the winner depended on episode order.

For v0.1 the honest choices are a small supported branch structure or an explicit
rejection. A prefix-extension capture (shared prefix, one branch stops and another
continues with extra actions) is kept as an explicit two-branch plan: shared
actions compile once, branch-specific actions are compiled in a deterministic
order, and the branch choice is recorded as unresolved until evidence-backed
guards exist. Any other divergence, or more than two observed branches, is
rejected with a clear note instead of guessing a modal path.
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
    """Build successful episodes from (episode_id, tool_sequence) specs."""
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


def test_two_observed_branches_are_order_independent_and_record_support():
    specs = [
        ("ep_a", ("observe",)),
        ("ep_b", ("observe", "apply")),
        ("ep_c", ("observe",)),
        ("ep_d", ("observe", "apply")),
    ]
    episodes = _capture(specs)
    forward = compile_behavior(episodes, name="branches")
    reversed_ = compile_behavior(list(reversed(episodes)), name="branches")

    assert forward.compiled.stats.get("note") is None, forward.compiled.stats
    assert forward.compiled.ir.to_dict() == reversed_.compiled.ir.to_dict()
    assert forward.compiled.stats == reversed_.compiled.stats
    assert package_digest(forward.package) == package_digest(reversed_.package)

    actions = [n for n in forward.compiled.ir.walk() if isinstance(n, IRAction)]
    assert [a.tool for a in actions] == ["observe", "apply"]

    stats = forward.compiled.stats
    assert stats["shared_actions"] == ["observe"]
    branches = {tuple(b["tool_sequence"]): b for b in stats["branches"]}
    assert set(branches) == {("observe",), ("observe", "apply")}
    assert branches[("observe",)]["support"] == 2
    assert branches[("observe", "apply")]["support"] == 2
    assert branches[("observe",)]["shared_actions"] == ["observe"]
    assert branches[("observe",)]["branch_actions"] == []
    assert branches[("observe",)]["expected_completion"] == "observe"
    assert branches[("observe", "apply")]["branch_actions"] == ["apply"]
    assert branches[("observe", "apply")]["expected_completion"] == "apply"
    assert branches[("observe",)]["guard"] is None
    assert branches[("observe", "apply")]["guard"] is None
    assert stats["branch_choice"]["status"] == "unresolved"
    assert stats["branch_choice"]["on_unseen_branch"] == "escalate"
    assert stats["branch_choice"]["guard"] is None
    assert stats["branch_choice"]["branch_input"] is None

    # The frozen package keeps the branch evidence, so a reader of the artifact
    # can see that the choice is unresolved rather than mistaking it for a
    # settled single-trajectory package.
    frozen = forward.package.evidence_summary
    assert frozen["branch_choice"]["status"] == "unresolved"
    assert [b["tool_sequence"] for b in frozen["branches"]] == [
        ["observe"], ["observe", "apply"]]

    # T2 does not invent a predicate to make the choice look settled.
    assert not [n for n in forward.compiled.ir.walk() if isinstance(n, IRGuard)]
    assert not [a for a in actions if a.requires]


def test_a_majority_short_branch_does_not_drop_the_observed_branch_action():
    specs = [
        ("ep_0", ("observe",)),
        ("ep_1", ("observe",)),
        ("ep_2", ("observe",)),
        ("ep_3", ("observe",)),
        ("ep_4", ("observe", "apply")),
    ]
    captured = _capture(specs)
    for episodes in (captured, list(reversed(captured))):
        result = compile_behavior(episodes, name="majority")
        tools = [n.tool for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
        assert tools == ["observe", "apply"]
        branches = {tuple(b["tool_sequence"]): b["support"]
                    for b in result.compiled.stats["branches"]}
        assert branches == {("observe",): 4, ("observe", "apply"): 1}


def test_a_tied_divergence_compiles_the_same_way_in_either_episode_order():
    episodes = get_world("w2", 1).generate_episodes(4)   # 2 allowed / 2 refused
    forward = compile_behavior(episodes, name="w2-branches")
    reversed_ = compile_behavior(list(reversed(episodes)), name="w2-branches")
    for result in (forward, reversed_):
        tools = {n.tool for n in result.compiled.ir.walk() if isinstance(n, IRAction)}
        assert "cancel_order" in tools
        assert result.compiled.stats.get("note") is None
        assert result.verification.ok
        assert not [n for n in result.compiled.ir.walk() if isinstance(n, IRGuard)]
    assert forward.compiled.ir.to_dict() == reversed_.compiled.ir.to_dict()
    assert forward.compiled.stats == reversed_.compiled.stats


def test_a_two_episode_tie_does_not_depend_on_episode_order():
    """The exact shape of the original defect: one allowed and one refused W2
    episode. A modal pick kept `cancel_order` only when the allowed episode came
    first; the two-branch plan is identical in either order."""
    episodes = get_world("w2", 1).generate_episodes(2)   # one pending, one shipped
    forward = compile_behavior(episodes, name="w2-tie")
    reversed_ = compile_behavior(list(reversed(episodes)), name="w2-tie")
    for result in (forward, reversed_):
        tools = [n.tool for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
        assert tools == ["lookup", "list_orders", "get_order", "cancel_order"]
        assert result.compiled.stats.get("note") is None
        assert result.compiled.stats["shared_actions"] == [
            "lookup", "list_orders", "get_order"]
        assert result.compiled.stats["branch_choice"]["status"] == "unresolved"
    assert forward.compiled.ir.to_dict() == reversed_.compiled.ir.to_dict()
    assert forward.compiled.stats == reversed_.compiled.stats
    assert package_digest(forward.package) == package_digest(reversed_.package)


def test_non_prefix_divergent_skeletons_are_explicitly_rejected():
    specs = [
        ("ep_a", ("observe", "apply")),
        ("ep_b", ("observe", "audit")),
    ]
    episodes = _capture(specs)
    forward = compile_behavior(episodes, name="divergent")
    reversed_ = compile_behavior(list(reversed(episodes)), name="divergent")
    for result in (forward, reversed_):
        stats = result.compiled.stats
        assert stats.get("note", "").startswith("divergent"), stats
        assert stats["divergent_sequences"] == [
            ["observe", "apply"], ["observe", "audit"]]
        assert not [n for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
        assert not result.verification.ok
    assert forward.compiled.stats == reversed_.compiled.stats


def test_a_third_unseen_branch_is_rejected_rather_than_folded_into_a_modal_path():
    specs = [
        ("ep_a", ("observe",)),
        ("ep_b", ("observe", "apply")),
        ("ep_c", ("observe", "apply", "audit")),
    ]
    episodes = _capture(specs)
    forward = compile_behavior(episodes, name="three-branches")
    reversed_ = compile_behavior(list(reversed(episodes)), name="three-branches")
    for result in (forward, reversed_):
        stats = result.compiled.stats
        assert stats.get("note", "").startswith("divergent"), stats
        assert len(stats["divergent_sequences"]) == 3
        assert not [n for n in result.compiled.ir.walk() if isinstance(n, IRAction)]
        assert not result.verification.ok
    assert forward.compiled.stats == reversed_.compiled.stats
