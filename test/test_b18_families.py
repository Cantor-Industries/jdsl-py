import pytest

from jdsl_harness.eval.workflows import b18_families as pilot
from jdsl_harness.eval.workflows import public


@pytest.mark.parametrize("family", "DFS")
def test_split_and_contract(family):
    train, evaluation = pilot.split(family)
    assert len(train) == 10 and len(evaluation) == 20
    assert set(train + evaluation) == {root for root in public.portfolio() if root.family == family}
    for case in train + evaluation:
        host = case.fresh()
        prompt = pilot.prompt(family)
        assert case.name not in prompt and str(case.seed) not in prompt
        public.FAMILIES[family][1](host.request, host.call)
        assert public.FAMILIES[family][2](host)
        assert all(r["name"] in prompt for r in host.audit)
        assert pilot.incorrect(case, host) == 0


@pytest.mark.parametrize("family", "DFS")
def test_live_interface_without_provider(family, tmp_path):
    from jdsl_harness.eval.workflows import b18

    for c in pilot.split(family)[0]:
        h = c.fresh()
        public.FAMILIES[family][1](h.request, h.call)
        actions = iter([{k: t[k] for k in ("name", "key", "value")} for t in h.audit])
        row, host = b18._attempt(
            c,
            "training",
            tmp_path,
            lambda _, actions=actions: public.encode(next(actions)),
            {},
            instructions=pilot.prompt(family),
            tools=pilot.TOOLS[family],
            limit=32,
        )
        assert row["success"], row.get("failure")
        assert b18.capture(c, host, row["turns"]).succeeded()


def test_full_product_retained_with_no_accepted_training(tmp_path):
    import asyncio
    from types import SimpleNamespace

    from jdsl_harness.eval.workflows.b18_tinker import MODELS, Ledger

    async def reject(messages, owner, records):
        records.append(dict(input_tokens=123, output_tokens=1, usd=0.001))
        return "invalid"

    sampler = SimpleNamespace(
        model=MODELS[0], generate=reject, rate={}, capability={}, ledger=Ledger(tmp_path / "test.sqlite")
    )
    reports = asyncio.run(pilot.measure(sampler, tmp_path / "run"))
    for f in "DFS":
        assert reports[f]["construction"]["training"]["calls"] == 10
        assert reports[f]["direct"]["executed"] == 20
        assert reports[f]["compiled"]["success"] is None
        assert len((tmp_path / "run" / f / "rows.jsonl").read_text().splitlines()) == 50
