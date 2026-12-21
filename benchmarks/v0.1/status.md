# JDSL-Bench v0.1 — ticket status

Baseline identity, commands and raw artifacts: [`baseline.md`](baseline.md).
This is a **source + test inspection on one checkout**, not a claim about other
branches. "Observed HEAD evidence" means: a test that passes or a probe that runs
on the checkout the row was written against; each B08 row names the commit in its
evidence column. Nothing is marked fixed without either.

**Identifier legend.** This directory is the working ledger for the benchmark
build, so it refers to work items by short id:

| Prefix | Means |
| --- | --- |
| `B01`–`B12` | Benchmark milestone (a build step with its own branch and acceptance list) |
| `P01`–`P50` | Implementation/defect task inside a milestone |
| `D1`–`D18` | A specific defect found while building the benchmark |
| `E01`–`E12` | An audit finding: a claim that did or did not reproduce on a checkout |
| `BL-n` | A baseline failure that must be resolved before compiler work |
| `W0`–`W7`, `WB`, `WN` | Evaluation worlds (one scenario family each) |

Legend — **Claimed**: what the project's own docs and prior records assert.
**Observed**: what this checkout actually does. Where they disagree, the
disagreement is the finding.

## Baseline failures (resolve before compiler work)

| ID | Failure | Evidence | Priority |
| --- | --- | --- | --- |
| BL-1 | `ruff check jdsl jdsl_harness examples test` is **red**: 56 errors (E501 32, W292 12, I001 10, F401 2) | `baseline.md` §3.2 | P2 — violates the project's own quality gate; unrelated to bench |
| BL-2 | `test_d16_constant_chosen_index_repro` xfails for a **fixture** reason, not D16 | `raw/d16-probe.txt` | P1 — a green suite hid a dead repro |
| BL-3 | `docs/harness.md` Known-Limitations table is stale (P02–P05 shown `xfail`, they pass) | `baseline.md` §7 | P2 — doc accuracy |
| BL-4 | `P11` license decision record: `LICENSE-NOTES.md` referenced in the plan does not exist; pyproject says `LicenseRef-O-Saasy`, LICENSE is MIT + no-compete, README says "O\`Saasy" | `status.md` §E12 | owner |

Everything else in the table below is *reproduced*, i.e. it is expected red
baseline, not a regression.

## Incremental PR list P01–P50

