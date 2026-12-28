# jdsl

<p align="center">
  <img src="docs/ascii-logo.svg" alt="jdsl" width="516" />
</p>

JDSL is a Python runtime and experimental compiler for intelligent behavior. Write explicit procedures, or recover reusable computational structure from agent traces.

[Documentation](https://cantor-industries.github.io/jdsl-py/) · [Harness guide](docs/harness.md) · [Examples](examples/) · [Compiler](docs/compiler.md) · [JDSL-Bench](benchmarks/v0.1/) · [Issues](https://github.com/Cantor-Industries/jdsl-py/issues)

## Quick start

Python 3.11 or newer.

```sh
pip install jdsl
```

```python
from jdsl import act, root, seq, tool

@tool
def greet(name: str) -> None:
    print(f"hello {name}")

root("Greeter").do(seq(act(greet, "John"))).run()
```

No model or API key required. The runtime walks a behavior tree, executing Python tools against explicit state.

## Where the model fits

```python
from jdsl import act, check, predict, root, sel, seq, tool

@tool
def billing(): print("billing")

@tool
def support(): print("support")

skill = root("Triage", system="Classify messages as billing or support.") \
    .model("deepseek-chat").do(seq(
        predict("message -> category"),
        sel(seq(check("category", "billing"), act(billing)), act(support)),
    ))

skill.run(message="I was charged twice.")
```

Set `DEEPSEEK_API_KEY` for this example. The model classifies the message; the tree determines which tool runs. A `react` leaf instead delegates tool selection to the model. See [providers](docs/providers.md) and the [API reference](docs/api.md).

## Behavior compilation

Why repeatedly infer a procedure whose structure is already present in previous executions?

The harness captures tool calls, results and state transitions, then attempts to recover executable structure. Supported data dependencies and control flow become explicit computation. Unresolved semantic decisions remain model-dependent or prevent compilation.

[ATIF interchange](docs/atif.md) lets you stream new captures, import another agent's ATIF logs, and export existing JDSL episodes as ATIF v2 trajectories.

```text
agent traces
    -> normalize / recover lineage
    -> consolidate candidates
    -> staticize / residualize
    -> verify
    -> .jdsl package
    -> runtime + host tools + optional model
```

The default compiler is heuristic and conservative. Residual and guard inference are experimental. A package is not a proof of correctness.

From a source checkout, with an existing capture ID:

```sh
uv run jdsl harness serve
# Capture an episode using a supported adapter (see the harness guide).
uv run jdsl capture inspect <capture-id>
uv run jdsl compile <capture-id> --out skill.jdsl
uv run jdsl package inspect skill.jdsl
uv run jdsl package verify skill.jdsl
```

Execution requires trusted host tool bindings and declared inputs. The host policy controls calls classified as effectful; declared read-only calls are outside that gate. Dry-run still imports Python. See [capture and execution](docs/harness_usage.md), [packages](docs/packages.md), [security and operations](docs/security.md), and [evaluation and telemetry](docs/evaluation.md).

## Why not Python?

Python is a baseline, not a problem to eliminate. JDSL makes state, tool dependencies, control flow and model decision points explicit in a portable representation. Whether recovering this structure offers an advantage over generated Python is an empirical question.

[JDSL-Bench v0.1](benchmarks/v0.1/) evaluates structural recovery separately from fresh execution. Provider usage, phase latency, construction costs, payback and paired all-repeat reliability have dedicated measurement paths. The reproducible six-arm runner currently provides offline, development-only infrastructure evidence; no live paired comparison, AppWorld result, general inference savings or model portability claim is established.

## Development

```sh
git clone https://github.com/Cantor-Industries/jdsl-py.git
cd jdsl-py
uv sync
uv run jdsl run examples/greeter.py
uv run pytest
uv run ruff check .
```

Run an offline benchmark probe:

```sh
uv run python benchmarks/v0.1/probes/b05_execution.py
```

For documentation: `uv sync --group docs` then `uv run mkdocs build --strict`.
For the terminal authoring workbench: `uv run --extra tui jdsl tui`.

## Source layout

| Path | Purpose |
| --- | --- |
| [`jdsl/`](jdsl/) | DSL, tree interpreter, state and model providers |
| [`jdsl/trace/`](jdsl/trace/) | Trace events, storage, redaction and replay |
| [`jdsl/ir/`](jdsl/ir/) | Behavior IR, validation and lowering |
| [`jdsl/package/`](jdsl/package/) | Package format and loading |
| [`jdsl_harness/`](jdsl_harness/) | Capture, compilation and evaluation |
| [`test/`](test/) | Runtime and harness regression tests |
| [`benchmarks/v0.1/`](benchmarks/v0.1/) | Protocol, probes and research evidence |

## Contributing

Start with a reproducible issue or a small change backed by tests. Compiler changes should include evidence for both supported and rejected cases. Keep historical benchmark results intact; regenerate measurements with their corresponding probes. See the [benchmark protocol](benchmarks/v0.1/protocol.md) and [developer layout](docs/developer/layout.md).

## Status and trust boundaries

Active research software. Package execution is not a Python sandbox. Host bindings are trusted local code. Classified effectful calls are denied by default in the package CLI; read-only declarations still bind trusted code, and learned guards do not grant authority. Capture redaction is opt-in, and packages are not cryptographically signed. Read the [security model](docs/security.md) before capturing real data or running packages.

## License

[O'Saasy](LICENSE), source-available with a restriction on directly competing hosted services. Copyright Cantor Industries.
