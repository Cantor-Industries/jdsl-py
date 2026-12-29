"""Training-only input-order diagnostic. All observed arithmetic and outcomes are fixed."""

import argparse
import itertools
import json
from pathlib import Path

from jdsl import EventKind, ListTraceSink, TraceEvent, segment_episodes

from .execution import freeze_execution
from .finqa_probe import TARGET, capture, read, save, training
from .trace_probe import admit


def observe(episode, order):
    sink = ListTraceSink()
    identities = {}
    for r in episode.ordered():
        payload = r.payload
        if r.kind == EventKind.EPISODE_STARTED:
            payload = dict(inputs={k: r.payload["inputs"]["request"][k] for k in order})
        new = sink.emit(
            TraceEvent.new(
                r.kind,
                r.capture_id,
                r.episode_id,
                payload=payload,
                actor=r.actor,
                parent_event_id=identities.get(r.parent_event_id),
            )
        )
        identities[r.event_id] = new.event_id
        if r.kind == EventKind.EPISODE_STARTED:
            for name, value in payload["inputs"].items():
                sink.emit(
                    TraceEvent.new(
                        EventKind.BLACKBOARD_WRITE, r.capture_id, r.episode_id, payload=dict(key=name, value=value)
                    )
                )
    (sample,) = segment_episodes(sink.events)
    if sample.succeeded() != episode.succeeded():
        raise ValueError("grade drift")
    return sample


def compare(dev, base, out):
    selected = [c for c in read(dev) if training(c) and TARGET.fullmatch(c["qa"]["program"])]
    if [c["id"] for c in selected] != json.loads((base / "plan.json").read_text())["training_target"]:
        raise ValueError("different training allocation")
    samples = [capture(c) for c in selected]
    out.mkdir(parents=True, exist_ok=False)
    permutations = list(itertools.permutations(("left", "right", "divisor")))
    save(out / "orders.json", permutations)
    different = sum(
        TARGET.fullmatch(r["qa"]["program"])[2] != TARGET.fullmatch(r["qa"]["program"])[3] for r in selected
    )
    print("denominator differs from subtrahend", different)
    for i, order in enumerate(permutations):
        data = [observe(ep, order) for ep in samples]
        result = dict(order=order, training=len(data), admitted=False)
        try:
            f = freeze_execution(data, key=f"order{i}", directory=out, verify_only=True, infer_guards=True)
            result.update(
                checks=f.metadata["compiler_verification"]["counts"],
                references=[n.get("arguments") for n in f.loaded.ir.to_dict()["root"].get("children", [])],
            )
            result["hash"] = admit(f)
            result["admitted"] = True
        except Exception as exc:
            result["error"] = type(exc).__name__ + ": " + str(exc)[:180]
        save(out / f"{i}.json", result)
        print(order, result["admitted"], result.get("checks"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dev", type=Path)
    parser.add_argument("base", type=Path)
    parser.add_argument("out", type=Path)
    a = parser.parse_args()
    compare(a.dev, a.base, a.out)
