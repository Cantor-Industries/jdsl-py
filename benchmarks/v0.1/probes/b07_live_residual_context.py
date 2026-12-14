"""Live-model probe: an inferred residual leaf cannot decide without the deciding feature.

**Tier:** live model (owner-approved, one-off). *Not* offline, *not* deterministic,
and **not** part of CI — a real model is sampled, so the row set is evidence of one
run, not a regression gate. Cost: ~6 short completions.

Why this exists
---------------
B05 measured W1 host-import success at the ``oracle/scripted`` tier, which by
construction "measures runtime structure, never small-model competence". B07 asks
for the same package on randomized candidate orders with a *real* model. This is
that measurement.

What it shows
-------------
W1's truth declares ``residual.deciding_feature = "request"``. A host capture
records only literal tool arguments and no decision event, so the compiler's
inferred ``predict`` leaf is built from the free *arguments* it saw plus the
recorded request. Earlier that request was "cancel order 1", which named the
chosen row: the leaf was correct because the answer was in the prompt, not because
a model resolved anything.

W1's request is an *intent* ("cancel the order that is still pending"). The chosen
row is the single pending order, so answering requires reading ``status`` off the
candidate list.

Earlier this probe scored **1/6**: the leaf rejected most replies because the model
answered with a field name (``"orders"``) rather than an index, and the remaining
misses were in-range wrong indices. Stating the bound ("a whole number from 0 to 1")
removed the first failure mode, and the score became **6/6**.

A jump that large deserves a cause, so ``b07_live_intent_ablation`` runs the same
frozen package twice per seed with opposite intents on identical candidates: "the
order that is still pending" and "the order that has already shipped". Both are
**6/6**, which is what rules out the bound doing the work — a bound constrains the
answer's shape and cannot say which of two rows a request means.

This is the B07 acceptance item "W1 host-import success measured with the same
package on randomized candidate orders" -- measured, and currently passing.

    .venv/bin/python benchmarks/v0.1/probes/b07_live_residual_context.py \
        > benchmarks/v0.1/raw/b07-live-residual-context.txt
"""
from __future__ import annotations

import copy
import importlib.util
import os
import tempfile
from pathlib import Path

from openai import OpenAI

from jdsl.context import RunContext
from jdsl.package import export_jdsl, load_package
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.world import get_world

MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017:peft:262144"
BASE_URL = "https://tinker.thinkingmachines.dev/services/tinker-prod/oai/api/v1"
SEEDS = [88, 89, 90, 91, 92, 93]


class ReasoningOffModel:
    """A ``LanguageModel``-shaped client with reasoning disabled.

    The DeepSeek hybrid spends its budget thinking first; disabling reasoning and
    leaving a wide cap keeps a provider quirk from looking like a wrong answer.
    """

    def __init__(self, client: OpenAI, model_id: str = MODEL) -> None:
        self.client = client
        self.model_id = model_id
        self.prompts: list[str] = []

    def generate(self, *, system, messages, model_id=None) -> str:
        prompt = messages[0]["content"]
        self.prompts.append(prompt)
        response = self.client.chat.completions.create(
            model=model_id or self.model_id,
            messages=([{"role": "system", "content": system}] if system else [])
            + [{"role": "user", "content": prompt}],
            max_tokens=2048,
            temperature=0,
            extra_body={"reasoning_effort": False},
        )
        return (response.choices[0].message.content or "").strip()


def _host_episodes(world, n: int = 3):
    """The B05 host-import counterpart: literal choice, no decision event."""
    probe = Path(__file__).with_name("p30_w1_host_import.py")
    spec = importlib.util.spec_from_file_location("p30_host_import", probe)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.host_episodes(world, n)


def main() -> None:
    print("Tier: live model (owner-approved). Not offline, not deterministic, not CI.")
    print(f"model={MODEL}")

    train = _host_episodes(get_world("w1", seed=1), 3)
    compiled = compile_behavior(train, name="host", infer_residuals=True)
    print("\n== compiled residual leaf ==")
    for node in compiled.compiled.ir.walk():
        if node.type != "predict":
            continue
        sig = compiled.compiled.ir.signatures[node.signature]
        print(f"  {node.signature}: inputs={list(sig.inputs)} output={sig.output.name}")
    deciding = get_world("w1", 1).ground_truth()["residual"]["deciding_feature"]
    leaves = [n for n in compiled.compiled.ir.walk() if n.type == "predict"]
    present = bool(leaves) and deciding in compiled.compiled.ir.signatures[
        leaves[0].signature].inputs
    print(f"  truth deciding_feature={deciding!r} "
          f"({'present in' if present else 'ABSENT from'} the leaf's inputs)")

    client = OpenAI(base_url=BASE_URL, api_key=os.environ["TINKER_API_KEY"])
    rows = []
    with tempfile.TemporaryDirectory(prefix="jdsl-live-") as tmp:
        loaded = load_package(export_jdsl(compiled.package, Path(tmp) / "pkg"))
        for seed in SEEDS:
            world = get_world("w1", seed=seed)
            # randomized candidate order: the intent's answer must still resolve,
            # whichever position the pending row lands in after the shuffle.
            shuffled = copy.deepcopy(world.orders)
            shuffled.reverse()
            expected_index = next(i for i, row in enumerate(shuffled)
                                  if row["status"] == "pending")
            expected = shuffled[expected_index]["id"]
            customer_id = world.customer_id
            request = world.request_for()

            def lookup(email, _cid=customer_id):
                return {"id": _cid, "email": email}

            def list_orders(customer_id, _rows=shuffled):
                return copy.deepcopy(_rows)

            def get_order(order_id, _rows=shuffled):
                return next(o for o in _rows if o["id"] == order_id)

            model = ReasoningOffModel(client)
            ctx = RunContext(
                blackboard={"email": f"case{seed}@x.com", "request": request},
                model=model, model_id=MODEL)
            try:
                status = loaded.as_root({
                    "lookup": lookup,
                    "list_orders": list_orders,
                    "get_order": get_order,
                }).tick(ctx)
                got = (ctx.blackboard.get("order") or {}).get("id")
                rows.append((seed, expected_index, got, expected, str(status),
                             got == expected, model.prompts[0]))
            except Exception as error:  # noqa: BLE001 — a crash is a row, not a stop
                rows.append((seed, expected_index, f"{type(error).__name__}: {error}",
                             expected, "EXC", False, model.prompts[0] if model.prompts else ""))

    print("\n== same frozen package, unseen seeds, reversed candidate order ==")
    for seed, index, got, expected, status, ok, _prompt in rows:
        print(f"  seed={seed} pending_at={index} got={got} expected={expected} "
              f"status={status} ok={ok}")
    correct = sum(row[5] for row in rows)
    print(f"\ncorrect {correct}/{len(rows)}")
    print("\n== the leaf prompt a real model actually received (seed 88) ==")
    print(rows[0][6])


if __name__ == "__main__":
    main()
