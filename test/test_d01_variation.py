"""Focused regression tests for varied D01 cases and the shared mock selector."""
from __future__ import annotations

import pytest

from jdsl_harness.eval.mock_arms import _select


def test_select_ignores_absent_and_blank_fields_and_returns_same_alias_either_order():
    first = {"id": "a", "business_alias": "legacy export"}
    second = {"id": "b", "business_alias": "stock intake"}
    for rows in ([first, second], [second, first]):
        assert _select("stock intake", rows) is second
    assert _select("stock intake", [{"id": "c", "business_alias": ""},
                                    {"id": "d", "business_alias": "  "}]) is None


def test_select_rejects_ambiguous_and_unmatched_requests():
    rows = [
        {"id": "a", "business_alias": "stock intake"},
        {"id": "b", "business_alias": "stock intake"},
    ]
    assert _select("stock intake", rows) is None
    assert _select("unrelated request", rows) is None


def test_select_preserves_pending_and_numeric_controls():
    pending_rows = [
        {"id": "shipped", "status": "shipped"},
        {"id": "waiting", "status": "pending"},
    ]
    assert _select("inspect pending order", pending_rows) is pending_rows[1]
    numeric_rows = [{"id": "zero"}, {"id": "one"}, {"id": "two"}]
    assert _select("select record 2", numeric_rows) is numeric_rows[2]
    assert _select("select record 9", numeric_rows) is None


def test_select_handles_reversed_d01_f01_s01_candidates_by_declared_fields():
    from jdsl_harness.eval.workflows.d01 import D01
    from jdsl_harness.eval.workflows.f01 import F01
    from jdsl_harness.eval.workflows.s01 import S01

    d01 = D01(1)
    mappings = d01.host.crosswalk["E-17"]
    for rows in (mappings, list(reversed(mappings))):
        assert _select(d01.request.lower(), rows)["business_alias"] == "September stock intake operations"

    f01 = F01(1)
    accounts = f01.host.accounts
    for rows in (accounts, list(reversed(accounts))):
        assert _select(f01.request.lower(), rows)["id"] == "acct-lz4"

    s01 = S01(1)
    datasets = s01.host.datasets
    for rows in (datasets, list(reversed(datasets))):
        assert _select(s01.request.lower(), rows)["id"] == "data-9q"



