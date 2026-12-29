# JDSL-Bench v0.1 external workflow diagnostic

**130 of 200 later AgentLogs sessions contained a three-call pattern seen in at least two of the first 800 sessions. Only three later sessions repeated a triple with all argument objects identical to an earlier triple.** All six primary compilation attempts stopped at admission. Fresh execution accuracy, model transfer, residual inference demand and savings are unmeasured.

These are exploratory measurements of public data at JDSL commit `1f00808` plus the acquisition and measurement code in this change. The existing compiler, checkers, synthetic suite and official allocation are unchanged. No model was called. No recorded shell command, developer patch or downloaded program was run. See [aggregate measurements](measurements.json) for source revisions and run counts.

## B13. Ingestion

[Trace Commons](https://huggingface.co/datasets/trace-commons/agent-traces/tree/112ebd4d03ce852b00e935d523107c3d0c9a65bf/sessions/claude_code) provided all 28 Claude Code JSONL files at the pinned revision. The original request omitted the full file manifest, so this experiment pinned the public snapshot independently. JDSL's existing Claude Code adapter recovered 36 episodes, 5,051 starts, 4,740 completions, 309 failures, two missing terminal events and 20 separate proposals. No episode had an independent grade. Ten files contained adjacent Grep, Read and Edit calls within an episode. Eight had a matching nonempty Read and Edit path.

In the first same-target occurrence per qualifying file, six Grep calls already used that path as an argument. None of the eight Grep outputs contained the full path verbatim. The old edit text occurred in two raw Read outputs and six after stripping line-number prefixes. The new edit text appeared in one raw Read output. These substring checks cannot establish where the agent obtained its arguments or which decisions required a model.

[AgentLogs](https://huggingface.co/datasets/risenlab/agentlogs/tree/jdsl_harness/eval/agentlogs.py/agent_session_logs) supplied the first two pinned Parquet shards. The first 1,000 contiguous session IDs in published order all fit in shard zero. The reader requires a following session boundary, includes sessions without terminal results, and checks entry indexes. This is a convenience sample. Related tasks, authors or repositories may cross the file-order split. No population or unseen-repository claim follows.

The 113,206 entries yielded 41,419 distinct session-local call IDs. Repeated announcements of the same call and arguments were counted once. The conversion excludes contradictory arguments, malformed arguments, results before the first matching start and duplicate results. Flags can overlap. It projected 39,577 requests into 1,000 ATIF v2 tool-only trajectories and excluded 1,842 IDs. The SDK reader and JDSL event projection preserved the arguments and pairings of all projected requests, including 33,676 with terminal content records and 5,901 without. A tool response may contain a failure. No session was assigned a success grade. The projection omits prompts, reasoning and full subagent lineage.

## B14. Recurrence

Count each tool-name triple once per supporting session. Require adjacent distinct call records within the same observed agent, all three with results, and each result strictly before the next start. Never join across excluded calls. A session with an unparsed entry or unmatched terminal contributes no windows. The rule yielded 19,821 windows across 783 sessions. Rank only on the first 800 sessions, breaking ties lexicographically.

| Triple | First 800 | Last 200 |
| --- | ---: | ---: |
| bash → bash → bash | 425 | 80 |
| bash → bash → report_progress | 292 | 45 |
| view → bash → bash | 252 | 51 |

There were 652 eligible discovery sessions and 131 eligible comparison sessions. The 130 recurring comparison sessions represent 65% of all 200 and 130/131 with eligible windows. Of the 200, 116 also had a recurring triple containing no bash calls. The exact-argument diagnostic uses canonical JSON for all three names and arguments, with a single earlier occurrence sufficient. Three sessions qualified. Both comparisons exclude tool outputs from the identity. Neither statistic is an execution success rate.

## B15. Production admission

The compiler saw one first occurrence per session from the first eight supporting discovery sessions of each leading triple, and one first same-target occurrence from each of eight Trace Commons files. The windows carry the actual ungraded events. No outcome labels were supplied. The [production skeleton selector](../../jdsl_harness/compiler/staticize.py) requires explicitly successful episodes. All four attempts returned an empty sequence and failed export. This test primarily exposes the lack of grades. It cannot establish that the underlying decisions are unrecoverable. The same sessions can contribute to different triples.

## B16. External grading and attempted execution

**FinQA.** The [original development data](https://github.com/czyssrs/FinQA/tree/0f16e2867befa6840783e58be38c9efb9229d742/dataset) contain 883 questions, 189 exact two-operation subtraction/division annotations and 184 that use the intermediate as numerator across 59 issuer IDs. The study split all questions by hash of the issuer before construction, with 351 training and 532 evaluation questions. Training interprets the 84 matching expert arithmetic annotations with an allowlist of two primitives and grades their numerical results against the published execution answer at an absolute tolerance of 0.0000051. These are expert-program executions with supplied operands. No agent extracted the training quantities.

All 84 training calculations matched. Production verification confirmed the link from subtraction to the division numerator in 84 checks and left 252 operand checks unknown. The stricter admission check rejected the package despite the compiler's aggregate passed status. The execution phase received projected questions and tables, with no program or answer input. A fixed lexical table selector was prepared. All 532 prediction rows recorded construction failure with no execution. Post-hoc scoring identified 100 target questions across 43 evaluation companies. Accuracy is undefined.

In a separate training-only diagnostic, exposing the three named input values as initial blackboard writes resolved all unknowns. All six input orders produced 332 passing checks and four failures out of 336. The compiler bound the divisor to the subtrahend. The two values coincide on 80/84 examples. The four counterexamples were retained. No variant was admitted or substituted.

**SWE-bench Verified.** Two [published mini-SWE-agent submissions](https://github.com/SWE-bench/experiments/tree/40f164d5b8f1d249bf95a6df8b74b577fd8e519d/evaluation/verified) supplied the lexicographically first four shared Astropy IDs. The eight trajectories contained 234 action and observation pairs. Each yielded a tool-only ATIF projection. A grade required the trajectory submission to match the evaluator's patch bytes, a successful patch application and agreement between the test report and public outcome. We did not rerun third-party tests. The four Llama trajectories qualified, with two resolved and two unresolved tasks. The four Claude trajectories lacked matching evaluator artifacts at the declared locations, so the published outcome metadata alone did not supply grades.

The full four graded Llama episodes went to one production construction attempt. All 160 verification checks were unknown. No generated package ran. The task pairs overlap across models and no cross-model transfer was established.

## Reproduce

Use a trusted environment with the repo dependencies already installed. The recorded environment used Python 3.14.5, ATIF 2.0.0 and PyArrow 23.0.1. The separate acquisition program makes unauthenticated HTTPS requests to the public sources. Download only once. Keep source logs and captures local because they can contain sensitive material. The ATIF projections can include executable text as inert data.

```bash
p=evidence/jdsl-bench-v0.1-external
data=benchmarks/v0.1/raw/external-reproduction-input
out=benchmarks/v0.1/raw/external-reproduction-run
umask 077
extra=$(mktemp -d)
uv pip install --python .venv/bin/python --target "$extra" --only-binary :all: --no-deps pyarrow==23.0.1
export PYTHONPATH="$extra:$PWD"
for dataset in commons agentlogs finqa swe; do
  uv run --no-sync python -B "$p/download.py" "$dataset" --save-to "$data/$dataset"
done
bash "$p/reproduce.sh" "$data" "$out"
```

For an offline repeat, keep the same input root and use a new output path. With the local acquisitions from this run, use `benchmarks/v0.1/raw/external-01` as the input root. The [replay script](reproduce.sh) reimports, rechecks IDs and outcomes, attempts compilation and compares the regenerated counts with the recorded JSON. The SWE storage snapshot is pinned by its inventory digest as well as the GitHub revision. Changed availability requires a new documented snapshot.

Trace Commons and AgentLogs list CC BY 4.0 for their datasets. The analysis transforms their observations into aggregate statistics. Credit belongs to the dataset maintainers and original contributors. FinQA is by Chen et al. (2021). SWE-bench and submission authors provide the published evaluations and trajectories. Individual upstream materials can have additional terms.
