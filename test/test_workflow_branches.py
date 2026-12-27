from jdsl_harness.eval.workflows.branches import resolve_crosswalk


def test_d03_observed_term():
    rows = [
        {"registry_record_id": "rx", "terms": ["feed", "stock"]},
        {"registry_record_id": "ry", "terms": ["feed", "legacy"]},
    ]
    for candidates in (rows, rows[::-1]):
        assert resolve_crosswalk("feed stock", candidates) == "rx"
        assert resolve_crosswalk("feed", candidates) == "mapping_ambiguous"


def test_paired_d03():
    from jdsl_harness.eval.workflows.branches import reconcile

    for term in ("feed stock", "feed"):
        effects = {}

        def call(tool, key, value=None, effects=effects):
            if tool == "get_crosswalk":
                return [
                    {"registry_record_id": key + suffix, "terms": ["feed", label]}
                    for suffix, label in [("1", "stock"), ("2", "legacy")]
                ]
            assert key not in effects
            effects[key] = (tool, value)

        reconcile({"a": term, "b": "feed"}, call)
        tied = ("stage_exception", "mapping_ambiguous")
        assert effects == {"a": tied if term == "feed" else ("stage_match", "a1"), "b": tied}


def test_d04():
    from jdsl_harness.eval.workflows.branches import deliver

    for committed in (True, False):
        effects = []
        audit = []

        def call(tool, key, audit=audit, effects=effects, committed=committed):
            audit.append(tool)
            if tool == "fetch_records":
                if len(audit) == 1:
                    raise TimeoutError
                return key
            if tool == "get_operation":
                return "committed" if effects else "absent"
            assert tool == "stage_match"
            if committed or audit.count(tool) == 2:
                effects.append(key)
            if audit.count(tool) == 1:
                return "unknown"
            return "committed"

        deliver("page", call)
        assert effects == ["page"]
        assert audit == ["fetch_records"] * 2 + ["stage_match", "get_operation"] + (
            [] if committed else ["stage_match"]
        )


def test_family_construction():
    from jdsl_harness.eval.comparison import ComparisonCase, ComparisonFamily

    family = ComparisonFamily(
        "public-D",
        "d01",
        (ComparisonCase("d01", 2001, split="public_evaluation"),),
        episode_seeds=tuple(range(1001, 1011)),
    )
    assert family.training_episodes == 10


def test_d02_d05():
    from jdsl_harness.eval.workflows.delivery import Delivery, check_delivery, process

    for condition in range(1, 6):
        for variant in range(4):
            host = Delivery(condition, variant)
            process(host.request, host.call)
            assert check_delivery(host), host.audit
            host.effects[0]["target"] = "stale"
            assert not check_delivery(host)


def test_financial():
    from jdsl_harness.eval.workflows.cash import Cash, check_cash, settle

    for condition in range(1, 6):
        for root in range(4):
            host = Cash(condition, root)
            settle(host.request, host.call)
            assert check_cash(host)
            host.effects[-1]["entries"].append(1)
            assert not check_cash(host)


def test_numerics():
    from jdsl_harness.eval.workflows.dynamics import Dynamics, check_dynamics, verify

    for condition in range(1, 6):
        for root in range(4):
            for method in ("ratio", "log"):
                host = Dynamics(condition, root)
                verify(host.request, host.call, method)
                assert check_dynamics(host), host.audit
                host.effects[0]["value"] = 999
                assert not check_dynamics(host)


def test_public_roots():
    from jdsl_harness.eval.workflows.public import portfolio, validate

    cases = portfolio()
    assert len(cases) == 90
    assert len(validate(cases)) == 90


def test_mutations():
    from jdsl_harness.eval.workflows.public import mutations, portfolio

    assert all(r["expected"] == r["observed"] for r in mutations(portfolio()))


def test_capture():
    from jdsl_harness.eval.workflows.public import capture, portfolio

    assert len(capture(portfolio()[0])[0]) == 1


def test_build_public(tmp_path):
    from jdsl_harness.eval.workflows.frozen import build
    from jdsl_harness.eval.workflows.public import portfolio

    cases = [r for r in portfolio() if r.family == "D" and r.split == "construction"]
    slots = build(cases, tmp_path)
    assert set(slots) == {"A2", "A4", "A5", "A8"}
    assert "error" not in slots["A4"]


