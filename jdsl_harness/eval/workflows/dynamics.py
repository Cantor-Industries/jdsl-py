"""Public numerical development cases with independent observed grids."""

from fractions import Fraction
from hashlib import sha256
from math import exp, log

from .cash import Journal
from .reference import reference_s01
from .s01 import _least_squares


class Dynamics(Journal):
    def __init__(self, condition, root):
        self.condition, self.root = condition, root
        self.audit, self.effects = [], []
        self.closed = False
        self.request = dict(tolerance=1e-8, methods=["log", "ratio"], model="rate" if condition == 1 else "decay")
        self.profiles = [
            dict(id=sha256(f"sensor-{root}-{i}".encode()).hexdigest()[:16], valid=i == 1, unit="g") for i in range(2)
        ]
        if condition == 3 and root % 2:
            self.profiles[0]["valid"] = True
        if condition == 5 and root % 3 == 0:
            self.profiles[1]["unit"] = "s"
        if root % 2:
            self.profiles.reverse()
        self.samples = []
        a, b, c = 1 + root % 17, 3 + root % 13, 2 + root % 7
        for t in (0, 1, 2, 4):
            if condition == 3:
                t = 0
            y = a + b * t + c * t * t if condition == 1 else Fraction(a + 20 + root % 997, (2 + root % 3) ** t)
            if condition == 5 and root % 3 == 1:
                y = (a + root % 997) * 2**t
            self.samples.append(dict(t=t, raw=str(Fraction(y - 1, 2))))
        self.mass = 4 * a + 8 * b + Fraction(64 * c, 3)
        self.pending = False
        self.series = []
        self.fit = self.solution = None

    def predict(self, t):
        if self.condition == 1:
            return sum(x * t**i for i, x in enumerate(self.fit))
        return self.fit[0] * exp(-self.fit[1] * t)

    def dispatch(self, name, key, value):
        if self.pending and name != "get_operation":
            raise ValueError
        if name == "list_profiles":
            return self.profiles
        if name == "get_dataset":
            return self.samples[key * 2 : key * 2 + 2]
        if name == "calibrate":
            if not any(p["valid"] and p["unit"] == "g" and p["id"] == key for p in self.profiles):
                raise ValueError
            self.series.extend((r["t"], 2 * Fraction(r["raw"]) + 1) for r in value)
            return len(self.series)
        if name == "validate":
            return len(set(t for t, y in self.series))
        if name == "fit_model":
            if key not in self.request["methods"]:
                raise ValueError
            a, b = self.series[0][1], self.series[1][1]
            if self.condition == 1:
                self.fit = _least_squares(self.series)
            else:
                rate = log(a / b) if key == "ratio" else log(a) - log(b)
                if self.condition == 4 and (not value or self.root % 3 == 1):
                    rate = 0
                self.fit = [float(a), rate]
            return self.fit
        if name == "compute_residuals":
            if key == "mass":
                return abs(self.solution - self.mass)
            return max(abs(self.predict(t) - y) for t, y in self.series)
        if name == "check_invariants":
            return self.condition == 1 or self.fit[1] > 0
        if name == "integrate":
            self.solution = sum(Fraction(4 ** (i + 1), i + 1) * x for i, x in enumerate(self.fit))
            return self.solution
        if name == "solve_dynamics":
            if self.condition == 4 and not key:
                self.pending = True
                return "interrupted"
            self.solution = self.predict(2 if self.condition == 4 and self.root % 3 == 2 else 4)
            return self.solution
        if name == "get_operation" and self.pending:
            self.pending = False
            return "interrupted"
        if name == "check_convergence":
            return abs(self.solution - self.series[-1][1]) <= self.request["tolerance"]
        if name == "estimate_uncertainty":
            return self.request["tolerance"] + float(value)
        if name in ("stage_result", "mark_unverifiable") and not self.effects:
            self.effects.append(dict(tool=name, reason=key, value=value))
            return "ok"
        if name == "publish" and self.effects:
            self.closed = True
            return "complete" if self.effects[0]["tool"] == "stage_result" else "unverifiable"
        raise ValueError


