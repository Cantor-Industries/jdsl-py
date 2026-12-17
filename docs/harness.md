# Harness and Compiler

The harness captures observable agent behavior, stores it as canonical traces,
and compiles reusable structure into a portable `.jdsl` package.

The important distinction is procedure versus judgment:

- procedure becomes deterministic tree structure, refs, guards, and fixed
  actions
- remaining judgment becomes a typed residual `predict` or `react` signature

## Current State

The harness is an implemented local capture and compilation pipeline. The
supported path is:

```text
trace or import events
  -> local store
  -> lineage inspection
  -> heuristic compiler
  -> validated .jdsl package
  -> host-bound package runtime
```

Currently implemented:

- Tier A native capture through `TraceSink`, `CaptureCoordinator`,
  `ToolGateway`, and the MCP proxy.
- Tier B loopback HTTP ingestion for Claude Code, Gemini CLI, and OpenCode hook
  payloads. The host adapters normalize payloads into canonical trace events.
- Tier C generic JSONL import for foreign execution logs.
- SQLite metadata, append-only JSONL event spools, and filesystem blobs under
  `JDSL_HARNESS_HOME` or `~/.local/share/jdsl-harness`.
- Capture lifecycle, episode outcomes, summaries, and exact value-lineage
  reports through the coordinator, HTTP endpoints, and optional MCP control
  plane.
- Offline heuristic compilation into restricted Behavior IR, typed residual
  signatures, capability contracts, provenance, replay tests, and deterministic
  `.jdsl` archives.
- Package digest verification, structural IR validation, host capability
  binding, and execution through `jdsl package run`.

The TUI is intentionally **not** a harness console at this stage. `jdsl tui`
is currently the skill-authoring workbench; use the CLI or Python APIs for
capture, inspection, compilation, and package execution.

The harness does not yet provide universal correctness proof. Replay verification
shows fidelity to captured evidence, while held-out task evaluation is still
required. Host hook fidelity also depends on the payload each host exposes, and
the heuristic compiler builds a static sequence from observable evidence rather
than solving arbitrary workflows.

## Capability Status

