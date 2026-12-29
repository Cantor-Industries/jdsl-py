# Evaluation and telemetry

JDSL separates structural recovery, execution correctness, and economics. A
valid package or high replay score does not answer all three.

```text
structural validation -> replay obligations -> fresh execution -> paired report
```

No live model calls are needed to test the infrastructure. Do not infer model
competence from deterministic models, generated fixtures, or a zero total in a
report whose measurement is unavailable.

These pages describe the harness on the `master` source line. That is not
necessarily the version of a released wheel; check the APIs in your checkout
and installed package. Offline infrastructure tests do not establish a live
model result or a production sandbox.

## Three different evidence tiers

| Tier | Can establish | Cannot establish |
| --- | --- | --- |
| Static/replay | Package validity, recovered refs, declared verification obligations on source episodes | Fresh-state success or generalization |
| `oracle` / `scripted` / `adversarial` | Execution/checker/fault behavior in declared simulated worlds | Live model competence, production safety, external benchmark performance |
| Live measured execution | A result for specified models, provider requests, prices, cases and seeds | Generality beyond the declared population or an automatic economic advantage |

A failed or unsupported arm remains a row. Unexecuted rows and unknown measures
must not silently disappear from denominators.

## Provider telemetry

`LanguageModel(telemetry=...)` accepts an `InferenceTelemetry` stream. The
public model methods retain their existing return types: `generate()` returns
text and `converse()` returns a `ModelTurn`. Read usage from the telemetry
stream rather than invoking a model twice.

```python
from jdsl.provider import LanguageModel
from jdsl.telemetry import InferenceTelemetry, TokenPrice

prices = {
    "exact-model-id": TokenPrice(
        input=1.0e-6,
        output=2.0e-6,
        cached_input=0.1e-6,  # supply when the provider charges cached tokens
    ),
}
telemetry = InferenceTelemetry(prices)
model = LanguageModel(telemetry=telemetry)

# Only when the provider, model, inputs and spending have been authorized:
# answer = model.generate(
#     system="Return one short answer.",
#     messages=[{"role": "user", "content": "ping"}],
#     model_id="exact-model-id",
# )

for record in telemetry.records:
    print(record.to_dict())
```

Each inference record retains the exact model id, provider and operation,
attempts, authentication/transient retries, endpoint fallbacks, latency,
per-response endpoint/id/finish reason, and reported usage. OpenAI-compatible
and Anthropic usage, cached-input tokens, and reported reasoning tokens are
normalized where the provider exposes them. Provider runtime-allocation records
remain opaque data; they are not silently converted into dollars.

!!! note "Prices and usage are inputs, not guesses"
    `TokenPrice` uses currency units per token and is keyed by **exact model id**.
    Review the current provider price/currency and usage accounting before use.
    JDSL does not fetch a price catalog. Estimated USD is returned only when
    every required component can be priced. A mock, a missing usage field, and
    missing prices do not imply free execution. `None` means unknown.

`LanguageModel` alone does not impose a spending cap. The experimental paired
runner has an explicit, separately admitted live path; approved live execution
needs validated model/catalog, context/tokenizer and pricing metadata, exact
sampling and model identity, and finite call/spend budgets. Offline runs must
leave it disabled.

## Phase attribution

The evaluation instrumentation attributes only one phase's telemetry suffix.
Construction, execution, verification/checking, review, and maintenance stay
distinct. It does not rerun inference to measure latency or tokens.

```python
from jdsl_harness.eval.metrics import CompilationCosts, summarize_inference

summary = summarize_inference(model.telemetry.records)
print(summary["calls"], summary["retries"])
print(summary["usage"], summary["estimated_cost_usd"])
```

`Phase(arm=..., phase=..., model=...)` supports explicit `begin()` / `end()`
attribution. The default reads newly appended records without draining earlier
ones; an explicit drain claims only its own suffix. Production execution uses
the same stream, avoiding double-counted calls. Phase elapsed time excludes
work not owned by that phase; aggregate summaries must also keep wall-clock
execution and checker/compilation time distinct.

## Construction and payback

