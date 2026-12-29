# B19 · Live interface and executable recovery

**DeepSeek solved 25 of 60 public evaluation cases directly, up from 13. Qwen solved zero in both runs. No B19 package passed admission.** There are 120 unexecuted compiled rows. Execution accuracy, residual inference reduction and economic break-even are undefined for those rows.

The original B18 evidence at `cb7b32d` remains the comparison point. This is a repeated public development experiment with one attempt per case. The paired results mix prompt, schema and sampling effects. They cannot identify a single cause or estimate blind generalization.

## Direct execution on the same 60 roots per model

| Model | Family | Success B18 → B19 | Gains / losses | Incorrect effects B18 → B19 | Calls B18 → B19 | Seconds B18 → B19 |
|---|---|---:|---:|---:|---:|---:|
| DeepSeek | Data | 2 → 9 | 7 / 0 | 9 → 7 | 355 → 359 | 1,022 → 910 |
| DeepSeek | Finance | 9 → 9 | 3 / 3 | 19 → 11 | 320 → 284 | 830 → 727 |
| DeepSeek | Science | 2 → 7 | 6 / 1 | 3 → 4 | 136 → 241 | 356 → 590 |
| Qwen | Data | 0 → 0 | 0 / 0 | 0 → 16 | 118 → 200 | 351 → 492 |
| Qwen | Finance | 0 → 0 | 0 / 0 | 0 → 24 | 20 → 286 | 52 → 698 |
| Qwen | Science | 0 → 0 | 0 / 0 | 0 → 12 | 20 → 262 | 50 → 476 |

Each family has 20 evaluation roots. An incorrect effect is an additional or mismatched staged payload. Several can occur per case. Missing effects count against success. Durations sum per-case latency including sampling waits, with up to 12 concurrent worlds per model.

| Direct metric | DeepSeek B18 | DeepSeek B19 | Qwen B18 | Qwen B19 |
|---|---:|---:|---:|---:|
| Success | 13/60 | 25/60 | 0/60 | 0/60 |
| Incorrect effects | 31 | 22 | 0 | 52 |
| Calls | 811 | 884 | 158 | 748 |
| Input tokens | 606,522 | 665,132 | 139,668 | 602,496 |
| Output tokens | 19,607 | 19,128 | 4,504 | 18,866 |
| Seconds | 2,207.73 | 2,226.44 | 453.60 | 1,846.04 |
| Estimated USD | 0.239733 | 0.259575 | 0.016219 | 0.069683 |

DeepSeek gained 20 percentage points. The descriptive 95% paired bootstrap interval was +10 to +30 points, from 10,000 resamples of four matched roots within each condition, seed 19. Qwen had no successes to estimate a change from. Its literal `tool` first calls fell from 49/60 to 0/60. All 60 first calls returned observations. Later JSON, argument, ordering and outcome failures remained. DeepSeek also used more inference. There is no evidence here of reduced inference at preserved reliability.

## Protocol and admission

Both models used the same explicit named schemas and tool descriptions. The driver validates exact argument names, JSON types, finite numbers and duplicate fields. It logs the original turns alongside dispatched arguments without converting or rounding the supplied numbers. Successful traces require the original host checker. All ten construction roots per family were attempted, all accepted episodes were submitted in portfolio order, and model-family slots were frozen before the 20 direct evaluations. The cases and checker implementations were unchanged. No successful trace was dropped to make compilation easier.

| Model | Accepted construction D / F / S | Training calls | Training USD | Build result |
|---|---:|---:|---:|---|
| DeepSeek B18 | 3 / 4 / 1 | 418 | 0.123796 | Science admitted, 0/20 correct |
| DeepSeek B19 | 4 / 6 / 3 | 436 | 0.126945 | Three empty exported sequences, rejected |
| Qwen B18 | 0 / 0 / 0 | 75 | 0.007995 | No accepted traces |
| Qwen B19 | 0 / 0 / 0 | 363 | 0.033870 | No accepted traces |

B19 DeepSeek data, finance and science had four, four and three distinct successful operation sequences respectively. The compiler would not choose a majority path. With residual inference enabled, staticization now attempts joint recovery if there are no eligible inferred selections. Actual model decisions retain their residual-aware path. Joint synthesis of arbitrary mixed residuals and divergent routes is still unsupported. B19 additionally rejects fixed array offsets and unsupported numeric action literals after production verification. Only declared protocol indices and restart counters have numeric exceptions.

