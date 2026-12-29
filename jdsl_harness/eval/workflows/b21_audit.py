"""Read-only secondary analysis of the frozen B20 public archive."""

import hashlib
import json
import tarfile
import tempfile
import zipfile
from collections import Counter
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from random import Random
from statistics import quantiles

from . import b18, b21, public

BASE = Path("evidence/jdsl-bench-v0.1-b20")
RAW = "benchmarks/v0.1/raw/"
PACKAGE = "c95f518c763c4d6b5ee62bde99693a8e2a17caf9bb26262a30b972a7f33ecedb"


def require(ok, info):
    if not ok:
        raise ValueError(info)


def replay(root, row):
    host = root.fresh()
    require(b21.identical(host.request, row["request"]), root.name)
    for step in row["audit"]:
        try:
            host.call(step["name"], step["key"], step["value"])
        except (KeyError, TypeError, ValueError, IndexError, StopIteration, ArithmeticError) as exc:
            require(step.get("error") == type(exc).__name__, root.name)
    require(b21.identical(host.audit, row["audit"]) and b21.identical(host.effects, row["effects"]), root.name)
    return host


def read(z, key):
    return list(map(json.loads, z.read(RAW + key + "/rows.jsonl").splitlines()))


def controls(z, roots, data):
    (training,) = [
        r
        for r in read(z, "b19-01/deepseek/S")
        if r["arm"] == "training" and r["success"] and r["request"]["model"] == "rate"
    ]
    trace = training["audit"]
    profiles = next(t["result"] for t in trace if t["name"] == "list_profiles")
    key = next(t["key"] for t in trace if t["name"] == "calibrate")
    position = next(i for i, p in enumerate(profiles) if p["id"] == key)
    estimate = next(t["value"]["estimate"] for t in trace if t["name"] == "stage_result")
    raw = z.read(
        RAW + "b20-01/deepseek/library/39e853dd28d1c8308fc8e63db924bcfba9d65e72ddbf8bafe3fcd1e33501db89/A8.jdsl"
    )
    require(hashlib.sha256(raw).hexdigest() == PACKAGE, "unexpected package")
    outcomes = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / "A8.jdsl").write_bytes(raw)
        for row in data:
            if row["route"] != "package":
                continue
            root = roots[row["case"]]
            result = {"case": root.name}
            for mode in ("literal", "position", "estimate", "compiled"):
                result[mode] = control(root, row, mode, trace, position, estimate, path)
            outcomes.append(result)
    return {"training": training["case"], "sha256": PACKAGE, "cases": outcomes}


def control(root, row, mode, trace, position, estimate, path):
    host = root.fresh()
    observed = []
    turns = []

    def call(name, key="", value=None):
        if mode == "position" and name == "calibrate":
            key = observed[position]["id"]
        if mode == "estimate" and name == "stage_result":
            value = {**value, "estimate": estimate}
        reply = host.call(name, key, value)
        if name == "list_profiles":
            observed.extend(reply)
        return reply

    try:
        if mode == "literal":
            for t in trace:
                call(t["name"], t["key"], t["value"])
        else:

            class Adapter:
                @property
                def closed(self):
                    return host.closed

            adapter = Adapter()
            adapter.request = host.request
            adapter.call = call
            b18._execute(path, {"artifact": PACKAGE}, adapter, None, turns, tools={s["name"] for s in trace}, limit=32)
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        if mode == "compiled" or not host.audit or "error" not in host.audit[-1]:
            raise
        require(not turns, "unexpected inference")
        return {"success": False, "at": host.audit[-1]["name"], "error": type(exc).__name__}
    require(not turns, "unexpected inference")
    ok = public.FAMILIES[root.family][2](host)
    require(ok == b21.check(host), root.name)
    out = {"success": ok}
    if mode == "compiled":
        require(b21.identical(host.audit, row["audit"]) and b21.identical(host.effects, row["effects"]), root.name)
        ys = {s["t"]: 2 * Fraction(s["raw"]) + 1 for s in host.samples}
        integral = Fraction(2, 3) * (ys[0] + 4 * ys[2] + ys[4])
        out.update(integral=str(integral), error=abs(float(integral) - host.effects[0]["value"]["estimate"]))
    return out


def bootstrap(data, roots, *, stratified, draws=10000):
    """Paired percentile intervals. Resample tasks, keeping both arms together."""
    by_key = {(r["case"], r["arm"]): r for r in data}
    groups = {}
    for k, root in sorted(roots.items()):
        a, b = (by_key[k, arm] for arm in ("direct", "selective"))
        strata = (root.family, root.condition) if stratified else "all"
        groups.setdefault(strata, []).append(
            (int(b["success"]) - int(a["success"]), a["calls"], b["calls"], float(a["usd"]), float(b["usd"]))
        )

    def scores(rows):
        delta, ca, cb, ua, ub = map(sum, zip(*rows, strict=True))
        return (100 * delta / len(rows), 100 * (1 - cb / ca), 100 * (1 - ub / ua))

    rng = Random(20)
    samples = [scores([rng.choice(group) for group in groups.values() for _ in group]) for _ in range(draws)]
    point = scores([p for g in groups.values() for p in g])
    result = {}
    for label, observed, replicates in zip(
        ("success_pp", "calls_saved_pct", "cost_saved_pct"), point, zip(*samples, strict=True), strict=True
    ):
        q = quantiles(replicates, n=1000, method="inclusive")
        result[label] = [round(x, 4) for x in (observed, q[24], q[974])]
    return result


