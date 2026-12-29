"""Public B20 selective reuse. The router only receives a public interface and request."""

import asyncio
import json
from collections import defaultdict
from dataclasses import asdict
from fractions import Fraction
from itertools import islice
from pathlib import Path

from . import b18, b18_families, b19, grid, public
from .b18_report import require
from .b18_tinker import LEDGER, MODELS, SLUGS, TOKENIZERS, Sampler


def key(interface, request):
    # Reconciliation requests use opaque document IDs as dictionary keys.
    observed = dict(intents=sorted(request.values())) if interface == "D" else request
    return public.digest(dict(interface=b19.SCHEMAS[interface], request=observed))


def panel(prior=()):
    """One predeclared stream of fresh public roots. Reject only input collisions."""
    roots = []
    old = public.portfolio() + list(prior)
    history = json.loads(Path("evidence/jdsl-bench-v0.1/raw/a8-c-audit-01/panel/overlap.json").read_text())
    seeds = set(history["seeds"]) | {r["root"]["seed"] for r in history["panel"]}
    shapes = set(history["legacy_and_prior_shapes"].values()) | {r["rational_shape"] for r in history["panel"]}
    public.validate(old)
    for f in "DFS":
        for c in range(1, 6):
            for i in range(4):
                for draw in range(1000):
                    seed = int(public.digest(["v0.1-b20", f, c, i, draw])[:9], 16) * 6
                    seed += (i + int(public.digest([f, c])[:3], 16)) % 6
                    candidate = public.Root(f, c, "evaluation", seed)
                    if seed in seeds:
                        continue
                    if f == "S":
                        values = sorted(
                            (str(Fraction(s["t"])), str(Fraction(s["raw"]))) for s in candidate.fresh().samples
                        )
                        if public.digest(["S", values]) in shapes:
                            continue
                    try:
                        public.validate(old + roots + [candidate])
                    except ValueError as exc:
                        if "duplicate public root" not in str(exc):
                            raise
                        continue
                    roots.append(candidate)
                    break
                else:
                    raise ValueError("root stream exhausted")
    return roots


def choose(library, interface, request):
    marker = key(interface, request)
    item = library["groups"].get(marker)
    if not item or not item["admitted"]:
        return None
    require(item["key"] == marker and item["interface"] == interface, "library identity changed")
    return item


def reconstruct(c, row):
    """Use only checked B19 training calls with the originally captured canonical messages."""
    require(c.split == "construction" and row["arm"] == "training" and row["success"], "construction only")
    host = c.fresh()
    require(host.request == row["request"], "request changed")
    history = [
        dict(role="system", content=b19.prompt(c.family)),
        dict(role="user", content=public.encode(host.request)),
    ]
    turns = []
    for t in row["turns"]:
        action = t["dispatched"]
        require(
            b19.parse(c.family, t["response"]) == (action["name"], action["key"], action["value"]), "changed arguments"
        )
        require(host.call(**action) == t["observation"], "trace changed")
        answer = public.encode(action)
        turns.append(dict(messages=history.copy(), response=answer, observation=t["observation"]))
        history.extend(
            [dict(role="assistant", content=answer), dict(role="user", content=public.encode(t["observation"]))]
        )
    require(host.audit == row["audit"] and host.effects == row["effects"], "construction audit changed")
    return b18.capture(c, host, turns)


