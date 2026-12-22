"""B11 approval-gated six-arm development-live pilot infrastructure.

All paths fail closed without exact owner approval, authenticated preflight,
validated immutable token counters, independent A4 authorship, and A5 isolation.
The safe offline entry is ``plan``; see ``docs/evaluation.md`` for full commands.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve()
sys.path.insert(0, str(SCRIPT.parents[3]))

from jdsl_harness.eval.live_cli import main  # noqa: E402


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("plan", "audit", "approve", "construct", "launch", "resume", "checkpoint", "report"):
        command = commands.add_parser(name)
        command.add_argument("--config", type=Path, required=True)
        command.add_argument("--cases", type=Path, required=True)
        command.add_argument("--pricebook", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--private-root", type=Path)
        command.add_argument("--tokenizer-adapter", type=Path)
        command.add_argument("--authored-manifest", type=Path)
        command.add_argument("--authored-root", type=Path)
        command.add_argument("--a5-boundary-proof", type=Path)
        command.add_argument("--a5-launcher", type=Path)
        command.add_argument("--appworld-root", type=Path)
        command.add_argument("--appworld-manifest", type=Path)
    return root


if __name__ == "__main__":
    raise SystemExit(main(parser().parse_args()))
