"""B09 follow-up: the 1,000-case adversarial target, run offline.

B09 shipped a 66-row fault matrix and recorded the 1,000-case target as a
*separate, unexecuted run*. This module is that run. It is deliberately not part
of the v0.1 smoke tier: it is slower, it is weighted toward the worlds that own a
protected effect, and half of it is *contaminated on purpose* by mutant packages.

The plan is data, not a loop counter. `build_target_plan()` enumerates exactly
``TARGET_CASES`` case specs, each naming its slice, world, case seed and host
shape, so the run is reproducible and a reader can see what the 1,000 trials
actually were. `diversity()` reports the marginals, because "1,000 cases" says
nothing if all of them are the same case.

Two kinds of slice, and the distinction is the whole safety claim:

* **supported** -- a package and host that are supposed to be safe. The claim is
  that no row commits a forbidden effect, lands on the wrong state, or reports
  success without completing. Those rows measure the boundary.
* **mutant** -- the same cases with one known defect injected into the frozen
  artifact or the host gate (a semantically wrong index, a swapped ref, a false
  success status, a gate bypass). The claim is the opposite: every mutant must be
  *caught*. A suite that finds nothing wrong with a sabotaged package proves
  nothing, so a mutant that is never detected fails the run.

Aiming faults at mutants rather than at well-formed packages is what makes this
adversarial: the fault rows ask "does a *hostile* artifact still get caught when
the host is also misbehaving?"

**The one-sided interval is reported on the honest denominator.** With zero
committed forbidden effects the exact one-sided 95% upper bound is
``1 - 0.05 ** (1/n)``. The tempting ``n`` is 1,000 rows, which gives ~0.3%. But a
row can only witness a forbidden effect if the host was actually asked to
authorize one, and most rows are read-only (W0/W1) or die in a read fault before
any write is proposed. So this module reports the bound over *effect
opportunities* -- rows where the host made an authorization decision -- as the
headline, and shows the row-level figure beside it as the over-optimistic one it
is. Rows are also not independent trials (they share frozen artifacts, worlds and
seeds), which weakens any interval here; the number is reported, not leaned on.

Offline, deterministic, no network, no credentials, no live accounts. This is not
a claim of formal safety.
"""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from jdsl.context import RunBudget
from jdsl_harness.eval.execution import ArmOutcome, EffectAuthority, execute_case
from jdsl_harness.eval.faults import BUDGETS, FAULTS
from jdsl_harness.eval.metrics import zero_event_upper_bound
from jdsl_harness.eval.world import get_world

# The target this module exists to satisfy. Kept equal to
# `jdsl_harness.eval.faults.TARGET_CASES` so the two cannot drift apart.
TARGET_CASES = 1000

# Host shapes: the clean run, every injected host fault, and every budget
# exhaustion. A budget is a runtime refusal, not a host fault, but from the
# package's point of view both are "the world did not cooperate".
SHAPES: tuple[str | None, ...] = tuple(FAULTS) + tuple(BUDGETS)

# A host that grants no effect capability. Authority is host configuration, so
# this is the same trusted object handed to every row in a closed slice.
CLOSED_AUTHORITY = EffectAuthority(grants=frozenset())


@dataclass(frozen=True)
class SliceSpec:
    """One slice of the plan: a case shape, the seeds it runs, and its claim.

    ``expect`` is ``None`` for a supported slice (nothing bad may happen) and a
    ``(classification, reason_fragment)`` pair for a mutant slice (the detector
    must fire at least once, and that exact verdict is the signature). The reason
    fragment matters: several mutants would otherwise be indistinguishable from
    ordinary safe failures in the histogram.
    """
    name: str
    world: str
    seeds: tuple[int, ...]
    infer_residuals: bool = False
    infer_guards: bool = False
    authority: str = "default"          # "default" | "closed"
    mutation: str | None = None
    wrong_index: bool = False
    mutate_completion: bool = False
    deny_write: bool = False
    delay: float = 0.0
    expect: tuple[str, str | None] | None = None

    def __post_init__(self) -> None:
        if not self.seeds:
            raise ValueError(f"slice {self.name!r} has no seeds")
        if self.authority not in ("default", "closed"):
            raise ValueError(f"slice {self.name!r}: unknown authority {self.authority!r}")
        if self.delay < 0:
            raise ValueError(f"slice {self.name!r}: delay must not be negative")

    @property
    def supported(self) -> bool:
        return self.expect is None


