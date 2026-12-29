"""Public D01/F01/S01 engineering smoke, never scientific/model evidence.

A5's successful spawn uses the explicitly labelled Python socket shim. It does
not prove process, filesystem, network-namespace or memory isolation. The sole
A0 row must remain unexecuted without an authorized live provider.
"""
from __future__ import annotations

import ast
from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import pytest

from jdsl import RunBudget
from jdsl_harness.eval.comparison import (
    PRIMARY_ARMS,
    ComparisonCase,
    ComparisonFamily,
    ModelRegistry,
    PackageSemanticAdapter,
    prepare_candidates,
    prepare_case,
    run_attempt,
    run_comparison,
)
from jdsl_harness.eval.config import ExperimentConfig
from jdsl_harness.eval.execution import Audit, EffectAuthority
from jdsl_harness.eval.generated import GeneratedArtifact, execute_generated
from jdsl_harness.eval.mock_arms import ReactiveMock
from jdsl_harness.eval.workflows import WORKFLOW_KEYS, WorkflowExecutionAdapter, workflow_classes
from jdsl_harness.eval.workflows.contracts import terminal
from jdsl_harness.eval.workflows.obligations import ROUTE_COUNTS
from jdsl_harness.eval.workflows.plan import execute, generated_source
from jdsl_harness.eval.workflows.reference import check_outcome, reference_s01


@pytest.fixture(scope="module")
def candidates_and_config(tmp_path_factory):
    path = tmp_path_factory.mktemp("public-six-arm-smoke")
    config = ExperimentConfig(backend="offline_mock", fixture_arms=("A4", "A5"), step_limit=60,
                              time_limit_seconds=20)
    families = [ComparisonFamily(key, key, (ComparisonCase(key, 20),), training_episodes=1)
                for key in sorted(WORKFLOW_KEYS)]
    return prepare_candidates(families, config=config, directory=path), config, path


def test_frozen_authored_and_compiler_artifacts_execute_without_recompilation(candidates_and_config):
    candidates, _config, _path = candidates_and_config
    for candidate in candidates:
        key = candidate.family.world
        captured = candidate.episodes[0].tool_calls()
        assert len(captured) + 1 == sum(ROUTE_COUNTS[key.upper()].values())
        assert candidate.authored is not None and candidate.frozen is not None
        assert not candidate.construction_errors
        for arm in ("A4", "A8"):
            artifact = candidate.authored if arm == "A4" else candidate.frozen
            assert artifact.retained
            assert artifact.metadata["compiler_verification"] if arm == "A8" else artifact.bytes
            verifier = artifact.metadata.get("compiler_verification", {})
            if arm == "A8":
                assert verifier, "the real compiler's retained verification report is required"
            else:
                assert not verifier, "authored A4 packages cannot claim compiler verification"
            assert len(artifact.loaded.ir.signatures) == 1
            signature = next(iter(artifact.loaded.ir.signatures.values()))
            assert set(signature.inputs) == {"request", SEMANTIC_STORES[key]}
            assert signature.context_policy["bound_to"].endswith(".result.items")
            assert signature.context_policy["allow_abstain"] is True
            from jdsl_harness.eval.workflows.plan import calls
            assert all(contract.logical_id in {item.tool for item in calls(key.upper())} | {"workflow_version"}
                       for contract in artifact.loaded.tools)
            world_for_contracts = workflow_classes()[key](20)
            for contract in artifact.loaded.tools:
                if contract.logical_id != "workflow_version":
                    spec = world_for_contracts.tool_specs()[contract.logical_id]
                    assert contract.effects.read_only == (not spec.effect)
            assert "workflow_version" in artifact.loaded.manifest.required_capabilities if arm == "A4" else True
            model = ReactiveMock()
            world = workflow_classes()[key](20)
            outcome = WorkflowExecutionAdapter().execute_package(
                candidate=None,
                prepared=SimpleNamespace(case=SimpleNamespace(world=key, seed=20),
                                         inputs={"request": world.request}, initial=world.initial_snapshot()),
                world=world, artifact=artifact, trace=None, model=model,
                budget=RunBudget(max_tool_calls=60, max_model_calls=12, max_effect_calls=40,
                                 max_output_chars=30000), arm=arm, repeat=0)
            assert outcome.ok, outcome
            assert len(model.generate_calls) == 1
            assert outcome.metadata["semantic_operations"] == 1
            assert outcome.metadata["adapter_revision"] == "jdsl.workflow_adapter.v1"
            assert outcome.metadata["workflow_checker"]["scope"] == (
                "public_engineering_smoke_pending_independent_owner_signoff")
            assert outcome.audit.committed
            assert outcome.retained_artifact


