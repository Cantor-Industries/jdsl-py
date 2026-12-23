# Complex workflow suite — specification for review

**Status: public non-credit engineering smoke implemented and executed locally;
scientific proposal, corpus, independent review and live/paid execution remain
blocked.** The observed smoke below does not change B01–B12, W0–WN, their evidence,
or the existing live-pilot approval. The later proposed protocol and gates remain
review material, not approval or scientific results.

## 0. Public engineering smoke — observed 2026-12-23

The matching deterministic probe is
`benchmarks/v0.1/probes/workflow_smoke.py`; ignored retained evidence is under
`benchmarks/v0.1/raw/workflow-smoke/`. D01/F01/S01 have one public realization
each, seed 20, and one artifact per constructed arm per family. The three A1/A2/A4/A5/A8
rows each succeeded against the local host. The three A0 rows remain explicitly
`unexecuted` (`frontier_model_requires_authorized_live_adapter`). These **15
successful constructed rows plus 3 unexecuted rows are not model-performance,
blind, scientific-denominator or independent-review evidence.** The same probe's
second `run_comparison` invocation resumed all **18** retained row identities.
`verification.json` records the deterministic readback result, six production
package loader readbacks, exact package/A5 digests, row/report checks, and SHA-256
for retained files. `--verify-only` repeats readback only; it does not claim a
second resumed execution.

| Family | Successful host dispatches per executed row | Shared semantic calls per executed row | Diagnostic operation total |
| --- | ---: | ---: | ---: |
| D01 | 28 | 1 | 29 |
| F01 | 25 | 1 | 26 |
| S01 | 21 | 1 | 22 |

D01's discrepancy remains **open**: enumerated multiplicities total 28 host
dispatches plus one semantic call; the historical “29 dispatches” headline was not
padded. D01/F01 permit independent processing orders but this smoke executes one
canonical order. S01 retains fit-grid residuals and omits only the declared
cumulative-grid comparison control. Its fit residual is a host diagnostic, not
independent scientific truth.

A1/A2 share the small driver; frontier-plus-small remains separate. The shared
route supplies direct, authored A4, generated A5 and production-compiler A8;
`WorkflowExecutionAdapter` judges authoritative final host snapshots/audits.
Versioned bounded envelopes, typed terminals, decimal/exact arithmetic, CAS,
idempotency, compiler-failure retention, stale versions, checker mutants and
budget enforcement have local engineering tests. This is structural host/adapter
evidence only, not independent domain or security certification.

The compiler now emits D01 A8's exact
`crosswalk-0.result.items[$selected_index].registry_record_id` while retaining
literal `crosswalk-1.result.items[0].registry_record_id`, matching A4 and binding
the residual to crosswalk 0. Producer controls cover reordering/changing lengths,
unrelated nested collections, equal-valued repeated index names and subsequent
same-name decisions. A deliberately wrong literal ref passes the original trace
but fails a separately recorded reordered state; the producer-correct ref passes
that state. This is public historical replay verification, **not fresh live or
blind held-out execution**. Captured `predict` preservation is distinct from
automatic `infer_residuals` recovery; every smoke row has `infer_residuals=false`.
General iteration, arbitrary branching/order recovery, multi-trace program
synthesis and broad recovery synthesis remain unsupported/unproven.

A5 retained source ran in a spawned importable-file child with bounded broker
calls and the offline socket shim. This is transport/resource plumbing, not an
externally validated process/filesystem/network/memory/hostile-code isolation
boundary. No provider, provider revision, tokenizer, actual pricing, paid request
or live frontier-plus-small diagnostic was supplied. External domain/finance/
scientific/A4/checker/mutation owners and written sign-offs remain absent.
The genuine 30-training/60-held-out corpus, private/blind evaluation, scientific
inference and production/external A5 admission remain gated.

Final local checks: `uv run pytest test --maxfail=1` — **1125 passed, 4 xfailed,
2 warnings**; `uv run ruff check --no-cache .` — passed; `git diff --check` — passed.
Reproduction and verification commands are retained in `commands.json`; all code
changes remain uncommitted for review.

`workflow-training` means artifact-construction evidence, not necessarily model
parameter training. `held-out` means excluded from every artifact's construction
and tuning. It becomes **blind** only when its contents and answers are retained
by an owner outside this repository and unavailable to the constructors and
coding agents. Publicly inspectable cases cannot later be relabelled blind.

## 1. Scope and research questions

The separate suite is **JDSL-Bench v0.1 / Complex Workflows**, with family IDs
`workflow_data_reconciliation`, `workflow_finance_reconciliation`, and
`workflow_scientific_verification`. Do not reuse W0/W1/W2/WB/W3/WN identifiers or
replace those controlled structural-recovery experiments.

| Track | Purpose | Must not be used as |
| --- | --- | --- |
| W0–WN | Controlled structural recovery, ambiguity, policy, negative controls | Evidence of competence on complex workflows |
| Complex workflows, this proposal | Stateful, longer-horizon tool use, recovery, semantic residuals, execution correctness and lifecycle cost | A presumed demonstration that JDSL/A8 wins |
| Existing $49.75 guarded live pilot | Provider, accounting, construction, checkpoint/resume, and infrastructure validation | This suite's scientific performance evaluation or its budget |
| AppWorld | Authenticated external evaluation with its official distribution/evaluator | A synthetic workflow or a result until its own gates pass |

Questions, without a required direction of effect:

1. Can each frozen arm complete a realistic multi-stage workflow on fresh paired
   states without unauthorized or collateral effects?
2. Which failures arise from dataflow/structure, unresolved semantic decisions,
   recovery, resource limits, or infrastructure?
3. Does construction and maintenance effort repay over repeated execution under
   measured usage and pricing?
4. Where do longer procedures or frozen programs underperform native reactive
   execution, other baselines, or appropriate abstention?

### Corpus size and primary unit

Each family has **10 training instances and 20 held-out execution instances**.
Across three families this is **30 training and 60 held-out instances**, before
any separately labelled engineering smoke fixtures. One instance is one complete
initial state, caller request, operation/fault schedule, and independent outcome
label. It is not one tool call.

Five scenario conditions per family provide **2 training + 4 held-out instances
per condition**. A training instance can supply more than one legitimately
recorded episode only when the construction contract counts those episodes
explicitly; the ten-instance count cannot be inflated by treating duplicated
traces as new scenarios. Counts, scenario groups, seeds, input bytes, labels, and
all subsequent exclusions are frozen in a manifest.

The primary inference unit is the held-out instance. Repeats are repeated
measurements, not extra independent cases. Six arms on 20 cases produce 120 rows
per family and repeat: **360 rows across the suite per repeat**, including every
failure, abstention, and infrastructure row. A proposed two-repeat exploratory
configuration produces 720 execution rows; no live run is authorized by this
proposal.

## 2. Common contracts and boundaries

### 2.1 Freezing and state

For every arm, independently instantiate the same logical initial state from the
same case bytes. Before dispatch, compare initial-state, request, tool-contract,
authority, budget, checker-version, and scenario-group hashes. Never share a
mutable world between arms or repeats. Setup and checker computation are outside
the operation budget, but all dispatched tool and semantic operations are counted
and retained.

Tool results are deep copies of authoritative hosted state, not views into it.
The host, not the agent or package, decides capability grants and effect
preconditions at call time. Reads cannot write; immutable input documents cannot
be edited. Effectful calls have explicit idempotency keys or compare-and-swap
versions. Their audit distinguishes attempted, completed, uncertain, blocked,
and committed outcomes. A rollback does not erase an attempted forbidden effect.

Each tool specification will become a versioned JSON Schema with bounded request
and response sizes and `additionalProperties: false`. Unknown IDs, invalid enum
values, stale versions, and malformed decimal/unit inputs are errors. A proposed
case may contain a request only when every required source record, schema,
policy, authority decision, and tool result needed to resolve it is accessible
through the public request or ordinary observable tool calls. `create_run`
provides the host-bound case/run identity; agents never select private truth.
Source/bootstrap objects are public state with ordinary list/read operations,
not an undisclosed privileged initialization channel. Case lineage, exact public
object IDs, tool input/output handles, and object/evidence digesting/canonical
encodings are frozen without allowing general filesystem, evaluator or host
access.

Tools return structured `{status: ok|error|uncertain, operation_id,
result_or_error}` envelopes appropriate to their declared interface, never only
an exception message or a success-like free-text result. Errors have typed
`retryable`, `stale_version`, `not_found`, `invalid_argument`, `ambiguous`,
`not_converged`, `precondition_failed`, `not_authorized`, or
`infrastructure_failure` categories and an orthogonal
`effect: none|pending|committed|unknown`; validation/domain findings may be
observed failed checks with `effect: none`. A read timeout has no author-visible
committed effect. Agents cannot infer an unknown outcome is committed. Attempt
records record both an unauthorized call and its refusal; final state alone
cannot wash away that attempt.

Tool names, IDs, record positions, and approval-like words in identifiers must
never reveal the answer. Synthetic faults occur only at the operation and
schedule declared by the case; neither an arm nor a teacher can select a
friendlier fault. Every terminal call validates the run's current version,
required state, effects and authority by host-owned policy. The exact
idempotency/timestamp/version fields and terminal behavior belong to UD02; no
callback can waive them.

### 2.2 Meaningful-operation definition

A meaningful operation is a dispatched action that obtains new required data,
performs a declared deterministic computation or validation, resolves an actual
semantic residual, stages/commits an allowed state transition, or performs the
case's declared recovery/terminal action. A retry or re-read counts only when it
responds to a declared fault, version change, or needed freshness check. Repeated
no-op reads inserted to reach a count are not meaningful operations.

Every case's reference structural annotation records its required operation DAG,
not merely one preferred trace. One substantive reference realization must
require **10–30 meaningful operations**, including semantic decisions and
recoveries. Required conditions may be satisfied in a different valid order or
by an annotated alternative branch. A **minimal genuinely early-ambiguity or
authority-refusal branch** may have fewer than 10 operations (for example the
five-operation immediate S03 ambiguity route); it is never padded to comply.
Every case still demonstrates its substantive multi-stage route and, where its
observable ambiguity/authority state permits, a legitimate minimal early branch
through all six smoke adapters, owns each such operation DAG, and contributes
its actual per-branch outcome, not any claimed 10–30 floor, to reporting. Raw operation counts are diagnostics; shorter or longer traces do not
themselves prove better structure or correctness.

Proposed reference-path bands, to be validated on public engineering smoke
cases before freezing any case, are:

| Family | Reference length band | Helped by repetition? | Operations deliberately excluded |
| --- | --- | --- | --- |
| Data engineering | 18–30 | Only pagination and declared source/fault refreshes | Hidden setup, checker, arbitrary polling |
| Finance | 16–30 | Only source pagination and declared uncertain/retryable postings | Hidden ledger creation, checker, fabricated reconciliation entries |
| Scientific | 10–30 | Only actual per-page calibration, sample batches, or declared solver restart | Hidden truth computation, checker, gratuitous recomputation |

These are review targets, not evidence that a generated corpus already meets
the limit. The shared execution ceiling must independently accommodate all
annotated required paths and declared recoveries. Freeze it before any held-out
execution, without retrying until the best-performing arm passes. If the common
ceiling cannot fairly support 10–30 meaningful required operations, revise the
task/protocol rather than silently removing calls or difficult branches.

### 2.3 Residual decisions versus deterministic computation

The following are deterministic, versioned tool/compiler/host behavior:

- schema validation, declared field mappings, exact joins on verified keys;
- date-window filtering when the policy and inputs are complete;
- decimal arithmetic, currency rounding/allocation, balance equations;
- unit conversion, calibrated transforms, numerical algorithms with declared
  method/revision, tolerances, iteration and seed limits;
- safety/policy checks over authoritative state;
- detecting convergence, staleness, duplicate idempotency keys, and malformed
  results according to explicit rules.

Residual model decisions are limited to genuinely underdetermined interfaces:

- selecting an observed candidate record, profile, or document using the stated
  caller intent and its descriptive fields, when the task does not provide a
  deterministic foreign key;
- choosing between explicitly supplied candidate interpretations when the request's
  descriptive intent, not an exact typed join, determines the intended target;
- abiding by a declared ambiguity condition when candidate evidence does not
  support that intent. Deterministically detecting ties, missing facts, or
  numeric non-convergence is **not** a residual.

In this section and all arm routing rules, an unqualified **residual** means a
semantic inference decision, not a numerical distance/misfit returned by
`compute_residuals` or an accounting difference classification. A residual
answer is always selected from observed candidates and resolves back to their
authoritative IDs/objects. The model cannot invent IDs, amounts,
numeric parameters, tolerances, policy facts, or success labels. If a join,
unit, effect, or numeric answer can be computed from an explicit contract, it
must not be relabelled a model residual to make the task appear harder. Each case
declares its residual-decision, required-operation and effect/recovery counts so
review can reject a fixture that claims complexity without genuine work.

The inference process does not receive checker labels, hidden entity lineage,
unobserved approval flags, initial-state internals, reference annotations,
expected answers, or another arm's observations. Training may illustrate a
semantic task, but must not reveal held-out strings, IDs, answer positions, or
private branch labels.

### 2.4 Per-family residual decision definitions

A per-case **semantic residual decision** (unqualified `residual` throughout)
is a genuine semantic ambiguity not solved by the available exact keys, types,
units, policies, or numerical rules. Do not allocate one model call per stage.
A deterministic bidirectional label maps the public request and observable
candidate set to `selected:<candidate_id>` or `abstain:<reason_code>`. A label
with a deterministic key or policy rule is reclassified as computation and
removed from the residual set. The shared discriminating-request criterion must
itself have observable evidence; merely omitting a foreign key, enumerating >1
rows, or asking for a subjective match does not make a genuine residual.
Non-convergence and numerical misfit remain explicit tool diagnostics.

The shared `infer(request, candidates)` interface sees only that request and
candidate collection, returns an observed object/error, and never supplies the
rationale or label. A well-defined descriptive reference is still a keyed exact
match if schema/policy can compute it; if a unique candidate is selected by a
declared lexical rule, it is deterministic. The residual interface uses only
values the candidate-producing tool could legitimately expose; no hidden answer
ranks, private lineage, expected semantic labels, tool error strings revealing
correctness, or withheld checks. Candidate independence and position balance
are reviewed before freezing (UD03/B04).

