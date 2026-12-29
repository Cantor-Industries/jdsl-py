# Behavior Compilation from Language Model Agent Trajectories: Recovering and Reusing Executable Procedures

*Preliminary research report · JDSL-Bench v0.1 · public development experiment B20, with retrospective B21 controls*

## Abstract

Can an agent solve a task once and then reuse the computation on different inputs without calling a model? We studied a compiler that takes recorded tool interactions, recovers how later arguments depend on earlier observations, and emits executable procedures. Across 30 DeepSeek construction attempts, 13 successful trajectories formed four groups under a public request contract. One group, containing a single scientific trajectory, produced an admissible procedure. We froze the library and compared selective reuse with direct agent execution on 60 fresh paired inputs. The procedure ran on four inputs and passed all four without inference. Direct execution passed three of those four and made 56 calls. Across all 60 tasks, selective execution passed 26 and made 844 calls. Direct execution passed 24 and made 872 calls. Paired intervals include zero for both differences and for execution cost. Neither arm succeeded on any of 60 paired Qwen inputs. A retrospective test on the four matched inputs rejected literal action replay and reuse of the training estimate in every case. These results demonstrate input-dependent executable reuse for one narrow workflow. They leave general reliability, economic benefit and portability open.

## 1. Research question

A model can repeatedly pay to decide which tool to call even when only the data change between runs. Reuse requires at least three things. The observations have to support an executable procedure, the system has to recognize when that procedure applies, and execution has to meet the original task contract. We measure these separately. Counting only successful compilations would hide the main bottleneck in our study.

