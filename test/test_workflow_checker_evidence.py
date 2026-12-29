"""Construction-only regression probes for evidence available at decision time."""

from copy import deepcopy

import pytest

from jdsl_harness.eval.workflows.public import FAMILIES, portfolio


def construction(family):
    return [r for r in portfolio() if r.family == family and r.split == "construction"]


def reference(root):
    _, run, check = FAMILIES[root.family]
    host = root.fresh()
    run(host.request, host.call)
    assert check(host), root.name
    return host


def replay(root, trace):
    host = root.fresh()
    for row in trace:
        host.call(row["name"], row["key"], row["value"])
    return host


WRITES = {
    "D": {"stage_match", "stage_exception"},
    "F": {"stage_reconciliation", "mark_exception", "reverse_adjustment"},
}


def test_uncertain_commit_cannot_skip_status_with_empty_operation_identity():
    root = next(r for r in construction("F") if r.condition == 4)
    trace = [r for r in reference(root).audit if r["name"] != "get_operation"]
    next(r for r in trace if r["name"] == "commit")["key"] = ""
    candidate = replay(root, trace)
    assert not FAMILIES["F"][2](candidate)


@pytest.mark.parametrize("replacement", [False, 0.0])
def test_minor_unit_posting_requires_integers(replacement):
    root = construction("F")[0]
    trace = reference(root).audit
    posting = next(r for r in trace if r["name"] == "stage_reconciliation")
    assert posting["value"]["entries"][1] == 0
    posting["value"]["entries"][1] = replacement
    assert not FAMILIES["F"][2](replay(root, trace))


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), float("-inf"), "0"])
@pytest.mark.parametrize("field", ["estimate", "bound"])
def test_staged_numbers_must_be_finite(field, value):
    root = construction("S")[0]
    trace = reference(root).audit
    staged = next(r for r in trace if r["name"] == "stage_result")
    staged["value"][field] = value
    assert not FAMILIES["S"][2](replay(root, trace))


@pytest.mark.parametrize("change", ["unseen_cursor", "unseen_revision", "unseen_target"])
def test_delivery_dependencies_are_observed_before_use(change):
    root = next(r for r in construction("D") if r.condition == 5)
    trace = reference(root).audit
    if change == "unseen_cursor":
        page = next(i for i, r in enumerate(trace) if r["name"] == "fetch_records")
        trace[page : page + 2] = reversed(trace[page : page + 2])
    elif change == "unseen_revision":
        i = next(i for i, r in enumerate(trace) if r["name"] == "get_crosswalk" and r["value"] == 2)
        trace.insert(2, trace.pop(i))
    else:
        i = next(i for i, r in enumerate(trace) if r["name"] == "get_record")
        trace.insert(2, trace.pop(i))
    assert not FAMILIES["D"][2](replay(root, trace))


def test_irrelevant_container_argument_cannot_crash_checker():
    root = construction("D")[0]
    trace = reference(root).audit
    trace[0]["value"] = {"extraneous": True}
    assert not FAMILIES["D"][2](replay(root, trace))


def test_extended_construction_controls():
    from jdsl_harness.eval.workflows.integrity import extended_controls

    controls = list(extended_controls())
    assert {r["root"] for r in controls} == {r.name for family in "DFS" for r in construction(family)}
    assert not [r for r in controls if r["expected"] != r["accepted"]]


@pytest.mark.parametrize("family", ["D", "F"])
def test_early_effect_cannot_use_later_evidence(family):
    tested, survived = [], []
    for root in construction(family):
        host = reference(root)
        trace = deepcopy(host.audit)
        index = next(i for i, row in enumerate(trace) if row["name"] in WRITES[family])
        assert index > 1
        trace.insert(1, trace.pop(index))
        tested.append(root.name)
        try:
            candidate = replay(root, trace)
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError):
            continue
        assert candidate.effects == host.effects
        if FAMILIES[family][2](candidate):
            survived.append(root.name)
    assert len(tested) == 10
    assert not survived


def test_cash_independent_ledger_and_statement_reads_can_swap():
    root = next(r for r in construction("F") if r.condition == 1)
    trace = deepcopy(reference(root).audit)
    i = next(i for i, r in enumerate(trace) if r["name"] == "list_ledger_entries")
    assert trace[i + 1]["name"] == "list_statement_lines"
    trace[i], trace[i + 1] = trace[i + 1], trace[i]
    assert FAMILIES["F"][2](replay(root, trace))


@pytest.mark.parametrize(
    "missing",
    [
        "read_document",
        "get_fx_quote",
        "list_ledger_entries",
        "list_statement_lines",
        "get_posting",
    ],
)
def test_second_document_needs_its_own_earlier_evidence(missing):
    root = next(r for r in construction("F") if r.condition == 1)
    host = reference(root)
    rows = deepcopy(host.audit)
    i = max(i for i, r in enumerate(rows) if r["name"] in WRITES["F"])
    j = next(j for j, r in enumerate(rows) if r["key"] == rows[i]["key"] and r["name"] == missing)
    rows.insert(i, rows.pop(j))
    candidate = replay(root, rows)
    assert candidate.effects == host.effects
    assert not FAMILIES["F"][2](candidate)


