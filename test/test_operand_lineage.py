"""Unambiguous operand sources must survive compilation and package loading."""

import pytest

from jdsl import EventKind as K
from jdsl import ListTraceSink, TraceEvent, segment_episodes
from jdsl.package.load import PackageError
from jdsl_harness.eval.execution import freeze_execution
from jdsl_harness.eval.trace_probe import admit
from jdsl_harness.eval.workflows import grid


def episode(index, inputs, source, *, expose=True, flat=False):
    sink = ListTraceSink()
    eid = f"example_{index}"

    def emit(kind, payload, parent=None):
        return sink.emit(TraceEvent.new(kind, eid, eid, payload=payload, parent_event_id=parent))

    emit("capture.started", {})
    emit(K.EPISODE_STARTED, {"inputs": inputs if flat else {"request": inputs if expose else {}}})
    if flat:
        for field, v in inputs.items():
            emit(K.BLACKBOARD_WRITE, dict(key=field, value=v))
    result = inputs["end"] - inputs["start"]
    for step, (name, left, right, target) in enumerate(
        [
            ("difference", inputs["end"], inputs["start"], result),
            ("ratio", result, source, result / source),
        ]
    ):
        store = f"v{step}"
        info = dict(store=store, node_id=store, tool=dict(host_name=name, logical_id=name))
        start = emit(K.TOOL_CALL_STARTED, dict(**info, arguments=dict(key=left, value=right)))
        emit(K.TOOL_CALL_COMPLETED, dict(**info, result=target), start.event_id)
        emit(K.BLACKBOARD_WRITE, dict(key=store, value=target))
    emit(K.ENVIRONMENT_VERDICT, dict(verdict="success"))
    emit(K.EPISODE_FINISHED, dict(status="success"))
    emit("capture.finished", {})
    (ep,) = segment_episodes(sink.events)
    return ep


def test_coincidental_equality_and_a_new_operand_role(tmp_path):
    episodes = [
        episode(i, dict(end=end, start=start, scale=scale), scale)
        for i, (end, start, scale) in enumerate([(9, 4, 4), (15, 6, 6), (20, 7, 7), (10, 2, 10), (4, 1, 17)])
    ]
    frozen = freeze_execution(episodes, key="probe", directory=tmp_path, infer_guards=True, verify_only=True)
    digest = admit(frozen)
    path = tmp_path / "probe.jdsl"
    assert grid.sha(path) == digest
    for scale in [19, 91, 8]:
        seen = []

        def call(name, key, value, seen=seen):
            seen.append((name, key, value))
            return key - value if name == "difference" else key / value

        grid.package(path, ["difference", "ratio"], dict(end=91, start=8, scale=scale), call)
        assert seen == [("difference", 91, 8), ("ratio", 83, scale)]


def test_all_observations_participate_when_only_last_disambiguates(tmp_path):
    episodes = []
    for i in range(65):
        start = i + 1
        scale = start if i < 64 else 800
        episodes.append(episode(i, dict(end=10 * start, start=start, scale=scale), scale))
    frozen = freeze_execution(episodes, key="probe", directory=tmp_path, infer_guards=True, verify_only=True)
    admit(frozen)
    actions = [n for n in frozen.loaded.ir.walk() if n.type == "action"]
    assert actions[-1].arguments["value"] == {"ref": "request.scale"}
    sources = {r.node_id: set(r.source_episodes) for r in frozen.loaded.provenance}
    assert all(sources[a.id] == {ep.episode_id for ep in episodes} for a in actions)


@pytest.mark.parametrize("flat", [True, False])
def test_ambiguous_producers_cannot_be_admitted(tmp_path, flat):
    eps = [episode(i, dict(end=i + 30, start=i + 3, scale=i + 3), i + 3, flat=flat) for i in range(6)]
    with pytest.raises(PackageError):
        admit(freeze_execution(eps, key="probe", directory=tmp_path, infer_guards=True, verify_only=True))


def test_no_shared_producer_for_changing_roles(tmp_path):
    samples = [episode(i, dict(end=90 + i, start=i + 4), 90 + i if i % 2 else i + 4, flat=True) for i in range(40)]
    with pytest.raises(PackageError):
        admit(freeze_execution(samples, key="probe", directory=tmp_path, infer_guards=True, verify_only=True))


def test_prior_result_and_input_must_be_distinguishable():
    from jdsl_harness.compiler.package import compile_behavior

    samples = [episode(i, dict(end=50 + i, start=10, scale=40 + i), 40 + i) for i in range(5)]
    result = compile_behavior(samples, infer_guards=True)
    assert result.compiled.stats["note"] == "ambiguous operand"
    assert "common_out_0" in result.compiled.stats["recovery_error"]
    assert "request.scale" in result.compiled.stats["recovery_error"]


def test_joint_bounds_remain_enforced():
    from jdsl_harness.compiler.package import normalize_all
    from jdsl_harness.compiler.recovery import Unsupported, recover

    samples = [episode(i, dict(end=i + 9, start=i + 1, scale=3 * i + 1), 3 * i + 1) for i in range(33)]
    normalized = normalize_all(samples)
    with pytest.raises(Unsupported, match="step budget"):
        recover(normalized * 32, "too_large")
    normalized[0].steps.pop()
    with pytest.raises(Unsupported, match="branch recovery episode budget"):
        recover(normalized, "branch")


def test_unsupported_varying_operands_are_not_inferred_from_future_outputs(tmp_path):
    eps = [episode(i, dict(end=3 * i + 40, start=i + 2), i + 20) for i in range(6)]
    with pytest.raises(PackageError):
        admit(freeze_execution(eps, key="probe", directory=tmp_path, infer_guards=True, verify_only=True))
