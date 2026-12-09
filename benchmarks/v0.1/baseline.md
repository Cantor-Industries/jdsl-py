# B01: pinned baseline (JDSL-Bench v0.1)

Recorded 2026-12-09. This file is the commit-specific baseline B01.2/B01.3 asks
for: exact commands, exit codes, timings, versions and the raw artifacts they
produced. Machine-readable rows live in `raw/`; the ticket inventory lives in
[`status.md`](status.md).

**No source, compiler or benchmark behavior was changed to produce this record.**
The only tree changes are this directory and the doc-accuracy commit described
in §6.

## 1. Checkout identity

| Field | Value |
| --- | --- |
| Branch | `d35-emit-residual` (local), tracking `origin/d35-emit-residual` |
| HEAD | `9f19841137c360d35fff6546ffe5866f1d610216` |
| HEAD tree | `088832c0d93e17b77257cd5dc48ec75bd913cc71` |
| `origin/master` (fetched) | `b3b129d0fc9e4d41f15a24f7117571bc1d052718` |
| `origin/master` tree | `088832c0d93e17b77257cd5dc48ec75bd913cc71` |
| Divergence | `origin/master` is **4 commits ahead** of HEAD; trees are identical |
| Working tree | clean apart from this directory (`git status --short` = `?? benchmarks/`) |
| Commits since `v0.6.4` | 59 (`git describe` → `v0.6.4-59-g9f19841`) |
| Commits on `origin/master` | 327 |

The four master-only commits are the merges of PR #34–#37 (P35 emit, gaming
example, provider endpoint, README). Because `HEAD^{tree} == origin/master^{tree}`,
the checkout is **content-identical** to `origin/master`; the baseline is valid
for both. `git rev-list --left-right --count origin/master...HEAD` = `4  0`.

## 2. Environment

| Item | Value |
| --- | --- |
| Interpreter | CPython 3.14.5 (`.venv`) |
| Platform | Linux 6.6.114.1-microsoft-standard-WSL2 x86_64, glibc 2.35 |
| uv | 0.11.19 |
| jdsl | 0.6.4 (editable) |
| openai / anthropic / mcp | 3.17.0 / 1.7.0 / 2.2.0 |
| typer / typesafe-sdk / python-dotenv | 0.27.2 / 0.7.2 / 1.2.3 |
| pytest / pytest-timeout / ruff | 9.1.1 / 2.4.0 / 0.16.8 |
| textual | 8.2.8 |
| mkdocs | 1.6.1 |
| `gh` CLI | **not installed** |
| Network | `api.github.com` reachable; `git fetch origin master` succeeded |

`python` is not on `PATH`; commands use `.venv/bin/python`. `uv run --no-sync`
resolves the same interpreter offline.

## 3. Test and lint gates

| Command | Exit | Time | Result |
| --- | --- | --- | --- |
| `.venv/bin/python -m pytest -q` | 0 | 74.2 s | `315 passed, 2 xfailed, 1 warning` |
| `.venv/bin/python -m pytest -o addopts="" -q` | 0 | 62.6 s | `315 passed, 2 xfailed, 1 warning` |
| `.venv/bin/python -m ruff check jdsl jdsl_harness examples test` | **1** | 0.06 s | **`Found 56 errors`** |
| `.venv/bin/python -m ruff check jdsl_harness` | 0 | — | `All checks passed!` |
| `.venv/bin/python -m mkdocs build --strict` | 0 | 5.0 s | clean (docs CI gate) |

### 3.1 The two xfails (both strict, no xpasses)

| Test | Reason string |
| --- | --- |
| `test/test_defect_repros.py::test_d16_constant_chosen_index_repro` | `D16 [suspected]: compiler test relies on fixed chosen index; randomizing should reveal weakness` |
| `test/test_defect_repros.py::test_d2_no_learned_guards` | `D2 [suspected]: episodes with conditional action compile without guard expression` |

Running them with `--runxfail` shows *why* they fail:

* **D2** fails on its real assertion (`assert 0 > 0`, no guard) — a valid repro.
* **D16** fails earlier, in the fixture, with
  `TypeError: Retail.list_orders() got an unexpected keyword argument 'customer_id'`
  (the fixture defines `list_orders(self, cid)`). Repaired signature alone still
  yields an **empty** IR, because the fixture emits no success verdict and
  `_pick_skeleton` (P15) only accepts `success is True`. So this xfail does not
  exercise the compiler at all. With the fixture repaired (signature + verdict),
  the compiled package emits `orders[$selected_index].id` and selects the right
  order at **both** fresh target positions (see `raw/d16-probe.txt`). **D16's
  stated suspicion is not reproduced on HEAD.** `status.md` records this.

### 3.2 Ruff is red on `master` (pre-existing)

56 errors, none in files this ticket touches:

| File | Errors |
| --- | --- |
| `jdsl/tui/templates.py` (18), `jdsl/package/proposal.py` (8), `jdsl/tui/screens.py` (5), `examples/author_behavior.py` (4) | E501, W292, I001, F401 |
| `test/*` (8 total), other `jdsl/*` (6) | mostly E501/W292/I001 |

Rule mix: 32×E501, 12×W292, 10×I001, 2×F401; 24 auto-fixable. Worst files were
last touched 2026-10-04 (`8c1d310`, `5869f88`), so this predates the P-series
work and is unrelated to the bench. `jdsl_harness/` — the tree the bench gates on
— is clean. **Not fixed here** (out of scope; would be unrelated churn). This is
recorded as a red baseline gate; see `status.md` §"Baseline failures".

## 4. Installed-wheel regression (PR #31)

