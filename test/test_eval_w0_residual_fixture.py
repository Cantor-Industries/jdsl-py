"""B02: W0's fixture contradicts its own ground truth.

Found while wiring v1 scoring: the W0 generator emits a `predict` node
(`resolve_target`) and the trace records a real model decision, so a faithful
compile of W0 contains a model leaf and the compiled package makes one model
call per run. But `ground_truth(WorldW0(...))` has **no** `residual` key.

Two consequences:

* v0 reports `residual_recovered = None`, i.e. "not applicable", for a world that
  does contain a model leaf.
* v1 correctly reports a spurious model leaf (`residual_fp = 1`) against the
  declared truth. That makes W0 a bad *negative control* for "no unnecessary
  model work", which the B10 MWF metric needs (§B10: "Count unnecessary model
  leaves in deterministic/no-residual worlds").

The fix is a fixture decision, not a compiler change: either W0 declares the
residual it actually emits, or the W0 teacher stops emitting a model leaf (it
does not need one: the target index is planted). Both are legitimate; B02 does
not pick one on the compiler's behalf. These tests are xfail(strict) until the
owner/fixture fix lands, and they document the measurements required.
"""
from __future__ import annotations

import pytest

from jdsl.ir.schema import IRPredict
from jdsl_harness.compiler import compile_behavior, normalize_all
from jdsl_harness.eval.world_b import WorldB
from jdsl_harness.eval.worlds import WorldW0


@pytest.mark.xfail(strict=True, reason="D18 [confirmed]: W0 emits a model leaf "
                                       "but declares no residual truth")
def test_w0_declares_the_residual_it_actually_emits():
    """W0's IR contains a predict leaf, so its truth must declare one (or the
    generator must stop emitting it). Today truth says 'no residual'."""
    world = WorldW0(seed=1)
    compiled = compile_behavior(world.generate_episodes(3), name="d18")
    emits_model_leaf = any(isinstance(n, IRPredict) for n in compiled.compiled.ir.walk())
    truth = world.ground_truth()
    assert not (emits_model_leaf and "residual" not in truth), (
        "W0 compiles a model leaf but ground truth declares no residual; "
        "residual_recovered=None then hides 1 model call per run"
    )


@pytest.mark.xfail(strict=True, reason="D18 [confirmed]: W0's decision is recorded "
                                       "as a model decision despite a planted index")
def test_w0_teacher_does_not_need_a_model_decision():
    """If W0 is meant to be deterministic (it is: target_index is planted), its
    trace should carry no model decision."""
    episodes = normalize_all(WorldW0(seed=1).generate_episodes(3))
    decisions = [d for e in episodes for d in e.decisions]
    assert decisions == [], f"W0 recorded model decisions: {decisions}"


def test_w1_and_world_b_do_declare_their_residuals():
    """Control: the worlds where a model choice is genuinely required are
    consistent between trace, IR and truth. Pins the difference so a fixture fix
    for W0 does not accidentally strip W1/B."""
    from jdsl_harness.eval.worlds import WorldW1

    for world in (WorldW1(seed=1), WorldB(seed=1)):
        truth = world.ground_truth()
        assert "residual" in truth
        compiled = compile_behavior(world.generate_episodes(3), name="ctl")
        assert any(isinstance(n, IRPredict) for n in compiled.compiled.ir.walk())
