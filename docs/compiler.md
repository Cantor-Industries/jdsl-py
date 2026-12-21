# Compiler Pipeline

The compiler turns canonical traces into Behavior IR. It is conservative: if a
claim cannot be represented and verified from evidence, it should stay out of
deterministic policy.

Source map:

| Stage | Implementation |
| --- | --- |
| orchestration | [`jdsl_harness/compiler/package.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/compiler/package.py) |
| normalization | [`jdsl_harness/compiler/normalize.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/compiler/normalize.py) |
| exact lineage | [`jdsl_harness/compiler/lineage.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/compiler/lineage.py) |
| fact extraction | [`jdsl_harness/compiler/candidates.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/compiler/candidates.py) |
| consolidation | [`jdsl_harness/compiler/consolidate.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/compiler/consolidate.py) |
| staticization | [`jdsl_harness/compiler/staticize.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/compiler/staticize.py) |
| residual signatures | [`jdsl_harness/compiler/residualize.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/compiler/residualize.py) |
| verification | [`jdsl_harness/compiler/verify.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/compiler/verify.py) |

## Inputs

The compiler consumes `Episode` objects from `jdsl.trace.replay`. Episodes are
usually created by:

- jdsl-native runtime tracing
- `ToolGateway`
- MCP proxy recording
- host hook adapters
- imported JSONL logs

Each episode is an ordered event stream with tool calls, model events,
blackboard writes, and optional outcomes.

For the implementation-level pass-by-pass explanation, see
[Compiler Internals](code/compiler.md).

## Normalize

`jdsl_harness.compiler.normalize` converts each episode into a `NormEpisode`.

For every tool call it records:

- step index
- logical tool id
- host tool name
- arguments
- result or error
- blackboard store name
- argument lineage

Lineage is exact. If a later argument equals a meaningful value from prior
trusted state, the normalizer records the source path. Example:

```text
customer.id -> list_orders.customer_id
orders[1].id -> get_order.order_id
```

The normalizer also synthesizes store names for host/tool traces that did not
come from authored `store(...)` calls. That keeps later refs stable:

```text
lookup_out_0
list_orders_out_1
get_order_out_2
```

## Consolidate

`consolidate` turns per-episode facts into behavior candidates. Candidates carry
support, counterexamples, source episodes, and an evidence grade.

The main candidate families are:

| Family | Meaning |
| --- | --- |
| `DATAFLOW` | exact value movement from earlier state into later arguments |
| `ACTION` | a tool call that appears in the successful skeleton |
| `GUARD` | a state predicate that should gate a call |
| `RECOVERY` | a failure-to-recovery relation |
| `SEMANTIC` | a decision slot still requiring model judgment |

## Staticize

`staticize` chooses the control skeleton and emits Behavior IR. A single observed successful tool sequence is used as-is. Two observed sequences where the shorter is a prefix of the longer are kept as an explicit two-branch plan: shared actions compile once, branch-specific actions compile once in a stable order, and the branch choice remains unresolved until an evidence-backed guard exists. Any other divergence is rejected with a `divergent` note rather than resolved by a modal guess.

With `infer_guards` (default off) and a gate-eligible learned predicate for the
branch, the branch-only tail compiles as
`optional(sequence(guard, branch actions...))`: the predicate runs before any
branch action, an unmet predicate skips the tail and still succeeds, and the
refusal branch stays a valid outcome without inventing an action. One guard fences
the whole tail, so predicates that disagree, or that read state written inside the
tail they would protect, are left unemitted rather than relocated.

For every action argument it chooses one representation:

| Representation | When used |
| --- | --- |
| `{"ref": "path"}` | exact dataflow explains the value |
| `{"ref": "input_name"}` | unlinked argument varies across episodes |
| `{"const": value}` | unlinked argument is invariant across episodes |

Observed residual decisions are emitted as typed signatures and `predict` or
`react` IR leaves.

This is where the compiler makes the main jdsl tradeoff: a value should become a
model decision only if it is not safely represented as a constant, exact ref,
guard, fixed action, or bounded recovery path.

Repeated tool calls are treated as separate call slots. This prevents a coding
trace such as `bash("git status")`, then `bash("git diff")`, then
`bash("git commit ...")` from becoming one vague `command` input. A slot becomes
a runtime input only when that specific slot varies across episodes and no exact
dataflow source explains it.

