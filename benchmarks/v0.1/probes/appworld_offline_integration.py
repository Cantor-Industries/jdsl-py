"""AppWorld offline integration readiness, never an AppWorld result.

This standard-library probe is deliberately read-only and fails closed.  It
reports the current integration as blocked (exit 10) without writing benchmark
raw evidence.  Supplying ``--appworld-root`` selects a local package/assets
root for later authentication; the root is not downloaded or installed here.

An actual evaluation additionally requires ``--execute-appworld``.  Even after
all checks pass, that path exits 10 until a reviewed, validated official
AppWorld evaluator adapter is implemented.  Readiness is not a score.

    PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 \
        .venv/bin/python -B benchmarks/v0.1/probes/appworld_offline_integration.py
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

BLOCKED = 10
DISTRIBUTION = "appworld"
DEFAULT_EXPECTED_LICENSE = ""  # Must be supplied from a verified license review.
INTEGRATION_ADAPTER_VALIDATED = False  # Must not be toggled without validation.

Check = dict[str, Any]


def _check(name: str, ok: bool, detail: str, **extra: Any) -> Check:
    return {"name": name, "status": "PASS" if ok else "BLOCKED", "detail": detail, **extra}


def import_appworld(importer: Callable[[str], Any] = importlib.import_module) -> Check:
    """Import AppWorld, distinguishing its absence from a broken dependency."""
    try:
        module = importer("appworld")
    except ModuleNotFoundError as exc:
        missing = exc.name
        if missing is None:
            return _check("import appworld", False,
                          "A ModuleNotFoundError omitted the missing module name; direct versus "
                          "transitive absence cannot be authenticated.",
                          missing_module=missing, missing_kind="unknown")
        if missing == DISTRIBUTION or missing.startswith("appworld."):
            return _check("import appworld", False,
                          f"AppWorld package/submodule is missing: {missing!r}.",
                          missing_module=missing, missing_kind="direct")
        return _check("import appworld", False,
                      "AppWorld import failed because a transitive dependency is missing: "
                      f"{missing!r} ({exc}).",
                      missing_module=missing, missing_kind="transitive")
    except ImportError as exc:
        return _check("import appworld", False,
                      f"AppWorld import failed after import resolution: {type(exc).__name__}: {exc}.")
    except Exception as exc:  # Initialization errors must not be mistaken for absence/readiness.
        return _check("import appworld", False,
                      f"AppWorld initialization failed: {type(exc).__name__}: {exc}.")
    return _check("import appworld", True,
                  f"import appworld succeeded ({getattr(module, '__name__', 'appworld')}).")


def _metadata_text(metadata: Any, key: str) -> str | None:
    try:
        value = metadata.get(key)
    except AttributeError:
        return None
    return str(value).strip() if value is not None and str(value).strip() else None


def verify_distribution_and_provenance(
    root: Path | None,
    expected_distribution: str,
    expected_version: str,
    expected_license: str,
    expected_provenance: str,
    distribution_lookup: Callable[[str], Any] = importlib.metadata.distribution,
) -> list[Check]:
    """Require exact local metadata and independently declared provenance.

    Expected version, SHA-256 of the installed distribution's PEP 610
    ``direct_url.json``, and license are audit inputs.  The digest authenticates
    the declared immutable source/archive details; this probe does not invent
    an upstream release, license or checksum.
    """
    result: list[Check] = []
    metadata = None
    direct_url = None
    files = None
    dist_error = None
    try:
        dist = distribution_lookup(expected_distribution)
        metadata = dist.metadata
        direct_url = dist.read_text("direct_url.json")
        files = dist.files
    except importlib.metadata.PackageNotFoundError:
        dist_error = f"Installed distribution {expected_distribution!r} was not found."
    except Exception as exc:
        dist_error = f"Distribution metadata could not be read: {type(exc).__name__}: {exc}."

    name = _metadata_text(metadata, "Name")
    version = _metadata_text(metadata, "Version")
    provenance_digest = (hashlib.sha256(direct_url.encode("utf-8")).hexdigest()
                         if direct_url is not None else None)
    expected_digest = expected_provenance.lower().removeprefix("sha256:")
    provenance_ok = (provenance_digest is not None
                     and re.fullmatch(r"[0-9a-f]{64}", expected_digest) is not None
                     and provenance_digest == expected_digest)
    metadata_ok = (dist_error is None and root is not None and name == expected_distribution
                   and bool(expected_version) and version == expected_version
                   and provenance_ok and bool(files))
    detail = (dist_error or
              f"distribution name={name!r}, version={version!r} (expected {expected_version!r}); "
              f"local root selected={'yes' if root is not None else 'no'}; PEP 610 direct_url "
              f"{'present' if direct_url is not None else 'missing'}; digest "
              f"{'matches' if provenance_ok else 'missing, invalid or mismatched'}; "
              f"distribution RECORD files={'present' if files else 'missing'}.")
    result.append(_check("distribution/provenance", metadata_ok, detail,
                         distribution_name=name, version=version, provenance_matches=provenance_ok))

    actual_license = (_metadata_text(metadata, "License-Expression")
                      or _metadata_text(metadata, "License"))
    license_ok = bool(expected_license) and actual_license == expected_license
    result.append(_check("expected license", license_ok,
                         f"expected={expected_license!r} (must be configured), "
                         f"observed={actual_license!r}; metadata match does not replace license review."))
    return result


def verify_asset_manifest(
    root: Path | None,
    manifest_path: Path | None,
) -> list[Check]:
    """Read and verify a complete manifest of relative files and SHA-256 digests.

    Manifest format: {"assets": [{"path": "relative/file", "sha256": "64 hex"}]}.
    Every manifest entry is hashed and missing/extra local regular files block.
    Directories and symlinks are never used as authenticated assets.
    """
    if root is None or manifest_path is None:
        return [_check("offline asset manifest/hash", False,
                       "No local AppWorld root and asset manifest supplied; expected offline data "
                       "and hashes are unavailable (no assets were assumed or downloaded).")]
    try:
        manifest_path = manifest_path.resolve(strict=True)
        root = root.resolve(strict=True)
    except OSError as exc:
        return [_check("offline asset manifest/hash", False,
                       f"Local root/manifest could not be resolved: {exc}.")]
    if not root.is_dir() or not manifest_path.is_file():
        return [_check("offline asset manifest/hash", False, "AppWorld root must be a directory "
                       "and the asset manifest must be a regular file.")]
    try:
        document = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = document["assets"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("assets must be a non-empty list")
        expected: dict[str, str] = {}
        for entry in entries:
            relative = entry["path"]
            digest = entry["sha256"]
            if not isinstance(relative, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("each asset needs a path and lowercase SHA-256")
            candidate = Path(relative)
            if candidate.is_absolute() or not candidate.parts or ".." in candidate.parts:
                raise ValueError(f"unsafe asset path: {relative!r}")
            if relative in expected:
                raise ValueError(f"duplicate asset path: {relative!r}")
            expected[relative] = digest
    except (OSError, UnicodeError, ValueError, TypeError, KeyError) as exc:
        return [_check("offline asset manifest/hash", False,
                       f"Asset manifest is invalid or incomplete: {type(exc).__name__}: {exc}.")]
    errors: list[str] = []
    actual: set[str] = set()
    manifest_relative = (manifest_path.relative_to(root).as_posix()
                         if manifest_path.is_relative_to(root) else None)
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(directory)
        for dirname in dirnames:
            if (base / dirname).is_symlink():
                errors.append(f"symlinked directory: {(base / dirname).relative_to(root)}")
        dirnames[:] = [name for name in dirnames if not (base / name).is_symlink()]
        for filename in filenames:
            path = base / filename
            relative = path.relative_to(root).as_posix()
            if relative == manifest_relative:
                continue  # The manifest is authenticated separately, not its own asset entry.
            if path.is_symlink() or not path.is_file():
                errors.append(f"non-regular asset: {relative}")
                continue
            actual.add(relative)
            if relative not in expected:
                continue
            try:
                with path.open("rb") as stream:
                    observed = hashlib.file_digest(stream, "sha256").hexdigest()
                if observed != expected[relative]:
                    errors.append(f"hash mismatch: {relative}")
            except OSError as exc:
                errors.append(f"unreadable asset {relative}: {exc}")
    for relative in sorted(set(expected) - actual | actual - set(expected)):
        errors.append(f"missing asset: {relative}" if relative not in actual
                      else f"unlisted extra asset: {relative}")
    return [_check("offline asset manifest/hash", not errors,
                   f"All {len(expected)} listed local assets match SHA-256; no extra files."
                   if not errors else "Asset authentication failed: " + "; ".join(errors))]


def verify_official_evaluator_readiness(
    root: Path | None,
    adapter_validator: Callable[[], tuple[bool, str]] | None = None,
) -> Check:
    """Readiness requires a local official evaluator adapter validated by review."""
    if root is None:
        return _check("official evaluator readiness", False,
                      "Official evaluator/assets location is absent; no evaluator API was called.")
    if adapter_validator is None or not INTEGRATION_ADAPTER_VALIDATED:
        return _check("official evaluator readiness", False,
                      "No validated official AppWorld evaluator/JDSL adapter is implemented. "
                      "This probe does not infer evaluator APIs from imports or readiness.")
    try:
        ok, detail = adapter_validator()
    except Exception as exc:
        return _check("official evaluator readiness", False,
                      f"Validated adapter readiness check failed: {type(exc).__name__}: {exc}.")
    return _check("official evaluator readiness", ok,
                  detail if ok else f"Official evaluator is not ready: {detail}")


def authenticate(
    root: Path | None = None,
    manifest: Path | None = None,
    *,
    expected_distribution: str = DISTRIBUTION,
    expected_version: str = "",
    expected_license: str = DEFAULT_EXPECTED_LICENSE,
    expected_provenance: str = "",
    importer: Callable[[str], Any] = importlib.import_module,
    distribution_lookup: Callable[[str], Any] = importlib.metadata.distribution,
    adapter_validator: Callable[[], tuple[bool, str]] | None = None,
) -> list[Check]:
    """Run independent checks; every failure is explicit and retained."""
    return [
        import_appworld(importer),
        *verify_distribution_and_provenance(
            root, expected_distribution, expected_version, expected_license,
            expected_provenance, distribution_lookup),
        *verify_asset_manifest(root, manifest),
        verify_official_evaluator_readiness(root, adapter_validator),
    ]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--appworld-root", type=Path,
                        help="existing local AppWorld package/data root (read-only)")
    parser.add_argument("--asset-manifest", type=Path,
                        help="authenticated offline asset manifest with per-file SHA-256")
    parser.add_argument("--expected-version", default=os.environ.get("APPWORLD_EXPECTED_VERSION", ""),
                        help="expected installed distribution version")
    parser.add_argument("--provenance", default=os.environ.get("APPWORLD_PROVENANCE_EXPECTED", ""),
                        help="trusted SHA-256 of the installed distribution's direct_url.json")
    parser.add_argument("--expected-license",
                        default=os.environ.get("APPWORLD_EXPECTED_LICENSE", DEFAULT_EXPECTED_LICENSE),
                        help="expected SPDX license identifier, established by license review")
    parser.add_argument("--execute-appworld", action="store_true",
                        help="explicitly request later evaluator execution; still blocked until validated")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if bool(args.appworld_root) != bool(args.asset_manifest):
        print("BLOCKED: --appworld-root and --asset-manifest must be supplied together. "
              "No evaluation ran and no benchmark raw evidence was written.")
        return BLOCKED
    print("AppWorld offline integration readiness (not a score; not an AppWorld result)")
    print("Audit boundary: no AppWorld package/assets or integration code is supplied by this repository.")
    print(f"Execution explicitly requested: {'yes' if args.execute_appworld else 'no'}")
    checks = authenticate(args.appworld_root, args.asset_manifest,
                          expected_version=args.expected_version,
                          expected_provenance=args.provenance,
                          expected_license=args.expected_license)
    for check in checks:
        print(f"[{check['status']}] {check['name']}: {check['detail']}")
    failed = [check["name"] for check in checks if check["status"] != "PASS"]
    if args.execute_appworld:
        print("[BLOCKED] official evaluator execution: --execute-appworld is only an explicit "
              "authorization gate; no validated evaluator/adapter exists. No tasks ran and no score was produced.")
    if failed:
        print(f"BLOCKED code={BLOCKED}: " + ", ".join(failed))
    else:
        # Never allow readiness, or a future boolean flip without execution code, to imply success.
        print(f"BLOCKED code={BLOCKED}: readiness alone is not execution and no validated "
              "execution adapter is available.")
    print("No benchmark raw evidence was created or modified.")
    return BLOCKED


if __name__ == "__main__":
    raise SystemExit(main())
