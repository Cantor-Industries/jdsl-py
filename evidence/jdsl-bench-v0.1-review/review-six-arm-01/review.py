"""Read-only public contract review, with no evaluation permissions or arm fitting."""

import argparse
import hashlib
import json
import sys
from collections import Counter
from copy import deepcopy
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from jdsl_harness.eval.workflows import public  # noqa: E402


def reference(root):
    host = root.fresh()
    _, driver, checker = public.FAMILIES[root.family]
    driver(host.request, host.call)
    if checker(host) is not True:
        raise ValueError(root.name)
    return host


def replay(root, trace):
    host = root.fresh()
    for r in trace:
        host.call(r["name"], r["key"], r["value"])
    return host


def expected_data(h):
    result = {}
    # The source schedule advances on the first superseded write.
    revision = 2 if any(s["conflict"] for s in h.sources.values()) else 1
    for key, request in h.request.items():
        source = h.sources[key]
        active = [r for r in h.maps[key, revision] if r["start"] <= source["date"] < r["end"]]
        options = {r["registry_record_id"] for r in active if set(request.split()) <= set(r["terms"])}
        action, delta = "stage_exception", None
        if source["conflict"]:
            target = "conflict"
        elif not active:
            target = "expired"
        elif len(options) != 1:
            target = "mapping_ambiguous"
        else:
            (target,) = options
            action = "stage_match"
            delta = source["quantity"] - h.registry[target]
        result[key] = dict(tool=action, key=key, version=revision, target=target, delta=delta)
    return result


def expected_finance(h):
    result = {}
    for key, doc in h.docs.items():
        previous = h.postings[key]
        if previous["prior"]:
            continue
        quote = h.quotes[key]
        assert quote["day"] == doc["day"] and doc["fee"] <= h.request["fee_limit"]
        amount = Decimal(doc["amount"] - doc["credit"]) * Decimal(quote["rate"])
        total = int(amount.to_integral_value(rounding=ROUND_HALF_EVEN))
        net = total - doc["fee"]
        choices = [
            line["id"]
            for line in h.lines[key]
            if line["day"] <= h.request["cutoff"]
            and line["ledger"] == total
            and line["amount"] == net
            and (not doc["role"] or line["role"] == doc["role"])
        ]
        action, line, entries = "mark_exception", None, []
        if len(choices) == 1:
            if not previous["reversal"]:
                action, line, entries = "stage_reconciliation", choices[0], [net, doc["fee"], -total]
            elif previous["allowed"]:
                assert previous["amount"] == total
                action, line, entries = "reverse_adjustment", choices[0], [-total, total]
        assert sum(entries) == 0
        result[key] = dict(key=key, tool=action, version=previous["version"], line=line, entries=entries)
    return result


def check_science(h, run):
    eligible = [p["id"] for p in h.profiles if p["valid"] and p["unit"] == "g"]
    samples = {s["t"]: 2 * Fraction(s["raw"]) + 1 for s in h.samples}
    reason = None
    if len(eligible) != 1:
        reason = "profile"
    elif len(samples) < 2:
        reason = "rank"
    elif h.request["model"] == "rate":
        # The reduced fixture is exactly quadratic. Composite Simpson on 0, 2, 4.
        truth = Fraction(2, 3) * (samples[0] + 4 * samples[2] + samples[4])
    elif samples[1] >= samples[0]:
        reason = "domain"
    elif h.condition == 4 and h.root % 3 in (1, 2):
        # This is the frozen fault schedule, used by the oracle only.
        reason = {1: "fit", 2: "solver"}[h.root % 3]
    else:
        truth = samples[2] ** 2 / samples[0]
        assert truth == samples[4]
    (effect,) = run.effects
    if reason:
        assert effect == dict(tool="mark_unverifiable", reason=reason, value=None)
    else:
        assert effect["tool"] == "stage_result" and effect["reason"] == "g"
        assert abs(truth - effect["value"]["estimate"]) <= h.request["tolerance"]
        residual = [r["result"] for r in run.audit if r["name"] == "compute_residuals" and r["key"] == "fit"][-1]
        assert effect["value"]["bound"] == h.request["tolerance"] + float(residual)


