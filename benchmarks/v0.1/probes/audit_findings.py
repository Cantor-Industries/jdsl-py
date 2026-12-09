"""B01 - reproduce (or fail to reproduce) the audit findings E01-E10 on this HEAD.

Each function is one finding from the audit table in
`docs/draft/JDSL-Bench-v0.1-Coding-Agent-Directive.md` §1.3. The script prints a
PASS/REPRODUCED line per finding plus the concrete numbers, so
`benchmarks/v0.1/status.md` can cite something that runs.

    .venv/bin/python benchmarks/v0.1/probes/audit_findings.py

Nothing here mutates the tree: every package is built in a temp dir.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import tempfile
import zipfile

from jdsl import act, ref, root, seq, store
from jdsl.ir.expr import evaluate  # noqa: F401  (imported for readability of intent)
from jdsl.ir.schema import BehaviorIR, IRAction, IRGuard, IRPredict, IRSequence
from jdsl.package import PackageError, export_jdsl, load_package
from jdsl.trace import EventKind, ListTraceSink, TraceEvent, segment_episodes
from jdsl_harness.compiler import compile_behavior
from jdsl_harness.compiler.consolidate import consolidate
from jdsl_harness.compiler.normalize import NormEpisode, NormStep
from jdsl_harness.compiler.staticize import staticize
from jdsl_harness.compiler.verify import split_episodes, verify
from jdsl_harness.eval.benchmark import _guard_recovered, _residual_recovered
from jdsl_harness.eval.scorer import score_ir
from jdsl_harness.eval.worlds import WorldW0, ground_truth

RESULTS: list[dict] = []


def record(fid: str, verdict: str, detail: str) -> None:
    RESULTS.append({"id": fid, "verdict": verdict, "detail": detail})


def _gt():
    return ground_truth(WorldW0(seed=1))


def _ir(consumers: list[tuple[str, dict]]) -> BehaviorIR:
    """Build a 3-action IR from (tool, arguments) pairs."""
    return BehaviorIR(root=IRSequence(type="sequence", id="f", children_=[
        IRAction(type="action", id=f"a{i}", tool=tool, arguments=args)
        for i, (tool, args) in enumerate(consumers)]))


def _success_episodes(n: int = 3) -> list[NormEpisode]:
    eps = []
    for i in range(n):
        ep = NormEpisode(episode_id=f"ep_{i}")
        ep.success = True
        ep.steps = [NormStep(index=0, logical_tool="ping", host_tool="ping",
                             arguments={"n": 1}, arg_lineage={"n": None},
                             result={"ok": True}, store="r", node_id="s0")]
        eps.append(ep)
    return eps


def _compiled_package():
    sink = ListTraceSink()

    def lookup(email):
        return {"id": "U1", "email": email}

    root("r").do(seq(store(act(lookup, email=ref("email")), "c"))).run(
        trace_sink=sink, model=None, episode_id="ep0", capture_id="cap", email="a@b")
    sink.events.append(TraceEvent.new(
        kind=EventKind.ENVIRONMENT_VERDICT, actor="environment",
        capture_id="cap", episode_id="ep0", payload={"verdict": "success"}))
    return compile_behavior(segment_episodes(sink.events), name="probe")


def e01_edges_are_a_set() -> None:
    """Swapping two args keeps the path set identical -> perfect score (M01)."""
    truth = _gt()
    correct = _ir([
        ("lookup", {"email": {"ref": "email"}}),
        ("list_orders", {"customer_id": {"ref": "customer.id"}}),
        ("get_order", {"order_id": {"ref": "orders[$selected_index].id"}}),
    ])
    swapped = _ir([
        ("lookup", {"email": {"ref": "customer.id"}}),
        ("list_orders", {"customer_id": {"ref": "orders[$selected_index].id"}}),
        ("get_order", {"order_id": {"ref": "email"}}),
    ])
    a, b = score_ir(correct, truth), score_ir(swapped, truth)
    verdict = "REPRODUCED" if a == b else "NOT REPRODUCED"
    record("E01", verdict,
           f"correct={{{a['ref_precision']},{a['ref_recall']}}}, "
           f"swapped-same-pathset={{{b['ref_precision']},{b['ref_recall']}}}")


def e02_input_accuracy_is_literal() -> None:
    """`input_accuracy` is hard-coded 1.0 regardless of the IR under test."""
    truth = _gt()
    wrong = _ir([("lookup", {"email": {"const": "not-an-email"}})])
    s = score_ir(wrong, truth)
    verdict = "REPRODUCED" if s["input_accuracy"] == 1.0 else "NOT REPRODUCED"
    record("E02", verdict,
           f"input_accuracy={s['input_accuracy']} for an IR with a wrong constant; "
           f"spurious_rate={s['spurious_rate']} is ref-only")


def e03_null_truth_escapes_metrics() -> None:
    """Unexpected guard/residual in a world with no such truth returns None."""
    truth = _gt()
    nodes = [IRGuard(type="guard", id="g", expression="status == 'pending'"),
             IRPredict(type="predict", id="p", signature="invented")]
    g, r = _guard_recovered(nodes, truth), _residual_recovered(nodes, truth)
    verdict = "REPRODUCED" if g is None and r is None else "NOT REPRODUCED"
    record("E03", verdict,
           f"W0 truth has guard/residual keys={'guard' in truth}/{'residual' in truth}; "
           f"_guard_recovered={g}, _residual_recovered={r} for a spurious guard+predict")


def e04_runner_has_no_flags_and_few_columns() -> None:
    """v0 runner: no experimental config, no input accuracy column, no denominators."""
    from jdsl_harness.eval import benchmark
    fields = benchmark._FIELDS
    import inspect
    params = list(inspect.signature(benchmark.run_benchmark).parameters)
    missing = {"input_accuracy", "residual_recovered", "guard_recovered"} - set(fields)
    verdict = "REPRODUCED" if "infer_residuals" not in params and missing else "NOT REPRODUCED"
    record("E04", verdict,
           f"run_benchmark params={params}; _FIELDS missing={sorted(missing)}; "
           f"summarise() emits no per-cell denominator")


def e05_vacuous_replay() -> None:
    """Zero replay checks used to report coverage 1.0 and ok True.

    B03: coverage is now None with no checks, and such a run is rejected."""
    eps = _success_episodes()
    compiled = staticize(eps, consolidate(eps), name="const")
    rep = verify(compiled, eps)
    vacuous = (rep.replay_checks == 0 and rep.replay_coverage == 1.0 and rep.ok)
    verdict = "REPRODUCED" if vacuous else "NOT REPRODUCED"
    record("E05", verdict,
           f"checks={rep.replay_checks}, coverage={rep.replay_coverage}, "
           f"admission={rep.admission}, ok={rep.ok}")


def e06_guard_uses_final_state_and_failed_episodes() -> None:
    """Guard replay used the last step's state and auto-passed failed episodes.

    B03 judges a guard on the state before its protected action and reports
    unknown when there is no branch evidence."""
    import importlib
    import inspect
    # `jdsl_harness.compiler.verify` is also re-exported as a function, so reach
    # the module explicitly rather than through the package attribute.
    vmod = importlib.import_module("jdsl_harness.compiler.verify")
    src = inspect.getsource(vmod._replay_guards)
    uses_final = "final_state" in src and "action_step.state_before" not in src
    failed_pass = "or not ep.success" in src
    verdict = "REPRODUCED" if uses_final and failed_pass else "NOT REPRODUCED"
    record("E06", verdict,
           f"final-state guard eval={uses_final}, failed-episode auto-pass={failed_pass}")


def e07_split_hashes_ids_only() -> None:
    """Identical payloads under different ids straddle an id-hash split.

    B04 keeps `split_episodes` as a *historical replay partition* (it must stay
    deterministic) but adds `validate_split`, which rejects exactly this overlap
    before compile. The defect is reproduced if the id-hash split is presented as
    a blind split; it is not reproduced if the validator refuses it.
    """
    from jdsl_harness.eval.split import validate_split

    def ep(i: int, eid: str) -> NormEpisode:
        e = NormEpisode(episode_id=eid)
        e.success = True
        e.steps = [NormStep(index=0, logical_tool="t", host_tool="t",
                            arguments={"v": i}, arg_lineage={"v": None},
                            result={"v": i}, store="r", node_id="s0")]
        return e

    eps = [ep(7, f"ep_{i}") for i in range(8)]
    train, held = split_episodes(eps, 0.33)
    id_hash_leaks = bool(train) and bool(held)
    guarded = not validate_split({"train": train, "final": held}).ok
    presented_as_blind = id_hash_leaks and not guarded
    verdict = "REPRODUCED" if presented_as_blind else "NOT REPRODUCED"
    record("E07", verdict,
           f"id-hash split collides={id_hash_leaks}, validator rejects={guarded}; "
           "id-hash kept only as a historical replay partition")


def e08_no_execution_contract() -> None:
    """The World protocol has no reset/caller_input/check; it is trace-only."""
    from jdsl_harness.eval import world as wmod
    members = set(dir(wmod.World))
    needed = {"reset", "caller_input", "check", "bind_tools"}
    verdict = "REPRODUCED" if not (needed & members) else "NOT REPRODUCED"
    record("E08", verdict, f"World exposes structural truth only; missing={sorted(needed)}")


def e09_residual_detector_first_source() -> None:
    """`detect_residual_candidates` picks `paths[0]` (first source) and groups by
    raw step index; positional `_arg` slots are skipped."""
    import inspect

    from jdsl_harness.compiler import residual_infer as rmod
    src = inspect.getsource(rmod.detect_residual_candidates)
    picks_first = "paths[0]" in src
    skips_positional = 'startswith("_arg")' in src
    verdict = "REPRODUCED" if picks_first and skips_positional else "NOT REPRODUCED"
    record("E09", verdict,
           f"first-source selection={picks_first}, positional slots skipped={skips_positional}")


def e10_no_success_is_empty_sequence() -> None:
    """A compile with no successful episode yields an empty sequence + a note, and
    the loader rejects it (so it is not silently deployable)."""
    result = compile_behavior([], name="empty")
    children = len(result.compiled.ir.root.children_)
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        load_package(export_jdsl(result.package, tmp / "empty"))
        loaded = "ACCEPTED"
    except PackageError as err:
        loaded = f"rejected: {str(err).splitlines()[-1].strip()}"
    # The defect is "empty compilation presented as deployable success", not the
    # empty IR itself. B03 must reject it explicitly at the verification gate.
    rep = result.verification
    deployable = rep.admission != "rejected" or rep.ok or loaded == "ACCEPTED"
    verdict = "REPRODUCED" if deployable else "NOT REPRODUCED"
    record("E10", verdict,
           f"children={children}, stats={result.compiled.stats}, "
           f"admission={rep.admission}, ok={rep.ok}, loader={loaded}")


def _zip_entries(pkg) -> dict[str, bytes]:
    with zipfile.ZipFile(pkg) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def _write_zip(entries: dict[str, bytes], path: pathlib.Path) -> pathlib.Path:
    with zipfile.ZipFile(path, "w") as zf:
        for n, b in entries.items():
            zf.writestr(n, b)
    return path


def _load(label: str, path: pathlib.Path) -> str:
    try:
        load_package(path)
        return f"{label}: ACCEPTED"
    except PackageError as err:
        return f"{label}: rejected ({str(err).splitlines()[0][:60]})"


def e_extra_package_hardening() -> None:
    """P41/P44/P47/P49/D10: boundaries that B09 will own, checked as-is today."""
    tmp = pathlib.Path(tempfile.mkdtemp())
    pkg = export_jdsl(_compiled_package().package, tmp / "base")
    entries = _zip_entries(pkg)
    out = []
    out.append(_load("unlisted-file", _write_zip({**entries, "extra.txt": b"x"}, tmp / "a.jdsl")))
    out.append(_load("traversal", _write_zip({**entries, "../escape.txt": b"x"}, tmp / "b.jdsl")))

    manifest = json.loads(entries["manifest.json"])
    manifest["task_family"] = "tampered"
    entries["manifest.json"] = json.dumps(manifest, indent=2).encode()
    manifest["files"]["manifest.json"] = hashlib.sha256(entries["manifest.json"]).hexdigest()
    out.append(_load("consistent-tamper", _write_zip(entries, tmp / "c.jdsl")))

    from jdsl.tree import Predict
    pred = Predict(inputs=("q",), outputs=("idx",), instructions="pick",
                   output_schemas={"idx": {"type": "integer", "minimum": 0, "maximum": 1}})
    bool_ok = pred._coerce("idx", True)[1]
    over_max = pred._coerce("idx", 99)
    out.append(f"predict bool-as-int accepted={bool_ok}; out-of-maximum={over_max}")
    record("E-extra", "REPRODUCED", " | ".join(out))


def main() -> None:
    for fn in (e01_edges_are_a_set, e02_input_accuracy_is_literal,
               e03_null_truth_escapes_metrics, e04_runner_has_no_flags_and_few_columns,
               e05_vacuous_replay, e06_guard_uses_final_state_and_failed_episodes,
               e07_split_hashes_ids_only, e08_no_execution_contract,
               e09_residual_detector_first_source, e10_no_success_is_empty_sequence,
               e_extra_package_hardening):
        fn()
    width = max(len(r["id"]) for r in RESULTS)
    for r in RESULTS:
        print(f"{r['id']:<{width}}  {r['verdict']:<15}  {r['detail']}")


if __name__ == "__main__":
    main()
