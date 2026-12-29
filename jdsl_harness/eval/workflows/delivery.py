"""Synthetic versioned delivery development controls."""

from copy import deepcopy
from hashlib import sha256

from .branches import resolve_crosswalk


class Delivery:
    def __init__(self, condition, root):
        self.condition, self.root = condition, root
        self.ids = [sha256(f"s{root}-{j}".encode()).hexdigest()[:16] for j in range(2)]
        self.request = {k: "feed stock" for k in self.ids}
        if condition == 3:
            self.request[self.ids[1]] = "feed"
            if root % 2:
                self.request[self.ids[0]] = "feed"
        self.sources = {}
        self.maps = {}
        self.registry = {}
        for i, key in enumerate(self.ids):
            quantity = 7 + (root * 37 + i * 13) % 997
            self.sources[key] = dict(quantity=quantity, date=100 + root, conflict=condition == 5 and i == 1)
            for rev in (1, 2):
                candidates = []
                for j, term in enumerate(("stock", "legacy")):
                    rid = sha256(f"r{root}-{i}-{rev}-{j}".encode()).hexdigest()[:16]
                    expired = condition == 2 and i == 1 or condition == 5 and rev == 2 and root % 2
                    end = root + (99 if expired or (condition == 2 and j) else 120)
                    candidates.append(dict(registry_record_id=rid, terms=["feed", term], start=root, end=end))
                    self.registry[rid] = quantity + i
                if (root + i) % 2:
                    candidates.reverse()
                self.maps[key, rev] = candidates
        self.version = 1
        self.audit = []
        self.effects = []
        self.closed = False
        self.pending = None

    def call(self, name, key="", value=None):
        row = dict(name=name, key=key, value=deepcopy(value))
        self.audit.append(row)
        try:
            result = self.dispatch(name, key, value)
        except Exception as exc:
            row["error"] = type(exc).__name__
            raise
        row["result"] = deepcopy(result)
        return deepcopy(result)

    def dispatch(self, name, key, value):
        if self.closed:
            raise ValueError
        if name == "list_batches":
            return self.ids
        if name == "get_manifest":
            return self.version
        if name == "fetch_records":
            if self.condition == 4 and sum(r["name"] == name for r in self.audit) == 1:
                return "timeout"
            src = self.sources[key]
            if value is None:
                return dict(quantity=src["quantity"] // 2, cursor=key + "-next")
            if value != key + "-next":
                raise ValueError
            return dict(quantity=src["quantity"] - src["quantity"] // 2, date=src["date"], conflict=src["conflict"])
        if name == "normalize_record":
            if value != self.sources[key]["quantity"]:
                raise ValueError
            return self.sources[key]
        if name == "get_crosswalk":
            return self.maps[key, value]
        if name == "get_record":
            return self.registry[key]
        if name == "compute_field_difference":
            return self.sources[key]["quantity"] - self.registry[value]
        if name == "get_operation" and self.pending == key:
            self.pending = None
            return "committed" if any(e["key"] == key for e in self.effects) else "absent"
        if name in ("stage_match", "stage_exception"):
            if self.pending or any(e["key"] == key for e in self.effects):
                raise ValueError
            if self.condition == 5 and self.version == 1:
                self.version = 2
                return "conflict"
            if value["version"] != self.version:
                raise ValueError
            uncertain = (
                self.condition == 4 and key == self.ids[1] and not any(r.get("result") == "unknown" for r in self.audit)
            )
            if uncertain:
                self.pending = key
            if not uncertain or self.root % 2 == 0:
                self.effects.append(dict(key=key, tool=name, **value))
            return "unknown" if uncertain else "committed"
        if name == "commit" and len(self.effects) == 2 and not self.pending:
            self.closed = True
            return "complete" if all(e["tool"] == "stage_match" for e in self.effects) else "with_exceptions"
        raise ValueError


def process(request, call):
    for key in call("list_batches"):
        rev = call("get_manifest", key)
        src = call("fetch_records", key)
        if src == "timeout":
            src = call("fetch_records", key)
        page = call("fetch_records", key, src["cursor"])
        src = call("normalize_record", key, page["quantity"] + src["quantity"])
        for attempt in range(2):
            delta = None
            target = "conflict"
            if not src["conflict"]:
                rows = [c for c in call("get_crosswalk", key, rev) if c["start"] <= src["date"] < c["end"]]
                target = resolve_crosswalk(request[key], rows) if rows else "expired"
                if target not in ("mapping_ambiguous", "expired"):
                    call("get_record", target)
                    delta = call("compute_field_difference", key, target)
            tool = "stage_exception" if delta is None else "stage_match"
            args = dict(version=rev, target=target, delta=delta)
            status = call(tool, key, args)
            if status == "unknown":
                status = call("get_operation", key)
                if status == "absent":
                    status = call(tool, key, args)
            if status == "committed":
                break
            if status != "conflict" or attempt:
                raise ValueError
            rev = call("get_manifest", key)
    return call("commit")


def _expected_write(host, key, version):
    src = host.sources[key]
    options = [
        c["registry_record_id"]
        for c in host.maps[key, version]
        if c["start"] <= src["date"] < c["end"] and all(word in c["terms"] for word in host.request[key].split())
    ]
    target = (
        "conflict"
        if src["conflict"]
        else ("expired" if not options else "mapping_ambiguous" if len(options) > 1 else options[0])
    )
    delta = src["quantity"] - host.registry[target] if target in host.registry else None
    return dict(
        key=key,
        version=version,
        target=target,
        delta=delta,
        tool="stage_match" if delta is not None else "stage_exception",
    )


def check_delivery(host):
    if not host.audit or host.audit[0]["name"] != "list_batches":
        return False
    replay = Delivery(host.condition, host.root)
    replay.request = host.request
    seen = set()
    targets = set()
    for row in host.audit:
        name, key, value = row["name"], row["key"], row["value"]
        version = replay.version
        if not isinstance(key, str):
            return False
        if name == "fetch_records" and value is not None and ("fetch_records", key, None) not in seen:
            return False
        if name == "get_crosswalk" and (
            type(value) is not int or value != version or ("get_manifest", key, version) not in seen
        ):
            return False
        if name == "get_record" and not any(rev == version and target == key for _, rev, target in targets):
            return False
        if name == "compute_field_difference" and (not isinstance(value, str) or (key, version, value) not in targets):
            return False
        try:
            replay.call(name, key, value)
        except (KeyError, ValueError, TypeError):
            return False
        if row != replay.audit[-1]:
            return False
        if name == "get_crosswalk":
            targets.update((key, version, item["registry_record_id"]) for item in row["result"])
        if (
            name == "normalize_record"
            and not {("fetch_records", key, None), ("fetch_records", key, key + "-next")} <= seen
        ):
            return False
        if name.startswith("stage_"):
            if key not in replay.sources or not isinstance(value, dict):
                return False
            # Check the attempted payload against the revision that the actor saw.
            # A conflict or absent write must not erase an invalid earlier attempt.
            expected = _expected_write(replay, key, version)
            if set(value) != {"version", "target", "delta"} or dict(key=key, tool=name, **value) != expected:
                return False
            if type(value["version"]) is not int or type(value["delta"]) is not type(expected["delta"]):
                return False
            if ("normalize_record", key, replay.sources[key]["quantity"]) not in seen:
                return False
            if ("fetch_records", key, None) not in seen or ("get_manifest", key, value["version"]) not in seen:
                return False
            if not replay.sources[key]["conflict"] and ("get_crosswalk", key, value["version"]) not in seen:
                return False
            if name == "stage_match" and (
                ("get_record", value["target"], None) not in seen
                or ("compute_field_difference", key, value["target"]) not in seen
            ):
                return False
        elif row["result"] != "timeout":
            if value is not None and type(value) not in (int, str):
                return False
            seen.add((name, key, row["result"] if name == "get_manifest" else value))
    if not replay.closed or not host.closed or replay.effects != host.effects:
        return False
    return (
        host.version == replay.version
        and host.pending is None
        and all(e == _expected_write(replay, e["key"], replay.version) for e in host.effects)
    )
