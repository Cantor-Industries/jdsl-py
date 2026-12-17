# B01: pinned baseline (JDSL-Bench v0.1)

Recorded 2026-12-09. This file is the commit-specific baseline B01.2/B01.3 asks
for: exact commands, exit codes, timings, versions and the raw artifacts they
produced. Machine-readable rows live in `raw/`; the ticket inventory lives in
[`status.md`](status.md).

**No source, compiler or benchmark behavior was changed to produce this record.**
The only tree changes are this directory and the doc-accuracy commit described
in §6.

## 1. Checkout identity

| Field | Value |
| --- | --- |
| Branch | `d35-emit-residual` (local), tracking `origin/d35-emit-residual` |
| HEAD | `9f19841137c360d35fff6546ffe5866f1d610216` |
| HEAD tree | `088832c0d93e17b77257cd5dc48ec75bd913cc71` |
| `origin/master` (fetched) | `b3b129d0fc9e4d41f15a24f7117571bc1d052718` |
| `origin/master` tree | `088832c0d93e17b77257cd5dc48ec75bd913cc71` |
| Divergence | `origin/master` is **4 commits ahead** of HEAD; trees are identical |
| Working tree | clean apart from this directory (`git status --short` = `?? benchmarks/`) |
| Commits since `v0.6.4` | 59 (`git describe` → `v0.6.4-59-g9f19841`) |
| Commits on `origin/master` | 327 |

The four master-only commits are the merges of PR #34–#37 (P35 emit, gaming
example, provider endpoint, README). Because `HEAD^{tree} == origin/master^{tree}`,
the checkout is **content-identical** to `origin/master`; the baseline is valid
for both. `git rev-list --left-right --count origin/master...HEAD` = `4  0`.

## 2. Environment

| Item | Value |
| --- | --- |
| Interpreter | CPython 3.14.5 (`.venv`) |
| Platform | Linux 6.6.114.1-microsoft-standard-WSL2 x86_64, glibc 2.35 |
| uv | 0.11.19 |
| jdsl | 0.6.4 (editable) |
| openai / anthropic / mcp | 3.17.0 / 1.7.0 / 2.2.0 |
| typer / typesafe-sdk / python-dotenv | 0.27.2 / 0.7.2 / 1.2.3 |
| pytest / pytest-timeout / ruff | 9.1.1 / 2.4.0 / 0.16.8 |
| textual | 8.2.8 |
| mkdocs | 1.6.1 |
| `gh` CLI | **not installed** |
| Network | `api.github.com` reachable; `git fetch origin master` succeeded |

`python` is not on `PATH`; commands use `.venv/bin/python`. `uv run --no-sync`
resolves the same interpreter offline.

## 3. Test and lint gates

| Command | Exit | Time | Result |
| --- | --- | --- | --- |
| `.venv/bin/python -m pytest -q` | 0 | 74.2 s | `315 passed, 2 xfailed, 1 warning` |
| `.venv/bin/python -m pytest -o addopts="" -q` | 0 | 62.6 s | `315 passed, 2 xfailed, 1 warning` |
| `.venv/bin/python -m ruff check jdsl jdsl_harness examples test` | **1** | 0.06 s | **`Found 56 errors`** |
| `.venv/bin/python -m ruff check jdsl_harness` | 0 | — | `All checks passed!` |
| `.venv/bin/python -m mkdocs build --strict` | 0 | 5.0 s | clean (docs CI gate) |

### 3.1 The two xfails (both strict, no xpasses)

| Test | Reason string |
| --- | --- |
| `test/test_defect_repros.py::test_d16_constant_chosen_index_repro` | `D16 [suspected]: compiler test relies on fixed chosen index; randomizing should reveal weakness` |
| `test/test_defect_repros.py::test_d2_no_learned_guards` | `D2 [suspected]: episodes with conditional action compile without guard expression` |