def inspect(z):
    panel = [public.Root(**r) for r in json.loads(z.read(RAW + "b20-01/panel.json"))]
    roots = {r.name: r for r in panel}
    require(len(roots) == 60, "panel")
    results = {}
    for model in ("deepseek", "qwen"):
        data = read(z, "b20-01/" + model + "/evaluation")
        require(
            Counter((r["case"], r["arm"]) for r in data)
            == Counter((k, a) for k in roots for a in ("direct", "selective")),
            model,
        )
        if model == "deepseek":
            results["controls"] = controls(z, roots, data)
            results["intervals"] = {
                "stratified": bootstrap(data, roots, stratified=True),
                "unstratified": bootstrap(data, roots, stratified=False),
            }
        changes = []
        for row in data:
            root = roots[row["case"]]
            host = replay(root, row)
            old = public.FAMILIES[root.family][2](host)
            require(old == row["success"], (model, row["case"], old, row["success"]))
            if b21.check(host) != old:
                changes.append([root.name, row["arm"], old])
        results[model] = {"verified": len(data), "changes": changes}
    return results


def counterfactuals(roots):
    """Cross existing public signals with every reviewed outcome, never dispatching an arm."""
    counts = Counter()
    for code, reveal in {
        "D04": "get_operation",
        "D05": "get_crosswalk",
        "F03": "read_document",
        "F05": "get_posting",
        "S04": "fit_model",
    }.items():
        width = 3 if code == "S04" else 2
        responses = [set() for _ in range(width)]
        nuisance = set()
        for root in roots:
            if root.name.split("-")[0] != code:
                continue
            hosts = []
            for schedule in range(width):
                host = b21.world(root.family, root.condition, root.seed, schedule)
                public.FAMILIES[root.family][1](host.request, host.call)
                require(b21.check(host), root.name)
                hosts.append(host)
                if code.startswith("D"):
                    nuisance.add(host.sources[host.ids[0]]["date"] % 2)
                elif code.startswith("F"):
                    nuisance.add(tuple(host.docs))
                else:
                    ys = [2 * Fraction(r["raw"]) + 1 for r in host.samples]
                    nuisance.add(ys[0] / ys[1])
                if code == "D04":
                    outcome = next(r["result"] for r in host.audit if r["name"] == "get_operation")
                elif code == "S04":
                    outcome = host.effects[0]["reason"]
                else:
                    outcome = host.effects[-1 if code == "F05" else 0]["tool"]
                responses[schedule].add(outcome)
            a = hosts[0]
            for variant, other in enumerate(hosts[1:], 1):
                signal = "solve_dynamics" if code == "S04" and variant == 2 else reveal
                require(a.request == other.request, root.name)
                first = next((pair for pair in zip(a.audit, other.audit, strict=False) if pair[0] != pair[1]), None)
                require(first is not None and all(r["name"] == signal for r in first), root.name)
                require(all(first[0][k] == first[1][k] for k in ("key", "value")), root.name)
            counts[code + "_paired"] += 1
        require(
            len(nuisance) >= 2 and all(len(s) == 1 for s in responses) and len(set.union(*responses)) == width, code
        )
        counts[code + "_converse"] = width
    return counts


def review():
    archive = BASE.parent / "jdsl-bench-v0.1-review/jdsl-bench-v0.1-family-evidence-01.tar.gz"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    require(digest == "50c6f97a11a4a35aa2c23e4a1deee1ccc10ef591cd8464a592fffc5842e88481", "review archive")
    with tarfile.open(archive) as tar:
        groups = json.load(tar.extractfile("family-evidence-01/manifest.json"))["groups"]
    roots = list(public.portfolio()) + [public.Root(**d) for g in groups.values() for d in g["evaluation"]]
    require(len(set(r.name for r in roots)) == 150, "review roots")
    counts = counterfactuals(roots)
    for root in roots:
        _, ref, old = public.FAMILIES[root.family]
        host = root.fresh()
        ref(host.request, host.call)
        require(old(host) and b21.check(host), root.name)
        counts["valid"] += 1
        if root.family == "S" and root.condition == 1:
            reverse = root.fresh()

            def call(name, key="", value=None, reverse=reverse):
                return reverse.call(name, 1 - key if name == "get_dataset" else key, value)

            ref(reverse.request, call)
            counts["reverse"] += 1
            counts["reverse_accepted_original"] += old(reverse)
            counts["reverse_accepted_b21"] += b21.check(reverse)
        for i, e in enumerate(host.effects):
            probe = deepcopy(host)
            if e.get("delta") == 0:
                probe.effects[i]["delta"] = False
            elif "entries" in e and 0 in e["entries"]:
                probe.effects[i]["entries"][e["entries"].index(0)] = False
            else:
                continue
            counts["false_zero_effects"] += 1
            counts["false_zero_accepted_original"] += old(probe)
            counts["false_zero_accepted_b21"] += b21.check(probe)
            break
    return counts


def main():
    archive = BASE / "B20-evidence-01.zip"
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    require(f"{digest}  {archive.name}" in (BASE / "SHA256SUMS").read_text().splitlines(), "B20 checksum")
    with zipfile.ZipFile(archive) as z:
        print(json.dumps({"zip_sha256": digest, "historical_review": review(), **inspect(z)}, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
