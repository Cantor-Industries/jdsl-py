"""Predeclare and independently classify the public 16-case panel. Never invokes A8."""

from collections import Counter
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

from original import wire
from provenance import ARTIFACT, BASE, EXPECTED, RAW, dump, load, require, sha
from science_order_audit import Root, portfolio, validate, verify

from jdsl_harness.eval.workflows import grid, public
from jdsl_harness.eval.workflows.s01 import S01

# The slot label is audit metadata, never a runtime input. All seeds are fixed
# before the first reference run; no replacement loop or A8-driven selection.
SLOTS = (
    ("rate completion", 1, 101, 202),
    ("decay completion", 2, 301, 402),
    ("profile refusal", 3, 503),
    ("profile refusal", 5, 600),
    ("rank refusal", 3, 704, 802),
    ("domain refusal", 5, 901, 1000),
    ("fit exhaustion", 4, 1105, 1204),
    ("successful restart", 4, 1305, 1404),
    ("solver exhaustion", 4, 1505, 1604),
)
OFFSET = 1_500_000_000_000
PANEL = [
    (path, Root("S", condition, "evaluation", OFFSET + suffix))
    for path, condition, *suffixes in SLOTS
    for suffix in suffixes
]


def normalized(samples):
    return public.digest(["S", sorted((str(Fraction(s["t"])), str(Fraction(s["raw"]))) for s in samples)])


def shape_of(r):
    if r.family != "S":
        return None
    return normalized(r.fresh().samples)


def record(root):
    return dict(root=asdict(root), name=root.name, rational_shape=shape_of(root))


def sample_history():
    """Use known public inputs and retained ledgers, including the discarded pre-fit draft."""
    manifest = load(BASE / "manifest.json")
    old = load(RAW / "a8-science-reuse-01/plan.json")
    common = portfolio()
    sources = {
        "portfolio": common,
        "earlier_eight": [Root(**v) for v in old["evaluation"]],
        "saved_evaluation": [Root(**v) for v in manifest["evaluation"]],
    }
    for k, values in manifest["construction"].items():
        sources["construction_" + k] = [Root(**r) for r in values]

    def from_namespace(ns):
        return [
            Root("S", c, "evaluation", int(public.digest([ns, c, j])[:12], 16)) for c in range(1, 6) for j in range(4)
        ]

    require(sources["saved_evaluation"] == from_namespace("a8-evidence-disjoint-v2"), "replacement identity mismatch")
    rejected = load(RAW / "a8-evidence-00/conflict.json")
    discarded = from_namespace(rejected["generator"])
    clash = next(r for r in discarded if r.name == rejected["candidate"])
    initial = next(r for r in common if r.name == rejected["collision"])
    require(shape_of(clash) == shape_of(initial) and clash.seed != initial.seed, "draft conflict not reproduced")
    sources["discarded_draft_reconstructed_exclusions"] = discarded
    # Extra exclusions for the small local control roots. They are not part of the panel.
    sources["unit_test_controls"] = [Root("S", c, "construction", seed) for c in range(1, 6) for seed in range(4)]
    legacy = load(BASE / "prior-samples.json")["checked"]
    historical = load(BASE / "overlap.json")["prior"]
    seed_index = {r.seed for roots in sources.values() for r in roots}
    for cached in historical.values():
        if isinstance(cached, dict):
            seed_index.update(cached["seeds"])
    seed_index.update(legacy)
    old_shapes = {str(seed): normalized(S01(seed).host.samples) for seed in legacy}
    old_shapes["asymmetric_quadratic_control"] = normalized(
        [{"t": t, "raw": x} for t, x in zip([0, 1, 2, 4], [0, 2.5, 7, 22], strict=True)]
    )
    for tag, roots in sources.items():
        for r in roots:
            if r.family == "S":
                old_shapes[tag + "/" + r.name] = shape_of(r)
    return (sources, seed_index, old_shapes, historical, rejected)


