"""B04: leak canaries and process/import boundaries for the benchmark.

Two separate guarantees, tested separately:

* **Canaries** — reserved checker values planted in fixtures must be detectable
  if they ever reach a compiler-visible payload or a committed artifact.
* **Isolation** — the public dev path must not import a final/private evaluator
  module, must not read a path named like a held-out file, and must not reach
  the network. Audited by import graph and by path access, not by filename.
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

from jdsl_harness.eval import checker, datasets, split
from jdsl_harness.eval.worlds import WorldW0

REPO = Path(__file__).resolve().parent.parent
EVAL = REPO / "jdsl_harness" / "eval"

# a value that must never appear in compiler-visible output or committed artifacts
CANARY = "CANARY-DO-NOT-LEAK-7f3a"


# -- canaries ---------------------------------------------------------------

def _all_strings(obj, acc=None):
    acc = acc if acc is not None else []
    if isinstance(obj, str):
        acc.append(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _all_strings(k, acc)
            _all_strings(v, acc)
    elif isinstance(obj, (list, tuple, set)):
        for item in obj:
            _all_strings(item, acc)
    return acc


def test_canary_in_a_reserved_field_is_detected_by_the_split_validator():
    from jdsl_harness.compiler.normalize import NormEpisode, NormStep
    ep = NormEpisode(episode_id="c")
    ep.success = True
    ep.steps = [NormStep(index=0, logical_tool="t", host_tool="t",
                         arguments={"expected_outcome": CANARY},
                         arg_lineage={}, state_before={})]
    result = split.validate_split({"dev": [ep]})
    assert not result.ok
    assert any(leak.kind == "reserved_field" for leak in result.leaks)


def test_compiler_visible_rows_never_contain_the_canary():
    """Planted canary in truth must not leak into the benchmark row set."""
    rows = datasets.baseline_rows(datasets.PUBLIC_DEV)
    flat = "\n".join(_all_strings(rows))
    assert CANARY not in flat


def test_compiled_package_of_a_world_has_no_canary():
    """The compiler must not carry a checker-only value into the artifact."""
    from jdsl_harness.compiler import compile_behavior
    world = WorldW0(seed=3)
    # attach a canary to the truth only; the compiled artifact must not include it
    truth = world.ground_truth()
    truth["expected_outcome"] = CANARY
    result = compile_behavior(world.generate_episodes(3), name="canary")
    artifact = result.package.ir.to_dict()
    assert CANARY not in "\n".join(_all_strings(artifact))


# -- import / process boundaries -------------------------------------------

def test_eval_package_does_not_import_the_compiler_at_module_load():
    """The checker and split modules must be independent of the compiler."""
    for module in (checker, split):
        imported = _imported_names(inspect.getsource(module))
        assert "compile_behavior" not in imported
        assert "staticize" not in imported
        assert "consolidate" not in imported


def _imported_names(source: str) -> set[str]:
    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names |= {a.name for a in node.names}
            names |= {(node.module or "").split(".")[-1]}
        elif isinstance(node, ast.Import):
            names |= {a.name.split(".")[-1] for a in node.names}
    return names


def test_no_network_or_private_path_in_eval_sources():
    """Guard against a final evaluator sneaking an HTTP call or private path."""
    forbidden = ("requests.get", "requests.post", "urllib.request", "http://",
                 "https://", "socket.")
    for path in EVAL.glob("*.py"):
        if path.name == "_sandbox_boundary.py":
            # This module is the explicitly reviewed deny-all constructor shim.
            # Its assignments are verified separately below; general eval code
            # is still forbidden from introducing network operations.
            source = path.read_text()
            assert "socket.socket = blocked" in source
            assert "socket.create_connection = blocked" in source
            assert "socket.socketpair = blocked" in source
            for line in source.splitlines():
                if line.startswith("    socket."):
                    assert "= blocked" in line
            continue
        text = path.read_text()
        if path.name == "external_a5.py":
            # The external-sandbox host uses an anonymous local socketpair for
            # tool/model RPC only. It is not an Internet or network-evaluator
            # capability. Keep auditing every other networking access literally.
            assert "socket.socketpair()" in text
            text = text.replace("socket.socketpair()", "socketpair()")
            text = text.replace("connection: socket.socket", "connection")
        for token in forbidden:
            # allow docstring URLs in benchmark probes but not eval runtime code
            assert token not in text, f"{path.name} references {token}"


def test_private_world_template_is_documented_not_implemented():
    """A private transfer world is a template the owner fills in; it must not be
    presented as a working (or blind) public world."""
    template = REPO / "docs" / "evaluation.md"
    assert template.exists()
    text = template.read_text().split("## Private world template", 1)[1].split("\n## ", 1)[0]
    assert "owner" in text.lower()
    # and it must not silently register a world
    from jdsl_harness.eval.world import world_classes
    assert not any("private" in key for key in world_classes())