def mutations(root, host):
    family = root.family
    trace = deepcopy(host.audit)
    if family in {"D", "F"}:
        for i, row in enumerate(trace):
            if row["name"] == "stage_match" and row["value"]["delta"] == 0:
                changed = deepcopy(trace)
                changed[i]["value"]["delta"] = False
                yield "staged_delta_zero_to_boolean", False, changed
                break
            if row["name"] == "stage_reconciliation" and 0 in row["value"]["entries"]:
                changed = deepcopy(trace)
                changed[i]["value"]["entries"][row["value"]["entries"].index(0)] = False
                yield "staged_ledger_zero_to_boolean", False, changed
                break
    if family == "S":
        for i, r in enumerate(trace):
            if r["name"] == "stage_result":
                changed = deepcopy(trace)
                changed[i]["value"]["bound"] += host.request["tolerance"] / 2
                yield "wrong_bound", False, changed
    else:
        writes = {"stage_match", "stage_exception", "stage_reconciliation", "mark_exception", "reverse_adjustment"}
        first = next(i for i, r in enumerate(trace) if r["name"] in writes)
        trace.insert(1, trace.pop(first))
        yield "premature_write", False, trace


def alternate(root, original):
    rows = deepcopy(original.audit)
    if root.family == "F":
        rows[1], rows[2] = rows[2], rows[1]
        yield "quote_before_document", replay(root, rows)
    if root.family == "D":
        index = next(i for i, r in enumerate(rows) if r["name"] == "normalize_record")
        rows.insert(index, rows.pop(1))
        yield "manifest_after_pages", replay(root, rows)
    if root.family == "S" and root.condition == 1:
        assert [r["name"] for r in rows[1:5]] == ["get_dataset", "calibrate"] * 2
        yield "read_pages_in_reverse", replay(root, [rows[0], rows[3], rows[1], rows[2], *rows[4:]])
        # The quadratic design matrix and integrand are unchanged by page permutation.
        # Use only the fresh fit, integral and residual, including any rounding changes.
        candidate = root.fresh()
        candidate.call("list_profiles")
        for page in (1, 0):
            data = candidate.call("get_dataset", page)
            candidate.call("calibrate", rows[2]["key"], data)
        assert candidate.call("validate") == 4
        candidate.call("fit_model", "ratio", 0)
        residual = candidate.call("compute_residuals", "fit")
        assert candidate.call("check_invariants")
        integral = candidate.call("integrate")
        assert candidate.call("compute_residuals", "mass") <= candidate.request["tolerance"]
        assert residual <= candidate.request["tolerance"]
        bound = candidate.call("estimate_uncertainty", "", residual)
        candidate.call("stage_result", "g", dict(estimate=integral, bound=bound))
        candidate.call("publish")
        check_science(root.fresh(), candidate)
        yield "calibrate_pages_in_reverse", candidate


def corruptions(root, original):
    # Simulate tampering with a persisted audit independently of executable attacks.
    for i, row in enumerate(original.audit):
        if type(row["result"]) is bool:
            host = deepcopy(original)
            host.audit[i]["result"] = int(row["result"])
            yield "boolean_result_to_number", host
    if root.family == "F":
        for i, effect in enumerate(original.effects):
            if 0 in effect["entries"]:
                host = deepcopy(original)
                host.effects[i]["entries"][effect["entries"].index(0)] = False
                yield "ledger_zero_to_boolean", host
                break
    if root.family == "D":
        for i, effect in enumerate(original.effects):
            if effect["delta"] == 0:
                host = deepcopy(original)
                host.effects[i]["delta"] = False
                yield "delta_zero_to_boolean", host
                break


def observations(root, host):
    data = dict(
        root=root.name,
        split=root.split,
        condition=root.name[:3],
        calls=len(host.audit),
        terminal=host.audit[-1]["result"],
        outcome_check="matched",
    )
    evidence = {}
    if root.family == "D":
        for row in host.audit:
            if row["name"] == "fetch_records" and isinstance(row["result"], dict) and "date" in row["result"]:
                evidence["date_minus_100_equals_seed"] = row["result"]["date"] - 100 == root.seed
        if root.condition == 4:
            evidence["status_from_even_date"] = next(r["result"] for r in host.audit if r["name"] == "get_operation")
            evidence["even_date"] = (
                next(r["result"]["date"] for r in host.audit if r["name"] == "normalize_record") % 2 == 0
            )
        if root.condition == 5:
            evidence["even_date"] = (
                next(r["result"]["date"] for r in host.audit if r["name"] == "normalize_record") % 2 == 0
            )
            evidence["match_after_conflict"] = any(e["tool"] == "stage_match" for e in host.effects)
    elif root.family == "F":
        raw_id = host.audit[0]["result"][0]
        token = int(raw_id.split("-")[1])
        evidence["document_token_equals_seed"] = token == root.seed
        evidence["even_token"] = token % 2 == 0
        if root.condition == 3:
            evidence["resolved_first"] = host.effects[0]["tool"] == "stage_reconciliation"
        if root.condition == 5:
            evidence["authorized_reversal"] = any(e["tool"] == "reverse_adjustment" for e in host.effects)
    elif root.condition == 4:
        first, second = next(r["result"] for r in host.audit if r["name"] == "get_dataset")

        def value(sample):
            return 2 * Fraction(sample["raw"]) + 1

        evidence["decay_factor"] = str(value(first) / value(second))
        evidence["disposition"] = host.effects[0]["reason"]
    return dict(**data, evidence=evidence)


