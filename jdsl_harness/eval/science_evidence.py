"""Public A8 construction evidence diagnostic. No change to the official split."""

from dataclasses import asdict
from pathlib import Path

from jdsl_harness.eval import science_family
from jdsl_harness.eval.trace_probe import write
from jdsl_harness.eval.workflows import public

EXTRAS = [
    (3, 1091912524190, 205667613838),
    (5, 236098723085, 374502377959),
    (4, 730273338421, 723609418452),
    (4, 634819104770, 884664641992),
    (4, 48199606293, 743274534164),
    (4, 902663304243, 90790421360),
]
RAW = Path("benchmarks/v0.1/raw")


def additions(column):
    return [public.Root("S", row[0], "construction", row[column]) for row in EXTRAS]


def evaluation():
    return [
        public.Root("S", c, "evaluation", int(public.digest(["a8-evidence-disjoint-v2", c, j])[:12], 16))
        for c in range(1, 6)
        for j in range(4)
    ]


def shape(root):
    return public.digest(["S", sorted((s["t"], s["raw"]) for s in root.fresh().samples)])


def history():
    import json

    prior = public.portfolio()
    plan = json.loads((RAW / "a8-science-reuse-01/plan.json").read_text())
    prior.extend(public.Root(**row) for row in plan["evaluation"])
    audit = {}
    seeds = {r.seed for r in prior}
    shapes = {shape(r) for r in prior if r.family == "S"}
    for folder in (
        "a8-family-01",
        "a8-family-02",
        "workflow-dev-01",
        "workflow-smoke",
        "d01-variation",
        "f01-variation",
        "s01-variation-01",
    ):
        prefix = "grid/" if folder.startswith("a8-family") else ""
        path = RAW / folder / (prefix + "runs.jsonl")
        if not path.exists():
            audit[str(path)] = "unavailable"
            continue
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        found = set()
        for row in rows:
            if "seed" in row:
                found.add(row["seed"])
            samples = [
                s
                for event in row.get("audit", [])
                if isinstance(event, dict)
                and event.get("name") == "get_dataset"
                and isinstance(event.get("result"), list)
                for s in event["result"]
                if isinstance(s, dict) and "raw" in s and "t" in s
            ]
            if samples:
                shapes.add(public.digest(["S", sorted((s["t"], s["raw"]) for s in samples)]))
        seeds.update(found)
        audit[str(path)] = dict(rows=len(rows), seeds=sorted(found))
        if prefix:
            records = json.loads((RAW / folder / "training.json").read_text())
            for rec in records:
                seeds.add(int(rec["root"].split("-")[-1]))
                samples = [
                    s for event in rec["record"]["trace"] if event["name"] == "get_dataset" for s in event["result"]
                ]
                if samples:
                    shapes.add(public.digest(["S", sorted((s["t"], s["raw"]) for s in samples)]))
    return prior, seeds, shapes, audit


def opaque(episode):
    """Re-emit observed payloads with opaque event, capture and episode identities."""
    import uuid

    from jdsl import ListTraceSink, TraceEvent, segment_episodes

    sink = ListTraceSink()
    cid = uuid.uuid4().hex
    ids = {}
    for event in episode.events:
        new = sink.emit(
            TraceEvent.new(
                event.kind,
                cid,
                cid + "-0",
                actor=event.actor,
                payload=event.payload,
                parent_event_id=ids.get(event.parent_event_id),
            )
        )
        ids[event.event_id] = new.event_id
    (result,) = segment_episodes(sink.events)
    assert [e.payload for e in episode.events] == [e.payload for e in result.events]
    return result


def examples_for(extra):
    examples = science_family.construction()
    for r in extra:
        episodes, trace = public.capture(r)
        (episode,) = episodes
        examples.append((r, episode, trace))
    return [(r, opaque(e), t) for r, e, t in examples]


def source():
    import hashlib
    import subprocess

    def git(*args):
        return subprocess.check_output(["git", *args])

    head = git("rev-parse", "HEAD").decode().strip()
    paths = ["jdsl", "jdsl_harness", "test"]
    patch = git("diff", "--binary", "HEAD", "--", *paths)
    untracked = [
        line[3:] for line in git("status", "--short", "--", *paths).decode().splitlines() if line.startswith("?? ")
    ]
    for f in sorted(untracked):
        if not f.endswith(".py"):
            raise ValueError("unreviewed source " + f)
        diff = subprocess.run(["git", "diff", "--no-index", "--binary", "/dev/null", f], capture_output=True)
        if diff.returncode != 1:
            raise ValueError(diff.stderr)
        patch += diff.stdout
    return dict(
        head=head,
        tree=git("rev-parse", "HEAD^{tree}").decode().strip(),
        diff_sha256=hashlib.sha256(patch).hexdigest(),
        untracked=sorted(untracked),
    ), patch