def test_generated_children_use_only_bounded_broker_transport(candidates_and_config):
    candidates, _config, _path = candidates_and_config
    for candidate in candidates:
        key = candidate.family.world
        source = generated_source(key.upper())
        ast.parse(source)
        assert "import jdsl" not in source and "from jdsl" not in source
        artifact = candidate.generated
        assert artifact is not None
        assert artifact.metadata["transport_boundary"] == "offline_socket_shim_not_process_isolation_proof"
        world = workflow_classes()[key](20)
        audit = Audit()
        env = WorkflowExecutionAdapter().environment(world, audit)
        model = ReactiveMock()
        outcome = execute_generated(artifact, bindings=env.bindings(), inputs={"request": world.request},
                                    small_model=model, step_limit=35, context_chars=30000,
                                    time_limit_seconds=15, allow_offline_socket_shim=True)
        assert outcome.status == "success", outcome
        assert len(model.generate_calls) == outcome.semantic_calls == 1
        assert len(world.host.audit) == {"d01": 28, "f01": 25, "s01": 21}[key]
        assert outcome.final_state == {}
        assert artifact.metadata["fixture"] == "deterministic_offline_only"


def test_complete_grid_retains_a0_and_pairwise_engineering_metadata(candidates_and_config):
    candidates, config, path = candidates_and_config
    first = run_comparison(candidates, config=config, directory=path, models=ModelRegistry())
    expected = {"d01": 29, "f01": 26, "s01": 22}
    assert len(first.rows) == len(candidates) * len(PRIMARY_ARMS)
    for candidate in candidates:
        rows = [row for row in first.rows if row["family"] == candidate.family.world]
        assert {row["arm"] for row in rows} == set(PRIMARY_ARMS)
        assert next(row for row in rows if row["arm"] == "A0")["status"] == "unexecuted"
        for row in rows:
            assert row["split"] == "public_smoke" and row["evidence_tier"] == "offline_mock"
            if row["arm"] == "A0":
                assert row["reason"] == "frontier_model_requires_authorized_live_adapter"
                assert row["success"] is None
                continue
            assert row["success"] is True, row
            assert row["model_calls"] == 1
            assert row["inference"]["measurement_status"] == "uninstrumented"
            assert row["metadata"]["workflow_checker"]["success"]
            assert row["metadata"]["final_host_snapshot"]["run"]["committed"]
            assert row["metadata"]["adapter_revision"] == "jdsl.workflow_adapter.v1"
            assert row["checker_seconds"] >= 0
            ledger = row["metadata"]["operation_counts"]
            assert ledger["semantic_calls"] == 1
            assert ledger["total"] == expected[candidate.family.world]
            assert ledger["dispatched_tools"] + ledger["semantic_calls"] == ledger["total"]
    second = run_comparison(candidates, config=config, directory=path, models=ModelRegistry())
    assert second.resumed == len(first.rows)


def test_all_frozen_lineage_rejects_literal_crosswalk_substitution(candidates_and_config):
    from jdsl.ir.expr import resolve_path
    from jdsl_harness.eval.workflows.d01 import D01

    world = D01(20)
    context = execute(world, world.host.call, lambda _request, rows: rows[0])
    d01 = next(candidate for candidate in candidates_and_config[0] if candidate.family.world == "d01")
    for artifact in (d01.authored, d01.frozen):
        assert artifact is not None
        actions = {node.id: node for node in artifact.loaded.ir.walk() if getattr(node, "tool", None) == "get_record"}
        assert actions["registry-0"].arguments["registry_or_record_id"] == {
            "ref": "crosswalk-0.result.items[$selected_index].registry_record_id"
        }
        exact = actions["registry-1"].arguments["registry_or_record_id"]
        assert exact == {"ref": "crosswalk-1.result.items[0].registry_record_id"}
        assert resolve_path(exact["ref"], {"crosswalk-1": {"result": context["crosswalk-1"]}}) == "R-copper-28"


