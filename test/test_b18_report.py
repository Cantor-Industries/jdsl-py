import pytest

from jdsl_harness.eval.workflows import b18_report as report


def test_no_savings_or_break_even_for_rejected_or_less_reliable_arm():
    base = dict(success=4, executed=4, usd=2.0, calls=32, input_tokens=3200, output_tokens=200)
    rejected = {k: None for k in base}
    rejected["executed"] = 0
    assert report.compare(base, rejected, 1.5)["break_even"] is None
    bad = dict(base, success=1, usd=0.0)
    assert report.compare(base, bad, 1.5)["break_even"] is None
    pair = report.compare(base, dict(base, calls=0, input_tokens=0, output_tokens=0, usd=0), 1.5)
    assert pair["break_even"] == 3
    assert pair["saved_tokens_fraction"] == pytest.approx(1)


def test_hard_ceiling_survives_restart(tmp_path, monkeypatch):
    from jdsl_harness.eval.workflows import b18_tinker as meter

    monkeypatch.setattr(meter, "LIMIT", 1000)
    path = tmp_path / "limit.sqlite"
    meter.Ledger(path).reserve(meter.MODELS[1], "training", 5, 1)
    with pytest.raises(ValueError, match="ceiling"):
        meter.Ledger(path).reserve(meter.MODELS[1], "evaluation", 1, 1)
    assert meter.Ledger(path).exposure() == 1000


def test_usage_link_rejected_on_duplicate_or_mismatch():
    m = report.MODELS[1]
    entry = (m, 10, 2, 2000)
    usage = dict(id=1, input_tokens=10, output_tokens=2, usd=0.000002)
    report.check_usage([usage], {1: entry}, set(), m)
    with pytest.raises(ValueError):
        report.check_usage([usage, usage], {1: entry}, set(), m)
    with pytest.raises(ValueError):
        report.check_usage([dict(usage, usd=0.01)], {1: entry}, set(), m)


def test_billing_reconciliation_scoped_to_tagged_sessions_only():
    from jdsl_harness.eval.workflows.b18_billing import reconcile

    usage = [{"session_id":"experiment", "base_model":report.MODELS[1],
              "event_info": {"type":"tokens"}, "estimated_cost_usd":"0.003"},
             {"session_id":"unrelated", "base_model":report.MODELS[1],
              "event_info": {"type":"tokens"}, "estimated_cost_usd":"5"}]
    assert reconcile(usage, {"experiment"})["estimated_usd"] == "0.003"
    assert reconcile(usage, set())["estimated_usd"] is None
