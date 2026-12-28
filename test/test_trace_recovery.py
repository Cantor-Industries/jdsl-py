import pytest

from jdsl_harness.eval.comparison import freeze_execution
from jdsl_harness.eval.trace_probe import admit
from jdsl_harness.eval.workflows.dynamics import check_dynamics
from jdsl_harness.eval.workflows.grid import package
from jdsl_harness.eval.workflows.public import capture, portfolio


@pytest.mark.parametrize("conditions", [(1,), (2,), (1, 2)])
def test_shared(tmp_path, conditions):
    cases = [r for r in portfolio() if r.family == "S" and r.condition in conditions and r.split == "construction"]
    episodes = [capture(r)[0][0] for r in cases]
    admit(freeze_execution(episodes, key="shared", directory=tmp_path, infer_guards=True))
    tools = {row["name"] for c in cases for row in capture(c)[1]["trace"]}
    for r in portfolio():
        if r.family == "S" and r.condition in conditions and r.split == "evaluation":
            host = r.fresh()
            package(tmp_path / "shared.jdsl", tools, host.request, host.call)
            assert check_dynamics(host)


def test_selection():
    from jdsl_harness.compiler.recovery import select_path

    assert select_path(
        [[{"x": "a", "ok": True}, {"x": "b", "ok": False}], [{"x": "c", "ok": False}, {"x": "d", "ok": True}]],
        ["a", "d"],
    ) == ("ok", True, "x")


def test_unique_ref():
    from jdsl.ir.expr import RefError, resolve_or_raise

    path = "rows[?eligible=true].name"
    row = {"eligible": True, "name": "dynamic"}
    assert resolve_or_raise(path, {"rows": [row]}) == "dynamic"
    for rows in ([], [row, row], [{"eligible": 1, "name": "bad"}]):
        with pytest.raises(RefError):
            resolve_or_raise(path, {"rows": rows})


def test_untrusted_index_is_not_a_predicate():
    from jdsl.ir.expr import RefError, resolve_or_raise

    with pytest.raises(RefError):
        resolve_or_raise("rows[$choice]", {"rows": [{"active": True}], "choice": "?active=true"})


def test_joint_binding():
    from jdsl_harness.compiler.recovery import bind

    assert bind([{"x": 1}, {"x": 2}], {"a": [1, 2]}) == {"object": {"x": {"ref": "a"}}}


def test_object_lowering():
    from jdsl import RunContext
    from jdsl.ir.lower import _lower_args
    from jdsl.tree import Action

    spec = {"object": {"v": {"ref": "out"}, "n": {"const": None}}}
    assert Action._resolve(_lower_args({"x": spec})["x"], RunContext(blackboard={"out": 0})) == {"v": 0, "n": None}


def test_replay():
    from jdsl_harness.compiler.package import compile_behavior, verify

    cases = [r for r in portfolio() if r.family == "S" and r.condition <= 2 and r.split == "construction"]
    result = compile_behavior([capture(c)[0][0] for c in cases], infer_guards=True)
    counts = result.verification.counts()
    assert counts["unknown"] == counts["failed"] == 0
    assert counts["passed"] >= 56
    result.normalized[0].steps[-2].arguments["value"]["bound"] = 99
    assert verify(
        result.compiled, result.normalized, required_capabilities=set(result.compiled.required_capabilities)
    ).counts()["failed"]


def test_unknown_model(tmp_path):
    cases = [r for r in portfolio() if r.family == "S" and r.condition <= 2 and r.split == "construction"]
    freeze_execution([capture(c)[0][0] for c in cases], key="unknown", directory=tmp_path, infer_guards=True)
    host = cases[0].fresh()
    tools = {row["name"] for c in cases for row in capture(c)[1]["trace"]}
    package(tmp_path / "unknown.jdsl", tools, {**host.request, "model": "absent"}, host.call)
    assert not host.effects and len(host.audit) == 9


def test_store_renaming():
    from jdsl_harness.compiler.package import normalize_all, verify
    from jdsl_harness.compiler.recovery import recover

    cases = [r for r in portfolio() if r.family == "S" and r.condition <= 2 and r.split == "construction"]
    examples = normalize_all([capture(c)[0][0] for c in cases])
    for n, e in enumerate(examples):
        for i, s in enumerate(e.steps):
            s.store = f"acc_{n}_{i}"
    compiled = recover(examples, "renamed")
    report = verify(compiled, examples, required_capabilities=set(compiled.required_capabilities))
    assert report.counts()["failed"] == 0


def alternatives():
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep

    examples = []
    for index in range(4):
        tool = "park" if index % 2 else "send"
        steps = [NormStep(0, "inspect", None, {}, {}, {"route": tool, "token": index}, store="first")]
        if index % 2:
            steps.append(NormStep(1, "prepare", None, {}, {}, "ready"))
        steps.extend(
            [
                NormStep(len(steps), tool, None, {"key": index}, {}, index + 40, store="result"),
                NormStep(len(steps) + 1, "record", None, {"answer": index + 40}, {}, None),
            ]
        )
        examples.append(NormEpisode(str(index), steps, success=True, finished=True))
    return examples


def test_observable_prefix_unequal_arms():
    from jdsl_harness.compiler.recovery import Unsupported, recover
    from jdsl_harness.compiler.verify import verify

    examples = alternatives()
    behavior = recover(examples, "demo")
    report = verify(behavior, examples, required_capabilities=set(behavior.required_capabilities))
    assert report.counts()["failed"] == 0
    for e in examples:
        e.steps[0].result.pop("route")
    with pytest.raises(Unsupported):
        recover(examples, "no_signal")


def test_duplicate_evidence():
    from jdsl_harness.compiler.recovery import Unsupported, recover

    examples = alternatives()
    with pytest.raises(Unsupported):
        recover([examples[0], examples[0], examples[1], examples[1]], "duplicate")


def test_ambiguous_producer():
    from jdsl_harness.compiler.recovery import Unsupported, bind

    with pytest.raises(Unsupported):
        bind(["a", "b"], {"first": ["a", "b"], "second": ["a", "b"]})


def test_gate_denial_rejects_joint_recovery():
    from jdsl_harness.compiler.recovery import Unsupported, recover

    with pytest.raises(Unsupported, match="contrast gate"):
        recover(alternatives(), "missing_gate", gates=[])


def test_prefix_and_unsupported_divergence():
    from jdsl_harness.compiler.staticize import _skeleton_plan, staticize

    left, right = alternatives()[:2]
    refused = staticize([left, right], [], guard_candidates=[])
    assert refused.stats["recovery_error"] == "insufficient repeated branch evidence"
    right.steps = right.steps[:1]
    assert _skeleton_plan([left, right])["kind"] == "branches"


def test_qualified_cardinality():
    from jdsl.ir.expr import RefError, resolve_or_raise

    path = "rows[unique:enabled=true&kind=q]"
    row = dict(enabled=True, kind="q")
    assert resolve_or_raise(path, dict(rows=[row, dict(enabled=True, kind="x")])) is True
    assert resolve_or_raise(path, dict(rows=[row, row])) is False
    assert resolve_or_raise(path, dict(rows=[])) is False
    for rows in ([row, {}], [{"enabled": 1, "kind": "q"}], None):
        with pytest.raises(RefError):
            resolve_or_raise(path, dict(rows=rows))
