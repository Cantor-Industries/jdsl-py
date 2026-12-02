# Examples

Each file is a single, runnable skill. Run one with:

```bash
uv run jdsl run examples/<name>.py            # or: uv run python examples/<name>.py
uv run jdsl run examples/<name>.py -i key=value   # seed blackboard inputs
```

| Example | Shows | Needs a key |
| ------- | ----- | ----------- |
| [greeter.py](greeter.py) | The smallest skill: `root → seq → act`. Deterministic. | no |
| [gate.py](gate.py) | Decorators, deterministic: `optional` (fail-soft) and `invert` (negated guard). Try `jdsl show` on it. | no |
| [triage.py](triage.py) | The LLM drives a `selector`: `predict` classifies, `check` branches. | yes |
| [reason.py](reason.py) | Inkling reasoning: `predict` reasons, a second `predict` reads that reasoning to answer. | yes (`TINKER_API_KEY`) |
| [tinker.py](tinker.py) | Two small `predict` steps on Inkling; prints raw, unvalidated output. | yes (`TINKER_API_KEY`) |
| [pipeline.py](pipeline.py) | Inkling multi-step: multi-field signature, `check` routing, and a chained `predict`. | yes (`TINKER_API_KEY`) |
| [refine.py](refine.py) | Iterative refinement with `repeat`: draft → critique → revise until `check("ok","yes")` passes. | yes |
| [react.py](react.py) | Agentic `react` leaf: the model chains `@tool` calls (capital → population → arithmetic) via function-calling. | yes |
| [trip.py](trip.py) | Tool use, minimal: the model chains three tools (distance → drive time → fuel cost) to answer one question. | yes |
| [shop.py](shop.py) | Tool-heavy `react`: search a catalog, compare products, pick the cheapest in stock, chain coupon/shipping/total arithmetic. | yes |
| [db.py](db.py) | `react` that discovers an unknown DB schema, queries it, then aggregates with a `list[float]` tool (array arg). | yes |
| [wiki.py](wiki.py) | `ref` wiring across steps: search → model picks a title → fetch. | yes |
| [author_behavior.py](author_behavior.py) | Multi-node authoring agent: classify, route, author a nested IR tree, validate, review in a bounded loop, then offer export. | yes |
| [game_agent.py](game_agent.py) | Generalist gaming agent: the always-on two-speed loop for an unfamiliar real-time game — bounded model planning (`timeout`), fast guard-driven recovery, and `repeat` until terminal. Deterministic stand-in game. | no |

Deterministic examples (no `predict`) run without any key. LLM examples read a
key from `.env` (`DEEPSEEK_API_KEY`, `ANTHROPIC_API_KEY`, or `TINKER_API_KEY`) — see
[../docs/providers.md](../docs/providers.md).

New examples: follow the checklist in [../CONTRIBUTING.md](../CONTRIBUTING.md)
and add a row here.