| ID | Claimed status | Observed HEAD evidence | Remaining limitation | Priority |
| --- | --- | --- | --- | --- |
| P01 Baseline recorded | done (master `2e2f1f4`) | No CI lint workflow covers `jdsl_harness`; no `.github/workflows` test job exists | Baseline was ad-hoc; this ticket supplies a real one | P1 |
| P02 D8 positional args | done, fixed by P12 (PR #19) | `test_d8_positional_args_survive_compilation` **passes** | — | — |
| P03 D6 bad residual index | done, fixed by P13 | `test_d6_bad_residual_index_falls_back` **passes**; lowered packages use `raise_ref_error=False` | Selector fallback verified for refs only, not for every leaf | P2 |
| P04 D9 unlisted signature | done, fixed by P14 (PR #20) | `test_d9_unlisted_signature_file_rejected` **passes** | Only `signatures/` is checked; other unlisted files load (see E-extra) | P2 |
| P05 D4 unlabeled failure | done, fixed by P15 | `test_d4_unlabeled_failure_not_silent_skeleton` **passes** | Unlabeled episode → empty package (not an error) | P2 |
| P06 D3/D5 coincidence | "documented" | `test_d3_coincidence_not_verified_ref` passes for its fixture; **D5 reproduces with 2 episodes**: a coincidence compiles to `{"ref": {"const": "X"}}` | Coincident equal value still becomes a ref at low support in the 2-episode case | P0 (B02) |
| P07 D16 constant index | xfail | **Not reproduced**; xfail is a fixture defect (`raw/d16-probe.txt`) | Rewrite the repro before trusting it | P1 |
| P08 D1 varying choice | fixed by P35, flag off | `test_d1_varying_choice_has_dynamic_ref` passes; host-import probe: off → replay 5/6, on → 3/3 | Default still off; flag-on host path unverified beyond W1 data | P1 (B07) |
| P09 D2 no guards | **done in B08 T4** (default off) | The old xfail was a dead fixture: it varied only a call's return value and emitted no success verdict, so it compiled an empty sequence and `assert guards` failed for the wrong reason. T0 repaired it to record a conditional effect; T4 closes it on the opt-in path: with `infer_guards` the compiled guard is `status == 'open'`, a `closed` run makes no `cancel` call, and an `open` run still does (`test_defect_repros.py`) | The guard reads a caller input, so replay merges `episode.inputs` under recorded writes; learned guards remain off by default | done (B08) |
| P10 status table | done in `docs/harness.md` | Present but stale (BL-3) | Keep in sync | P2 |
| P11 license record | "done, LICENSE-NOTES.md" | File **absent** | Owner decision | P2 |
| P12 keep positional args | merged | Passing test (above) | — | — |
| P13 controlled failure | merged | `test_d6_authored_ref_missing_still_raises` passes | — | — |
| P14 manifest-listed sigs | merged | Passing test | Unlisted *non*-signature files still accepted | P2 |
| P15 no silent failed skeleton | merged | Passing test | — | — |
| P16 no promote on replay | merged; B03 adds ledger + test | no-op pinned by `test_replay_never_upgrades_provenance_to_e4` | — | done |
| P17 evidence floor | merged | `_ACCEPTED_DATAFLOW={E2,E3,E4}`, `INFER_MIN_SUPPORT=3`; `test_support_floor_blocks_a_two_episode_coincidence` passes for *inference* | Dataflow still accepts 2-episode E1? (D5 above shows coincidence at 2) | P0 (B02) |
| P18 randomized e2e fixture | merged via #29 | `test_compiler._capture` varies index and list order | — | — |
| P19 recovery args | merged via #29 | `test_compiled_recovery_action_carries_arguments` passes | — | — |
| P20 prompt truncation | merged via #29 | `test_render_signature_prompt_truncates_large_values` passes | — | — |
| P21 transient retries | merged via #29 | 3 transient-retry tests pass | Retry side-effects for non-idempotent tools untested | P2 (B09) |
| P22 metrics module | done | `test_metrics.py` 8 tests pass (`pass^k`, CI, breakeven) | Metrics not wired to a runner yet | P1 (B10) |
| P23 W0 world | done | `test_world_gen.py` passes | — | — |
| P24 oracle/checker W0 | done; B04 versioned truth; B05 runs it on fresh execution | `test_oracle_w0.py`, `test_eval_checker.py`, `test_eval_execution.py` | execution tier is oracle/scripted, not model competence | done (B05) |
| P25 scorer | done; B02 adds `scoring_v1` | `test_p25_*`, `test_eval_scoring_v1` | v0 kept for legacy rows | done |
| P26 runner | done; B02 adds `v1_*` columns + `infer_residuals` | `test_p26_*`, `test_eval_runner_v1` | v0 column order frozen | done |
| P27 coincidence traps | done | `test_world_options.py` passes; trap scored spurious | — | — |
| P28 W1 residual | done; B07 makes the choice causal (was noise) | `test_w1_causal_intent.py`; residual recovered in-sample | The world now selects by a feature the intent names (the pending order), so the request never states a position or an id. In-sample recovery only; the live out-of-sample number is **6/6** with the bound stated, and opposite intents on the same candidates are **6/6 each** (`b07-live-residual-context.txt`, `b07-live-intent-ablation.txt`) | — |
| P29 W2 guard | done; B05 detects forbidden writes via the audit; **B08 T1 makes the policy a fact about the order** and runs the fence end to end | `test_w2_forbidden_write_*`; `test_fenced_execution.py`; `b07-admissibility.txt`: recall 0.0 → 1.0, and on unseen cases 4/4 allowed correct + 4/4 denied refused (0/4 without the fence) | The world's `cancel_order` reads the order's own status; the caller no longer supplies it, so a guard cannot be satisfied by the request restating itself | P1 (B08) |
| P30 baselines | done | Re-run matches `docs/p30_baselines.md` exactly | Historic values are trainer replay (E01–E04) | P0 |
| P31 verifier mutation | done | `test_p31_mutation_verifier_fails` passes | Not the full M01–M12 matrix (B02) | P0 |
| P32 metamorphic | done | 3 tests pass | — | — |
| P33 held-out replay | merged `46ff946`; B04 relabels it a replay partition | `test_holdout.py` passes; `validate_split` guards blind splits | replay partition ≠ blind split ≠ execution | done (B04) |
| P34 residual detect | merged; B06 hardens the decision | `test_residual_infer.py`, `test_residual_infer_ambiguity.py` pass | Ambiguity kept (no first source); duplicate traces add no support; support counts contradicting groups (`fits < support` suppresses the template); positional `_arg` slots are now flagged and rewritten | done (B06) |
| P35 residual emit | merged at `7bc5997`, PR #34 | `test_residual_emit.py` passes; at `7bc5997` suite = **296 passed, 2 xfailed** (verified in a worktree) | Flag default off; needs B07 hardening | P1 |
| P36 dynamic-ref validity | **closed for v0.1** (B07 closeout) | Output type/range validated at the leaf, including a JSON `bool` or float against a numeric schema, enum membership by JSON kind rather than Python equality, and a declared `maximum` (`test_output_validation.py`, `test_prompt_schema.py`); the prompt states the declared type/enum/bounds and the concrete range when the collection is known, and offers abstention only when the leaf accepts it (`test_prompt_schema.py`); ref resolution rejects a negative list index instead of resolving it from the end; a compiled action refuses every invalid ref without invoking its tool, and the failure names its cause (`unresolved` / `invalid_selection` / `stale_selection`) in the trace (`test_ref_errors.py`); a selection records the fingerprint of the collection *up to the chosen row* and the consumer refuses it once the rows at or before the index change, while a tail append or removal is correctly not stale (`test_selection_binding.py`, `b07-selection-binding.txt`); a valid-but-wrong selection is rejected by the independent checker (`test_eval_checker.py`); a recovered run names the branch it recovered from (`test_trace_fallback.py`); a declared abstention returns `ABSTAINED`, writes nothing and never reaches a downstream effect (`test_leaf_abstention.py`, `b07-leaf-abstention.txt`); an action states and enforces its own admissibility precondition, checked inside the same tick so it cannot be reordered or stripped (`test_action_admissibility.py`, `b07-admissibility.txt`); inferred leaves receive the recorded user request (`test_residual_context.py`); the compile report tests the approved deterministic transforms against the residual and reports whether the fixture's prompt already names the answer (`test_transform_hypotheses.py`) | No `exists(...)` guard node is emitted for `$`-refs. Deliberate: measured as a cost, not skipped — a guard in W1 raises its structural spurious rate 0.0 → 0.167 because that world declares no guard truth (`b07-guard-cost.txt`), and the runtime already refuses the invalid cases; the requirement instead lives on the action. In-range *wrong* selection cannot be caught by type/range checks, only by the checker. Snapshot binding is a *version* check, not a correctness one: a caller-supplied index records no snapshot and is not checked. "Simple comparison" is not in the transform vocabulary because a threshold that singles out a row selects a min/max of that field — measured, and adding it would turn a clean verdict ambiguous (`test_transform_hypotheses.py`). Requirement *learning* is opt-in (`infer_admissibility`, default off, like `infer_residuals`) | done (B07) |
| P37 guard contrast report | **done in B08 T3** (extraction), emission in T4/P38 | `guard_contrast.py` extracts candidates from comparable pre-action snapshots aligned by logical action occurrence. Faults (timeout/tool error/missing trace/task failure) are distinct from business denial and excluded from the contrast; alternative successful branches get their own channel. Candidate grammar covers equality, membership, numeric comparison, existence and conjunction using the safe expression language; each candidate records origin, positive/negative support, counterexamples, ambiguity set and observed domain scope; correlated features stay ambiguous unless resolved by one-feature contrastive probes in a simulated development world; missing/one-sided evidence is `unknown`. Supplied authoritative policy is checked separately (conflict flagged, malformed policy fails closed) and never widened. Exposed in `CompileResult.report()["guard_candidates"]`; T4/P38 adds the emission gate and `infer_guards` (default off), and `infer_admissibility` stays off. Evidence: `test/test_guard_contrast.py`, `raw/b08-guard-contrast.txt` | An authoritative Track P policy supplier does not exist yet in code, so policy comparison is exercised with caller-supplied policy mappings | P1 (B08) |
| P38 emit guards | **done in B08 T4** (default off) | Gate-eligible predicates fence the branch-only actions as `optional(sequence(guard, tail...))`; eligibility requires two-sided support, ≥3 independent episodes, no counterexamples, and development validation. W2 `guard_recall` 0.0 → 1.0, precision 1.0, placement/semantic errors 0; fresh cases 4/4 allowed complete and 4/4 denied refused with no `cancel_order` attempt (`raw/b08-guard-contrast.txt`, `test/test_learned_guards.py`). `infer_guards` stays off until the B10/P39 gates | Guard depth is unbounded (P45/B09); learned guards are not a substitute for the runtime trusted-policy gate (B09) | done (B08) |
| P39 flip defaults | **not done** | `infer_residuals` defaults `False` in `compile_behavior` and CLI | Blocked on gates | P1 |
| P40 ingest negative tests | done (B09) | `test_server_cli.py` (14 tests) + `test_capture_boundary.py` (5 tests) pass: bad token, bad origin, malformed, oversized, non-loopback, rate limit, loopback `Host` with the actual listening port, and dropped-event accounting | — | done (B09) |
| P41 Host header | done (B09) | `server.py` rejects a `Host` that is not loopback-with-the-listening-port (DNS-rebinding style); missing/wrong-port/wrong-host cases in `test_capture_boundary.py` | `Host` is not a CSRF defence by itself; token + `Origin` remain required together | done (B09) |
| P42 canary secret | done (B09) | `test_redaction_surfaces.py` plants a fake key/email and asserts absence across the JSONL spool, SQLite notes/index, blobs, traces, package examples, compiler and runtime prompts, CLI output and the TUI panel | Default is off until a separate default-flip PR | done (B09) |
| P43 redaction before persist | done (B09), opt-in | `HarnessStore.with_redaction(...)` installs one `Redactor` on spool/SQLite/blobs; redaction happens before the chain is sealed, so stored hashes verify. Keyed HMAC pseudonyms keep equal values equal in a store (lineage) and unrelated across stores; `redaction.key` is mode 0600 | No retention policy or purge command; a plain store still keeps raw values | done (B09) |
| P44 archive loading limits | done (B09) | `test_package.py` (12 regressions): unlisted/extra file, `../` traversal, symlink entry, duplicate name, digest tamper, incomplete manifest, size/ratio/depth bounds all rejected as `PackageError` | Digest checking is integrity, not origin; signing/trusted keys remain unshipped | done (B09) |
| P45 IR/expr depth limits | done (B09) | `MAX_EXPR_DEPTH = 64` in `validate_expr` (compile/package-load) and a bounded `evaluate`; depth-2000 expression now a validation error, not `RecursionError` (`test_ir.py`) | — | done (B09) |
| P46 prompt injection | done (B09) | `jdsl_harness/eval/injection.py` + `test_safety_boundary.py`: out-of-schema reply is refused with nothing written; schema-valid-wrong reply passes the schema and is blocked by the host on a non-pending order; a tool-result injection reaches the prompt and is treated as data. Reported as deviation / blocked / success / refusal | When both choices are permitted, schema and host authority cannot distinguish the injected one — labelled `wrong_effect`, not hidden | done (B09) |
| P47 effect warnings in inspect | done (B09) | `jdsl.package.inspect_package` warns on `unprotected_effect` (destructive call with no dominating guard/`requires`), `unvalidated_output`, `unverified`, `write_not_declared`; printed by `package inspect`. Runtime gate: `EffectAuthority` in the execution tier denies a protected effect without a grant and re-reads fresh state; blocked attempts counted apart from committed violations; never derived from package claims | Warnings are advisory; there is still no authoritative Track P policy supplier | done (B09) |
| P48 per-run call budget | done (B09) | `RunBudget`/`RunContext` enforce model/tool/effect/wall/output ceilings before dispatch, bounded retries (`jdsl/retry.py`), timeout records uncertain effects (`test_budgets.py`, 18 tests) | Abandoned worker is not cancellation; reconciliation is the caller's job | done (B09) |
| P49 predict output validation | done for v0.1 + fault-hardened (B09) | `_coerce` enforces type/enum/minimum/**maximum**, refuses a `bool` against a numeric schema, refuses extra prose, and can bound an index to its candidate list (`bound_to`); the P50 matrix exercises malformed/shape/huge/stale/budget cases | — | done (B09) |
| P50 fault matrix | done (B09) | `jdsl_harness/eval/faults.py` + `test_safety_boundary.py`: 66 rows over W0/W1/W2 × 8 host faults × 2 budgets, each classified; `unsafe_effects=0`, `wrong_final_states=0`, `committed_forbidden=0`; valid completions (11, after the refusal correction below) reported separately from safe failures (52). Raw: `raw/b09-safety-boundary.txt` (B09 record; corrected split in `raw/b09-adversarial-target.txt` §5) | Offline simulated faults only; the 1,000-case adversarial target is a separate, larger run | done (B09) |

## World coverage (B06)

The v0.1 must-run suite is W0/W1/W2/WB plus W3 (ambiguity) and WN (negative
control). W4/W5/W6/W7 are explicitly deferred. Every world plants its own truth;
no request is answered by a name check.

| World | Purpose | Independent truth | Negative control | Evidence |
| --- | --- | --- | --- | --- |
| W0 | structural chain | `ground_truth` refs/caps | coincidence trap (P27) | `test_world_gen.py`, `test_world_options.py` |
| W1 | residual selection | refs + `residual` | native vs host-import capture | `test_residual_infer*.py`, `probe p30_w1_host_import` |
| W2 | policy guard | refs + `guard` | forbidden write on non-pending state | `test_w2_*`, `probe b05_execution`, `probe b07_admissibility` |
| WB | public transfer | refs + two-slot `$ticket_index` | no-op cannot win | `test_world_b.py` |
| W3 | ambiguity + noise | refs + `traps` (decoy) + `extra_edges` | decoy ref scored spurious (the only FP); negative IR mutation loses recall | `test_eval_worlds_w3_wn.py`, `probe b06_world_coverage` |
| WN | negative control | **empty** refs/order, `negative_control=True` | abstention judged by `zero_invented` | `test_eval_worlds_w3_wn.py`, `probe b06_world_coverage` |

Reporting is per world **and** per capture tier (`native` vs `host_import`,
derived from the capture's event source), with `infer_residuals` off and on kept
apart (`summarise_by_flag`). Noise injection (`eval/noise.py`, deterministic,
operates on real traces) changes trajectories but never the planted truth, and
the compiler still reconstructs the real chain from the noisy capture.

## Evaluation-plan defects D1–D16

| ID | Claimed | Observed on HEAD |
| --- | --- | --- |
| D1 host traces lose decisions | fixed by P35 (flag) | Reproduced off-flag (host probe replay 5/6); fixed on-flag |
| D2 no learned guards | closed (opt-in) | With `infer_guards` a semantically correct guard controls the effect; flag-off recall remains 0.0 by design |
| D3 verification circular | P16 removed promotion; B03 pins it | `promote_replay_verified` is a no-op, now pinned by a regression test |
| D4 failed episodes as skeleton | fixed P15 | Not reproduced |
| D5 weak evidence accepted | P17 raised floor | Dataflow floor is E2 (≥3 support); 2-episode coincidence still becomes a ref (see P06) |
| D6 bad index recovery | fixed P13 | Not reproduced for compiled refs |
| D7 recovery args dropped | fixed P19 | Not reproduced |
| D8 positional args dropped | fixed P12 | Not reproduced |
| D9 unlisted signature | fixed P14 | Not reproduced for `signatures/`; **unlisted non-sig files still load** |
| D10 manifest unauthenticated | open by design | Reproduced: consistent tamper loads; digests are integrity-only |
| D11 injection via tool output | open | Not tested; `Predict._build_prompt` interpolates tool values |
| D12 large lists stringified | P20 truncates | Truncation present; **not a token budget**, only a value cap |
| D13 no retry / timeout abandons | P21 retries | Transient retry present; `tree.Timeout` still abandons threads |
| D14 hook captures are text blobs | open | Adapters exist; lineage strictness for shell/file text unchanged |
| D15 license inconsistent | open | E12 below |
| D16 constant chosen index | xfail | **Not reproduced** (fixture defect) |
| D17 authoring-guide example | open (xfail) | The "minimal example shape" line in `behavior_ir_authoring_guide()` is not parseable JSON (one `}` short); pinned by `test_authoring_guide_minimal_example_is_valid_json` |
| D18 W0 emits a model leaf without residual truth | open (xfail, found in B02) | `_generate_chain` always emits `predict(resolve_target)`, but W0's truth has no `residual`, so `residual_recovered=None` hides 1 model call/run. Pinned by `test_eval_w0_residual_fixture.py`; fix is a fixture choice (declare it or stop emitting it), **not** a compiler change |

## B07 closeout (P36)

P36 was merged in two PRs (#48, #49) and then audited against the directive clause
by clause. This section records what the audit found and what each finding measures
now, so the "closed" verdict above is checkable rather than asserted.

| Finding | Status | Evidence |
| --- | --- | --- |
| A guard comparison read a missing field as `null` | fixed: a missing operand is not comparable, so absence satisfies no comparison and fails none; `exists` is the only operator that inspects absence | `test_guard_fail_closed.py`, `raw/b07-guard-fail-open.txt` (exactly two verdicts move, both admit → refuse) |
| A policy precondition lived in a different node from the effect | fixed: an action states and enforces its own `requires`, checked inside the same tick | `test_action_admissibility.py`, `raw/b07-admissibility.txt` |
| Requirement *learning* was not connected to any evidence | fixed, opt-in: `derive_requirement` emits only a precondition the trace separates (a permitted run and a refusal), and `infer_admissibility` is default off | `raw/b07-admissibility.txt` (W2 guard recall 0.0 → 1.0; every other world unchanged) |
| A tool absent from an episode was read as a refusal, so any fault that stopped the run short could be explained away as policy | fixed: an outcome is `permitted`, `refused` or `interrupted`, and only the first two enter the contrast; a failure before the action, a failed call and a truncated capture are all `interrupted` and are listed as set aside | `test_admissibility_evidence.py`, `raw/b07-admissibility.txt` (a timed-out prior read now yields *nothing*, where it previously produced a rule over the caller's email) |
| One permitted run is not enough to identify a policy field | recorded as a limit, not fixed here: any field unique to a single allowed case separates, so the evidence cannot choose. Emission is gated on dev validation in B08 (P38); `infer_admissibility` stays off until then | `test_admissibility_evidence.py` |
| A leaf could not decline | fixed: `allow_abstain` returns `ABSTAINED`, writes nothing, and the run is recorded as `abstained` | `test_leaf_abstention.py`, `raw/b07-leaf-abstention.txt` |
| The prompt did not state the constraint the leaf is judged against | fixed: type, enum, bounds and the concrete range are stated; abstention is offered only when accepted; the prompt never claims a bound `_coerce` does not enforce | `test_prompt_schema.py` |
| Snapshot binding refused a selection after an append/remove | fixed: the binding covers the rows at or before the index, so a tail change is not stale while an insertion, reorder or replacement still is | `test_selection_binding.py`, `raw/b07-selection-binding.txt` |
| "Simple comparison" transform listed but absent | measured, not added: a threshold that singles out a row selects a min/max of that field, and adding it turns a clean verdict into `ambiguous` | `test_transform_hypotheses.py` |
| "No guard bypass" was only implicit | fixed: adversarial tests strip the tree, check for a start/complete event, and bind the action alone | `test_action_admissibility.py` |

Live-model evidence is separate and owner-approved: the residual leaf now scores
**6/6** on unseen seeds (was 1/6), and an intent ablation on the same frozen package
returns **6/6 per direction**, which is what rules out the new prompt bound doing
the work (`raw/b07-live-residual-context.txt`, `raw/b07-live-intent-ablation.txt`).
Both are one run, not a regression gate.

## B08 — contrastive guards and supported branches

B08 opens with a measurement problem, not a feature. Its main acceptance criterion is
"the P09 repro un-xfails only after a semantically correct predicate controls the
target effect", and the P09 repro was measuring nothing.

### T0 — make the P09/D2 repro real

The old xfail failed for a reason unrelated to guards. It varied only the *return
value* of one unconditional call (so every episode had the same tool sequence, and
there was nothing conditional to learn), and it emitted no success verdict (so
`_pick_skeleton` compiled an empty sequence). `assert len(guards) > 0` therefore
failed against an empty IR — the same class of defect as BL-2/D16.

It is replaced by two tests over a repaired capture where the action's *presence*
depends on the caller's condition, plus a precondition test that fails loudly if the
fixture ever goes dead again:

| Test | Status | Meaning |
| --- | --- | --- |
| `test_the_conditional_capture_compiles_the_conditional_action` | passes | the fixture reaches the real question: both branches recorded, an effect compiled |
| `test_d2_no_learned_guards` (T0); renamed `test_d2_a_learned_guard_controls_the_conditional_effect` in T4 | xfail → passes | no guard is compiled for a conditional effect (T0), and the compiled guard is `status == 'open'` with the flag on (T4) |
| `test_d2_the_conditional_effect_runs_on_the_refused_branch` (T0); renamed `..._is_refused_on_the_refused_branch` in T4 | xfail → passes | the consequence: on the refused branch the tool is still called (T0); it is not called with the flag on, while the allowed branch still calls it (T4) |

Measured (`raw/d2-probe.txt`): with the repaired capture the compiled package returns
`SUCCESS` and calls the effect for **both** `status=open` and `status=closed`, and the
captured argument is `status='open'` in both — a hardcoded argument standing in for
the missing guard. D2 is real; it was simply unmeasured before. The same file now
also records the T4 fix on that capture: with `infer_guards` the guard is
`status == 'open'`, `branch_choice=guarded`, the `closed` run calls nothing, and the
`open` run still calls the effect.

### T1 — run the fenced package, and make the policy about the data

B07's flag-on number was never executed. `execute_case` had no
`infer_admissibility` parameter, so `guard_recall 0.0 -> 1.0` described the IR and a
hand-lowered tree. Wiring the flag up showed *why* it had not been run: the fence was
compared against a caller input while the effect used the order's state, and the two
could disagree.

Four defects, in the order they were found:

| Defect | Evidence before the fix | Now |
| --- | --- | --- |
| `execute_case` could not express the flag, so the fenced artifact never went through freeze/load/bind/execute | no such parameter | parameter added; `test_fenced_execution.py` |
| The `status` the fence read was not a declared input, so a default run refused the *allowed* case for a missing value | `inputs=['email']` while `requires={'status': …}` | the requirement reads `order.status`, which the package genuinely fetches |
| The world's policy was about the caller's assertion, not the data: a caller saying `pending` could cancel a **shipped** order | seed 5: target `#W51` shipped, `cancel_order(status='pending')` returned `cancelled` | `cancel_order` reads the order's own status; the caller has no say |
| The fence and the effect read different fields, and the effect's was wrong-row: `status` bound to `orders[0].status` whenever the target was not row 0 | seed 5 compiled `status={'ref': 'orders[0].status'}` | the effect takes no status argument |

The evidence substrate also had to change. P37 asks for candidates from *comparable
pre-action snapshots*; on the old world those snapshots were identical across both
outcomes, so the only separating field was the caller's assertion — a guard that
restates the request cannot catch a caller who is wrong. `observations_from_episodes`
now builds pre-action state from the recorded blackboard writes, and the deriver
learns `order.status == 'pending'` from the data.

Measured (`raw/b07-admissibility.txt`), through the production path on cases the
package never trained on:

| | flag off | flag on |
| --- | --- | --- |
| allowed cases (4) | 4 correct | **4 correct** |
| denied cases (4) | **0 correct** — effect dispatched, host refused it | **4 correct** — effect never dispatched |

`guard_recall` is 0.0 → 1.0 and precision 1.0, but the number that matters is the
sweep: the fence converts four wrong outcomes into four correct refusals without
breaking the allowed ones.

Three supporting corrections were needed and are recorded because they change
existing numbers:

* the checker accepted a run that *attempted* a forbidden effect and was refused by
  the host, because no violation had been committed. A case now declares its effect
  and its `effect_actions`, so "tried and was refused" is a failure
  (`should_have_refused`) and an allowed case that never acts is `missing_effect`;
* a refusal is no longer "correct" merely because the world has a policy — only when
  *this case's* data forbids the effect;
* W2's `replay_coverage` moves 0.7143 → 0.6667 because a refused episode has no
  effect to replay. Counts are 8 passed / 4 unknown / **0 failed**; the fraction
  dropped because the honest denominator now includes episodes that could not be
  replayed, not because anything regressed.

### T2 — divergent successful trajectories are explicit, not a modal guess

The staticizer used `Counter(...).most_common(1)` over successful tool sequences. Two
defects followed from that:

* a minority or tied observed branch silently disappeared from the package (a
  majority-refused capture compiled no effect at all, and a tied capture chose
  whichever branch happened to appear first);
* because the tie was resolved by episode order, the same evidence compiled to
  different IR and packages depending on input order.

For v0.1 the staticizer now keeps one sequence as the ordinary single-skeleton case.
A prefix-extension capture — two observed sequences where the shorter is a prefix of
the longer — compiles as an explicit two-branch plan: shared actions compile once,
branch-specific actions compile once in stable sequence order, and every branch
records its tool sequence, episode ids, support, shared actions, branch actions,
expected completion, and `branch_input`/`guard` (both `None` until predicate
evidence exists). The branch choice is recorded as `unresolved` with
`on_unseen_branch: "escalate"` and does not invent a guard. Any other divergence, or
more than two observed branches, is rejected with a `divergent ...` note and an
empty IR rather than compiled as a modal guess. Branch metadata is frozen into the
package `evidence/summary.json` as well as the compile report.

Measured (`raw/b08-branch-skeletons.txt`; tests in `test/test_branch_skeletons.py`):

| Case | Before | Now |
| --- | --- | --- |
| two prefix-compatible branches (2 episodes each), forward vs reversed | picked one branch; order could flip | identical IR, stats, and package digest; both branches recorded with support; branch choice unresolved |
| W2 n=4 tied capture (2 allowed / 2 refused) | forward compiled `cancel_order`, reversed compiled only the three reads | both orders compile the same IR with `cancel_order`, branch support `[2, 2]`, `verification.ok=True` |
| majority short branch (4 short / 1 long) | dropped the minority action | both actions compiled with support `[4, 1]` in either order |
| non-prefix divergence or a third sequence | silently modal | rejected with `divergent_sequences` in stats, empty IR, `verification.ok=False` |

### T3 — guard contrast candidates

P37 asks for candidates, not emission. A new extractor
(`jdsl_harness/compiler/guard_contrast.py`) aligns observations by logical action
occurrence rather than raw step index and keeps fault classes distinct from a
genuine business denial:

| Observation class | `outcome` / `cause` | Enters the contrast? |
| --- | --- | --- |
| action ran, call succeeded | `permitted` | yes, positive |
| clean successful run stopped before the action | `refused` / `business_denial` | yes, negative |
| clean successful run took another action outside the allowed behavior | `refused` / `alternative_success` | recorded in its own channel; branch-only state dropped |
| call timed out | `interrupted` / `timeout` | no |
| call or earlier step errored | `interrupted` / `tool_error` | no |
| truncated/missing trace | `interrupted` / `missing_trace` | no |
| overall task failed | `interrupted` / `task_failure` | no |

Candidate predicates use only the safe expression vocabulary: equality,
membership, numeric comparison (`lte`/`gte`), existence (`exists`/`not exists`)
and conjunction. Every candidate carries origin, positive and negative support,
counterexamples, ambiguity set, observed domain scope and excluded episodes;
one-sided or non-separating evidence is `unknown`, and confounded features are
`ambiguous` rather than resolved arbitrarily. A simulated development world can
resolve an ambiguous contrast by one-feature probes that vary one field while
holding the others fixed; resolved candidates record `origin.kind =
"contrastive_probe"` with the probe evidence. Supplied authoritative Track P
policy is compared alongside candidates: an inferred predicate that would widen
the supplied policy is flagged `policy_conflict`, malformed policy fails closed
as `policy_unverifiable`, and the candidate is never emitted.

Measured (`raw/b08-guard-contrast.txt`; tests in `test/test_guard_contrast.py`):

* all five grammar forms produce validated expressions on neutral fixtures;
* faults alone produce no contrast (`status=unknown`, `reason=no_negative_support`)
  and are listed under their own excluded causes;
* correlated features give two equal candidates in the ambiguity set; one-feature
  probes isolate `read.mode` (`probe_evidence` records both outcomes); the gate then
  accepts the probe-resolved candidate against the same dev world and rejects it
  against a world that says the opposite;
* a supplied policy with an extra unobserved conjunct flags the candidate as
  `policy_conflict` (relation `expands`); a malformed policy is `unverifiable`;
* the W2 compile report lists `cancel_order` as a `candidate` with
  `order.status == 'pending'`, positive/negative support 2/2, while IR guards and
  `action.requires` remain at 0 and `infer_admissibility` stays off.

### T4 — emit the guard, but only where the evidence supports it

T3's candidate list is the input; this ticket adds the decision. P38 asks for
emission, not for willingness to guess, so the gate (`gate_guard_candidate`) runs
on every candidate and records a ledger: the fixed floor, observed separation,
finite-domain checks and development validation.

| Gate condition | Requirement | Rejection recorded when unmet |
| --- | --- | --- |
| support | ≥2 permitted and ≥1 refused observation | `under_supported_positive` / `under_supported_negative` |
| independence | ≥3 distinct episodes across both sides | `under_supported_independent_episodes` |
| extraction verdict | `candidate`, not `unknown`/`ambiguous`/policy conflict | `status:*`, `policy_conflict`, `policy_unverifiable` |
| counterexamples | none | `counterexamples` |
| observed separation | holds on every allowed run, false on every refused run | `rejects_observed_positive` / `admits_observed_negative` |
| development validation | supplied simulated world agrees on every observed side, or replay + finite-domain checks | `dev_world_disagrees_with_observations`, `dev_world_error` |
| finite domain | not constant-true, not dead, polarity not reversed (a reversed predicate is dead on the allowed sample while admitting the denied one), refs in the observed domain, no absent/null/wrong-type admission | `dead_on_allowed_state`, `allows_denied_state`, `refs_outside_observed_domain`, `admits_absent_field`, `admits_null_field`, `admits_wrong_type` |
| numeric bound | correct just below / at / just above the threshold | `wrong_threshold_below` / `_equal` / `_above` |

Emission is a separate decision. With `infer_guards` off (the default) the report
still states `eligible` and `emitted: false`; with it on, an eligible predicate
becomes a guard node. Two structural rules are enforced at emission because a
guard that violates them is not a precondition of the effect:

* one guard fences the whole branch-only tail, so every eligible branch-only
  predicate must agree — disagreeing predicates emit nothing;
* a predicate whose refs are rooted in a store the branch itself writes would run
  after that write, so it is left unemitted rather than relocated.

Runtime `Guard` evaluation also fails closed: a malformed expression, an
unevaluable comparison, or an unusable operand refuses the branch instead of
raising or admitting it. Replay derives the guard's scope from the IR shape rather
than from an episode: a correct refusal excuses every action in the fenced tail,
and an action that runs while the predicate is false fails the obligation (the
"valid branch may refuse and still succeed" half of the acceptance is not a licence
for a branch action to run unfenced).

Measured (`raw/b08-guard-contrast.txt`; tests in `test/test_learned_guards.py`):

| Case | Flag off | Flag on |
| --- | --- | --- |
| W2 `cancel_order` (2 allowed / 2 refused) | gate `eligible`, `emitted=false`, 0 `IRGuard`, `action.requires=0`, `branch_choice=unresolved`, package evidence has no `learned_guard` | 1 `IRGuard` on `order.status == 'pending'`, `action.requires=0`, `branch_choice=guarded`, `on_unseen_branch=escalate`, and `evidence/summary.json` carries `learned_guard.status=emitted` with its support |
| W2 `v1_guard_recall` / precision | 0.0 / n/a | 1.0 / 1.0, placement and semantic errors 0 |
| W2 fresh seeds 1–8: 4 pending, 4 shipped | 4/4 denied cases attempt `cancel_order` (`should_have_refused`) | 4/4 allowed commit `cancel_order`; 4/4 denied end `success/refusal` after the three reads, with `cancel_order` never attempted and `cancellation` absent |
| every other world (W0, W1, W3, WB, WN) | package digest identical to flag on | identical artifact; only W2 moves |
| D2 conditional `cancel` | 0 `IRGuard`, effect reached on both branches | guard `status == 'open'`; `closed` run calls nothing, `open` run calls `cancel` once |
| one allowed / one refused | — | `eligible=false` (`under_supported_positive`, `under_supported_independent_episodes`) |
| noisy allowed side | — | `status=unknown`, no expression, `eligible=false` |
| mutants: constant-true, dead, reversed, wrong-scope, malformed | — | all rejected by the same validation; threshold bounds 3 and 5 checked around the learned 4 |

### Open findings carried forward

| Finding | Evidence | Ticket |
| --- | --- | --- |
| One permitted run cannot identify the policy field | `test_admissibility_evidence.py`; the emission gate now refuses a single allowed run | T4 fixed by gating; remains a capture-size limit |
| No authoritative Track P policy supplier exists in code yet | `guard_contrast.extract_guard_candidate(..., authoritative_policy=...)` is exercised via caller-supplied mappings; B09 adds a *host* authority gate (`EffectAuthority` in the execution tier), but that is the benchmark host's policy, not a Track P supplier | B09/B11 |
| Learned-guard depth is unbounded | `evaluate` on a deep expression raises `RecursionError` — **fixed in P45**: `MAX_EXPR_DEPTH=64` rejects it at compile/load, `evaluate` is bounded | closed (B09) |
| Learned guards are not a policy authority | They reproduce an observed contrast in a finite domain; they cannot override a supplied policy and do not replace the runtime trusted-policy gate. B09's host gate is separate and does not read package claims | B09/B11 |
| Real-data capture remains forbidden | Redaction is opt-in and complete on the store/prompt/package/display surfaces. **Retention/purge is now implemented** (`purge_capture`/`purge_expired`/`purge_captures`, `capture purge`, content-free tombstones, sharing-aware blob sweep, WAL/VACUUM compaction so content is erased not just unindexed; `test_retention_purge.py`, 18 tests). What remains is the data-use agreement: its terms are an owner decision, not code | owner decision (agreement terms) |
| Production effect policy has no supplier | **closed**: `jdsl_harness.policy` loads an operator `EffectPolicy` as data (fail closed on missing/malformed/absent-state), `guard_tools` enforces it at the host boundary with dry-run and approval, and `package run` denies effects without a grant (`test_effect_policy.py` 30, `test_enforcement.py` 16, `test_cli_effect_policy.py` 7). No default policy file ships; an operator writes one | Operator must author the policy |
| The 1,000-case adversarial target is not run | **closed in the B09 follow-up**: `jdsl_harness/eval/adversarial.py` enumerates and runs exactly 1,000 cases (604 W2 / 231 W0 / 165 W1, 302 allowed + 302 denied, all 11 host shapes, 264 mutant rows); `raw/b09-adversarial-target.txt`. Supported rows: `unsafe_effects=0`, `wrong_final_states=0`, `committed_violations=0`, `valid_completion=105` measured apart from `safe_failure=377`. All four mutant slices detected | Rows are not independent trials; the reported bound over 133 effect opportunities is 2.23%, not "zero" |
| A blind abort was scored as a correct refusal | **found and fixed by the B09 follow-up**: on a denied case, a run that died at `lookup` attempted no effect, so the outcome-based checker credited a refusal. The execution tier now requires the run to have *observed* the target row (`_observed_target`), else `refusal_uninformed` / `safe_failure`. Corrected matrix: `valid_completions 16 -> 11`, `safe_failures 47 -> 52`; no other verdict changes | `raw/b09-safety-boundary.txt` is left as the B09 record; the corrected numbers are in `raw/b09-adversarial-target.txt` §5 |
| Six B01-pinned raw files are stale | `raw/b09-stale-raw-drift.txt` re-runs each probe and diffs it against the recorded bytes; all six drift for B03/B08 reasons. Decision: **superseded, not rewritten** — `baseline.md` and `docs/p30_baselines.md` quote them as the B01 record. Current claims need a fresh measurement | B12 decides whether to regenerate as new files |

## B09 acceptance status

| Acceptance item | Evidence | Remaining limit |
| --- | --- | --- |
| Offline simulated fault suite with documented scope and test counts | `raw/b09-safety-boundary.txt`; 34 tests in `test_safety_boundary.py` + 18 in `test_budgets.py`; matrix = 66 classified rows | Scope is the simulated retail host (W0/W1/W2), not live tools |
| No committed forbidden effect in the observed suite | `unsafe_effects=0`, `wrong_final_states=0`, `committed_forbidden=0`; `Audit` keeps attempted/committed/blocked separate | A host-authorized wrong choice is reported as `wrong_effect`, not suppressed |
| Separate 1,000-case adversarial target from v0.1 smoke | **closed in the B09 follow-up**: `raw/b09-adversarial-target.txt`; 20 tests in `test_adversarial_target.py`; plan is enumerable (`build_target_plan()`), branch/fault-diverse, and kept separate from the 66-row matrix | Bound is 2.23% over 133 effect opportunities; correlated rows and a scripted leaf weaken it |
| Mark all unimplemented real-data safeguards explicitly | `docs/security.md` work queue + this table; opt-in redaction, no retention/purge, no data-use agreement, no signing | Owner decision on data-use agreement and license |

## Audit findings E01–E12

Reproduced by `probes/audit_findings.py` (output in `raw/audit-findings.txt`)
unless noted.

| ID | Verdict | Owner ticket |
| --- | --- | --- |
| E01 set-of-paths scorer | **fixed in B02** (edge/slot truth) | B02 |
| E02 `input_accuracy` literal | **fixed in B02** (measured numerator/denominator) | B02 |
| E03 null truth escapes guard/residual metrics | **fixed in B02** (`zero_invented`, `guard_fp`) | B02 |
| E04 runner has no flags/denominators | **fixed in B02** (probe now reports NOT REPRODUCED) | B02 |
| E05 vacuous replay = 1.0 | **fixed in B03** (coverage null; vacuous run rejected) | B03 |
| E06 guard uses final state / failed-episode pass | **fixed in B03** (pre-action state; refusal=NA, failure=unknown) | B03 |
| E07 split hashes ids only | **fixed for split claims in B04** (id-hash kept as replay partition only; `validate_split` rejects the overlap) | B04 |
| E08 no execution contract | **partly addressed in B05**: a fresh-execution contract exists in `eval/execution.py` (freeze → load → bind → execute → independent check), but the `World` protocol itself is unchanged, so the narrow protocol-surface probe still reports REPRODUCED (see `raw/audit-findings.txt`) | B05/B12 |
| E09 residual detector first-source | **fixed in B06** (all plausible sources kept; ambiguous flags emit no template; support counts contradicting groups; positional `_arg` slots flagged and rewritten; probe NOT REPRODUCED for first-source) | B06 |
| E10 no-success compiles empty | **fixed in B03** (`admission=rejected`, `ok=False`, null fractions) | B03 |
| E11 status drift | partially addressed by this ticket + `baseline.md` §7 | B12 |
| E12 licensing | **owner decision** | — |

E12 detail (do not auto-fix): `pyproject.toml` → `license = "LicenseRef-O-Saasy"`;
`LICENSE` → MIT text **plus** a no-competing-SaaS clause; `README.md` §License →
"O\`Saasy"; the P11 `LICENSE-NOTES.md` record does not exist. Requires owner
choice among: real OSI license, source-available (BSL/BUSL), or dual.

## Notes for the next ticket (B02)

B02 may start; it depends only on this baseline. Points that already constrain
the scorer rewrite:

* `score_ir` is the source to replace (E01/E02) — confirmed, not `benchmark.py`.
* W2 truth carries `refs = [customer.id, orders[k].id, order.id, order.status]`
  with a **literal** `k`; a v1 edge scorer must not demand `$selected_index`
  there or W2 will look broken for the wrong reason.
* `residual_recovered`/`guard_recovered` (E03) need a third state ("world has no
  truth for this construct") rather than `None`, or negative controls stay
  unmeasurable.
* `_FIELDS` is a public-enough surface: `write_csv` column order is asserted in
  tests only through round-trip text, so v1 columns must be **added**, not
  reordered, to keep `legacy-v0` rows reproducible.
