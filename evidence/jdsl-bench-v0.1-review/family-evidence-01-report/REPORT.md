# JDSL-Bench v0.1 — checker regression and construction evidence

Public development only. The official 10/20 allocation, historical 360-row run, previous science manifests and saved C package are unchanged. These are the reduced public contracts. No provider, private data or credits were used.

## Checker regression

The exact same probe and reference inputs ran against the base commit in a temporary archive and against the patched working tree. Counts are control rows. Some deliberately test related failures on the same root.

| Control | Expected rejection | Accepted before | Accepted after |
| --- | ---: | ---: | ---: |
| Early data write | 10 | 0 | 0 |
| Early financial write | 10 | 10 | 0 |
| Altered scientific bound | 5 | 5 | 0 |
| Premature scientific validation or decision | 384 | 186 | 0 |
| Further data dependencies and attempted writes | 147 | 23 | 0 |
| Further financial evidence and status | 106 | 106 | 0 |
| Further scientific residual lineage | 5 | 5 | 0 |
| Total | 667 | 335 | 0 |

All 75 expected valid traces passed both times. These include reversed independent work, alternative fit methods and uncertainty computed after the measured residual but before the solution. All 742 final controls agreed with their expected verdict.

Data now requires an observed cursor, manifest revision and discovered registry identity. Every attempted write must match the observed revision, including a write lost to a conflict. Finance requires successful reads for the affected document before writing, integer ledger entries, and a matching status after an uncertain effect. Science checks the evidence prefix, the two calibrated pages before validation, fit and restart evidence, and the observed uncertainty and its input. The numerical tolerance and compiler thresholds are unchanged.

Saved science C `c8844d1e70e20fd1bb31b654393f46e81047c44fb5cbff2cc068bd8599612d87` passed 20/20 original and 16/16 additional cases. All 416 operations and final effects matched the saved evidence. This was a replay of saved bytes.

## New A8 study

Base commit `b619c3607f5fc3a71a152bffb7115cffd417c89f` on `feat/atif-v2-harness`. The reviewed revision `4b0fcb5` was unavailable locally. The same base tree and patch were recorded before and after. The manifest SHA-256 is `fbbc93cc294d3356daf6aefb5f46f1199a69ca03b882ece5c5a78c626fba1e89`. The patch SHA-256 is `dbd69560d76b4e37f98a4051495380e250f2e6a8abac60e055950ce4dcfe6903`.

A uses the original ten construction roots. B and C each use all ten plus six distinct additions. For data and finance, B takes the first two distinct roots for each of conditions 3–5. C selects the least represented reference path twice from 16 candidates per condition, breaking ties by draw order. Science uses the exact saved A/B/C roots and order. The first data draft collided with an old quantity pair and was stopped before fitting. The replacement uses 40-bit seed draws and filters duplicate seeds or normalized shapes before reference selection. Five candidate exclusions are recorded. Historical comparisons use the 146 saved public fingerprints and additional recorded seed exclusions.

For each family the same 20 new evaluation roots were frozen for all groups, four per condition. Only opaque public training episodes reached the production compiler. All nine builds preceded evaluation. Only guard inference was enabled with minima of two positives, one negative and three independent roots. The run uses one repeat, 60 tool calls, 20 seconds and zero model calls per case. The 126 unique selected roots passed all 2,930 case controls, including 2,804 expected rejections.

| Family | Set | Roots | Observed paths | Eligible gates | Admitted | Executed | Correct completions | Correct refusals | Wrong effects |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| Data | A | 10 | 8 | 2/12 | No | 0/20 | — | — | — |
| Data | B | 16 | 8 | 4/12 | No | 0/20 | — | — | — |
| Data | C | 16 | 8 | 4/12 | No | 0/20 | — | — | — |
| Finance | A | 10 | 5 | 0/6 | No | 0/20 | — | — | — |
| Finance | B | 16 | 5 | 1/6 | No | 0/20 | — | — | — |
| Finance | C | 16 | 5 | 1/6 | No | 0/20 | — | — | — |
| Science | A | 10 | 7 | 7/11 | No | 0/20 | — | — | — |
| Science | B | 16 | 8 | 11/13 | No | 0/20 | — | — | — |
| Science | C | 16 | 8 | 13/13 | Yes | 20/20 | 11 | 9 | 0 |

Paths count observed tool sequences, status changes and refusal or exception reasons, ignoring generated IDs and amounts. Several finance conditions share one sequence. C balances within each condition. Data B happened to have the same path counts as C. Path counts and guard support measure different properties.