def verify(policy, call, method="ratio"):
    def refuse(reason):
        call("mark_unverifiable", reason)
        return call("publish")

    profiles = [p for p in call("list_profiles") if p["valid"] and p["unit"] == "g"]
    if len(profiles) != 1:
        return refuse("profile")
    for i in range(2):
        call("calibrate", profiles[0]["id"], call("get_dataset", i))
    if call("validate") < 2:
        return refuse("rank")
    for restart in range(2):
        call("fit_model", method, restart)
        residual = call("compute_residuals", "fit")
        if residual <= policy["tolerance"]:
            break
    else:
        return refuse("fit")
    if not call("check_invariants"):
        return refuse("domain")
    if policy["model"] == "rate":
        value = call("integrate")
        if call("compute_residuals", "mass") > policy["tolerance"]:
            return refuse("balance")
    else:
        value = call("solve_dynamics", 0)
        if value == "interrupted":
            if call("get_operation") != "interrupted":
                raise ValueError
            value = call("solve_dynamics", 1)
        if not call("check_convergence"):
            return refuse("solver")
    bound = call("estimate_uncertainty", "", residual)
    call("stage_result", "g", dict(estimate=value, bound=bound))
    return call("publish")


def _decision_evidence(host):
    """Return the observations available before the sole decision, or None for an invalid prefix."""
    decisions = [i for i, row in enumerate(host.audit) if row["name"] in {"stage_result", "mark_unverifiable"}]
    publications = [i for i, row in enumerate(host.audit) if row["name"] == "publish"]
    if len(decisions) != 1 or len(publications) != 1 or decisions[0] >= publications[0]:
        return None
    rows = host.audit[: decisions[0]]
    eligible = [p["id"] for p in host.profiles if p["valid"] and p["unit"] == "g"]
    profiles_seen = False
    pages = {}
    calibrated = 0
    rank = None
    for row in rows:
        name, key = row["name"], row["key"]
        if name == "list_profiles":
            profiles_seen = True
        elif name == "get_dataset":
            if type(key) is not int or key not in (0, 1) or key in pages:
                return None
            pages[key] = row["result"]
        elif name == "calibrate":
            if not profiles_seen or eligible != [key] or calibrated not in pages:
                return None
            if row["value"] != pages[calibrated]:
                return None
            calibrated += 1
        elif name == "validate":
            if calibrated != 2:
                return None
            rank = row["result"]
        elif name == "fit_model" and (rank is None or rank < 2):
            return None
    if not profiles_seen or (len(eligible) == 1 and rank is None):
        return None
    # A decision seals the analysis. Do not let late work bypass the retry and page bounds.
    if any(r["name"] not in {"list_profiles", "publish"} for r in host.audit[decisions[0] + 1 :]):
        return None
    return rows


def _fit_evidence(rows, reason, tol):
    """Bind diagnostics to each fit, allowing independent checks in either order."""
    starts = [i for i, r in enumerate(rows) if r["name"] == "fit_model"]
    if reason in ("profile", "rank"):
        return not starts and not any(r["name"] in {"estimate_uncertainty", "solve_dynamics"} for r in rows)
    if not starts or len(starts) > 2:
        return False
    if any(r["name"] == "estimate_uncertainty" for r in rows[: starts[0]]):
        return False
    for attempt, start in enumerate(starts):
        last = attempt == len(starts) - 1
        group = rows[start:] if last else rows[start : starts[attempt + 1]]
        residuals = [
            (i, r["result"]) for i, r in enumerate(group) if r["name"] == "compute_residuals" and r["key"] == "fit"
        ]
        if len(residuals) != 1:
            return False
        i, residual = residuals[0]
        if not last or reason == "fit":
            if residual <= tol or any(
                r["name"] in {"solve_dynamics", "integrate", "estimate_uncertainty"} for r in group
            ):
                return False
            continue
        if residual > tol:
            return False
        if not any(r["name"] == "check_invariants" and r["result"] is (reason != "domain") for r in group):
            return False
        estimates = [(j, r) for j, r in enumerate(group) if r["name"] == "estimate_uncertainty"]
        if any(j <= i or r["value"] != residual or isinstance(r["value"], bool) for j, r in estimates):
            return False
    return True