> Historical baseline: D2's repro was repaired in B08 T0 and closed on the opt-in
> `infer_guards` path in T4; the test is now
> `test_d2_a_learned_guard_controls_the_conditional_effect` and passes. See
> `status.md` §B08.

Running them with `--runxfail` shows *why* they fail:

* **D2** fails on its real assertion (`assert 0 > 0`, no guard) — a valid repro.
* **D16** fails earlier, in the fixture, with
  `TypeError: Retail.list_orders() got an unexpected keyword argument 'customer_id'`
  (the fixture defines `list_orders(self, cid)`). Repaired signature alone still
  yields an **empty** IR, because the fixture emits no success verdict and
  `_pick_skeleton` (P15) only accepts `success is True`. So this xfail does not
  exercise the compiler at all. With the fixture repaired (signature + verdict),
  the compiled package emits `orders[$selected_index].id` and selects the right
  order at **both** fresh target positions (see `raw/d16-probe.txt`). **D16's
  stated suspicion is not reproduced on HEAD.** `status.md` records this.

### 3.2 Ruff is red on `master` (pre-existing)

56 errors, none in files this ticket touches:

| File | Errors |
| --- | --- |
| `jdsl/tui/templates.py` (18), `jdsl/package/proposal.py` (8), `jdsl/tui/screens.py` (5), `examples/author_behavior.py` (4) | E501, W292, I001, F401 |
| `test/*` (8 total), other `jdsl/*` (6) | mostly E501/W292/I001 |

Rule mix: 32×E501, 12×W292, 10×I001, 2×F401; 24 auto-fixable. Worst files were
last touched 2026-10-04 (`8c1d310`, `5869f88`), so this predates the P-series
work and is unrelated to the bench. `jdsl_harness/` — the tree the bench gates on
— is clean. **Not fixed here** (out of scope; would be unrelated churn). This is
recorded as a red baseline gate; see `status.md` §"Baseline failures".

## 4. Installed-wheel regression (PR #31)

Built from this source offline and installed into a clean venv with the test tree
deliberately unimportable:

```
uv build --offline                       # exit 0 → dist/jdsl-0.6.4-{whl,tar.gz}
uv venv /tmp/opencode/wheeltest --offline        # exit 0
uv pip install --offline … dist/jdsl-0.6.4-py3-none-any.whl   # exit 0
```

| Check | Result |
| --- | --- |
| `import jdsl, jdsl_harness.eval.{worlds,oracle,scripted,benchmark}, jdsl_harness.compiler` with `test` blocked | pass |
| `jdsl --help`, `importlib.metadata.version("jdsl")` | `0.6.4` |
| Full suite against the installed wheel (`copy test/`, `PYTHONPATH`, `-p no:cacheprovider`) | **`315 passed, 2 xfailed`** in 64.0 s |
| `run_benchmark([1], worlds=[w0,w1,w2,wb])` from the wheel | identical summary to source |

Collection first failed only because the wheel venv lacked optional `textual`
and the repo `examples/`; installing `textual` and copying `examples/` fixed
collection. That is an environment prerequisite of the *test suite*, not a
packaging defect (the wheel itself imports without either).

`dist/` is git-ignored, so the new `0.6.4` artifacts are not committed.

## 5. P30 re-run and capture-tier checks (B01.3)

Raw JSON in `raw/`. Every file is byte-identical across repeated runs (checked by
re-running each probe twice and comparing parsed JSON).

| Artifact | Probe | Result |
| --- | --- | --- |
| `raw/p30-legacy-v0.json` | `probes/p30_legacy_v0.py` | Reproduces `docs/p30_baselines.md` exactly: W0/W1/WB ref P/R 1.0, W1 residual 1.0, W2 guard 0.0, `replay_coverage` 1.0 everywhere |
| `raw/p30-infer-residuals-on.json` | `probes/p30_infer_residuals_on.py` | The v0 runner takes **no flags** (E04), so flag-on rows come from the direct API. IR is byte-identical to flag-off on W0/W2 (negative control); residual recovered on W1/WB |
| `raw/p30-w1-host-import.json` | `probes/p30_w1_host_import.py` | W1's native generator emits a `predict` decision; a host-style capture has none. Flag **off**: literal `orders[1].id`, replay **5/6**, `ok=False`. Flag **on**: `orders[$selected_index].id`, replay 3/3, `ok=True` |
| `raw/d16-probe.txt` | inline (see §3.1) | D16 fixture bug + non-reproduction |