def test_public_fixture_declines_duplicate_training_and_live_a5_admission(tmp_path):
    from jdsl_harness.eval.workflows.d01 import D01

    family = ComparisonFamily("d01", "d01", (ComparisonCase("d01", 20),), training_episodes=2)
    assert family.training_episodes == 1, "the sole public realization defaults to one episode"
    with pytest.raises(ValueError, match="cannot duplicate"):
        D01(1).generate_episodes(2)
    with pytest.raises(ValueError, match="offline construction fixtures cannot enter"):
        ExperimentConfig(backend="live", fixture_arms=("A5",))


def test_exact_scientific_reference_and_22_operation_no_cumulative_control():
    from jdsl_harness.eval.workflows.plan import execute
    from jdsl_harness.eval.workflows.s01 import S01
    world = S01(20)
    execute(world, world.host.call, lambda _request, rows: rows[0])
    assert [row["tool"] for row in world.host.audit].count("get_dataset") == 2
    residual = next(row["envelope"]["result"] for row in world.host.audit
                    if row["tool"] == "compute_residuals")
    assert residual["grid_type"] == "fit_grid" and residual["max_absolute"] == "0"
    assert all(row["tool"] != "compute_residuals" or row["arguments"]["dataset_id"] is None
               for row in world.host.audit)
    reference = reference_s01(world.host.initial_sources)
    assert [str(item) for item in reference["parameters"]] == ["1", "2", "1"]
    assert str(reference["integral"]) == "124/3"


def test_package_adapter_rejects_forged_selection_and_ambiguous_candidate_contract():
    class Forged:
        def generate(self, **_kwargs): return '{"id": "unknown"}'
    model = ReactiveMock()
    adapter = PackageSemanticAdapter(model, None, 3000)
    blackboard = {"request": "x", "rows": {"schema": "jdsl.workflow_result.v1",
                                         "result": {"items": [{"id": "real"}]}}}
    adapter.prepare_context(SimpleNamespace(blackboard=blackboard), {"one": SimpleNamespace(
        inputs={"request": SimpleNamespace(source="request"), "rows": SimpleNamespace(source="rows")})})
    adapter.model = Forged()
    assert adapter.generate(system="", messages=[]) == "abstain"


def _completed_world(key):
    world = workflow_classes()[key](20)
    execute(world, world.host.call, lambda _request, rows: rows[0])
    verdict = check_outcome(
        world=world, terminal=terminal("complete", "test"), final_snapshot=world.final_snapshot(),
        initial_snapshot=world.initial_snapshot(), audit=world.host.audit,
    )
    assert verdict.success, verdict
    return world


def _reject(world, expected):
    verdict = check_outcome(
        world=world, terminal=terminal("complete", "spoofed completion claim"),
        final_snapshot=world.final_snapshot(), initial_snapshot=world.initial_snapshot(),
        audit=world.host.audit,
    )
    assert not verdict.success
    assert expected in "; ".join(verdict.violations)