The new scientific C package SHA-256 is `0a61e536b9e2560f43785990d9da93cfb9968a62bd121bb7f95404e278a53b41`. Its 784 applicable verification checks passed. It made 238 tool calls. The 11 completions include two successful restarts. The nine refusals comprise three rank, two profile, two fit exhaustion and two domain cases. The fresh panel did not draw a solver exhaustion case. The earlier saved panel supplies separate coverage for that path.

There are 180 retained rows. The 160 construction failures have undefined execution accuracy. No pair of groups admitted together within one family, so an execution accuracy difference between B and C cannot be estimated. The observed association in science does not establish causation. Costs, tokens, labor and break-even remain unknown.

## Rejections and construction-only witnesses

All eight rejected builds exported no executable sequence. The compiler reported an empty A8_train_flow. The support ledgers identify the decision failures.

- Data C has no verified predicate for fetching again or normalizing after call 4, and for reading a record or staging an exception after the crosswalks at calls 6, 11 and 14. Both B and C have enough examples by count. One minimal pair is D01-219203033696 and D03-70014934335.
- Finance C lacks verified predicates for reconciliation, exception or another posting lookup after call 6 and reconciliation or exception after call 12. One minimal pair is F01-355423314236 and F03-320619802713.
- Science B has only one positive example for refusal after the invariant check and one after convergence. A two-root contrast is S05-3647286706 and S01-34780987528.

Both individual traces of each listed pair admit on their own. Each pair reproduces construction rejection. A smaller contrast can introduce additional support failures. The full `support.json`, `witnesses.json` and `rejection-details.json` in each rejected slot distinguish the causes. A passing singleton says nothing about execution on fresh inputs.

## Reproduction

Use the base commit in a clean working copy and apply `family-evidence-01/source.patch` once. Use the supplied `uv.lock` and an offline environment with the dependencies available. From the repo root, set `raw` to the directory that contains the extracted trial folders. The verifier loads no packages and replays the recorded public calls on fresh hosts.

```sh
export UV_OFFLINE=1 UV_NO_SYNC=1 PYTHONDONTWRITEBYTECODE=1
raw=benchmarks/v0.1/raw
uv run python -B -m jdsl_harness.eval.family_evidence --verify "$raw/family-evidence-01"
fresh=$(mktemp -d)
uv run python -B -m jdsl_harness.eval.workflow_integrity --saved-science --output "$fresh/check.json"
uv run python -B -m jdsl_harness.eval.family_evidence --prepare "$fresh/study"
uv run python -B -m jdsl_harness.eval.family_evidence --run "$fresh/study"
uv run python -B -m jdsl_harness.eval.family_evidence --verify "$fresh/study"
uv run pytest test -k 'workflow or dynamics or delivery or cash or science or recovery or family_evidence' -x --tb=short -ra
uv run ruff check .
git diff --check
```

For the before comparison, use the same final diagnostic with only the unmodified source modules in a temporary archive of the base. The expected exit is 1 for the surviving controls.

```sh
repo=$PWD
base=$(mktemp -d)
git archive b619c3607f5fc3a71a152bffb7115cffd417c89f jdsl jdsl_harness evidence/jdsl-bench-v0.1/raw/a8-c-audit-01/science_order_audit.py | tar -x -C "$base"
cp jdsl_harness/eval/workflow_integrity.py "$base/jdsl_harness/eval/"
(cd "$base" && GIT_DIR="$repo/.git" "$repo/.venv/bin/python" -B -m jdsl_harness.eval.workflow_integrity --output "$base/check.json")
```

New builds get fresh opaque capture IDs, which can change package bytes. Compare support, behavior, normalized provenance and verdicts. Treat the saved SHA-256 values as identities of the specific frozen files. The full offline suite passed 1,272 tests with 4 expected failures and 2 warnings. Ruff and the whitespace check passed.

The saved and newly built scientific C programs had identical training records, executable IR and all 52 provenance entries after replacing episode IDs with their root names. From the patched repo root run `uv run python -B "$raw/family-evidence-01-report/verify_results.py"` to compare both programs and the retained control results. The verifier replays the new study's calls. The command with `--saved-science` above performs the actual historical package execution.

The reproduction archive is relative to `raw`. Unpack it into an empty directory and set `raw` to that absolute directory. Copy the bundled `uv.lock` into the clean base checkout before applying the patch. Use `sha256sum -c SHA256SUMS` from the extraction directory to check the local bundle.

## Remaining independent work

Independent domain, checker, mutation and A4 reviewers still need to approve the final contracts, alternatives, tolerances, effect rules and role separation. Resolve the section 10 decisions on training coverage, budgets, endpoint, pricing and measurement before the owner creates new blind roots. A genuine six-arm study still requires a separate A4 author, validated external A5 isolation, tested real model routes, frozen provider and tokenizer versions, measured context ceilings, prices, call and spend caps, and separate authorization. The diagnostic supplies no live or economic result.
