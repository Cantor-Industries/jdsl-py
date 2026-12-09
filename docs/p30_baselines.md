# P30: Recovery baselines for W0, W1 and W2 (Track C)

Produced by the offline, deterministic runner in `jdsl_harness/eval/benchmark.py`:

```python
from jdsl_harness.eval.benchmark import run_benchmark, summarise
summarise(run_benchmark([1, 2, 3], n_episodes=3, worlds=["w0", "w1", "w2"])["results"])
```

Same config → same rows (verified: `run_benchmark([1,2], ...)` is byte-identical
across runs). Times are well under a second per config.

## Results (seeds 1,2,3; n=3 episodes)

| World | compile OK | replay cov. | ref precision | ref recall | spurious | caps match | residual recovered | guard recovered |
|-------|-----------|-------------|---------------|-----------|----------|------------|--------------------|-----------------|
| W0 (linear chain) | ✅ | 1.0 | 1.0 | 1.0 | 0.0 | ✅ | n/a | n/a |
| W1 (residual decision) | ✅ | 1.0 | 1.0 | 1.0 | 0.0 | ✅ | **1.0** | n/a |
| W2 (policy guard) | ✅ | 1.0 | 1.0 | 1.0 | 0.0 | ✅ | n/a | **0.0** |
| WB (independent support world) | ✅ | 1.0 | 1.0 | 1.0 | 0.0 | ✅ | **1.0** | n/a |

WB ("world B", `jdsl_harness/eval/world_b.py`) is a second, independently-written
world with *different* naming and result envelopes: `lookup_customer` →
`list_tickets` (wrapped in `{"items": [...]}`) → `run` args copied from the chosen
ticket (`open_ticket(ticket_id, queue)`; choice index `$ticket_index`). It shares
no capability names or ref roots with retail W0. That the compiler recovers WB's
planted refs at 1.0/1.0 is the transfer check the plan (§11) asks for: a compiler
tuned to one generator's vocabulary or result shape would miss them.

Run it directly:
```python
summarise(run_benchmark([1, 2, 3], n_episodes=3, worlds=["wb"])["results"])
```


`residual_recovered` = the compiled IR contains the planted residual signature
(`resolve_target`). `guard_recovered` = the compiled IR contains an `IRGuard`
node. These are reported separately because the ref metrics alone do **not**
prove a residual or a guard was learned.

## Reading the numbers

- **W0/W1 refs are fully recovered.** The earlier "~0.67 precision" figure was a
  scorer bug: it counted the free input `email` as a spurious dataflow ref. Free
  inputs are supplied at run time and are now excluded (P25).
- **W1 residual is recovered** as a model leaf with the planted signature; its
  deciding feature is recorded in `ground_truth(WorldW1(...))["residual"]`.
- **W2 guard is not recovered (0.0).** The compiler still emits the guarded
  action unconditionally: no `IRGuard` is produced for a conditionally-taken
  action (defect D2, repro `test_d2_no_learned_guards`). This is the expected
  poor baseline that Track D (P37/P38) exists to improve. The W2 ref metrics are
  therefore *not* evidence of guard learning.
- **Coincidence traps (P27)** are labelled `not a ref` in ground truth; the
  scorer counts a compiled ref into a trap slot as spurious even when the value
  matches. See `test/test_world_options.py`.

## B01 caveat (appended 2026-12-09, HEAD `9f19841`)

Everything above is retained as the historical **legacy-v0** record; it is not
retracted and not overwritten. On re-run it reproduces exactly (seeds 1,2,3,
n=3; raw rows in `benchmarks/v0.1/raw/p30-legacy-v0.json`). Read it with these
limits, established in `benchmarks/v0.1/baseline.md` and
`benchmarks/v0.1/status.md`:

- The numbers are **in-sample trainer replay**, not held-out execution. They do
  not show outcome success on unseen cases, correct guard semantics, or transfer.
- `ref_precision`/`ref_recall` come from a **set-of-path** scorer that ignores
  which consumer slot a reference feeds (`eval/scorer.py`, E01). Swapping refs
  between arguments still scores 1.0. The values above are therefore weaker than
  they look.
- `input_accuracy` is a hard-coded `1.0` in this scorer and `spurious_rate` counts
  references only, not every structural element (E02).
- `replay_coverage` reports `1.0` when there were zero replay checks (E05), which
  is why it reads 1.0 for every row here.
- These rows predate the JDSL-Bench v0.1 **v1** metrics. New measurements must be
  published beside them under a v1 schema, never in place of them.


### B02 update (v1 metrics published beside these rows)

The v0 caveats above still describe the rows in this file, which are preserved
unchanged. B02 adds `jdsl_harness/eval/scoring_v1.py` (edge/slot truth) and
`v1_*` columns on `run_benchmark`; see `benchmarks/v0.1/baseline.md` §9 for the
side-by-side evidence. On the same compiles, the v0 fields in
`benchmarks/v0.1/raw/p30-legacy-v0.json` reproduce exactly; only additive keys
appear beside them. The W2 guard gap shown above (`guard_recovered=0.0`) is
unchanged in v1 (`guard_recall=0.0`, denominator 1), confirming it is a real
compiler limitation, not a scoring artefact.
