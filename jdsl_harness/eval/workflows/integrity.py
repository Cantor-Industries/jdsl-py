"""Generate checker controls from in-memory workflow instances."""

from copy import deepcopy

from . import public

WRITES = {
    "D": {"stage_match", "stage_exception"},
    "F": {"stage_reconciliation", "mark_exception", "reverse_adjustment"},
}


def reference(root):
    _, run, checker = public.FAMILIES[root.family]
    host = root.fresh()
    run(host.request, host.call)
    if not checker(host):
        raise ValueError(f"intact reference failed: {root.name}")
    return host


def replay(root, rows):
    host = root.fresh()
    for row in rows:
        host.call(row["name"], row["key"], row["value"])
    return host


def review_controls():
    for root in public.portfolio():
        if root.split != "construction":
            continue
        family = root.family
        host = reference(root)
        rows = deepcopy(host.audit)
        if family in WRITES:
            i = next(i for i, r in enumerate(rows) if r["name"] in WRITES[family])
            if i <= 1:
                raise ValueError("no earlier call possible")
            rows.insert(1, rows.pop(i))
            detail = {"operation": rows[1]["name"], "from_call": i + 1, "to_call": 2}
        else:
            stage = next((r for r in rows if r["name"] == "stage_result"), None)
            if stage is None:
                continue
            observed = next(r["result"] for r in rows if r["name"] == "estimate_uncertainty")
            bound = 1.5 * host.request["tolerance"]
            if stage["value"]["bound"] != observed or observed == bound:
                raise ValueError("non-distinguishing bound control")
            stage["value"]["bound"] = bound
            detail = {"observed": observed, "staged": bound}
        error = None
        try:
            candidate = replay(root, rows)
        except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as exc:
            error = type(exc).__name__
            accepted = False
        else:
            if family in WRITES and candidate.effects != host.effects:
                raise ValueError("changed effects in an order-only control")
            accepted = public.FAMILIES[family][2](candidate)
        yield dict(root=root.name, family=family, detail=detail, expected=False, accepted=accepted, host_error=error)


def _variations(root, host):
    rows = host.audit
    if root.family == "S":
        other = root.fresh()
        public.FAMILIES["S"][1](other.request, other.call, method="log")
        yield "other_admissible_method", True, other.audit
        if any(r["name"] == "stage_result" for r in rows):
            altered = deepcopy(rows)
            idx = next(i for i, r in enumerate(rows) if r["name"] == "estimate_uncertainty")
            fit = max(i for i, r in enumerate(rows) if r["name"] == "compute_residuals" and r["key"] == "fit")
            altered.insert(fit + 1, altered.pop(idx))
            yield "uncertainty_before_solution", True, altered
            altered = deepcopy(rows)
            altered[idx]["value"] = 0.5 * host.request["tolerance"]
            altered[idx + 1]["value"]["bound"] = host.request["tolerance"] + altered[idx]["value"]
            yield "false_residual_matching_bound", False, altered
        return

    other = list(rows)
    if root.family == "D":
        after = next(i for i, r in enumerate(rows) if r["name"] == "normalize_record")
        other.insert(after, other.pop(1))
        first = next(i for i, r in enumerate(rows) if r["name"] == "fetch_records" and r["result"] != "timeout")
        altered = list(rows)
        altered[first : first + 2] = reversed(altered[first : first + 2])
        yield "cursor_before_discovery", False, altered
        for name, kind in (("get_crosswalk", "future_revision"), ("get_record", "undiscovered_registry_id")):
            idx = next(
                (i for i, r in enumerate(rows) if r["name"] == name and (name == "get_record" or r["value"] == 2)), None
            )
            if idx is not None:
                altered = list(rows)
                altered.insert(2, altered.pop(idx))
                yield kind, False, altered
    else:
        other[1], other[2] = other[2], other[1]
        if root.condition == 4:
            altered = [deepcopy(r) for r in rows if r["name"] != "get_operation"]
            next(r for r in altered if r["name"] == "commit")["key"] = ""
            yield "unknown_without_status", False, altered
        for replacement in (False, 0.0):
            altered = deepcopy(rows)
            posting = next((r for r in altered if r["name"] == "stage_reconciliation"), None)
            if posting and posting["value"]["entries"][1] == 0:
                posting["value"]["entries"][1] = replacement
                yield f"non_integer_fee_{type(replacement).__name__}", False, altered
        start = next(i for i, r in enumerate(rows) if r["name"] == "read_document" and r["key"] != rows[1]["key"])
        end = next(i for i, r in enumerate(rows) if r["name"] == "commit")
        yield "reverse_documents", True, [rows[0], *rows[start:end], *rows[1:start], *rows[end:]]
    yield "independent_reads", True, other

    # Move the first write on each key ahead of each individual successful
    # prerequisite. Keep every other row, including failures and retries.
    tested = set()
    for i, write in enumerate(rows):
        if write["name"] not in WRITES[root.family] or write["key"] in tested:
            continue
        tested.add(write["key"])
        if write["result"] == "conflict":
            altered = deepcopy(rows)
            altered[i]["value"]["delta"] = 10000
            yield "invalid_discarded_write", False, altered
        for j, prerequisite in enumerate(rows[:i]):
            relevant = prerequisite["key"] == write["key"] or (
                prerequisite["name"] == "get_record" and prerequisite["key"] == write["value"]["target"]
            )
            if not relevant or prerequisite["result"] == "timeout":
                continue
            altered = list(rows)
            # An uncertain write and its status lookup form a block.
            k = i + int(write["result"] == "unknown" and rows[i + 1]["name"] == "get_operation")
            altered.insert(k, altered.pop(j))
            yield f"late_{prerequisite['name']}_{j + 1}_after_{i + 1}", False, altered


def extended_controls():
    for root in public.portfolio():
        if root.split != "construction":
            continue
        host = reference(root)
        checker = public.FAMILIES[root.family][2]
        for kind, expected, rows in _variations(root, host):
            error = None
            try:
                candidate = replay(root, rows)
            except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as exc:
                error = type(exc).__name__
                accepted = False
            else:
                accepted = checker(candidate)
            yield dict(root=root.name, kind=kind, expected=expected, accepted=accepted, host_error=error)
