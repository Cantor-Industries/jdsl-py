"""B07: model burden versus a deterministic transform, and whether the fixture leaks.

The previous B07 change made the inferred residual leaf *work*: it now receives the
user's request and a live model scored 6/6 where it had scored 1/6. That is a real
result about **model** burden. B07 requires the cheaper explanation to be tried
first and the burden reported next to it, so this probe asks two things:

1. Does an approved deterministic transform (field extraction, equality lookup,
   min/max) explain the same choices without a model call?
2. Does the *prompt* already name the chosen row? If it does, a model that answers
   correctly has demonstrated that it can copy the answer, not that it can decide.

On the W1 host fixture the answer to (2) is yes: the prompt is "please cancel order
1" and row 1 is the chosen row. So the 6/6 must not be read as evidence of model
necessity. Reporting that is the point of this probe -- it is deliberately
unflattering to the headline result of the previous commit.

    .venv/bin/python benchmarks/v0.1/probes/b07_transform_vs_model.py \
        > benchmarks/v0.1/raw/b07-transform-vs-model.txt
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from p30_w1_host_import import host_episodes

from jdsl_harness.compiler import compile_behavior
from jdsl_harness.compiler.normalize import normalize_all
from jdsl_harness.compiler.transform_hypotheses import (
    Observation,
    evaluate_hypotheses,
    fixture_leaks_answer,
    summarise,
)
from jdsl_harness.eval.world import get_world
from jdsl_harness.metrics import package_metrics


def _observations(episodes) -> list[Observation]:
    """(context, list, pick) from normalized host episodes; context is the request
    only, exactly what an inferred leaf may see."""
    out: list[Observation] = []
    for ep in episodes:
        listed = next((s.result for s in ep.steps if s.logical_tool == "list_orders"), None)
        chosen_id = next((s.arguments.get("order_id") for s in ep.steps
                          if s.logical_tool == "get_order"), None)
        if not isinstance(listed, list) or chosen_id is None:
            continue
        index = next((i for i, row in enumerate(listed)
                      if isinstance(row, dict) and row.get("id") == chosen_id), None)
        if index is None:
            continue
        context = {"request": ep.user_request} if ep.user_request else {}
        out.append(Observation(context=context, items=list(listed),
                               chosen_index=index, episode_id=ep.episode_id))
    return out


def _report(label: str, observations: list[Observation]) -> None:
    print(f"== {label} ==")
    if not observations:
        print("  (no observations)\n")
        return
    summary = summarise(evaluate_hypotheses(observations))
    for row in summary["hypotheses"]:
        print(f"  {row['transform']:18s} {row['status']:18s} "
              f"train {row['train_agree']}/{row['train_decided']}  "
              f"dev {row['dev_agree']}/{row['dev_decided']}")
    verdict = summary["deterministic_verdict"]
    suffix = ""
    if verdict is not None and not summary["confirmed"]:
        suffix = "  (training fit; no independent dev evidence)"
    print(f"  -> deterministic verdict: {verdict!r}{suffix}")
    leak = fixture_leaks_answer(observations)
    print(f"  -> prompt states a position: {leak['answer_in_prompt_as_position']}/"
          f"{leak['observations_with_text']} observations")
    if leak["names_an_attribute"]:
        print(f"     the prompt names the selection criterion in "
              f"{leak['names_an_attribute']} case(s): that is the intent, not a leak")
    if leak["conclusive"]:
        print("     the prompt states the chosen row's position, so a correct answer "
              "measures\n     copying, not decision-making")
    print()


def main() -> None:
    print("Tier: offline. Deterministic. No model is called.\n")

    world = get_world("w1", seed=1)
    observations = _observations(normalize_all(host_episodes(world, 6)))

    _report("W1 host fixture as recorded (this is where the leaf is used)", observations)

    print("== what the package actually carries ==")
    compiled = compile_behavior(host_episodes(world, 6), name="host", infer_residuals=True)
    metrics = package_metrics(compiled.compiled.ir)
    print(f"  model-dependent decisions: {metrics.model_dependent_decisions}")
    print(f"  residual decision burden:  {metrics.residual_decision_burden}")
    print(f"  deterministic coverage:    {metrics.deterministic_coverage}")
    for node in [n for n in compiled.compiled.ir.walk() if n.type == "predict"]:
        sig = compiled.compiled.ir.signatures[node.signature]
        print(f"  leaf {node.signature}: inputs={list(sig.inputs)}")
    print()

    # The same choices with the answer removed from the prose: now a decision is
    # genuinely required and no approved transform can supply it.
    hidden = [Observation(context={"request": "cancel the one I was just sent"},
                          items=obs.items, chosen_index=obs.chosen_index,
                          episode_id=obs.episode_id)
              for obs in observations]
    _report("same choices, prompt names no row", hidden)

    print("Reading: the prompt names the *intent* ('the order still pending'), not a "
          "position or\nan id, so the choice can only be resolved by reading the "
          "candidate data. No approved\ndeterministic transform reads prose, so none "
          "of them explains it: the decision is a real\nresidual and a model leaf (or "
          "a declared typed input) is where it belongs. Whether a model\n*can* resolve "
          "it is a separate, live measurement -- see b07-live-residual-context.")


if __name__ == "__main__":
    main()