def test_procedure():
    from jdsl_harness.eval.workflows.drivers import scripted
    from jdsl_harness.eval.workflows.public import FAMILIES, portfolio

    for r in portfolio():
        if r.split == "construction":
            host = r.fresh()
            first = dict(D="list_batches", F="list_documents", S="list_profiles")[r.family]
            scripted(host.request, host.call, first, f"Begin with {first}.")
            assert FAMILIES[r.family][2](host)


def test_interrupted_public(tmp_path):
    import pytest

    from jdsl_harness.eval.workflows.grid import run, verify_run
    from jdsl_harness.eval.workflows.public import portfolio

    cases = [c for c in portfolio() if c.family == "D" and (c.split == "construction" or c.condition == 1)]
    path = tmp_path / "run"
    with pytest.raises(InterruptedError):
        run(path, cases, stop=3)
    assert run(path, cases, resume=True).resumed == 3
    assert run(path, cases, resume=True).resumed == 24
    assert verify_run(path, cases) == 24


def test_successful_route_evidence():
    from copy import deepcopy

    from jdsl_harness.eval.workflows.public import FAMILIES, portfolio

    for r in portfolio():
        if r.split != "construction":
            continue
        host = r.fresh()
        _, route, checker = FAMILIES[r.family]
        route(host.request, host.call)
        for i, row in enumerate(host.audit):
            mutant = deepcopy(host)
            mutant.audit.pop(i)
            assert not checker(mutant), (r.name, row["name"], i)


def test_d01_pages():
    from jdsl_harness.eval.workflows.delivery import Delivery, process

    h = Delivery(1, 1)
    process(h.request, h.call)
    assert sum(r["name"] == "fetch_records" for r in h.audit) == 4


def test_preflight_closed():
    from jdsl_harness.eval.workflows.owner import unmet

    assert "workflow_authorization" in unmet({})


def test_owner_rehearsal():
    import pytest

    from jdsl_harness.eval.workflows.owner import REQUIRED, digest, rehearse, signature

    keys = {"owner": b"test-owner", "supplier": b"test-supplier"}
    artifacts = {f + a: digest(f + a) for f in "DFS" for a in ("A2", "A4", "A5", "A8")}
    data = dict.fromkeys(REQUIRED, "synthetic")
    data.pop("workflow_authorization")
    data.update(
        roles=dict(owner="o", supplier="s"),
        artifact_freeze=digest(artifacts),
        scope="synthetic-workflow-rehearsal",
        spend_cap="1",
        call_cap=1,
        isolation_evidence=digest([artifacts[f + "A5"] for f in "DFS"]),
    )
    signed = dict(data, workflow_authorization={r: signature(data, k) for r, k in keys.items()})
    assert not rehearse(signed, artifacts, keys, [dict(usd="1")])["live"]
    for mutation in (data, dict(signed, call_cap=2), dict(signed, isolation_evidence=""), dict(signed, spend_cap=None)):
        with pytest.raises(ValueError):
            rehearse(mutation, artifacts, keys, [])
    with pytest.raises(ValueError):
        rehearse(signed, {}, keys, [])
    with pytest.raises(ValueError):
        rehearse(signed, artifacts, keys, [dict(usd="2")])


def test_sealed_run(tmp_path):
    import json

    import pytest

    from jdsl_harness.eval.workflows.grid import run, verify_run
    from jdsl_harness.eval.workflows.public import portfolio

    cases = [c for c in portfolio() if c.family == "F" and (c.split == "construction" or c.condition == 1)]
    path = tmp_path / "test"
    run(path, cases)
    raw = path / "runs.jsonl"
    original = raw.read_bytes()
    lines = original.splitlines(keepends=True)
    row = json.loads(lines[0])
    row["initial_state_hash"] = "tampered"
    for corrupt in [lines[:-1], lines + lines[:1], [json.dumps(row).encode() + b"\n", *lines[1:]]]:
        raw.write_bytes(b"".join(corrupt))
        with pytest.raises(ValueError):
            verify_run(path, cases)
    raw.write_bytes(original)
    for name in ("F/A5", "freeze.json", "checks.json"):
        file = path / name
        data = file.read_bytes()
        file.write_bytes(data + b" ")
        with pytest.raises(ValueError):
            verify_run(path, cases)
        file.write_bytes(data)
    assert verify_run(path, cases) == 24


