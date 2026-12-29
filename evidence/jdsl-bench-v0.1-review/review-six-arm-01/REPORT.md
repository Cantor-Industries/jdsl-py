# JDSL-Bench v0.1 contract and checker review

**Recommendation — keep the live gate closed.** This is a technical review by the same coding agent that worked on the checkers. Separate arithmetic and new counterexamples help external reviewers. They do not confer independent authorship or approval. No held-out data, external messages, live inference, account access or payments were used.

The review targets local HEAD `b619c3607f5fc3a71a152bffb7115cffd417c89f` and source patch SHA-256 `dbd69560d76b4e37f98a4051495380e250f2e6a8abac60e055950ce4dcfe6903`. The patch matches the earlier family study. All reviewed sources, the original 360 rows and previous scientific packages are unchanged. All new output is local and ignored.

## Findings before owner evaluation

1. **Input correlations require a new design review.** Dates recover the generator seed in 50/50 data roots and the document token encodes it in 50/50 financial roots. Within each of the following conditions the indicated feature predicted the event on 6/6 original roots and 4/4 other roots. Conditions are analysis strata. No condition ID was passed to an arm. These are descriptive checks on already public inputs, including prior construction examples. They do not establish that any arm exploited the correlation.

   | Condition | Feature visible to the arm | Observed association |
   | --- | --- | --- |
   | D04 | Even source date | Uncertain write had already committed |
   | D05 | Even source date | Refreshed match instead of expired crosswalk |
   | F03 | Even document token | First document resolved |
   | F05 | Even document token | Reversal authorized |
   | S04 | Ratio of the first two calibrated values | 2 predicted recovery, 3 fit exhaustion, 4 solver exhaustion |

   For a future independently reviewed revision, separate generator randomness for dates, identity, permissions, signal and faults. Test paired counterfactuals with the same visible nuisance fields and different status outcomes. Include the converse. Keep these public cases as regression evidence. Do not promote them to blind data.

2. **Type confusion in stored final state.** In Python, boolean false compares equal to numeric zero. Replacing a final zero delta or minor-unit ledger entry with false while leaving the trace intact passed 40 data and 36 financial checks. An example of each appears under D01-219203033696 and F01-355423314236 in `review.json`. All 80 corresponding direct write mutations were rejected, including attempted writes later superseded. Separately, the run seal caught both edited row files in disposable copies. No live exploit or incorrect historical execution follows from this test. Require type-sensitive final state comparison and test it independently of the outer file seal. Recheck prior success rows against a new checker revision before freezing it.

3. **S01 ordering is underspecified.** Reading pages in reverse succeeded 10/10. Reading and calibrating page 1 before page 0 failed 10/10 despite valid per-page provenance, full rank, valid invariants, acceptable fit and mass residuals, an independently verified integral, and the observed uncertainty. See S01-34780987528. The current checker expects calibration in index order. Decide whether this order is necessary for the quadratic contract. If necessary, publish it in the contract. Otherwise accept equivalent permutations while preserving the decay model's time dependencies. These ten disputed verdicts are reported separately from confirmed invalid submissions.

4. **The public launcher cannot perform the live study.** Its preflight evaluates an empty manifest. Its 17 entries describe required evidence, with no assessment of an external owner's actual resources. The owner rehearsal accepts synthetic scope only. The development launcher never enables live authority. No independent reviewer record or owner receipt was provided for this review.

## Scope and controls

The first cohort contains all 90 original public roots, including the 30 construction roots. The second contains the 60 disjoint public evaluation roots of the previous family study. The review uses the existing host and reference driver to obtain executions, and computes expected outcomes separately from fresh source data. It uses effective intervals and token sets for data, decimal half-even rounding and dated evidence for finance, exact Simpson quadrature or a two-step decay identity for science, and the declared synthetic fault schedule for refusal labels. It shares fixture assumptions and host code with the benchmark. A separately authored domain checker is still needed.

| Check | Original public | Previous public panel |
| --- | ---: | ---: |
| Reference outcomes matching the separate calculation | 90/90 | 60/60 |
| Invalid direct executions rejected | 124/124 | 83/83 |
| Valid alternative read orders accepted | 66/66 | 44/44 |
| Boolean audit results changed to numbers and rejected | 30/30 | 20/20 |
| Final numeric zeros changed to false and accepted | 45/45 | 31/31 |
| Reversed S01 calibration rejected, pending contract decision | 6/6 | 4/4 |

