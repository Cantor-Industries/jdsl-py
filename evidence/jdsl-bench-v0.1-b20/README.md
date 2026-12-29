# B20 · Selective executable reuse

**One frozen DeepSeek procedure completed all four fresh requests it matched without inference.** The direct model completed three of those four. This procedure covered 6.67% of the evaluation workload. No other group yielded a package. The results demonstrate a narrow reuse opportunity. Four matches cannot establish general reliability or profitability.

This is a separate public development arm based on `ca1e5ea`. B18 and B19, including their original family-wide A8 results, remain unchanged. The same 60 new public instances were used for both models, four per condition. The [overlap check](overlap.json) found no duplicate seeds or normalized data shapes against 230 recorded public roots. No private evaluation data were used.

## What was frozen

The B20 builder received only the ten B19 construction attempts per family and model. It checked the original successful trajectories against fresh hosts and the stored episode identities. All successes within one observable group went to the compiler together. There was no search for winning subsets.

The public tool schema and request define applicability. Finance and science require the entire public request to match, including numeric policy fields and ordered lists. Data uses the sorted multiset of requested intents so opaque document IDs cannot act as routing features. A library is specific to a model. A missing key or rejected group sends the task to the original model. An admitted hit runs a single frozen package, with the same model available for genuine residuals. A failed hit stays failed. No condition ID, seed, host state, reference solution or evaluation verdict is an argument to the router. The evaluation wrapper uses root identifiers to pair and audit worlds.

| Model | Successful training | Groups | Admitted | Training episodes covered | Package routes | Successful routes |
|---|---:|---:|---:|---:|---:|---:|
| DeepSeek | 13/30 | 4 | 1 | 1/13 | 4/60 | 4/4 |
| Qwen | 0/30 | 0 | 0 | 0/0 | 0/60 | Undefined |

The four DeepSeek groups contained four data, six finance, two decay and one rate episode. Data, finance and decay exported empty sequences and failed admission. The rate package passed all 44 verification checks. It uses the valid profile predicate, separate fetched page results and dynamic estimate and bound references. The public rate request happens to isolate S01 in this reduced environment. Different underlying tasks with identical public requests could violate this contract. The support history records the accumulation of examples. Packages were built once per group before evaluation, so this experiment does not estimate an online learning curve.

- Frozen plan SHA-256 `76d5f3419f6d4073119f078d0161bdddf51c5d0cd5b6fb68550b873361ae6dae`
- Admitted package SHA-256 `c95f518c763c4d6b5ee62bde99693a8e2a17caf9bb26262a30b972a7f33ecedb`

## Live primary comparison

Each model ran the direct and selective arms on separate fresh hosts for each identical input. Order alternated within condition. Every miss used an independent live call sequence, including all Qwen misses. The original B19 schemas, instructions, checker, 32-turn limit, temperature zero, 8,192 input cap, 256 output cap and 12 concurrent case pairs per model were retained. The plan and both libraries were frozen before any B20 evaluation.

| Metric | DeepSeek direct | DeepSeek selective | Qwen direct | Qwen selective |
|---|---:|---:|---:|---:|
| Success | 24/60 | 26/60 | 0/60 | 0/60 |
| Incorrect effects | 30 | 25 | 53 | 53 |
| Model calls | 872 | 844 | 720 | 720 |
| Input tokens | 652,886 | 639,701 | 557,691 | 557,691 |
| Output tokens | 19,144 | 18,521 | 17,815 | 17,815 |
| Summed execution seconds | 2,197.85 | 2,104.09 | 1,751.60 | 1,726.08 |
| Execution USD at full rates | 0.255312 | 0.249825 | 0.064677 | 0.064677 |

For DeepSeek the direct and selective success counts were 8 and 10 on data, 9 and 9 on finance, and 7 and 7 on science. There were four paired gains and two losses. The success difference was +3.33 percentage points. The descriptive 95% bootstrap interval was −3.33 to +10 points, resampling paired roots within each condition 10,000 times with seed 20. Statistical noninferiority was not established. Incorrect effects count mismatched or extra staged payloads. A failed case can have zero or multiple incorrect effects. Times sum per-world execution durations, including model waits, and exclude routing and orchestration outside the executor.

