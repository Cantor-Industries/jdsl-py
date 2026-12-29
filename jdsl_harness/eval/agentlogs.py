"""Loss-aware tool projection of public AgentLogs sessions for ATIF. No commands are run."""

import json
from collections import Counter

from .external_sources import AGENTLOGS, checked_files


def sessions(folder, limit=1000):
    """Read only the published log columns needed for tool pairing, in physical order."""
    import pyarrow.parquet as pq

    columns = [
        "session",
        "entry_index",
        "parsed",
        "data.agentId",
        "data.role",
        "data.tool_call_id",
        "data.content",
        "data.choices.list.element.message.tool_calls",
        "data.choices.list.element.delta.tool_calls",
    ]
    previous = None
    seen = set()
    rows = []
    for path in checked_files(AGENTLOGS, folder):
        f = pq.ParquetFile(path)
        for batch in f.iter_batches(batch_size=512, columns=columns):
            for row in batch.to_pylist():
                key = row["session"]["id"]
                if previous != key:
                    if rows:
                        yield previous, rows
                        if len(seen) == limit:
                            return
                    if key in seen:
                        raise ValueError("non-contiguous session")
                    previous = key
                    seen.add(key)
                    rows = []
                rows.append(row)
    raise ValueError("insufficient session boundaries")


def extract(rows, *, strict=True):
    stats = Counter()
    calls = {}
    terminals = {}
    for index, r in enumerate(rows):
        if r["entry_index"] != index:
            raise ValueError("index gap")
        d = r["data"] or {}
        if not r["parsed"]:
            stats["unparsed"] += 1
        for choice in d.get("choices") or []:
            for kind in ("delta", "message"):
                for raw in (choice.get(kind) or {}).get("tool_calls") or []:
                    key = raw["id"]
                    if not key:
                        raise ValueError("missing call ID")
                    fields = (raw.get("function_name"), raw.get("function_arguments"))
                    if key in calls:
                        old = calls[key]
                        if (old["tool"], old["raw"]) != fields:
                            old.setdefault("conflicts", []).append(dict(index=index, tool=fields[0], raw=fields[1]))
                            stats["conflicting_announcements"] += 1
                            continue
                        stats["repeated"] += 1
                        continue
                    calls[key] = dict(id=key, tool=fields[0], raw=fields[1], start=index, agent=d.get("agentId"))
        if d.get("role") == "tool":
            key = d["tool_call_id"]
            terminals.setdefault(key, []).append(dict(output=d.get("content"), end=index))
    for key, results in terminals.items():
        item = calls.get(key)
        if not item:
            if strict:
                raise ValueError("unmatched result")
            stats["unmatched"] += len(results)
            continue
        if len(results) != 1:
            if strict:
                raise ValueError("duplicate result")
            item["duplicate_results"] = results
            stats["duplicate_results"] += len(results)
            continue
        item.update(results[0])
        if item["end"] <= item["start"]:
            stats["out_of_order"] += 1
    for item in calls.values():
        if "conflicts" in item:
            stats["ambiguous_ids"] += 1
        stats["missing"] += int("output" not in item)
        try:
            args = json.loads(item["raw"])
        except (TypeError, ValueError):
            args = None
        if not item["tool"] or not isinstance(args, dict):
            stats["invalid_arguments"] += 1
        item["arguments"] = args
    return list(calls.values()), stats


def admissible(call):
    return bool(
        call["tool"]
        and isinstance(call["arguments"], dict)
        and not call.get("conflicts")
        and not call.get("duplicate_results")
        and call.get("end", call["start"] + 1) > call["start"]
    )