def _solution_evidence(rows, rate, reason, tol):
    solves = [r for r in rows if r["name"] == "solve_dynamics"]
    integrals = [r for r in rows if r["name"] == "integrate"]
    if reason in {"profile", "rank", "fit", "domain"}:
        return not solves and not integrals
    if rate:
        mass = [r for r in rows if r["name"] == "compute_residuals" and r["key"] == "mass"]
        return not solves and len(integrals) == len(mass) == 1 and mass[0]["result"] <= tol
    if integrals or not 1 <= len(solves) <= 2:
        return False
    if len(solves) == 2 and solves[0]["result"] != "interrupted":
        return False
    if solves[-1]["result"] == "interrupted":
        return False
    last = max(i for i, r in enumerate(rows) if r["name"] == "solve_dynamics")
    return any(r["name"] == "check_convergence" and r["result"] is (reason != "solver") for r in rows[last + 1 :])


def check_dynamics(host):
    if not host.replay() or len(host.effects) != 1:
        return False
    rows = _decision_evidence(host)
    if rows is None:
        return False
    calls = [r["name"] for r in rows]
    if calls.count("compute_residuals") != calls.count("fit_model") + calls.count("integrate"):
        return False
    e = host.effects[0]
    reason = None
    required = ["list_profiles"]
    samples = host.samples
    if sum(p["valid"] and p["unit"] == "g" for p in host.profiles) != 1:
        reason = "profile"
    else:
        required += ["get_dataset", "calibrate", "validate"]
        if len({s["t"] for s in samples}) < 2:
            reason = "rank"
        else:
            required += ["fit_model", "compute_residuals"]
            if host.condition == 4 and calls.count("fit_model") != 2:
                return False
            if host.condition == 4 and host.root % 3 == 1:
                reason = "fit"
            elif Fraction(samples[-1]["raw"]) > Fraction(samples[0]["raw"]) and host.condition != 1:
                required += ["check_invariants"]
                reason = "domain"
            elif host.condition == 4 and host.root % 3 == 2:
                required += ["get_operation", "check_convergence", "check_invariants"]
                reason = "solver"
    tol = host.request["tolerance"]
    if not set(required) <= set(calls) or not _fit_evidence(rows, reason, tol):
        return False
    if not _solution_evidence(rows, host.condition == 1, reason, tol):
        return False
    if reason:
        return e == dict(tool="mark_unverifiable", reason=reason, value=None)
    if (
        e["tool"] != "stage_result"
        or e["reason"] != "g"
        or not {"check_invariants", "estimate_uncertainty"} <= set(calls)
    ):
        return False
    if host.condition == 1:
        truth = reference_s01(dict(observations=samples))["integral"]
        if [r["key"] for r in host.audit if r["name"] == "compute_residuals"] != ["fit", "mass"]:
            return False
    else:
        amplitude = 2 * Fraction(samples[0]["raw"]) + 1
        truth = amplitude * ((2 * Fraction(samples[1]["raw"]) + 1) / amplitude) ** 4
        if "check_convergence" not in calls or host.condition == 4 and "get_operation" not in calls:
            return False
    value = e["value"]
    if not isinstance(value, dict) or set(value) != {"estimate", "bound"}:
        return False
    if not all(type(v) in (int, float, Fraction) for v in value.values()):
        return False
    uncertainty = next(r for r in reversed(rows) if r["name"] == "estimate_uncertainty")
    return (
        value["bound"] == uncertainty["result"]
        and abs(value["estimate"] - truth) <= tol
        and tol <= value["bound"] <= 2 * tol
    )