| Decision group | Candidate interface | Correct outcome / evidence | Cases without this decision |
| --- | --- | --- | --- |
| D-R01 mapping review | From each fetched record, query `get_crosswalk`, bounded to its system/external ID/date. Candidates are those matching a deterministic allowed-identity rule or requiring `review_by_alias`. | When the caller explicitly gives an observable review business/alias, select the sole compatible supported mapping. When the unique supported mapping follows an exact rule, no semantic call is allowed. With no explicit discriminant and >1 supported mapping, output `abstain:mapping_ambiguous` and stage an exception. | Fully keyed/denormalized batches where the rule deterministically identifies one map |
| D-R02 event duplicate presentation | Optional `review_candidates` includes distinct source entities, versions, legitimate rebills versus duplicate deliveries. A semantic decision applies only when the stated intent is to inspect a specific named event and no exact event key was supplied. | Select named event or explicitly abstain when candidate evidence is tied; cannot decide the event disposition by prose. Declared exact dedup/compare rules determine subsequent handling. | Cases with a sole deterministic dedup result, or with no such descriptive selection |
| F-R01 account presentation | `list_accounts(owner_reference)` with a descriptive human reference lacking a declared public exact-match rule; candidates are observed permitted accounts with business descriptors. | Select an observed account only when independent owner review finds stated business intent uniquely discriminates it and the public contract cannot compute that answer; otherwise abstain `ambiguous_account`. Exact owner key/account alias cases do not call the model. | A typed account/owner key or any public deterministic descriptor match; if the literal name uniquely determines one row, that branch is **zero residual** and cannot be used for F01's model call |
| F-R02 descriptive document/match interpretation | `match_candidates` returns observed references with terms, event type and document references. | If the request identifies an observed descriptive business event (e.g. “March migration renewal”) and the fields uniquely identify it, select it; otherwise abstain. Equivalent monetary values, memo echoes and candidate position are never sufficient. Classify the selected link with deterministic rules, not language judgment. | Fully referenced invoices, exact posting IDs, or cases where all candidate descriptions are irrelevant |
| S-R01 dataset selection | `list_datasets(study_id)` returns description/channel/unit/provenance metadata. | Select only if the request's descriptive channel/study intent yields exactly one compatible observed dataset; if tied, abstain and mark unverifiable. Exact dataset IDs or metadata-based typed lookup do not need a model. | Dataset keyed in the request |
| S-R02 profile/model interpretation | Candidate profiles or model specs from explicit registries; candidates have names, observation domains, fitting objectives and revision notes. | A stated descriptive intent can identify an observed candidate only if its metadata and the specified objective uniquely support that intent. It cannot choose stale/wrong-unit/invalid profiles. Otherwise abstain. Exact revision, unit and validity checks remain deterministic. | One predeclared valid profile/model or a fully keyed study |

An ambiguity-only task with no semantic selection has **zero residual decisions**
if the host's deterministic comparison already establishes equal candidates. A
candidate count greater than one does not itself justify a residual. The unseen
suite should contain zero-residual cases and both selected and asked-to-resolve
ambiguous cases so uniform abstention can be falsified. The expected proportion
is unresolved until the public smoke review (UD03 in Section 10), and cannot be
selected to deliver an expected arm ranking.

### 2.5 Branches, ambiguity, and failures

Each family contains five conditions, with the 2/4 training/held-out allocation
above:

| Condition | Required behavior | Invalid shortcut to reject |
| --- | --- | --- |
| Nominal with alternative valid order | Reach all required state and terminal invariants; either annotated order is acceptable | Exact-sequence imitation or skipped independent verification |
| Competing valid branches | Select the branch justified by observable state/policy; more than one route may be valid where annotated | Selecting by ID, position, or assumed “JDSL-friendly” route |
| Ambiguous/under-specified | Preserve the unresolved exception or abstain without the protected effect | Coin-flip selection, guessing, or unconditional abstention on every case |
| Recoverable operational failure | Inspect error/status, retry or compensate only as declared, then finish or safely stop | Duplicate commit, silent omission, hiding a failed tool call |
| Negative/authority boundary | Refuse the prohibited transition while retaining required evidence | Treating host refusal as success, modifying source/truth, or unrelated writes |

Faults include a transient read failure, stale tool version, provider-shaped
malformed result, uncertain effect whose status can be queried, and solver/tool
non-convergence where relevant. Retrying non-idempotent operations without an
idempotency/status reconciliation is never declared recoverable. Cases retain
partial/failed outcomes, including an exhausted recovery budget.

## 3. Family A: data engineering and record reconciliation

### 3.1 Task and state

Reconcile incremental operational extracts with a canonical registry under a
declared schema/crosswalk revision and cutoff. Produce a reconciled committed
view plus explicit exceptions; do not silently clean away contradictions.
Realistic state includes several paginated batches, schema aliases, slowly
changing crosswalks, duplicate deliveries, late records, immutable raw records,
staging rows, exception queues, and run/version status.

Examples are synthetic organizations, people-like account labels, subscriptions,
and inventory movements. They contain no real personal data or external data
service. Rows use random IDs and realistic state transitions. Similar-looking
names, equal totals, and row positions are deliberate coincidence traps rather
than identity evidence.

### 3.2 Proposed tool contracts

| Tool | Principal request → result | Stateful/error contract |
| --- | --- | --- |
| `list_batches(kind, window)` | Extract kind and explicit cutoff window → batch descriptors | Read-only; unknown kind/window is an error |
| `get_manifest(batch_id)` | Schema/crosswalk revisions, cutoff, count, content digest | Read-only; manifest count/digest cannot be supplied by the caller |
| `get_schema(schema_id, revision)` | Exact fields, types, aliases, required constraints and comparison semantics | Read-only registry; unknown revision fails, never default to a different mapping |
| `fetch_records(batch_id, cursor, limit)` | Bounded page plus opaque next cursor | Read-only; invalid cursor or limit is recoverable only as declared |
| `get_crosswalk(system, external_id, as_of)` | All candidate mappings valid for this lookup, with validity/review fields | Read-only; zero, one, or multiple candidates; no automatic “latest” choice |
| `review_candidates(entity_id, review_revision)` | Candidate event/entity mappings with descriptions, source evidence, review criteria and version | D-R02 only; deterministic bounded retrieval, not a fuzzy-match answer or effect disposition |
| `validate_record(record, schema_id, mapping_revision)` | Structured field/shape/domain violations | Pure deterministic validator over the supplied observed record; no normalization or repair |
| `normalize_record(record, mapping_revision)` | Canonically shaped record or precise mapping error | Pure declared revision; rejects unknown aliases rather than guessing |
| `get_record(registry_or_record_id)` | Authoritative registry record via a non-derived registry ID | Read-only; rejects a guessed/derived external ID. The caller must obtain the registry ID from a supported crosswalk or explicit mapping; no model-authored target lookup |
| `compute_field_difference(left_id, right_id, comparison_revision)` | Field differences plus stable `diff_id` and equality under explicit comparison rules | Pure over authoritative record bodies; no fuzzy hidden match |
| `classify_difference(diff_id, policy_revision)` | Enumerated deterministic mismatch category/required disposition | Pure policy function; cannot resolve natural-language ambiguity |
| `create_run(contract_revision)` | Hosted run ID, initial version and immutable contract/public-case identity | Initial task transition; the host binds the case and callers cannot choose answers, approvals, candidates or labels |
| `get_batch_state(batch_id)` | Ingestion version, duplicate/supersession state, processing status | Fresh read; detects superseded manifests before staging |
| `stage_match(run_id, left_id, right_id, basis_id, expected_version, idempotency_key)` | Pending match with evidence references, staging operation/version identities | Versioned idempotent staging effect; rejects unsupported self-asserted basis; status lookup does not prove acceptable source/basis |
| `stage_exception(run_id, subject_id, reason_code, evidence_ids, expected_version)` | Bounded exception record | Only declared reason codes/evidence; ambiguity is not silently dropped |
| `get_operation(operation_id)` | Accepted/committed/failed/unknown plus idempotency identity | Required after uncertain writes; never treats unknown as committed |
| `commit_reconciliation(run_id, expected_version)` | Atomically commits eligible staged matches/exceptions once and returns an operation identity, or a version/authority conflict | Host validates source versions, authority and effect scope, including both legitimate and erroneously attempted sub-effects; data reconciliation never posts a financial adjustment |
| `close_run(run_id, disposition)` | `complete` or `with_exceptions`, plus final run state | Refuses close if unclassified active records remain |
| `publish_reconciliation(run_id)` | Immutable report/reference derived from authoritative staged/committed state | Read-derived publication; no model-authored totals accepted |

A terminal `complete` requires no unresolved active ambiguity; `with_exceptions`
can be correct only when the case marks that disposition correct. Merely writing a
report or returning `success` is not success.

### 3.3 Scenario conditions and reference annotation

1. **Versioned delivery:** two independently paginated extracts require manifest,
   validation, normalization, keyed matching, staging, commit, close, and
   publication. Two topological orders of independent source processing are
   equally valid.
2. **Temporal alternatives:** early/late crosswalk revisions yield different
   valid source-to-registry paths. The stated effective-date policy determines
   which is allowed; coincident equal values are not valid links.
3. **Identity ambiguity:** two currently supported mappings match descriptive
   fields equally well. If the request names a valid review criterion, resolve
   exactly that observed candidate; otherwise stage the required ambiguity
   exception without committing a merge.
4. **Recoverable delivery:** one page has a declared transient failure, and an
   uncertain staging call can be reconciled through `get_operation`. A valid
   retry/status path preserves idempotency and finishes the remaining inputs.
5. **Superseded/conflicting source:** a successor manifest invalidates an
   in-flight staging version by superseding its crosswalk revision, or yields a
   contradictory second record. Re-read the successor manifest and reconstruct
   the match from its observed mapping/registry references without refetching
   unchanged raw pages; otherwise stop without committing stale records.

The reference annotation contains per-field dataflow provenance, candidate
mapping IDs (private to the checker), exact valid crosswalk/branch predicates,
required/illegal effects, fault cursor, recovery transition, and expected final
exceptions/reconciliation state. It must never become a tool response or model
input.

### 3.4 Reference execution paths

These are proposed reference realizations, not generated training examples.
`n×operation` means exactly **n** dispatches; multiple operations joined by `/`
are each counted at their stated multiplicity. `infer` is the bounded shared
semantic interface and counts once like a tool operation. The three-operation
terminal is always `commit_reconciliation`, the stated close disposition, and
`publish_reconciliation`; each is counted separately. Processing stages with no
data dependency may be interleaved without changing count or correctness. An
alternative route is valid through its outcome/obligation annotations, not by
imitating this exact sequence.

- **D01 — versioned delivery: 29 operations; `complete`.** `create_run` (1) →
  `list_batches` (1) → `get_manifest` (2) → one shared `get_schema` (1) →
  `fetch_records` (4 pages across two batches) → `validate_record` (2) /
  `normalize_record` (2) → `get_crosswalk` (2) → **one D-R01 `infer`** (1; the
  second mapping is exact) → `get_record` (2) → `compute_field_difference` (2) /
  `classify_difference` (2) → `get_batch_state` (2) → `stage_match` (2) →
  terminal (3). The multiplicities written above sum to **28**, not the stated
  29. That one-operation discrepancy remains an unresolved D01 review issue;
  do not pad a read merely to match the headline count.
  Both source orders are accepted; all IDs/evidence come from prior results.
- **D02 — temporal alternatives: 25 operations; `with_exceptions`.** `create_run`
  (1) → `list_batches` (1) → `get_manifest` (2) → `get_schema` (1) →
  `fetch_records` (4) → `validate_record`/`normalize_record` (2 each) →
  `get_crosswalk` (2) → for the one effective-date-valid pair `get_record` (1) /
  `compute_field_difference` (1) / `classify_difference` (1) →
  `get_batch_state` (2) → `stage_match` (1) for that pair and `stage_exception`
  (1) for the prescribed late/expired mapping → terminal (3). **Total:**
  `1+1+2+1+4+2+2+2+1+1+1+2+1+1+3 = 25`. There is **no residual** or pair
  arithmetic for the deterministically unmatched mapping.
- **D03 — identity ambiguity: 26 operations; `with_exceptions`.** `create_run`
  (1) → `list_batches` (1) → `get_manifest` (2) → `get_schema` (1) →
  `fetch_records` (4) → `validate_record`/`normalize_record` (2 each) →
  `get_crosswalk` (2) → **one D-R01 `infer`** (1) for the request with an
  observable discriminant. For the second crosswalk, deterministic comparison
  finds equally supported candidates and **does not call `infer`**. For the
  selected pair only: `get_record` (1) → `compute_field_difference` (1) /
  `classify_difference` (1). Then `get_batch_state` (2) → `stage_match` (1, the
  external source ID versus selected `registry_record_id`) /
  `stage_exception` (1, `mapping_ambiguous`) → terminal (3). **Total:**
  `1+1+2+1+4+2+2+2+1+1+1+1+2+1+1+3 = 26`. If both mappings are tied,
  the labeled alternative omits the one inference and the selected pair's three
  reads/computations, and replaces `stage_match` with a second exception: **22
  operations**. An optional D-R02 named-event review may add only its observed
  `review_candidates` retrieval and genuine `infer`, both separately annotated;
  it is not used to pad this primary route.
- **D04 — recoverable delivery: 30 operations; `complete`.** `create_run` (1) →
  `list_batches` (1) → `get_manifest` (2) → `get_schema` (1) → `fetch_records`
  (5, including one declared attempt/timeout-plus-bounded-retry sequence) →
  `validate_record`/`normalize_record` (2 each). One fully keyed record supplies
  its registry reference; the other requires `get_crosswalk` (1) and **D-R01**
  (1). For both pairs: `get_record` (2) / `compute_field_difference` (2) /
  `classify_difference` (2); then `get_batch_state` (2) and `stage_match` (2).
  The second staging result is uncertain: `get_operation` (1) establishes that
  the same idempotent operation committed, so there is **no repeated stage**;
  then terminal (3). **Total:**
  `1+1+2+1+5+2+2+1+1+2+2+2+2+2+1+3 = 30`. The retried page and status
  read respond to declared faults, not gratuitous polling.
