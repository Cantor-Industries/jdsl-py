"""Offline public workflow grid. No provider or private inputs."""

import hashlib
import inspect
import json
from pathlib import Path
from time import perf_counter

from jdsl.package import load_package
from jdsl_harness.eval.comparison import (
    PRIMARY_ARMS,
    ROW_SCHEMA,
    ComparisonCase,
    ComparisonFamily,
    FamilyCandidates,
    run_comparison,
)
from jdsl_harness.eval.config import ExperimentConfig

from .drivers import scripted
from .frozen import build
from .public import FAMILIES, digest, encode, mutations, validate

FIRST = dict(D="list_batches", F="list_documents", S="list_profiles")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def contract():
    sources = {
        name: sha(Path(__file__).with_name(name + ".py"))
        for name in (
            "grid",
            "public",
            "cash",
            "delivery",
            "branches",
            "dynamics",
            "drivers",
            "frozen",
            "reference",
            "s01",
        )
    }
    return dict(
        sources=sources,
        tool_limit=60,
        seconds=20,
        model_limit=0,
        authority="synthetic only",
        infer_guards=True,
        infer_residuals=False,
        infer_admissibility=False,
        repeat=1,
    )


def package(path, tools, request, call):
    loaded = load_package(path)

    def bind(name):
        def dispatch(key="", value=None):
            if isinstance(value, str) and value.startswith(("{", "[")):
                value = json.loads(value)
            return json.loads(encode(call(name, key, value)))

        return dispatch

    root = loaded.as_root({name: bind(name) for name in tools})
    return root.run(request=request, max_tool_calls=60, max_model_calls=0, max_wall_seconds=20)


def attempt(cand, case, arm, repeat, root, folder, driver=scripted, **kwargs):
    family = root.family
    host = root.fresh()
    started = perf_counter()

    def call(name, key="", value=None):
        if len(host.audit) >= 60 or perf_counter() - started > 20:
            raise TimeoutError
        return host.call(name, key, value)

    cause = None
    status = None
    success = None
    slot = cand.construction.get(arm, {})
    if arm == "A0":
        cause = "offline_unexecuted"
    elif "error" in slot:
        cause = "construction_failure"
        success = False
    else:
        first = FIRST[family]
        try:
            if arm in ("A1", "A2", "A5"):
                procedure = (folder / "A2").read_text() if arm == "A2" else None
                if arm == "A5":
                    expected = f"FIRST = {first!r}\n" + inspect.getsource(scripted)
                    if (folder / "A5").read_text() != expected:
                        raise ValueError("untrusted A5")
                    namespace = {}
                    exec(compile(expected, "trusted_public_fixture", "exec"), namespace)
                    driver = namespace["scripted"]
                status = driver(host.request, call, first, procedure)
            else:
                ctx = package(folder / (arm + ".jdsl"), slot["tools"], host.request, call)
                status = host.audit[-1].get("result") if host.closed else str(ctx.status)
        except Exception as exc:
            cause = f"{type(exc).__name__}: {exc}"
        elapsed = perf_counter() - started
        try:
            success = FAMILIES[family][2](host) and cause is None
        except Exception as exc:
            cause = f"evaluation_error: {exc}"
            success = None
        if not success and not cause:
            cause = "outcome_mismatch"
    audit = host.audit
    return dict(
        schema=ROW_SCHEMA,
        arm=arm,
        family=family,
        case_id=case.case_id,
        condition=root.name[:3],
        run_id=f"{family}:{case.case_id}:{arm}:{repeat}",
        repeat=repeat,
        world=case.world,
        seed=root.seed,
        branch=case.branch,
        scenario_group_id=case.group_id,
        split=case.split,
        backend="offline_mock",
        evidence_tier="offline_mock",
        initial_state_hash=cand.initial_case_hashes[case.case_id],
        success=success,
        cause=cause,
        artifact=slot.get("hash"),
        terminal=status,
        tool_calls=len(audit),
        retries=sum(r.get("result") == "timeout" for r in audit),
        model_calls=0,
        usd=None,
        tokens=None,
        latency=None if arm == "A0" or "error" in slot else elapsed,
        audit=json.loads(encode(audit)),
        effects=json.loads(encode(host.effects)),
    )


