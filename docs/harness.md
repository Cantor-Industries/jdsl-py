# Harness

The harness turns observed tool-using behavior into a portable, executable
`.jdsl` package. Deterministic procedure becomes Behavior IR; judgment that
cannot be justified as procedure remains an explicit model signature.

```text
jdsl skill / tool calls / host hooks / JSONL logs
                    |
                    v
          canonical TraceEvent stream
                    |
                    v
   JSONL + SQLite + content-addressed blobs
                    |
                    v
 normalize -> consolidate -> staticize -> residualize
                    |
                    v
          verification and .jdsl export
                    |
                    v
     host tool bindings + effect policy + runtime
```

It is a capture and compilation pipeline, not arbitrary Python program
synthesis. The compiler does not discover tasks, invent tools, or establish
that a policy is correct on unseen inputs.

## A complete local loop

```bash
uv sync
export JDSL_HARNESS_HOME=/tmp/jdsl-harness

# Use a capture of your own, or create one with the native API below.
uv run jdsl capture inspect cap_retail
uv run jdsl compile cap_retail --name retail --out retail.jdsl
uv run jdsl package inspect retail.jdsl
uv run jdsl package verify retail.jdsl
uv run jdsl package run retail.jdsl --tools tools.py --dry-run
```

Follow the [hands-on guide](harness_usage.md) to create captures, bind tools,
and supply an effect policy. No model or provider key is needed for the
capture, structural compilation, or package-inspection steps. Model-backed
residuals need a configured provider when they execute.

## What is implemented

| Layer | Current behavior | Public entry points |
| --- | --- | --- |
| Native capture | Runtime events, exact tool arguments/results, state and blackboard writes | `root(...).run(trace_sink=...)`, `ToolGateway`, `MCPProxy` |
| Host capture | Loopback ingestion of Claude Code, Gemini CLI, and OpenCode hook observations | `jdsl harness serve`, [host plugins](plugins.md) |
| Imported evidence | Generic episode JSONL mapped into the same event schema | `jdsl capture import` |
| Storage | Append-only, hash-chained JSONL events, a rebuildable SQLite index, and content-addressed blobs | `HarnessStore`, `JDSL_HARNESS_HOME` |
| Inspection | Exact value lineage, deterministic/residual candidates, retries and fidelity | `jdsl capture inspect`, `CaptureCoordinator` |
| Compilation | Conservative control/dataflow recovery, typed residuals, evidence-gated guards, replay verification | `compile_behavior`, `jdsl compile` |
| Packages | Bounded archive loading, manifest/file digests, restricted Behavior IR, explicit capabilities | `jdsl package inspect`, `jdsl package verify` |
| Execution | Host bindings, optional residual model, per-run budgets, operator-side effects | `jdsl package run`, `guard_tools` |
| Operations | Opt-in durable redaction, capture-granularity purge, tombstones | `HarnessStore.with_redaction`, `jdsl capture purge` |
| Evaluation | Independent checkers, fresh execution, provider telemetry, paired reports | [evaluation guide](evaluation.md) |

See the [compiler API](reference/compiler.md) for rendered source signatures and
the [compiler pipeline](compiler.md) for evidence rules.

## What reaches the model

Keep deterministic data movement in refs and fixed actions. Leave a typed
`predict` or `react` leaf when a choice still requires judgment.

| Representation | Meaning |
| --- | --- |
| `{"ref": "account.id"}` | Exact value from earlier state |
| `{"ref": "orders[$selected_index].id"}` | Exact path with a declared model-selected index |
| `{"const": "pending"}` | A value invariant in the captured evidence |
| `predict("request, orders -> selected_index")` | Residual semantic choice, not a guessed constant |

Residual and guard inference are **off by default**. `infer_residuals=True` and
`infer_guards=True` are opt-in compiler options; the CLI exposes them as
`--infer-residuals` and `--infer-guards`. Guard candidates are reported even
when emission is disabled. Eligible guards are bounded by evidence and can only
restrict the compiled behavior: they do not grant host authority.

## Evidence, not promises

- **Lineage is exact, not semantic proof.** A matching value supports a ref; it
  does not prove why an agent made a choice.
- **Replay is not held-out execution.** It measures reproduction of compiled
  obligations on designated evidence. Use fresh states and independent checks
  for an execution claim.
- **Package validation is not correctness.** The loader verifies structure,
  resource limits, and declared file digests. Digests are not signatures.
- **A compiled guard is not an authorization policy.** The host grants effects,
  not the package.
- **Observation is best-effort; effects are not.** Host capture shims fail open
  to avoid blocking the agent. Effect denial raises and does not dispatch.
  These are deliberately different policies.

## Fidelity

`jdsl capture inspect` and package provenance report what the observation can
support. Do not upgrade the tier by assumption.

| Fidelity | Observed evidence |
| --- | --- |
| `F0` | No usable message/tool evidence |
| `F1` | User or assistant messages |
| `F2` | Tool calls, including arguments and results |
| `F3` | Tool calls plus state snapshots/deltas or state refs |
| `F4` | State plus model-request or toolset context |

A hook normally cannot see private model reasoning. Missing evidence is
reported as missing, not reconstructed and presented as observed.

## Where to go next

| Task | Read |
| --- | --- |
| Capture, compile, run | [Harness quickstart](harness_usage.md) |
| Connect Claude Code, Gemini CLI, or OpenCode | [Host plugins](plugins.md) |
| Understand the package format | [Behavior packages](packages.md) |
| Set effect policy, redaction, and retention | [Security and operations](security.md) |
| Inspect provider usage or compare arms | [Evaluation and telemetry](evaluation.md) |
| Read implementation APIs | [Harness compiler API](reference/compiler.md) |

The authoring TUI edits and runs packages; it does not replace the capture
server or capture-management CLI. See [Skill Authoring TUI](tui.md).