def separation():
    sources, seeds, old_shapes, history, rejected = sample_history()
    panel = [root for _, root in PANEL]
    prior = (
        sources["portfolio"]
        + sources["earlier_eight"]
        + sources["saved_evaluation"]
        + [*sources["construction_B"][10:], *sources["construction_C"][10:]]
    )
    # Official shape checker on the nonduplicated roots; also compare exact
    # rational samples against legacy formatting, test controls and the old draft.
    conflicts = []
    for r in panel:
        if r.seed in seeds:
            conflicts.append((r.name, "seed"))
        for name, shape in old_shapes.items():
            if shape_of(r) == shape:
                conflicts.append((r.name, name))
    if len({r.seed for r in panel}) != 16 or len({shape_of(r) for r in panel}) != 16:
        conflicts.append(("panel", "internal duplication"))
    result = dict(
        seeds=sorted(seeds),
        legacy_and_prior_shapes=old_shapes,
        prior_files=history,
        cohorts={k: [record(r) for r in roots] for k, roots in sources.items()},
        rejected_draft=rejected,
        conflicts=conflicts,
        nonduplicated_main_roots=len(prior),
        panel=[record(r) for r in panel],
    )
    if not conflicts:
        result["validated_fingerprints"] = validate(prior + panel)
    return result


def freeze(out):
    from facts import assess

    out.mkdir(exist_ok=False, parents=True)
    hashes = [(root, record(r)) for root, r in PANEL]
    dump(
        out / "predeclared.json",
        dict(
            cases=hashes,
            base_seed=OFFSET,
            rule="Fixed slots. No search, replacements or retries. Two roots per path.",
            scope="supplementary public diagnosis only",
            package=EXPECTED["C/A8.jdsl"],
        ),
    )
    comparison = separation()
    dump(out / "overlap.json", comparison)
    require(not comparison["conflicts"], "collision found; no substitutions allowed")
    actual = {}
    fingerprints = validate([r for _, r in PANEL])
    for target, root in PANEL:
        h = root.fresh()
        terminal = verify(h.request, h.call)
        actual[root.name] = wire(
            dict(
                design=target,
                root=asdict(root),
                request=h.request,
                profiles=h.profiles,
                samples=h.samples,
                initial=fingerprints[root.name],
                terminal=terminal,
                audit=h.audit,
                effects=h.effects,
                assessment=assess(h),
            )
        )
    dump(out / "references.json", actual)
    counts = Counter(r["assessment"]["path"] for r in actual.values())
    variants = Counter(
        r["assessment"]["profile_subtype"] for r in actual.values() if r["assessment"]["path"] == "profile refusal"
    )
    require(len(counts) == 8 and set(counts.values()) == {2}, "reference allocation mismatch")
    require(variants == {"ambiguous": 1, "incompatible units": 1}, "profile allocation mismatch")
    require(
        all(
            r["assessment"]["path"] == r["design"]
            and r["assessment"]["supplementary"]
            and not r["assessment"]["negative_findings"]
            for r in actual.values()
        ),
        "reference audit failure; stop without replacing cases",
    )
    require(sha(ARTIFACT) == EXPECTED["C/A8.jdsl"], "saved package digest mismatch")
    require(grid.contract() == load(BASE / "manifest.json")["policy"], "policy mismatch")
    freeze_record = dict(
        original_manifest_sha256=sha(BASE / "manifest.json"),
        package=EXPECTED["C/A8.jdsl"],
        source_patch=EXPECTED["source.patch"],
        policy=grid.contract(),
        root_order=[c.name for _, c in PANEL],
        fingerprints=fingerprints,
        reference_paths=counts,
        profiles=variants,
        files={f: sha(out / f) for f in ("predeclared.json", "overlap.json", "references.json")},
    )
    dump(out / "frozen.json", freeze_record)
    print(sha(out / "frozen.json"), dict(counts), dict(variants))


if __name__ == "__main__":
    import sys

    freeze(Path(sys.argv[1]))