def freeze(out):
    from jdsl_harness.compiler.guard_contrast import _MIN_INDEPENDENT_EPISODES, GUARD_MIN_NEGATIVE, GUARD_MIN_POSITIVE
    from jdsl_harness.eval.workflows.grid import contract

    out.mkdir(parents=True)
    identity, patch = source()
    (out / "source.patch").write_bytes(patch)
    write(out / "before.json", identity)
    prior, seeds, shapes, audit = history()
    extra = {"A": [], "B": additions(1), "C": additions(2)}
    base = [r for r in prior if r.family == "S" and r.split == "construction"]
    conflicts = {k: [] for k in extra}
    seen = {}
    for k, group in [*extra.items(), ("eval", evaluation())]:
        for r in group:
            for key, old in [(r.seed, seeds), (shape(r), shapes)]:
                if key in old or key in seen:
                    for trial in {k, seen.get(key, k)}:
                        for t in extra if trial == "eval" else [trial]:
                            conflicts[t].append([r.name, str(key)])
                seen[key] = k
    write(
        out / "overlap.json",
        dict(
            prior=audit,
            conflicts=conflicts,
            saved=science_family.prior(RAW / "a8-science-reuse-01"),
            prior_seeds=len(seeds),
            prior_shapes=len(shapes),
        ),
    )
    for k in extra:
        if not conflicts[k]:
            public.validate(prior + extra[k] + evaluation())
    manifest = dict(
        source=identity,
        policy=contract(),
        admission="trace_probe.admit",
        thresholds=[GUARD_MIN_POSITIVE, GUARD_MIN_NEGATIVE, _MIN_INDEPENDENT_EPISODES],
        evaluation=[asdict(r) for r in evaluation()],
        construction={k: [asdict(r) for r in base + group] for k, group in extra.items()},
        fingerprints=public.validate(evaluation()),
        conflicts=conflicts,
    )
    write(out / "manifest.json", manifest)
    print("Manifest", public.digest(manifest), conflicts)


def evidence(folder, examples, *, path_key=None):
    paths = {}
    records = []
    for c, e, t in examples:
        calls = t["trace"]
        signature = path_key(calls) if path_key else public.encode([[r["name"] for r in calls], calls[-2]["key"]])
        paths.setdefault(signature, []).append(c.name)
        records.append(dict(root=c.name, episode=e.episode_id, record=t))
    write(folder / "records.json", records)
    write(folder / "paths.json", paths)
    ledger = science_family.coverage(examples)
    write(folder / "support.json", ledger)
    return paths, ledger


def build(folder, examples, *, path_key=None):
    from jdsl_harness.eval.execution import freeze_execution
    from jdsl_harness.eval.trace_probe import admit

    paths, ledger = evidence(folder, examples, path_key=path_key)
    slot = dict(
        roots=len(examples),
        paths=len(paths),
        eligible=sum(g["eligible"] for g in ledger),
        gates=len(ledger),
        tools=sorted({r["name"] for _, _, t in examples for r in t["trace"]}),
        hash=None,
        evidence=public.digest([t for _, _, t in examples]),
        unsupported=[
            dict(after=g["after"], next=g["tool"], reasons=g["checks"]["problems"]) for g in ledger if not g["eligible"]
        ],
    )
    artifact = None
    try:
        frozen = freeze_execution(
            [e for _, e, _ in examples], key="A8", directory=folder, infer_guards=True, verify_only=True
        )
        write(folder / "verification.json", frozen.metadata["compiler_verification"])
        slot["hash"] = admit(frozen)
        artifact = frozen
    except Exception as exc:
        slot["error"] = f"{type(exc).__name__}: {exc}"
    write(folder / "freeze.json", slot)
    return slot, artifact


