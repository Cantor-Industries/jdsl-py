# JDSL-Bench v0.1 • frozen science A8 audit

**The saved C package passed the supplementary evidence checks on all 20 retained journals and all 16 new cases.** No recorded verdict changed. The order controls exposed 186 cases where the original checker accepted evidence that arrived too late. These are public development diagnostics, separate from the official 10/20 allocation.

## Which run was verified

The evidence is in [a8-evidence-01](../a8-evidence-01/). The proposed build target `a8-evidence-02` was absent. No result here is attributed to it. The retained [verify.py](../a8-evidence-01/verify.py) resolves inputs from its own directory. [pair.py](../a8-evidence-01/pair.py) would capture two public S04 roots (634819104770 and 163980494400) and compile singles and a pair in temporary storage. It reads no saved C results and was inspected only.

The [provenance record](provenance.json) links the verifier's actual reads, source comparison, construction evidence and grid. The source patch matches HEAD `24ad255cb85b969fd338267558ef12f6a6d10c7b` plus the existing tracked and untracked source edits. The saved verification reports 784/784. All 16 C construction traces matched reference reconstruction, including support for 13 guards. No package was rebuilt.

| File under a8-evidence-01 | SHA-256 of file bytes |
|---|---|
| [manifest.json](../a8-evidence-01/manifest.json) | `137a1e5ded9f9200e8f37aec1f13dc264506c4738f9d99db0ba6f39ba622831b` |
| [source.patch](../a8-evidence-01/source.patch) | `990198e3b19a1922aa010d3d6055ee3e851c2b4bd7627093841c31eb656689e8` |
| [support-ledger.json](../a8-evidence-01/support-ledger.json) | `70cfa8babfc3e0669bf4ee7985f68824a5747ea25b9ab9809cd38dd5136c0fa2` |
| [C/A8.jdsl](../a8-evidence-01/C/A8.jdsl) | `c8844d1e70e20fd1bb31b654393f46e81047c44fb5cbff2cc068bd8599612d87` |
| [C/grid/runs.jsonl](../a8-evidence-01/C/grid/runs.jsonl) | `ccd8d68c52dc6d16277fa66842026592d5f0853e49b98286fc5573a2067fd128` |

The [rejected draft](../a8-evidence-00/conflict.json) stopped before fitting. S02-260504332851844 and S02-195518031127 shared a normalized shape. The replacement generator `a8-evidence-disjoint-v2` reproduced the 20 saved manifest seeds. No evaluation case was replaced in this audit.

## Evidence at the decision

The supplied script fragment ended in the exception handler. [The separate audit](science_order_audit.py) completes it and adds controls. It requires two calibrations before validation and one decision followed by publication. A fresh host replays the prefix through the decision and publishes immediately with the recorded arguments. The unchanged checker must accept both the full trace and this prefix. Independent reads may be reordered.

| C construction traces and controls | Total | Original accepts | Supplementary accepts |
|---|---:|---:|---:|
| Intact references | 16 | 16 | 16 |
| Reversed independent reads | 14 | 14 | 14 |
| Premature decision | 162 | 158 | 0 |
| Premature validation | 28 | 28 | 0 |
| One missing prerequisite | 162 | 0 | 0 |
| Missing decision or publication | 32 | 0 | 0 |

[All 414 control outcomes](controls.json) include host errors. Dispatch failed in 4 premature decisions, 32 prerequisite omissions and 16 terminal omissions. These count as rejected controls.

## Evaluation

Each cell gives passes under both checks over the cases on that path. [Every case](cases.csv) and [operation checks](checks.json) are retained.

| Reference path | Original journals | New panel |
|---|---:|---:|
| Rate completion | 4/4 | 2/2 |
| Decay completion | 5/5 | 2/2 |
| Profile refusal | 5/5 | 2/2 |
| Rank refusal | 0 cases | 2/2 |
| Domain refusal | 2/2 | 2/2 |
| Fit exhaustion | 2/2 | 2/2 |
| Successful restart | 1/1 | 2/2 |
| Solver exhaustion | 1/1 | 2/2 |
| **Total** | **20/20** | **16/16** |

**Original journals.** All 222 operations replayed on matching fresh hosts. Case, ordinal, action binding, name, arguments, result and effects matched. The host has no separate operation UUID. The saved, replayed original and supplementary verdicts were all 20/20. There was no offending operation. Ten numerical completions and ten justified refusals had zero unexpected effects. Maximum absolute numerical error was 3.79 × 10⁻¹⁴. A8 was not invoked again for these cases.

**New panel.** [Predeclared roots](panel/predeclared.json), [separation checks](panel/overlap.json) and [independent classifications](panel/references.json) preceded the [freeze](panel/frozen.json) with SHA-256 `ac4764b8d8727a04425659fb27badd893dc4dde7d697ab3699bf704e1ec6cde4`. The saved bytes ran once per case. [All 16 journals](panel/execution/complete.json) cover 194 operations, six numerical completions and ten justified refusals with zero unexpected effects. Maximum absolute numerical error was 5.68 × 10⁻¹⁴. The profile pair covers ambiguous candidates and incompatible units. S03-1500000000704 and S03-1500000000802 both calibrated at calls 3 and 5, validated one distinct time at 6, refused for rank at 7 and published at 8. Neither fitted a model or staged a number.

**Limits.** No overlap was found against 130 prior roots and the additional legacy checks. The separate `a8-family-02/grid/runs.jsonl` was unavailable for direct inspection. The successful restart path supplies literal `0.0` to the uncertainty estimate and stages the literal bound `1e-8`. They matched the three observed restarts. This does not demonstrate dynamic binding for other residuals or bounds. No fixes or further cases were attempted.

[Commands and verified inputs](COMMANDS.md) · [Machine-readable totals](summary.json)