def test_owner_empty_ledger(tmp_path):
    from jdsl_harness.eval.workflows.owner import verify_owner_ledger

    assert verify_owner_ledger(tmp_path / "ledger.jsonl", {}, 0, 0) == 0


def test_owner_checkpoint_pricing(tmp_path):
    from jdsl.telemetry import InferenceRecord, ResponseMetadata, TokenPrice
    from jdsl_harness.eval.checkpoint import annotated_record, append_records
    from jdsl_harness.eval.workflows.owner import verify_owner_ledger

    path = tmp_path / "cost.jsonl"
    response = ResponseMetadata(
        response_model="local",
        endpoint="test",
        finish_reason="stop",
        response_id="synthetic-01",
        usage={"input_tokens": 10, "output_tokens": 10},
    )
    record = InferenceRecord(
        operation="generate",
        auth_retries=0,
        transient_retries=0,
        latency_seconds=0,
        provider="tinker",
        model_id="local",
        responses=[response],
        attempts=1,
        ok=True,
    )
    append_records(path, [annotated_record(record, "teacher", 0)])
    assert verify_owner_ledger(path, {"local": TokenPrice(0.001, 0.001)}, 1, 1) > 0
    import pytest

    with pytest.raises(ValueError):
        verify_owner_ledger(path, {"local": TokenPrice(0.001, 0.001)}, 0, 1)
    with pytest.raises(ValueError):
        verify_owner_ledger(path, {"local": TokenPrice(0.001, 0.001)}, 1, 0)


def test_injected_routing(tmp_path):
    from types import SimpleNamespace

    from jdsl_harness.eval.comparison import ComparisonCase
    from jdsl_harness.eval.workflows.grid import attempt
    from jdsl_harness.eval.workflows.public import portfolio

    r = portfolio()[0]
    case = ComparisonCase("d01", r.seed, split="public_evaluation")
    candidate = SimpleNamespace(
        construction={"A8": {"error": "compiler rejected"}},
        initial_case_hashes={case.case_id: "test"},
    )
    (tmp_path / "A2").write_text("frozen procedure")
    received = []

    def driver(request, call, first, procedure):
        received.append((request, first, procedure))
        return "complete"

    for arm in ("A0", "A1", "A2", "A8"):
        row = attempt(candidate, case, arm, 0, r, tmp_path, driver=driver)
        if arm == "A0":
            assert row["success"] is None
        elif arm == "A8":
            assert row["cause"] == "construction_failure"
        else:
            assert row["cause"] == "outcome_mismatch"
    assert received == [(r.fresh().request, "list_batches", p) for p in (None, "frozen procedure")]


def test_workflow_authority_binding():
    from jdsl_harness.eval.workflows.owner import signature

    sample = {"scope": "synthetic-workflow-rehearsal", "artifact_freeze": "sample"}
    assert signature(sample, b"fixture") != signature(dict(sample, scope="pilot"), b"fixture")


def test_distinct_phases(tmp_path):
    import pytest

    from jdsl_harness.eval.workflows.owner import phase_payload, signature

    prices = tmp_path / "synthetic"
    prices.write_text("fixture")
    evidence = {"review": prices, "isolation": prices}
    doc = {"scope": "synthetic-workflow-rehearsal", "allow_construction_before_supply_digest": True}
    roots = list(range(90))
    train = phase_payload(doc, roots, prices, evidence)
    doc["construction_digest"] = "sha256:" + "a" * 64
    with pytest.raises(ValueError):
        phase_payload(doc, roots, prices, evidence)
    doc["allow_construction_before_supply_digest"] = False
    frozen = phase_payload(doc, roots, prices, evidence)
    assert signature(train, b"owner") != signature(frozen, b"owner")
    prices.write_text("changed")
    assert frozen != phase_payload(doc, roots, prices, evidence)
