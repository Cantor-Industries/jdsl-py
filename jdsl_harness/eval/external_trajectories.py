"""Offline public trajectory measurements. No tool invocation and no inferred grades."""

from collections import Counter


def call_counts(events):
    started, ended = set(), set()
    counts = Counter()
    for event in events:
        kind = event.kind
        counts[kind] += 1
        if kind == "tool.call.started":
            if event.event_id in started:
                raise ValueError("duplicate tool call")
            started.add(event.event_id)
        elif kind in {"tool.call.completed", "tool.call.failed"}:
            parent = event.parent_event_id
            if parent not in started or parent in ended:
                raise ValueError("unmatched or duplicate terminal event")
            ended.add(parent)
    return dict(
        started=len(started),
        completed=counts["tool.call.completed"],
        failed=counts["tool.call.failed"],
        incomplete=len(started - ended),
        proposed=counts["tool.call.proposed"],
    )


def gre(steps):
    """Observed adjacency in a single normalized episode, regardless of outcome."""
    found = False
    for a, b, c in zip(steps, steps[1:], steps[2:], strict=False):
        if (a.host_tool, b.host_tool, c.host_tool) == ("Grep", "Read", "Edit"):
            found = True
            path = b.arguments.get("file_path")
            if path and c.arguments.get("file_path") == path:
                return True, True
    return found, False


def inspect_file(path, store, source_format="claude-code"):
    from jdsl_harness.atif import import_atif
    from jdsl_harness.compiler.package import normalize_all

    capture = import_atif(store, path, source_format=source_format)
    counts = call_counts(store.capture_events(capture))
    episodes = list(store.capture_episodes(capture))
    steps = [ep.steps for ep in normalize_all(episodes)]
    matches = [gre(seq) for seq in steps]
    return dict(
        **counts,
        episodes=len(episodes),
        graded=sum(e.succeeded() is not None for e in episodes),
        gre=int(any(a for a, b in matches)),
        same_target=int(any(b for a, b in matches)),
    ), episodes


def commons(folder, out):
    import json

    from jdsl_harness.store import HarnessStore

    from .external_sources import COMMONS, checked_files

    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    store = HarnessStore(out / "captures")
    totals = Counter()
    results = []
    for path in checked_files(COMMONS, folder):
        metrics, episodes = inspect_file(path, store)
        results.append(dict(file=path.name, capture=episodes[0].events[0].capture_id, counts=metrics))
        totals.update(metrics)
    with (out / "counts.json").open("x") as f:
        json.dump(dict(source=COMMONS, files=results, totals=dict(totals)), f, indent=2)
    print(len(results), totals)


def main():
    import argparse
    import tempfile
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument(
        "--offline", type=Path, help="Recheck a saved Trace Commons acquisition using temporary storage"
    )
    options.add_argument("--source", type=Path, help="Pinned local source folder")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if bool(args.source) != bool(args.output):
        parser.error("use --source and --output together")
    if args.offline:
        with tempfile.TemporaryDirectory() as tmp:
            commons(args.offline, Path(tmp) / "import")
    else:
        commons(args.source, args.output)


if __name__ == "__main__":
    main()