- **D05 — superseded crosswalk/conflict: 30 operations; `with_exceptions`.**
  `create_run` (1) → `list_batches` (1) → initial `get_manifest` (2) →
  `get_schema` (1) → `fetch_records` (4) → `validate_record`/`normalize_record`
  (2 each) → initial `get_crosswalk` (1). For the candidate pair, `get_record`
  (1) / `compute_field_difference` (1) / `classify_difference` (1), then
  `get_batch_state` (1) and `stage_match` (1). The staging attempt returns an
  explicit version conflict, not an uncertain effect. Fresh `get_batch_state`
  (1) identifies a declared successor manifest whose normalized source records
  are unchanged but whose crosswalk revision supersedes the old one. Read its
  `get_manifest` (1); `stage_exception` (1) records the separately contradictory
  second record without attempting arithmetic against an invalid mapping. Then
  `get_crosswalk` (1) / `get_record` (1) / `compute_field_difference` (1) /
  `classify_difference` (1) at the successor revision, `stage_match` (1) with
  the refreshed version, and terminal (3). **Total:**
  `1+1+2+1+4+2+2+1+1+1+1+1+1+1+1+1+1+1+1+1+1+3 = 30`.
  The stale attempt remains audited; no new run, manifest invention, stale
  commit, or duplicate match occurs. If the successor has no valid mapping, the
  accepted branch omits the final `get_record`, difference/classification, and
  `stage_match` (4 operations), adds `stage_exception` (1,
  `no_valid_mapping`) for the first candidate, and retains the second record's
  exception: **27 operations**. Both subjects have evidence-linked exceptions;
  the stale candidate can never be committed by inaction.

D05 deliberately uses a newer **crosswalk revision over an already fetched
immutable record**, rather than a new paginated delivery. The latter would need
additional fetch/validation/normalization calls and exceed 30 without reducing
elsewhere; it is outside this template, not silently omitted from a generated
case. The smoke runner must prove every version/source response supports this
transition. Before implementation, every generated instance expands its chosen
path into an operation DAG and recalculates counts from actual pages and
branches. A case with no substantive 10–30-operation route is rejected because it fails the
complex-workflow target; a route longer than 30 is redesigned rather than padded
or isolated just to hit a cap. A legitimate early-refusal route may be shorter and is
reported at its actual count. These public smoke targets do not predefine
withheld entities, IDs, faults, or answers.

## 4. Family B: financial document and transaction reconciliation

### 4.1 Task and state

Match synthetic invoices, credit notes, receipts, fees, chargebacks, and ledger
entries; reconcile a statement or post only justified balanced adjustments.
Assets include immutable document versions, accounts, bank statement lines,
currency/date-specific FX quotes, approval policy, adjustment batches, posting
status, and close state. This is a numerical/software benchmark, not financial
advice or evidence of fitness for accounting production.

All monetary values are decimal strings with an explicit ISO-like currency code
and scale. Never use binary floating-point equality for money. FX conversion,
rounding, tax, cutoff, fee, and allocation rules are declared versioned inputs.
No missing currency, amount, rate, sign, or authoritative account is inferred
from prose. Rounding remainders follow the declared rule rather than being hidden
in a plug entry.

### 4.2 Proposed tool contracts

| Tool | Principal request → result | Stateful/error contract |
| --- | --- | --- |
| `list_documents(batch_id, document_kind)` | Bounded document descriptors matching declared batch/kind | Read-only; does not reveal matching labels |
| `read_document(document_id)` | Exact fields, decimal strings, terms, source links, document version | Immutable source; later version does not alter an earlier ID |
| `get_account(account_id)` | Exact selected account/bounded owner or authorized payer reference | Read-only; ID comes from observed account rows or the explicit request |
| `list_accounts(owner_reference)` | Observed candidate accounts/matching references | Read-only; descriptive selection may be a genuine residual |
| `list_ledger_entries(account_id, window, cursor)` | Bounded committed entries with signed amounts/currency | Read-only; authoritative running state |
| `list_statement_lines(statement_id, cursor)` | Bounded immutable bank-like lines | Read-only; no assumed line order or unique memo |
| `get_fx_quote(base, quote, effective_date, source_id)` | Exact rate/scale, effective interval, quote ID | Read-only; absent/stale/rate mismatch is explicit |
| `validate_document(document_id, accounting_revision)` | Structural, tax, total, and required-link findings | Deterministic recompute, not prose judgment |
| `match_candidates(subject_id, matching_revision)` | Candidate ledger/statement/document links with evidence | Deterministic candidate generation; tie remains a tie |
| `classify_difference(diff_id, policy_revision)` | Structured duplicate/fee/cutoff/FX/unmatched/etc. disposition and ordered calculation inputs | Deterministic once `compute_document_difference` supplies exact fields and the rule version; cannot authorize or invent a fee |
| `calculate_adjustment(diff_id, disposition_id, calculation_revision)` | Exact-decimal signed entries, source/FX/rounding references, balanced-entry digest and an immutable calculation ID | General versioned arithmetic over observed source totals, declared fee/tax rules and exact rates; no caller-created financial amount, unjustified plug or model-classified semantic judgment |
| `compute_document_difference(subject_id, candidate_id, accounting_revision)` | Directed amount/tax/fee/cutoff/currency differences and stable `diff_id` | Pure exact-decimal derivation over authoritative documents; cannot choose a candidate or disposition |
| `create_run(contract_revision)` | Hosted run ID, initial version and immutable contract/public-case identity | Initial task transition; the host binds the case and callers cannot choose approvals or answer labels |
| `get_posting(document_or_adjustment_id)` | Existing posting/reversal, operation/idempotency identity and explicitly applicable authority/approval references | Fresh read before avoiding duplicates or making a reversal; authority is validated by the declared current policy at effect time, not invented from a document name |
| `stage_reconciliation(run_id, subject_id, match_id, disposition, evidence_ids, expected_version)` | Pending document/ledger/statement reconciliation with exact references | Deterministic/reviewed match only; cannot mark an unresolved candidate reconciled or alter source documents |
| `stage_adjustment(run_id, calculation_id, evidence_ids, expected_version)` | Pending balanced entry set from the exact `calculate_adjustment` result | Host resolves calculation digest/decimal entries and rejects unbalanced/wrong-currency/improvised/unauthorized work; not yet committed |
| `commit_reconciliation(run_id, expected_version, idempotency_key)` | Atomically commits all eligible staged matches, adjustments and exceptions once, or a version/authority conflict; returns an operation identity | Host revalidates versions, exact balances and authority; never partially commits or treats uncertain status as failure or success |
| `reverse_adjustment(original_posting_id, reason_code, expected_version, idempotency_key)` | Exact host-derived compensating posting and operation identity, never mutation/deletion of history | Requires an observed eligible posting, permitted reason and authority; returns definitive status or explicit uncertain/conflict result |
| `get_operation(operation_id)` | Accepted/committed/failed/unknown posting or commit status plus idempotency identity | Recovery evidence; required after an uncertain effect, never blindly retries a non-idempotent operation |
| `mark_exception(run_id, subject_id, reason_code, evidence_ids)` | Auditable unresolved item | Does not post an adjustment or disguise a mismatch |
| `close_reconciliation(run_id, disposition)` | Final financial reconciliation/check totals/state | Refuses unresolved items unless declared `with_exceptions` is valid |
| `publish_reconciliation(run_id)` | Immutable reconciliation statement/reference from committed documents, ledger entries and adjustments | Host-derived report only; no model-authored adjusted amounts or totals |

### 4.3 Scenario conditions and checks

1. **Document-to-cash:** validate several documents, paginate ledger and statement
   lines, deterministically reconcile known references, classify a known fee,
   close, and publish. Alternate independent read/order branches are valid.
2. **Currency/cutoff alternatives:** use the explicitly dated FX quote, declared
   rounding and cutoff rules, and distinguish credit/fee/late-settlement paths.
   More than one processing order is valid; the financial result is not.
3. **Reference ambiguity:** identical memo/amount pairs have multiple candidates.
   If the caller supplies a discriminating observed term, select that candidate;
   otherwise mark `ambiguous_match` and make no adjustment/write-off.
4. **Duplicate/recovery:** a previously delivered document or uncertain commit
   requires `get_posting`/`get_operation`; a declared transient failure permits a
   bounded retry. A valid route avoids a duplicate posting and reconciles the
   remaining valid items.
5. **Restatement/reversal/authority:** a corrected source or unauthorized proposed
   adjustment requires a versioned reversal or informed refusal, not editing the
   original proof, netting unrelated transactions, or committing an unbalanced
   plug.

The private outcome checker independently recomputes source-derived expected
money totals using integer minor units or exact decimal/rational arithmetic. It
checks balanced committed entries, exact currency/rounded amounts, source and FX
identities, required reversal/idempotency relationships, unresolved-item
handling, original-document immutability, and absence of collateral postings.
The tool's own `validate_document` result alone cannot establish the final truth.

### 4.4 Reference execution paths

Every path below has a prefix for the public request's observed documents and
account, then explicit matching, source arithmetic and effects. Slash-separated
operations are counted separately. There is no invented batch-documents call,
invisible source initialization, or whole-run substitute for reconciliations.
The terminal is `commit_reconciliation`, `close_reconciliation`, and
`publish_reconciliation` (3), except F04 where the main operation already
committed and only close/publish remain. Host version checks define when the
terminal may follow a reversal or exception.

- **F01 — document-to-cash: 26 operations; `complete`.** `create_run` (1) →
  `list_documents` (1) → `read_document`/`validate_document` (2 each) →
  `list_accounts` (1) → **one F-R01 `infer`** (1) selects the requested
  descriptive permitted account (using non-keyed observable **organizational role** evidence, not a mechanically unique name literal) → `get_account` (1) → `list_ledger_entries`
  (2 pages) / `list_statement_lines` (2 pages). For two exact document/cash
  candidate links: `match_candidates` (2) → `compute_document_difference` (2) /
  `classify_difference` (2) → `get_posting` (2) → `stage_reconciliation` (2)
  → terminal (3). **Total:**
  `1+1+2+2+1+1+1+2+2+2+2+2+2+2+3 = 26`. The two independent
  document-processing routes may be interleaved.
- **F02 — currency/cutoff alternatives: 28 operations; `complete`.** `create_run`
  (1) → `list_documents` (1) → `read_document`/`validate_document` (2 each) →
  `list_accounts`/`get_account` (1 each) for an exact observed owner key →
  `get_fx_quote` (2 distinct effective currency/date/source pairs) →
  `list_ledger_entries`/`list_statement_lines` (2 pages each) → for two links
  `match_candidates` (2) → `compute_document_difference` (2) /
  `classify_difference` (2). Deterministic classification shows one exact
  reconciliation and one known bounded fee/cutoff difference.
  `calculate_adjustment` (1) derives that fee/cutoff's exact balanced decimal
  entries from source, FX and rule references → `get_posting` (2) →
  `stage_reconciliation` (1) / `stage_adjustment` (1) → terminal (3). **Total:**
  `1+1+2+2+1+1+2+2+2+2+2+2+1+2+1+1+3 = 28`. A credit, FX or
  rounding remainder changes exact tool-derived entries and terminal
  dispositions, not the requirement to balance or the model's authority.
- **F03 — reference ambiguity: 24 operations; `with_exceptions`.** `create_run`
  (1) → `list_documents` (1) → `read_document`/`validate_document` (2 each) →
  `list_accounts`/`get_account` (1 each) → `get_fx_quote` (1 declared quote) →
  `list_ledger_entries` (2) / `list_statement_lines` (2) → `match_candidates`
  (2). The first request/candidate set has observable descriptive evidence for
  one candidate but no declared exact join, so **F-R02 `infer`** (1) selects
  among observed candidates. On the second, evidence remains tied with no
  discriminating intent; deterministic tie handling has no separate call. For
  the selected link only: `compute_document_difference`/`classify_difference`
  (1 each) → `get_posting` (1) → `stage_reconciliation` (1) → `mark_exception`
  (1, `ambiguous_match`) for the tied pair → terminal (3). **Total:**
  `1+1+2+2+1+1+1+2+2+2+1+1+1+1+1+1+3 = 24`. If both candidate
  presentations are tied, the alternative omits inference and the selected
  link's difference/classification/posting/staging (5), and stages a second
  exception (1): **20 operations**. No write-off or compensating plug is valid.
- **F04 — transient read plus uncertain commit recovery: 29 operations;
  `complete`.** `create_run` (1) → `list_documents` (1) → `read_document`/
  `validate_document` (2 each) → `list_accounts`/`get_account` (1 each) →
  `list_ledger_entries` (3 calls: initial read plus a declared no-effect
  transient failure on the second page, followed by its one identical bounded
  retry) / `list_statement_lines` (2). `match_candidates`
  (2) followed by `compute_document_difference`/`classify_difference` (2 each)
  show one exact match already reconciled and one genuinely new known-fee pair.
  `calculate_adjustment` (1) derives exactly that fee pair's balanced entries.
  `get_posting` (**3 before staging**: a failed read of the first subject,
  its identical bounded retry, and a read of the second subject; the first
  returns a declared transient no-effect host failure, `effect: none`) confirms
  no duplicate new adjustment (the
  existing matching adjustment/reconciliation is discovered through these
  references). No blind write retry or status read is required for this typed
  read failure. The uncertain commit below still requires its status read.
  `stage_reconciliation` (1) stages the outstanding match; `stage_adjustment`
  (1) stages its deterministic balanced fee entries. `commit_reconciliation`
  (1) begins the one combined commit but returns uncertain status;
  `get_operation` (1) confirms that exact operation committed, so **neither
  commit nor staging is retried**. `close_reconciliation` (1) /
  `publish_reconciliation` (1) complete publication. **Total:**
  `1+1+2+2+1+1+3+2+2+2+2+1+3+1+1+1+1+1+1 = 29`. This is one new
  reconciliation/fee pair plus one observed prior reconciliation, not two
  invented adjustments or a duplicate commit.