def records(tid, calls, *, agent="AgentLogs", version=AGENTLOGS[1]):
    """Consolidate only identifiable requests. Preserve list-valued result content as JSON."""
    from jdsl_harness.atif import NAMESPACE

    groups = {}
    for call in calls:
        if not admissible(call):
            continue
        action = dict(
            type="tool", action_id=call["id"], name=call["tool"], executor="environment", arguments=call["arguments"]
        )
        if "output" in call:
            action["output"] = [
                dict(type="data", data={"value": call["output"]}, extensions={NAMESPACE: {"wrapped_value": True}})
            ]
        groups.setdefault(call["start"], []).append(action)
    yield dict(type="meta", meta=dict(schema_version="ATIF-v2.0", document_type="trajectories"))
    yield dict(
        type="trajectory",
        trajectory_id=tid,
        trajectory=dict(agent=dict(name=agent, version=version), step_count=len(groups)),
    )
    for number, (index, actions) in enumerate(groups.items(), start=1):
        yield dict(
            type="step",
            trajectory_id=tid,
            step=dict(
                step_id=number,
                source="agent",
                actions=actions,
                content=[dict(type="action", action_id=a["action_id"]) for a in actions],
                extensions={"org.jdsl.agentlogs": {"entry_index": index}} if agent == "AgentLogs" else {},
            ),
        )


def confirmed(c):
    return admissible(c) and "output" in c and c["output"] is not None


def windows(calls):
    """Keep triplets within the observed agent. Never bridge a censored or parallel call."""
    for a, b, c in zip(calls, calls[1:], calls[2:], strict=False):
        if a["agent"] != b["agent"] or a["agent"] != c["agent"]:
            continue
        if all(map(confirmed, (a, b, c))) and a["end"] < b["start"] and b["end"] < c["start"]:
            yield (a, b, c)


def validate_atif(path, calls):
    from jdsl import segment_episodes
    from jdsl_harness.atif import _project, read_atif

    from .external_trajectories import call_counts

    doc = read_atif(path)
    (trajectory,) = doc.trajectories
    events = list(_project(doc, trajectory, "projection", retain=False))
    metrics = call_counts(events)
    expected = [c for c in calls if admissible(c)]
    starts = [e for e in events if e.kind == "tool.call.started"]
    outputs = {e.parent_event_id: e.payload["result"] for e in events if e.kind == "tool.call.completed"}
    for event, call in zip(starts, expected, strict=True):
        if (event.payload["action_id"], event.payload["tool"]["host_name"], event.payload["arguments"]) != (
            call["id"],
            call["tool"],
            call["arguments"],
        ):
            raise ValueError("argument pairing")
        if ("output" in call) != (event.event_id in outputs) or outputs.get(event.event_id) != call.get("output"):
            raise ValueError("output pairing")
    metrics["graded"] = sum(e.succeeded() is not None for e in segment_episodes(events))
    return metrics


def project(folder, out):
    from hashlib import sha256

    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    counts = Counter()
    with (out / "sessions.jsonl").open("x") as stream:
        for i, (key, rows) in enumerate(sessions(folder)):
            calls, flags = extract(rows, strict=False)
            tid = sha256(key.encode()).hexdigest()
            metrics = {}
            error = None
            if any(map(admissible, calls)):
                path = out / f"{i:04d}.atif.jsonl"
                with path.open("x") as f:
                    for record in records(tid, calls):
                        f.write(json.dumps(record, allow_nan=False) + "\n")
                try:
                    metrics = validate_atif(path, calls)
                except ValueError as exc:
                    error = type(exc).__name__
            patterns = Counter()
            if not error and not flags["unparsed"] and not flags["unmatched"]:
                patterns.update(tuple(t["tool"] for t in w) for w in windows(calls))
            counts.update(flags)
            counts.update(metrics)
            counts.update(
                sessions=1, distinct=len(calls), empty=int(not metrics and not error), invalid=int(bool(error))
            )
            item = dict(
                index=i,
                session=tid,
                entries=len(rows),
                distinct=len(calls),
                flags=flags,
                metrics=metrics,
                error=error,
                patterns=[(list(k), v) for k, v in sorted(patterns.items())],
            )
            stream.write(json.dumps(item, sort_keys=True) + "\n")
            stream.flush()
            if (i + 1) % 200 == 0:
                print(i + 1, counts["invalid"], flush=True)
    print(counts)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    project(args.folder, args.out)
