"""Construction-only D01 order diagnostic. Never transforms compiler inputs."""

from .delivery import check_delivery


def project(host):
    ids = {}
    records = {}
    local = {}
    effects = []
    barriers = []
    refresh = []
    seen = set()
    for pos, row in enumerate(host.audit, 1):
        op = row["name"]
        if op == "list_batches":
            ids = {key: i for i, key in enumerate(row["result"])}
            local = {i: [] for i in ids.values()}
            continue
        if op == "commit":
            effects.append(("commit", None))
            continue
        owner = records[row["key"]] if op == "get_record" else ids[row["key"]]
        if op == "get_crosswalk":
            records.update({c["registry_record_id"]: owner for c in row["result"]})
        if op == "get_manifest":
            if owner in seen:
                refresh.append(pos)
            seen.add(owner)
        if op == "fetch_records":
            op += "_next" if row["value"] is not None else "_first"
        if op.startswith("stage_"):
            effects.append((op, owner))
        else:
            barriers.append((owner, op, len(effects)))
        if pos not in refresh:
            local[owner].append(op)
    return dict(local=local, effects=effects, barriers=sorted(barriers), refresh=refresh)


def compare(a, b):
    left, right = project(a), project(b)
    same = left["effects"] == right["effects"]
    local = left["local"] == right["local"]
    stable = left["barriers"] == right["barriers"]
    return dict(
        same_effect_order=same,
        same_local_dependencies_after_projection=local,
        same_read_epochs=stable,
        refresh_calls=[left["refresh"], right["refresh"]],
        safe_to_merge=same
        and local
        and stable
        and not left["refresh"]
        and not right["refresh"]
        and check_delivery(a)
        and check_delivery(b),
        traces=[left, right],
    )