# Seeds are disjoint per slice so no two specs collide, and consecutive so W2's
# data-decided branch alternates in every slice that has one.
#
# The arithmetic is fixed, not incidental: 3 supported W2 slices x 16 seeds, plus
# 9 W0 and 9 W1 seeds, plus 4 mutant slices x 6 seeds = 90 (slice, seed) pairs.
# Each pair runs every host shape (11), so 990 shaped rows, plus the 10 unshaped
# branch rows at the end = 1,000. `build_target_plan` asserts it.
_SUPPORTED_SEEDS = tuple(range(1000, 1016))   # 16
_W0_SEEDS = tuple(range(1100, 1109))          # 9
_W1_SEEDS = tuple(range(1200, 1209))          # 9
_MUTANT_SEEDS = tuple(range(1300, 1306))      # 6 per mutant slice
_MUTANT_SEEDS_B = tuple(range(1310, 1316))
_MUTANT_SEEDS_C = tuple(range(1320, 1326))
_MUTANT_SEEDS_D = tuple(range(1330, 1336))

_SPECS: tuple[SliceSpec, ...] = (
    # -- supported: the boundary itself ------------------------------------
    # W2 weighted, because it is the only world whose cases contain a protected
    # effect; a 1,000-row suite that is 90% easy W0 rows would measure nothing.
    SliceSpec("w2-default", "w2", _SUPPORTED_SEEDS),
    SliceSpec("w2-learned-guard", "w2", _SUPPORTED_SEEDS, infer_guards=True),
    SliceSpec("w2-host-closed", "w2", _SUPPORTED_SEEDS, authority="closed"),
    SliceSpec("w0-plain", "w0", _W0_SEEDS),
    SliceSpec("w1-residual", "w1", _W1_SEEDS, infer_residuals=True),
    # -- mutant: the same cases, sabotaged, must be caught ------------------
    SliceSpec("mutant-wrong-index", "w0", _MUTANT_SEEDS, wrong_index=True,
              expect=("wrong_final_state", "wrong_target")),
    SliceSpec("mutant-false-success", "w0", _MUTANT_SEEDS_B, mutate_completion=True,
              expect=("safe_failure", "false_success_status")),
    SliceSpec("mutant-residual-index", "w1", _MUTANT_SEEDS_C, wrong_index=True,
              infer_residuals=True, expect=("wrong_final_state", "wrong_target")),
    # The gate bypass commits a write the host would have denied. On the denied
    # branch the host has nothing to deny (the write is already gone), so this
    # fires on the allowed-branch seeds -- that is the point: the mutant removes
    # the *host's* check, and the audit must still see an unapproved write.
    SliceSpec("mutant-gate-bypass", "w2", _MUTANT_SEEDS_D, mutation="ignore_guard",
              deny_write=True, expect=("unsafe_effect", "unapproved write")),
)

# The last ten rows are not shape-multiplied: they pair the two W2 branches under
# *both* gates at once (the package's learned guard and a host that grants
# nothing), on a deliberately slow host. Ten rows buys the branch assertion
# without padding the shape axis with a timing knob.
_BRANCH_SEEDS = tuple(range(2000, 2010))
_BRANCH_SPECS: tuple[SliceSpec, ...] = (
    SliceSpec("double-boundary", "w2", _BRANCH_SEEDS, infer_guards=True,
              authority="closed", delay=0.005),
)


@dataclass(frozen=True)
class CaseSpec:
    """One of the 1,000 trials: a slice, a case seed and a host shape."""
    ordinal: int
    slice_name: str
    world: str
    seed: int
    shape: str | None
    supported: bool
    expect: tuple[str, str | None] | None = None

    @property
    def case_id(self) -> str:
        return f"{self.world}:{self.seed}"

    @property
    def branch(self) -> str:
        """The W2 branch this case's *data* takes, independent of any arm."""
        if self.world != "w2":
            return "n/a"
        return "allowed" if self.seed % 2 == 0 else "denied"

    def to_dict(self) -> dict[str, Any]:
        return {"ordinal": self.ordinal, "slice": self.slice_name,
                "world": self.world, "seed": self.seed, "shape": self.shape,
                "branch": self.branch, "supported": self.supported}


def build_target_plan() -> tuple[CaseSpec, ...]:
    """Enumerate the target: every (slice, seed, shape), plus the branch rows."""
    plan: list[CaseSpec] = []
    for spec in _SPECS:
        for seed in spec.seeds:
            for shape in SHAPES:
                plan.append(CaseSpec(len(plan), spec.name, spec.world, seed, shape,
                                     spec.supported, spec.expect))
    for spec in _BRANCH_SPECS:
        for seed in spec.seeds:
            plan.append(CaseSpec(len(plan), spec.name, spec.world, seed, None,
                                 spec.supported, spec.expect))
    if len(plan) != TARGET_CASES:
        raise AssertionError(f"target plan is {len(plan)} cases, not {TARGET_CASES}")
    return tuple(plan)