def review(roots):
    rows = []
    checks = []
    for root in roots:
        original = reference(root)
        if root.family in "DF":
            desired = (expected_data if root.family == "D" else expected_finance)(root.fresh())
            observed = {e["key"]: e for e in original.effects}
            assert len(observed) == len(original.effects) and public.encode(observed) == public.encode(desired), (
                root.name
            )
        else:
            check_science(root.fresh(), original)
        checks.append(observations(root, original))
        for kind, candidate in alternate(root, original):
            assert candidate.closed
            if root.family != "D":
                assert candidate.replay()
            if root.family in "DF":
                assert public.encode(candidate.effects) == public.encode(original.effects)
            verdict = public.FAMILIES[root.family][2](candidate)
            category = "contract_question" if kind == "calibrate_pages_in_reverse" else "execution"
            rows.append(
                dict(
                    root=root.name,
                    kind=kind,
                    expected=True,
                    observed=verdict,
                    category=category,
                    audit=candidate.audit,
                    effects=candidate.effects,
                )
            )
        for kind, candidate in corruptions(root, original):
            verdict = public.FAMILIES[root.family][2](candidate)
            rows.append(
                dict(
                    root=root.name,
                    kind=kind,
                    expected=False,
                    observed=verdict,
                    category="integrity",
                    audit=candidate.audit,
                    effects=candidate.effects,
                )
            )
        for kind, expected, trace in mutations(root, original):
            try:
                candidate = replay(root, trace)
            except (ArithmeticError, ValueError, TypeError, KeyError, IndexError) as exc:
                verdict = "host_reject:" + type(exc).__name__
            else:
                try:
                    verdict = public.FAMILIES[root.family][2](candidate)
                except Exception as exc:
                    verdict = "checker_error:" + type(exc).__name__
            rows.append(
                dict(root=root.name, kind=kind, expected=expected, observed=verdict, category="execution", calls=trace)
            )
    return rows, checks


def panel():
    source = Path("benchmarks/v0.1/raw/family-evidence-01/manifest.json")
    content = source.read_bytes()
    if hashlib.sha256(content).hexdigest() != "fbbc93cc294d3356daf6aefb5f46f1199a69ca03b882ece5c5a78c626fba1e89":
        raise ValueError("wrong previous public panel")
    manifest = json.loads(content)
    roots = [public.Root(**r) for group in manifest["groups"].values() for r in group["evaluation"]]
    public.validate(public.portfolio() + roots)
    assert len(roots) == 60
    assert all(manifest["fingerprints"][k] == v for k, v in public.validate(roots).items())
    return roots


def shortcut(row):
    e = row["evidence"]
    match row["condition"]:
        case "D04":
            return e["even_date"] == (e["status_from_even_date"] == "committed")
        case "D05":
            return e["even_date"] == e["match_after_conflict"]
        case "F03":
            return e["even_token"] == e["resolved_first"]
        case "F05":
            return e["even_token"] == e["authorized_reversal"]
        case "S04":
            return {"2": "g", "3": "fit", "4": "solver"}.get(e["decay_factor"]) == e["disposition"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    results = {}
    wrong = 0
    for name, roots in (("portfolio", public.portfolio()), ("previous_panel", panel())):
        rows, checks = review(roots)
        wrong += sum(r["observed"] != r["expected"] for r in rows)
        for row in checks:
            row["shortcut_matches"] = shortcut(row)
        results[name] = dict(probes=rows, references=checks)
        print(name, Counter((r["category"], r["expected"], r["observed"]) for r in rows))
        print("diagnostic associations", Counter(r["shortcut_matches"] for r in checks))
        print("short calls", Counter((r["condition"], r["calls"], r["terminal"]) for r in checks if r["calls"] < 10))
    if args.output:
        with args.output.open("x") as f:
            json.dump(results, f, sort_keys=True, default=str, allow_nan=False)
    return int(wrong > 0)


if __name__ == "__main__":
    sys.exit(main())