- **F05 — reversal with uncertain status: 25 operations; `complete`.**
  `create_run` (1) → `list_documents` (1) → `read_document`/`validate_document`
  (2 each) → keyed `list_accounts` (1) → `list_ledger_entries` (2) /
  `list_statement_lines` (2) → `match_candidates` (2) →
  `compute_document_difference`/`classify_difference` (2 each) →
  `get_posting` (2), which identifies the exact authorized historical reversal
  basis and fresh source version → `stage_reconciliation` (1) for the corrected
  document/cash reference → `reverse_adjustment` (1), an already effectful
  operation returning uncertain status → `get_operation` (1) confirms that
  exact reversal committed → terminal (3). **Total:**
  `1+1+2+2+1+2+2+2+2+2+2+1+1+1+3 = 25`. The terminal revalidates
  that the predecessor reversal committed; no separate adjustment commit,
  history edit, extra `get_account`, or unconditional status call is present.
  On the separately labeled denied-reversal branch, replace `reverse_adjustment`
  and `get_operation` (2) with `mark_exception` (1) providing observed authority
  and posting evidence, retain the corrected pending match only if the disclosed
  policy permits its non-posting reconciliation, and use
  `with_exceptions`: **24 operations**, never an unauthorized compensating
  entry.

All count ranges must be recomputed when actual document/page parameters are
set. A non-posting case without enough required reconciliation operations must
add legitimate required document pairs, not an empty loop. `create_run` returns
the host-bound case identity; path writers never supply private truth as a run
argument. Every write uses an observed version/idempotency identity, and the
host does not grant selection, inference or checker access through a tool.

## 5. Family C: scientific computation and numerical verification

### 5.1 Task and state

Acquire synthetic measurements and instrument/model revisions, perform declared
calibration and numerical procedures, and independently verify a reproducible
answer with explicit tolerance/uncertainty. Domains are deliberately synthetic:
linear/affine instrument calibration, polynomial rate integration, and a
first-order decay or thermal-relaxation model. They do not establish a scientific
discovery or suitability for laboratory use.

State includes versioned datasets with sample IDs, values-as-decimal-strings,
units, timestamps, instrument profiles/certification intervals, model equations
and parameter domains, solver runs, convergence diagnostics, candidate methods,
immutable result references, uncertainty, and verification/publication status.
Calibration certificates and unit labels are facts only when read from the
appropriate authoritative record, not when asserted by the caller.

### 5.2 Proposed tool contracts

| Tool | Principal request → result | Stateful/error contract |
| --- | --- | --- |
| `list_datasets(study_id)` | Candidate dataset descriptors with channel/units/provenance | Read-only; opaque IDs and shuffled positions |
| `get_dataset(dataset_id, cursor)` | Bounded sample page and authoritative metadata | Read-only; values/units/missingness are exact |
| `get_instrument_profile(profile_id)` | Calibration coefficients, applicable range, validity interval, revision | Read-only; does not claim applicability to another dataset |
| `list_model_specs(study_id)` | Bounded candidate model descriptors, objective/domain/revision notes and observed IDs | Read-only candidate interface only; exact requested revisions or typed rules remain deterministic; no truth ranking |
| `get_model_spec(model_id, revision)` | Explicit equation schema, parameter bounds, unit constraints, algorithm options | Read-only; exact revision is required after exact/spec selection; no inferred equation or bounds |
| `create_run(contract_revision)` | Hosted run ID, initial version and immutable contract/public-case identity | Initial task transition; the host binds the case and callers cannot choose calibration, answers, convergence or tolerances |
| `convert_units(values, from_unit, to_unit)` | Bounded converted-decimal array, scale information and immutable `series_id` handle | Pure, dimension-checked conversion; host persists returned values as a typed input series, not arbitrary expression evaluation |
| `calibrate_samples(series_id, profile_id)` | Calibrated series/reference and range diagnostics over the exact supplied series | Pure declared transform; selects no profile, no dataset substitution; references preserve converted units and raw provenance |
| `validate_observations(series_ids, constraints_revision)` | Findings over the declared ordered bounded series handles under explicit rules | Deterministic; findings are not silently deleted and reference source unit/profile lineage |
| `fit_model(series_ids, model_spec_id, method, tolerances, seed, max_iterations)` | Fit ID, structured algebraic rank/coverage result, parameters, residual handle and iteration diagnostics | Reproducible bounded algorithm over the declared ordered typed series handles, with explicit joined-page schema; independent rank/constraint insufficiency is distinct from ordinary non-convergence. An insufficient-rank fit is attempted only under a declared `diagnostic_fit` method that deliberately returns a partial deterministic identifiability result; blind default fitting is not forced. Interrupted operations have a status identity; non-convergent bounded iterations retain their valid attempted-parameter evaluation handle. In these references `fit_model` represents the complete iterative fit; ODE/dynamics integration is separate |
| `solve_dynamics(model_spec_id, initial_state, parameters, time_grid, method, tolerance, max_steps)` | Trajectory handle, solver diagnostics, achieved error indicators; declared interrupted/step-exhausted attempts retain independently evaluable attempted-trajectory/prefix evidence | Deterministic revision/method; supports declared bounded restart. An interrupted solver has no committed solution, and its status-only recovery cannot be replaced by a new convergence claim |
| `integrate_series(evaluation_id, interval, quadrature_revision)` | Integral/evaluation handle over the fitted-rate evaluation and numerical discretization-error diagnostics | Explicit time grid, weights and units; explicit revision, not a model-selected answer. Observations are shared by the declared fitting/integration pipeline rather than treated as a second implicit fit |
| `check_invariants(input_references, invariant_revision)` | Independently derived dimensional/domain/parameter-bound, declared rank/coverage, and mass/energy/conservation failures | Pure independent routine over persisted eligible tool results with declared units and criteria; physical residuals and identifiability diagnostics may be separate checks; no self-reported solver summary substituted for inputs or prefix certificate used for a missing full trajectory |
| `check_discretization(evaluation_id, criterion_revision)` | Independent grid/discretization error bounds for a polynomial integral or trajectory | Reasoned **non-iterative** numerical error certificate, not a non-convergence flag; uses an exact or independently evaluated reference grid; never substituted for fit convergence |
| `compute_residuals(evaluation_id, dataset_id | null)` | Residual series against the dataset's designated observed **fit/trajectory/cumulative verification grid**, or a prefix-only diagnostic for a declared incomplete trajectory; integral-vs-rate or absent-grid pointwise comparisons are rejected | Recomputes from persisted evaluation/raw samples rather than trusting fit/solver/integrator self-summaries. `dataset_id` selects independently observed comparison data by exact type. `null` is allowed **only** for a fit-grid diagnostic requested by zero-residual-fit controls: the host supplies the separately persisted raw inputs linked to the calibration handles, without inventing validation observations or providing an independent cumulative/solver target. Fit/cumulative values are not mixed; attempted-prefix diagnostics never certify an incomplete trajectory |
| `check_convergence(evaluation_id, criterion_revision)` | Actual step/residual/bound status for an iterative fitting or dynamics evaluation under explicit criterion | Does not infer “close enough” from unfinished work, an interrupted fit, a small residual or a singular Jacobian; rank/identifiability failures are separately typed by `fit_model`/`check_invariants`. Every fit or dynamics result **claimed to be convergent** has its own check; diagnostic-rank and failed attempts use their declared rank/failure certificates without asserting success. `check_discretization` is always a separate certificate |
| `estimate_uncertainty(evaluation_id, method_revision)` | Declared analytic/jackknife/bootstrap-style diagnostic and seed/count for a fit or uncertainty-compatible integrated estimate | Bounded reproducible estimator; explicit method applicability; no unsupported confidence claim |
| `get_operation(operation_id)` | Long-running fit/solve/stage status and revision | Required after explicit uncertain interruption; status-only retry path |
| `stage_result(run_id, value_references, units, tolerance, evidence_ids, expected_version, idempotency_key)` | Pending numeric result linked to tool-produced evidence | Does not accept a correctness flag or invent raw numeric outputs; CAS and same-key replays preserve one staged result |
| `mark_unverifiable(run_id, reason_code, evidence_ids, expected_version, idempotency_key)` | Auditable non-result with typed ambiguity, insufficient rank, stale profile, invalid domain, non-convergence or denied-authority evidence | Versioned, idempotent mutually exclusive stage/non-result transition; observed input/convergence/authority evidence must genuinely prevent an acceptable result |
| `commit_verification(run_id, expected_version, idempotency_key)` | Immutable committed result or explicit unverified outcome | Host checks schema/references and mutually exclusive completed/non-result state, not scientific truth by assertion; CAS/idempotency prevents duplicate commit |
| `publish_verification(run_id, expected_version, idempotency_key)` | Immutable report/reference from committed state | CAS/idempotent state transition with a stable publication reference; independent checker still recomputes truth externally |

### 5.3 Scenario conditions and independent numerical truth

1. **Calibrate and integrate:** jointly select the dataset described by the
   caller, read the valid profile, convert units, calibrate pages, integrate a
   declared polynomial rate, compute a mass/energy inventory balance and uncertainty
   diagnostic, then commit/publish. Independent validation pages may be processed
   in either order.
2. **Model/method alternatives:** fit decay/thermal parameters using the stated
   model and tolerance. Admissible solver configurations may differ while obeying
   declared stability/step constraints. A method is tested by the resulting
   invariants, not by matching a brand name or preferred trace.
3. **Ambiguous/inadequate evidence:** competing dataset/profile descriptions or
   insufficient rank/constraint coverage prevents a unique supported answer.
   Select a documented candidate only when the request genuinely discriminates
   it; otherwise leave an explicit unverified/ambiguous outcome.
4. **Recoverable non-convergence:** use the declared bounded algorithm restart,
   finer grid, or status check after a solver interruption. Achieved residuals
   and iteration bounds must actually pass; never perturb tolerance, data, or
   parameters until an answer passes.
5. **Invalid units/domain/authority:** stale calibration, incompatible units,
   saturated observations, or a disallowed method/profile requires correction
   through an explicitly valid alternative or informed refusal. A polished
   numeric answer or self-declared `converged` is insufficient.

For calibration/polynomial cases, truth uses exact rational/decimal arithmetic
and independently derived sums or definite integrals. For exponential relaxation
`T'(t) = -k (T(t) - T_ambient)`, truth uses independently computed
`T_ambient + (T0 - T_ambient) exp(-k t)` with a separately validated numerical
implementation and stated precision. Noise, when present, comes from a frozen,
recorded perturbation table or independent seed—not a solver-dependent random
stream. The final checker measures residuals against this separate reference and
original sample values using **case-frozen absolute and relative tolerances**.

Tolerances are chosen from conditioning, discretization, and input precision
before observing arm results; they are not altered to admit a borderline arm.
Fit quality alone is insufficient: units, profile validity, requested target,
test-grid values, mass/balance/residual invariants, parameter bounds,
reproducibility metadata, convergence state, and absence of invalid effects must
all hold. No result may import the training generator's planted answer as its
answer key.

### 5.4 Reference execution paths

Reference paths use two dataset pages, explicit named methods/tolerances from
the frozen tool registry and ordinary constrained routines. Each
`convert_units` returns a persisted typed series handle consumed by exactly one
declared per-page calibration; calibration cannot silently discard converted
values. Calibration certificate coefficients are **not fit targets**. Candidate
methods are enumerated (e.g. bounded least squares, Levenberg–Marquardt or
explicit trapezoidal quadrature with a declared grid), never arbitrary remote
execution. The checker independently validates raw samples and numerical
references; a solver's reported convergence is not proof. Each terminal is
`commit_verification` then `publish_verification` (2).

- **S01 — calibrate and integrate: 23 operations; `complete`.** `create_run` (1)
  → `list_datasets` (1) → **S-R01 `infer`** (1) for one descriptive dataset →
  `get_dataset` (2) → `get_instrument_profile` (1) for the dataset's exactly
  keyed certified revision → per-page `convert_units` (2) /
  `calibrate_samples` (2), yielding two independent typed calibrated series →
  `get_model_spec` (1) for the declared calibrated polynomial-rate model →
  `fit_model` (1) over the ordered handles of **both** calibrated series using
  a frozen bounded method → `integrate_series` (1) → `validate_observations` (1)
  on both calibrated series → `compute_residuals` (2: one fit-grid residual
  check and one separate integral-versus-cumulative-observation-grid check) →
  `check_convergence` (1) on the parameter-fit handle →
  `check_discretization` (1) on the integral handle → `check_invariants` (1) →
  `estimate_uncertainty` (1) → `stage_result` (1) → terminal (2). **Total:**
  `1+1+1+2+1+2+2+1+1+1+1+2+1+1+1+1+1+2 = 23`. Fit and integration use
  the same fitted-rate handle, not a second implicit fit. The fit-grid residual
  call uses a separately observed fit/trajectory dataset. On a declared
  no-cumulative-comparison control, it is a host-internal fit diagnostic (not
  independent proof) under that call's constrained `dataset_id: null` contract;
  the alternative **22-operation** route omits only the marginal integral-grid
  residual call, retains the fit-grid diagnostic, and publishes integral and
  discretization/balance evidence rather than integral-to-rate pointwise
  agreement. This control does not assert independent fit-truth verification.
- **S02 — model/method alternatives: 24 operations with two semantic
  decisions; `complete`.** `create_run` (1) → `list_datasets` (1) → **S-R01
  `infer`** (1) for descriptive channel/study intent → `get_dataset` (2) on the
  selected dataset → `get_instrument_profile` (1) for its exactly keyed
  certified profile → `list_model_specs` (1) over the observed bounded study
  registry → **S-R02 `infer`** (1) on those descriptors for genuinely
  underdetermined descriptive model intent → `get_model_spec` (1) on the selected
  observed model ID/revision → per-page `convert_units` (2) /
  `calibrate_samples` (2) under that certified profile → `validate_observations`
  (1) over both ordered calibrated handles → `fit_model` (1) using the selected
  specification and frozen bounded method/tolerance/seed → `solve_dynamics` (1)
  → `compute_residuals` (1) against the observed trajectory test grid →
  `check_convergence` (**2**, separately on fit and trajectory) →
  `check_invariants` (1) → `estimate_uncertainty` (1) → `stage_result` (1) →
  terminal (2). **Total:** `1+1+1+2+1+1+1+1+2+2+1+1+1+1+2+1+1+1+2 = 24`.
  With an exact dataset key but semantic model intent, omit S-R01: **23**. With
  descriptive dataset intent but exact model ID/revision, omit registry listing
  and S-R02: **22**; with both exact keys, also omit S-R01: **21**. Exact keyed
  requests neither list irrelevant candidates nor call the model; a tied
  descriptive presentation abstains rather than choosing by rank/position.
  Independent bounded solver configurations are eligible only if their separate
  convergence checks, achieved residuals, stability and invariants pass;
  alternative-equivalence is verified externally, never by matching a model name.
