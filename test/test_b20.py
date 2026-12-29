import pytest

from jdsl_harness.eval.workflows import b20, public


def test_observable_grouping():
    # Opaque record identifiers are not features.
    assert b20.key("D", {"a": "feed", "b": "feed"}) == b20.key("D", {"x": "feed", "z": "feed"})
    assert b20.key("D", {"a": "feed"}) != b20.key("D", {"a": "feed", "b": "feed"})
    request = dict(methods=["log", "ratio"], model="rate", tolerance=1e-8)
    for diff in [dict(model="decay"), dict(tolerance=0.01), dict(extra=True)]:
        assert b20.key("S", request) != b20.key("S", {**request, **diff})
    assert b20.key("S", request) == b20.key("S", dict(reversed(request.items())))


def test_fresh_panel():
    roots = b20.panel()
    assert len(roots) == 60
    assert all(r.split == "evaluation" for r in roots)
    assert len(public.validate(public.portfolio() + roots)) == 150
    for f in "DFS":
        for c in range(1, 6):
            assert len([r for r in roots if r.family == f and r.condition == c]) == 4


def test_training_only_build_and_routing(tmp_path):
    from pathlib import Path

    from jdsl_harness.eval.workflows.b18_tinker import MODELS

    raw = Path("benchmarks/v0.1/raw/b19-01")
    if not raw.is_dir():
        pytest.skip("requires unpacked B19 live archive")
    for m, slug in zip(MODELS, ["deepseek", "qwen"], strict=True):
        folder = tmp_path / slug
        library = b20.build(raw / slug, folder, m)
        assert library["training"]["executed"] == 30
        assert sum(x["received"] for x in library["groups"].values()) == library["training"]["success"]
        assert b20.choose(library, "S", {"model": "unknown"}) is None
        for c in b20.panel():
            host = c.fresh()
            result = b20.choose(library, c.family, host.request)
            assert not host.audit
            if result:
                assert result["admitted"]
                assert result["key"] == b20.key(c.family, host.request)
                assert result["artifact"]
                assert not result["issues"]


def test_two_independent_dispatches_on_miss(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace

    c = b20.b18_families.split("D")[1][0]
    root = tmp_path / "qwen"
    root.mkdir()
    prompt_owners = []

    async def send(messages, owner, records):
        prompt_owners.append(owner)
        records.append(dict(input_tokens=12, output_tokens=2, usd=0.001))
        return "invalid"

    fake = SimpleNamespace(
        model=b20.MODELS[1],
        rate={},
        capability={},
        failed=False,
        generate=send,
        ledger=SimpleNamespace(exposure=lambda: 0),
    )
    plan = dict(concurrency=1, inputs=public.validate([c]), routes={"qwen": {c.name: None}})
    monkeypatch.setattr(b20, "load_frozen", lambda *args: (plan, [c], dict(groups={})))
    asyncio.run(b20.evaluate(fake, tmp_path, "test"))
    assert prompt_owners == [f"B20/qwen/direct/{c.name}", f"B20/qwen/selective/{c.name}"]


def test_no_break_even_from_randomly_cheaper_fallback():
    from jdsl_harness.eval.workflows.b20_report import metrics

    def result(k, route="live", usd=0.01, success=True, errors=0):
        return dict(
            case=k,
            route=route,
            success=success,
            executed=True,
            incorrect_effects=errors,
            calls=int(usd > 0),
            seconds=1,
            input_tokens=12,
            output_tokens=2,
            usd=usd,
            input_hash=k,
        )

    baseline = [result("x"), result("y")]
    selective = [result("x", "package", 0), result("y", usd=0.005)]
    m = metrics(baseline, selective, 0.04)
    assert m["break_even_tasks"] == 8 and m["routing_precision"] == 1
    assert metrics(baseline, [result("x", usd=0.005), result("y")], 0.04)["break_even_tasks"] is None
    selective[0]["success"] = False
    assert metrics(baseline, selective, 0.04)["break_even_tasks"] is None
    with pytest.raises(ValueError):
        metrics(baseline, [selective[1], selective[1]], 0.04)


def test_router_is_closed_on_mismatch_and_rejection():
    request = dict(model="rate", tolerance=1e-8, methods=["log", "ratio"])
    marker = b20.key("S", request)
    item = dict(key=marker, interface="S", admitted=True, artifact="frozen")
    library = dict(groups={marker: item})
    assert b20.choose(library, "S", request) is item
    assert b20.choose(library, "S", {**request, "methods": ["ratio"]}) is None
    assert b20.choose(library, "S", {**request, "model": "decay"}) is None
    item["interface"] = "F"
    with pytest.raises(ValueError, match="identity"):
        b20.choose(library, "S", request)
    item["admitted"] = False
    assert b20.choose(library, "S", request) is None
