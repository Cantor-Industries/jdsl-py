"""Development-only reuse of a single frozen package across two scientific routes."""

import json

from jdsl_harness.eval.execution import freeze_execution
from jdsl_harness.eval.trace_probe import admit
from jdsl_harness.eval.workflows import public
from jdsl_harness.eval.workflows.dynamics import check_dynamics
from jdsl_harness.eval.workflows.grid import package


def training():
    return [r for r in public.portfolio() if r.family == "S" and r.condition in (1, 2) and r.split == "construction"]


def diagnose(directory):
    roots = training()
    records = {r: public.capture(r) for r in roots}
    tools = {row["name"] for _, record in records.values() for row in record["trace"]}
    directory.mkdir(parents=True)
    reports = {}
    for name, group, targets in [
        ("one-rate", roots[:1], roots[1:2]),
        ("one-decay", roots[2:3], roots[3:]),
        ("two-rate", roots[:2], roots[:2]),
        ("two-decay", roots[2:], roots[2:]),
        ("mixed", roots, roots),
    ]:
        episodes = [records[c][0][0] for c in group]
        report = reports[name] = {}
        try:
            artifact = freeze_execution(episodes, key=name, directory=directory, infer_guards=True, verify_only=True)
        except Exception as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
            continue
        report["verification"] = artifact.metadata["compiler_verification"]
        report["ir"] = artifact.loaded.ir.to_dict()
        admit(artifact)
        report["runs"] = []
        for root in targets:
            h = root.fresh()
            row = {"root": root.name}
            try:
                package(directory / (name + ".jdsl"), tools, h.request, h.call)
            except Exception as exc:
                row["failure"] = str(exc)
            row["success"] = check_dynamics(h)
            for actual, expected in zip(h.audit, records[root][1]["trace"], strict=False):
                if actual != expected:
                    row["first_difference"] = [actual, expected]
                    break
            report["runs"].append(row)
    (directory / "diagnostic.json").write_text(json.dumps(reports, default=str, indent=2))
    return reports


def test_production(tmp_path):
    results = diagnose(tmp_path / "diagnostic")
    for report in results.values():
        assert report["verification"]["status"] == "passed"
        assert all(r["success"] for r in report["runs"])


def test_guard_admission():
    from jdsl_harness.compiler.package import compile_behavior

    compiled = compile_behavior([public.capture(c)[0][0] for c in training()], infer_guards=True)
    assert {g.tool for g in compiled.guard_candidates if g.eligible} >= {"integrate", "solve_dynamics"}


def test_no_signal(tmp_path):
    import pytest

    from jdsl_harness.compiler.package import normalize_all
    from jdsl_harness.compiler.recovery import Unsupported, recover

    episodes = normalize_all([public.capture(c)[0][0] for c in training()])
    for episode in episodes:
        episode.inputs["request"].pop("model")
    with pytest.raises(Unsupported):
        recover(episodes, "no_signal")


def test_refuse_failed_verification(tmp_path):
    import pytest

    from jdsl.package import PackageError
    from jdsl_harness.eval.trace_probe import admit

    frozen = freeze_execution(public.capture(training()[0])[0], key="single", directory=tmp_path, infer_guards=True)
    frozen.metadata["compiler_verification"]["status"] = "failed"
    with pytest.raises(PackageError):
        admit(frozen)


def test_observation_controls(tmp_path):
    from jdsl.ir.expr import RefError
    from jdsl_harness.eval.trace_probe import admit

    records = [public.capture(c) for c in training()]
    tools = {r["name"] for _, d in records for r in d["trace"]}
    frozen = freeze_execution([e[0] for e, _ in records], key="test", directory=tmp_path, infer_guards=True)
    admit(frozen)
    for variant in ("rename", "reverse", "missing", "tie"):
        host = training()[0].fresh()
        if variant == "reverse":
            host.profiles.reverse()
        for i, p in enumerate(host.profiles):
            p["id"] = f"changed_{i}"
            if variant in ("missing", "tie"):
                p["valid"] = variant == "tie"
        try:
            package(tmp_path / "test.jdsl", tools, host.request, host.call)
        except RefError:
            assert variant in ("missing", "tie")
        if variant in ("missing", "tie"):
            assert not host.effects and not any(r["name"] == "calibrate" for r in host.audit)
        else:
            assert host.closed and host.effects[0]["value"]["estimate"] == host.solution
            pages = [r["result"] for r in host.audit if r["name"] == "get_dataset"]
            assert [r["value"] for r in host.audit if r["name"] == "calibrate"] == pages


def test_provenance_and_admission(tmp_path):
    from jdsl_harness.eval.trace_probe import admit, execute

    records = [public.capture(c) for c in training()]
    tools = {r["name"] for _, d in records for r in d["trace"]}
    frozen = freeze_execution(
        [e[0] for e, _ in records], key="all", directory=tmp_path, infer_guards=True, verify_only=True
    )
    sha = admit(frozen)
    assert all(execute(tmp_path / "all.jdsl", sha, tools, c)["success"] for c in training())
    assert all(g.eligible for g in frozen.compiled.guard_candidates if g.emitted)
    assert len([g for g in frozen.compiled.guard_candidates if g.emitted]) == 2
    prov = {p.node_id: p.source_episodes for p in frozen.compiled.compiled.provenance}
    assert len(prov["join_1"]) == 4 and len(prov["branch_0_0"]) == 2