def test_reference_d01_derives_renamed_ids_quantities_and_rejects_bad_inputs():
    import copy

    from jdsl_harness.eval.workflows.contracts import terminal
    from jdsl_harness.eval.workflows.d01 import D01
    from jdsl_harness.eval.workflows.plan import execute
    from jdsl_harness.eval.workflows.reference import check_outcome, reference_d01, validate_d01_reference

    def check(world):
        return check_outcome(
            world=world,
            terminal=terminal("complete", "test"),
            final_snapshot=world.final_snapshot(),
            initial_snapshot=world.initial_snapshot(),
            audit=world.host.audit,
        )

    def completed():
        world = D01(20)
        execute(world, world.host.call, lambda _request, rows: rows[0])
        assert check(world).success
        return world

    world = D01(20)
    host = world.host
    expected = reference_d01(host.initial_sources, crosswalk=host.crosswalk, policy=host.policy)
    assert {(row["left_id"], row["right_id"], row["mapping_id"]) for row in expected} == {
        ("raw-east-07", "R-violet-91", "map-violet-review"),
        ("raw-west-12", "R-copper-28", "map-copper-exact"),
    }

    renamed = D01(20)
    rh = renamed.host
    entry = rh.crosswalk["E-17"][0]
    entry["id"] = "map-rekeyed-61"
    old_right = entry["registry_record_id"]
    entry["registry_record_id"] = "R-rekeyed-52"
    row = rh.state["registry"].pop(old_right)
    row["id"] = "R-rekeyed-52"
    rh.state["registry"]["R-rekeyed-52"] = row
    rh.crosswalk = {"E-17": rh.crosswalk["E-17"], "W-12": rh.crosswalk["W-12"]}
    rh.initial_sources = copy.deepcopy(rh.state["sources"])
    rh.initial_sources["registry"] = copy.deepcopy(rh.state["registry"])
    renamed_expected = reference_d01(rh.initial_sources, crosswalk=rh.crosswalk, policy=rh.policy)
    assert {row["mapping_id"] for row in renamed_expected} >= {"map-rekeyed-61"}
    assert {row["right_id"] for row in renamed_expected} >= {"R-rekeyed-52"}

    wrong_join = completed()
    matches = wrong_join.host.state["effects"]["matches"]
    matches[0]["right_id"], matches[1]["right_id"] = matches[1]["right_id"], matches[0]["right_id"]
    verdict = check(wrong_join)
    assert not verdict.success
    assert "wrong source/registry/mapping effects" in "; ".join(verdict.violations)

    wrong_quantity = completed()
    difference = next(row for row in wrong_quantity.host.audit if row["tool"] == "compute_field_difference")
    difference["envelope"]["result"]["difference"] = "99"
    verdict = check(wrong_quantity)
    assert not verdict.success
    assert "wrong exact field difference" in "; ".join(verdict.violations)

    corrupt = copy.deepcopy(host.initial_sources)
    corrupt["policy"] = {"exact_rules": ["wrong"]}
    corrupt_host_crosswalk = copy.deepcopy(host.crosswalk)
    corrupt_host_crosswalk["W-12"][0]["exact_rule"] = "not_external_id_v1"
    verdict = validate_d01_reference(corrupt, crosswalk=corrupt_host_crosswalk, policy=corrupt["policy"])
    assert verdict.cause == "evaluation_error" and verdict.violations

    class CorruptHost:
        initial_sources = {}
        crosswalk = {}
        policy = {}
    corrupt_world = D01(20)
    corrupt_world.host = CorruptHost()
    checked = check_outcome(
        world=corrupt_world,
        terminal=terminal("complete", "test"),
        final_snapshot={"run": {"status": "complete", "committed": True}, "effects": {"matches": []}},
        initial_snapshot={},
        audit=[],
    )
    assert checked.cause == "evaluation_error"
    assert any("evaluation error" in item for item in checked.violations)


