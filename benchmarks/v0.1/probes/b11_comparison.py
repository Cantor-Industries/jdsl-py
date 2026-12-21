"""B11 paired infrastructure run; offline fixtures are not model-quality evidence.

    .venv/bin/python benchmarks/v0.1/probes/b11_comparison.py --output /tmp/jdsl-b11

The frozen config declares its cases and the explicitly disclosed A4/A5 transport
fixtures. All six arms retain one row per case/repeat. A0 is unavailable without
an independently approved live adapter; an absent artifact is never skipped.
No provider IDs, prices or spending are created by this command.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from jdsl_harness.eval.comparison import (
    ComparisonCase,
    ComparisonFamily,
    finalize_report,
    prepare_candidates,
    run_comparison,
)
from jdsl_harness.eval.config import load_config
from jdsl_harness.eval.fixtures import offline_supply


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path,
                        default=Path(__file__).resolve().parents[1] / "comparison_offline.json")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    document = json.loads(args.config.read_text(encoding="utf-8"))
    config = load_config(args.config)
    if config.backend != "offline_mock":
        raise ValueError("this probe is deliberately limited to offline infrastructure runs")
    families = [ComparisonFamily(
        item["family"], item["world"],
        tuple(ComparisonCase(item["world"], seed, scenario_group_id=item["world"])
              for seed in item["seeds"]),
        infer_residuals=item.get("infer_residuals", False),
        infer_admissibility=item.get("infer_admissibility", False),
        infer_guards=item.get("infer_guards", False),
    ) for item in document["cases"]]
    preliminary = prepare_candidates(families, config=config, directory=args.output)
    supply = offline_supply(families, directory=args.output,
                            evidence={item.family.family_id: item.evidence_digest
                                      for item in preliminary})
    candidates = prepare_candidates(families, config=config, directory=args.output, supply=supply)
    run = run_comparison(candidates, config=config, directory=args.output)
    report = finalize_report(run, config)
    summary = report["summary"]
    print("B11 status=offline_mock_infrastructure_only; no live model comparison")
    print(f"rows={len(run.rows)} resumed={run.resumed} output={args.output}")
    print(json.dumps({arm: {
        "raw_n": cell["raw_n"], "successes_n": cell["successes_n"],
        "unexecuted_n": cell["unexecuted_n"],
        "terminal_non_success_n": cell["terminal_non_success_n"],
        "measured_evaluation_cost_usd": cell["measured_evaluation_cost_usd"],
    } for arm, cell in summary["arms"].items()}, sort_keys=True))


if __name__ == "__main__":
    main()