These are test counts, not independent efficacy estimates. The successful 207 negative direct controls include 100 premature writes, 80 attempted boolean substitutions and 27 altered uncertainty bounds. Actual reference calls across conditions were as follows.

| Family | 01 | 02 | 03 | 04 | 05 |
| --- | --- | --- | --- | --- | --- |
| Data | 18 | 16 | 14 or 16 | 20 or 21 | 18 or 20 |
| Finance | 15 | 15 | 15 | 17 | 15 or 16 |
| Science | 14 | 14 | 3 or 8 | 12, 17 or 18 | 3, 11 or 14 |

All 14 traces shorter than ten calls were profile or rank refusals. Realistic complexity and the minimal refusal rules require independent review.

## Public routing rehearsal only

One separate offline grid produced 360 unique retained rows for 15 conditions. Resume restored 360 with zero new builds and dispatches. Verification passed. No model calls were made.

| Arm | Local implementation | Executed | Correct |
| --- | --- | ---: | ---: |
| A0 | Disabled for offline development | 0 | — |
| A1 | Scripted driver | 60 | 60 |
| A2 | Same driver with offline procedure | 60 | 60 |
| A4 | Local package fixture | 60 | 0 |
| A5 | Trusted script fixture | 60 | 60 |
| A8 | Production compiler with ten original training roots per family | 0 | — |

A1, A2 and A5 had identical operation traces on 60/60 paired cases. A4 produced 44 ValueErrors and 16 outcome mismatches. A8 retained 60 construction failures across the three families because the emitted training sequences were empty. Execution accuracy for A0 and A8 is undefined. The 16-root scientific C package was kept separate. These numbers cannot measure real relative model performance, inference cost or break-even.

## Independent disposition and owner handoff

Use `review-register.json` with section 10 of `workflow_suite.md`. Each reviewer should work in a separate copy, record identity, proof, rationale and claim limits, and return a signed disposition through the owner's process. Use accepted, revised or rejected for UD01–UD10. For AS01–AS12 and B01–B20 specify required mitigations or accepted residual risks. Resolve required mitigations and obtain all eight final certifications before a live launch. The register is a worksheet only.

- The external data custodian and domain leads must resolve the correlations, define all schemas, reference policies, terminal and retry behavior and tolerances, and approve the short paths.
- Independent checker and mutation reviewers must reproduce the type and ordering probes and approve a versioned resolution. An independent A4 author and reviewer must document training-only access and artifact custody.
- After review, the separate owner must create fresh 30 construction and 60 private evaluation roots under the original allocation. Keep secrets, labels and private inputs outside this workspace.
- The owner needs a genuine restricted runner and real A0/A1/A2 routing, independently authored A4, generated Python A5 behind a validated external boundary, production A8 and a common signed artifact freeze. Preserve legitimate construction failures. Require pinned model and tokenizer revisions, measured context, prices, budgets, durable checkpoint and cost ledgers, and separate workflow authorization. Prior pilot approval has no effect.
- `public-preflight.json` lists all 17 input categories. A successful synthetic rehearsal cannot authorize any of these steps.

## Reproduction

From the reviewed source root, use the existing offline virtual environment. The review intentionally exits 1 while findings remain. Preflight intentionally exits 2. Use a fresh output directory.

```sh
export UV_OFFLINE=1 UV_NO_SYNC=1 PYTHONDONTWRITEBYTECODE=1
p=benchmarks/v0.1/raw/review-six-arm-01
b=benchmarks/v0.1/probes/workflow_bench.py
t=$(mktemp -d)
uv run python -B "$p/review.py" --output "$t/review.json" || test "$?" = 1
cmp "$p/review.json" "$t/review.json"
uv run python -B "$b" --preflight-only || test "$?" = 2
uv run python -B "$b" --dev --output "$t/grid"
uv run python -B "$b" --resume "$t/grid"
uv run python -B "$b" --verify-only "$t/grid"
uv run python -B "$p/readiness.py" --grid "$t/grid" --output "$t/readiness.json"
cmp "$p/readiness.json" "$t/readiness.json"
```

The archive contains paths relative to the base checkout and an allowlisted source patch. Extract into a fresh copy of the recorded commit, check `sha256sum -c REVIEW-SHA256SUMS` there, then apply `patch -p1 < "$p/source.patch"` exactly once. Do not extract over retained evidence or apply the patch again to the working tree. The public launcher uses the project root on the Python path. Use an environment installed from the bundled dependency lock.
