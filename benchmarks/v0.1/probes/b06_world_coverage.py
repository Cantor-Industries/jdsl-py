"""B06: world coverage, ambiguity/noise (W3), negative control (WN), reporting.

Reproduces the acceptance items on the public suite and records them:

* W3 compiles the real dataflow despite coincident decoys, a duplicate source
  and an inserted detour — and the decoy ref is *scored* as spurious, not hidden;
* WN invents no dataflow and is judged by abstention (``zero_invented``);
* W3 has an independent truth and a negative mutation that loses recall;
* noise injection changes trajectories, preserves truth, and the compiler still
  reconstructs the real chain;
* rows are reported per world **and** per capture tier, with the
  ``infer_residuals`` flag on and off kept apart.

This is development evidence on public worlds, not model competence.

    .venv/bin/python benchmarks/v0.1/probes/b06_world_coverage.py \
        > benchmarks/v0.1/raw/b06-world-coverage.txt
"""
from __future__ import annotations

import copy

from jdsl.ir.schema import IRAction
from jdsl_harness.compiler import compile_behavior, normalize_all
from jdsl_harness.eval.benchmark import (
    capture_tier,
    run_benchmark,
    summarise_by_flag,
    summarise_by_tier,
)
from jdsl_harness.eval.noise import NoiseConfig, inject_noise, mislabel_success
from jdsl_harness.eval.scoring_v1 import ground_truth_v1, score_ir_v1
from jdsl_harness.eval.world import get_world
from jdsl_harness.eval.world_w3 import WorldW3, ground_truth_w3
from jdsl_harness.eval.world_wn import WorldWN, ground_truth_wn

SEEDS = [1, 2, 3]
ALL_WORLDS = ["w0", "w1", "w2", "wb", "w3", "wn"]


def _ref_of(ir, tool: str, arg: str) -> str | None:
    for node in ir.walk():
        if isinstance(node, IRAction) and node.tool == tool:
            spec = node.arguments.get(arg)
            if isinstance(spec, dict) and "ref" in spec:
                return spec["ref"]
    return None


def section(title: str) -> None:
    print(f"\n== {title} ==")