def build(source, folder, model):
    folder.mkdir(parents=True, exist_ok=False)
    manifest = json.loads((source / "manifest.json").read_text())
    require(manifest["model"] == model and manifest["schemas"] == b19.SCHEMAS, "model or interface changed")
    table = {}
    rows = []
    timeline = []
    for f in "DFS":
        training, _ = b18_families.split(f)
        with (source / f / "rows.jsonl").open() as stream:
            raw = [json.loads(line) for line in islice(stream, 10)]
        require(all(r["arm"] == "training" for r in raw), "unexpected training prefix")
        by_case = {r["case"]: r for r in raw}
        groups = defaultdict(list)
        for case in training:
            row = by_case[case.name]
            rows.append(row)
            if row["success"]:
                marker = key(f, row["request"])
                groups[marker].append(reconstruct(case, row))
                timeline.append(dict(training_count=len(rows), group=marker, support=len(groups[marker])))
        historical = json.loads((source / f / "freeze.json").read_text())
        require(
            sorted(ep.episode_id for group in groups.values() for ep in group) == sorted(historical["episodes"]),
            "B19 episode identity mismatch",
        )
        for marker, episodes in groups.items():
            dest = folder / marker
            dest.mkdir()
            slot = b19.freeze(dest, episodes)
            table[marker] = dict(slot, key=marker, interface=f)
    result = dict(
        model=model,
        training=b18._totals(rows),
        training_hash=public.digest(rows),
        groups=table,
        support_history=timeline,
    )
    b18._write(folder / "library.json", result)
    return result


B19 = LEDGER.parent / "b19-01"
OUT = LEDGER.parent / "b20-01"
PRICES = Path("evidence/jdsl-bench-v0.1-b18/b18-01/prices.json")
CONCURRENCY = 12


def sources():
    here = Path(__file__).resolve()
    compiler = here.parents[2] / "compiler"
    modules = [
        here,
        here.with_name("b19.py"),
        here.with_name("b18.py"),
        here.with_name("b18_families.py"),
        here.with_name("b18_tinker.py"),
        compiler / "staticize.py",
        compiler / "package.py",
        compiler / "reuse.py",
    ]
    return dict(host=grid.contract()["sources"], modules={p.name: grid.sha(p) for p in modules})


def freeze():
    from .b18_report import read_ledger

    require(grid.sha(LEDGER) == grid.sha(B19 / "cumulative.sqlite"), "ledger differs from verified B19 snapshot")
    ledger, totals = read_ledger(LEDGER)
    require(len(ledger) == 3947 and totals["cumulative_upper_usd"] == 0.88277715, "unexpected earlier expenditure")
    roots = panel()
    OUT.mkdir(parents=True, exist_ok=False)
    b18._write(OUT / "panel.json", [asdict(r) for r in roots])
    plan = dict(
        version="v0.1-B20",
        source=sources(),
        prior=totals,
        prices=grid.sha(PRICES),
        panel=grid.sha(OUT / "panel.json"),
        inputs=public.validate(roots),
        concurrency=CONCURRENCY,
        turns=32,
        max_output=256,
        max_input=8192,
        temperature=0,
        direct_first="alternating within each condition",
        repeats=1,
        library_rule="same model, public tool schema and exact request; unordered batch intents for D",
        on_miss="independent live agent",
        on_hit="one execution, no retry or fallback after failure",
        libraries={},
        routes={},
    )
    for model in MODELS:
        slug = SLUGS[model]
        lib = OUT / slug / "library"
        frozen = build(B19 / slug, lib, model)
        plan["libraries"][slug] = grid.sha(lib / "library.json")
        plan["routes"][slug] = {}
        for c in roots:
            slot = choose(frozen, c.family, c.fresh().request)
            plan["routes"][slug][c.name] = slot["artifact"] if slot else None
        print(
            slug,
            len(frozen["groups"]),
            sum(r["admitted"] for r in frozen["groups"].values()),
            sum(bool(r) for r in plan["routes"][slug].values()),
        )
    b18._write(OUT / "plan.json", plan)
    print("plan", grid.sha(OUT / "plan.json"))


