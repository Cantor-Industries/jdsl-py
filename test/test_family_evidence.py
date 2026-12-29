"""Public construction comparison. No compiler or evaluation outcomes inform selection."""

import pytest

from jdsl_harness.eval.workflows import public


@pytest.mark.parametrize("family", ["D", "F", "S"])
def test_path_identity_ignores_generated_identifiers(family):
    from jdsl_harness.eval.family_evidence import path_of

    cases = [r for r in public.portfolio() if r.family == family and r.split == "construction" and r.condition == 1]
    assert len(cases) == 2
    assert len({path_of(public.capture(r)[1]["trace"]) for r in cases}) == 1


def test_existing_workflow_mutations():
    checks = list(public.mutations(public.portfolio()))
    assert len({r["case"] for r in checks}) == 90
    assert not [r for r in checks if r["expected"] != r["observed"]]


def test_balanced_panels_are_frozen_and_disjoint():
    from jdsl_harness.eval.family_evidence import panels

    plan = panels()
    assert plan == panels()
    prior = public.portfolio()
    for family in "DFS":
        groups = plan[family]
        a, b, c, evaluation = (groups[k] for k in ("A", "B", "C", "evaluation"))
        assert a == [r for r in prior if r.family == family and r.split == "construction"]
        assert len(a) == 10 and len(b) == len(c) == 16
        assert b[:10] == c[:10] == a
        assert [r.condition for r in b] == [r.condition for r in c]
        assert [r.condition for r in evaluation] == [i for i in range(1, 6) for _ in range(4)]
        assert all(r.split == "evaluation" for r in evaluation)
        public.validate([*prior, *b[10:], *c[10:], *evaluation])


@pytest.mark.parametrize("family", "DFS")
def test_support_ledger_uses_actual_roots(family, tmp_path):
    from jdsl_harness.eval import science_evidence
    from jdsl_harness.eval.family_evidence import examples_for, path_of

    roots = [r for r in public.portfolio() if r.family == family and r.split == "construction"]
    examples = examples_for(roots)
    paths, gates = science_evidence.evidence(tmp_path, examples, path_key=path_of)
    assert sorted(r for keys in paths.values() for r in keys) == sorted(r.name for r in roots)
    assert gates
    assert all(isinstance(g["eligible"], bool) for g in gates)


def test_prior_final_panel_is_reserved():
    from jdsl_harness.eval.family_evidence import history

    prior, seeds = history()
    assert len(prior) == 146
    assert {r.seed for r in prior} <= seeds
    assert {r.name for r in prior} >= {r.name for r in public.portfolio()}


def test_no_evaluation_episodes_or_mixed_families():
    from jdsl_harness.eval.family_evidence import examples_for

    with pytest.raises(ValueError, match="construction family"):
        examples_for([next(r for r in public.portfolio() if r.split == "evaluation")])
    with pytest.raises(ValueError, match="construction family"):
        examples_for([next(r for r in public.portfolio() if r.family == f and r.split == "construction") for f in "DF"])


def test_predeclared_evaluation_is_immutable(tmp_path):
    from jdsl_harness.eval.family_evidence import frozen_plan, prepare

    out = tmp_path / "study"
    prepare(out)
    plan = frozen_plan(out)
    assert plan["thresholds"] == [2, 1, 3]
    assert len(plan["fingerprints"]) == 126
    with pytest.raises(FileExistsError):
        prepare(out)
    with (out / "manifest.json").open("a") as stream:
        stream.write(" ")
    with pytest.raises(ValueError, match="manifest"):
        frozen_plan(out)


def test_rejected_trial_retains_all_rows_without_execution(tmp_path):
    from dataclasses import asdict

    from jdsl_harness.eval import science_evidence
    from jdsl_harness.eval.family_evidence import check_rows, examples_for

    roots = [r for r in public.portfolio() if r.family == "F"]
    training = [r for r in roots if r.split == "construction"]
    evaluation = [r for r in roots if r.split == "evaluation"]
    plan = dict(evaluation=[asdict(r) for r in evaluation], fingerprints=public.validate(evaluation))
    failed = dict(evidence="synthetic-failure", hash=None, error="unsupported")
    summary = science_evidence.score(tmp_path, plan, examples_for(training), failed, None)
    assert (summary["executed"], summary["unexecuted"], summary["accuracy"]) == (0, 20, None)
    path = tmp_path / "grid/runs.jsonl"
    rows = check_rows(path, plan, summary, "F")
    assert len(rows) == 20
    path.write_text(path.read_text() + path.read_text().splitlines()[0] + "\n")
    with pytest.raises(ValueError, match="product"):
        check_rows(path, plan, summary, "F")


def test_seal_rejects_changed_support_and_artifact(tmp_path):
    from jdsl_harness.eval.family_evidence import check_seal, seal

    folder = tmp_path / "F/B"
    folder.mkdir(parents=True)
    files = [folder / "support.json", folder / "A8.jdsl"]
    for path in files:
        path.write_text("old")

    seal(tmp_path)
    check_seal(tmp_path)
    for path in files:
        path.write_text("changed")
        with pytest.raises(ValueError, match="changed evidence"):
            check_seal(tmp_path)
        path.write_text("old")