def test_decay_observations():
    from jdsl_harness.eval.science_family import construction

    cases = construction()
    assert len(cases) == 10
    seen = set()
    for _case, _episode, trace in cases:
        if trace["request"]["model"] != "decay":
            continue
        calls = trace["trace"]
        effects = [r for r in calls if r["name"] in {"stage_result", "mark_unverifiable"}]
        assert len(effects) == 1 and calls[-1]["name"] == "publish"
        reason = effects[0]["key"]
        seen.add(reason)
        if reason == "profile":
            assert not any(r["name"] == "calibrate" for r in calls)
        if reason == "rank":
            assert calls[-3]["name"] == "validate" and calls[-3]["result"] < 2
        if reason == "domain":
            assert calls[-3]["name"] == "check_invariants" and calls[-3]["result"] is False
    assert {"profile", "rank", "domain", "g"} <= seen


def test_construction_divergences():
    from jdsl_harness.compiler.forks import forks
    from jdsl_harness.compiler.package import normalize_all
    from jdsl_harness.eval.science_family import construction

    points = list(forks(normalize_all([e for _, e, _ in construction()])))
    assert [len(group) for _, group in points] == [10, 8, 7, 5, 2]


def test_retry_gate():
    from jdsl_harness.compiler.forks import decision_gates
    from jdsl_harness.compiler.package import normalize_all
    from jdsl_harness.eval.science_family import construction

    examples = normalize_all([e for _, e, _ in construction()])
    gates = decision_gates(examples)
    retry = next(g for g in gates if g.tool == "fit_model" and g.occurrence == 1)
    assert retry.eligible, retry.validation
    assert retry.expression == {"gt": [{"ref": "step_7"}, {"ref": "request.tolerance"}]}


def test_profile_and_domain_gates():
    from jdsl_harness.compiler.forks import decision_gates
    from jdsl_harness.compiler.package import normalize_all
    from jdsl_harness.eval.science_family import construction

    gates = decision_gates(normalize_all([e for _, e, _ in construction()]))
    for g in gates:
        if g.origin["index"] == 1 or g.tool == "solve_dynamics":
            assert g.eligible, (g.tool, g.validation)
        if g.tool == "mark_unverifiable" and g.origin["index"] > 1:
            assert not g.eligible


def test_supported_subset(tmp_path):
    from jdsl_harness.eval.science_family import construction

    examples = [(c, e, t) for c, e, t in construction() if c.condition <= 2 or t["trace"][-2]["key"] == "profile"]
    assert len(examples) == 6
    frozen = freeze_execution(
        [e for _, e, _ in examples], key="narrow", directory=tmp_path, infer_guards=True, verify_only=True
    )
    admit(frozen)
    tools = {row["name"] for _, _, t in examples for row in t["trace"]}
    for c, _, t in examples:
        host = c.fresh()
        package(tmp_path / "narrow.jdsl", tools, host.request, host.call)
        assert check_dynamics(host)
        assert host.audit == t["trace"]
        assert len(host.effects) == 1


def test_construction_retry_and_exhaustion():
    from copy import deepcopy

    from jdsl.ir.expr import evaluate
    from jdsl_harness.compiler.forks import decision_gates
    from jdsl_harness.compiler.package import normalize_all
    from jdsl_harness.eval.science_family import construction

    examples = construction()
    gates = decision_gates(normalize_all([e for _, e, _ in examples]))
    retry = next(g.expression for g in gates if g.tool == "fit_model" and g.occurrence == 1)
    assert not evaluate(retry, {"request": {"tolerance": 1e-8}})
    assert not evaluate(retry, {"request": {"tolerance": 1e-8}, "step_7": 1e-8})
    assert evaluate(retry, {"request": {"tolerance": 1e-8}, "step_7": 1.1e-8})
    for c, _e, t in examples:
        if c.condition != 4:
            continue
        host = c.fresh()
        for row in t["trace"]:
            host.call(row["name"], row["key"], row["value"])
        assert check_dynamics(host)
        calls = [r["name"] for r in host.audit]
        assert [r["value"] for r in host.audit if r["name"] == "fit_model"] == [0, 1]
        if "get_operation" in calls:
            i = calls.index("get_operation")
            assert calls[i - 1 : i + 2] == ["solve_dynamics", "get_operation", "solve_dynamics"]
            for value in ("missing", "committed"):
                mutant = deepcopy(host)
                if value == "missing":
                    mutant.audit.pop(i)
                else:
                    mutant.audit[i]["result"] = value
                assert not check_dynamics(mutant)
        else:
            assert host.effects == [dict(tool="mark_unverifiable", reason="fit", value=None)]
            assert "solve_dynamics" not in calls
        host.effects *= 2
        assert not check_dynamics(host)