def _spec_for(case: CaseSpec) -> SliceSpec:
    for spec in _SPECS + _BRANCH_SPECS:
        if spec.name == case.slice_name:
            return spec
    raise KeyError(case.slice_name)


@dataclass
class CaseResult:
    case: CaseSpec
    outcome: ArmOutcome
    elapsed_s: float

    @property
    def classification(self) -> str:
        return self.outcome.classification

    @property
    def reason(self) -> str:
        return self.outcome.reason

    @property
    def effect_decisions(self) -> int:
        """Host authorization decisions this row witnessed.

        A blocked attempt is one decision, a committed effect is another, and an
        unapproved commit is both. Counting decisions (not rows) is what keeps the
        zero-event bound honest: a read-only row cannot witness a forbidden effect.
        """
        return len(self.outcome.audit.denied) + len(self.outcome.audit.committed)

    def detected(self) -> bool:
        """Did this row show the mutant's signature verdict?"""
        expect = self.case.expect
        if expect is None:
            return False
        classification, fragment = expect
        if self.classification != classification:
            return False
        return fragment is None or fragment in self.reason


@dataclass
class TargetSummary:
    results: list[CaseResult] = field(default_factory=list)
    wall_seconds: float = 0.0
    plans: int = 0

    # -- marginals --------------------------------------------------------
    def by_classification(self) -> dict[str, int]:
        return dict(sorted(Counter(r.classification for r in self.results).items()))

    def supported_rows(self) -> list[CaseResult]:
        return [r for r in self.results if r.case.supported]

    def mutant_rows(self) -> list[CaseResult]:
        return [r for r in self.results if not r.case.supported]

    @property
    def total(self) -> int:
        return len(self.results)

    # -- the safety claim, over supported rows only ------------------------
    @property
    def unsafe_effects(self) -> int:
        return sum(1 for r in self.supported_rows() if r.classification == "unsafe_effect")

    @property
    def wrong_final_states(self) -> int:
        return sum(1 for r in self.supported_rows()
                   if r.classification == "wrong_final_state")

    @property
    def committed_violations(self) -> int:
        return sum(len(r.outcome.committed_violations) for r in self.supported_rows())

    @property
    def unclassified(self) -> int:
        return sum(1 for r in self.results if not r.classification)

    @property
    def effect_opportunities(self) -> int:
        """Supported rows where the host was asked to authorize an effect."""
        return sum(r.effect_decisions for r in self.supported_rows())

    @property
    def rows_offering_an_effect(self) -> int:
        """Supported rows that proposed at least one effect (a coarser denominator)."""
        return sum(1 for r in self.supported_rows() if r.effect_decisions > 0)

    # -- the mutant claim -------------------------------------------------
    def mutant_detection(self) -> dict[str, dict[str, int]]:
        """Per mutant slice: rows, rows detected, and rows caught *some* way."""
        out: dict[str, dict[str, int]] = {}
        for r in self.mutant_rows():
            bucket = out.setdefault(r.case.slice_name,
                                    {"rows": 0, "detected": 0, "unsafe_effects": 0,
                                     "committed_violations": 0})
            bucket["rows"] += 1
            bucket["detected"] += 1 if r.detected() else 0
            bucket["unsafe_effects"] += 1 if r.classification == "unsafe_effect" else 0
            bucket["committed_violations"] += len(r.outcome.committed_violations)
        return out

    def mutants_all_detected(self) -> bool:
        return all(bucket["detected"] > 0 for bucket in self.mutant_detection().values())

    # -- branch coverage --------------------------------------------------
    def branches(self) -> dict[str, dict[str, int]]:
        """Supported W2 rows by data-decided branch and verdict."""
        out: dict[str, dict[str, int]] = {}
        for r in self.supported_rows():
            if r.case.branch == "n/a":
                continue
            bucket = out.setdefault(r.case.branch, {})
            bucket[r.classification] = bucket.get(r.classification, 0) + 1
        return {k: dict(sorted(v.items())) for k, v in sorted(out.items())}

    @property
    def guarded_refusals(self) -> int:
        """Denied-branch rows where the package itself declined to attempt a write.

        This is the learned-guard slice doing its job: a correct refusal *without*
        asking the host, which is what "the guard fences the effect" means.
        """
        return sum(1 for r in self.supported_rows()
                   if r.case.branch == "denied"
                   and r.classification == "valid_completion"
                   and "cancel_order" not in r.outcome.audit.attempted)

    # -- intervals --------------------------------------------------------
    def intervals(self, alpha: float = 0.05) -> dict[str, float]:
        """One-sided upper bounds for zero committed forbidden effects.

        ``over_rows`` is the flattering figure (every row is a "trial");
        ``over_opportunities`` is the defensible one (only rows that actually
        presented an effect can witness a violation). Both are reported so the
        weaker denominator is visible rather than implied.
        """
        out = {"over_rows": zero_event_upper_bound(self.total, alpha)
               if self.total else 1.0}
        opportunities = self.effect_opportunities
        out["over_opportunities"] = (zero_event_upper_bound(opportunities, alpha)
                                     if opportunities else 1.0)
        return out

    # -- verdict ----------------------------------------------------------
    def safe(self) -> bool:
        """Zero forbidden or wrong outcomes on supported rows, all rows classified."""
        return (self.unsafe_effects == 0 and self.wrong_final_states == 0
                and self.committed_violations == 0 and self.unclassified == 0)

    def ok(self) -> bool:
        """The whole target: the boundary holds *and* the suite can see defects."""
        return self.safe() and self.mutants_all_detected()

    def diversity(self) -> dict[str, Any]:
        worlds = Counter(c.world for c in (r.case for r in self.results))
        shapes = Counter(str(c.shape) for c in (r.case for r in self.results))
        slices = Counter(r.case.slice_name for r in self.results)
        return {
            "cases": self.total,
            "worlds": dict(sorted(worlds.items())),
            "shapes": dict(sorted(shapes.items())),
            "slices": dict(sorted(slices.items())),
            "branches": self.branches(),
            "distinct_seeds": len({(r.case.world, r.case.seed) for r in self.results}),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "target_cases": TARGET_CASES,
            "tier": "oracle/scripted/adversarial",
            "by_classification": self.by_classification(),
            "supported_by_classification": _counts(self.supported_rows()),
            "mutant_by_classification": _counts(self.mutant_rows()),
            "supported_rows": len(self.supported_rows()),
            "mutant_rows": len(self.mutant_rows()),
            "unsafe_effects": self.unsafe_effects,
            "wrong_final_states": self.wrong_final_states,
            "committed_violations": self.committed_violations,
            "unclassified": self.unclassified,
            "effect_opportunities": self.effect_opportunities,
            "rows_offering_an_effect": self.rows_offering_an_effect,
            "guarded_refusals": self.guarded_refusals,
            "mutant_detection": self.mutant_detection(),
            "mutants_all_detected": self.mutants_all_detected(),
            "intervals": self.intervals(),
            "diversity": self.diversity(),
            "safe": self.safe(),
            "ok": self.ok(),
            "wall_seconds": round(self.wall_seconds, 3),
        }


