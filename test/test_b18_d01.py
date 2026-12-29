import json

import pytest

from jdsl_harness.eval.workflows import b18, public


def test_public_d01_only_and_closed_by_default(tmp_path):
    expected = [r for r in public.portfolio() if r.family == "D" and r.condition == 1]
    assert list(b18.cases()) == expected
    assert [r.split for r in expected] == ["construction"] * 2 + ["evaluation"] * 4
    with pytest.raises(ValueError, match="approval"):
        b18.live(tmp_path / "run", None)
    assert not list(tmp_path.iterdir())


def test_driver_captures_model_and_tool_turns_without_leaking_host():
    host = b18.cases()[0].fresh()
    calls = []
    outputs = iter(['{"name":"list_batches"}', '{"name":"get_manifest","key":"x"}', "bad"])

    def ask(messages):
        calls.append(public.encode(messages))
        return next(outputs)

    turns = []
    with pytest.raises(ValueError):
        b18.drive(host, ask, turns)
    assert host.ids[0] in calls[0] and str(host.root) not in calls[0]
    assert json.loads(json.loads(calls[1])[-1]["content"]) == host.ids
    assert len(host.audit) == 2 and len(turns) == 3
    assert turns[0]["observation"] == host.ids
    assert turns[-1]["response"] == "bad"


def replay_agent(root):
    host = root.fresh()
    public.FAMILIES["D"][1](host.request, host.call)
    turns = iter(host.audit)
    return lambda messages: public.encode({k: v for k, v in next(turns).items() if k != "result"})


def test_capture_only_checker_approved_construction():
    for case in b18.cases():
        host = case.fresh()
        turns = []
        if case.split == "evaluation":
            with pytest.raises(ValueError, match="construction"):
                b18.capture(case, host, turns)
            continue
        with pytest.raises(ValueError, match="checker"):
            b18.capture(case, host, turns)
        b18.drive(host, replay_agent(case), turns)
        episode = b18.capture(case, host, turns)
        assert episode.succeeded() and len(host.audit) == len(turns) == 18
        turns[1]["observation"] = "changed"
        with pytest.raises(ValueError, match="observation"):
            b18.capture(case, host, turns)


def test_failed_construction_still_runs_direct_and_retains_pairs(tmp_path):
    out = tmp_path / "b18"
    cases = b18.cases()
    asks = [lambda _: "invalid"] * 2 + [replay_agent(c) for c in cases[2:]]
    result = b18.rehearse(out, iter(asks))
    assert not result["construction"]["admitted"]
    assert result["direct"]["success"] == 4 and result["direct"]["calls"] == 72
    assert result["compiled"]["executed"] == 0 and result["compiled"]["success"] is None
    assert result["direct"]["input_tokens"] is None and result["direct"]["usd"] is None
    rows = [json.loads(x) for x in (out / "rows.jsonl").read_text().splitlines()]
    assert len(rows) == 10
    assert all(not r["executed"] and r["success"] is None for r in rows[-4:])
    assert [r["input_hash"] for r in rows[2:6]] == [r["input_hash"] for r in rows[6:]]
    with pytest.raises(FileExistsError):
        b18.rehearse(out, iter([]))


def test_successful_controls_go_through_actual_compiler(tmp_path):
    report = b18.rehearse(tmp_path / "run", (replay_agent(c) for c in b18.cases()))
    slot = report["construction"]
    assert slot["training"]["success"] == slot["received"] == 2
    assert report["direct"]["success"] == 4
    if not slot["admitted"]:
        assert "verification" in slot and slot["verification"]["status"] != "passed", slot.get("failure")
        assert report["compiled"]["executed"] == 0
    else:
        assert report["compiled"]["executed"] == 4
        assert report["compiled"]["calls"] == 0
        assert all("NameError" not in line for line in (tmp_path / "run/rows.jsonl").read_text().splitlines())


def test_untrusted_package_bytes_blocked(tmp_path):
    host = b18.cases()[2].fresh()
    (tmp_path / "A8.jdsl").write_bytes(b"changed")
    with pytest.raises(ValueError, match="hash"):
        b18._execute(tmp_path, {"artifact": "different"}, host, None, [])
    assert not host.audit


def test_pilot_nonce_bound_to_inputs_and_one_run(tmp_path):
    doc = dict(model_id="model:serving", max_calls=144, max_usd="1.00")
    nonce = b18.approval_digest(tmp_path, doc)
    assert nonce != b18.approval_digest(tmp_path, {**doc, "max_calls": 145})
    assert nonce != b18.approval_digest(tmp_path / "other", doc)
    with pytest.raises(ValueError, match="approval"):
        b18.live(tmp_path, doc, nonce="old-pilot")


def test_shared_ledger_counts_inflight_across_models_and_restarts(tmp_path):
    from jdsl_harness.eval.workflows.b18_tinker import MODELS, Ledger

    ledger = Ledger(tmp_path / "ledger.sqlite")
    first = ledger.reserve(MODELS[0], "train", 1000, 256)
    assert ledger.exposure() == 708400
    reopened = Ledger(tmp_path / "ledger.sqlite")
    second = reopened.reserve(MODELS[1], "direct", 1000, 256)
    assert ledger.exposure() == 936400
    ledger.settle(first, 100)
    assert reopened.exposure() == 718000
    with pytest.raises(ValueError):
        ledger.settle(first, 100)
    with pytest.raises(ValueError):
        ledger.settle(second, 257)
    assert reopened.exposure() == 718000
    with pytest.raises(ValueError):
        ledger.reserve("substitute", "train", 1, 1)
