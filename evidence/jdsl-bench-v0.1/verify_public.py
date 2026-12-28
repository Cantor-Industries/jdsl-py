"""Verify the public evidence in a disposable local copy of the historical source."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BASE = "24ad255cb85b969fd338267558ef12f6a6d10c7b"
SOURCE = "eee34e8d3cd29c20a125a6b0e7493dab5881235d"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def install_snapshot(work):
    target = work / "benchmarks/v0.1"
    copied = set()
    for line in (HERE / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        path = HERE / name
        if not name.startswith("raw/") or ".." in path.parts or path.resolve() != path:
            raise ValueError(f"Invalid snapshot path {name}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Digest mismatch for {name}")
        # This diagnostic compiles as soon as it is imported. Restore it for hashing only.
        if name == "raw/a8-evidence-01/pair.py.txt":
            name = name.removesuffix(".txt")
        dest = target / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("xb") as stream:
            stream.write(data)
        copied.add(name)
    if len(copied) != 148:
        raise ValueError("Incomplete public snapshot")
    print(f"Verified {len(copied)} public file digests", flush=True)
    return target / "raw"


def check_sources(work, raw):
    patch = raw / "a8-evidence-01/source.patch"
    git(work, "apply", "--check", str(patch))
    git(work, "apply", str(patch))
    paths = git(work, "diff", "--name-only", BASE, SOURCE, "--", "jdsl", "jdsl_harness", "test").decode().splitlines()
    if len(paths) != 14:
        raise ValueError("Unexpected source changes")
    for path in paths:
        if (work / path).read_bytes() != git(work, "show", f"{SOURCE}:{path}"):
            raise ValueError(f"Historical patch disagrees with committed source for {path}")
    print(f"Verified {len(paths)} source files against {SOURCE}", flush=True)


def check_panels(raw):
    dev = raw / "workflow-dev-01"
    frozen = json.loads((dev / "freeze.json").read_bytes())["files"]
    for name, digest in frozen.items():
        if hashlib.sha256((dev / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Development freeze mismatch for {name}")
    rows = [json.loads(line) for line in (dev / "runs.jsonl").read_bytes().splitlines()]
    cases = {row["case_id"] for row in rows}
    keys = {(row["case_id"], row["arm"], row["repeat"]) for row in rows}
    if len(cases) != 60 or len(keys) != 360 or len(rows) != 360:
        raise ValueError("Incomplete development grid")
    if {row["arm"] for row in rows} != {"A0", "A1", "A2", "A4", "A5", "A8"}:
        raise ValueError("Unexpected development arms")
    if len({row["repeat"] for row in rows}) != 1:
        raise ValueError("Unexpected repeat count")
    if any(sum(row["family"] == family for row in rows) != 120 for family in "DFS"):
        raise ValueError("Unbalanced development grid")
    print("Verified 360 distinct development rows across 60 cases and six arms", flush=True)


def main():
    with tempfile.TemporaryDirectory(prefix="jdsl-public-") as temp:
        work = Path(temp) / "source"
        # Share only the local Git object store. All checkout and patch writes stay in temp.
        git(
            REPO, "clone", "--quiet", "--local", "--shared", "--no-checkout",
            "--config", "core.autocrlf=false", str(REPO), str(work),
        )
        git(work, "checkout", "--quiet", "--detach", BASE)
        raw = install_snapshot(work)
        check_sources(work, raw)
        check_panels(raw)
        for script in ("a8-evidence-01/verify.py", "a8-c-audit-01/verify_audit.py"):
            subprocess.run([sys.executable, "-B", str(raw / script)], cwd=work, check=True)


if __name__ == "__main__":
    main()
