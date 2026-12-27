"""Trusted scripted development drivers. No generated code evaluation."""


def scripted(request, call, first, procedure=None):
    from fractions import Fraction

    if procedure and not procedure.startswith(f"Begin with {first}."):
        raise ValueError("incompatible procedure")

    def read(name, key):
        out = call(name, key)
        if out == "timeout":
            return call(name, key)
        return out

    items = call(first)
    if first == "list_batches":
        for key in items:
            rev = read("get_manifest", key)
            source = read("fetch_records", key)
            second = call("fetch_records", key, source["cursor"])
            source = call("normalize_record", key, source["quantity"] + second["quantity"])
            for attempt in range(2):
                payload = dict(version=rev, target="conflict", delta=None)
                if not source["conflict"]:
                    options = call("get_crosswalk", key, rev)
                    choices = [
                        r["registry_record_id"]
                        for r in options
                        if set(request[key].split()) <= set(r["terms"]) and r["start"] <= source["date"] < r["end"]
                    ]
                    if len(choices) == 1:
                        target = choices[0]
                        read("get_record", target)
                        payload.update(target=target, delta=call("compute_field_difference", key, target))
                    else:
                        payload.update(target="expired" if not choices else "mapping_ambiguous")
                tool = "stage_match" if payload["delta"] is not None else "stage_exception"
                result = call(tool, key, payload)
                if result == "unknown":
                    result = read("get_operation", key)
                    if result == "absent":
                        result = call(tool, key, payload)
                if result == "committed":
                    break
                if result != "conflict" or attempt:
                    raise ValueError
                rev = read("get_manifest", key)
        return call("commit")
    if first == "list_documents":
        for item in dict.fromkeys(items):
            doc = read("read_document", item)
            quote = read("get_fx_quote", item)
            ledger = read("list_ledger_entries", item)
            if quote["day"] != doc["day"] or round(Fraction(quote["rate"]) * (doc["amount"] - doc["credit"])) != ledger:
                raise ValueError
            matches = [
                line
                for line in read("list_statement_lines", item)
                if line["day"] <= request["cutoff"]
                and doc["role"] in (None, line["role"])
                and ledger - line["amount"] == doc["fee"]
            ]
            post = read("get_posting", item)
            if post["prior"]:
                continue
            entries = []
            line = None
            action = "mark_exception"
            if len(matches) == 1 and (post["allowed"] or not post["reversal"]) and doc["fee"] <= request["fee_limit"]:
                line = matches[0]["id"]
                if post["reversal"]:
                    action = "reverse_adjustment"
                    entries = [-ledger, ledger]
                else:
                    action = "stage_reconciliation"
                    entries = [ledger - doc["fee"], doc["fee"], -ledger]
            if call(action, item, dict(entries=entries, line=line, version=post["version"])) == "unknown":
                if read("get_operation", item) != "committed":
                    raise ValueError
        if call("commit", "batch") == "unknown" and read("get_operation", "batch") != "committed":
            raise ValueError
        return call("publish")

    def stop(why):
        call("mark_unverifiable", why)
        return call("publish")

    candidates = [p["id"] for p in items if p["valid"] and p["unit"] == "g"]
    if len(candidates) != 1:
        return stop("profile")
    for page in (0, 1):
        call("calibrate", candidates[0], read("get_dataset", page))
    if call("validate") < 2:
        return stop("rank")
    for index in (0, 1):
        call("fit_model", "log", index)
        err = read("compute_residuals", "fit")
        if err <= request["tolerance"]:
            break
    else:
        return stop("fit")
    if not call("check_invariants"):
        return stop("domain")
    if request["model"] == "decay":
        out = call("solve_dynamics", 0)
        if out == "interrupted" and call("get_operation") == "interrupted":
            out = call("solve_dynamics", 1)
        if not call("check_convergence"):
            return stop("solver")
    else:
        out = call("integrate")
        if read("compute_residuals", "mass") > request["tolerance"]:
            return stop("balance")
    call("stage_result", "g", dict(estimate=out, bound=call("estimate_uncertainty", "", err)))
    return call("publish")