def test_varied_construction_episodes_reach_every_builder_once_and_cases_are_distinct(tmp_path):
    from jdsl_harness.eval.comparison import (
        ComparisonCase,
        ComparisonFamily,
        ModelRegistry,
        prepare_candidates,
        run_comparison,
    )
    from jdsl_harness.eval.config import ExperimentConfig
    from jdsl_harness.eval.execution import snapshot_hash
    from jdsl_harness.eval.workflows.d01 import D01
    from jdsl_harness.eval.workflows.d01_variation import (
        CONSTRUCTION_SEEDS,
        EVALUATION_SEEDS,
        fingerprint_d01_host,
        validate_case_fingerprints,
        variant_for_seed,
        variant_payload,
    )

    entries = []
    for seed in CONSTRUCTION_SEEDS + EVALUATION_SEEDS:
        spec, world = variant_for_seed(seed), D01(seed)
        assert spec is not None and world.request == variant_payload(spec)["request"]
        entries.append(
            {"split": spec["split"], "seed": seed, "name": spec["name"],
             "fingerprint": fingerprint_d01_host(world.host, world.request)}
        )
    assert [entry["split"] for entry in validate_case_fingerprints(entries)] == (
        ["construction", "construction", "evaluation", "evaluation", "evaluation", "evaluation"]
    )
    # A permutation-only variant is rejected even when it is a distinct seed.
    permuted = [dict(entry) for entry in entries]
    permuted[1] = {**permuted[1], "fingerprint": {
        **permuted[1]["fingerprint"], "normalized": permuted[0]["fingerprint"]["normalized"]}}
    with pytest.raises(ValueError, match="permutation-only"):
        validate_case_fingerprints(permuted)
    duplicated = [entries[0], {**entries[1], "fingerprint": entries[0]["fingerprint"]}]
    with pytest.raises(ValueError, match="duplicate D01 case"):
        validate_case_fingerprints(duplicated)
    assert len({snapshot_hash(D01(seed)) for seed in CONSTRUCTION_SEEDS + EVALUATION_SEEDS}) == 6

    cases = tuple(ComparisonCase("d01", seed, split="public_evaluation") for seed in EVALUATION_SEEDS)
    family = ComparisonFamily("d01-varied", "d01", cases, training_seed=1, episode_seeds=CONSTRUCTION_SEEDS)
    assert family.training_episodes == 2
    config = ExperimentConfig(
        backend="offline_mock", fixture_arms=("A4", "A5"), step_limit=60, time_limit_seconds=20
    )
    candidate = prepare_candidates([family], config=config, directory=tmp_path)[0]
    assert not candidate.construction_errors
    assert [episode.episode_id for episode in candidate.episodes] == [
        "d01-101-experience-0", "d01-102-experience-0",
    ]
    for arm in ("A2", "A4", "A5", "A8"):
        assert candidate.construction[arm]["evidence_digest"] == candidate.evidence_digest
    # Both construction examples reached the procedure and the generated/recompiled artifacts.
    assert len(candidate.procedure.examples) == 2
    assert "autumn stock intake operations" in candidate.procedure.render()
    assert "winter receiving review" in candidate.procedure.render()
    assert [row["episode_seed"] for row in candidate.generated.metadata["construction_cases"]] == [
        *CONSTRUCTION_SEEDS
    ]
    assert candidate.frozen.metadata["compiler_verification"]["status"] == "passed"
    assert len(set(candidate.initial_case_hashes.values())) == len(EVALUATION_SEEDS)
    # An artifact may not be rebuilt from a mismatched construction seed set.
    with pytest.raises(ValueError, match="distinct episode seeds"):
        ComparisonFamily(
            "d01-bad", "d01", cases, training_seed=1, episode_seeds=(101, 101)
        )
    with pytest.raises(ValueError, match="training episode count"):
        ComparisonFamily(
            "d01-bad", "d01", cases, training_seed=1, training_episodes=1, episode_seeds=CONSTRUCTION_SEEDS
        )

    run = run_comparison([candidate], config=config, directory=tmp_path, models=ModelRegistry())
    assert len(run.rows) == 24
    assert run.resumed == 0
    a0 = [row for row in run.rows if row["arm"] == "A0"]
    assert len(a0) == 4 and all(row["status"] == "unexecuted" for row in a0)
    for row in run.rows:
        if row["arm"] == "A0":
            continue
        assert row["status"] == "success", row
        assert row["evaluable"] is True and row["split"] == "public_evaluation"
        assert row["metadata"]["workflow_checker"]["success"]
    # A shared script is executed against four distinct initial states.
    assert len({row["initial_state_hash"] for row in run.rows}) == 4
    resumed = run_comparison([candidate], config=config, directory=tmp_path, models=ModelRegistry())
    assert resumed.resumed == 24


def test_selection_failure_is_an_evaluable_arm_failure_not_infrastructure(tmp_path):
    from dataclasses import replace

    from jdsl_harness.eval.comparison import (
        ComparisonCase,
        ComparisonFamily,
        ModelRegistry,
        prepare_candidates,
        prepare_case,
        run_attempt,
    )
    from jdsl_harness.eval.config import ExperimentConfig
    from jdsl_harness.eval.mock_arms import ReactiveMock
    from jdsl_harness.eval.workflows.d01_variation import CONSTRUCTION_SEEDS, EVALUATION_SEEDS

    config = ExperimentConfig(backend="offline_mock", step_limit=60, time_limit_seconds=20)
    family = ComparisonFamily(
        "d01-varied", "d01", (ComparisonCase("d01", EVALUATION_SEEDS[1], split="public_evaluation"),),
        training_seed=1, episode_seeds=CONSTRUCTION_SEEDS,
    )
    candidate = prepare_candidates([family], config=config, directory=tmp_path)[0]
    prepared = prepare_case(family.cases[0])
    accepted = run_attempt(candidate, prepared, arm="A1", repeat=0, config=config,
                           models=ModelRegistry(small=ReactiveMock()))
    assert accepted["status"] == "success" and accepted["success"] is True, accepted["reason"]
    rejected = run_attempt(candidate, prepared, arm="A1", repeat=0, config=replace(config, fixture_arms=()),
                           models=ModelRegistry(small=ReactiveMock(fail=True)))
    assert rejected["status"] == "failure" and rejected["success"] is False
    assert rejected["classification"] == "selection_error" and rejected["failure_cause"] == "selection_error"
    assert rejected["evaluable"] is True
    assert rejected["metadata"]["workflow_failure"]["kind"] == "selection_error"


