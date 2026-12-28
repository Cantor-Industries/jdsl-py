"""One public scientific family, no provider or private evaluation path."""

from jdsl_harness.eval.workflows import public


def construction():
    examples = []
    for root in public.portfolio():
        if root.family == "S" and root.split == "construction":
            episodes, trace = public.capture(root)
            if len(episodes) != 1:
                raise ValueError("expected one episode per public construction root")
            examples.append((root, episodes[0], trace))
    if len(examples) != 10 or len({r.seed for r, _, _ in examples}) != 10:
        raise ValueError("incomplete construction")
    return examples


def coverage(examples):
    from jdsl_harness.compiler.forks import decision_gates
    from jdsl_harness.compiler.package import normalize_all

    normalized = normalize_all([e for _, e, _ in examples])
    names = {e.episode_id: r.name for r, e, _ in examples}
    ledger = []
    for g in decision_gates(normalized):
        i = g.origin["index"]
        histories = [e for e in normalized if e.episode_id in g.origin["episodes"]]
        positive = [names[e.episode_id] for e in histories if e.steps[i].logical_tool == g.tool]
        negative = [names[e.episode_id] for e in histories if e.steps[i].logical_tool != g.tool]
        ledger.append(
            dict(
                after=i,
                producer=histories[0].steps[i - 1].logical_tool,
                tool=g.tool,
                positive=positive,
                negative=negative,
                expression=g.expression,
                eligible=g.eligible,
                checks=g.validation,
            )
        )
    return ledger


def prior(path):
    import hashlib
    import json

    sha = hashlib.sha256((path / "primary.jdsl").read_bytes()).hexdigest()
    if sha != "9a52700c58c32022c6f79f321892f07f4fc89f180023574158461f1152a23a46":
        raise ValueError("saved package digest mismatch")
    saved = json.loads((path / "plan.json").read_text())
    planned = [public.Root(**r) for r in saved["evaluation"]]
    old = public.portfolio()
    public.validate(old + planned)
    return dict(
        saved_sha256=sha,
        checked_roots=len(planned),
        prior_public=len(old),
        overlapping_seeds=sorted({r.seed for r in old} & {r.seed for r in planned}),
        check="read-only saved bytes, public seed and normalized shape comparison",
    )


def table(ledger, examples):
    lines = [
        "# Scientific construction coverage",
        "",
        "Only observed prefixes before each decision enter guard discovery.",
        "A counterexample contradicts the proposed rule. Negative examples support the other outcome.",
        "Candidate order varied. Independent call ordering did not.",
        "",
        "|After|Next operation|Observed predicate|Supporting roots|Other roots|Counterexamples|Gate|",
        "|---|---|---|---|---|---|---|",
    ]
    for row in ledger:
        checks = row["checks"]
        count = len(checks["domain"].get("counterexamples", []))
        cause = ", ".join(checks["problems"]) or "eligible"
        lines.append(
            f"|{row['after']} {row['producer']}|{row['tool']}|`{public.encode(row['expression'])}`|"
            f"{', '.join(row['positive'])}|"
            f"{', '.join(row['negative'])}|{count}|{cause}|"
        )
    lines.extend(
        [
            "",
            "The count gate covers only observed counts 1 and 4. No interpolation is assumed.",
            "No construction example demonstrates a failed trajectory convergence check or a failed mass check.",
            "No success label is inferred from an unsupported decision.",
        ]
    )
    lines.extend(
        [
            "",
            "## Stop and recovery evidence",
            "",
            "These are observed events, not additional independent guard examples.",
            "",
        ]
    )
    for c, _, trace in examples:
        calls = trace["trace"]
        if any(r["name"] == "get_operation" for r in calls):
            i = next(i for i, r in enumerate(calls) if r["name"] == "get_operation")
            lines.append(
                f"- {c.name} observed {calls[i - 1]['result']} then get_operation returned "
                f"{calls[i]['result']}. One bounded restart followed. A single occurrence cannot establish "
                "a status policy. No contrary status was observed."
            )
        if calls[-2]["name"] == "mark_unverifiable":
            lines.append(f"- {c.name} stopped after {calls[-3]['name']} with reason {calls[-2]['key']}.")
    return "\n".join(lines) + "\n"


