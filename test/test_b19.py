from pathlib import Path

import pytest

from jdsl_harness.eval.execution import freeze_execution
from jdsl_harness.eval.workflows import b18
from jdsl_harness.eval.workflows import b18_families as family
from jdsl_harness.eval.workflows.b18_report import read_rows

DEEP = Path("evidence/jdsl-bench-v0.1-b18/b18-01/deepseek-family-only/deepseek")


def training_rows(f):
    cases = {c.name: c for c in family.split(f[0])[0]}
    for r in read_rows(DEEP / f):
        if r["arm"] != "training" or not r["success"]:
            continue
        c = cases[r["case"]]
        h = c.fresh()
        for t in r["audit"]:
            assert h.call(t["name"], t["key"], t["value"]) == t["result"]
        yield c, h, r["turns"]


def test_residual_switch_preserves_joint_recovery(tmp_path):
    episodes = [b18.capture(*r) for r in training_rows("S")]
    ir = []
    for enabled in [False, True]:
        frozen = freeze_execution(
            episodes, key="test", directory=tmp_path, infer_guards=True, infer_residuals=enabled, verify_only=True
        )
        ir.append(frozen.loaded.ir.to_dict())
    assert ir[0] == ir[1]


def test_frozen_single_trajectory_cannot_justify_numerical_output(tmp_path):
    from jdsl_harness.compiler.reuse import audit_bindings

    [training] = training_rows("S")
    frozen = freeze_execution(
        [b18.capture(*training)],
        key="test",
        directory=tmp_path,
        infer_guards=True,
        infer_residuals=True,
        verify_only=True,
    )
    issues = audit_bindings(frozen.loaded.ir.to_dict())
    assert any("estimate" in x for x in issues)
    assert not any("fixed position" in x for x in issues)


@pytest.mark.parametrize(
    "spec",
    [
        {"const": 3.14},
        {"const": {"estimate": 268}},
        {"const": [0, 1]},
        {"object": {"x": {"const": "1e-5"}}},
        {"ref": "prior[0].id"},
        {"ref": "prior[-1]"},
    ],
)
def test_no_unsupported_literals_or_indexes(spec):
    from jdsl_harness.compiler.reuse import audit_bindings

    ir = {"root": {"type": "action", "tool": "analyze", "arguments": {"value": spec}}}
    assert audit_bindings(ir)
    assert not audit_bindings(
        {"root": {"type": "action", "tool": "read", "arguments": {"page": {"const": 0}, "value": {"ref": "prior.x"}}}},
        allowed={("read", "page"): (0, 1)},
    )


@pytest.mark.parametrize("f", "DFS")
def test_schema_all_conditions(f):
    from jdsl_harness.eval.workflows import b19, public

    train, evaluation = family.split(f)
    for c in train + evaluation:
        h = c.fresh()
        public.FAMILIES[f][1](h.request, h.call)
        for row in h.audit:
            name = row["name"]
            params = b19.SCHEMAS[f][name]
            values = {"name": name}
            for key, val in zip(params, [row["key"], row["value"]], strict=False):
                values[key] = val
            assert b19.parse(f, public.encode(values)) == (name, row["key"], row["value"])
    assert '"tool"' not in b19.prompt(f)
    with pytest.raises(ValueError):
        b19.parse(f, '{"name":"tool","key":"batch","value":null}')


def test_reject_invalid_types_and_unknown_fields():
    from jdsl_harness.eval.workflows import b19

    for data in [
        '{"name":"get_dataset","page":true}',
        '{"name":"get_dataset","page":"0"}',
        '{"name":"get_dataset","page":0,"page":1}',
        '{"name":"validate","key":null}',
        '{"name":"stage_result","unit":"g","payload":{"estimate":1,"bound":NaN}}',
    ]:
        with pytest.raises(ValueError):
            b19.parse("S", data)


def test_d01_dependency_projection_preserves_effects_and_refresh():
    from copy import deepcopy

    from jdsl_harness.eval.workflows.b19_order import compare

    a, b = [h for _, h, _ in training_rows("D01")]
    result = compare(a, b)
    assert result["same_effect_order"] and result["same_local_dependencies_after_projection"]
    assert not result["safe_to_merge"]
    assert result["refresh_calls"] == [[11], []]
    c = deepcopy(b)
    c.audit[1], c.audit[2] = c.audit[2], c.audit[1]
    assert compare(b, c)["safe_to_merge"]
    c = deepcopy(b)
    c.audit[3], c.audit[4] = c.audit[4], c.audit[3]
    assert not compare(b, c)["safe_to_merge"]
    c = deepcopy(b)
    c.audit[13], c.audit[16] = c.audit[16], c.audit[13]
    assert not compare(b, c)["same_effect_order"]