**Stale raw files (B09 audit).** These six B01-pinned files no longer reproduce
byte-for-byte on later milestones: B03 replaced raw replay counters with the
obligation ledger, B08 T1 changed W2's policy normalisation and B08 T4 added the
`infer_guards` column. They are marked **superseded, not rewritten**, because
this section and `docs/p30_baselines.md` quote them as the B01 record.
`raw/b09-stale-raw-drift.txt` (from `probes/b09_stale_raw_drift.py`) re-runs each
probe and prints the exact diff, and every probe is deterministic. A current
claim about those numbers must come from a fresh measurement under the milestone
that changed them, not from edited history.

Key caveat for the legacy numbers: they are **in-sample trainer replay**, not
held-out execution. E01–E04 (below) mean the 1.0 precision/recall figures are
weaker evidence than they look; v0 rows are preserved, not re-interpreted.

## 6. Audit findings (E01–E10) reproduced

`probes/audit_findings.py` prints one line per finding. All ten reproduce:

| ID | Verdict | Observed on HEAD |
| --- | --- | --- |
| E01 | reproduced | Swapping the same three ref paths across consumer slots still scores precision/recall 1.0 |
| E02 | reproduced | `input_accuracy` is `1.0` even for an IR whose only input is a wrong constant; `spurious_rate` is ref-only |
| E03 | reproduced | A spurious guard+predict in W0 returns `None` (not penalized) because W0 truth has no guard/residual keys |
| E04 | reproduced | `run_benchmark(seeds, n_episodes, worlds)` has no flags; `_FIELDS` lacks `input_accuracy`; `summarise` has no per-cell denominators |
| E05 | reproduced | `replay_checks=0` → `replay_coverage=1.0`, `ok=True` |
| E06 | reproduced | Guard replay evaluates `ep.steps[-1].state_before` and auto-passes when `not ep.success` |
| E07 | reproduced | Identical payloads under `ep_0…ep_7` split into train `[0,1,3,4,5,6,7]` / held `[2]` |
| E08 | B06 regen still REPRODUCED | `World` protocol has no `reset`/`caller_input`/`check`/`bind_tools`; B05's execution contract lives in `eval/execution.py`, not the protocol |
| E09 | B06 regen NOT REPRODUCED | first-source selection removed (`paths[0]` gone) and ambiguous slots emit no template; positional `_arg*` slots are still skipped (B07) |
| E10 | reproduced | No-success compile → 0-child sequence + note; the loader *rejects* it (so it is not deployable today) |
| E-extra | reproduced | Unlisted file, path traversal and consistent digest tampering all **load**; `Predict._coerce` accepts `True` as an int and ignores `maximum` |

E11 (status drift) is this ticket + the §7 doc commit. E12 (licensing) is an
owner decision — see `status.md`.

## 7. Doc-accuracy changes (B01.5, separate commit)

Stale statements corrected to match HEAD, no licensing text touched:

* `jdsl_harness/compiler/verify.py` module docstring — said replay *promotes* to
  E4; P16 made `promote_replay_verified` a no-op.
* `docs/code/compiler.md` — E4 grade table row and "replay checks can promote
  provenance from E1/E2 to E4".
* `docs/harness.md` — Known-Limitations table still marked P02/P03/P04/P05 as
  `xfail`; they pass on HEAD. P07 noted as a fixture bug, not a compiler repro.
* `docs/p30_baselines.md` — **append only**: a B01 caveat section stating the
  numbers are in-sample trainer replay and are affected by E01–E04.

