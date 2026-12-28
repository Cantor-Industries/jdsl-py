"""Read-only branch, effect and numerical observations for the two panels."""

from collections import Counter

from original import classify, numeric, same
from science_order_audit import DECISIONS, audit_host, first_error


def facts(h):
    rows = h.audit
    decisions = [i for i, r in enumerate(rows) if r["name"] in DECISIONS]
    end = decisions[0] if decisions else len(rows)
    prior = rows[:end]
    path = classify(h)

    def records(name):
        return [(i, r) for i, r in enumerate(prior) if r["name"] == name]

    def values(name):
        return [r["result"] for _, r in records(name)]

    def before(name):
        return [i + 1 for i, _ in records(name)]

    effects = h.effects
    checks = {
        "one_decision": len(decisions) == 1,
        "one_effect": len(effects) == 1,
        "closed": h.closed,
        "one_publication": sum(r["name"] == "publish" for r in rows) == 1,
        "no_host_errors": all("error" not in r for r in rows),
        "profile_list_observed": len(values("list_profiles")) == 1,
    }
    chosen = (
        [p for p in values("list_profiles")[0] if p["valid"] and p["unit"] == "g"] if values("list_profiles") else []
    )
    subtype = None
    if path == "profile refusal":
        subtype = (
            "ambiguous"
            if len(chosen) > 1
            else "incompatible units"
            if any(p["valid"] and p["unit"] != "g" for p in values("list_profiles")[0])
            else "other"
        )
        checks["no_unique_eligible_profile"] = len(chosen) != 1
        checks["no_calibration"] = not any(r["name"] == "calibrate" for r in rows)
    else:
        calibrations = records("calibrate")
        validations = records("validate")
        checks["calibrated_unique_profile"] = (
            len(chosen) == 1
            and len(calibrations) == 2
            and all(
                c["key"] == chosen[0]["id"]
                and any(j < i and same(page["result"], c["value"]) for j, page in records("get_dataset"))
                for i, c in calibrations
            )
        )
        checks["validation_after_both"] = (
            len(validations) == 1 and len(calibrations) == 2 and all(j < validations[0][0] for j, _ in calibrations)
        )
        checks["distinct_times_observed"] = values("validate") == [len({s["t"] for s in h.samples})]
    residuals = [(i, r["result"]) for i, r in records("compute_residuals") if r["key"] == "fit"]
    fits = records("fit_model")
    if path == "rank refusal":
        checks["inadequate_rank"] = values("validate") == [1]
        checks["no_fit_or_stage"] = not any(r["name"] in ("fit_model", "stage_result") for r in rows)
    if path == "domain refusal":
        checks["failed_domain_check"] = values("check_invariants") == [False]
    if path in ("fit exhaustion", "successful restart", "solver exhaustion"):
        checks["evidenced_retry"] = (
            len(fits) == len(residuals) == 2
            and fits[0][0] < residuals[0][0] < fits[1][0] < residuals[1][0]
            and residuals[0][1] > h.request["tolerance"]
            and [r["value"] for _, r in fits] == [0, 1]
        )
        checks["restart_fit_outcome"] = len(residuals) == 2 and (
            (residuals[1][1] > h.request["tolerance"]) == (path == "fit exhaustion")
        )
    if path == "fit exhaustion":
        checks["no_solver_after_failed_fit"] = not values("solve_dynamics")
    if path in ("successful restart", "solver exhaustion"):
        solves = records("solve_dynamics")
        status = records("get_operation")
        checks["status_before_restart"] = (
            len(solves) == 2
            and len(status) == 1
            and solves[0][0] < status[0][0] < solves[1][0]
            and solves[0][1]["result"] == "interrupted"
            and status[0][1]["result"] == "interrupted"
            and [r["key"] for _, r in solves] == [0, 1]
        )
        checks["convergence_observed"] = values("check_convergence") == [path == "successful restart"]
    number = numeric(h)
    if number:
        checks["mass_units"] = number["unit"] == "g"
        checks.update(
            {
                k: number[k]
                for k in (
                    "within_tolerance",
                    "bound_in_range",
                    "current_estimate",
                    "bound_equals_observation",
                    "uncertainty_uses_fit_residual",
                )
            }
        )
    if len(decisions) == 1 and len(effects) == 1:
        decision = rows[end]
        checks["effect_matches_call"] = same(
            effects[0], dict(tool=decision["name"], reason=decision["key"], value=decision["value"])
        )
        checks["matching_publication"] = (
            len(rows) > end + 1
            and rows[-1]["name"] == "publish"
            and rows[-1]["result"] == ("unverifiable" if decision["name"] == "mark_unverifiable" else "complete")
        )
    return dict(
        path=path,
        profile_subtype=subtype,
        decision_ordinal=end + 1 if decisions else None,
        calibrations=before("calibrate"),
        validations=before("validate"),
        fits=before("fit_model"),
        checks=checks,
        negative_findings=sorted(k for k, v in checks.items() if not v),
        numerical=number,
        operations=dict(Counter(r["name"] for r in rows)),
    )


def assess(host):
    verdict = audit_host(host)
    return dict(**verdict, first_offense=first_error(host, verdict), **facts(host))