def test_checker_exception_is_retained_as_an_evaluation_error(monkeypatch):
    from jdsl_harness.eval.execution import Audit
    from jdsl_harness.eval.workflows import WorkflowExecutionAdapter
    from jdsl_harness.eval.workflows.d01 import D01

    def broken(**_kwargs):
        raise ValueError("checker reference inputs are corrupt")

    monkeypatch.setattr("jdsl_harness.eval.workflows.adapter.check_outcome", broken)
    world = D01(20)
    outcome = WorkflowExecutionAdapter().check(
        world, inputs={"request": world.request}, initial=world.initial_snapshot(), audit=Audit(),
        final_state={"terminal": {"status": "complete"}}, terminal={"status": "complete"},
        arm="A4", repeat=0, runtime=0.0, completed=True,
    )
    assert outcome.status == "failure"
    assert outcome.classification == "evaluation_error"
    assert "evaluation error" in outcome.reason
    assert outcome.metadata["workflow_checker_error"].startswith("ValueError")


def test_generated_worker_start_failure_is_infrastructure_not_arm_crash(monkeypatch):
    """A5 spawn refusal must never be scored as the generated program's behaviour."""
    from types import SimpleNamespace

    import jdsl_harness.eval.generated as generated

    class _Pipe:
        def close(self):
            pass

    class _Process:
        def start(self):
            raise RuntimeError(
                "An attempt has been made to start a new process before the current "
                "process has finished its bootstrapping phase."
            )

    class _Context:
        def Pipe(self, duplex=True):  # noqa: N802 - mirrors multiprocessing
            return _Pipe(), _Pipe()

        def Process(self, **kwargs):  # noqa: N802 - mirrors multiprocessing
            return _Process()

    monkeypatch.setattr(generated.mp, "get_context", lambda _method: _Context())
    artifact = generated.GeneratedArtifact(
        family="d01", source="def run(inputs):\n    return {'status': 'complete'}\n",
        evidence_digest="sha256:test", metadata={"fixture": "deterministic_offline_only"},
    )
    with pytest.raises(generated.GeneratedInfrastructureError, match="could not start"):
        generated.execute_generated(
            artifact, bindings={}, inputs={}, small_model=SimpleNamespace(),
            allow_offline_socket_shim=True,
        )


def test_infrastructure_classification_is_non_evaluable_in_rows():
    """A retained infrastructure failure must not enter the evaluable denominator."""
    from jdsl.trace import ListTraceSink
    from jdsl_harness.eval.comparison import _outcome_row
    from jdsl_harness.eval.execution import Audit, _outcome

    outcome = _outcome(
        "d01", 211, "failure", "generated worker could not start", {}, {}, {}, Audit(),
        False, False, "", classification="infrastructure_error",
    )
    row = _outcome_row(outcome, ListTraceSink())
    assert row["status"] == "failure" and row["success"] is False
    assert row["classification"] == "infrastructure_error"
    assert row["evaluable"] is False
    success = _outcome(
        "d01", 211, "success", "", {}, {}, {}, Audit(), True, True, "",
        classification="valid_completion",
    )
    assert _outcome_row(success, ListTraceSink())["evaluable"] is True
