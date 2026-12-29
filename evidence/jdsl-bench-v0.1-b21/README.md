# B21 · Preliminary paper, supplementary audit and procedural memory

[Read the paper](PAPER.md) · [Inspect the frozen development protocol candidate](PROTOCOL.md) · [See all control outcomes](audit.json)

The primary result remains [B20](../jdsl-bench-v0.1-b20/README.md) at `41e7b0887776ce918e60d3259fa8e6bfee8f27f9`. The 44 files in its archive still match their original hashes. This directory adds retrospective checks and three live public A2 construction artifacts. It contains no new evaluation cohort and makes no change to the official six arms.

## Audit

| Check | Original | B21 development check |
|---|---:|---:|
| B20 executions with matching actions and effects | 240 | 240, no verdict changes |
| Earlier successful DeepSeek training or direct rows replayed | 21 B18 and 38 B19 | All 59 still pass |
| Historical reference controls accepted | 150/150 | 150/150 |
| Final numeric zero replaced with Boolean false, incorrectly accepted | 76/76 | 0/76 |
| Quadratic page and calibration order reversed, accepted | 0/10 | 10/10 |

The numerical interventions execute on the original four matches. Literal arguments failed 4/4, fixed profile position failed 2/4, and substituting the training estimate failed 4/4. The saved package succeeded 4/4. The same matched public cases with different controls do not increase the sample size.

The supplementary intervals use 10,000 paired draws with seed 20, sorted case keys and interpolated percentiles. With four roots resampled inside each condition, our calls interval is −4.71% to +9.99% and our cost interval is −6.27% to +9.39%. The separately reported ranges of −4.31% to +10.13% and −5.78% to +9.50% were not reproduced exactly. The other analysis's resampling code was unavailable. Unstratified intervals are also retained. The inference about uncertainty is unchanged.

The development generator changes the association between signal and schedule in five reviewed conditions. We applied two schedules to each of ten prior inputs for D04, D05, F03 and F05 and three schedules to each of ten S04 inputs. In each group the observable prefix and the call obtaining the first distinguishing result matched. The distinguishing results came from operation status, revised crosswalk, document role, posting authority, or the second fit or solver result. The converse check varied nuisance fields within every fixed schedule. These 110 reference runs are regression controls. They are derived from public seeds, remain outside the experimental allocation and do not certify leakage absence.

## A2 construction

The three teacher requests used the [B19](../jdsl-bench-v0.1-b19/README.md) public DeepSeek construction attempts from the B20 archive. Each prompt contains the corresponding schema, policy and ten summarized action sequences with pass or fail labels. Summaries omit literal arguments and case names. The records preserve the [messages and model](A2/plan.json), [data](A2/D.json), [finance](A2/F.json), [science](A2/S.json), [price snapshot](A2/price.json) and [ledger exposure](A2/exposure.json). Treat the generated prose as fallible guidance. No efficacy claim is available.

| Family | Inputs | Outputs | Ledger ID | Estimated USD |
|---|---:|---:|---:|---:|
| Data | 2,218 | 137 | 7104 | 0.00096810 |
| Finance | 2,361 | 187 | 7105 | 0.00108815 |
| Science | 1,373 | 138 | 7106 | 0.00067375 |
| Total | 5,952 | 462 | | 0.00273000 |

The existing Tinker adapter confirmed the authorized model and tokenizer, tokenized each request two ways and checked the [public price list](https://tinker-docs.thinkingmachines.ai/tinker/models.json) before dispatch. The ledger reserved each request at full prefill and the 256-token output ceiling. All three settled. Cumulative full-rate exposure was $1.51999680, including $0.00030660 of prior unresolved reservations. Exact invoicing is unknown. No credentials or unredacted provider sessions are included.

The public A2 adapter includes the procedure in every model turn, preserves original typed calls and records actual delivered messages and usage. Its integration test uses a double and intentionally returns a malformed second response. Only the teacher calls above are new live evidence. An independent A4 submission, a verified external A5 execution boundary, signed review, owner-controlled cases and a joint A8 and selective evaluation remain outstanding.

## Reproduce without network access or provider credentials

Run from the repository root in an environment with the project dependencies installed.

```sh
sha256sum -c evidence/jdsl-bench-v0.1-b21/SHA256SUMS
UV_OFFLINE=1 uv run python -m jdsl_harness.eval.workflows.b21_audit | cmp - evidence/jdsl-bench-v0.1-b21/audit.json
UV_OFFLINE=1 uv run pytest -q test/test_b21.py
```

The tests also reconstruct the teacher prompts, verify the saved responses against their frozen digests and recalculate token costs. New live sampling is excluded from reproduction. The one-time construction command used the original provider environment and the exact B20 ledger state. It refuses repeat dispatch after settlement.

```sh
/tmp/jdsl-b18-provider/bin/python -B -m jdsl_harness.eval.workflows.b21_memory --tokenizers /tmp/jdsl-b18-tokenizers --pricebook /tmp/jdsl-b21-prices-01.json --live-output benchmarks/v0.1/raw/b21-01/A2
```
