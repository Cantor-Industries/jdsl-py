# B18 public live development results

**The one admitted package reduced model calls and failed to preserve reliability.** On the same 20 public science inputs, the DeepSeek direct agent succeeded twice and the package never succeeded. Nine compiled runs produced incorrect effects, compared with three direct. No reliability-preserving savings or economic break-even was demonstrated.

This is a public development comparison on the reduced contracts at `c801ab6`. B17 and the historical 360-row grid are unchanged. The public roots have been used before. Neither these results nor the diagnostic D01 runs are a blind six-arm evaluation.

## D01 first

Both models first received the same tool contract and the original two training and four evaluation requests from the D01 slice of `public.portfolio()`. One JSON action was allowed per turn with 24 turns per world. We used one model per pilot, greedy sampling, no retries within a case and the existing outcome checker. The agent received only the request, tool descriptions and preceding messages and observations.

|Model|Training success|Training calls|Training USD|Direct success|Calls|Input tokens|Output tokens|Seconds|Execution USD|Incorrect effects|Compiled executed|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|DeepSeek|0/2|8|0.00106645|0/4|16|4,741|365|50.78|0.00217035|0|0/4|
|Qwen|0/2|7|0.00030600|0/4|21|8,247|575|74.59|0.00111220|0|0/4|

DeepSeek used the literal key `batch`. Qwen supplied an extra cursor field in both training cases. Neither supplied an accepted trajectory. Two earlier Qwen transport integration attempts stopped before a usable reply. The SDK rejected one request with 422 and the next failed during asynchronous retrieval. Both have their own manifests and failure rows. Both reservations remain open.

## Family experiment

The family run used a revised contract explaining the JSON argument slots, a 32-turn limit and up to 12 concurrent worlds per model. These are separate trials from the first D01 runs. No new roots were created. Each model received the same ten public construction and twenty evaluation roots per family. We kept every attempt, compiled **all** accepted construction trajectories per family in predetermined root order, and froze the slots before direct evaluations. Failed admissions left compiled outcomes undefined. Model outputs were parsed as actions. Observations came from the host. The compiler received the checked tool events and their actual arguments, results and request. The recorded model turns are action selections. They do not constitute separately observed semantic prediction calls.

|Model|Family|Training success|Training calls|Training USD|Build|Direct success|Calls|Input tokens|Output tokens|Seconds|Execution USD|Incorrect effects|
|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
|DeepSeek|Data|3/10|194|0.062268|Rejected|2/20|355|289,285|9,197|1,021.92|0.114126|9|
|DeepSeek|Finance|4/10|158|0.047230|Rejected|9/20|320|242,771|7,822|829.98|0.095921|19|
|DeepSeek|Science|1/10|66|0.014298|Admitted|2/20|136|74,466|2,588|355.83|0.029686|3|
|Qwen|Data|0/10|55|0.007102|No accepted trace|0/20|118|124,808|3,904|350.98|0.014433|0|
|Qwen|Finance|0/10|10|0.000438|No accepted trace|0/20|20|7,260|300|52.25|0.000876|0|
|Qwen|Science|0/10|10|0.000455|No accepted trace|0/20|20|7,600|300|50.37|0.000910|0|

Qwen often copied the example tool name literally. The DeepSeek data and finance packages were rejected by the production loader because the exported sequence had no children. The companion D01-only diagnostic used the family run's existing training records and incurred no additional inference. Both DeepSeek D01 construction cases passed, but their package failed with the same empty sequence. Qwen had no successful D01 training cases. On these repeated D01 roots direct success was 1/4 for DeepSeek and 0/4 for Qwen. Do not add these subset counts to the family totals.

DeepSeek science package SHA-256 `6033e34fed807a96d41b62fded39861149bc69bb96e95660bb6c2d717f874ee1` passed 5/5 verification checks on one successful trace. Production loading bound the same bytes to each new host. The IR uses profile index zero and a constant result payload (estimate 268). Eleven cases failed at calibration. The other nine reached publication with incorrect results. No model decision nodes were recovered. There were zero residual calls and zero compiled tokens. Calling a model artificially to repair this artifact would change the experiment.