## Guard contrast and the emission gate

`guard_contrast.py` extracts guard candidates from comparable pre-action
snapshots of explicit allowed/refused behavior and decides which may be emitted. It aligns observations
by logical action occurrence (not raw step index), keeps timeouts, tool errors,
missing traces and task failures distinct from genuine business denial, and
records successful alternative branches separately. Candidate predicates use only
the safe expression grammar: equality, membership, numeric comparison, existence
and conjunction. Each candidate records its origin, positive/negative support,
counterexamples, ambiguity set and observed domain scope; insufficient evidence
is `unknown` and confounded features are `ambiguous`. For correlated features,
one-feature contrastive probes can be evaluated against a simulated development
world, with the probe origin recorded. Supplied Track P authoritative policy is
checked separately and never widened by an inferred predicate (conflicts are
flagged, malformed policy fails closed). Candidates are always exposed in
`CompileResult.report()["guard_candidates"]` together with the emission gate's
verdict (`eligible`, `emitted`) and its validation ledger. A candidate is eligible
only with two-sided support, at least three independent episodes, no
counterexamples, and a development validation: either a supplied simulated world
that agrees with every observed allowed and refused state, or, absent one, replay
plus finite-domain checks. Those checks reject a predicate that is constant-true, dead on the
allowed side, reversed in polarity (dead on the allowed sample while admitting
the denied one), scoped to an unobserved field, or that would admit an absent,
null or wrong-typed value; numeric bounds are probed
just below, at, and just above the threshold.

Eligibility is not emission. With `infer_guards` off (the default) the gate still
reports what it decided, and the IR is unchanged. With the flag on, an eligible
predicate reaches the IR as described in "Staticize", `branch_choice.status`
becomes `guarded`, and `on_unseen_branch` remains `escalate`. Guards never widen a
supplied authoritative policy. Runtime evaluation fails closed: an expression the
runtime cannot evaluate refuses the branch instead of raising or admitting.

## Verify

Verification checks structural validity of the IR and records an obligation
ledger for deterministic refs and guards against designated source traces.
The package loader repeats structural checks and verifies file digests before
binding tools.

Every replay obligation is `pass`, `fail`, `unknown`, or `not_applicable`.
Missing evidence is unknown, not a disguised pass. Reports expose `checked`
((pass+fail)/applicable), `pass_among_checked` (pass/(pass+fail)), and
`confirmed` (pass/applicable). Each fraction is `None` for a zero denominator;
no-observation compilation is not advertised as 100% replay coverage.

`admission` separates `structural_candidate`, `replay_supported`, `experimental`,
and `rejected`. An empty/no-success capture has no replay-supported artifact.
`held_out_fraction` uses designated episodes separately from construction; it is
still replay, not fresh-environment execution.

Replay verification does not prove the policy is universally correct or
authorized. It measures the listed obligations on source evidence. Fresh live
execution with an independent checker is a separate tier.

A learned guard fences a tail rather than one action, so replay derives the fenced
scope from the IR shape -- the sequence inside the `optional` whose first child is
the guard -- and a correct refusal excuses every action in it. If one of those
actions still appears while the predicate is false, the guard obligation fails
instead of the run being read as a legitimate refusal.

## Package

`build_package` creates a `BehaviorPackage`:

- `manifest.json`
- `behavior.json`
- `tools.json`
- `signatures/*.json`
- `provenance.json`
- optional replay/signature evidence

`export_jdsl` writes a deterministic zip archive with the `.jdsl` extension.

Programmatic use:

```python
from jdsl_harness.compiler import compile_behavior

result = compile_behavior(episodes, name="retail-cancellation")
print(result.report())
pkg = result.package
```

## Metrics

The core static metrics are:

- `residual_decision_burden`
- `deterministic_coverage`
- `exact_dataflow_rate`
- `visible_tool_branching_factor`
- `active_policy_tokens`

`active_policy_tokens` is a structural approximation from instruction word
counts, not tokenizer-native usage. `LanguageModel(telemetry=...)` records
provider-reported input/output/cached/reasoning usage, attempts and latency
when configured. See [Evaluation and telemetry](evaluation.md); missing
usage and prices remain `None`, not zero.
