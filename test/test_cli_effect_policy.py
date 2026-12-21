"""B09 T3: the CLI surface for policy-gated runs and static inspection.

`package run` used to bind real tools and run with no gate at all. It now denies
effects unless an operator policy grants them, and `package inspect --policy`
reports the policy's static verdict without executing anything.

These tests drive the Typer app, because the failure they guard against is a *CLI
affordance* problem: an operator who expects a gate and silently gets none.
"""
from __future__ import annotations

import json

from typer.testing import CliRunner

from jdsl import cli

TOOLS_SOURCE = '''
def cancel_order(order_id: str) -> dict:
    return {"cancelled": True, "order_id": order_id}


TOOLS = {"cancel_order": cancel_order}
'''


def _package(tmp_path):
    """Build a one-effect package through the real authoring path."""
    from jdsl import act, root, seq, store
    from jdsl.package import ToolContract, ToolEffects, export_jdsl
    from jdsl.package.authoring import package_from_root

    def cancel_order(order_id: str) -> dict:  # pragma: no cover - not dispatched here
        return {"cancelled": True, "order_id": order_id}

    package = package_from_root(
        root("t").do(seq(store(act(cancel_order, order_id="A"), "cancellation"))),
        tool_contracts={"cancel_order": ToolContract(
            logical_id="cancel_order",
            effects=ToolEffects(read_only=False, destructive=True))})
    return export_jdsl(package, tmp_path / "pkg.jdsl")


def _tools_file(tmp_path):
    path = tmp_path / "tools.py"
    path.write_text(TOOLS_SOURCE, encoding="utf-8")
    return path


def _policy(tmp_path, *, grant: bool, approval: bool = False) -> str:
    payload = {"format": "jdsl.effect_policy.v1", "tools": (
        [{"tool": "cancel_order"}] if grant else []),
        "require_approval": ["cancel_order"] if approval and grant else []}
    path = tmp_path / "policy.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


# -- run: deny by default --------------------------------------------------

def test_package_run_denies_effects_without_a_policy(tmp_path):
    package = _package(tmp_path)
    tools = _tools_file(tmp_path)
    result = CliRunner().invoke(cli.app, [
        "package", "run", str(package), "-t", str(tools)])
    assert result.exit_code == 2, result.output
    assert "denied" in result.output.lower()
    assert "no --policy given" in result.output


def test_package_run_honours_an_explicit_allow_effects_escape_hatch(tmp_path):
    package = _package(tmp_path)
    tools = _tools_file(tmp_path)
    result = CliRunner().invoke(cli.app, [
        "package", "run", str(package), "-t", str(tools), "--allow-effects"])
    assert result.exit_code == 0, result.output
    assert "cancelled" in result.output
    # the warning is not optional: an ungated run says so
    assert "allow-effects" in result.output


def test_package_run_allows_a_granted_effect(tmp_path):
    package = _package(tmp_path)
    tools = _tools_file(tmp_path)
    result = CliRunner().invoke(cli.app, [
        "package", "run", str(package), "-t", str(tools),
        "-p", _policy(tmp_path, grant=True)])
    assert result.exit_code == 0, result.output
    assert '"committed": ["cancel_order"]' in result.output


def test_package_run_dry_run_does_not_dispatch_the_effect(tmp_path):
    package = _package(tmp_path)
    tools = _tools_file(tmp_path)
    result = CliRunner().invoke(cli.app, [
        "package", "run", str(package), "-t", str(tools),
        "-p", _policy(tmp_path, grant=True), "--dry-run"])
    assert result.exit_code == 0, result.output
    # the effect was permitted but skipped, and the report says which
    assert '"skipped"' in result.output
    assert '"committed": []' in result.output


def test_package_run_requires_approval_when_the_policy_demands_it(tmp_path):
    package = _package(tmp_path)
    tools = _tools_file(tmp_path)
    policy = _policy(tmp_path, grant=True, approval=True)
    refused = CliRunner().invoke(cli.app, [
        "package", "run", str(package), "-t", str(tools), "-p", policy])
    assert refused.exit_code == 2, refused.output
    assert "approval" in refused.output.lower()

    approved = CliRunner().invoke(cli.app, [
        "package", "run", str(package), "-t", str(tools), "-p", policy, "--approve"])
    assert approved.exit_code == 0, approved.output


# -- inspect: static, and it shows the policy verdict ---------------------

def test_package_inspect_shows_the_policy_verdict_without_running(tmp_path):
    package = _package(tmp_path)
    denied = CliRunner().invoke(cli.app, [
        "package", "inspect", str(package), "-p", _policy(tmp_path, grant=False)])
    assert denied.exit_code == 0, denied.output
    assert "DENIED" in denied.output

    granted = CliRunner().invoke(cli.app, [
        "package", "inspect", str(package), "-p", _policy(tmp_path, grant=True)])
    assert granted.exit_code == 0, granted.output
    assert "granted" in granted.output
    # inspection must not execute: the tool would need binding, and none was given
    assert "cancelled" not in granted.output


def test_package_inspect_without_a_policy_still_works(tmp_path):
    package = _package(tmp_path)
    result = CliRunner().invoke(cli.app, ["package", "inspect", str(package)])
    assert result.exit_code == 0, result.output
    assert "warnings" in result.output
