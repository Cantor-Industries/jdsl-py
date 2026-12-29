"""Check the committed B17 outputs using a local copy of the pinned FinQA dev split."""

import argparse
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from verify_b17 import check

from jdsl_harness.eval import finqa_probe as fp


def check_bundle(dev):
    evidence = Path(__file__).resolve().parent / "b17"
    entries = (evidence / "SHA256SUMS").read_text().splitlines()
    for line in entries:
        digest, filename = line.split("  ", 1)
        if hashlib.sha256((evidence / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f"changed evidence file {filename}")
    if hashlib.sha256(dev.read_bytes()).hexdigest() != fp.DEV_SHA:
        raise ValueError("wrong FinQA development split")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "base"
        shutil.copytree(evidence, base)
        (base / "finqa").mkdir()
        shutil.copyfile(dev, base / "finqa/dev.json")
        projected = Path(tmp) / "projection"
        fp.prepare(base / "finqa/dev.json", projected)
        run = base / "b17-01"
        if (projected / "plan.json").read_bytes() != (run / "package/plan.json").read_bytes():
            raise ValueError("projected split or source changed")
        shutil.copyfile(projected / "questions.json", run / "package/questions.json")
        check(base, run)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dev", type=Path)
    check_bundle(parser.parse_args().dev)
