"""Post-freeze check against prior selected public inputs. No resampling."""

import json
import tarfile
from collections import Counter
from pathlib import Path

from jdsl_harness.eval.workflows import b20, grid, public


def check(roots):
    old = Path("evidence/jdsl-bench-v0.1/raw/a8-c-audit-01/panel/overlap.json")
    prior = json.loads(old.read_text())
    history = set(prior["validated_fingerprints"])
    p = Path("evidence/jdsl-bench-v0.1-review/jdsl-bench-v0.1-family-evidence-01.tar.gz")
    if grid.sha(p) != "50c6f97a11a4a35aa2c23e4a1deee1ccc10ef591cd8464a592fffc5842e88481":
        raise ValueError("historical study changed")
    with tarfile.open(p) as tar:
        history.update(json.load(tar.extractfile("family-evidence-01/manifest.json"))["fingerprints"])
    selected = []
    for name in sorted(history):
        tag, seed = name.split("-")
        selected.append(public.Root(tag[0], int(tag[1:]), "evaluation", int(seed)))
    conflicts = []
    for c in roots:
        for old in selected:
            try:
                public.validate([old, c])
            except ValueError:
                conflicts.append([c.name, old.name])
    return dict(
        prior=len(selected),
        new=len(roots),
        prior_by_family=dict(Counter(c.family for c in selected)),
        duplicate_seed_or_normalized_shape=conflicts,
    )


if __name__ == "__main__":
    print(json.dumps(check(b20.panel()), indent=2))