`CompilationCosts` records construction, compilation, verification, and
maintenance in both USD and seconds. Supply measured values; missing monetary
inputs are not zero. `summarize_inference` reports reported-token totals and a
complete priced-call count rather than filling missing values.

For a conventional comparison against a zero-setup baseline:

```text
payback cases = ceil(C_upfront / (C_baseline - C_compiled))
```

`jdsl_harness.eval.metrics.breakeven_n` accepts both arms' upfront costs when
needed:

```python
from jdsl_harness.eval.metrics import breakeven_n

n = breakeven_n(
    c_upfront=100.0,       # compiled arm setup, all included components
    c_baseline=4.0,        # baseline cost per case
    c_compiled=1.0,        # compiled arm cost per case
    setup_baseline=25.0,   # baseline setup; omit only for zero setup baseline
)
```

If per-case savings are non-positive, there is no positive finite crossing. If
the compiled/setup difference is already non-positive and savings are positive,
payback is immediate (`0`). The paired report also exposes scenario
sensitivities; they are calculations, not prices or measured savings invented
from missing telemetry.

## Fresh execution and checks

The evaluation layer loads a frozen artifact for every attempt, binds a fresh
world/separate mutable state, executes under declared authority and budgets,
then applies an independent checker. A runtime status and a checker verdict are
not interchangeable.

Tracked evidence includes the initial snapshot hash, artifact identity,
attempted/blocked/committed effects, final state, checker time, execution
latency, and measured inference. A blocked effect is not the same as a
committed violation. A failure that did not attempt an effect is not
automatically a meaningful refusal.

The APIs and cases in this layer are benchmark-oriented rather than a stable
all-purpose runtime API:

- `jdsl_harness.eval.execution`: frozen load / bind / execute / check contract;
- `jdsl_harness.eval.instrumentation`: one owned execution measurement;
- `jdsl_harness.eval.comparison`: paired arm construction, execution,
  checkpoints, ledgers, and live admission;
- `jdsl_harness.eval.reporting`: paired reliability, uncertainty, retained
  failures/effects, economics and report output.

## Offline checks

Run the execution and workflow tests from the repository root.

```sh
uv run pytest test/test_eval_execution.py test/test_eval_workflow_smoke.py
```

The tests train on synthetic examples and run frozen packages in fresh
environments. The scripted model exercises execution and reporting without
contacting a provider.

## Private world template

A private world is supplied and controlled by its owner. Keep each instance
and its evaluation data outside the repository. Record these fields before a run.

| Field | Contents |
| --- | --- |
| Input contract | Observable request, typed tools, allowed actions and budgets |
| Reset procedure | How to recreate initial state for each attempt |
| Success criteria | Independent checks for the final state, effects and refusals |
| Split | How construction and evaluation instances remain independent |
| Authorization | Owner, approved model identifiers, cost limits and expiry |

Use the same inputs and budgets for paired runs. Keep hidden outcomes out of
the agent's observations. Store reports outside version control and check for
sensitive data before sharing them.

## A5 isolation boundary

Running generated Python requires an independently reviewed external isolation
boundary. The harness brokers tool calls and meters model requests. The
external launcher must enforce resource and time limits, isolate credentials
and files, and restrict network access and child processes. Leave the arm
unexecuted when the boundary cannot be verified.

## Source map

| Concern | Implementation |
| --- | --- |
| Record normalization and pricing | [`jdsl/telemetry.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl/telemetry.py) |
| Provider dispatch and retries | [`jdsl/provider.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl/provider.py) |
| Phase ownership and execution measurement | [`jdsl_harness/eval/instrumentation.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/eval/instrumentation.py) |
| Frozen fresh execution | [`jdsl_harness/eval/execution.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/eval/execution.py) |
| Payback and inference summaries | [`jdsl_harness/eval/metrics.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/eval/metrics.py) |
| Paired runner and report | [`jdsl_harness/eval/comparison.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/eval/comparison.py), [`reporting.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/eval/reporting.py) |
| Independent output judgment | [`jdsl_harness/eval/checker.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/eval/checker.py) |
| Generated-worker boundary | [`jdsl_harness/eval/generated.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/eval/generated.py) |
