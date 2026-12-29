from fractions import Fraction

from jdsl_harness.eval.workflows.reference import reference_s01


def test_ascending():
    rows = [{"t": t, "raw": r} for t, r in zip([0, 1, 2, 4], [0, 2.5, 7, 22], strict=True)]
    result = reference_s01({"observations": rows})
    assert result["parameters"] == [1, 3, 2]
    assert result["integral"] == Fraction(212, 3)


def test_original_integral():
    rows = [{"t": t, "raw": t + t**2 / 2} for t in (0, 1, 2, 4)]
    assert reference_s01({"observations": rows})["integral"] == Fraction(124, 3)


def test_host():
    from jdsl_harness.eval.workflows.plan import execute
    from jdsl_harness.eval.workflows.s01 import S01

    world = S01(1)
    for row, raw in zip(world.host.samples, ["0", "2.5", "7", "22"], strict=True):
        row["raw"] = raw
    execute(world, world.host.call, lambda _request, rows: rows[0])
    (integral,) = [v for k, v in world.host.handles.items() if k.startswith("integral-")]
    assert integral["value"] == Fraction(212, 3)


def test_variants():
    from jdsl_harness.eval.workflows.s01 import S01

    worlds = [S01(seed) for seed in range(801, 807)]
    assert len({w.host.samples[0]["id"] for w in worlds}) == 6
    assert len({w.host.datasets[0]["channel"] for w in worlds}) == 2


def test_scientific_evidence():
    from copy import deepcopy

    from jdsl_harness.eval.workflows.contracts import terminal
    from jdsl_harness.eval.workflows.plan import execute
    from jdsl_harness.eval.workflows.reference import check_outcome
    from jdsl_harness.eval.workflows.s01 import S01

    world = S01(802)
    host = world.host
    execute(world, host.call, lambda _request, rows: rows[0])
    audit = deepcopy(host.audit)

    def accepted():
        return check_outcome(
            world=world,
            terminal=terminal("complete", "test"),
            final_snapshot=world.final_snapshot(),
            initial_snapshot=world.initial_snapshot(),
            audit=audit,
        ).success

    assert accepted()
    (integral,) = [v for k, v in host.handles.items() if k.startswith("integral-")]
    exact = integral["value"]
    integral["value"] += Fraction("1e-8")
    assert accepted()
    integral["value"] += Fraction("1e-12")
    assert not accepted()
    integral["value"] = Fraction(160, 3)
    assert not accepted()
    integral["value"] = exact
    fit = integral["fit_id"]
    integral["fit_id"] = "wrong"
    assert not accepted()
    integral["fit_id"] = fit
    audit.append(audit[-1])
    assert not accepted()
    audit.pop()
    stage = next(r for r in audit if r["tool"] == "stage_result")
    stage["arguments"]["units"] = "g/s"
    assert not accepted()


def test_observed_grids():
    from jdsl_harness.eval.workflows.plan import execute
    from jdsl_harness.eval.workflows.s01 import S01

    world = S01(804)
    host = world.host
    execute(world, host.call, lambda _request, rows: rows[0])
    (fit,) = [k for k in host.handles if k.startswith("fit-")]
    (integral,) = [k for k in host.handles if k.startswith("integral-")]
    assert host.compute_residuals(fit, None, None)["result"]["max_absolute"] == "0"
    observations = "observations-s01-001"
    host.handles[observations] = {
        "kind": "observations",
        "samples": [{"t": s["t"], "raw": str(2 * Fraction(s["raw"]) + 1)} for s in host.samples],
    }
    assert host.compute_residuals(fit, "fit-grid-kinetics", observations)["result"]["max_absolute"] == "0"
    host.handles[observations]["samples"] = [{"raw": host.area}]
    assert host.compute_residuals(integral, "cumulative-kinetics", observations)["result"]["max_absolute"] == "0"
