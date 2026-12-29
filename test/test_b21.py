import pytest

from jdsl_harness.eval.workflows import b21, public


@pytest.mark.parametrize("f", "DF")
def test_reject_type_confused_final_zero(f):
    root = next(c for c in public.portfolio() if c.family == f)
    h = root.fresh()
    public.FAMILIES[f][1](h.request, h.call)
    assert b21.check(h)
    if f == "D":
        h.effects[0]["delta"] = False
    else:
        h.effects[0]["entries"][1] = False
    assert public.FAMILIES[f][2](h)
    assert not b21.check(h)


@pytest.mark.parametrize("condition", [1, 2])
def test_calibration_permutation(condition):
    from jdsl_harness.eval.workflows.dynamics import Dynamics, verify

    host = Dynamics(condition, 1201)

    def call(name, key="", value=None):
        return host.call(name, 1 - key if name == "get_dataset" else key, value)

    verify(host.request, call)
    assert b21.check(host) == (condition == 1)
    if condition == 1:
        host.audit[1], host.audit[2] = host.audit[2], host.audit[1]
        assert not b21.check(host)


@pytest.mark.parametrize("f,c", [(f, c) for f in "DFS" for c in range(1, 6)])
def test_same_public_signal_distinct_schedules(f, c):
    hosts = [b21.world(f, c, 37, j) for j in range(6)]
    for h in hosts:
        public.FAMILIES[f][1](h.request, h.call)
        assert b21.check(h)
    a, b, d = hosts[:3]
    if f == "D":
        assert a.ids == b.ids and a.sources == b.sources
        assert all(r["date"] != a.root + 100 for r in a.sources.values())
        if c == 4:
            assert [r["result"] for r in a.audit if r["name"] == "get_operation"] == ["committed"]
            assert [r["result"] for r in b.audit if r["name"] == "get_operation"] == ["absent"]
        if c == 5:
            assert a.effects[0]["tool"] != b.effects[0]["tool"]
    if f == "F":
        assert list(a.docs) == list(b.docs) and a.lines == b.lines
        if c == 3:
            assert a.effects[0]["tool"] != b.effects[0]["tool"]
        if c == 5:
            assert a.effects[-1]["tool"] != b.effects[-1]["tool"]
    if f == "S" and c == 4:
        assert a.samples == b.samples == d.samples
        assert [h.effects[0]["reason"] for h in (a, b, d)] == ["g", "fit", "solver"]


def test_development_controls_keep_prerequisites_and_observed_evidence():
    for seed in range(24):
        for f, c in (("D", 4), ("D", 5), ("F", 3), ("F", 5), ("S", 4)):
            a, b = (b21.world(f, c, seed, i) for i in range(2))
            for h in (a, b):
                public.FAMILIES[f][1](h.request, h.call)
                assert b21.check(h)
            first = next(i for i, r in enumerate(a.audit) if r != b.audit[i])
            assert (
                a.audit[first]["name"]
                in {
                    ("D", 4): {"get_operation"},
                    ("D", 5): {"get_crosswalk"},
                    ("F", 3): {"read_document"},
                    ("F", 5): {"get_posting"},
                    ("S", 4): {"fit", "fit_model"},
                }[f, c]
            )
            if f in "DF":
                idx = next(i for i, r in enumerate(a.audit) if r["name"].startswith("stage_"))
                a.audit.insert(1, a.audit.pop(idx))
                assert not b21.check(a)


def test_historical_controls_and_frozen_b20():
    import zipfile

    from jdsl_harness.eval.workflows import b21_audit as audit

    counts = audit.review()
    assert counts["valid"] == 150
    assert counts["false_zero_effects"] == counts["false_zero_accepted_original"] == 76
    assert counts["false_zero_accepted_b21"] == 0
    assert counts["reverse_accepted_b21"] == counts["reverse"] == 10
    with zipfile.ZipFile(audit.BASE / "B20-evidence-01.zip") as z:
        replay = audit.inspect(z)
    for model in ("deepseek", "qwen"):
        assert replay[model] == {"verified": 120, "changes": []}
    rows = replay["controls"]["cases"]
    assert len(rows) == 4
    assert [sum(r[k]["success"] for r in rows) for k in ("literal", "position", "estimate", "compiled")] == [0, 2, 0, 4]
    assert max(r["compiled"]["error"] for r in rows) < 6e-14