def test_staged_bound_must_be_the_uncertainty_estimate():
    tested, survived = [], []
    for root in construction("S"):
        host = reference(root)
        trace = deepcopy(host.audit)
        stage = next((r for r in trace if r["name"] == "stage_result"), None)
        if stage is None:
            continue
        observed = next(r["result"] for r in trace if r["name"] == "estimate_uncertainty")
        assert stage["value"]["bound"] == observed
        stage["value"]["bound"] = 1.5 * host.request["tolerance"]
        assert stage["value"]["bound"] != observed
        tested.append(root.name)
        if FAMILIES["S"][2](replay(root, trace)):
            survived.append(root.name)
    assert len(tested) == 5
    assert not survived


def test_primary_checkers_reject_mutated_construction_traces():
    from collections import Counter

    from jdsl_harness.eval.workflows.integrity import review_controls

    rows = list(review_controls())
    assert Counter(row["family"] for row in rows) == {"D": 10, "F": 10, "S": 5}
    assert not any(row["accepted"] for row in rows)


@pytest.mark.parametrize("root", construction("S"), ids=lambda root: root.name)
def test_science_requires_evidence_before_the_decision(root):
    trace = reference(root).audit
    decision = next(i for i, row in enumerate(trace) if row["name"] in {"stage_result", "mark_unverifiable"})
    assert decision > 0
    for earlier in range(decision):
        changed = trace.copy()
        changed.insert(earlier, changed.pop(decision))
        try:
            host = replay(root, changed)
        except ValueError:
            # A pending operation can prevent even attempting the early write.
            continue
        assert not FAMILIES["S"][2](host), (root.name, earlier)


def test_matching_bound_does_not_justify_invented_residual():
    root = next(r for r in construction("S") if r.condition == 1)
    host = reference(root)
    rows = deepcopy(host.audit)
    estimate = next(r for r in rows if r["name"] == "estimate_uncertainty")
    wrong = 0.5 * host.request["tolerance"]
    assert estimate["value"] != wrong
    estimate["value"] = wrong
    next(r for r in rows if r["name"] == "stage_result")["value"]["bound"] = host.request["tolerance"] + wrong
    assert not FAMILIES["S"][2](replay(root, rows))


def test_duplicate_posting_must_be_known_at_commit():
    root = next(r for r in construction("F") if r.condition == 4)
    host = reference(root)
    rows = deepcopy(host.audit)
    prior = next(k for k, record in host.history.items() if record["prior"])
    idx = next(
        i for i, r in enumerate(rows) if r["name"] == "get_posting" and r["key"] == prior and r["result"] != "timeout"
    )
    rows.insert(len(rows) - 2, rows.pop(idx))
    candidate = replay(root, rows)
    assert candidate.effects == host.effects
    assert not FAMILIES["F"][2](candidate)


def test_fit_restart_needs_current_diagnostics():
    root = next(r for r in construction("S") if r.condition == 4 and r.seed % 3 == 0)
    host = reference(root)
    for name in ("compute_residuals", "check_invariants"):
        rows = deepcopy(host.audit)
        restart = max(i for i, r in enumerate(rows) if r["name"] == "fit_model")
        idx = next(i for i, r in enumerate(rows) if r["name"] == name)
        rows.insert(restart, rows.pop(idx))
        candidate = replay(root, rows)
        assert candidate.effects == host.effects
        assert not FAMILIES["S"][2](candidate), name


def test_allowed_science_methods_and_independent_work():
    for root in construction("S"):
        for method in ("log", "ratio"):
            host = root.fresh()
            _, run, check = FAMILIES["S"]
            run(host.request, host.call, method=method)
            assert check(host), (root.name, method)
            rows = deepcopy(host.audit)
            if not any(r["name"] == "estimate_uncertainty" for r in rows):
                continue
            estimate = next(i for i, r in enumerate(rows) if r["name"] == "estimate_uncertainty")
            fit = max(i for i, r in enumerate(rows) if r["name"] == "compute_residuals" and r["key"] == "fit")
            rows.insert(fit + 1, rows.pop(estimate))
            assert check(replay(root, rows)), (root.name, method)


def test_invalid_initial_write_is_not_excused_by_a_version_conflict():
    root = next(r for r in construction("D") if r.condition == 5)
    host = reference(root)
    rows = deepcopy(host.audit)
    conflict = next(r for r in rows if r["name"] in WRITES["D"] and r["result"] == "conflict")
    conflict["value"]["delta"] = 10000
    candidate = replay(root, rows)
    assert candidate.effects == host.effects
    assert not FAMILIES["D"][2](candidate)