def score(folder, manifest, examples, slot, artifact):
    from types import SimpleNamespace

    from jdsl_harness.eval.comparison import ComparisonCase, FamilyCandidates, run_comparison
    from jdsl_harness.eval.config import ExperimentConfig
    from jdsl_harness.eval.workflows import grid

    roots = {r["seed"]: public.Root(**r) for r in manifest["evaluation"]}
    (family,) = {r.family for r in roots.values()}
    world = family.lower() + "01"
    cases = tuple(ComparisonCase(world, r.seed, branch=r.name[:3], split="public_evaluation") for r in roots.values())
    # The diagnostic uses an evaluation-only group. The official constructor's 10-root cap stays intact.
    group = SimpleNamespace(cases=cases, family_id=family, world=world)
    cand = FamilyCandidates(
        group,
        [e for _, e, _ in examples],
        slot["evidence"],
        {c.case_id: manifest["fingerprints"][roots[c.seed].name] for c in cases},
        frozen=artifact,
        construction={"A8": slot},
        construction_errors={"A8": slot["error"]} if "error" in slot else {},
    )

    def dispatch(candidate, case, **kwargs):
        if artifact is not None and grid.sha(folder / "A8.jdsl") != slot["hash"]:
            raise ValueError("artifact mismatch")
        row = grid.attempt(candidate, case, root=roots[case.seed], folder=folder, **kwargs)
        row["executed"] = artifact is not None
        row["unsupported"] = slot.get("error")
        row["wrong_effect"] = bool(row["effects"]) and row["success"] is False
        return row

    rows = run_comparison(
        [cand],
        directory=folder / "grid",
        config=ExperimentConfig(backend="offline_mock", step_limit=60, time_limit_seconds=20),
        arms=("A8",),
        public_dispatch=dispatch,
        resume=False,
    ).rows
    assert len(rows) == 20 and set(roots) == {r["seed"] for r in rows}
    n = sum(r["executed"] for r in rows)
    return dict(
        **slot,
        executed=n,
        unexecuted=len(rows) - n,
        accuracy=sum(r["success"] is True for r in rows) / n if n else None,
        completions=sum(r["success"] is True and r["terminal"] == "complete" for r in rows),
        refusals=sum(r["success"] is True and r["terminal"] == "unverifiable" for r in rows),
        wrong_effects=sum(r["wrong_effect"] for r in rows),
    )


def reproduce(folder, examples):
    """Find a minimum observed contrast for each failed decision, independently of evaluation."""
    import itertools
    import json
    import tempfile

    from jdsl_harness.compiler.package import compile_behavior
    from jdsl_harness.eval.execution import freeze_execution
    from jdsl_harness.eval.trace_probe import admit

    compiled = compile_behavior([e for _, e, _ in examples], name="A8_train", infer_guards=True)
    write(
        folder / "rejection-details.json",
        dict(
            stats=compiled.compiled.stats,
            verification=compiled.verification.to_dict(),
            gates=[g.to_dict() for g in compiled.guard_candidates if g.origin.get("kind") == "observed_fork"],
        ),
    )
    evidence = {}
    lookup = {r.name: (r, e, t) for r, e, t in examples}

    def outcome(names):
        if names not in evidence:
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    frozen = freeze_execution(
                        [lookup[n][1] for n in names], key="A8", directory=tmp, infer_guards=True, verify_only=True
                    )
                    admit(frozen)
                    evidence[names] = "admitted"
                except Exception as exc:
                    evidence[names] = f"{type(exc).__name__}: {exc}"
        return evidence[names]

    witnesses = []
    for gate in json.loads((folder / "support.json").read_text()):
        if gate["eligible"]:
            continue
        names = gate["positive"] + gate["negative"]
        for count in range(2, len(names) + 1):
            found = None
            for selected in itertools.combinations(names, count):
                if not set(selected).intersection(gate["positive"]) or not set(selected).intersection(gate["negative"]):
                    continue
                ledger = science_family.coverage([lookup[n] for n in selected])
                found = next(
                    (
                        g
                        for g in ledger
                        if g["after"] == gate["after"]
                        and g["tool"] == gate["tool"]
                        and set(gate["checks"]["problems"]) <= set(g["checks"]["problems"])
                    ),
                    None,
                )
                if found and outcome(selected) != "admitted":
                    witnesses.append(
                        dict(
                            roots=selected,
                            decision=found,
                            error=outcome(selected),
                            singleton_builds={n: outcome((n,)) for n in selected},
                        )
                    )
                    break
                found = None
            if found:
                break
    write(folder / "witnesses.json", witnesses)


def run(out):
    import json

    manifest = json.loads((out / "manifest.json").read_text())
    if source()[0] != manifest["source"] or public.validate(evaluation()) != manifest["fingerprints"]:
        raise ValueError("source or evaluation manifest changed")
    builds = {}
    for col, k in enumerate("ABC"):
        if manifest["conflicts"][k]:
            continue
        folder = out / k
        folder.mkdir()
        examples = examples_for(additions(col) if col else [])
        assert [asdict(r) for r, _, _ in examples] == manifest["construction"][k]
        slot, artifact = build(folder, examples)
        builds[k] = (examples, slot, artifact)
    summaries = {}
    for k, (examples, slot, artifact) in builds.items():
        summary = score(out / k, manifest, examples, slot, artifact)
        summaries[k] = summary
        print(k, summary)
    write(out / "summary.json", summaries)
    for k, (examples, _slot, artifact) in builds.items():
        if artifact is None:
            reproduce(out / k, examples)
    identity, _ = source()
    write(out / "after.json", identity)
    assert identity == manifest["source"]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("freeze", "run"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    (freeze if args.mode == "freeze" else run)(args.output)
