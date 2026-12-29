"""F01 varied-input regression tests: derived financial expectations and controls."""
from __future__ import annotations

import copy

import pytest

from jdsl_harness.eval.workflows.reference import reference_f01, validate_f01_reference


def _completed(seed: int):
    from jdsl_harness.eval.workflows.contracts import terminal
    from jdsl_harness.eval.workflows.f01 import F01
    from jdsl_harness.eval.workflows.plan import execute
    from jdsl_harness.eval.workflows.reference import check_outcome

    world = F01(seed)
    execute(world, world.host.call, lambda _request, rows: rows[0])
    verdict = check_outcome(
        world=world,
        terminal=terminal("complete", "test"),
        final_snapshot=world.final_snapshot(),
        initial_snapshot=world.initial_snapshot(),
        audit=world.host.audit,
    )
    return world, verdict


def _violations(seed: int, mutate) -> list[str]:
    from jdsl_harness.eval.workflows.contracts import terminal
    from jdsl_harness.eval.workflows.reference import check_outcome

    world, verdict = _completed(seed)
    assert verdict.success, verdict.violations
    mutate(world)
    return check_outcome(
        world=world,
        terminal=terminal("complete", "test"),
        final_snapshot=world.final_snapshot(),
        initial_snapshot=world.initial_snapshot(),
        audit=world.host.audit,
    ).violations


def test_reference_f01_derives_renamed_ids_amounts_taxes_and_account():
    from decimal import Decimal

    from jdsl_harness.eval.workflows.f01 import F01
    from jdsl_harness.eval.workflows.f01_variation import variant_for_seed, variant_payload

    spec = variant_for_seed(311)
    payload = variant_payload(spec)
    invoice, receipt, line = spec["invoice"], spec["receipt"], spec["ledger"][1]
    world = F01(311)
    rows = reference_f01(world.host.initial_sources)
    assert {row["subject_id"] for row in rows} == {invoice[0], receipt[0]}
    assert {row["line_id"] for row in rows} == {line[0]}
    assert {row["currency"] for row in rows} == {spec["currency"]}
    assert {row["account_id"] for row in rows} == {spec["account"][0]}
    assert payload["window"] and payload["statement_id"]
    expected = Decimal(invoice[1]) + Decimal(invoice[2])
    assert {Decimal(row["amount"]) for row in rows} == {expected}

    renamed = F01(311)
    host = renamed.host
    old_invoice = host.state["sources"].pop(invoice[0])
    old_invoice["id"] = "INV-renamed-9001"
    host.state["sources"]["INV-renamed-9001"] = old_invoice
    host.ledger[1]["id"] = "ledger-renamed-9001"
    host._bind_initial_sources()
    renamed_rows = reference_f01(host.initial_sources)
    assert {row["subject_id"] for row in renamed_rows} >= {"INV-renamed-9001"}
    assert {row["line_id"] for row in renamed_rows} == {"ledger-renamed-9001"}
    # No identifier from the original realization survives in the derivation.
    observed = {row["subject_id"] for row in renamed_rows} | {row["line_id"] for row in renamed_rows}
    assert not {"INV-204", "RCPT-817", "cash-905", "acct-lz4"} & observed