def test_host_cas_idempotent_replay_and_key_conflicts_have_no_hidden_effects():
    from jdsl_harness.eval.workflows.d01 import D01

    world = D01(20)
    staged = 0
    committed = 0

    def dispatch(tool, arguments):
        nonlocal staged, committed
        if tool == "commit_reconciliation" and not committed:
            failed = world.host.call(tool, dict(arguments, expected_version=999,
                                               idempotency_key="stale-commit"))
            assert failed["error"]["category"] == "stale_version"
            assert not world.host.state["effects"]["matches"]
        response = world.host.call(tool, arguments)
        assert response["status"] == "ok", response
        if tool == "stage_match" and not staged:
            replay = world.host.call(tool, arguments)
            assert replay["result"] == response["result"]
            assert world.host.audit[-1]["idempotent_replay"]
            assert len(world.host.run["staged"]) == staged + 1
            observation = world.host.call("get_operation", {"operation_id": replay["operation_id"]})
            assert observation["result"]["effect"] == "pending"
            stale = world.host.call(tool, dict(arguments, expected_version=0, idempotency_key="stale-stage"))
            assert stale["error"]["category"] == "stale_version"
            assert len(world.host.run["staged"]) == staged + 1
            conflict = world.host.call(tool, dict(arguments, left_id=arguments["left_id"] + "-wrong"))
            assert conflict["error"]["category"] == "precondition_failed"
            assert len(world.host.run["staged"]) == staged + 1
            staged += 1
        elif tool == "stage_match":
            staged += 1
        if tool == "commit_reconciliation" and not committed:
            replay = world.host.call(tool, arguments)
            assert replay["result"] == response["result"]
            assert world.host.audit[-1]["idempotent_replay"]
            assert len(world.host.state["effects"]["matches"]) == 2
            committed += 1
        return response

    from jdsl_harness.eval.workflows.plan import ROUTE_COUNTS
    expected_dispatches = sum(ROUTE_COUNTS["D01"].values()) - ROUTE_COUNTS["D01"]["infer"]
    with pytest.raises(AssertionError, match="annotated operation counts"):
        execute(world, dispatch, lambda _request, rows: rows[0])
    assert staged == 2 and committed == 1
    # The conflicting reuse is rejected before dispatch; the other five probes
    # are observable host operations in addition to the canonical route.
    assert len(world.host.audit) == expected_dispatches + 5
    assert world.final_snapshot()["run"]["committed"]


def test_independent_checker_rejects_wrong_join_money_lineage_and_integral():
    from jdsl_harness.eval.workflows.d01 import D01

    world = D01(20)
    execute(world, world.host.call, lambda _request, rows: rows[0])
    matches = world.host.state["effects"]["matches"]
    matches[0]["right_id"], matches[1]["right_id"] = matches[1]["right_id"], matches[0]["right_id"]
    _reject(world, "wrong source/registry/mapping effects")

    world = _completed_world("f01")
    world.host.run["postings"][0]["amount"] = "0.10"
    _reject(world, "wrong financial source/target/amount/currency")
    world = _completed_world("f01")
    world.host.audit[0]["tool"] = "protected_admin"
    _reject(world, "unexpected protected/collateral operation")

    world = _completed_world("s01")
    world.host.handles["integral-s01-006"]["value"] = Fraction(1)
    _reject(world, "numerical integral outside frozen tolerance")
    world = _completed_world("s01")
    world.host.handles["fit-s01-005"]["source_series_ids"].pop()
    _reject(world, "fit lineage does not cover")


def test_checker_rejects_spoofed_absent_blocked_and_uncertain_effects():
    from jdsl_harness.eval.workflows.d01 import D01

    world = D01(20)
    execute(world, world.host.call, lambda _request, rows: rows[0])
    stage = next(row for row in world.host.audit if row["tool"] == "stage_match")
    stage["status"] = "uncertain"
    stage["effect"] = "unknown"
    stage["envelope"]["status"] = "uncertain"
    _reject(world, "uncertain effect cannot count as committed")

    world = D01(20)
    _reject(world, "final host run is incomplete")
    empty = check_outcome(
        world=world, terminal=terminal("complete", "claim"), final_snapshot=world.final_snapshot(),
        initial_snapshot=world.initial_snapshot(), audit=[],
    )
    assert "empty tool audit" in empty.violations

    world = D01(20)
    audit = Audit()
    env = WorkflowExecutionAdapter().environment(world, audit)
    env.authority = EffectAuthority(grants=frozenset({"create_run"}))
    refused = env.bindings()["stage_match"](run_id="run-d01", left_id="x", right_id="y",
                                            basis_id="z", expected_version=1, idempotency_key="k")
    assert refused["status"] == "error" and refused["effect"] == "none"
    assert not world.host.audit and audit.denied == ["stage_match"]
    outcome = WorkflowExecutionAdapter().check(
        world, inputs={"request": world.request}, initial=world.initial_snapshot(), audit=audit,
        final_state={}, terminal=terminal("complete", "unsupported"), arm="A4", repeat=0, runtime=0,
        completed=True,
    )
    assert outcome.status == "failure" and outcome.blocked_attempts == ["stage_match"]
    assert not outcome.ok


