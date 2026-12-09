# Private / final world template (owner-controlled)

This file is a **template**, not a working world. It describes what the owner must
supply before any claim of a blind or held-out result. Until then, every public
world in this repository (`w0`, `w1`, `w2`, `wb`) is a **development** fixture:
it has been read by coding agents and is not blind.

## Why this exists

The directive (§3.3) requires a final test set that:

- is split by scenario family/group, not by random row id;
- is not in any agent-visible repo context while tuning happens;
- is executed by an owner-controlled runner, not the public dev loop;
- records a frozen manifest (content hashes), not a verbal assurance.

`jdsl_harness/eval/split.py` provides `validate_split` (rejects cross-split
leaks before compilation) and `freeze` (hashes the dataset, seeds and config).
Point both at the private data below.

## What the owner must provide

| Item | Must be | Notes |
| --- | --- | --- |
| `world.py` | an independent `World` implementation | new domain schema and construction rules, **not** renamed retail ids |
| cases | grouped by scenario family | a group must not straddle train/dev/final |
| labels | `TruthLabel` with a `version` | bump the version when correctness changes |
| checker | an `OutcomeChecker` for this domain | independent of the compiler; must reject the standard mutants |
| manifest | `freeze(...)` output stored with the run | config, seed range, world keys, split hash |
| runner | owner-run, outside agent context | the public `datasets.baseline_rows` loop is the template |

## Rules (do not relax)

1. A coding agent tuning the compiler must not see the private `world.py`, its
   cases, or its oracle while tuning. Audit imports and process boundaries, not
   file names.
2. Do not reuse a public fixture and rename it "final"; that is a development
   suite (§3.3).
3. The checker must pass the oracle's own run and reject wrong id, unapproved
   write, incorrect amount, missing completion, collateral mutation and a false
   success status (see `test/test_eval_checker.py` for the mutant set).
4. No real secrets in fixtures or artifacts. Use the canary mechanism in
   `test/test_eval_isolation.py`.

## Registration

A private world is **not** added to `world_classes()` in the public repo. The
owner runner registers it in its own process, so the public registry stays free of
final cases.
