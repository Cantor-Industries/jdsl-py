"""Public, non-credit D01/F01/S01 engineering smoke worlds.

These are not part of the 30-training/60-held-out corpus and are not private,
blind, independently signed off, or model-performance evidence.
"""

from __future__ import annotations

WORKFLOW_KEYS = frozenset({"d01", "f01", "s01"})


def workflow_classes() -> dict[str, type]:
    from jdsl_harness.eval.workflows.d01 import D01
    from jdsl_harness.eval.workflows.f01 import F01
    from jdsl_harness.eval.workflows.s01 import S01

    return {"d01": D01, "f01": F01, "s01": S01}


from jdsl_harness.eval.workflows.adapter import WorkflowExecutionAdapter  # noqa: E402
from jdsl_harness.eval.workflows.contracts import SCHEMA_VERSION  # noqa: E402

__all__ = ["WORKFLOW_KEYS", "SCHEMA_VERSION", "workflow_classes", "WorkflowExecutionAdapter"]