def diagnostic(output, examples):
    """Separate construction-only builds. Never returned to the scored runner."""
    from jdsl_harness.eval.execution import freeze_execution
    from jdsl_harness.eval.trace_probe import admit, write
    from jdsl_harness.eval.workflows.dynamics import check_dynamics
    from jdsl_harness.eval.workflows.grid import package

    output.mkdir()
    selected = [item for item in examples if item[0].condition <= 2 or item[2]["trace"][-2]["key"] == "profile"]
    retry = [item for item in examples if item[0].condition == 4]
    reports = {}
    for name, subset in [
        ("two-route", selected[:4]),
        ("profiles", selected),
        ("restart", retry),
        ("restart-first", retry[:1]),
        ("restart-second", retry[1:]),
    ]:
        report = reports[name] = dict(roots=[c.name for c, _, _ in subset])
        try:
            frozen = freeze_execution(
                [e for _, e, _ in subset], key=name, directory=output, infer_guards=True, verify_only=True
            )
            report["verification"] = frozen.metadata["compiler_verification"]
            report["sha256"] = admit(frozen)
        except Exception as exc:
            report["error"] = f"{type(exc).__name__}: {exc}"
            continue
        if name in ("profiles", "two-route"):
            tools = {r["name"] for _, _, t in subset for r in t["trace"]}
            report["replay"] = []
            for c, _, t in subset:
                host = c.fresh()
                package(output / (name + ".jdsl"), tools, host.request, host.call)
                report["replay"].append(
                    dict(
                        root=c.name,
                        correct=check_dynamics(host),
                        identical=host.audit == t["trace"],
                        effects=host.effects,
                    )
                )
    write(output / "reports.json", reports)
    return reports


def run(output, previous):
    import hashlib

    from jdsl_harness.eval.comparison import ComparisonCase, ComparisonFamily, FamilyCandidates, run_comparison
    from jdsl_harness.eval.config import ExperimentConfig
    from jdsl_harness.eval.execution import freeze_execution
    from jdsl_harness.eval.trace_probe import admit, write
    from jdsl_harness.eval.workflows import grid

    output.mkdir(parents=True)
    examples = construction()
    roots = public.portfolio()
    hashes = public.validate(roots)
    evals = {r.seed: r for r in roots if r.family == "S" and r.split == "evaluation"}
    if len(evals) != 20:
        raise ValueError("wrong evaluation count")
    episodes = [e for _, e, _ in examples]
    evidence = [dict(root=c.name, record=t, episode=e.episode_id) for c, e, t in examples]
    write(output / "training.json", evidence)
    write(output / "prior.json", prior(previous))
    ledger = coverage(examples)
    write(output / "coverage.json", ledger)
    (output / "coverage.md").write_text(table(ledger, examples))
    cases = tuple(ComparisonCase("s01", r.seed, branch=r.name[:3], split="public_evaluation") for r in evals.values())
    family = ComparisonFamily("S", "s01", cases, episode_seeds=tuple(c.seed for c, _, _ in examples), infer_guards=True)
    slot = dict(
        evidence=public.digest(evidence),
        tools=sorted({r["name"] for _, _, t in examples for r in t["trace"]}),
        hash=None,
        infer_guards=True,
        infer_admissibility=False,
        infer_residuals=False,
    )
    candidate = FamilyCandidates(
        family,
        episodes,
        slot["evidence"],
        {c.case_id: hashes[evals[c.seed].name] for c in cases},
        construction={"A8": slot},
    )
    try:
        frozen = freeze_execution(episodes, key="A8", directory=output, infer_guards=True, verify_only=True)
        slot["verification"] = frozen.metadata["compiler_verification"]
        slot["hash"] = admit(frozen)
        candidate.frozen = frozen
    except Exception as exc:
        slot["error"] = f"{type(exc).__name__}: {exc}"
        candidate.construction_errors["A8"] = slot["error"]
        slot["unsupported_transitions"] = [
            dict(after=g["after"], tool=g["tool"], problems=g["checks"]["problems"])
            for g in ledger
            if not g["eligible"]
        ]
    write(output / "freeze.json", slot)

    def dispatch(cand, case, **kwargs):
        if slot["hash"] and hashlib.sha256((output / "A8.jdsl").read_bytes()).hexdigest() != slot["hash"]:
            raise ValueError("changed artifact")
        row = grid.attempt(cand, case, root=evals[case.seed], folder=output, **kwargs)
        row["executed"] = bool(slot["hash"])
        row["unsupported"] = slot.get("error")
        return row

    result = run_comparison(
        [candidate],
        directory=output / "grid",
        config=ExperimentConfig(backend="offline_mock", step_limit=60, time_limit_seconds=20),
        arms=("A8",),
        public_dispatch=dispatch,
        resume=False,
    )
    rows = result.rows
    if len(rows) != 20 or {r["seed"] for r in rows} != set(evals):
        raise ValueError("incomplete grid")
    summary = dict(
        planned=len(rows),
        executed=sum(r["executed"] for r in rows),
        unexecuted=sum(not r["executed"] for r in rows),
        correct_results=sum(r["terminal"] == "complete" and r["success"] is True for r in rows),
        correct_refusals=sum(r["terminal"] == "unverifiable" and r["success"] is True for r in rows),
        digest=slot["hash"],
        error=slot.get("error"),
    )
    write(output / "summary.json", summary)
    print(summary)
    diagnostic(output / "diagnostics", examples)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path, default=Path("benchmarks/v0.1/raw/a8-science-reuse-01"))
    args = parser.parse_args()
    run(args.output, args.previous)