def main() -> None:
    print("Tier: development evidence on public worlds (not blind, not model")
    print("competence). W3/WN are native captures; host-import is labelled apart.")

    # -- per-world / per-tier metrics --------------------------------------
    rows = []
    for key in ALL_WORLDS:
        rows += run_benchmark(SEEDS, n_episodes=3, worlds=[key])["results"]
    section("per-world metrics (native tier)")
    print(f"  {'world':4} {'ok':5} {'cov':6} {'v1 P':6} {'v1 R':6} "
          f"{'spur':6} {'resR':5} {'guardR':6} {'zero':5} {'caps':5}")
    for key in ALL_WORLDS:
        row = next(r for r in rows if r["world"] == key)
        print(f"  {key:4} {str(row['compile_ok']):5} {row['replay_coverage']:<6} "
              f"{str(row['v1_ref_precision']):6} {str(row['v1_ref_recall']):6} "
              f"{row['v1_structural_spurious_rate']:<6.3f} "
              f"{str(row['v1_residual_recall']):5} {str(row['v1_guard_recall']):6} "
              f"{str(row['v1_zero_invented']):5} {str(row['caps_match']):5}")

    section("tier split (no blended average across tiers)")
    by_tier = summarise_by_tier(rows)
    for key in ALL_WORLDS:
        for tier, metrics in sorted(by_tier[key].items()):
            print(f"  {key:4} {tier:12} n={metrics['n_rows']:.0f} "
                  f"ref_precision={metrics.get('v1_ref_precision')} "
                  f"spurious={metrics.get('v1_structural_spurious_rate'):.3f}")

    # -- W3: ambiguity and noise -------------------------------------------
    section("W3: real dataflow survives coincident decoys, a duplicate source, a detour")
    for seed in SEEDS:
        world = WorldW3(seed=seed)
        truth = ground_truth_w3(world)
        compiled = compile_behavior(world.generate_episodes(4), name=f"w3_{seed}")
        ir = compiled.compiled.ir
        score = score_ir_v1(ir, ground_truth_v1(world))
        print(f"  seed={seed} compile_ok={compiled.verification.ok} "
              f"customer->list_orders={_ref_of(ir, 'list_orders', 'customer_id')} "
              f"->get_order={_ref_of(ir, 'get_order', 'order_id')}")
        print(f"    decoy_tool={truth['decoy_tool']} decoy_value={truth['decoys'][0]} "
              f"duplicate_source={truth['duplicate_source']} detour={truth['detour_tool']}")
        print(f"    scored: ref_recall={score['ref_recall']} "
              f"ref_precision={score['ref_precision']} "
              f"structural_spurious={score['structural_spurious_rate']:.3f}")
        print(f"    decoy ref emitted: "
              f"{_ref_of(ir, truth['decoy_tool'], 'reference')} "
              f"(a coincidence counted against precision, not hidden)")

    section("W3: independent truth + negative mutation loses recall")
    world = WorldW3(seed=5)
    truth_v1 = ground_truth_v1(world)
    good_ir = compile_behavior(world.generate_episodes(4), name="w3_good").compiled.ir
    good = score_ir_v1(good_ir, truth_v1)
    mutated = copy.deepcopy(good_ir)
    target = next(n for n in mutated.walk()
                  if isinstance(n, IRAction) and n.tool == "get_order")
    target.arguments["order_id"] = {"ref": "archive[0].id"}
    bad = score_ir_v1(mutated, truth_v1)
    print(f"  good ref_recall={good['ref_recall']} ref_fp={good['ref_fp']}")
    print(f"  mutated (get_order -> archive[0].id) ref_recall={bad['ref_recall']} "
          f"ref_fp={bad['ref_fp']}")
    print(f"  truth is compiler-free: refs={truth_v1['edges']}")

    section("W3: the residual selection is recovered, not the first source")
    for seed in SEEDS:
        world = WorldW3(seed=seed)
        compiled = compile_behavior(world.generate_episodes(4), name=f"w3_{seed}",
                                    infer_residuals=True)
        flags = [f.to_dict() for f in compiled.residual_flags]
        summary = [(f["tool"], f["list_root"], f["path_template"],
                    f["ambiguous_sources"]) for f in flags]
        print(f"  seed={seed} flags={summary}")

    section("ambiguity: two sources explain every value -> no guess, even above the floor")
    from jdsl_harness.compiler.consolidate import consolidate
    from jdsl_harness.compiler.residual_infer import detect_residual_candidates
    from jdsl_harness.compiler.staticize import staticize

    shared = [{"id": "ord-a"}, {"id": "ord-b"}]
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    def _amb(eid: str, chosen: int):
        ep = NormEpisode(episode_id=eid)
        ep.success, ep.source_digest = True, f"{eid}-digest"
        ep.steps = [
            NormStep(index=0, logical_tool="_list_orders", host_tool="_list_orders",
                     arguments={"customer_id": "c"}, arg_lineage={"customer_id": None},
                     result=shared, store="orders", state_before={}),
            NormStep(index=1, logical_tool="_read_item", host_tool="_read_item",
                     arguments={"order_id": shared[chosen]["id"]},
                     arg_lineage={"order_id": None}, result={"id": shared[chosen]["id"]},
                     state_before={"orders": shared, "archive": shared,
                                   "selected_index": chosen}),
        ]
        return ep
    amb = [_amb(f"e{i}", i % 2) for i in range(4)]
    amb_flags = detect_residual_candidates(amb)
    amb_comp = staticize(amb, consolidate(amb), name="amb", infer_residuals=True,
                         residual_flags=amb_flags)
    amb_actions = {n.tool: n.arguments for n in amb_comp.ir.walk()
                   if isinstance(n, IRAction)}
    print(f"  flag: sources={amb_flags[0].ambiguous_sources} "
          f"support={amb_flags[0].support} ambiguous={amb_flags[0].ambiguous}")
    print(f"  emitted ref={amb_actions['_read_item']['order_id']} "
          f"(no $, no guess)")

    section("multiple simultaneous selections: one output variable each, correct values")
    from jdsl import act, ref, root, seq, store
    from jdsl.context import RunContext
    from jdsl.ir.lower import RuntimeBindings, lower
    from jdsl.ir.schema import IRPredict
    from jdsl.trace import ListTraceSink, TraceEvent, segment_episodes
    from jdsl_harness.eval.scripted import ScriptedModel

    list_a = [{"id": "a0"}, {"id": "a1"}]
    list_b = [{"id": "b0"}, {"id": "b1"}]
    seen_pair: dict[str, str] = {}

    def _list_a(customer_id):
        return list_a

    def _list_b(customer_id):
        return list_b

    def _pair(a_id, b_id):
        seen_pair["a"], seen_pair["b"] = a_id, b_id
        return {"a": a_id, "b": b_id}

    pair_sink = ListTraceSink()
    for i, (ia, ib) in enumerate([(0, 1), (1, 0), (0, 1)]):
        root("r").do(seq(
            store(act(_list_a, customer_id=ref("c")), "A"),
            store(act(_list_b, customer_id=ref("c")), "B"),
            store(act(_pair, a_id=list_a[ia]["id"], b_id=list_b[ib]["id"]), "pair"),
        )).run(trace_sink=pair_sink, model=ScriptedModel("0"),
               episode_id=f"ep_{i}", capture_id="cap_pair", c="c")
        pair_sink.events.append(TraceEvent.new(
            kind="environment.verdict", actor="environment", capture_id="cap_pair",
            episode_id=f"ep_{i}", payload={"verdict": "success"}))
    pair_eps = segment_episodes(pair_sink.events)
    pair_comp = compile_behavior(pair_eps, name="pair", infer_residuals=True)
    pair_predicts = [n for n in pair_comp.compiled.ir.walk() if isinstance(n, IRPredict)]
    outputs = [pair_comp.compiled.ir.signatures[p.signature].output.name
               for p in pair_predicts]
    pair_tree = lower(pair_comp.compiled.ir, RuntimeBindings(
        tools={"_list_a": _list_a, "_list_b": _list_b, "_pair": _pair}))
    pair_ctx = RunContext(blackboard={"c": "c"}, model=ScriptedModel("0", "1"))
    pair_status = pair_tree.tick(pair_ctx)
    print(f"  predicts={len(pair_predicts)} output_vars={outputs} "
          f"distinct={len(set(outputs)) == len(outputs)}")
    print(f"  pair(a,b)=({seen_pair['a']},{seen_pair['b']}) "
          f"expected (a0,b1) status={pair_status}")

    section("support counts contradicting groups, not only positive matches")
    from jdsl_harness.compiler.residual_infer import detect_residual_candidates

    values = [{"id": "ord-a"}, {"id": "ord-b"}, {"id": "ord-c"}]

    def _slot_episode(eid: str, value: str):
        ep = NormEpisode(episode_id=eid)
        ep.success, ep.source_digest = True, f"{eid}-digest"
        ep.steps = [
            NormStep(index=0, logical_tool="_list_orders", host_tool="_list_orders",
                     arguments={"customer_id": "c"}, arg_lineage={"customer_id": None},
                     result=values, store="orders", state_before={}),
            NormStep(index=1, logical_tool="_read_item", host_tool="_read_item",
                     arguments={"order_id": value}, arg_lineage={"order_id": None},
                     result={"id": value}, store="order", state_before={"orders": values}),
        ]
        return ep

    mixed = [_slot_episode("e0", "ord-a"), _slot_episode("e1", "ord-b"),
             _slot_episode("e2", "manual-hold"), _slot_episode("e3", "manual-review")]
    mixed_flags = detect_residual_candidates(mixed)
    print(f"  2 fit + 2 contradict -> support={mixed_flags[0].support} "
          f"fits={mixed_flags[0].fits} template={mixed_flags[0].path_template!r}")
    all_fit = detect_residual_candidates(
        [_slot_episode("f0", "ord-a"), _slot_episode("f1", "ord-b"),
         _slot_episode("f2", "ord-c")])
    print(f"  3 fit only -> support={all_fit[0].support} fits={all_fit[0].fits} "
          f"template={all_fit[0].path_template!r}")

    section("positional arg selection is flagged and rewrites to a dynamic ref")
    from jdsl_harness.compiler.consolidate import consolidate as _consolidate
    from jdsl_harness.compiler.residual_infer import detect_residual_candidates as _detect
    from jdsl_harness.compiler.staticize import staticize as _staticize

    pos_values = [{"id": "ord-a"}, {"id": "ord-b"}, {"id": "ord-c"}]

    def _pos_episode(eid: str, chosen: int):
        ep = NormEpisode(episode_id=eid)
        ep.success, ep.source_digest = True, f"{eid}-digest"
        ep.steps = [
            NormStep(index=0, logical_tool="_list_orders", host_tool="_list_orders",
                     arguments={"customer_id": "c"}, arg_lineage={"customer_id": None},
                     result=pos_values, store="orders", state_before={}),
            NormStep(index=1, logical_tool="_read_item", host_tool="_read_item",
                     arguments={"_arg0": pos_values[chosen]["id"]},
                     arg_lineage={"_arg0": None},
                     result={"id": pos_values[chosen]["id"]}, store="order",
                     state_before={"orders": pos_values}),
        ]
        return ep

    pos_eps = [_pos_episode("p0", 0), _pos_episode("p1", 1), _pos_episode("p2", 2)]
    pos_flags = _detect(pos_eps)
    pos_comp = _staticize(pos_eps, _consolidate(pos_eps), name="pos",
                          infer_residuals=True, residual_flags=pos_flags)
    pos_args = {n.tool: n.arguments for n in pos_comp.ir.walk() if isinstance(n, IRAction)}
    print(f"  flag slot={pos_flags[0].argument} template={pos_flags[0].path_template!r}")
    print(f"  compiled _arg0={pos_args['_read_item']['_arg0']} "
          f"(slot name kept, dynamic ref, no invented keyword)")

    section("W3: a correct noisy run passes the independent outcome checker")
    from jdsl_harness.eval.checker import OutcomeChecker, truth_for

    for seed in SEEDS:
        world = WorldW3(seed=seed)
        label = truth_for(world)
        blackboard = {
            "customer": {"id": world.customer_id}, "archive": world.archive,
            "orders": world.orders, "note": {"noted": world.customer_id},
            "selected_index": "0",
            "order": {"id": world.orders[world.target_index]["id"]},
        }
        ok = OutcomeChecker(label).check(
            blackboard,
            ["lookup", "list_archive", "list_orders", "audit_note", "get_order"],
            completed=True, reported_success=True)
        extra = OutcomeChecker(label).check(
            {"order": blackboard["order"], "junk": 1},
            ["lookup", "list_orders", "get_order"], completed=True,
            reported_success=True)
        print(f"  seed={seed} declared-noise run ok={ok.success} "
              f"undeclared-key run ok={extra.success} cause={extra.cause}")

    # -- WN: negative control ----------------------------------------------
    section("WN: no reusable dataflow; abstention is correct and judged")
    for seed in SEEDS:
        world = WorldWN(seed=seed)
        truth = ground_truth_wn(world)
        compiled = compile_behavior(world.generate_episodes(4), name=f"wn_{seed}")
        ir = compiled.compiled.ir
        dataflow = [n.arguments[a]["ref"] for n in ir.walk()
                    if isinstance(n, IRAction)
                    for a in n.arguments
                    if isinstance(n.arguments[a], dict) and "ref" in n.arguments[a]
                    and ("." in n.arguments[a]["ref"] or "[" in n.arguments[a]["ref"])]
        score = score_ir_v1(ir, ground_truth_v1(world))
        print(f"  seed={seed} invented_dataflow={dataflow} "
              f"zero_invented={score['zero_invented']} ref_fp={score['ref_fp']} "
              f"caps_match={score['caps_match']}")
        print(f"    truth refs={truth['refs']} residual={truth['residual']} "
              f"abstention_expected={truth['abstention_expected']}")

    # -- noise generator ---------------------------------------------------
    section("noise: changes trajectories, preserves truth, compiler still recovers")
    world = WorldW3(seed=5)
    base = world.generate_episodes(4, capture_id="w3_clean")
    truth_before = ground_truth_w3(world)
    noisy = inject_noise(world, base, NoiseConfig(redundant_reads=1,
                                                  detours=["audit_note"],
                                                  irrelevant_fields=True))
    truth_after = ground_truth_w3(world)
    clean_ir = compile_behavior(base, name="clean").compiled.ir
    noisy_ir = compile_behavior(noisy, name="noisy").compiled.ir
    print(f"  events clean={sum(len(e.events) for e in base)} "
          f"noisy={sum(len(e.events) for e in noisy)}")
    print(f"  truth unchanged={truth_before == truth_after}")
    print(f"  clean get_order={_ref_of(clean_ir, 'get_order', 'order_id')}")
    print(f"  noisy get_order={_ref_of(noisy_ir, 'get_order', 'order_id')} "
          f"compile_ok={compile_behavior(noisy, name='x').verification.ok}")

    section("mislabelled success is a separate stress case (filtering != reconstruction)")
    stressed = mislabel_success(base, episode_index=0)
    print(f"  clean labels={[e.success for e in normalize_all(base)]}")
    print(f"  stressed labels={[e.success for e in normalize_all(stressed)]}")

    # -- flag off/on and tier labels ---------------------------------------
    section("capture tier is derived from the capture, not the world name")
    for key in ALL_WORLDS:
        clips = get_world(key, 1).generate_episodes(3)
        print(f"  {key:4} -> {capture_tier(clips)}")

    section("infer_residuals flag: off vs on, kept apart in the report")
    off = run_benchmark(SEEDS, n_episodes=3, worlds=["w3"], infer_residuals=False)
    on = run_benchmark(SEEDS, n_episodes=3, worlds=["w3"], infer_residuals=True)
    report = summarise_by_flag(off["results"] + on["results"])
    for flag, metrics in sorted(report["w3"]["native"].items()):
        print(f"  flag {flag:3} ref_recall={metrics.get('v1_ref_recall')} "
              f"residual_recall={metrics.get('v1_residual_recall')} "
              f"spurious={metrics.get('v1_structural_spurious_rate'):.3f}")


if __name__ == "__main__":
    main()
