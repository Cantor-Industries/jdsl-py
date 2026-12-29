"""Require complete verification and producer provenance before admitting a package."""

import hashlib

from jdsl.package import PackageError


def admit(frozen):
    report = frozen.metadata.get("compiler_verification", {})
    counts = report.get("counts", {})
    if (
        not frozen.retained
        or report.get("status") != "passed"
        or not report.get("structural_ok")
        or counts.get("unknown") != 0
        or counts.get("failed") != 0
        or not counts.get("passed")
    ):
        raise PackageError("verification incomplete or failed")
    sources = {record.node_id: record.source_episodes for record in frozen.loaded.provenance}
    if any(not sources.get(node.id) for node in frozen.loaded.ir.walk() if node.type in ("action", "guard")):
        raise PackageError("missing producer provenance")
    return hashlib.sha256(frozen.bytes).hexdigest()
