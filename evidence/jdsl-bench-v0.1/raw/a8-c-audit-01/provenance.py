"""Read-only identity checks of the production evidence and current source."""

import hashlib
import json
import runpy
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
RAW = Path("benchmarks/v0.1/raw")
BASE = RAW / "a8-evidence-01"
SECOND = RAW / "a8-evidence-02"
ARTIFACT = BASE / "C/A8.jdsl"
EXPECTED = {
    "C/A8.jdsl": "c8844d1e70e20fd1bb31b654393f46e81047c44fb5cbff2cc068bd8599612d87",
    "source.patch": "990198e3b19a1922aa010d3d6055ee3e851c2b4bd7627093841c31eb656689e8",
}


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load(p):
    return json.loads(p.read_bytes())


def dump(p, value):
    with p.open("x", encoding="utf8") as f:
        json.dump(value, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(["git", "--no-optional-locks", *args])


def source_check():
    before = load(BASE / "before.json")
    require(before == load(BASE / "after.json") == load(BASE / "manifest.json")["source"], "run source disagreement")
    require(before["diff_sha256"] == sha(BASE / "source.patch"), "recorded diff mismatch")
    patch = git("diff", "--binary", "HEAD", "--", "jdsl", "jdsl_harness", "test")
    for name in sorted(before["untracked"]):
        diff = subprocess.run(
            ["git", "--no-optional-locks", "diff", "--no-index", "--binary", "/dev/null", name], capture_output=True
        )
        require(diff.returncode == 1, "diff input unavailable: " + name)
        patch += diff.stdout
    return {
        "run": before,
        "current_head": git("rev-parse", "HEAD").decode().strip(),
        "current_tree": git("rev-parse", "HEAD^{tree}").decode().strip(),
        "current_patch_sha256": hashlib.sha256(patch).hexdigest(),
        "exact_patch": patch == (BASE / "source.patch").read_bytes(),
    }


def trace_verifier():
    files = set()
    active = True

    def watcher(name, args):
        if active and name == "open" and isinstance(args[0], str):
            candidate = Path(args[0]).resolve()
            if candidate.is_relative_to(RAW.resolve()):
                files.add(str(candidate.relative_to(Path.cwd())))

    sys.addaudithook(watcher)
    runpy.run_path(str(BASE / "verify.py"), run_name="__main__")
    active = False
    return {p: sha(Path(p)) for p in sorted(files)}


def input_paths():
    checks = {}
    for base in (BASE, SECOND):
        checks[str(base)] = {
            "exists": base.is_dir(),
            "files": {
                name: sha(base / name) if (base / name).is_file() else None
                for name in [
                    *EXPECTED,
                    "manifest.json",
                    "support-ledger.json",
                    "C/grid/runs.jsonl",
                    "verify.py",
                    "pair.py",
                ]
            },
        }
    for name, expected in EXPECTED.items():
        require(checks[str(BASE)]["files"][name] == expected, "mismatched saved file: " + name)
    return checks


def established():
    sys.path.insert(0, str(Path.cwd()))
    from jdsl.package import load_package
    from jdsl_harness.eval.workflows import grid, public

    checks = input_paths()
    source = source_check()
    require(
        source["exact_patch"]
        and source["current_head"] == source["run"]["head"]
        and source["current_tree"] == source["run"]["tree"],
        "live source differs from saved experiment",
    )
    verifier = trace_verifier()
    manifest = load(BASE / "manifest.json")
    all_support = load(BASE / "support-ledger.json")
    require(all_support == {k: load(BASE / k / "support.json") for k in "ABC"}, "aggregate ledger differs")
    require(manifest["policy"] == grid.contract(), "policy or checker changed")
    require(manifest["thresholds"] == [2, 1, 3], "unexpected thresholds")
    roots = [public.Root(**d) for d in manifest["evaluation"]]
    require(public.validate(roots) == manifest["fingerprints"], "manifest inputs changed")
    data = load(BASE / "C/records.json")
    training = [public.Root(**d) for d in manifest["construction"]["C"]]
    require([r.name for r in training] == [r["root"] for r in data], "construction identities disagree")
    public.validate(roots + training)
    model = load_package(ARTIFACT)
    episodes = {r["episode"] for r in data}
    require(len(episodes) == len(training) == model.manifest.source["episode_count"] == 16, "wrong construction count")
    require(
        {e for p in model.provenance for e in p.source_episodes} == episodes,
        "package lineage differs from retained records",
    )
    ids = {n.id for n in model.ir.walk() if n.type in ("guard", "action")}
    require({p.node_id for p in model.provenance if p.source_episodes} == ids, "missing action or guard evidence")
    require(model.manifest.verification == load(BASE / "C/verification.json"), "embedded verification mismatch")
    slot = load(BASE / "C/freeze.json")
    require(slot["hash"] == sha(ARTIFACT) == EXPECTED["C/A8.jdsl"], "slot digest mismatch")
    require(slot["evidence"] == public.digest([r["record"] for r in data]), "construction digest mismatch")
    require(all(load(BASE / "summary.json")["C"][k] == v for k, v in slot.items()), "summary disagrees with slot")
    require(set(slot["tools"]) == {n.tool for n in model.ir.walk() if n.type == "action"}, "different tools")
    check = load(BASE / "C/grid/manifest.json")
    require(
        check["complete"]
        and check["rows"] == 20
        and check["enabled_arms"] == ["A8"]
        and check["repeats"] == 1
        and check["backend"] == "offline_mock",
        "grid metadata mismatch",
    )
    require({r.seed for r in roots} == {c["seed"] for c in check["cases"]}, "grid roots mismatch")
    construction = load(BASE / "C/grid/construction.json")["families"]
    require(
        len(construction) == 1 and construction[0]["family"] == "S" and construction[0]["construction"]["A8"] == slot,
        "construction ledger mismatch",
    )
    guards = [n for n in model.ir.walk() if n.type == "guard"]
    require(len(guards) == len(all_support["C"]) == slot["gates"] == slot["eligible"], "guard count mismatch")
    exprs = sorted(public.encode(n.expression) for n in guards)
    require(exprs == sorted(public.encode(row["expression"]) for row in all_support["C"]), "guard expressions mismatch")
    for gate in all_support["C"]:
        counts = gate["checks"]["support"]
        require(
            len(set(gate["positive"])) == counts["positive"]
            and len(set(gate["negative"])) == counts["negative"]
            and gate["checks"]["ok"]
            and not gate["checks"]["domain"]["counterexamples"],
            "bad guard support",
        )
    conflict = load(RAW / "a8-evidence-00/conflict.json")
    other = [
        "pair.py",
        "support-ledger.json",
        "C/freeze.json",
        "C/grid/manifest.json",
        "C/grid/config.resolved.json",
        "C/grid/construction.json",
        "overlap.json",
        "prior-samples.json",
    ]
    return dict(
        run=str(BASE),
        artifact_checks=checks,
        git=source,
        verifier_opened=verifier,
        supplemental_read={str(BASE / f): sha(BASE / f) for f in other},
        rejected_draft=conflict,
        replacement_manifest_digest=public.digest(manifest),
        package_verification=model.manifest.verification,
        episode_count=len(episodes),
        provenanced_nodes=len(ids),
        guards=len(guards),
        admission=manifest["admission"],
        record_digest=slot["evidence"],
        policy=manifest["policy"],
    )


if __name__ == "__main__":
    result = established()
    print("Provenance", result["episode_count"], "episodes", result["guards"], "guards")
    if len(sys.argv) == 2:
        dump(Path(sys.argv[1]), result)