def frozen_inputs(path, cases):
    identity = validate(cases)
    plan = dict(contract=contract(), roots=identity)
    return {c.name: digest([plan["contract"], identity[c.name]]) for c in cases}, plan


def check_files(path, manifest):
    for name, expected in manifest.items():
        if not (path / name).is_file() or sha(path / name) != expected:
            raise ValueError(f"changed evidence {name}")


def run(path, cases, resume=False, stop=None):
    hashes, plan = frozen_inputs(path, cases)
    if not resume:
        path.mkdir(parents=True)
        controls = list(mutations(cases))
        (path / "checks.json").write_text(encode(controls))
        if any(r["expected"] != r["observed"] for r in controls):
            raise ValueError("surviving mutant")
    else:
        saved = json.loads((path / "freeze.json").read_text())
        if plan != saved["plan"]:
            raise ValueError("contract mismatch")
        check_files(path, saved["files"])
        if (path / "seal.json").exists():
            verify_run(path, cases)
    candidates = []
    files = ["checks.json"]
    roots = {r.seed: r for r in cases}
    for family in sorted({r.family for r in cases}):
        folder = path / family
        training = [c for c in cases if c.family == family and c.split == "construction"]
        evaluation = [c for c in cases if c.family == family and c.split == "evaluation"]
        world = family.lower() + "01"
        group = ComparisonFamily(
            family,
            world,
            tuple(ComparisonCase(world, r.seed, branch=r.name[:3], split="public_evaluation") for r in evaluation),
            episode_seeds=tuple(r.seed for r in training),
        )
        if not resume:
            folder.mkdir()
            slots = build(training, folder)
            records = json.loads((folder / "training.json").read_text())
            for arm in ("A4", "A8"):
                if "error" not in slots[arm]:
                    slots[arm]["tools"] = sorted({r["name"] for rec in records for r in rec["trace"]})
                    (folder / (arm + ".jdsl")).write_bytes((folder / arm).read_bytes())
            (folder / "slots.json").write_text(encode(slots))
            files.extend(str(p.relative_to(path)) for p in folder.iterdir() if p.is_file())
        slots = json.loads((folder / "slots.json").read_text())
        candidates.append(
            FamilyCandidates(
                group,
                [],
                slots["A2"]["evidence"],
                {case.case_id: hashes[roots[case.seed].name] for case in group.cases},
                construction=slots,
                construction_errors={a: s["error"] for a, s in slots.items() if "error" in s},
            )
        )
    if not resume:
        (path / "freeze.json").write_text(encode(dict(plan=plan, files={n: sha(path / n) for n in files})))
    count = 0

    def dispatch(candidate, case, **kwargs):
        nonlocal count
        if count == stop:
            raise InterruptedError
        count += 1
        r = roots[case.seed]
        return attempt(candidate, case, root=r, folder=path / r.family, **kwargs)

    result = run_comparison(
        candidates,
        config=ExperimentConfig(
            backend="offline_mock", fixture_arms=("A4", "A5"), step_limit=60, time_limit_seconds=20
        ),
        directory=path,
        resume=resume,
        public_dispatch=dispatch,
    )
    if not (path / "seal.json").exists():
        names = ["runs.jsonl", "freeze.json", "manifest.json", "construction.json", "config.resolved.json"]
        (path / "seal.json").write_text(encode({n: sha(path / n) for n in names}))
    verify_run(path, cases)
    return result


def verify_run(path, cases):
    hashes, plan = frozen_inputs(path, cases)
    check_files(path, json.loads((path / "seal.json").read_text()))
    saved = json.loads((path / "freeze.json").read_text())
    check_files(path, saved["files"])
    if saved["plan"] != plan:
        raise ValueError("different checker or input")
    expected = {(r.seed, a): hashes[r.name] for r in cases if r.split == "evaluation" for a in PRIMARY_ARMS}
    rows = [json.loads(line) for line in (path / "runs.jsonl").read_text().splitlines()]
    if len(rows) != len(expected) or {(r["seed"], r["arm"]): r["initial_state_hash"] for r in rows} != expected:
        raise ValueError("incomplete or mismatched product")
    return len(rows)
