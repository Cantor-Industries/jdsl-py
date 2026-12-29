"""Frequency is measured independently of admission. No logged operation is executed."""

import hashlib
import json
from collections import Counter
from pathlib import Path

from jdsl.trace import Episode
from jdsl_harness.compiler.normalize import normalize_episode

from .agentlogs import extract, sessions, windows
from .external_trajectories import gre

SPLIT = 800
LIMIT = 8


def support(rows):
    return Counter(tuple(p) for r in rows for p, n in r["patterns"])


def rank(rows):
    if [r["index"] for r in rows] != list(range(1000)) or len({r["session"] for r in rows}) != 1000:
        raise ValueError("session allocation")
    discovery, remaining = rows[:SPLIT], rows[SPLIT:]
    a, b = support(discovery), support(remaining)
    ranked = sorted(a, key=lambda k: (-a[k], k))
    return dict(
        discovery=len(discovery),
        remaining=len(remaining),
        eligible_sessions=[sum(bool(r["patterns"]) for r in group) for group in (discovery, remaining)],
        unique=[len(a), len(b)],
        recurring_in_remaining=sum(any(a[tuple(k)] >= 2 for k, n in r["patterns"]) for r in remaining),
        windows=sum(n for r in rows for k, n in r["patterns"]),
        leading=[dict(tools=k, discovery=a[k], remaining=b[k]) for k in ranked[:20]],
    )


def clip(ep, starts):
    """Keep observed events and their actual outcomes. Never add a success annotation."""
    identities = {e.event_id for e in starts}
    parents = {e.parent_event_id for e in starts}
    events = [
        e
        for e in ep.ordered()
        if e.event_id in identities | parents
        or e.parent_event_id in identities
        or e.kind in ("episode.started", "episode.finished")
    ]
    sample = Episode(episode_id=ep.episode_id, events=events)
    if len(normalize_episode(sample).steps) != 3 or sample.succeeded() is not None:
        raise ValueError("unexpected window or grade")
    return sample


def commons_samples(folder):
    from jdsl_harness.store import HarnessStore

    data = json.loads((folder / "counts.json").read_text())
    store = HarnessStore(folder / "captures")
    for i, record in enumerate(data["files"]):
        if not record["counts"]["same_target"]:
            continue
        for ep in store.capture_episodes(record["capture"]):
            steps = normalize_episode(ep).steps
            if not gre(steps)[1]:
                continue
            for j in range(len(steps) - 2):
                if not gre(steps[j : j + 3])[1]:
                    continue
                starts = [r for r in ep.ordered() if r.kind == "tool.call.started"]
                if len(steps) != len(starts):
                    raise ValueError("cannot map normalized calls")
                yield i, clip(ep, starts[j : j + 3])
                break
            break


def agent_samples(folder, rows, top):
    from jdsl import segment_episodes
    from jdsl_harness.atif import _project, read_atif

    selected = {k: [] for k in top}
    arguments = set()
    matches = 0
    for i, (key, records) in enumerate(sessions(folder / "agentlogs")):
        info = rows[i]
        if info["session"] != hashlib.sha256(key.encode()).hexdigest():
            raise ValueError("source drift")
        calls, flags = extract(records, strict=False)
        if info["error"] or flags["unparsed"] or flags["unmatched"]:
            continue
        matched = False
        chosen = {}
        counts = Counter()
        for triple in windows(calls):
            names = tuple(c["tool"] for c in triple)
            counts[names] += 1
            payload = [(c["tool"], c["arguments"]) for c in triple]
            fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).digest()
            if i < SPLIT:
                arguments.add(fingerprint)
                if names in selected and len(selected[names]) < LIMIT:
                    chosen.setdefault(names, triple)
            else:
                matched |= fingerprint in arguments
        if counts != {tuple(k): n for k, n in info["patterns"]}:
            raise ValueError("window drift")
        matches += matched
        if chosen:
            doc = read_atif(folder / "sample-01" / f"{i:04d}.atif.jsonl")
            (ep,) = segment_episodes(list(_project(doc, doc.trajectories[0], "projection", retain=False)))
            starts = {r.payload["action_id"]: r for r in ep.events if r.kind == "tool.call.started"}
            for names, triple in chosen.items():
                piece = clip(ep, [starts[c["id"]] for c in triple])
                if [s.arguments for s in normalize_episode(piece).steps] != [c["arguments"] for c in triple]:
                    raise ValueError("changed observed arguments")
                selected[names].append((i, piece))
    return selected, matches


def attempt(folder, pieces, names):
    from jdsl_harness.eval.execution import freeze_execution
    from jdsl_harness.eval.trace_probe import admit

    folder.mkdir()
    samples = [e for _, e in pieces]
    normalized = [normalize_episode(e) for e in samples]
    if not samples or not all(tuple(s.host_tool for s in e.steps) == names for e in normalized):
        raise ValueError("selected window does not match the planned pattern")
    result = dict(
        tools=names,
        sessions=[i for i, _ in pieces],
        grades=sum(e.succeeded() is not None for e in samples),
        succeeded=None,
        admitted=False,
        executed=False,
        argument_fields=[len({k for e in normalized for k in e.steps[i].arguments}) for i in range(3)],
        distinct_args=[len({json.dumps(e.steps[i].arguments, sort_keys=True) for e in normalized}) for i in range(3)],
        failed_steps=sum(s.ok is False for e in normalized for s in e.steps),
    )
    try:
        frozen = freeze_execution(samples, key="A8", directory=folder, verify_only=True, infer_guards=True)
        compiled = frozen.compiled
        report = frozen.metadata["compiler_verification"]
        result.update(
            verification=report.get("status"),
            checks=report.get("counts"),
            structural=report.get("structural_ok"),
            residual_flags=len(compiled.residual_flags or []),
            nodes=Counter(n.type for n in frozen.loaded.ir.walk()),
        )
        result["artifact"] = admit(frozen)
        result["admitted"] = True
    except Exception as exc:
        result["exception"] = type(exc).__name__
        result["detail"] = (
            "empty sequence"
            if "has no children" in str(exc)
            else ("verification failed" if "verification incomplete" in str(exc) else "see local diagnostic")
        )
        with (folder / "local-error.txt").open("x") as f:
            f.write(str(exc))
    return result


def run(folder, out):
    rows = [json.loads(line) for line in (folder / "sample-01/sessions.jsonl").read_text().splitlines()]
    result = rank(rows)
    top = [p["tools"] for p in result["leading"][:3]]
    selected, result["exact_argument_matches"] = agent_samples(folder, rows, top)
    selected["Grep", "Read", "Edit"] = list(commons_samples(folder / "commons-import"))
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with (out / "plan.json").open("x") as f:
        json.dump(
            dict(
                sequences=[dict(names=k, indices=[i for i, _ in v]) for k, v in selected.items()],
                flags=dict(infer_guards=True, infer_residuals=False, infer_admissibility=False),
            ),
            f,
            indent=2,
        )
    result["builds"] = []
    for i, (names, examples) in enumerate(selected.items()):
        status = attempt(out / str(i), examples, names)
        print(status)
        result["builds"].append(status)
    with (out / "summary.json").open("x") as f:
        json.dump(result, f, indent=2, sort_keys=True)
    print("recurrence and exact argument matches", result["recurring_in_remaining"], result["exact_argument_matches"])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.folder, args.out)