Built from this source offline and installed into a clean venv with the test tree
deliberately unimportable:

```
uv build --offline                       # exit 0 → dist/jdsl-0.6.4-{whl,tar.gz}
uv venv /tmp/opencode/wheeltest --offline        # exit 0
uv pip install --offline … dist/jdsl-0.6.4-py3-none-any.whl   # exit 0
```

| Check | Result |
| --- | --- |
| `import jdsl, jdsl_harness.eval.{worlds,oracle,scripted,benchmark}, jdsl_harness.compiler` with `test` blocked | pass |
| `jdsl --help`, `importlib.metadata.version("jdsl")` | `0.6.4` |
| Full suite against the installed wheel (`copy test/`, `PYTHONPATH`, `-p no:cacheprovider`) | **`315 passed, 2 xfailed`** in 64.0 s |
| `run_benchmark([1], worlds=[w0,w1,w2,wb])` from the wheel | identical summary to source |

Collection first failed only because the wheel venv lacked optional `textual`
and the repo `examples/`; installing `textual` and copying `examples/` fixed
collection. That is an environment prerequisite of the *test suite*, not a
packaging defect (the wheel itself imports without either).

`dist/` is git-ignored, so the new `0.6.4` artifacts are not committed.

## 5. P30 re-run and capture-tier checks (B01.3)

Raw JSON in `raw/`. Every file is byte-identical across repeated runs (checked by
re-running each probe twice and comparing parsed JSON).

| Artifact | Probe | Result |
| --- | --- | --- |
| `raw/p30-legacy-v0.json` | `probes/p30_legacy_v0.py` | Reproduces `docs/p30_baselines.md` exactly: W0/W1/WB ref P/R 1.0, W1 residual 1.0, W2 guard 0.0, `replay_coverage` 1.0 everywhere |
| `raw/p30-infer-residuals-on.json` | `probes/p30_infer_residuals_on.py` | The v0 runner takes **no flags** (E04), so flag-on rows come from the direct API. IR is byte-identical to flag-off on W0/W2 (negative control); residual recovered on W1/WB |
| `raw/p30-w1-host-import.json` | `probes/p30_w1_host_import.py` | W1's native generator emits a `predict` decision; a host-style capture has none. Flag **off**: literal `orders[1].id`, replay **5/6**, `ok=False`. Flag **on**: `orders[$selected_index].id`, replay 3/3, `ok=True` |
| `raw/d16-probe.txt` | inline (see §3.1) | D16 fixture bug + non-reproduction |

Key caveat for the legacy numbers: they are **in-sample trainer replay**, not
held-out execution. E01–E04 (below) mean the 1.0 precision/recall figures are
weaker evidence than they look; v0 rows are preserved, not re-interpreted.

## 6. Audit findings (E01–E10) reproduced

`probes/audit_findings.py` prints one line per finding. All ten reproduce:

| ID | Verdict | Observed on HEAD |
| --- | --- | --- |
| E01 | reproduced | Swapping the same three ref paths across consumer slots still scores precision/recall 1.0 |
| E02 | reproduced | `input_accuracy` is `1.0` even for an IR whose only input is a wrong constant; `spurious_rate` is ref-only |
| E03 | reproduced | A spurious guard+predict in W0 returns `None` (not penalized) because W0 truth has no guard/residual keys |
| E04 | reproduced | `run_benchmark(seeds, n_episodes, worlds)` has no flags; `_FIELDS` lacks `input_accuracy`; `summarise` has no per-cell denominators |
| E05 | reproduced | `replay_checks=0` → `replay_coverage=1.0`, `ok=True` |
| E06 | reproduced | Guard replay evaluates `ep.steps[-1].state_before` and auto-passes when `not ep.success` |
| E07 | reproduced | Identical payloads under `ep_0…ep_7` split into train `[0,1,3,4,5,6,7]` / held `[2]` |
| E08 | reproduced | `World` protocol has no `reset`/`caller_input`/`check`/`bind_tools` |
| E09 | reproduced | `detect_residual_candidates` takes `paths[0]` and skips `_arg*` positional slots |
| E10 | reproduced | No-success compile → 0-child sequence + note; the loader *rejects* it (so it is not deployable today) |
| E-extra | reproduced | Unlisted file, path traversal and consistent digest tampering all **load**; `Predict._coerce` accepts `True` as an int and ignores `maximum` |

E11 (status drift) is this ticket + the §7 doc commit. E12 (licensing) is an
owner decision — see `status.md`.

## 7. Doc-accuracy changes (B01.5, separate commit)

Stale statements corrected to match HEAD, no licensing text touched:

* `jdsl_harness/compiler/verify.py` module docstring — said replay *promotes* to
  E4; P16 made `promote_replay_verified` a no-op.
* `docs/code/compiler.md` — E4 grade table row and "replay checks can promote
  provenance from E1/E2 to E4".
* `docs/harness.md` — Known-Limitations table still marked P02/P03/P04/P05 as
  `xfail`; they pass on HEAD. P07 noted as a fixture bug, not a compiler repro.
* `docs/p30_baselines.md` — **append only**: a B01 caveat section stating the
  numbers are in-sample trainer replay and are affected by E01–E04.

## 8. How to reproduce

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check jdsl jdsl_harness examples test   # red, pre-existing
.venv/bin/python benchmarks/v0.1/probes/audit_findings.py
for p in p30_legacy_v0 p30_infer_residuals_on p30_w1_host_import; do
  .venv/bin/python benchmarks/v0.1/probes/$p.py
done
```

All probes are offline and deterministic; none writes outside a temp dir.