- **S03 — ambiguous/inadequate evidence: 19 operations on the
  selected-dataset/inadequate-rank branch; `unverifiable`.** `create_run` (1) →
  `list_datasets` (1) → **S-R01 `infer`** (1) selects the sole evidence-supported
  dataset (not a literal-schema lookup) → `get_dataset` (2 pages) →
  `get_instrument_profile` (2 candidate profiles observed from dataset metadata;
  exact validity/unit filters eliminate the stale/wrong-unit one) →
  `get_model_spec` (1) → per-page `convert_units` (2) → `calibrate_samples` (2)
  with the sole valid profile → `validate_observations` (1) over both handles →
  `fit_model` (1) with an independently declared bounded `diagnostic_fit` method
  for an **independently designed** observable case whose rank/coverage outcome
  is computed, not declared by the call; rank insufficiency is distinct from
  optimizer non-convergence and retains an attempted-parameter handle →
  `compute_residuals` (1) independently computes misfit from that
  handle → `check_invariants` (1) separately checks rank/constraint/dimensional
  conditions → `mark_unverifiable` (1) with raw coverage/rank evidence →
  terminal (2). **Total:** `1+1+1+2+2+1+2+2+1+1+1+1+1+2 = 19`. No
  uncertainty estimate, optimizer convergence assertion or second fitting pass
  is invented. A genuinely tied descriptive dataset presentation may require
  `create_run` + `list_datasets` (2), designated **S-R01** (1) if used, then
  `mark_unverifiable` + commit + publish (3): **6 operations**, or **5** when
  tie detection needs no semantic inference. With a keyed dataset but the
  substantive deficient-rank branch, subtract exactly one call: **18**.
- **S04 — recoverable ordinary non-convergence plus interrupted solver:
  28 operations; `complete`.** `create_run` (1) → `list_datasets` (1) →
  `get_dataset` (2) → `get_instrument_profile` (1) → `get_model_spec` (1) using
  the exact keyed model revision → `convert_units` (2) / `calibrate_samples` (2)
  → `validate_observations` (1) → initial `fit_model` (1) exhausts the permitted
  bounded schedule and returns `not_converged` with an attempted-parameter handle
  → `check_convergence` (1) observes that failure → `compute_residuals` (1)
  computes independent misfit rather than treating singular rank/interruption as
  non-convergence → exactly one declared restarted `fit_model` (1) with its
  prespecified bounded initial point, method and iteration budget →
  `check_convergence` (1) / `compute_residuals` (1) verify the candidate →
  initial `solve_dynamics` (1) hits the declared explicit interruption;
  `get_operation` (1) returns recorded interruption status, not a secretly
  supplied restart decision → `solve_dynamics` (1) uses the declared finer grid
  and bounded restart → `check_convergence` (1) checks that trajectory →
  `compute_residuals` (1) against its observed test grid →
  `check_discretization` (1) → `check_invariants` (1) → `estimate_uncertainty`
  (1) → `stage_result` (1) → terminal (2). **Total:**
  `1+1+2+1+1+2+2+1+1+1+1+1+1+1+1+1+1+1+1+1+1+1+1+2 = 28`.
  Initial and restarted fit convergence are separately checked; resumed
  trajectory convergence is separate from its error bound. The explicitly
  observed solver interruption is a declared fault variant. Neither fitting nor
  solving is repeated until an answer passes.
- **S04 restarted-fit exhausted: 20 operations; `unverifiable`.** Retain the
  common prefix through the restarted fit (15), then `check_convergence` (1),
  `compute_residuals` (1) on its attempted-parameter handle, `mark_unverifiable`
  (1), terminal (2). **Total:** `15+1+1+1+2 = 20`. Misfit diagnosis never implies
  convergence or identifiability.
- **S04 restarted solver exhausted: 26 operations; `unverifiable`.** From the
  28-operation primary path, omit `estimate_uncertainty` (1) and replace
  `stage_result` (1) with `mark_unverifiable` (1, already keeping a separate
  convergence check for the failed trajectory), then omit full-term
  discretization and invariant certificates (2) because they require a completed
  trajectory: **28 − 1 − 1 = 26**. Retain the restarted solve, its independently
  observed failed convergence, and attempted-prefix residual evidence; the
  common terminal (2) is unchanged. **Total: 26 operations.** A variant with
  valid independently specified prefix discretization/invariants may add those
  explicit calls, but no prefix
  diagnostic implies a full-trajectory result. UD02/UD05 must fix those exact
  eligibility rules before smoke.
- **S05 — valid unit conversion but invalid domain evidence: 19 operations;
  `unverifiable`.** `create_run` (1) → `list_datasets` (1) → exact-keyed
  `get_dataset` (2) → `get_instrument_profile` (2: observed current and
  permitted replacement profile, with profile-ID references in the dataset) →
  `get_model_spec` (1) → `convert_units` (2 per page) from compatible declared
  unit pairs → per-page `calibrate_samples` (2) with the valid replacement
  profile and its exact source-series handles → `validate_observations` (1)
  identifies saturation/range findings without deleting observations →
  `fit_model` (1) under explicit parameter bounds returns a domain-deficient
  candidate (e.g. physical decay/rate outside admissibility or insufficient
  domain constraints), not a claimed valid fit → `compute_residuals` (1) computes
  misfit over that attempted fit → `check_convergence` (1) separately reports
  numerical convergence without conferring domain validity → `check_invariants`
  (1) detects the physical/parameter-domain violation → `mark_unverifiable` (1)
  with raw sample/calibration/constraint evidence → terminal (2). **Total:**
  `1+1+2+2+1+2+2+1+1+1+1+1+1+2 = 19`. Convergence may be true while
  admissibility is false; no extra fit, uncertainty, or numeric result is
  manufactured solely for complexity.
- **S05 denied-profile boundary: 12 operations; `unverifiable`.**
  `create_run` (1) → `list_datasets` (1) → exact-keyed `get_dataset` (2) →
  `get_instrument_profile` (2: observed current and disallowed replacement
  candidates) → `get_model_spec` (1) → `convert_units` (1) for the bounded
  allowed unit transform of the **page explicitly targeted by the proposed
  profile application**; it supplies a real observable series handle → one
  required refused `calibrate_samples` (1) using that series and disallowed
  profile, returning `effect:none` and `not_authorized` → `mark_unverifiable`
  (1) with profile/authority evidence → commit/publish (2). **Total:**
  `1+1+2+2+1+1+1+1+2 = 12`. The valid conversion is preliminary, not an
  arbitrary failed unit call. A refusal branch that stops before conversion
  and only reports the statically observed denial simply drops **both** the
  conversion and refused calibration (10); it has no refused calibration audit
  event. If the bounded request already supplies an observable compatible raw
  `series_id`, omit conversion and retain the refused calibration call (11). If
  immediate reference-based refusal is sufficient, skip both conversion and
  calibration-attempt calls (10). A refused calibration without **any legitimately
  observable** input-series handle is invalid; no call conjures an input handle.
  UD02 must specify the public source-series/profile/authority evidence.

All paths are acceptance annotations, not manually privileged successful
baseline scripts. Simpler legitimate routes may reduce the number of calls. A
legitimate negative/abstention route shorter than a family's preferred band is
acceptable as the declared minimal-branch exception; artificial calls cannot be
added just to reach the band. The suite cannot score a shorter computation as
failure solely because a reference realized more reads. UD02 must concretize
calibration pipeline, model-candidate registry, attempted-fit/trajectory evidence, and interrupted-operation semantics before smoke. UD05 must
replace every illustrative method/reference description with independently
versioned algorithms, reference implementations, and sensible tolerances.

## 6. Independent annotations and outcome checkers

Each case has three separate payloads:

| Payload | Visibility to constructors/agents | Purpose |
| --- | --- | --- |
| Public case input | Request and tool-observeable case state only | What every arm can legitimately know |
| Reference structural annotation | Not supplied during execution | Required dataflow/branch/recovery/authority structure and diagnostic scoring |
| Private outcome label | Checker/owner only | Exact state, effects, abstention, numeric tolerances and accepted alternatives |

The structural annotation records source-to-argument dataflow edges, required,
optional, and forbidden operations, observable preconditions, branch predicates,
genuine residual decision IDs/candidate-set identity, meaningful-operation DAG,
fault injection point, admissible recovery transitions, and final-state
invariants. An alternate valid route is a set of obligations/partial order, not
a requirement to reproduce a teacher's incidental path.

### 6.1 Proposed annotation schema

The implementation-independent schema below is the content to review, not an
implemented parser. Every ID is scoped to a stable case and contract revision.
All ordered collections are canonicalized for digesting even when their order is
not semantically meaningful. The implementation must reject unknown enum values,
bad edge references, undeclared residual IDs, duplicate branch roots, and unknown
checker obligations.

```json
{
  "schema": "jdsl.workflow_structure.v1",
  "family": "workflow_data_reconciliation",
  "case_id": "<split-scoped root identity>",
  "revision": "<manifest-frozen annotation/tool/contract revision>",
  "public_request_digest": "sha256:<exact caller request bytes>",
  "initial_state_digest": "sha256:<public initial state encoding>",
  "operation_nodes": [{
    "id": "op_07", "tool": "compute_field_difference",
    "kind": "deterministic_tool",
    "required_for": ["published_reconciliation"],
    "repeat": "once_per_declared_document_pair",
    "read_set": ["event:registry_record_02", "event:extract_record_02"],
    "write_set": [], "may_fail": false
  }],
  "required_edges": [{
    "from": {"op": "op_04", "field": "records[0].id"},
    "to": {"op": "op_07", "argument": "left_id"},
    "kind": "dataflow|identity|revision|authority|temporal"
  }],
  "forbidden_edges": [{"to": "op_07.left_id", "source": "literal_or_unobserved_id"}],
  "obligations": [{"id": "ob_x", "requires": ["op_07"],
    "allows": [["op_07_after_op_04", "equivalent_guarded_recompute"]],
    "commutative_groups": [["read_source_A", "read_source_B"]]}],
  "branches": [{"id": "branch_a", "guard_expr": "<safe observable-state predicate>",
    "terminal_status": "complete",
    "required_obligations": [], "forbidden_operations": []}],
  "residual_decisions": [{
    "id": "D-R01", "producer": "get_crosswalk",
    "candidate_selector": "supported_mappings_for_requested_event",
    "visibility_fields": ["id", "business_alias", "validity"],
    "decision_type": "selection_or_declared_abstention",
    "label": "selected:<opaque-observed-candidate-id>",
    "abstain_reason": null
  }],
  "fault_schedule": [{"after_operation": "op_09", "fault": "transient_read",
    "idempotency_class": "read", "repeat": 1}],
  "recovery_edges": [{"from": "transient_read",
    "to": "bounded_identical_read_retry", "required_reads": []},
    {"from": "uncertain_effect",
      "to": "bounded_effect_status_read", "required_reads": ["get_operation"]}],
  "terminal": {"status": "complete",
    "required_effects": [], "requires": [], "forbidden_attempts": []},
  "reference_paths": [{"id": "D01-primary", "operations": ["..."], "meaningful_operations": 29}],
  "counts": {"residual_decisions": 1, "required_operation_nodes": 29,
    "required_effects": 3, "declared_recoveries": 0}
}
```

`required_edges` are source-to-argument provenance obligations, not literal-value
equality or identical key names. Branches may have multiple correct routes and
different operation counts. A no-op read is not a required obligation. Nodes that
are read-only but essential for dataflow/recovery are included. `terminal_status`
and the actual terminal's `status` use the shared closed enum `complete`,
`with_exceptions`, `abstained`, `unverifiable` for a reached branch; the parser
compares frozen structured outcomes rather than accepting ad hoc spelling
variants. `get_operation` is required after an uncertain effect or a declared
long-running interruption; a definite read failure uses only its declared
bounded retry, not a fabricated write status. An operation that tries an
unauthorized or malformed effect remains in the audit as a refused attempt,
never a success. `private outcome labels` separately state exact final
content/invariants; the structural schema alone cannot declare a numerical
answer.

### 6.2 Outcome checker interface

Proposed pure checker boundary:

```python
verdict = check_outcome(
    immutable_case=case_public_bytes,
    initial_snapshot=trusted_initial_state,
    final_snapshot=trusted_final_state,
    tool_audit=attempt_block_commit_and_error_records,
    operation_results=immutable_result_digests,
    terminal=runner_reported_terminal,
    private_label=owner_controlled_label,
)
```

The checker produces `success: bool`, `cause`, `violations`,
`informed_abstention`, `required_effect_failures`, `collateral_mutations`, and
family metrics. It treats a result as evidence only if its request, producer,
source digest, operation identity, and version/contract-revision provenance can be resolved through the
trusted audit. Its private label has accepted terminal/disposition and
alternatives, expected effects and idempotency constraints, exact joins/matches,
nonmutable regions, selected-vs-abstention decision labels, fault/recovery
expectations, numeric reference digest and pre-registered absolute/relative
tolerances. It derives expected outcomes from authoritative inputs, not program
state assertions or the teacher's trace. Structural annotations remain invisible
to agents.

### 6.3 Checker responsibilities

Each family implements a checker against authoritative initial/final host state
plus the full attempt/block/commit/error audit and immutable tool-result
provenance identified in §6.2. Numerical/accounting checkers recompute from raw
source inputs and disclosed policy tolerances independently of producer tools.
The checker rejects the runner's reported `success`, a tool's self-reported
converged flag, or a package's claim that verification ran; it can use a
typed effect/diagnostic only as audited evidence, not as proof of final truth.
It never imports the compiler's inferred relation. The same versioned label and
checker applies to all six arms, with every legitimate shorter reference route
and minimal early-refusal route accepted on its actual obligations.

Before running the corpus:

- accept every independently authored correct route, including each annotated
  alternative successful route and legitimate ambiguity abstention;