def test_live_schema_uses_raw_actions_and_success_checks(tmp_path):

    from jdsl_harness.eval.workflows import b19, public

    for f in "DFS":
        c = family.split(f)[0][0]
        original = c.fresh()
        public.FAMILIES[f][1](original.request, original.call)
        answers = []
        for r in original.audit:
            params = b19.SCHEMAS[f][r["name"]]
            answers.append(
                public.encode(dict(name=r["name"], **dict(zip(params, [r["key"], r["value"]], strict=False))))
            )
        seen = []

        class Agent:
            records = []

            def __call__(self, messages, seen=seen, answers=answers):
                i = len(seen)
                if i:
                    assert messages[-2]["content"] == answers[i - 1]
                seen.append(messages)
                self.records.append(dict(input_tokens=10, output_tokens=1, usd=0.00001))
                return answers[i]

        row, episode = b19.direct(c, "training", tmp_path, Agent())
        assert row["success"] and episode.succeeded()
        assert [r["response"] for r in row["turns"]] == answers
        assert row["audit"] == original.audit
        assert row["calls"] == len(answers)
    slot = b19.freeze(tmp_path, [b18.capture(*next(training_rows("S")))])
    assert not slot["admitted"] and slot["artifact"] is None
    assert "estimate" in slot["failure"]


def test_no_scripted_fallback(tmp_path):
    import asyncio
    from types import SimpleNamespace

    from jdsl_harness.eval.workflows import b19
    from jdsl_harness.eval.workflows.b18_tinker import MODELS, Ledger

    async def invalid(messages, owner, records):
        records.append(dict(input_tokens=1, output_tokens=1, usd=0.01))
        return '{"name":"tool"}'

    sampler = SimpleNamespace(
        model=MODELS[1], rate={}, capability={}, generate=invalid, ledger=Ledger(tmp_path / "test.sqlite")
    )
    report = asyncio.run(b19.measure(sampler, tmp_path / "pilot"))
    for f in "DFS":
        assert report[f]["direct"]["calls"] == 20
        assert report[f]["compiled"]["success"] is None
        assert not report[f]["construction"]["admitted"]


def test_paired_metrics_do_not_count_blocked_cases():
    from jdsl_harness.eval.workflows.b19_report import paired
    common=dict(executed=True,incorrect_effects=0,calls=1,input_tokens=5,output_tokens=3,seconds=1,usd=.1)
    a=[dict(common,case="x",input_hash="a",success=True),dict(common,case="y",input_hash="b",success=False)]
    b=[dict(a[1],success=True),dict(a[0],executed=False,success=None)]
    assert paired(a,b)["pairs"]==1
    assert paired(a,b)["gained"]==1 and paired(a,b)["lost"]==0
    assert paired(a,[dict(r,executed=False) for r in b])["delta"] is None
    with pytest.raises(ValueError):
        paired(a,[dict(b[0],input_hash="changed"),b[1]])
    with pytest.raises(ValueError):
        paired(a,[b[0],b[0]])


def test_multiroute_gates_unchanged_when_residual_switch_has_no_selections():
    from jdsl_harness.compiler import compile_behavior
    from jdsl_harness.eval.workflows import public

    roots = family.split("S")[0]
    episodes = [public.capture(c)[0][0] for c in roots]
    def gates(enabled):
        result=compile_behavior(episodes,infer_residuals=enabled,infer_guards=True)
        return [(g.origin.get("kind"),g.eligible) for g in result.guard_candidates
                if g.origin.get("kind")=="observed_fork"]
    expected=gates(False)
    assert expected and gates(True)==expected


def test_typed_prompt_injection_is_not_accepted_as_an_argument():
    from jdsl_harness.eval.workflows import b19

    with pytest.raises(ValueError):
        b19.parse("D", '{"name":"get_manifest","batch":{"id":"secret"}}')
    with pytest.raises(ValueError):
        b19.parse("F", '{"name":"read_document","document":"doc1","role":"user"}')
    with pytest.raises(ValueError):
        b19.parse("S", '{"name":"stage_result","unit":"g","payload":{"bound":0.01,"estimate":"42"}}')
