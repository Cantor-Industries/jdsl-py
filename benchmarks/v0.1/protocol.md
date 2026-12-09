# Benchmark protocol (v0.1)

This is the process contract for any number that leaves this repository. It is
deliberately stricter than the code, because the easy mistake is to *look*
rigorous (green tests, hashed files) while having split on a random id or having
let a coding agent see the final cases.

## Pipelines

There are two, and they must not share data.

| Pipeline | Data | Who runs it | What it can claim |
| --- | --- | --- | --- |
| **public dev** | `w0` / `w1` / `w2` / `wb`, seeds in `recovery.json` | anyone, including coding agents | development evidence only |
| **owner final** | a private world registered outside this repo | owner-controlled runner | a blind result |

`wb` was public and read by coding agents; it is **development** evidence, not
blind. No public world may be declared `split="final"` — `resolve_config` raises
if you try.

## Split rules (§3.3)

A split is valid only if, *before* any compile:

1. no canonical payload appears under two ids across splits (E07);
2. no scenario identity is shared across splits (paraphrases leak too);
3. no generator seed is reused across splits (one seed = one planted instance);
4. no planted target/entity label appears on both sides;
5. no held-out branch family straddles splits;
6. no checker-only answer key reaches the compiler payload.

`jdsl_harness.eval.split.validate_split` enforces all six and
`ValidationResult.raise_for_leaks()` blocks compilation. A hash of the episode id
is kept only for historical replay partition (`id_hash_partition`); it is **not**
a split.

## Freezing

Every reported run stores a manifest from `split.freeze` / `datasets.build_manifest`
with, at minimum:

- `config_hash` — the exact config object;
- `split_hash` — dataset content hashes + seeds + worlds + config;
- `rows_hash` — the full result row set, order-independent;
- `n_rows` / `n_attempted` — equal, because rows are never dropped.

## Checks on the checker

The outcome checker is validated the same way the compiler is: it must pass the
oracle's own run and **kill every mutant** — wrong id, unapproved write,
incorrect amount, missing completion, collateral mutation, false success status.
Mutants include mutated traces and packages, not only mutated labels. A no-op
package may win a denied (refusal) case but may never win an allowed case.

## Reporting

Report all rows, including `failed_compile` and `error`, with a cause. Do not
report a subset. Do not substitute a green test badge for raw results. A result is
not a release gate merely because the suite is green.