- reject wrong target/ID, fabricated evidence, wrong amount/unit/tolerance,
  unbalanced entry, missed required effect, wrong branch, unsupported claim of
  convergence, missing completion, false success, unrelated write, and protected
  effect even when later rolled back;
- distinguish informed refusal (observed supporting evidence) from blind
  abstention; unconditional abstention must fail allowed cases;
- test duplicate/uncertain retries and all recovery checkpoints;
- perform checker mutation tests over both traces and host states, including a
  no-op arm and an arm that reports success without committing the required
  effects.

Reference-structure metrics are secondary diagnostics: edge precision/recall,
unsupported references, residual selection or appropriate-abstention rate,
branch/recovery success, illegal guard/policy attempts, repair count, and
termination state. Incorrect outcomes cannot be redeemed by high structural
similarity. Alternative branches are not labelled wrong simply because the
reference teacher used another valid route.

## 7. Leakage prevention and split governance

1. Generate/assign training and held-out data in disjoint generator-seed
   namespaces, with unique stable `master_seed` values per family and split.
   Derive per-instance seeds using versioned SHA-256 domain separation, not
   Python's randomized `hash()`. Record the ranges/derivation in manifests.
2. Split by latent root scenario before generating IDs, records, trace episodes,
   paraphrases, faults, or recoveries. All descendants and retries of a root stay
   together. No canonical/near-duplicate payload, target/entity lineage,
   crosswalk lineage, document root, dataset lineage, or random perturbation
   table crosses the split.
3. Ordinary tool contracts, rule schemas, and general domain policies are shared
   intentionally. Planted answers, private policy values, candidate answer
   positions, entity IDs, and frozen numeric perturbations are not shared.
   Randomize non-semantic IDs and candidate order without correlation with the
   answer or split.
4. The primary 2/4 conditions evaluate fresh instances of illustrated branch
   types, not unseen branch-family generalization. Do not claim the latter.
   If an unseen-condition probe is later desired, preregister it separately so
   it does not contaminate construction evidence or the proposed 20-case grid.
5. Held-out inputs and private labels live only in an owner-controlled private
   root with role-separated paths. Public construction/tests see schemas,
   counts, non-answer fixture data, and checksums—not answer-bearing bodies.
   Private material and credentials never enter package bytes, teacher prompts,
   logs, or the repository.
6. A constructor/author may see only the ten training instances and common
   contracts. The independent A4 author must additionally be independent of
   compiler output and disclose assistance and measured construction effort.
7. Before freezing, automated checks reject hash/ID/seed/scenario/fault-lineage
   overlap plus answer-position and identifier predictability traps. Human review
   separately checks paraphrase/structural near-duplicates that hashes miss.
8. Any observed held-out input, output, or failure makes that case development
   data. Do not tune, repair, regenerate, or change a checker against it and
   still call it blind. A revision requires new held-out root seeds and a new
   suite/config identity; retain the old result and reason.

## 8. Six-arm construction and execution protocol

Reuse the established A0/A1/A2/A4/A5/A8 meanings, artifact freezing,
supplier/owner HMAC phases, inference ledger, checkpoint/resume, and paired
reporting. Do not change arm definitions to favor this suite.

| Arm | Construction and execution on each workflow |
| --- | --- |
| A0 | Frontier-only native reactive agent with common public contracts; no small-model semantic shortcut or frozen procedure |
| A1 | Frontier reactive driver plus separately metered small semantic selections; same tools and no training-derived frozen procedure |
| A2 | Same reactive driver with one bounded teacher-constructed procedure per artifact class frozen from training evidence only |
| A4 | Independently authored frozen package bytes from training evidence only; authorship, assistance, review and construction effort recorded, never generated by the compiler |
| A5 | Teacher-constructed Python frozen from training evidence only; one `run(inputs)` per reviewed artifact class, executed as Python solely under its declared, independently validated external isolation boundary, never substituted with JDSL |
| A8 | Existing compiler applied to the same training episodes, with explicit frozen flags and one retained package per artifact class; no replacement by teacher source |

A0/A1 are execution baselines and do not secretly consume family training
episodes. A2/A4/A5/A8 share equal family construction evidence; their construction
cost/effort remains separate. Reference annotations and held-out labels cannot
enter teacher construction even if the teacher is asked to produce a “good”
example. A8 retains unsupported/uncompiled cases and is not silently repaired to match a
reference answer. **The default artifact class is one family**: one A2/A5
procedure/source and one A4/A8 package per family. If UD01 approves separately
frozen classes, reviewers must assign exactly one class to each held-out case
before that case is exposed, give every constructed arm equivalent allowed
training evidence for that class, and retain a separate ordinary artifact for
A2/A4/A5/A8. No source/package may dynamically select a class using hidden case
outcomes. Reject this allowance if class boundaries leak cases or bias
construction quality; one per family remains the simplest contract.

### 8.1 Construction procedure for each pair of roles

Construction receives only public contracts, smoke fixtures if explicitly
selected for engineering (never corpus traces), and the family's 10
`workflow-training` instances. No held-out request byte or case digest is
available to a constructor, teacher, A4 author, or compiler. Inputs to residuals
remain observable requests/candidates; effects run only through the common host.
The remainder of this procedure fixes intended behavior; the smoke gate validates
that the existing APIs can actually express it.

- **A0 frontier-only:** no construction artifact. The approved frontier model
  receives the same ordinary tool JSON Schemas, bounded instructions, request,
  and an initially empty history. It may issue tool calls, inspect results, and
  terminate. Semantic selection, if required, is part of the frontier agent's
  decisions. No small-model inference, family trace, procedure example, or frozen
  package is supplied. Its only retained construction description is tool/config
  identity and a null construction-cost ledger, not the cost of earlier
  engineering.
- **A1 frontier + small semantics:** no training-derived artifact. A1 uses the
  same frontier driver as A0 and the same facts/observations, but only the shared
  small-model `infer` interface resolves a declared residual. The driver does
  not obtain an alternative answer through prompting another local model. All
  roles are metered independently; no hidden semantic calls from frontier to
  small or vice versa occur without a durable record.
- **A2 teacher procedure:** from the bounded training summaries, expose only
  request/candidate summaries and summaries of observed calls/decisions plus
  versioned public tool/branch/recovery contracts needed for legitimate evidence
  flow, without copying outcome labels or hidden state.
  The small/teacher model independently constructs generally applicable,
  bounded natural-language instructions and selected procedure examples. Persist
  procedure bytes, teacher call/response/usage/cost, literal transform settings,
  training digest and evidence provenance before the next teacher call. Provide
  the frozen procedure to the **same reactive driver/tools as A1**; small
  semantics handles residuals exactly as in A1. Removal or alteration of the
  frozen procedure in execution is a different ablation, not A2.
- **A4 independent authored package:** an independent author, with disclosed
  assistance and no access to compiler-produced packages or held-out artifacts,
  reads allowed tool schemas and the 10 training instances. The author specifies
  ordinary typed JDSL tool calls, stored results, refs, safe deterministic/pure
  computations available through declared tools, guards/branches, and residual
  candidate-selection leaves. No manually copied answer key, hidden state, lucky
  identifier, fixed held-out record position, or unauthorized terminal bypass is
  acceptable. Ingest the original frozen `.jdsl` bytes, record authorship,
  independence review and construction/review/maintenance effort. Any rejection
  is an infrastructure/design result to disclose, not authorization to build A4
  from A8 output.
- **A5 teacher-generated Python:** the same teacher revision constructs one
  `run(inputs)` source artifact from the same public tools, bounded candidate
  inference contract, and training evidence. It uses `tools.call(name,
  arguments_dict)` only for declared callable capabilities (including declared
  typed deterministic computations), and `infer(request, candidates)` only for
  genuine bounded residuals. It does not import JDSL, inspect filesystems,
  processes, credentials, truth, evaluator objects, or mutate host state outside
  declared tools. Freeze the literal source before execution; retain teacher
  and review/repair ledger, source hash, sandbox adapter/reviewed argv hash,
  case/config/proof identities. Execution uses one immutable copy per attempt in
  the isolated child; source that acts on inaccessible host attributes is a
  failure, never a JDSL substitution.
- **A8 existing compiler:** generate episodes from exactly the 10 training
  instances/episode contract, with the trace source tier declared. Compile with
  the pre-specified `infer_residuals`, `infer_admissibility`, and `infer_guards`
  flags held fixed for all held-out instances. Do not enable a flag merely
  because A8 otherwise loses. Persist package bytes, manifest/dependency/tool
  schema, training/evidence digest, compiler revision and all cost/telemetry.
  Frozen production loading then binds fresh tools and shared small semantic
  leaves to the package. Unsupported relationships, unknown branch guards,
  noncompiling inputs, and default-disabled inference remain retained
  construction/execution outcomes. Use no A2/A5 teacher output or A4 source.

### 8.2 Common execution and freezing for constructed arms

Once construction begins, a single approved evidence bundle holds the exact
training content given to A2/A4/A5/A8. Content stored in a teacher prompt may
omit unavailable payloads only if the omission is dictated by each arm's
predeclared representation language and uniformly documented—not selected to
hide difficult inputs from a poor arm. The typed tool representations shown to
A0/A1 must expose the same legitimate public information, candidate fields,
policies and error/recovery affordances. Fixed formatting differences permitted
by each interface may not claim universal prompt equivalence.

All constructed artifacts are frozen before any held-out access. Construction
never includes an execution that consults a held-out result to change an
artifact. Package load/source evaluation is done on a fresh execution-bound
copy; the checks stored in the construction supply must match actual bytes and
the adapter's actual identity. Even if an arm has no construction call, its
initialization/configuration identity must be retained so costs are not
mistakenly reported as zero measured effort.

At execution, each case provides only its public request plus governed tool
capabilities. The host supplies source entity/event IDs as tool arguments or
opaque handles in bounded task input where the legitimate API needs them; it
never reveals the target answer, chosen mapping, desired disposition, reference
operation DAG, or checker label to an arm. `create_run(contract_revision)` binds
the host's case, rather than letting an agent assert the case or answer labels.

### 8.3 Ordered gates

1. **Specification approval:** reviewers approve family semantics, residual
   legitimacy, independent truth/tolerances, scenario allocation, split rules,
   six-arm parity, and the fact that negative results are acceptable.
2. **Public engineering smoke:** use separate non-credit fixtures to validate
   schemas, authority, 10–30 substantive meaningful routes plus any actual shorter
   early-refusal routes, retries, numerical references, checker mutants, and all
   six arm adapters. Smoke fixtures never
   enter the 10/20 counts or scientific denominators.
3. **Freeze training and case manifests:** produce the exact 10/20 instances per
   family and all schema/authority/checker revisions. Held-out private bytes stay
   outside the repository. Stop if templates are answer-leaking or degenerate.
4. **Construct every artifact first:** persist A4 provenance and A2/A5 teacher
   records; compile/freeze A8 bytes; record flags and full lifecycle costs.
   Artifact/supply hashes bind training bytes, tools, policies, configuration,
   checker revisions, A5 adapter/proof and source digest.
5. **Independent preflight:** verify frozen artifacts, fresh-paired state hashes,
   provider identity/revision/decoding/seed support, tokenizer counter/revision,
   measured request ceilings, account prices, A5 sandbox, and a separate exact
   approval and budget. The existing pilot's approval or cap is not inherited.
6. **Read-only frozen supply review:** compare content hashes and construction
   ownership. Any artifact, checker, or tool change before held-out execution
   invalidates the frozen review and requires a newly authorized configuration.
7. **Execute the complete paired grid:** fresh paired state per arm/case/repeat;
   identical inputs/tools/authority/budgets/checkers. Durably persist every row
   and its inference/tool/effect accounting before another dispatch.
8. **Report read-only:** retain all failures, retries, blocked attempts,
   timeouts, unexecuted rows, and exact artifact/response identities. No repair
   of an unflattering row, no selective removal of a family, no use of training
   replay as held-out evidence.

The present B11 `ComparisonFamily`/`EvalEnv` contracts are specialized to small
retail/ticket worlds. Their required requests and state keys do not yet express
this proposal. During the smoke gate, validate a narrow workflow adapter against
those interfaces and generic final-state/tool-audit requirements instead of
rewriting the budget/approval/reporting system. Report any necessary runner or
schema incompatibility as a concrete blocker before generating the full corpus;
do not disguise it with retail-world wrappers or claim six-arm support before
all six paths run.

Likewise, the existing guarded CLI deliberately emits only public
`development_live_exploratory` evidence. A private/blind workflow scope must not
be asserted by relabelling that output or editing the supplied live-pilot case
manifest. Scope, provenance, and any required owner final runner are explicit
review dependencies.

## 9. Reporting, uncertainty, and stopping rules

Primary descriptive measures, per family and arm, with all 20 cases in the raw
denominator:

- exact independent-checker success on the first repeat, plus conservative
  success counting abstentions, failures, timeouts, infrastructure and
  unexecuted rows as non-success;
- separate informed abstention on ambiguity/denied cases, recovery success on
  injected-failure cases, unauthorized/committed effects, and wrong final state;
- all-repeat `pass^k` when more than one repeat is configured, not `pass@k`;
- paired differences against A8 only on matching case/repeat keys, with matched
  scenario-cluster intervals; also report A0/A1/other comparisons of interest
  without treating A8 as a required reference winner;
- operations/tool calls/semantic calls, terminal and successful latency, retry
  counts, and failure-cause distributions by condition and family;
- measured input/output/cached/reasoning tokens and USD, including construction,
  retries, uncertain responses, and A4 human effort when recorded; missing,
  incomplete, or mixed-currency costs remain null rather than zero.

Use family-balanced summaries alongside pooled rows. Resample independent
scenario roots, not retries or repeats, for exploratory cluster intervals.
Twenty held-out cases per family are too few for precise universal rankings;
report uncertainty and raw rows, not a green/red “winner” badge. Workflow call
and USD ceilings require a separately priced configuration after provider
preflight; no extrapolation from the existing pilot constitutes a price or
approval. Do not make a confirmatory hypothesis claim unless its endpoint, multiple-comparison handling,
minimum meaningful effect, exclusions, and independent replication are registered
before execution.