## Attribution and economics

| DeepSeek stratum | Direct | Selective |
|---|---:|---:|
| Correct on four hits | 3 | 4 |
| Incorrect effects on hits | 0 | 0 |
| Model calls on hits | 56 | 0 |
| Input / output tokens on hits | 37,857 / 1,007 | 0 / 0 |
| Seconds on hits | 133.616 | 0.025 |
| Execution USD on hits | 0.014660 | 0 |
| Correct on 56 misses | 21 | 22 |
| Model calls on misses | 816 | 844 |

The package made zero residual calls. The four hits avoided 56 calls. The independent live fallbacks consumed 28 extra calls, leaving **28 fewer calls overall (3.21%)**, 2.05% fewer total tokens and a 2.15% decrease in estimated execution cost. The fallbacks account for one net success and all five fewer incorrect effects. Those differences cannot be credited to the package. Holding fallback outcomes fixed as an accounting sensitivity gives 25/60 successes, 816 calls and 30 incorrect effects, a 6.42% call reduction. The [sensitivity calculation](sensitivity.json) is separate from the actual live comparison.

DeepSeek's original 30 construction attempts cost $0.12694465 for 436 calls, including failures. CPU compilation across the four groups took about 0.24 seconds with no new inference. Including the prior acquisition cost once, the first 60 selective tasks cost $0.37676940 versus $0.25531170 direct. Qwen's original training cost was $0.03386960 for 363 calls and bought no coverage. Prior costs are included in the economic comparison but were already charged in B19.

At the same request mix and published rates, charging the full DeepSeek construction cost and crediting only the $0.01465975 avoided on four hits gives a projected break-even of **520 tasks** (round up 60 × 0.12694465 / 0.01465975). Extrapolating the noisier full-arm difference gives 1,389 tasks. Neither is an observed payback, and neither includes engineering, CPU or maintenance costs. Qwen has no break-even estimate.

## Reconciliation and reproduction

All 3,156 new reservations settled. B20 cost $0.63448965 at full published prefill and sampling rates. The cumulative upper estimate is $1.51726680 including $0.00030660 still reserved from B18. The remaining authorization is $198.48273320. The original 3,947 ledger rows match the B19 snapshot. These estimates use the [Tinker pricing table](https://tinker-docs.thinkingmachines.ai/tinker/models.json) before discounts. Exact invoiced charges are unknown. The approved IDs are `deepseek-ai/DeepSeek-V4.1-Flash-1214:peft:262144` and `Qwen/Qwen3.5-4B:peft:262144`.

See [paired rows](pairs.csv), [reconciled report](report.json), [sensitivity analysis](sensitivity.json) and [replay commands](replay.sh). The [B20 evidence archive](B20-evidence-01.zip) includes the B19 construction inputs needed to verify the library, historical ledger snapshot, B20 raw attempts and frozen artifacts.

Check the download with `(cd evidence/jdsl-bench-v0.1-b20 && sha256sum -c SHA256SUMS)`. Extract the archive into a separate clean checkout of `ca1e5ea` with the project's dependencies installed. Run offline from the root of that checkout.

```sh
sh evidence/jdsl-bench-v0.1-b20/replay.sh
sh evidence/jdsl-bench-v0.1-b20/verify_six_arm.sh
```

The verifier checks the frozen plan, routing, paired inputs, original training provenance, retained action history and host verdicts, per-attempt reservation identity and totals. It also executes the saved deterministic bytes on matching fresh hosts. It makes no provider calls.

The six-arm rerun verified all 360 historical public routing rows and reproduced the archived readiness and review findings byte for byte. The review returned 1 as expected. The [unsigned register](../jdsl-bench-v0.1-review/review-six-arm-01/review-register.json) still has 42 open items and eight certifications. Owner-controlled roots and signed scope, separate roles, independent domain, checker, mutation and A4 review, genuine teacher artifacts, verified external A5 isolation, eligible frozen family-wide A8 slots and final provider and budget evidence remain outstanding. B20 changes none of those gates.
