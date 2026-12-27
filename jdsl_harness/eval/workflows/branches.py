"""Public crosswalk decisions and bounded delivery for development drivers."""


def resolve_crosswalk(request, candidates):
    words = set(request.casefold().split())
    matches = [row["registry_record_id"] for row in candidates if words <= set(row["terms"])]
    return matches[0] if len(matches) == 1 else "mapping_ambiguous"


def reconcile(requests, call):
    for source, request in requests.items():
        rows = call("get_crosswalk", source)
        choice = resolve_crosswalk(request, rows)
        if choice == "mapping_ambiguous":
            call("stage_exception", source, choice)
        else:
            call("stage_match", source, choice)


def deliver(page, call):
    try:
        record = call("fetch_records", page)
    except TimeoutError:
        record = call("fetch_records", page)
    for attempt in range(2):
        status = call("stage_match", record)
        if status == "unknown":
            status = call("get_operation", record)
        if status == "committed":
            return
        if status != "absent" or attempt:
            raise RuntimeError("staging unresolved")