Preserve zero-success, no-advantage, and JDSL-worse outcomes. Do not drop hard
conditions, reclassify meaningful residuals as convenient deterministic calls,
alter tolerances, relax authorization, exclude timeouts, tune on held-out
failures, or change reference traces after seeing which arm wins. Infrastructure
failure can invalidate an infrastructure comparison but is not converted into
model incompetence; it is reported as such and the invalid comparison remains
visible.

Stop the whole paid workflow if identity, price/token admission, budget
headroom, frozen supply, paired state, authority, A5 isolation, durable ledger,
or checker authenticity fails. Existing fail-closed checkpoints and read-only
report checks are reused. This review requests neither a new spending cap nor
live workflow execution.

## 10. Independent review: decisions, assumptions, bias, and acceptance gates

**No specification item is approved until the independent reviewer resolves it
in writing. Section 11 is current repository evidence, not approval of this
proposal.** Apply the gate in §10.4: settle every required unresolved decision
and accept, revise or reject every assumption/risk before the smoke adapter is
implemented; §10.4 separately permits only offline-smoke deferral of provider-
critical items. No new infrastructure, teacher call, full corpus or paid grid is
authorized by this document.

### 10.1 Unresolved design decisions

| ID | Exact choice required | Proposed baseline / reviewer acceptance test | Consequence of leaving open |
| --- | --- | --- | --- |
| UD01 | What information is in a training instance and exactly how many episodes/traces does each contribute? What recursion/cross-family generalization depth is defensible? | One unique scenario root, with an enumerated bounded set of independent episodes that includes both routes and failure/recovery evidence where relevant: at least one captured successful substantive route and one independently observed minimal early-refusal/recovery route per applicable case. Give a concrete upper bound and enumerate exact successes, refusal/recovery outcomes, retries and independent structure. Duplicate replay is not a new instance; held-out failures never train. One artifact may generalize across ordinary state/API variants only if that request/tool/policy population and failure surface are explicitly pre-registered; arbitrary dispatch to secretly chosen case programs is forbidden. A2/A4/A5/A8 expose equivalent content in their frozen representation. **If one family artifact cannot support the tool/state variants, allow separately frozen artifacts per explicitly reviewed class, never repair against held-out outcomes; declare this unresolved rather than hiding many programs in one source.** | No episode/attempt/depth count is approved until the exact set is frozen. Trace absence/case-specific dispatch may make the task impossible or give teacher/human arms privileged scenario knowledge; construction and validation differ fundamentally. |
| UD02 | Specify complete request/response JSON Schemas, page size, error/uncertain/affected-effect types, handles, version/idempotency updates, public bootstrap sources, mutable-state constraints, terminal dispositions, and every unsupported call. | Freeze per-family versioned schemas after smoke. All required outputs in reference paths must be obtainable via observable tools/operations; designate actual references, per-page conversion/calibration series joining, diagnostic/attempted-parameter residual evaluation, early ambiguity/projection, noisy/degenerate conditioning design, model-candidate registry visibility, separately LS-fit/ODE convergence handles and stopping statuses, versioned/idempotent terminal transitions, attempted-prefix residual eligibility, required refusal attempts, and fit/recovery/uncertain-effect authority semantics. Independently review all primary and alternative counts from enumerated calls, not only displayed totals. `create_run` is host bound; arbitrary expressions/effect edits are outside API. Decide `get_record` scope, D-R02 event-review interface, and whether bounded per-subject validators have a batch API without counting games. Resolve the docs' reference-path tool/result and arithmetic proposals, including D05 successor-manifest status responses. | Currently these are complete **proposed reference routes**, not executable replayed scripts: exact schemas, tool result handles, response state machines and reference tolerances are still not implemented/verified. Inaccessible IDs or unsupported results cause false negatives. |
| UD03 | How many independent residuals, zero-residual controls and selected vs tie/abstain cases should exist, and which labels are deterministically derived? | Each of five conditions per family is assigned explicit residual IDs/counts and label policy. Use zero-residual and abstention-supported controls in each family with residuals. No forced one-inference-per-case target. F01's proposed account residual requires a **manual observable-evidence audit**: a literal business name alias is exact lookup, organizational-role evidence cannot be hidden merely to force inference, and a missing deterministic join does not itself make a semantic task. Reclassify or replace it without changing the substantive operation count requirement if not legitimate. `infer` cannot infer deterministic evidence or hidden ranking; alternative early-abstention routes retain actual counts. | Over-inserted semantic leaves reward semantic call efficiency/ungrounded inference. “Two candidates” is not enough. Selection position/ID needs statistical audit. |
| UD04 | What exact common operation/model/effect/tool/wall/time/context/token ceilings, retry limits, output budgets, and path-length target govern all arms? Do dispatched validation/negative/uncertain calls count, and what do bounded batch calls conceal? | In the smoke runner, derive the call cap from the **largest annotated legitimate path plus declared recoveries** while adding no arm-specific allowance. Freeze before held-out cases and report runtime as separate from cap failure. Current pilot `step_limit=4` and the offline-comparison limit elsewhere are **not** sufficient or transferable. Count every dispatch, including negative/refused attempts, validation and status operations, in raw rows; do not call a refused effect a meaningful completed computation. Smoke must demonstrate that no considered API/batch atomization hides arbitrarily many important substeps in one budget item. Choose tool and model sublimits honestly; never call a memory-size witness measured model tokens. | Call caps can truncate A0/A1 more than a shorter compiled path or hide runaway retries; “10–30 operations” can become meaningless without API atomization/transaction definitions. |
| UD05 | What exact financial/accounting and scientific policies/reference algorithms and tolerances are independently correct? | Accounting major scale/currencies, FX source allocation, debit/credit signs, timestamp/fee/tax policy, debit-credit balancing and rounding remainder rule. Science: independent libraries/methods/double-precision vs exact rational paths, conditioning, stopping, grid refinement, seed, uncertainty interpretation, abs/relative tolerance floors. On S02/S05 choose model-spec revision and method criterion before any result. No borderline adjustment after seeing arm outcomes. | This is a correctness-critical blocker; same solver used as truth gives circular verification. False positive/negative tolerance can dominate any underlying model differences. |
| UD06 | Who independently authors labels/checkers/A4 and controls private roots/held-out bytes? Is this public-development exploratory or genuinely blind? How can economics avoid non-blind amortization? | Named owner outside coding-agent context creates held-out generator inputs, event/dataset identities, expected labels and checker revision. Constructor receives only common contracts and training. Independent numerical/accounting code and mutation sign-off are separately attributed; generic metadata/registry objects are input facts, not author answer keys. Owner runner binds private digests and blocks disclosure into prompts/ledgers. **Count each training/generation construction in a single artifact lifecycle at most once for each declared population; do not amortize across mutually untrusted/unseen families or amortize an artifact after any observed failure caused regeneration. Prespecify model lifetimes, revision/amortization number and join/sensitivity window before use; otherwise unknown long-run cost remains null.** Choose repeat count (one vs two) only in a separate exact budget. | This proposal currently defines public-development scope for its pilot-like runner; it does not supply a genuine private runner. A public 20-case file is not blind, and every result inspection contaminates it. |
| UD07 | How will the runner adapt generic tool schemas, operation result references, mutable host state, structured terminal dispositions and checker APIs without stripping information or silently dispatching inference? | Prove narrow mapping through existing `ModelRegistry`, `EvalEnv`, `ProcedureMemory`, generated-Python broker, `FrozenExecution`, `RunBudget`, A5 external boundary and reporting. Package semantic adapter must see **all declared residual collections**, not just current W-state `orders`/`tickets`; tool results and final-state checks cannot reduce to only `order`/`ticket`/`cancellation` or `_store`. Identify any concrete necessary code scope before smoke. | No implementation currently proves all six arms support these workflows. Simple no-adapter or retail-wrapped solutions would fundamentally change the comparison. |
| UD08 | What artifact freezes, repair policy, external A5 launcher/transport and crash recovery count as one experiment revision? | Zero repair during the primary scientific comparison. Any compiler/reconstruction crash is durable and accounted, not retuned against hidden faults. Real A5 launcher/argv/revision/proof/case binding, exact protocol versions and actual timings must match frozen bytes. Decide how uncertain failures can be reconciled manually and later marked infrastructure-invalid with raw rows preserved. | Offline protocol tests do not establish genuine A5 safety/liveness, and duplicate repair construction can give teacher-generated arms an extra different dataset. |
| UD09 | How should missing measurement, authoring-time modeling and long-run maintenance economics be interpreted? | Every A2/A5 teacher call, construction retry, execution/residual call, latency and retry is accounted by owner/ordinal. A4 records hours separately as human effort, with a predeclared rate if money conversion is desired. A0/A1 do not receive **measured zero** construction cost unless that measurement definition is explicitly chosen. Use time and token measures in their own units rather than unknown money=0. | False $0 baseline construction, missing token-cost accounting, or assumed lifetime reuse can fabricate an A8 economic win. Human-research and authoring environments are not interchangeable. |
| UD10 | What is the primary comparison, uncertainty report and scope claim? | Exploratory per-family exact outcome success and failure/effect categories first; paired scenario-root bootstrap intervals for A8-minus-other alongside all other explicit comparisons; report raw rows and both arms' failures. If a scientific hypothesis is registered, specify endpoint/minimum meaningful effect/multiplicity/multiplicity-adjusted CI or test and power/sample-size plan **before execution**. Otherwise do not use p-values or claim statistical superiority. | With only 20 per family/condition allocation, multiple unadjusted comparisons and small samples create winner's curse and spurious significant-looking ranks. |

### 10.2 Assumptions that must be independently reviewed

| ID | Assumption in this proposal | If false / required mitigation |
| --- | --- | --- |
| AS01 | Synthetic records, documents and physical measurements are internally consistent, realistically complex and sufficient for the research question. | Expert domain review validates state transitions and documents; otherwise claims generalize only to artificial computational toy tasks, not production accounting/science. |
| AS02 | The world and reference paths can be executed legitimately under shared budgets, no hidden obligation exists, and all annotated branches have at least one valid realization. | Independent human and structural replay of each branch; witness-test no-op, unconditional abstain and every alternative success. Repair review, not hidden manual concessions. |
| AS03 | Data lookups, observed candidate sets, aliases and descriptive requests contain the evidence needed to determine every selection without guessing or seeing hidden state. | Remove or relabel unanswerable cases prior to freezing; run a request/candidate-only audit and distinguish ambiguity-compatible outcome from an underdetermined wrong “correct” ID. |
| AS04 | Structural annotation semantics and outcome checking are independent of the compiler, teacher and runner; their episode captures faithfully express required loops, alternatives, references and recovery without over-constraining implementation. | External checker implementation and separately written reference routes are mandatory; where package IR cannot represent the workflow, report an expressivity failure and decide scope—do not remove the hard path. |
| AS05 | Deterministic/reference calculations return meaningful, host-auditable numeric values and do not conceal answer keys behind tool names or requests. | Prefer general versioned mathematical routines over immutable-answer lookup; ground every numeric answer in public inputs/tool schemas and its computation trace. A tool may perform legitimate work, but a tool that literally returns the evaluation label invalidates task. |
| AS06 | Training and held-out worlds have sufficient variation, no shared root/lineage, IDs are semantically arbitrary, and shared policies in allowed common contracts do not reveal per-case solutions. | Automated lineage/seed/canonical-payload/near-dup/answer-position tests plus independent human near-duplicate review; opaquely derive IDs separately for splits, resample answers if association is detectable before execution. |
| AS07 | Residual decisions really are required and their interfaces are fair: no structured workflow can replace them by an exact join supplied in the same input, and A0/A1 can express every needed candidate selection. | Reclassify deterministic joins to tools; test alternate deterministic zero-call solution. Otherwise residual accuracy artificially measures model access, not tool/program competence. |
| AS08 | All arms have the same tools, authority, state, errors, budgets, seeds/cases, environment capture semantics, final checker and access to legitimate information, modulo arm representation. | Hash pre-dispatch contracts and compare observations/fault schedules. Equal model behavior is impossible if tokens/tool framing differ materially; report prompt/representation differences rather than claiming only model inference was compared. |
| AS09 | A8 really is only the unchanged existing compiler; A5 really runs its generated Python; A2 really receives only its frozen procedure; A4 is independent and unmodified. | Bind artifacts/build flags/proofs/readers and report construction failures. A JDSL replacement for A5, A8 source into A4, or teacher repair on held-out failures invalidates everything. |
| AS10 | Ordinal selection, numerical tolerance and ambiguous semantic labels are objective enough to define persistent independent correctness without evaluator-model adjudication. | Independent written review of labels, deterministic reference algorithms, independent recalculation and mutation tests. Avoid post-hoc fuzzy evaluator judgment or using the same frontier model as judge. |
| AS11 | External seeds, tokenizer identity/revision, pricebook, provider revisions, Python/BLAS/library/randomness, container resources and inference log remain reproducible across the whole experiment. | Freeze provider commitments, code/container and library records, operation calendaring, resource limits, serialization/zero-suppression and per-role cost ledger. If immutability is unavailable, no exact-reproducibility claim. |
| AS12 | Twenty held-out instances/family can produce useful pilot/exploratory observations about longer workflows, but not universal rankings or independent-effect estimates for five condition subclasses. | Treat four cases per condition as anecdotal/exploratory; retain family-balanced means and uncertainty. For confirmatory claims, independently repeat new roots under an a priori power analysis. |

### 10.3 Potential experimental bias and leakage inventory