Prior work has examined interleaving reasoning with actions ([Yao et al., ReAct](https://arxiv.org/abs/2210.03629)), learning workflows that guide later decisions ([Wang et al., Agent Workflow Memory](https://arxiv.org/abs/2409.07429)), and accumulating executable skills ([Wang et al., Voyager](https://arxiv.org/abs/2305.16291)). Our empirical question concerns which dependencies a compiler can recover from a recorded tool trajectory and how often a frozen execution can displace inference. We do not report head-to-head results against those systems.

## 2. Design

### Evidence and admission

The three public workflow families cover record reconciliation, financial reconciliation and scientific computation. Each contains five conditions. For each model, B20 used the ten prior B19 construction attempts per family, including failed attempts in acquisition costs. A host checker evaluated actions, supporting observations and final effects. Successful traces were checked against fresh hosts before compilation.

The router keys on the tool schema and the observable request. Finance and science use the complete request. Data uses a sorted multiset of requested intents to remove opaque document identifiers. Each model has its own library. Every accepted trace for the same key goes into one production compile. Failed groups remain in the denominator. The key excludes the hidden condition, ground truth and evaluation outcome. Admission requires structural verification. Correct behavior on fresh inputs is a separate empirical test.

DeepSeek yielded four groups. Four data traces, six financial traces and two decay traces produced three rejected empty sequences. One rate trace passed 44 verification checks. Qwen produced no eligible trace in 30 attempts. The earlier [family-wide comparison](../jdsl-bench-v0.1-b19/README.md) admitted no package. Selective reuse is a distinct experiment. The family-wide failures stand.

### Frozen execution

We froze the routing rule and packages before applying them to a fresh development panel of four inputs per condition. The [overlap audit](../jdsl-bench-v0.1-b20/overlap.json) checked seeds and normalized data shapes against 230 earlier public roots. Each model ran on the same 60 roots. Direct and selective executions used separate fresh environments per root. Order alternated within condition. On a miss the selective arm ran an independent live agent. On a hit it ran the frozen package once with a model available for unresolved decisions. A failed hit received no rescue attempt.

The providers served DeepSeek V4.1 Flash and Qwen3.5 4B through Tinker. Both used the B19 typed action protocol with temperature zero, a 32-turn ceiling and caps of 8,192 input and 256 output tokens per call. Exact model identifiers, budget accounting, plan digest and execution settings are in the [frozen report](../jdsl-bench-v0.1-b20/README.md).

## 3. Results

| Metric | DeepSeek direct | DeepSeek selective | Qwen direct | Qwen selective |
|---|---:|---:|---:|---:|
| Correct tasks | 24/60 | 26/60 | 0/60 | 0/60 |
| Package executions | — | 4 | — | 0 |
| Incorrect effects | 30 | 25 | 53 | 53 |
| Inference calls | 872 | 844 | 720 | 720 |
| Input tokens | 652,886 | 639,701 | 557,691 | 557,691 |
| Output tokens | 19,144 | 18,521 | 17,815 | 17,815 |
| Summed execution seconds | 2,197.85 | 2,104.09 | 1,751.60 | 1,726.08 |
| Estimated execution USD | 0.255312 | 0.249825 | 0.064677 | 0.064677 |

The unit of success is a checked task. Incorrect effects count extra or mismatched staged payloads and can exceed one per task. Times sum executor durations including model waits. They exclude orchestration and cannot be interpreted as concurrent wall time. Prices are full-rate token estimates from the saved experiment. Invoices were unavailable.

DeepSeek had four paired gains and two losses. On the four hits the direct agent used 37,857 input tokens and 1,007 output tokens across 56 calls. The package made zero calls, including zero residual calls. Neither arm made an incorrect effect on these inputs. Summed executor time was 133.616 seconds direct and 0.025 seconds compiled.

On the 56 misses the two live agents passed 21 and 22 tasks respectively and used 816 and 844 calls. This explains why 56 avoided calls became a net reduction of 28. One net success and all five fewer incorrect effects came from rerunning the live fallback. A [counterfactual calculation](../jdsl-bench-v0.1-b20/sensitivity.json) holding the direct outcomes fixed on misses gives 25 successes, 816 calls and 30 incorrect effects. This calculation was retrospective.

### Paired uncertainty

We resampled paired roots with replacement inside each condition, retaining four pairs per condition, and recomputed differences or ratios of totals over 10,000 draws with seed 20. The table gives percentile intervals from the supplementary analysis. Positive differences favor selective execution.

| DeepSeek metric | Observed | Descriptive 95% interval |
|---|---:|---:|
| Success difference, percentage points | +3.33 | −3.33 to +10.00 |
| Calls saved, percent of direct | +3.21 | −4.71 to +9.99 |
| Execution USD saved, percent of direct | +2.15 | −6.27 to +9.39 |

All three intervals include zero. Unstratified resampling gives wider intervals. Neither method samples new workflows, retrains the library or measures uncertainty from repeated provider calls on a fixed input. These estimates cannot establish noninferiority.

## 4. What did the procedure recover?

The training trajectory selected a valid profile, read and calibrated two pages, fit a quadratic, checked residuals and invariants, integrated the rate, estimated uncertainty and published the result. Its training estimate was approximately 134.667. The four fresh estimates should be 224, 488/3, 628/3 and 632/3. The compiled program selected by observed metadata, used the currently fetched pages and supplied the current estimate and uncertainty to the final operation.

We reran the same four matched inputs after seeing the primary results. We intervened at the tool boundary to test simpler explanations. Each run started on a fresh host. The saved package bytes and checker stayed fixed.

| Retrospective control | Correct | Interpretation |
|---|---:|---|
| Replay the original arguments verbatim | 0/4 | The training profile identifier was invalid on fresh hosts. |
| Substitute the profile at the training position | 2/4 | In two cases the eligible profile changed position. |
| Substitute the training estimate at staging | 0/4 | The current uncertainty alone could not rescue a stale estimate. |
| Execute the frozen package unchanged | 4/4 | The action history and effects matched the retained rows. |

For each case we separately computed the integral of the calibrated quadratic from samples at times 0, 2 and 4 using Simpson's rule, taking the calibrated rate as twice the raw value plus one. The largest absolute discrepancy from the published estimate was 5.68 × 10⁻¹⁴. These checks reject three particular shortcuts. Numerical fitting and integration are provided by host tools. The recovered behavior orchestrates those tools and binds their arguments. The controls use the original four roots and add no independent observations.

## 5. Economics and scope

DeepSeek acquisition cost an estimated $0.12694465 over 436 calls. Compilation added no inference. Charging acquisition once raises the selective total for the first 60 tasks to $0.37676940 against $0.25531170 direct. With the observed request mix and constant prices, the $0.01465975 saved on four hits per 60 tasks would recover acquisition after approximately 520 tasks. The smaller full-arm difference implies 1,389 tasks. These projections exclude engineering, compute and maintenance costs. The experiment observed no payback. Qwen acquisition cost $0.03386960 with zero coverage.

The applicable rate request isolated one condition in this reduced environment, and its usefulness was known from earlier exploration. A different underlying workflow could share that same request. Common generators and exposed public contracts also constrain independence. The four hits therefore support a narrow claim about varying inputs within a known workflow. They provide little information about unfamiliar tasks, ambiguous applicability or transfer between models. The Qwen failures describe this interface and run. No test here measured a successful residual call.

The supplementary audit replayed all 240 recorded B20 rows without changing a verdict. Separate historical controls found a checker that accepted numeric zeros replaced by Boolean false and rejected a valid quadratic calibration permutation. Correcting those cases in a separate development checker cannot certify the full benchmark. Independent review, owner-controlled inputs and comparisons with procedural memory, authored procedures and isolated generated Python remain necessary.

## 6. Reproduction

The [B20 archive and instructions](../jdsl-bench-v0.1-b20/README.md) preserve the primary comparison, including negative results. The [paired data](../jdsl-bench-v0.1-b20/pairs.csv) and [construction and execution report](../jdsl-bench-v0.1-b20/report.json) support the tables. From the repository root run `UV_OFFLINE=1 uv run python -m jdsl_harness.eval.workflows.b21_audit` for the independent numerical calculation, retrospective interventions, historical controls and interval estimates. This reads local archives and executes the saved deterministic package. It makes no provider requests.
