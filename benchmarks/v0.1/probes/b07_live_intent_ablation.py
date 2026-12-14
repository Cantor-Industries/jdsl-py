"""Live ablation: does the residual leaf read the data, or the prompt's shape?

`b07_live_residual_context` moved from 1/6 to 6/6 after the leaf began stating its
bound ("a whole number from 0 to 1"). That is a large change from a prompt edit, so
it needs a cause rather than an assumption. Two explanations fit:

* **resolution** — the bound fixed the old failure mode (the model answered with a
  field name, which validation rejected), and once it had to produce an integer it
  read `status` off the candidate list and picked the pending row;
* **the bound leaked the answer** — with two candidates, "from 0 to 1" plus a
  request that mentions exactly one row could be satisfiable without reading
  anything.

The discriminator is a counterfactual: keep everything identical, and change only
the *intent* so it points at the other row. If the model is reading the data it
must follow the new intent and pick the row the request now names. If it is
answering the shape of the prompt it will keep returning the same position.

So each seed is run twice on the same frozen package:

* intent = "the order that is still pending"  -> expect the pending row;
* intent = "the order that has already shipped" -> expect the shipped row.

The two answers differ whenever the two rows have different statuses, which they do
by construction. A model that reads `status` gets both right; one that pattern-
matches the bound cannot get both right on every seed.

**Tier:** live model (owner-approved). Not offline, not deterministic, not CI.
Cost: ~12 short completions.

    .venv/bin/python benchmarks/v0.1/probes/b07_live_intent_ablation.py \
        > benchmarks/v0.1/raw/b07-live-intent-ablation.txt
"""
from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

from openai import OpenAI

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from importlib.util import module_from_spec, spec_from_file_location

from jdsl.context import RunContext
from jdsl.package import export_jdsl, load_package
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.eval.world import get_world

MODEL = "deepseek-ai/DeepSeek-V4.1-Flash-1017:peft:262144"
BASE_URL = "https://tinker.thinkingmachines.dev/services/tinker-prod/oai/api/v1"
SEEDS = [88, 89, 90, 91, 92, 93]

PENDING_INTENT = "please cancel the order that is still pending"
SHIPPED_INTENT = "please look at the order that has already shipped"


class ReasoningOffModel:
    def __init__(self, client: OpenAI) -> None:
        self.client = client
        self.prompts: list[str] = []

    def generate(self, *, system, messages, model_id=None) -> str:
        prompt = messages[0]["content"]
        self.prompts.append(prompt)
        response = self.client.chat.completions.create(
            model=model_id or MODEL,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=2048, temperature=0,
            extra_body={"reasoning_effort": False},
        )
        return (response.choices[0].message.content or "").strip()


def _host_episodes(world, n: int = 3):
    probe = Path(__file__).with_name("p30_w1_host_import.py")
    spec = spec_from_file_location("p30_host_import_ablation", probe)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.host_episodes(world, n)


def _run(loaded, client, seed: int, *, intent: str, want: str):
    """One episode: reversed candidates, one intent, the row that intent names."""
    world = get_world("w1", seed=seed)
    shuffled = copy.deepcopy(world.orders)
    shuffled.reverse()
    expected_index = next(i for i, row in enumerate(shuffled) if row["status"] == want)
    expected = shuffled[expected_index]["id"]
    customer_id = world.customer_id

    model = ReasoningOffModel(client)
    ctx = RunContext(blackboard={"email": f"case{seed}@x.com", "request": intent},
                     model=model, model_id=MODEL)
    status = loaded.as_root({
        "lookup": lambda email, _c=customer_id: {"id": _c, "email": email},
        "list_orders": lambda customer_id, _r=shuffled: copy.deepcopy(_r),
        "get_order": lambda order_id, _r=shuffled: next(o for o in _r if o["id"] == order_id),
    }).tick(ctx)
    got = (ctx.blackboard.get("order") or {}).get("id")
    return expected_index, got, expected, str(status), got == expected


def main() -> None:
    print("Tier: live model (owner-approved). Not offline, not deterministic, not CI.")
    print(f"model={MODEL}")
    print("\nAblation: same frozen package, only the stated intent changes.")
    print("If the model reads status it must follow the intent; if it answers the")
    print("prompt's shape both runs would return the same position.\n")

    train = _host_episodes(get_world("w1", seed=1), 3)
    compiled = compile_behavior(train, name="host", infer_residuals=True)
    client = OpenAI(base_url=BASE_URL, api_key=os.environ["TINKER_API_KEY"])

    pending_ok = shipped_ok = both = 0
    with __import__("tempfile").TemporaryDirectory(prefix="jdsl-ablate-") as tmp:
        loaded = load_package(export_jdsl(compiled.package, Path(tmp) / "pkg"))
        print("== intent -> expected row ==")
        for seed in SEEDS:
            pi, pgot, pexp, pst, pok = _run(loaded, client, seed, intent=PENDING_INTENT, want="pending")
            si, sgot, sexp, sst, sok = _run(loaded, client, seed, intent=SHIPPED_INTENT, want="shipped")
            pending_ok += pok
            shipped_ok += sok
            both += pok and sok
            print(f"  seed={seed}")
            print(f"    pending@{pi} -> got={pgot!r:10s} want={pexp!r:10s} {pst:16s} {'ok' if pok else 'MISS'}")
            print(f"    shipped@{si} -> got={sgot!r:10s} want={sexp!r:10s} {sst:16s} {'ok' if sok else 'MISS'}")
            if pgot is not None and sgot is not None and pgot == sgot:
                print("    NOTE: both intents produced the same row — the model did not follow the intent")

    n = len(SEEDS)
    print(f"\npending-intent correct  {pending_ok}/{n}")
    print(f"shipped-intent correct  {shipped_ok}/{n}")
    print(f"both correct per seed   {both}/{n}")
    print("\nReading: 'both correct on every seed' is the evidence that the leaf")
    print("resolves the row from status. A bound in the prompt constrains the answer's")
    print("shape; it cannot tell the model which of two rows the request means, and a")
    print("model that ignored status could not satisfy two opposite intents on the")
    print("same candidates.")


if __name__ == "__main__":
    main()