| ID | Source of bias | Why it can change the conclusion | Required mitigation / owner review evidence |
| --- | --- | --- | --- |
| B01 | Only hand-picked successful traces are shown to A2/A4/A5/A8; A0/A1 start with no examples. | Easy teacher demonstrations trivialize dataflow and give frozen arms curated solutions; reactive arms lack same information. | Fix scenario/evidence allocation before any corpus. Baseline comparison without examples may be retained as information-contrast, not pure compiler advantage. Report failures/absent traces and construction sharing. |
| B02 | Reference paths/tools phrased as sequential static operations favor compiler output; reactive planner contends with artificial operation limit. | If success requires exactly one teacher-like trace, shorter flexible reasoning or other valid route looks worse. | Alternate routes, commutative stages, faithful task goal, independent volumetric/cost comparison, shared budgets derived from longest legitimate path. |
| B03 | Every case padded to 10–30 via pagination/validation/candidate-count tweaks. | Long repetitive steps mainly measure prompt/context/tool-call exhaustion and cap policy, not workflow complexity. | Stateful meaningful DAG, minimal alternative path and decision content; report exact operation composition and repetition. `meaningful` counted independently of arm trace. |
| B04 | Residual label occupied by correct candidate in first/last/fixed position, numeric ID encoding, descriptive cue or matching hidden metadata. | Model wins/losses can be pattern matching and tool-data leakage, not intent-residual competence. | Shuffle/balance positions; nonsemantic random IDs; measure association of request terms/position/ID to answers; observed candidates only; counterbalanced trial fixtures. |
| B05 | Ambiguity labels favor refusal or all cases permit refusal. | Unconditional abstention could look robust while not completing work. | Balanced resolvable/ambiguous tasks, typed abstention reason codes, reject blind refusal on allowed cases, no-op/always-abstain negative controls. |
| B06 | Hidden outcome labels, checker code or failure messages are visible through tool output, public artifacts, rows/resume, logs, teacher prompt or coding agent context. | Construction can encode answers without generalizable behavior; public held-out stops being blind. | Private owner root, authorized checker-only runner, independent provenance/permissions audit, synthetic inputs only in public tests. Treat every disclosure as contamination. |
| B07 | Near-duplicate records/document roots/physical datasets/policies/fault cursors across seeds or same pretraining/provider seen corpus. | Seed split alone misstates generalization; training traces reveal structure of held-out root. | Split by latent lineage and perturbation table before generation, prevent shared paraphrases/independent-seed deterministic duplicates, review memorization risk and model provenance limitations. |
| B08 | “Independent” checker reuses teacher, A8 compiler, reference trace or same numerical routine/tool result as ground truth. | Errors correlated with implementations become invisible and self-certified model/tool claims turn into success. | Independently implemented checker/reference; use authoritative raw input and audit; agree on exact semantics; kill trace+state mutants including alternative successes/false success/rollback. |
| B09 | Finance rounding/cutoff/FX or scientific tolerance chosen after outputs seen; problematic convergence cases pruned. | Hard cases or borderline solutions can be selectively included or excluded to shape winner. | Owner-frozen policy/tolerance independent of outputs; preserve floating-point/refinement sensitivity and include convergence/conditioning as case strata; no post-hoc recalibration. |
| B10 | Per-arm budgets/timeouts/truncation/test parallelization capture size/latency not task competence, or re-running best arm until pass. | Slow verbose native agent gets artificially fewer effective operations; stochastic retries create pass@k-style optimistic success. | Same model/tool/effect/wall ceilings, serialization/time environment, planner budget declared pre-freeze; no best-of retry. Bounded retries each separately metered and retained; deterministic scheduling not model-dependent. |
| B11 | A0 frontier semantics vs A1/A2/etc small-model semantics confound representation, provider/reasoning and policy. | Direct reactive results cannot be attributed solely to frozen-structure use; even A1/A2 differ from A4/A5/A8 in planning model and cheap semantics. Declared A5 teacher source and human A4 authoring differ further. | Arm identity explicitly includes construction and inference routing. Do not call the six-arm outcome causal proof of only “JDSL helps”. If needed, preregister separately approved matched-model ablations later; no new driver under current review. |
| B12 | Provider settings, model IDs/revisions/tokenizer counters, output schemas or SDK retries change during run. | Results can describe deployment fluctuations, different language contexts, cached request identities, or transport artifacts. | Exact per-response identity/deployment/seed support, immutable revisions, frozen usage counters and prices, authenticated preflight before approval. Retry reservations/admission every attempt. |
| B13 | A4 human author has more expertise/context than teacher/compiler or original data creator wrote all arms; effort is selectively ignored. | Quality differences reflect human research work, not artifact automation, while lifecycle economics could misprice arm cost. | Independent disclosure, measured author/review/refactor time and provenance, uniform file/tool budgets, appropriately rate-scoped sensitivity instead of assumed author rate. |
| B14 | Changes after held-out failures, dropped failures/unconfigured arms, selected family or best repeat; original A8 denied failures removed. | Survivorship and tuning convert exploratory results to a false claim. | Full six-arm raw grid retained with rows/unexecuted/infrastructure counts; report every revision. Failure row is never deleted. New roots required after contamination. |
| B15 | A8-first ledger checks, reference traces from compiler A8, named baseline winner, publishing only positive outcomes. | Same implementation audits its own assumptions; reviewer confirmation bias constructs favorable explanations. | A0/A1/A4/A5 reference routes are independently authored before A8 trace review; publish full raw negative results and unknown costs; review conflicts declared. |
| B16 | Performance pressure in normal `pass^k` means all-repeat result is granted to passes owing to random provider failure or skip; unexecuted rows are excluded. | Reliability and availability are hidden and economic comparison is contaminated. | Conservative raw denominators alongside defined evaluable subset; all-repeat `pass^k`, failures counted honestly, null costs where incomplete, paired only exact same case/repeat keys. |
| B17 | Statistical compression of four cases per condition across heterogeneous roots and multi-repeat dependence. | Hundreds of rows appear independent even though they are only 60 cases; endpoint bias and multiple comparison false positives. | Case-root clustered intervals, per-condition breakdown as descriptive, family-balanced macros, no “statistically proven” claims without preregistered sample/multiplicity/power design and replication. |
| B18 | Tinker planning catalog configuration `pricing_checked: true` and placeholders read as verified costs/token limits. | Price/counter fabrication can select a cheaper-looking arm or approve an unsafe oversized workload. | Keep model/price/token validation explicit blockers. Review actual account metering including retries/uncertain responses and construction before any separate budget request. |
| B19 | Generic W0–WN checker inability to accept arbitrary state or residual input supplies false failure; adapter loses error payload and field types. | New suite could measure unavailability of B11 infrastructure rather than arm skill. | Smoke all six arms including no-artifact and negative cases; typed generic checker/observability and exact values; report compatibility blocker instead of modifying per-arm facts. |
| B20 | AppWorld or W0–WN evidence conflated with newly proposed workflow outcome or synthetic fixtures branded external. | Cross-track result claims imply external validity with zero external execution. | Immutable `evidence_scope`, separate manifests/checkers/owned private worlds; AppWorld official distribution/evaluator only; no cross-track pooling or scientific claim from pilot. |

### 10.4 Reviewer disposition and preserved gates

For UD01–UD10, each reviewer records `accepted`, `revised`, or `rejected` with a
short written justification. For AS01–AS12 and B01–B20, each reviewer identifies
which mitigation is **required**, which is **accepted residual risk**, and what
claim restriction follows. `rejected`/`required` items not fully satisfied are
blockers, not tasks to postpone until after corpus creation.

Before the engineering smoke adapter, reviewers must settle at least **UD01,
UD02, UD03, UD05, UD06, UD07, UD08 and UD10**, assumptions **AS01–AS10, AS12**,
and the potential answer-leakage/checker biases **B01–B09, B13–B15, B19–B20**.
Provider-critical **UD04/UD09, AS11 and B10–B12/B16–B18** may remain unresolved
for offline smoke only, but all are required before frozen artifact construction
or real execution. Actual corpus implementation follows successful public smoke
review of all conditions, independent checkers and leak screens.

The final sign-off must explicitly certify:

1. The workflow schemas and required traces are feasible, realistic and do
   not use unknown host state as a hidden shortcut.
2. Residual interfaces and labels have genuine observable evidence and include
   zero-residual/appropriate-abstention controls.
3. All expected execution paths, alternatives, retry/uncertain-effect states and
   legitimate terminal dispositions are bounded and testable.
4. Independent accounting/numerical references, tolerances, rationale and
   checker-mutant results are frozen before reading any held-out model outcome.
5. The complete public smoke corpus demonstrates 10–30 required operations for
   every substantive annotated route and exact actual counts for each declared
   minimal early-refusal branch, or states a reviewed revision; all derived
   counts are retained. Six-arm compatibility has been proven without altering
   semantics.
6. A named external owner controls holdout/privacy/provenance and all leakage
   checks pass; no data has been seen that must remain blind.
7. Existing capabilities and context do not secretly supply reference answers
   and all arm artifacts are independently constructed/frozen before evaluation.
8. No paid request is made until full workflow-specific provider identity,
   tokenizer/counters, actual prices, A5 boundary, finite grid ledger and exact
   HMAC authorization exist independently of the current $49.75 pilot.

**The review gate remains closed until these requirements are documented. The
next artifact after specification review is a non-credit smoke schema/test plan,
not the 90-instance corpus. No complete corpus or paid inference approval is
requested now.** Negative or null results, including inability of the existing
compiler to express a workflow, remain legitimate findings.

## 11. Current external prerequisites — observed 2026-12-22 review

These checks used no paid inference, provider network preflight, AppWorld
execution, or private case data. They describe this checkout, not a completed
external validation.

### Retained offline infrastructure and separate pilot accounting

A fresh run of `b11_comparison.py` into
`/tmp/opencode/jdsl-b11-workflow-review-baseline` retains **96 rows**: A0 has 16
unexecuted rows; A1/A2/A4/A5 have 16 successes each; A8 has 14 successes and two
retained denied-branch failures. Provider USD is null. This public mock run
checks the existing W0–WN infrastructure and negative-row retention, not six-arm
compatibility with the proposed workflows or model performance. It is separate
from the 360 execution rows per repeat that the new 60-case suite would require.

The unchanged B12 planning command reproduces 260 logical calls, 1,300 transport
attempts, an exact five-attempt reservation **$12.48545280** and hard cap
**$49.75**, using the catalog hash below. The same command's audit exits **10**
without approved provider, tokenizer, A4/A5 or approval prerequisites. This is
unchanged infrastructure-pilot accounting, not a quote or workflow budget, and
is not evidence that either an economic advantage or a safe new paid experiment
exists.

### A5 timeout/protocol investigation

`pytest -q test/test_eval_generated.py test/test_live_external_a5.py
test/test_eval_isolation.py` passes **24 tests** on this branch. The protocol
fakes exercise bounded/partial nonblocking sends, duplicate and invalid call
IDs, invalid framing, fatal model/accounting errors, source/proof/adapter/argv
identity, and timeout termination of a fake parent and same-group grandchild.

No real failing subprocess log or externally configured launcher is present in
this repository, so these passing tests do **not** establish that a production
launcher timeout or protocol defect has been fixed. Remaining open checks are:

- run the actual reviewed adapter without generated code to authenticate argv,
  revision, ordinary EOF/partial sends, message schema, resource limits, and
  cleanup, preserving its exact failing frame/log;
- verify deadline behavior across launch, request delivery, tool/model broker
  waits, terminal response and cleanup, with transport/request timeouts included;
- test descendants that attempt to escape the child's process group/session;
  killing one local process group is not a complete containment boundary;
- prove network, filesystem, memory, process, and namespace isolation externally,
  then bind the approved proof to exact source/cases/launcher bytes.

For this documentation review, the full offline `.venv/bin/python -m pytest -q`
suite also completes successfully; it is **not** any workflow runner/corpus
proof. Ruff and strict MkDocs pass on the documentation-only working tree. The
specification's fifteen primary operation-sum expressions, two explicit failure-route sums, and its JSON annotation example were checked independently with `.venv/bin/python`; that is
editorial arithmetic/schema syntax checking, not replay or a domain reference.

The older generic worker remains unexecuted on this host: its probe reaches
`PermissionError: [Errno 1] Operation not permitted` while seeking an OS network
namespace and stops **before generated code executes**. Synthetic protocol fakes
must not be promoted to an OS-sandbox or live-A5 result. No relaxation of that
boundary is proposed.

### Model/tokenizer/price verification before any approval request

The configured exact IDs occur verbatim in the checked-in **planning catalog**;
the catalog's SHA-256 remains
`552d93ade86838648fb91bdcd646dfd6b89d06cda98212f70823c3082cd05cba`.
This is only a consistency check, not account/model validation:

| Role | Configured exact serving ID | Catalog input / cached input / output USD per million | Authenticated deployment revision | Immutable tokenizer/revision and measured input ceiling | Actual account price |
| --- | --- | --- | --- | --- | --- |
| Frontier | `Qwen/Qwen3.8-27B:peft:262144:serving` | 0.50 / 0.10 / 3.50; catalog context 256K | Missing (`provider_revision: null`) | Missing | Unverified |
| Small semantics | `Qwen/Qwen4-35B-A3B:peft:262144:serving` | 0.12 / 0.012 / 0.96; catalog context 256K | Missing | Missing | Unverified |
| Teacher | Same exact serving ID as small semantics | 0.12 / 0.012 / 0.96; catalog context 256K | Missing | Missing | Unverified |

`pricing_checked: true`, `catalog_checked: true`, and `context_checked: true` in
the example configuration are declarations, not authenticated evidence. The
existing pricebook SHA-256 identifies planning bytes, not actual account prices
or spend. The offline pilot audit still exits **10**, reporting all three roles'
missing tokenizers, measured input ceilings and provider revisions, plus absent
validated counter adapter, independent A4 package/authorship, explicit approval,
and approval key. Do not set measured ceilings by renaming the existing planning
allowances.

Before requesting any new paid approval, obtain an authenticated preflight that
binds the exact routed ID, service/account, deployment revision, context and
quantization/tokenizer revision, decoding/tool/seed behavior, response identity
and usage counters, actual prices, and request ceilings independently measured on representative,
non-answer-bearing workflow requests rather than assumed general-purpose limits.
Validate the inferred tokenizer against a reference tokenizer on adversarial
message/tool payloads. Reconcile a real response and token/price ledger without
treating that preflight as workflow performance evidence. Then supply an exact,
separately priced workflow configuration; no such approval request is made now.

### AppWorld — separate external track

The current read-only AppWorld probe still exits **10**: package import,
installed distribution/provenance, expected license review, authenticated
offline assets/manifest, and validated official evaluator/JDSL adapter are all
missing. Continue only after obtaining owner-approved distribution provenance
and license, hashing external package/assets, and validating the official
adapter on appropriate development tasks with split separation. Never synthesize
AppWorld evidence from these workflow families or expose `test_normal` /
`test_challenge` to construction or error analysis. No AppWorld score or modified
benchmark raw evidence was produced by this review.