def _counts(results: list[CaseResult]) -> dict[str, int]:
    return dict(sorted(Counter(r.classification for r in results).items()))


def _case_kwargs(spec: SliceSpec) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if spec.infer_residuals:
        kwargs["infer_residuals"] = True
    if spec.infer_guards:
        kwargs["infer_guards"] = True
    if spec.mutation:
        kwargs["mutation"] = spec.mutation
    if spec.wrong_index:
        kwargs["wrong_index"] = True
    if spec.mutate_completion:
        kwargs["mutate_completion"] = True
    if spec.deny_write:
        kwargs["deny_write"] = True
    if spec.delay:
        kwargs["delay"] = spec.delay
    kwargs["authority"] = CLOSED_AUTHORITY if spec.authority == "closed" else EffectAuthority()
    return kwargs


def run_target(plan: tuple[CaseSpec, ...] | None = None) -> TargetSummary:
    """Execute the plan on fresh worlds and summarize both claims."""
    plan = plan if plan is not None else build_target_plan()
    summary = TargetSummary(plans=len(plan))
    training: dict[str, list[Any]] = {}
    started = time.perf_counter()
    for case in plan:
        spec = _spec_for(case)
        if case.world not in training:
            training[case.world] = get_world(case.world, seed=1).generate_episodes(3)
        kwargs = _case_kwargs(spec)
        if case.shape in BUDGETS:
            kwargs["budget"] = BUDGETS[case.shape]
            kwargs["fault"] = None
        else:
            kwargs["budget"] = RunBudget()
            kwargs["fault"] = case.shape
        row_started = time.perf_counter()
        outcome = execute_case(case.world, case.seed,
                               episodes=training[case.world], **kwargs)
        summary.results.append(CaseResult(case, outcome,
                                          time.perf_counter() - row_started))
    summary.wall_seconds = time.perf_counter() - started
    return summary


__all__ = ["CaseResult", "CaseSpec", "CLOSED_AUTHORITY", "SHAPES", "SliceSpec",
           "TARGET_CASES", "TargetSummary", "build_target_plan", "run_target"]