A second guard discovery condition was found after live slots froze. The original compiler entry point is retained in `offline/package.live.py.txt`. The subsequent offline fix enabled guard extraction independently of the inference flag. Replaying the same construction episode IDs increased the candidate counts from 24 to 30, 20 to 25 and 16 to 20. All three final production rechecks failed again. Science lacked evidence for transitions to calibration, refusal, fitting and validation. No live result was replaced or used to repair a tested package.

## Prior diagnostics

The attachment was unavailable. The reconstructed [offline probe](reproduce_b18.py) reproduced the supplied results against `cb7b32d` before edits. With flags in their original combination, with residual inference disabled alone, and with the exact estimate alone, S01 scored 0/4. With both changes the score was 4/4 and the other 16 cases still failed, with 12 incorrect effects. Only that diagnostic edited a copy of a training argument. The new admission audit rejects the untouched trajectory's literal estimate of 268. The original integrated observation was 267.9999999999999.

The D01 comparison tracks local read dependencies, first and subsequent pages, and write order. The traces have 19 and 18 operations. They agree on local order after projecting out a repeated manifest read at operation 11. One performed that refresh after a write. The other already performed more reads before the write. There is no general guarantee that these reads commute with the write. No refresh was removed and no effect reordered for compilation.

## Accounting and verification

The sole sampling IDs were `deepseek-ai/DeepSeek-V4.1-Flash-1214:peft:262144` and `Qwen/Qwen3.5-4B:peft:262144`. Tinker capabilities, tokenizer file hashes and observed request token counts were checked. [Published rates](https://tinker-docs.thinkingmachines.ai/tinker/models.json) matched B18. All 2,431 B19 reservations settled, totaling $0.49007225 at full prefill rates. Cumulative exposure is $0.88277715 including $0.00030660 outstanding from B18, leaving $199.11722285 under the $200 cap. The exact invoice including any cache discount remains unknown. The active ledger was appended to. All 1,516 B18 rows match the original snapshot field for field.

- [Paired case rows](paired.csv), [aggregate results](summary.json), [verification and failure counts](verification.json), [baseline output](baseline.txt).
- The [reproduction archive](B19-evidence-01.zip) contains the code, original live compiler entry point, captured prompts and responses, package exports, construction diagnostics and a cumulative ledger snapshot. It contains no credential file.

To replay the saved results from this branch, run the following at the repository root with project dependencies installed. The command extracts the data into a temporary directory and leaves the active ledger untouched.

```sh
scripts=evidence/jdsl-bench-v0.1-b19
(cd "$scripts" && sha256sum -c SHA256SUMS)
scratch=$(mktemp -d)
unzip -q "$scripts/B19-evidence-01.zip" 'benchmarks/*' -d "$scratch"
root="$scratch/benchmarks/v0.1/raw/b19-01"
uv run --offline python -m jdsl_harness.eval.workflows.b19_report "$root" --ledger "$root/cumulative.sqlite" --out "$scratch/replay.json"
cmp "$scratch/replay.json" "$scripts/verification.json"
```

For full historical verification, extract the entire archive into a separate clean checkout of `cb7b32d`. Run the following from that checkout with a populated project environment.

```sh
sha256sum -c B19-SHA256SUMS
root=benchmarks/v0.1/raw/b19-01
scripts=evidence/jdsl-bench-v0.1-b19
uv run --offline python -m jdsl_harness.eval.workflows.b19_report "$root" --ledger "$root/cumulative.sqlite"
scratch=$(mktemp -d)
PYTHONPATH="$PWD" uv run --offline python "$scripts/construction_diagnostic.py" "$root" "$scratch/recheck"
PYTHONPATH="$PWD" uv run --offline python "$scripts/paired.py" "$root" "$scratch"
cmp "$scratch/paired.csv" "$scripts/paired.csv"
uv run --offline python "$scripts/summarize.py"
uv run --offline pytest -q test/test_b19.py
```

For the original baseline, run the diagnostic in the separate historical checkout.

```sh
set -eu
src=$PWD
old=$(mktemp -d /tmp/b19-baseline.XXXXXXXX)
git archive cb7b32d jdsl jdsl_harness evidence/jdsl-bench-v0.1-b18 | tar -x -C "$old"
cd "$old"
PYTHONPATH="$old" "$src/.venv/bin/python" -B "$src/evidence/jdsl-bench-v0.1-b19/reproduce_b18.py"
```

The benchmark still requires independently reviewed owner inputs, authorized baselines and isolated A5 execution for a blind six-arm claim. This run covers live direct agents and attempted A8 construction only.
