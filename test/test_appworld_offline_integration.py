"""The AppWorld gate is fail-closed without importing or installing AppWorld."""
from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROBE_PATH = ROOT / "benchmarks/v0.1/probes/appworld_offline_integration.py"
_spec = importlib.util.spec_from_file_location("appworld_offline_integration_probe", PROBE_PATH)
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)


class FakeDistribution:
    def __init__(self, direct_url='{"url": "file:///offline/appworld.whl"}', files=("appworld/__init__.py",)):
        self.metadata = {"Name": "appworld", "Version": "1.2.3", "License-Expression": "Example-1.0"}
        self.direct_url = direct_url
        self.files = files

    def read_text(self, name):
        assert name == "direct_url.json"
        return self.direct_url


def provenance_inputs(dist, root):
    return (root, "appworld", dist.metadata["Version"], "Example-1.0",
            hashlib.sha256(dist.direct_url.encode()).hexdigest())


def test_direct_missing_appworld_is_not_a_transitive_failure():
    def missing(name):
        assert name == "appworld"
        raise ModuleNotFoundError("No module named 'appworld'", name="appworld")

    result = probe.import_appworld(missing)
    assert result["status"] == "BLOCKED"
    assert result["missing_kind"] == "direct"
    assert "package/submodule is missing" in result["detail"]


def test_transitive_missing_dependency_is_explicit():
    def missing(_name):
        raise ModuleNotFoundError("No module named 'dependency'", name="dependency")

    result = probe.import_appworld(missing)
    assert result["status"] == "BLOCKED"
    assert result["missing_kind"] == "transitive"
    assert result["missing_module"] == "dependency"
    assert "transitive" in result["detail"]


@pytest.mark.parametrize("exc_type", [ImportError, RuntimeError])
def test_other_import_failures_do_not_look_like_absence(exc_type):
    def broken(_name):
        raise exc_type("broken initialization")

    result = probe.import_appworld(broken)
    assert result["status"] == "BLOCKED"
    assert "missing_module" not in result


def test_distribution_needs_version_root_license_and_trusted_direct_url(tmp_path):
    dist = FakeDistribution()
    def lookup(_name):
        return dist
    checks = probe.verify_distribution_and_provenance(*provenance_inputs(dist, tmp_path), lookup)
    assert [check["status"] for check in checks] == ["PASS", "PASS"]

    # Project URLs or arbitrary metadata strings are not accepted as provenance.
    checks = probe.verify_distribution_and_provenance(tmp_path, "appworld", "", "", "", lookup)
    assert [check["status"] for check in checks] == ["BLOCKED", "BLOCKED"]


def test_distribution_lookup_error_and_provenance_mismatch_are_blocked(tmp_path):
    def missing(_name):
        raise importlib.metadata.PackageNotFoundError("appworld")

    # Patch the helper dependency as a unit so this test never needs AppWorld.
    checks = probe.verify_distribution_and_provenance(
        tmp_path, "appworld", "1.2.3", "Example-1.0", "0" * 64, missing)
    assert [check["status"] for check in checks] == ["BLOCKED", "BLOCKED"]

    dist = FakeDistribution()
    args = list(provenance_inputs(dist, tmp_path))
    args[-1] = "0" * 64
    checks = probe.verify_distribution_and_provenance(*args, lambda _name: dist)
    assert checks[0]["status"] == "BLOCKED"
    assert checks[0]["provenance_matches"] is False


def write_assets(root, entries=None):
    root.mkdir()
    (root / "data").mkdir()
    (root / "data/a.bin").write_bytes(b"offline asset")
    if entries is None:
        entries = [{"path": "data/a.bin",
                    "sha256": hashlib.sha256(b"offline asset").hexdigest()}]
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps({"assets": entries}), encoding="utf-8")
    return manifest


def test_asset_manifest_hashes_local_bytes_without_network(tmp_path):
    root = tmp_path / "assets"
    manifest = write_assets(root)
    check = probe.verify_asset_manifest(root, manifest)[0]
    assert check["status"] == "PASS"
    assert "1 listed" in check["detail"]


def test_asset_manifest_rejects_tamper_extra_and_symlink(tmp_path):
    root = tmp_path / "assets"
    manifest = write_assets(root)
    (root / "data/a.bin").write_bytes(b"tampered")
    (root / "extra").write_text("not listed", encoding="utf-8")
    (root / "link").symlink_to(root / "data/a.bin")
    check = probe.verify_asset_manifest(root, manifest)[0]
    assert check["status"] == "BLOCKED"
    assert "hash mismatch: data/a.bin" in check["detail"]
    assert "unlisted extra asset: extra" in check["detail"]
    assert "non-regular asset: link" in check["detail"]


def test_absent_assets_and_invalid_manifest_fail_closed(tmp_path):
    assert probe.verify_asset_manifest(None, None)[0]["status"] == "BLOCKED"
    root = tmp_path / "assets"
    manifest = write_assets(root, [{"path": "../escape", "sha256": "0" * 64}])
    assert probe.verify_asset_manifest(root, manifest)[0]["status"] == "BLOCKED"


def test_official_evaluator_cannot_be_faked_by_an_import_or_readiness_callback(tmp_path):
    result = probe.verify_official_evaluator_readiness(tmp_path, lambda: (True, "mocked ready"))
    assert result["status"] == "BLOCKED"
    assert "No validated" in result["detail"]
    assert "score" not in result


def test_explicit_execution_request_still_cannot_score_ready_checks(capsys, monkeypatch):
    # Mock all authentication checks: even hypothetical readiness cannot execute.
    monkeypatch.setattr(probe, "authenticate", lambda *args, **kwargs: [probe._check("fixture", True, "mocked")])
    code = probe.main(["--execute-appworld"])
    output = capsys.readouterr().out
    assert code == 10
    assert "BLOCKED" in output
    assert "No tasks ran and no score was produced" in output


def test_incomplete_cli_paths_block_before_authentication(capsys, tmp_path):
    code = probe.main(["--appworld-root", str(tmp_path)])
    assert code == 10
    assert "must be supplied together" in capsys.readouterr().out


def test_exact_current_probe_command_is_reproducibly_blocked_without_raw_evidence():
    raw = ROOT / "benchmarks/v0.1/raw"
    before = sorted(path.relative_to(raw) for path in raw.rglob("*") if path.is_file())
    pycache = PROBE_PATH.parent / "__pycache__"
    bytecode_before = sorted(path.name for path in pycache.glob("appworld_offline_integration.*.pyc"))
    env = os.environ.copy()
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"})
    command = [str(ROOT / ".venv/bin/python"), "-B", str(PROBE_PATH)]
    first = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
    second = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
    assert first.returncode == second.returncode == probe.BLOCKED == 10
    assert first.stdout == second.stdout
    assert first.stderr == second.stderr == ""
    assert "[BLOCKED] import appworld" in first.stdout
    assert "BLOCKED code=10" in first.stdout
    assert "No benchmark raw evidence was created or modified" in first.stdout
    assert sorted(path.relative_to(raw) for path in raw.rglob("*") if path.is_file()) == before
    # Other probes may have pre-existing bytecode; the exact -B command adds none for itself.
    bytecode_after = sorted(path.name for path in pycache.glob("appworld_offline_integration.*.pyc"))
    assert bytecode_after == bytecode_before