|Matched science metric|Direct DeepSeek|Compiled JDSL|
|---|---:|---:|
|Task success|2/20|0/20|
|Model calls|136|0|
|Input tokens|74,466|0|
|Output tokens|2,588|0|
|Execution seconds|355.83|3.99|
|Execution USD|0.029686|0|
|Incorrect effects|3|9|
|Construction USD|N/A|0.014298|

Both direct successes became failures. There were no compiled-only successes. Eighteen pairs failed in both arms. The observed success difference is −10 percentage points. This small reused panel cannot establish a population effect. The raw call and token reduction was 100%. Break-even at preserved reliability is undefined. Across all six model-family builds, execution coverage was 20/120 compiled and 120/120 direct. There is no execution accuracy for the 100 blocked cases.

Seconds sum per-case elapsed execution times including model service waits. Concurrent sums exceed wall time. Incorrect effects count mismatched or extra staged payloads separately from missing actions. The primary verdict uses the unchanged full host checker. A post-run comparison with reference effects only classifies incorrect writes. No reference driver is an arm. The science build took about 0.019 seconds beyond 179.22 seconds of construction requests. CPU cost, maintenance and labor are unpriced.

## Cumulative ledger

The only sampling IDs were `deepseek-ai/DeepSeek-V4.1-Flash-1214:peft:262144` and `Qwen/Qwen3.5-4B:peft:262144`. The authenticated capabilities matched both exact IDs and their 262,144-token contexts. The two pinned tokenizer repositories and file hashes are in the family manifests. Each prompt was encoded before reservation and the same token IDs sent to Tinker. The sampling limit was 256 output tokens, temperature zero, SDK sampling retries disabled.

The shared SQLite ledger uses an immediate transaction to reserve all input tokens at full prefill plus the entire output allowance in integer nanodollars before dispatch. The limit is $200 across both models and all trials. The [Tinker rate table](https://tinker-docs.thinkingmachines.ai/tinker/models.json) priced a million input/output tokens at $0.35/$1.40 for DeepSeek and $0.10/$0.50 for Qwen. The 1,514 settled requests total $0.3923983 at full rates. Including both unknown reservations ($0.0003066), cumulative exposure is **$0.3927049**. This is an upper estimate before cache discounts. The provider session lookup returned no matching tags. Actual invoice charges cannot be isolated. Do not infer them from reservations.

## Verification and limits

The [verified results](b18-01/verification.json) cover the [DeepSeek run](b18-01/deepseek-family-only/deepseek/), the [Qwen run](b18-01/families/qwen/) and both D01 pilots. The [admitted science package](b18-01/deepseek-family-only/deepseek/S/A8.jdsl) and [paired science rows](b18-01/deepseek-family-only/deepseek/S/rows.jsonl) are available separately. The other three exported packages failed admission.

Run these offline checks from the repository root with the project's dependencies installed. They use the committed ledger snapshot and require no credentials.

```sh
evidence=evidence/jdsl-bench-v0.1-b18
(cd "$evidence" && sha256sum -c SHA256SUMS)
uv run --offline python -m jdsl_harness.eval.workflows.b18_report "$evidence/b18-01" --ledger "$evidence/b18-spend.sqlite"
uv run --offline pytest -q test/test_b18_d01.py test/test_b18_families.py test/test_b18_report.py
```

The [original reproduction ZIP](B18-evidence-01.zip) also includes the earlier D01 source snapshot. To check its 56 original files, extract it into a separate clean checkout of `c801ab6` and run `sha256sum -c B18-SHA256SUMS` there. Keep the active spending ledger separate from this historical snapshot.

The verifier checks the case product, call-to-reservation links, reported token costs, package digest and admission, and replays recorded actions against the original hosts and checkers. It does not resample models. The captured D01 source predates the family extension. The D01-only diagnostic consumes the existing family training rows. The separate retained manifests document both prompt versions.

The live six-arm comparison remains blocked. The full comparison requires independently supplied A4, A5 source bound to verified external isolation, genuine A2 and A5 teacher artifacts, an intact A8 slot in every family, and signed owner authority and reviewed manifests. The pilot authorization covers spending only. Independent checker, domain, mutation, leakage and baseline reviews, fresh owner-controlled cases, separate roles and custody, frozen provider revisions and official budgets remain open. The two direct models are separate runs. Neither is a substitute for the combined frontier/small-model A1, retrieved-procedure A2 or independent A4/A5. No model portability claim follows.
