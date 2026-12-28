"""Single-use dispatch of the retained C bytes on the frozen public audit panel."""

import sys
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from facts import assess
from original import wire
from provenance import ARTIFACT, BASE, EXPECTED, dump, load, require, sha

from jdsl_harness.eval.workflows import grid, public

FROZEN_SHA = "ac4764b8d8727a04425659fb27badd893dc4dde7d697ab3699bf704e1ec6cde4"


def prepare(folder):
    plan_path = folder / "frozen.json"
    require(sha(plan_path) == FROZEN_SHA, "unrecognized panel")
    plan = load(plan_path)
    for filename, digest in plan["files"].items():
        require(sha(folder / filename) == digest, "modified input " + filename)
    require(sha(ARTIFACT) == EXPECTED["C/A8.jdsl"] == plan["package"], "artifact identity")
    require(sha(BASE / "source.patch") == EXPECTED["source.patch"] == plan["source_patch"], "patch identity")
    require(sha(BASE / "manifest.json") == plan["original_manifest_sha256"], "run identity")
    require(plan["policy"] == grid.contract(), "runtime or checker changed")
    rows = load(folder / "predeclared.json")["cases"]
    roots = [public.Root(**d["root"]) for _, d in rows]
    require(len(roots) == 16 and [r.name for r in roots] == plan["root_order"], "input order")
    require(public.validate(roots) == plan["fingerprints"], "initial states")
    slot = load(BASE / "C/freeze.json")
    require(slot["hash"] == plan["package"], "wrong slot")
    return plan, roots, slot["tools"]


def run(panel):
    plan, roots, tools = prepare(panel)
    out = panel / "execution"
    out.mkdir(exist_ok=False)
    dump(
        out / "start.json",
        {
            "panel": FROZEN_SHA,
            "artifact": plan["package"],
            "count": len(roots),
            "started_utc": datetime.now(UTC).isoformat(),
            "runner": "grid.package",
        },
    )
    for root in roots:
        host = root.fresh()
        row = dict(
            root=root.name,
            initial=plan["fingerprints"][root.name],
            request=host.request,
            package_before=sha(ARTIFACT),
            plan=FROZEN_SHA,
            attempt=1,
        )
        require(row["package_before"] == plan["package"], "package changed before dispatch")
        started = perf_counter()

        def call(name, key="", value=None, *, current=host, begin=started):
            if len(current.audit) >= plan["policy"]["tool_limit"] or perf_counter() - begin > plan["policy"]["seconds"]:
                raise TimeoutError("unchanged runner ceiling")
            return current.call(name, key, value)

        try:
            ctx = grid.package(ARTIFACT, tools, host.request, call)
            row.update(termination=ctx.status.name, model_calls=ctx.model_calls, tool_calls=ctx.tool_calls)
        except Exception as exc:
            row.update(termination="exception", failure=f"{type(exc).__name__}: {exc}")
        row.update(
            elapsed_seconds=perf_counter() - started,
            package_after=sha(ARTIFACT),
            audit=host.audit,
            effects=host.effects,
            closed=host.closed,
        )
        try:
            row["assessment"] = assess(host)
        except Exception as exc:
            row["checker_error"] = f"{type(exc).__name__}: {exc}"
        dump(out / (root.name + ".json"), wire(row))
        require(row["package_after"] == plan["package"], "package changed after dispatch")
        print(
            root.name,
            row["termination"],
            row.get("assessment", {}).get("path"),
            row.get("assessment", {}).get("supplementary"),
            row.get("assessment", {}).get("negative_findings"),
            flush=True,
        )
    dump(out / "complete.json", {r.name: sha(out / (r.name + ".json")) for r in roots})


if __name__ == "__main__":
    run(Path(sys.argv[1]))