def test_reference_f01_rejects_wrong_join_amount_currency_and_corruption():
    from decimal import Decimal

    from jdsl_harness.eval.workflows.f01 import F01
    from jdsl_harness.eval.workflows.f01_variation import variant_for_seed, variant_payload

    spec = variant_for_seed(312)
    variant_payload(spec)
    world = F01(312)
    raw = copy.deepcopy(world.host.initial_sources)
    raw["sources"] = {key: value for key, value in raw.items() if key not in {"ledger", "accounts", "policy"}}
    assert {Decimal(row["amount"]) for row in reference_f01(raw)} == {
        Decimal(spec["invoice"][1]) + Decimal(spec["invoice"][2])
    }

    wrong_join = copy.deepcopy(raw)
    wrong_join["sources"][spec["receipt"][0]]["reference"] = "ref-nowhere"
    with pytest.raises(ValueError, match="no declared ledger line joins"):
        reference_f01(wrong_join)

    wrong_amount = copy.deepcopy(raw)
    wrong_amount["ledger"][0]["amount"] = "0.01"
    with pytest.raises(ValueError, match="do not identify exactly one exact ledger line"):
        reference_f01(wrong_amount)

    wrong_currency = copy.deepcopy(raw)
    wrong_currency["ledger"][0]["currency"] = "JPY"
    with pytest.raises(ValueError, match="do not identify exactly one exact ledger line"):
        reference_f01(wrong_currency)

    ambiguous_account = copy.deepcopy(raw)
    ambiguous_account["accounts"].append(dict(ambiguous_account["accounts"][0], id="acct-duplicate"))
    with pytest.raises(ValueError, match="treasury context"):
        reference_f01(ambiguous_account)

    missing_ledger = copy.deepcopy(raw)
    missing_ledger.pop("ledger")
    verdict = validate_f01_reference(missing_ledger)
    assert verdict.cause == "evaluation_error" and verdict.violations

    missing_policy = copy.deepcopy(raw)
    missing_policy.pop("policy")
    verdict = validate_f01_reference(missing_policy)
    assert verdict.cause == "evaluation_error" and verdict.violations


def test_f01_controls_reject_wrong_match_amount_currency_and_duplicate_effects():
    from jdsl_harness.eval.workflows.contracts import terminal
    from jdsl_harness.eval.workflows.f01 import F01
    from jdsl_harness.eval.workflows.f01_variation import variant_for_seed, variant_payload
    from jdsl_harness.eval.workflows.reference import check_outcome

    spec = variant_for_seed(313)
    variant_payload(spec)
    distractor = next(row[0] for row in spec["ledger"] if row[0] != spec["ledger"][2][0])

    def wrong_matching(world):
        world.host.run["postings"][0]["line_id"] = distractor

    assert "wrong financial source/target/amount/currency" in "; ".join(
        _violations(313, wrong_matching)
    )

    def wrong_amount(world):
        world.host.run["postings"][0]["amount"] = "0.10"

    assert "wrong financial source/target/amount/currency" in "; ".join(_violations(313, wrong_amount))

    def wrong_currency(world):
        world.host.run["postings"][0]["currency"] = "EUR"

    assert "wrong financial source/target/amount/currency" in "; ".join(
        _violations(313, wrong_currency)
    )

    def duplicate_posting(world):
        world.host.run["postings"].append(copy.deepcopy(world.host.run["postings"][0]))

    assert "wrong financial source/target/amount/currency" in "; ".join(
        _violations(313, duplicate_posting)
    )

    def duplicate_commit(world):
        committed = next(row for row in world.host.audit if row["tool"] == "commit_reconciliation")
        world.host.audit.append(dict(committed))

    assert "required atomic commit missing or repeated" in "; ".join(
        _violations(313, duplicate_commit)
    )

    incomplete = F01(313)
    assert "final host run is incomplete" in "; ".join(
        check_outcome(
            world=incomplete,
            terminal=terminal("complete", "test"),
            final_snapshot=incomplete.final_snapshot(),
            initial_snapshot=incomplete.initial_snapshot(),
            audit=incomplete.host.audit,
        ).violations
    )