def load_frozen(out, slug, sha):
    require(grid.sha(out / "plan.json") == sha, "changed plan")
    plan = json.loads((out / "plan.json").read_text())
    require(grid.sha(out / "panel.json") == plan["panel"] and plan["source"] == sources(), "changed panel or source")
    require(plan["prices"] == grid.sha(PRICES), "changed prices")
    roots = [public.Root(**r) for r in json.loads((out / "panel.json").read_text())]
    require(public.validate(roots) == plan["inputs"], "input drift")
    folder = out / slug / "library"
    require(grid.sha(folder / "library.json") == plan["libraries"][slug], "changed library")
    library = json.loads((folder / "library.json").read_text())
    require(SLUGS[library["model"]] == slug, "wrong model library")
    for marker, item in library["groups"].items():
        if "exported_sha256" in item:
            require(grid.sha(folder / marker / "A8.jdsl") == item["exported_sha256"], "export drift")
        if item["admitted"]:
            require(item["artifact"] == item["exported_sha256"] and not item["issues"], "admission mismatch")
    return plan, roots, library


async def evaluate(sampler, out, sha):
    slug = SLUGS[sampler.model]
    plan, roots, library = load_frozen(out, slug, sha)
    dest = out / slug / "evaluation"
    dest.mkdir(exist_ok=False)
    loop = asyncio.get_running_loop()
    permits = asyncio.Semaphore(plan["concurrency"])
    b18._write(
        dest / "manifest.json",
        dict(
            model=sampler.model,
            prices=sampler.rate,
            capabilities=sampler.capability,
            tokenizer=TOKENIZERS[sampler.model],
            plan=sha,
            prior_exposure=sampler.ledger.exposure(),
        ),
    )

    async def pair(c, i):
        async with permits:
            req = c.fresh().request
            slot = choose(library, c.family, req)
            artifact = slot["artifact"] if slot else None
            require(plan["routes"][slug][c.name] == artifact, "routing drift")
            for arm in ("direct", "selective") if i % 2 == 0 else ("selective", "direct"):
                require(not sampler.failed, "provider disabled")
                owner = f"B20/{slug}/{arm}/{c.name}"
                agent = b18_families._Agent(loop, sampler)

                def ask(messages, owner=owner, agent=agent):
                    agent.owner = owner
                    return agent(messages)

                ask.records = agent.records
                if arm == "selective" and slot:
                    row, _ = await asyncio.to_thread(
                        b18._attempt,
                        c,
                        "compiled",
                        out / slug / "library" / slot["key"],
                        ask,
                        slot,
                        tools=tuple(b19.SCHEMAS[c.family]),
                        limit=32,
                    )
                    row.update(arm=arm, route="package")
                else:
                    row, _ = await asyncio.to_thread(b19.direct, c, arm, dest, ask)
                    row.update(route="live")
                require(row["input_hash"] == plan["inputs"][c.name], "input changed")
                b18._write(dest / "rows.jsonl", row, "a")
                print(arm, c.name, row["route"], row["success"], row["calls"], flush=True)

    await asyncio.gather(*(pair(c, i) for i, c in enumerate(roots)))


def main():
    import argparse
    import sqlite3

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true")
    parser.add_argument("--live", choices=MODELS)
    parser.add_argument("--tokenizers", type=Path)
    parser.add_argument("--plan-sha")
    args = parser.parse_args()
    if args.freeze and not args.live:
        return freeze()
    if args.freeze or not (args.live and args.tokenizers and args.plan_sha):
        parser.error("choose --freeze alone or --live MODEL --tokenizers PATH --plan-sha SHA")
    slug = SLUGS[args.live]
    load_frozen(OUT, slug, args.plan_sha)
    if (OUT / slug / "evaluation").exists():
        raise FileExistsError("retained attempt")

    def previous(path):
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            return db.execute("select * from calls where id<=3947 order by id").fetchall()

    require(
        len(previous(LEDGER)) == 3947 and previous(LEDGER) == previous(B19 / "cumulative.sqlite"), "prior ledger drift"
    )
    sampler = Sampler(args.live, args.tokenizers, PRICES)
    try:
        sampler.runner.run(evaluate(sampler, OUT, args.plan_sha))
    finally:
        sampler.close()


if __name__ == "__main__":
    main()
