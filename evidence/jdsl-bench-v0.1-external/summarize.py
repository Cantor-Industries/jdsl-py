"""Regenerate compact public counts. Never include tool inputs, outputs or session IDs."""

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from jdsl_harness.compiler.normalize import normalize_episode
from jdsl_harness.eval.external_sources import AGENTLOGS, COMMONS, checked_files
from jdsl_harness.eval.finqa_probe import DEV_SHA, REVISION
from jdsl_harness.eval.swe_trajectory_probe import REVISION as SWE_REVISION
from jdsl_harness.eval.trajectory_reuse import SPLIT, commons_samples, rank, support


def read(path):
    return json.loads(path.read_text())


def common_fields(base):
    counts = Counter()
    for _, ep in commons_samples(base):
        a, b, c = normalize_episode(ep).steps
        path = b.arguments["file_path"]
        stripped = re.sub(r"(?m)^[ \t]*[0-9]+(?:→|→ |\t| ?[|:] )", "", b.result)
        old, new = c.arguments["old_string"], c.arguments["new_string"]
        counts.update(
            files=1,
            grep_argument_equals_read_path=a.arguments.get("path") == path,
            read_path_in_grep_result=path in a.result,
            old_literal=bool(old) and old in b.result,
            old_after_line_prefix_removal=bool(old) and old in stripped,
            new_literal=bool(new) and new in b.result,
        )
    return counts


def summarize(base):
    counts = read(base / "commons-import/counts.json")
    commons = dict(
        source=COMMONS,
        files=len(checked_files(COMMONS, base / "commons")),
        calls=counts["totals"],
        first_same_target=common_fields(base / "commons-import"),
    )
    checked_files(AGENTLOGS, base / "agentlogs")
    rows = [json.loads(line) for line in (base / "sample-01/sessions.jsonl").read_text().splitlines()]
    info = read(base / "reuse-01/summary.json")
    if json.dumps(rank(rows), sort_keys=True) != json.dumps({k: info[k] for k in rank(rows)}, sort_keys=True):
        raise ValueError("rank mismatch")
    a, b = support(rows[:SPLIT]), support(rows[SPLIT:])
    metrics = sum((Counter(r["metrics"]) for r in rows), Counter())
    distinct = sum(r["distinct"] for r in rows)
    session_info = dict(
        source=AGENTLOGS,
        source_entries=sum(r["entries"] for r in rows),
        sessions=len(rows),
        distinct=distinct,
        excluded=distinct - metrics["started"],
        projection=metrics,
        with_results=sum(r["metrics"].get("completed", 0) > 0 for r in rows),
        flags=sum((Counter(r["flags"]) for r in rows), Counter()),
        errors=sum(r["error"] is not None for r in rows),
        eligible=info["eligible_sessions"],
        unique=info["unique"],
        common=len(a.keys() & b.keys()),
        windows=info["windows"],
        recurring_in_remaining=info["recurring_in_remaining"],
        exact_argument_matches=info["exact_argument_matches"],
        leading=info["leading"][:3],
        recurring_without_bash=sum(
            any(a[tuple(k)] >= 2 and "bash" not in k for k, n in r["patterns"]) for r in rows[SPLIT:]
        ),
    )
    fin = base / "finqa-01"
    diagnostic = [read(base / f"finqa-lineage-01/{i}.json") for i in range(6)]
    joins = read(base / "swe-02/joins.json")
    return dict(
        commons=commons,
        agentlogs=session_info,
        attempts=info["builds"],
        finqa=dict(
            source=REVISION,
            sha256=DEV_SHA,
            slot=read(fin / "slot.json"),
            score=read(fin / "score.json")["summary"],
            input_orders=diagnostic,
        ),
        swe=dict(
            source=SWE_REVISION,
            attempt=read(base / "swe-02/summary.json"),
            observations=sum(r["calls"] for r in joins),
            grades=joins,
            inventory=hashlib.sha256((base / "swe/manifest.json").read_bytes()).hexdigest(),
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    rendered = json.dumps(summarize(args.base), sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.output:
        with args.output.open("x") as stream:
            stream.write(rendered)
    elif rendered != Path(__file__).with_name("measurements.json").read_text():
        raise ValueError("measurements differ")
    else:
        print("Public counts, ranks, source identities and admission results match.")