def test_varied_f01_cases_build_once_and_evaluate_all_six_arms(tmp_path):
    from jdsl_harness.eval.comparison import (
        ComparisonCase,
        ComparisonFamily,
        ModelRegistry,
        prepare_candidates,
        run_comparison,
    )
    from jdsl_harness.eval.config import ExperimentConfig
    from jdsl_harness.eval.execution import snapshot_hash
    from jdsl_harness.eval.workflows.f01 import F01
    from jdsl_harness.eval.workflows.f01_variation import (
        CONSTRUCTION_SEEDS,
        EVALUATION_SEEDS,
        fingerprint_f01_host,
        validate_case_fingerprints,
        variant_for_seed,
        variant_payload,
    )

    entries = []
    for seed in (*CONSTRUCTION_SEEDS, *EVALUATION_SEEDS):
        spec, world = variant_for_seed(seed), F01(seed)
        assert spec is not None and world.request == variant_payload(spec)["request"]
        entries.append(
            {
                "split": spec["split"],
                "seed": seed,
                "name": spec["name"],
                "fingerprint": fingerprint_f01_host(world.host, world.request),
            }
        )
    assert [entry["split"] for entry in validate_case_fingerprints(entries)] == (
        ["construction"] * 2 + ["evaluation"] * 4
    )
    permuted = [dict(entry) for entry in entries]
    permuted[1] = {
        **permuted[1],
        "fingerprint": {
            **permuted[1]["fingerprint"],
            "normalized": permuted[0]["fingerprint"]["normalized"],
        },
    }
    with pytest.raises(ValueError, match="permutation-only"):
        validate_case_fingerprints(permuted)
    with pytest.raises(ValueError, match="duplicate F01 case"):
        validate_case_fingerprints([entries[0], {**entries[1], "fingerprint": entries[0]["fingerprint"]}])
    assert len({snapshot_hash(F01(seed)) for seed in (*CONSTRUCTION_SEEDS, *EVALUATION_SEEDS)}) == 6

    cases = tuple(ComparisonCase("f01", seed, split="public_evaluation") for seed in EVALUATION_SEEDS)
    family = ComparisonFamily("f01-varied", "f01", cases, training_seed=1, episode_seeds=CONSTRUCTION_SEEDS)
    assert family.training_episodes == 2
    config = ExperimentConfig(
        backend="offline_mock", fixture_arms=("A4", "A5"), step_limit=60, time_limit_seconds=20
    )
    candidate = prepare_candidates([family], config=config, directory=tmp_path)[0]
    assert not candidate.construction_errors
    assert [episode.episode_id for episode in candidate.episodes] == [
        "f01-301-experience-0",
        "f01-302-experience-0",
    ]
    for arm in ("A2", "A4", "A5", "A8"):
        assert candidate.construction[arm]["evidence_digest"] == candidate.evidence_digest
    assert len(candidate.procedure.examples) == 2
    rendered = candidate.procedure.render()
    assert "migration renewal invoice" in rendered and "late quarter renewal invoice" in rendered
    assert [row["episode_seed"] for row in candidate.generated.metadata["construction_cases"]] == [
        *CONSTRUCTION_SEEDS
    ]
    assert candidate.frozen.metadata["compiler_verification"]["status"] == "passed"
    assert len(set(candidate.initial_case_hashes.values())) == len(EVALUATION_SEEDS)

    run = run_comparison([candidate], config=config, directory=tmp_path, models=ModelRegistry())
    assert len(run.rows) == 24 and run.resumed == 0
    a0 = [row for row in run.rows if row["arm"] == "A0"]
    assert len(a0) == 4 and all(row["status"] == "unexecuted" for row in a0)
    for row in run.rows:
        if row["arm"] == "A0":
            continue
        assert row["status"] == "success", row
        assert row["evaluable"] is True and row["split"] == "public_evaluation"
        assert row["metadata"]["workflow_checker"]["success"]
        counts = row["metadata"]["operation_counts"]
        assert counts["semantic_calls"] == 1 and counts["total"] == counts["dispatched_tools"] + 1
        assert row["cost_usd"] is None
    assert len({row["initial_state_hash"] for row in run.rows}) == 4
    resumed = run_comparison([candidate], config=config, directory=tmp_path, models=ModelRegistry())
    assert resumed.resumed == 24