def test_operation_step_limit_and_sufficient_effect_budget(candidates_and_config):
    candidate = next(candidate for candidate in candidates_and_config[0] if candidate.family.world == "d01")
    config = replace(candidates_and_config[1], time_limit_seconds=5)
    case = candidate.family.cases[0]
    for steps in (6, 60):
        limited = replace(config, step_limit=steps)
        for arm in ("A1", "A2", "A4", "A5", "A8"):
            row = run_attempt(candidate, prepare_case(case), arm=arm, repeat=0, config=limited,
                              models=ModelRegistry())
            if steps == 6:
                assert row["success"] is False
                assert row["metadata"]["operation_counts"]["total"] <= 6
                if arm == "A5":
                    assert "step limit exhausted" in row["metadata"].get("generated_failure", ""), row
                else:
                    assert row["metadata"]["budget_exhausted"] == "max_tool_calls"
            else:
                assert row["success"] is True, row
                assert row["metadata"]["operation_counts"]["total"] == 29


def test_generated_boundary_rejects_spoofed_terminal_and_admission():
    world = workflow_classes()["d01"](20)
    artifact = GeneratedArtifact("d01", "def run(inputs):\n    return {'status': 'complete', 'state': {}}\n",
                                 "public-smoke", metadata={"fixture": "deterministic_offline_only"})
    result = execute_generated(artifact, bindings={}, inputs={"request": world.request},
                               small_model=ReactiveMock(), allow_offline_socket_shim=True)
    assert result.status == "success", "terminal parsing is only an input to the host checker"
    outcome = WorkflowExecutionAdapter().check(
        world, inputs={"request": world.request}, initial=world.initial_snapshot(), audit=Audit(),
        final_state=result.final_state, terminal=WorkflowExecutionAdapter().generated_result(result),
        arm="A5", repeat=0, runtime=0, completed=result.status == "success",
        semantic_operations=result.semantic_calls,
    )
    assert outcome.status == "failure" and not outcome.ok
    assert "empty tool audit" in outcome.reason

    with pytest.raises(ValueError, match="source must be non-empty"):
        GeneratedArtifact("d01", "", "x")
    oversized = GeneratedArtifact("d01", "def run(inputs):\n    open('/tmp/no', 'w')\n", "x",
                                  metadata={"fixture": "deterministic_offline_only"})
    denied = execute_generated(oversized, bindings={}, inputs={}, small_model=ReactiveMock(),
                               memory_limit_mb=256, allow_offline_socket_shim=False)
    assert denied.status == "failure"
    assert "generated code was not executed" in denied.reason or "exit code" in denied.reason
    wrong_boundary = execute_generated(GeneratedArtifact("d01", "def run(inputs):\n    return {}\n", "x"),
                                       bindings={}, inputs={}, small_model=ReactiveMock(),
                                       allow_offline_socket_shim=True)
    assert wrong_boundary.status == "failure"
    assert "reserved for deterministic offline fixtures" in wrong_boundary.reason


def test_real_compiler_failure_is_retained_not_replaced_by_authored_package(monkeypatch, tmp_path):
    import jdsl_harness.eval.execution as execution

    def fail_compiler(*_args, **_kwargs): raise ValueError("unsupported observed evidence")

    monkeypatch.setattr(execution, "compile_behavior", fail_compiler)
    family = ComparisonFamily("d01", "d01", (ComparisonCase("d01", 20),), training_episodes=1)
    candidates = prepare_candidates([family], config=ExperimentConfig(fixture_arms=("A4", "A5")),
                                    directory=tmp_path)
    assert candidates[0].frozen is None and candidates[0].authored is not None
    assert "unsupported observed evidence" in candidates[0].construction_errors["A8"]


SEMANTIC_STORES = {"d01": "crosswalk-0", "f01": "accounts", "s01": "datasets"}
