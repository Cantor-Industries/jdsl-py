"""Read a fixed matched sample of published SWE-bench Verified artifacts. No shell execution."""

import hashlib
import json
from pathlib import Path

REVISION = "40f164d5b8f1d249bf95a6df8b74b577fd8e519d"

RUNS = ("20250720_mini-v0.0.0-Llama-4-Maverick-17B-Instruct", "20250720_mini-v0.0.0-claude-3-7-sonnet-20250219")


def grade(trajectory, patch, report, official):
    if patch is None or report is None:
        return None
    if trajectory["info"]["submission"].encode() != patch:
        raise ValueError("different evaluated submission")
    status = report["tests_status"]
    resolved = all(not status[group]["failure"] for group in ("FAIL_TO_PASS", "PASS_TO_PASS"))
    if (
        not report["patch_successfully_applied"]
        or not status["FAIL_TO_PASS"]["success"]
        and resolved
        or resolved is not report["resolved"]
        or resolved is not official
    ):
        raise ValueError("inconsistent evaluator record")
    return resolved


def episode(path, key, trajectory, model, verdict):
    from jdsl import EventKind, ListTraceSink, TraceEvent, segment_episodes
    from jdsl_harness.atif import _project, read_atif

    from .agentlogs import records, validate_atif

    calls = [
        dict(
            id=f"step-{i}",
            tool="shell",
            arguments={"command": row["action"]},
            output=row["observation"],
            start=i * 2,
            end=i * 2 + 1,
        )
        for i, row in enumerate(trajectory["trajectory"])
    ]
    with path.open("x") as f:
        for r in records(key, calls, agent=model, version="0.0.0"):
            f.write(json.dumps(r) + "\n")
    counts = validate_atif(path, calls)
    if counts["completed"] != len(calls):
        raise ValueError("lost observations")
    doc = read_atif(path)
    events = list(_project(doc, doc.trajectories[0], key, retain=False))
    sink = ListTraceSink()
    for event in events:
        sink.emit(event)
    if verdict is not None:
        if any(e.kind == EventKind.EPISODE_FINISHED for e in events):
            raise ValueError("unexpected terminal marker in projected steps")
        # Only the separate evaluator report closes and grades a submitted trajectory.
        eid = events[0].episode_id
        sink.emit(
            TraceEvent.new(
                EventKind.ENVIRONMENT_VERDICT,
                key,
                eid,
                payload={"verdict": "success" if verdict else "failure"},
                actor="environment",
            )
        )
        sink.emit(
            TraceEvent.new(EventKind.EPISODE_FINISHED, key, eid, payload={"status": "completed"}, actor="environment")
        )
    (ep,) = segment_episodes(sink.events)
    if ep.succeeded() is not verdict:
        raise ValueError("grade not preserved")
    return ep


def check(root, out):
    from jdsl_harness.eval.execution import freeze_execution
    from jdsl_harness.eval.trace_probe import admit

    from .finqa_probe import save

    stamp = (root / "manifest.json").read_bytes()
    if hashlib.sha256(stamp).hexdigest() != "c1fdbd5d6e304874c50bd4c9469680af481360ce3cce82c593f021d63c6e9f30":
        raise ValueError("different public SWE snapshot")
    manifest = json.loads(stamp)
    for rel, digest in manifest["files"].items():
        if digest and hashlib.sha256((root / rel).read_bytes()).hexdigest() != digest:
            raise ValueError("changed artifact")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    entries = []
    training = []
    for index, model in enumerate(RUNS):
        official = json.loads((root / model / "per_instance_details.json").read_bytes())
        for task in manifest["tasks"]:
            key = f"{index}-{task}"
            folder = root / model / task
            traj = json.loads((folder / (task + ".traj")).read_bytes())
            patch = None
            report = None
            if manifest["files"][f"{model}/{task}/patch.diff"]:
                patch = (folder / "patch.diff").read_bytes()
            if manifest["files"][f"{model}/{task}/report.json"]:
                report = json.loads((folder / "report.json").read_bytes())[task]
            resolved = official[task]["resolved"]
            verdict = grade(traj, patch, report, resolved)
            ep = episode(out / (key + ".atif.jsonl"), key, traj, model, verdict)
            if index == 0 and verdict is not None:
                training.append(ep)
            entries.append(
                dict(
                    model=model,
                    task=task,
                    calls=len(traj["trajectory"]),
                    published_resolved=resolved,
                    grade=verdict,
                    matched_patch=patch is not None,
                )
            )
    save(out / "joins.json", entries)
    if len(training) != 4:
        raise ValueError("incomplete graded cohort")
    status = dict(admitted=False, executed=False, training=len(training))
    try:
        frozen = freeze_execution(training, key="A8", directory=out, verify_only=True, infer_guards=True)
        status["checks"] = frozen.metadata["compiler_verification"]["counts"]
        status["hash"] = admit(frozen)
        status["admitted"] = True
    except Exception as exc:
        status["error"] = type(exc).__name__
        (out / "local-error.txt").write_text(str(exc))
    save(out / "summary.json", status)
    print(len(entries), sum(r["calls"] for r in entries), status)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    check(args.offline, args.output)