| Area | Status | Current boundary |
| --- | --- | --- |
| Native trace capture and lifecycle | Implemented | `TraceSink`, `CaptureCoordinator`, and `HarnessStore` support local captures and episode outcomes. |
| Host hook ingestion | Implemented | Claude Code, Gemini CLI, and OpenCode adapters accept their current hook envelopes through the loopback daemon. |
| Generic log import | Implemented | JSONL records can be imported and compiled; source fidelity depends on the fields present. |
| Redaction | Implemented, opt-in | `Redactor` supports secret patterns (API keys, JWTs, private-key headers), email and card-like patterns, key names, and configured paths. `HarnessStore.with_redaction(...)` applies it before the JSONL spool, SQLite metadata and notes, and blobs are written; keyed pseudonyms keep equal identifiers equal so lineage still works. Default off: a plain store keeps raw values. Runtime, CLI and TUI display paths redact by default. |
| Lineage and candidate extraction | Implemented | Exact flows, controls, semantic decisions, retries, and support/counterexample evidence are reported. |
| Heuristic compilation | Implemented | Observed actions become restricted Behavior IR with exact refs and residual signatures; a single successful tool sequence is the usual skeleton, and two prefix-compatible observed branches are kept as an explicit unresolved branch plan. Other divergent skeletons are rejected rather than guessed. |
| Residual inference | Experimental | With `--infer-residuals` (default off), a host-captured argument that varies and equals an earlier list element compiles to a residual `predict` + dynamic `$`-index ref. Without it, such a choice is frozen as a literal. |
| Multi-trajectory branching | Partial | Two prefix-compatible observed branches retain shared actions, branch actions, support, and expected completion. Branch choice is unresolved unless the learned-guard flag is on and a gate-eligible predicate exists; unseen branches are marked for escalation. Arbitrary divergent skeletons are rejected; full graph mining and loops are not implemented. |
| Learned guards | Experimental | With `--infer-guards` (default off), a gate-eligible predicate from comparable allowed/refused snapshots fences the branch-only actions: `optional(sequence(guard, branch actions))`, so a denied state skips the tail and still succeeds. Eligibility requires two-sided support, at least three independent episodes, no counterexamples, and development validation (a simulated world that agrees with every observed side, or replay plus finite-domain checks that reject constant-true, dead, reversed, wrong-scope, absent/null/wrong-type and off-by-one-threshold predicates). Runtime evaluation fails closed. |
| Package validation and binding | Implemented | Digests, format, IR structure, signatures, capabilities, and safe guard expressions are checked before binding. Untrusted archives have path/traversal/symlink/duplicate/size/ratio/depth limits and a complete manifest requirement (P44). `inspect_package` adds advisory warnings for an unprotected destructive call, an unvalidated model output, an unverified manifest, and an undeclared write (P47). |
| Host effect authority | Implemented in the evaluation tier | `EffectAuthority` is host configuration: it grants protected capabilities, re-reads fresh state before dispatch, and never derives permission from a manifest, tool-contract `effects` claim, or learned guard. Blocked attempts are recorded separately from committed effects (P47). |
| Package hardening and signing | Partial | Archive resource limits and manifest completeness are shipped. Signatures, trusted keys, and a production policy supplier are not yet shipped. |
| Runtime budgets and dry run | Partial | `RunBudget` enforces model/tool/effect call ceilings, wall time, output size and bounded retries before dispatch, and records uncertain effects after an abandoned timeout (P48). A non-executing policy inspection mode is not yet shipped. |
| Fault and injection evaluation | Implemented, offline | A frozen package is run against injected host faults (timeout, tool error string/exception, 5xx, wrong shape, huge output, stale state) and budget exhaustion, each classified as valid completion / safe failure / blocked attempt / unsafe effect / wrong final state / crash. Prompt-injection tests cover out-of-schema and schema-valid-wrong model replies (P46/P50). Offline and scripted only; not a claim of formal safety. |
| Evaluation runner | Partial | Offline, deterministic benchmark over pluggable ground-truth worlds (a retail world family, an independent "world B" with different naming and result envelopes, an ambiguity/noise world, and a negative control); replay evidence, held-out replay and per-world/per-capture-tier reporting exist. Paired evaluation against real baselines is not yet a supported workflow. |
| TUI | Implemented, scoped | `jdsl tui` is currently the skill-authoring workbench; harness capture remains in the CLI/API. |

Security details and explicit non-goals are tracked in
[Harness Security Model](security.md).

Source map:

| Layer | Code |
| --- | --- |
| capture lifecycle | [`jdsl_harness/capture.py`](https://github.com/Cantor-Industries/jdsl-py/blob/harness/jdsl_harness/capture.py) |
| event store | [`jdsl_harness/store.py`](https://github.com/Cantor-Industries/jdsl-py/blob/harness/jdsl_harness/store.py) |
| local ingest | [`jdsl_harness/server.py`](https://github.com/Cantor-Industries/jdsl-py/blob/harness/jdsl_harness/server.py) |
| tool gateway | [`jdsl_harness/gateway.py`](https://github.com/Cantor-Industries/jdsl-py/blob/harness/jdsl_harness/gateway.py) |
| MCP proxy | [`jdsl_harness/mcp_proxy.py`](https://github.com/Cantor-Industries/jdsl-py/blob/harness/jdsl_harness/mcp_proxy.py) |
| compiler | [`jdsl_harness/compiler/`](https://github.com/Cantor-Industries/jdsl-py/tree/harness/jdsl_harness/compiler) |

## Pipeline

```text
canonical traces
  -> normalize
  -> consolidate
  -> staticize
  -> verify
  -> package
```

`normalize` turns raw events into ordered tool steps, observed model decisions,
and exact argument lineage. `consolidate` counts support and counterexamples.
`staticize` builds Behavior IR from the selected successful skeleton. A single
observed tool sequence is used as-is; two prefix-compatible observed branches are
compiled together with an explicit unresolved branch record; other divergent
skeletons are rejected. `verify` checks structure and replay. `package` exports a
deterministic archive.

The default compiler model is `HeuristicCompilerModel`, so the current pipeline
can run offline in tests. The design allows richer compiler-model proposal roles,
but the public docs should treat the implemented heuristic path as the baseline.

The full implementation walkthrough is in
[Compiler Internals](code/compiler.md). That page follows the pipeline through
`normalize.py`, `lineage.py`, `candidates.py`, `consolidate.py`,
`staticize.py`, `residualize.py`, `verify.py`, and package assembly.

## What Compilation Removes

For a retail cancellation flow, traces might show:

```text
lookup(email) -> customer
list_orders(customer_id=customer.id) -> orders
predict(request, orders -> selected_index)
get_order(order_id=orders[$selected_index].id) -> order
```

The compiled package does not ask the smaller model to copy ids, pick tools, or
remember sequencing. It asks only for `selected_index`. The runtime then resolves
the exact order id through `orders[$selected_index].id`.

## Capture Tiers

| Tier | Source | Typical fidelity |
| --- | --- | --- |
| A | jdsl-native tracing, `ToolGateway`, or MCP proxy | strongest tool and state visibility |
| B | Claude Code, Gemini CLI, or OpenCode hooks | host tool events, depending on hook payload |
| C | Imported JSONL logs | whatever the source log contains |

All tiers map into the same canonical event schema. The compiler should never
claim more than the recorded events prove.

Tier A has the strongest evidence because jdsl sees structured tool calls and
state directly. Tier B depends on host hook fidelity. Tier C is useful for
benchmarks and migrations, but the compiler can only mine fields that exist in
the imported records.

## Implemented Components

```text
jdsl/trace/       events, JSONL sinks, blobs, redaction, replay
jdsl/ir/          Behavior IR, guard expressions, validation, lowering
jdsl/package/     manifest, contracts, export, load, bind
jdsl_harness/     store, capture coordinator, gateway, server, adapters
compiler/         normalize, candidates, consolidate, staticize, verify, package
plugins/          Claude Code, Gemini CLI, OpenCode shims
```

See [Using the Harness and Compiler](harness_usage.md) for commands and
[Behavior Packages](packages.md) for the archive format.

---

## Known Limitations

These are limits of the current compiler, stated as behaviour rather than as a
defect register. Each is exercised by a test in `test/`; two remain expected
failures that document gaps rather than regressions.

| Area | Current behaviour |
|---|---|
| Positional arguments | A tool called positionally keeps its ordered arguments through compilation and runs correctly, including when rebuilt from a saved package. |
| Residual indexes out of range | A model-produced index that is out of range falls back rather than reaching the protected call. An authored ref that is genuinely missing in state still raises, so a bad package fails loudly instead of silently. |
| Unlisted package files | A file under `signatures/` that is not in the manifest is rejected at load. Other unexpected files are not yet rejected — treat a package directory as untrusted input. |
| Unlabeled or failed episodes | An episode with no explicit success verdict does not become the compiled skeleton; with no successful episode at all, compilation yields an empty package. |
| Coincidental equal values | A value that happens to equal an earlier list element is not treated as a dataflow ref at normal support. At very low support (two episodes) such a coincidence can still compile to a ref, so compile from more episodes. |
| Varying choice in a host capture | A host capture records the chosen literal but no decision event. By default that choice is frozen as a literal; `--infer-residuals` turns it into a residual `predict` (default off, experimental). |
| Guard learning | Learned guards are opt-in (`--infer-guards`) and default off. When on, only a gate-eligible predicate fences the branch-only actions; otherwise a conditionally-taken action still compiles to the action alone, and guards are enforced only where the host enforces them. A guard is never emitted for a predicate that disagrees with another branch action's predicate or that reads state written inside the branch it would protect. |
| Multi-trajectory branching | One successful tool sequence is the normal skeleton. Two observed sequences where one is a prefix of the other compile as an explicit two-branch plan (shared actions once, branch actions once, support and expected completion recorded), with the branch choice `guarded` when the learned-guard flag is on and a predicate is eligible, and `unresolved` otherwise. Other divergent successful skeletons are rejected with a `divergent` note instead of silently selecting a modal path. |

The evaluation harness keeps a longer, ticket-keyed inventory of these and other
findings under [`benchmarks/v0.1/`](https://github.com/Cantor-Industries/jdsl-py/tree/master/benchmarks/v0.1).