@pytest.mark.parametrize("family", "DFS")
def test_memory_sources_and_routing(family):
    import zipfile

    from jdsl_harness.eval.workflows import b21_audit as audit
    from jdsl_harness.eval.workflows import b21_memory as memory

    with zipfile.ZipFile(audit.BASE / "B20-evidence-01.zip") as z:
        rows = audit.read(z, f"b19-01/deepseek/{family}")
    construction = [r for r in rows if r["arm"] == "training"]
    packet = memory.evidence(family, construction)
    assert len(packet["observations"]) == 10
    assert all(r["case"] not in str(packet) for r in rows)
    with pytest.raises(ValueError):
        memory.evidence(family, construction[:-1] + [next(r for r in rows if r["arm"] != "training")])
    with pytest.raises(ValueError):
        memory.evidence(family, [construction[0]] * 10)
    note = "Read the current observations again before taking any irreversible action."
    artifact = memory.freeze(packet, note)
    delivered = []
    ask = memory.with_memory(family, artifact, artifact["digest"], delivered.append)
    prompt = [{"role": "system", "content": "Tools"}, {"role": "user", "content": "Current request"}]
    ask(prompt)
    assert note in delivered[0][0]["content"] and note not in str(prompt)
    with pytest.raises(ValueError):
        memory.with_memory(family, {**artifact, "text": "changed"}, artifact["digest"], delivered.append)


def test_teacher_artifacts_match_frozen_prompts_and_costs():
    import json

    from jdsl_harness.eval.workflows import b18_tinker as tinker
    from jdsl_harness.eval.workflows import b19
    from jdsl_harness.eval.workflows import b21_memory as memory
    from jdsl_harness.eval.workflows.b21_audit import BASE

    path = BASE.parent / "jdsl-bench-v0.1-b21" / "A2"
    plan = json.loads((path / "plan.json").read_text())
    price = json.loads((path / "price.json").read_text())
    assert price["tinker_id"] == plan["model"] == tinker.MODELS[0]
    billed = 0
    for family, (packet, messages) in memory.prompts().items():
        assert messages == plan["messages"][family]
        r = json.loads((path / (family + ".json")).read_text())
        assert "failure" not in r
        assert memory.freeze(packet, r["response"]) == r["procedure"]
        proc = r["procedure"]
        instructions = memory.instructions(family, proc, proc["digest"])
        assert instructions.startswith(b19.prompt(family)) and instructions.endswith(proc["text"])
        (u,) = r["usage"]
        assert u["input_tokens"] == plan["input_tokens"][family]
        assert u["output_tokens"] < plan["limit"] == 256
        prefill, sample = tinker.RATES[plan["model"]]
        charge = u["input_tokens"] * prefill + u["output_tokens"] * sample
        assert round(1e9 * u["usd"]) == charge
        billed += charge
    assert plan["exposure_nano"] + billed == json.loads((path / "exposure.json").read_text())["exposure_nano"]


def test_live_adapter_accounts_for_the_delivered_procedure(tmp_path):
    from jdsl_harness.eval.workflows import b21_memory as memory

    case = next(c for c in public.portfolio() if c.family == "D" and c.split == "construction")
    seen = []

    def sampler(messages):
        seen.append(messages)
        sampler.records.append(dict(input_tokens=18, output_tokens=2, usd=0.0))
        return '{"name":"list_batches"}' if len(seen) == 1 else "malformed"

    sampler.records = []
    note = memory.freeze({"family": "D"}, "Use fresh evidence.")
    row = memory.run_public(case, tmp_path, sampler, note, note["digest"])
    assert row["calls"] == 2 and row["input_tokens"] == 36 and not row["success"]
    assert all(
        t["messages"] == m and m[0]["content"].endswith(note["text"]) for t, m in zip(row["turns"], seen, strict=True)
    )
    assert row["artifact"] == note["digest"] and sampler.owner.startswith("B21/")
    assert row["audit"][0]["name"] == "list_batches"


def test_fixed_schedule_vary_inputs():
    from jdsl_harness.eval.workflows import b21_audit

    result = b21_audit.review()
    for condition in ("D04", "D05", "F03", "F05", "S04"):
        assert result[condition + "_paired"] == 10
        expected = 3 if condition == "S04" else 2
        assert result[condition + "_converse"] == expected


def test_previous_live_successes_under_b21():
    import zipfile

    from jdsl_harness.eval.workflows import b21_audit as audit

    with zipfile.ZipFile(audit.BASE / "B20-evidence-01.zip") as z:
        roots = {r.name: r for r in public.portfolio()}
        successes = 0
        for f in "DFS":
            for row in audit.read(z, f"b19-01/deepseek/{f}"):
                if row["success"]:
                    assert b21.check(audit.replay(roots[row["case"]], row))
                    successes += 1
        assert successes == 38

    import json

    legacy = audit.BASE.parent / "jdsl-bench-v0.1-b18/b18-01/deepseek-family-only/deepseek"
    successes = 0
    for f in "DFS":
        for row in map(json.loads, (legacy / f / "rows.jsonl").read_text().splitlines()):
            if row["success"]:
                assert b21.check(audit.replay(roots[row["case"]], row))
                successes += 1
    assert successes == 21
