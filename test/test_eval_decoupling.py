"""Regression: ``jdsl_harness.eval`` is product code and must import without the
test tree (design §0.3). It previously did ``from test.conftest import FakeModel``,
which only worked because the editable install puts the repo root on ``sys.path``;
in an installed wheel the import fails with ``No module named 'test'``.
"""
from __future__ import annotations

import subprocess
import sys

# Import every eval module that used to reach into the test tree, with a ``test``
# package that is not importable — exactly what an installed wheel looks like.
_BLOCK_AND_IMPORT = """
import importlib.abc, sys

class _NoTest(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name == "test" or name.startswith("test."):
            raise ModuleNotFoundError(f"No module named {name!r}")
        return None

sys.meta_path.insert(0, _NoTest())
import jdsl_harness.eval.worlds
import jdsl_harness.eval.oracle
import jdsl_harness.eval.scripted
print("ok")
"""


def test_eval_imports_without_the_test_tree():
    result = subprocess.run(
        [sys.executable, "-c", _BLOCK_AND_IMPORT],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, (
        "jdsl_harness.eval must not depend on the test package:\n"
        f"{result.stdout}{result.stderr}"
    )
    assert result.stdout.strip().endswith("ok")


def test_scripted_model_is_importable_from_product_code():
    """The offline stub lives in the harness, and tests alias it as FakeModel."""
    from jdsl_harness.eval.scripted import ScriptedModel
    from test.conftest import FakeModel

    assert FakeModel is ScriptedModel
    model = ScriptedModel("first", "second")
    assert model.generate(system="", messages=[]) == "first"
    assert model.generate(system="", messages=[]) == "second"
    assert model.generate(system="", messages=[]) == "second"  # last repeats
    assert len(model.calls) == 3
