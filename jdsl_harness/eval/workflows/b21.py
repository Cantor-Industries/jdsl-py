"""Versioned B21 development checks. The frozen B18–B20 interfaces stay intact."""

from copy import deepcopy

from . import public
from .cash import Cash
from .delivery import Delivery, _expected_write
from .dynamics import Dynamics


def identical(a, b):
    """Recursively distinguish JSON scalars even when Python equates them."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(identical(v, b[k]) for k, v in a.items())
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(identical(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def check(host):
    _, _, checker = next(contract for contract in public.FAMILIES.values() if isinstance(host, contract[0]))
    fresh = type(host)(host.condition, host.root)
    if not identical(host.request, fresh.request):
        return False
    try:
        for row in host.audit:
            fresh.call(row["name"], row["key"], row["value"])
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError, StopIteration):
        return False
    if not identical(vars(fresh), vars(host)):
        return False
    if isinstance(host, Dynamics) and host.condition == 1:
        return quadratic(host, checker)
    if isinstance(host, Data):
        return check_data(host)
    return checker(host)


def quadratic(host, checker):
    """Permit either calibration order only after validating actual page provenance."""
    reads = {}
    calibrated = []
    for r in host.audit:
        if r["name"] == "get_dataset":
            i = r["key"]
            if type(i) is not int or i not in (0, 1) or i in reads:
                return False
            reads[i] = r["result"]
        if r["name"] == "calibrate":
            matches = [i for i, items in reads.items() if identical(items, r["value"])]
            if len(matches) != 1 or matches[0] in calibrated:
                return False
            calibrated.extend(matches)
        if r["name"] == "validate" and len(calibrated) != 2:
            return False
    if calibrated != [1, 0]:
        return checker(host)
    # Relabel the two complete pages for the historical checker. Only the
    # encounter order changes. Every downstream argument is held fixed.
    canonical = type(host)(host.condition, host.root)
    for r in host.audit:
        name, key, value = r["name"], r["key"], r["value"]
        if name == "get_dataset":
            key = 1 - key
        if name == "calibrate":
            value = reads[1] if identical(value, reads[0]) else reads[0]
        try:
            observed = canonical.call(name, key, value)
        except (KeyError, TypeError, ValueError, ArithmeticError, IndexError, StopIteration):
            return False
        if name != "get_dataset" and not identical(observed, r["result"]):
            return False
    return identical(host.effects, canonical.effects) and checker(canonical)


def draw(seed, channel):
    return int(public.digest(["B21", channel, seed])[:12], 16)


def world(family, condition, seed, schedule=None):
    """Public development controls only. Schedule overrides are for paired tests."""
    if schedule is None:
        schedule = draw(seed, "schedule") % 6
    if type(schedule) is not int or not 0 <= schedule < 6 or type(seed) is not int or seed < 0:
        raise ValueError("invalid control")
    return {"S": Science, "D": Data, "F": Finance}[family](condition, 6 * seed + schedule)


class Science(Dynamics):
    def __init__(self, condition, root):
        super().__init__(condition, draw(root // 6, "measurements"))
        self.root = root


class Data(Delivery):
    def __init__(self, condition, root):
        seed = root // 6
        base = draw(seed, "records")
        super().__init__(condition, base)
        self.root = root
        if condition == 3:
            self.request[self.ids[0]] = "feed" if root % 2 else "feed stock"
        for i, key in enumerate(self.ids):
            date = 100 + draw(seed, f"date-{i}") % 10000
            self.sources[key]["date"] = date
            for rev in (1, 2):
                for row in self.maps[key, rev]:
                    expired = (condition == 2 and (i or "legacy" in row["terms"])) or (
                        condition == 5 and rev == 2 and root % 2
                    )
                    row.update(start=date - 100, end=date + (-1 if expired else 20))


class Finance(Cash):
    def __init__(self, condition, root):
        seed = root // 6
        super().__init__(condition, draw(seed, "amount") % 10000)
        self.root = root
        for i, old in enumerate(list(self.docs)):
            key = f"doc-{draw(seed, f'document-{i}'):012x}-{i}"
            for table in (self.docs, self.lines, self.quotes, self.postings):
                table[key] = table.pop(old)
            if condition == 3:
                self.docs[key]["role"] = None if i or root % 2 else "west"
            for line in self.lines[key]:
                line["id"] = public.digest([key, line["role"]])[:16]
            self.postings[key].update(
                version=1 + draw(seed, f"version-{i}") % 10000, allowed=not (condition == 5 and i and root % 2)
            )
        self.history = deepcopy(self.postings)


def check_data(host):
    """Versioned delivery contract. Legacy check_delivery hardcodes the old world factory."""
    if not host.audit or host.audit[0]["name"] != "list_batches":
        return False
    replay = Data(host.condition, host.root)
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
        if not identical(row, replay.audit[-1]):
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