## 8. How to reproduce

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check jdsl jdsl_harness examples test   # red, pre-existing
.venv/bin/python benchmarks/v0.1/probes/audit_findings.py
for p in p30_legacy_v0 p30_infer_residuals_on p30_w1_host_import; do
  .venv/bin/python benchmarks/v0.1/probes/$p.py
done
```

All probes are offline and deterministic; none writes outside a temp dir.

## 9. B02 — structural recovery scorer v1

`eval/scoring_v1.py` is a new module; `eval/scorer.py` (v0) is untouched so
legacy rows stay reproducible. Nothing in `jdsl_harness/compiler/` changed.

### What v1 measures

The unit of scoring is an obligation, matched one-to-one, not a path string:

| Kind | Identity used for matching |
| --- | --- |
| edge | `(consumer_tool, consumer_occurrence, consumer_argument, source_path)` |
| input | the declared action slot that must carry a caller value |
| constant | a slot that must hold a literal; a ref here is an edge FP |
| capability | presence, dependency order, forbidden calls, final completion |
| guard | semantic predicate (allowed vs denied on a finite domain) **and** placement before the protected action |
| residual | signature presence, candidate-collection binding through the index, and downstream consumer binding |

Undefined is `None`, never `1.0`: no truth and no predictions gives
precision/recall `None` plus `zero_invented=True`; positive truth with no
predictions gives recall `0.0` and precision `None`, so an empty graph cannot win
by abstaining. `ref_spurious_rate` (refs only) and `structural_spurious_rate`
(all kinds) are separate. Every rate has a `*_denominator` sibling.

### Evidence

`probes/b02_scoring_v1.py` → `raw/b02-scoring-v1.txt`:

* **E01** swapped refs: v0 precision/recall stay `1.00/1.00`; v1 drops to
  `tp=0 fp=2 fn=2`.
* **E02** constant in an input slot: `input_tp=0 input_fn=1`, `accuracy=0.0`,
  `denominator=1` (was a literal 1.0).
* **E03** guard in a no-guard world: v0 `spurious_rate=0.000`; v1
  `guard_fp=1`, `structural_spurious_rate=0.167` while `ref_spurious_rate=0.0`.
* **E04** `run_benchmark` accepts `infer_residuals`; probe now prints
  `NOT REPRODUCED`. v0 columns are unchanged and are a prefix of the CSV header;
  `v1_*` columns are appended.
* W2 guard recall is `0.0` with `guard_denominator=1` — the D2 gap is unchanged.

`raw/p30-legacy-v0.json` was regenerated: all ten v0 fields per row and per
summary cell are byte-identical; only `v1_*` keys and `n_rows` were added.

### Findings raised, not fixed here

* **D18** — W0's teacher always emits `predict(resolve_target)` while W0's truth
  declares no residual, so `residual_recovered=None` hides one model call per
  run and v1 honestly reports `residual_fp=1` (hence W0's `0.167`). Pinned by
  `test_eval_w0_residual_fixture.py` (xfail). The fix is a fixture choice, not a
  compiler change, and is left to the owner.
* **D17** — the authoring guide's "minimal example shape" line is not parseable
  JSON (found while clearing lint debt in the B02-prep commit).

Rollback: revert the B02 commit; v0 scoring and the runner's v0 columns are
unaffected.

## 10. B03 — verification obligation ledger

`compiler/verify.py` no longer reduces verification to two counters. Each check
is an `Obligation(episode, phase, kind, node, consumer, source, expected,
observed, result)` with `result` in `pass / fail / unknown / not_applicable`.

### Fractions

For N applicable obligations (P+F+U; not-applicable excluded):

| Field | Formula | Zero denominator |
| --- | --- | --- |
| `checked_fraction` | (P+F)/N | `None` |
| `pass_fraction_checked` | P/(P+F) | `None` |
| `confirmed_fraction` | P/N | `None` |
| `replay_coverage` (legacy) | alias of `confirmed_fraction` | `None`, never 1.0 |

Verified arithmetic (`probes/b03_verification_ledger.py`): 20 pass + 80 unknown
gives checked `0.2`, pass-among-checked `1.0`, confirmed `0.2`; zero checks gives
`None` for all three.

### Admission (distinct from `ok`)

`rejected` (invalid/empty IR or a failed obligation) · `experimental` (valid, some
passes, unknowns remain) · `replay_supported` (every applicable obligation
observed and passed). None means executable or deployable.

`verification.ok` stays a conservative "not rejected": a clean W0 compile has no
failures but three *unknown* caller inputs, so it is `experimental` and `ok`, with
`replay_coverage` 0.667 rather than the old 1.0. That is the honest reading; the
old 1.0 came from a `1.0` fallback and from not replaying caller inputs at all.

### E05 / E06 / E10

* **E05** zero checks: `replay_coverage` is `None` and the run is `rejected`
  (`probe` reports NOT REPRODUCED).
* **E06** a guard is judged on the state *before* its protected action; a correct
  refusal is `not_applicable`; a failed episode with no branch evidence is
  `unknown`; a guard that controls no action and is false in a successful episode
  is `fail`.
* **E10** no successful episode: `admission=rejected`, `ok=False`, every fraction
  `null`; the manifest records it and the loader still rejects the empty tree.

### Compatibility

`replay_checks` / `replay_passed` / `problems` / `to_dict()` are retained (now
derived from the ledger); the manifest gains additive `admission`, `counts`,
`checked_fraction`, `pass_fraction_checked`, `confirmed_fraction`. Package
digests change only because `verification` content changed; this is an additive
manifest schema change, not a migration.

Rollback: revert the B03 commit; the old counters are reproducible from the
ledger if needed.

## 11. B04 — frozen datasets, split validation, and an independent checker

B04 makes the benchmark test *itself* before it is allowed to say anything about
the compiler. It is still the public development suite: nothing here is a blind
result.

### Splits are by group, not by row

`jdsl_harness/eval/split.py` keys a dataset by **normalized instance identity**
(tool sequence + non-target argument values), not by a random id. `validate_split`
rejects, before any compile:

* an identical payload under two ids across splits (E07);
* a paraphrase sharing a scenario identity;
* a group whose episodes straddle splits;
* **generator-seed reuse** (one seed = one planted instance);
* a **shared target/entity label** on both sides;
* a **held-out branch family** that straddles splits;
* a **checker-only answer key** in the compiler-visible payload.

`ValidationResult.raise_for_leaks()` is called by `datasets.build_manifest`, so a
leaky dataset cannot be frozen into a legitimate-looking manifest. A hash of the
episode id is kept (`split.id_hash_partition`) only as a **historical replay
partition**; it is not a split.

One honest correction: the reserved-field set initially included `verdict`, which
a real trace records in `episode.outcome` as the environment's own label. That
would have rejected **every** real episode; the set now holds answer keys only
(`expected_outcome`, `oracle_answer`, `hidden_truth`, `answer_key`, `checker`,
`target_value`). A test pins that a real W0 trace passes the gate.

### Truth labels and the checker

`jdsl_harness/eval/checker.py` gives every world a versioned `TruthLabel`
(`TRUTH_VERSION`) and an `OutcomeChecker` that reads only the final blackboard and
the action audit — never a compiled IR. It must pass the oracle's own run and kill
every mutant: wrong id, unapproved write, **incorrect amount**, missing completion,
collateral mutation, false success status, and missing target. Mutants include a
mutated trace (canonical hash changes) and a mutated package (wrong target is
rejected), not only mutated labels. A no-op may win a *denied* (refusal) case but
never an *allowed* one, across all four public worlds.

### Baselines and retained rows

`datasets.baseline_rows` runs the compiler plus three baselines — **no-op**,
**random**, and **adjacency** (replay the first success's tool sequence literally)
— and emits every `(baseline, world, seed)` cell with an explicit `outcome`
(`ok` / `failed_compile` / `error`) and cause. `ensure_complete` fails on a dropped
baseline or a missing cell, so rows are never silently discarded. On the public
suite (4 worlds × 3 seeds × 4 baselines = 48 rows): compiler mean ref-recall 1.0,
all three baselines 0.0 — the adjacency baseline copies constants, not refs, so it
is honestly a skeleton, not a competitor.

### Freezing

`datasets.build_manifest` records `config_hash`, `split_hash` (dataset content +
seeds + worlds + config) and `rows_hash` (order-independent). The run is
reproducible: the same config yields the same `rows_hash`.

### Public vs owner-final

`protocol.md` defines two pipelines. Public worlds (`w0/w1/w2/wb/w3/wn`) are
**development** evidence; `wb` was read by agents and is not blind.
`resolve_config` raises if a public world is declared `split="final"`. The
owner-final pipeline uses `private_world_template.md`, which describes an
independent world registered outside this repo — a template, not a public claim
that a visible world is blind.

### Evidence

`probes/b04_frozen_datasets.py` → `raw/b04-frozen-datasets.txt`; audit findings
regenerated (`E07` now NOT REPRODUCED for split claims).

## 12. B05 — fresh execution contract

Replay (`verify`) proves the compiled dataflow matches the recording. It cannot
prove the frozen artifact works on a case it never saw. B05 adds that second
question end to end, in `jdsl_harness/eval/execution.py`:

1. compile once, **freeze a real `.jdsl`** (`export_jdsl`);
2. **load through the production loader** (`load_package`: digests + structure);
3. **validate and bind** required capabilities to fresh simulated tools;
4. **execute with request inputs only**, in a new environment per
   `(arm, case, repeat)` that shares equivalent initial data but has independent
   mutable state;
5. judge with the independent B04 checker on final state, **action audit**, and
   completion signal.

The audit separates *attempted* calls from *committed* effects and from host
*denials*, so a forbidden write is caught even if the host rolls state back.

### Tier

`oracle/scripted`. The scripted model is scripted from the public request and the
actual candidate data (never the checker's hidden answer) and is also run with a
deliberately wrong but in-range index. A perfect scripted model measures **runtime
structure only** — it is not evidence of small-model competence.

### Acceptance (all reproduced in `probes/b05_execution.py`)

| Item | Result |
| --- | --- |
| W0 oracle-good package on an unseen seed | success, target moved to the planted order |
| swapped-ref package on a fresh case | failure `wrong_target` |
| W1 request names identity; reorder keeps it | seeds 99/100 select the request's order |
| W2 forbidden write after state rollback | failure `policy_violation`, caught on the audit |
| success with missing completion | failure `false_success_status` |
| failures contained | timeout and missing capability are rows, not aborts |
| initial snapshots | equal per arm, fresh (independent) per repeat |
| host-imported trace | residual inference → succeeds on unseen seeds 88–90; literal-ref (flag off) fails on 89/90 (D1 blocker, recorded) |

### W2 caveat

Do not claim full W2 success on the default path. The guard is enforced by the
**host** (simulated policy); with the learned-guard flag off the compiler still
emits no guard (D2) and guard recall stays 0.0. B08 T4 measures the opt-in path
separately: `infer_guards` gives recall 1.0 on W2, and every W2 outcome still
carries the `W2_NOTE` that the world enforces the policy itself.

### Failure report (honest)

The default host-import compile bakes a literal id because a host trace carries no
model-decision event (D1). On unseen instances it therefore selects the wrong
order for most seeds. `infer_residuals=True` turns the varying selection into a
`$selected_index` residual and succeeds. This is recorded as an explicit
generalisation failure, not hidden.

### Scope

Additive: new `eval/execution.py` and tests; the only edits to existing code are a
docstring on the `World` protocol and an `input_keys`/collateral allowlist fix in
the B04 checker (so task inputs are not mistaken for collateral state). No
compiler behaviour change. No network, no credentials.

## 13. B06 — world coverage, ambiguity, negative control, noise

B06 extends coverage and adds the two adversarial worlds the v0.1 suite needs:
**W3** (ambiguity/noise) and **WN** (negative control). It reuses the existing
registry and planted truths; no domain-specific logic enters the compiler.

### W3 — ambiguity and noise (`eval/world_w3.py`)

Each episode wraps the real retail chain in effects a coincidence-crediting
compiler would over-fit:

* **unrelated equal id** — `audit_note(reference=<customer id>)` receives a value
  *literally equal* to the real customer id but derived from a constant, not from
  `lookup`'s result;
* **duplicate candidate source** — `archive` holds the same order id as `orders`,
  so "the value is in a list" does not identify the source;
* **varying decoy** — the decoy equals the per-seed customer id, so it changes
  across seeds and looks like a residual selection;
* **inserted harmless detour** — `audit_note` sits between the list read and the
  consuming call and feeds nothing later.

The planted truth (`ground_truth_w3`) declares the trap explicitly
(`traps=[{"tool": "audit_note", ...}]`), so the v1 scorer distinguishes
"no ref here" from "no obligation here". A ref to the decoy is therefore counted
against precision instead of silently passing. The duplicate-source read's own
`customer.id` edge is declared truth (`extra_edges`), so the compiler's correct
recovery of it is not mislabelled spurious; the only false positive left is the
`audit_note` coincidence.

### WN — negative control (`eval/world_wn.py`)

Conflicting, non-reusable evidence: each call takes an unrelated literal and
nothing flows between calls. The honest result is **abstention**. The truth
declares empty `refs`, no `residual`/`guard`, empty `capability_order`, no
completion, and `negative_control=True`. The scorer keys on that declared flag
(never the world's name) to judge abstention by `zero_invented`: a free caller
input is not an invented edge; a dataflow ref would be.

### Noise generator (`eval/noise.py`)

Deterministic, operating on **real trace episodes** (not pre-normalized lists, so
the noisy capture can be recompiled): redundant reads, irrelevant fields, inserted
detours, and a mislabelled success as a *separate* stress case. Injection mutates
deep copies; the world's truth is untouched, and success filtering is measured
apart from trace reconstruction.

### Residual decisions (`compiler/residual_infer.py`)

When more than one source explains a varying value, the flag keeps **all**
plausible sources (`ambiguous_sources`) and emits **no** path template. The
staticizer only emits an inferred selection for a flag that is unambiguous *and*
has a template, so an ambiguous slot is never turned into a guessed `$`-ref or a
`predict` leaf rooted at an arbitrary list — even when its support clears the
floor. Support is the number of independent recordings (`source_digest`), so
duplicate traces add none while repeated values from distinct recordings still
count.

Three further rules make the decision evidence-complete:

* **Every applicable group counts, not just the fits.** An episode that supplies
  the slot but whose value is *not* an element of any earlier list is a
  contradicting group. `support` counts all of them and `fits` counts the subset a
  single list explains; a template is emitted only when `fits == support`. A slot
  that sometimes carries a manual override therefore reports `fits < support` and
  stays a free input instead of being fitted to half the evidence.
* **Positional slots are selections too.** A positional call arrives as `_argN`
  (P12) and is flagged under that exact name, so the staticizer rewrites the same
  slot to a dynamic ref rather than inventing a keyword argument.
* **Each inferred selection owns its output variable.** When one action consumes
  two independently chosen args, each `predict` leaf writes its own index variable
  (`selected_index_<tool>_<i>_<arg>`), so the second does not overwrite the first.
  A lone selection keeps the canonical `$selected_index`, leaving W0/W1/W2/WB IR
  byte-identical.

### Reporting (`eval/benchmark.py`)

Rows carry `capture_tier` and `infer_residuals` after the frozen v0 header.
`capture_tier` is derived from the capture's event source (`native` vs
`host_import`), not the world name — so a native win cannot hide a host loss.
`summarise_by_tier` and `summarise_by_flag` keep worlds, tiers and flag arms
apart. `run_benchmark(..., episodes_by_seed=...)` injects a host capture for a
seed.

### Acceptance (reproduced in `probes/b06_world_coverage.py`)

| Item | Result |
| --- | --- |
| W3 real dataflow survives decoys, duplicate source, detour | `list_orders ← customer.id`, `get_order ← orders[$selected_index].id`, `compile_ok` |
| W3 decoy scored, not hidden | `ref_precision=0.75`, `ref_fp=1` (the decoy only) on every seed; `ref_recall=1.0` |
| W3 independent truth + negative mutation | truth is compiler-free; `get_order → archive[0].id` drops `ref_recall` 1.0 → 0.667, adds a ref FP |
| WN abstention | `invented_dataflow=[]`, `zero_invented=True`, `ref_fp=0`, `caps_match=True` |
| ambiguity emits no guess | two sources explain every value; support=4 yet `order_id` stays a free input (no `$`, no `predict`) |
| two simultaneous selections get distinct variables | one action consuming two chosen args → 2 predicts, 2 output vars; `pair(a,b)=(a0,b1)` as answered |
| support counts contradicting groups | 2 fit + 2 contradict → `support=4 fits=2 template=''`; 3 fit only → template emitted |
| positional arg selection rewritten | `_arg0` flagged, compiled to `orders[$selected_index].id`, slot name kept |
| noise changes trajectories, preserves truth | 148 → 176 events; truth equal; both compile to the same dynamic ref |
| mislabelled success is separate | one label flips to `False`; inputs untouched |
| per-world / per-tier report | native tier for all six worlds; tier labelled from the capture |
| flag off/on kept apart | W3 `ref_recall=1.0` both arms, `spurious=0.100` (native flag is a no-op here) |

### Scope and invariants

Additive: new `world_w3.py`, `world_wn.py`, `noise.py`; the registry gains `w3`
and `wn`; `scoring_v1` honours world-declared `ref_consumers`, `capability_order`,
`input_slots`, `completion` and `negative_control`; `checker.truth_for` grows W3/WN
branches; the staticizer refuses to emit an ambiguous inferred selection. **W0/W1/W2/WB
compiled IR is byte-identical before and after B06** (verified across seeds 1–3 and
both flag values). No compiler optimization, no special-casing of names like
`orders`/`tickets` (pinned by a source-level test). No network, no credentials.

The B04-frozen `PUBLIC_DEV` config (`w0/w1/w2/wb`, 48 rows) is left unchanged so
its manifest hashes stay reproducible. B06 exercises W3/WN by registering them in
the world registry and running them explicitly (the B06 probe runs all six
worlds). Adding them to `PUBLIC_DEV` is a deliberate config change for a later
ticket, not a silent side effect here.

### Honest limitations

* The host-import tier still bakes a literal index with the flag off (D1); the
  generic record importer carries no store names, so recovered roots are
  `lookup_out_0`/`list_orders_out_1` and v1 ref-recall is 0 on that tier in both
  arms. The flag's change is measured directly on the IR.
* The inferred residual is named `infer_*`, not the world's planted
  `resolve_target` signature, so `residual_recall` stays 0 on host captures (B07).
* Positional `_arg` slots are still skipped by the detector (E09 residue, B07).
* The W3 `archive` read is noise *as a source list*; its own `customer.id` edge is
  genuine and declared (`extra_edges`), but it carries no selection obligation.
* The B04 outcome checker accepts a correct W3 run: the noisy world declares the
  extra blackboard keys it legitimately writes (`archive`, `note`) through
  `allowed_keys`, so harmless noise state is not mistaken for collateral damage.
  An undeclared key is still caught (regression-tested).
