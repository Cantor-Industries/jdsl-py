"""Load and bind a behavior package (runtime, security model).

Loading treats a `.jdsl` package like software: verify the manifest format, verify file
digests, structurally validate the IR, and reject anything malformed
*before* execution. Binding then attaches host-supplied tools and predicates;
a missing required capability fails the bind, never a run.

P44: packages and archives are untrusted input. Path names, duplicate entries,
symlinks, entry counts, per-file/total size and compression ratio are bounded
before parsing, and the manifest must account for every file except itself.
Digest verification detects accidental changes; it is not a signature and does
not prove origin.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from jdsl.ir.lower import RuntimeBindings, lower
from jdsl.ir.schema import BEHAVIOR_FORMAT, SIGNATURE_FORMAT, BehaviorIR, Signature
from jdsl.ir.validate import validate_ir
from jdsl.package.export import _sha256
from jdsl.package.manifest import PACKAGE_FORMAT, Manifest, NodeProvenance, ToolContract

if TYPE_CHECKING:
    from jdsl.package.export import BehaviorPackage
from jdsl.tree import Node, Root

_SUPPORTED_FORMATS = {PACKAGE_FORMAT}

# Untrusted archive/package bounds (P44). Small enough to stop a zip bomb or
# runaway parse, generous for real packages (examples are a few KB).
MAX_ARCHIVE_ENTRIES = 256
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
_MIN_RATIO_CHECK_BYTES = 1024
MAX_JSON_DEPTH = 100


class PackageError(ValueError):
    """A package failed to load: bad format, digest mismatch, or invalid IR."""


@dataclass
class LoadedPackage:
    """A verified, in-memory package ready to bind and run."""
    manifest: Manifest
    ir: BehaviorIR
    tools: list[ToolContract]
    provenance: list[NodeProvenance]
    root_dir: Path | None = None

    @property
    def name(self) -> str:
        return self.manifest.name

    def capability(self, logical_id: str) -> ToolContract | None:
        return next((t for t in self.tools if t.logical_id == logical_id), None)

    def permissions(self) -> dict[str, list[str]]:
        """The reads/writes a host should display before binding."""
        reads = [t.logical_id for t in self.tools if t.effects.read_only]
        writes = [t.logical_id for t in self.tools if not t.effects.read_only]
        return {"reads": sorted(reads), "writes": sorted(writes)}

    def bind(self, tools: dict[str, Any], predicates: dict[str, Any] | None = None) -> Node:
        """Bind capabilities/predicates and lower to a runnable tree."""
        missing = [c for c in self.manifest.required_capabilities if c not in tools]
        if missing:
            raise PackageError(f"required capabilities not bound: {missing}")
        bindings = RuntimeBindings(
            tools=tools, predicates=predicates or {}, signatures=self.ir.signatures,
            effects={contract.logical_id: contract.effects for contract in self.tools})
        return lower(self.ir, bindings)

    def as_root(self, tools: dict[str, Any], predicates: dict[str, Any] | None = None,
                *, model_id: str | None = None) -> Root:
        """Wrap the bound tree in a Root so it runs like any authored skill."""
        root = Root(name=self.manifest.name, child=self.bind(tools, predicates),
                model_id=model_id or self.manifest.model_id)
        return root


def load_package_object(package: BehaviorPackage) -> LoadedPackage:
    """Verify an in-memory package through the normal serialized loader path."""
    from jdsl.package.export import BehaviorPackage, export_dir

    if not isinstance(package, BehaviorPackage):
        raise TypeError("package must be a BehaviorPackage")
    with tempfile.TemporaryDirectory(prefix="jdsl-verify-") as temporary_directory:
        package_path = Path(temporary_directory) / "package"
        export_dir(package, package_path)
        loaded = load_package(package_path)
        loaded.root_dir = None
        return loaded


def load_package(path: str | Path, *, verify_digests: bool = True) -> LoadedPackage:
    """Load a package directory or `.jdsl` file and verify it structurally."""
    p = Path(path)
    if p.is_file():
        files = _read_zip(p)
    elif p.is_dir():
        files = _read_dir(p)
    else:
        raise PackageError(f"{p} is not a package directory or .jdsl archive")

    if "manifest.json" not in files:
        raise PackageError("package has no manifest.json")
    manifest_data = _parse_json(files["manifest.json"], "manifest.json")
    if not isinstance(manifest_data, dict):
        raise PackageError("manifest.json must be a JSON object")
    try:
        manifest = Manifest.from_dict(manifest_data)
    except (KeyError, TypeError, ValueError) as error:
        raise PackageError(f"invalid manifest.json: {error}") from error
    if manifest.format not in _SUPPORTED_FORMATS:
        raise PackageError(f"unsupported package format {manifest.format!r}")

    _verify_manifest_files(manifest, files)
    if verify_digests:
        _verify_digests(manifest, files)

    if "behavior.json" not in files:
        raise PackageError("package has no behavior.json")
    behavior_data = _parse_json(files["behavior.json"], "behavior.json")
    if not isinstance(behavior_data, dict):
        raise PackageError("behavior.json must be a JSON object")
    behavior_format = behavior_data.get("format", BEHAVIOR_FORMAT)
    if behavior_format != BEHAVIOR_FORMAT:
        raise PackageError(f"unsupported behavior format {behavior_format!r}")
    _check_json_depth(behavior_data, "behavior.json")

    manifest_file_set = set(manifest.files.keys())
    signatures = _load_signatures(files, manifest_file_set)
    try:
        ir = BehaviorIR.from_dict(behavior_data, signatures)
    except RecursionError as error:
        raise PackageError("behavior.json is nested too deeply") from error
    except (KeyError, TypeError, ValueError) as error:
        raise PackageError(f"invalid behavior.json: {error}") from error

    report = validate_ir(ir, required_capabilities=set(manifest.required_capabilities))
    if not report.ok:
        raise PackageError("invalid package IR:\n  " + "\n  ".join(report.problems))

    tools_data = _parse_json(files.get("tools.json", '{"tools":[]}'), "tools.json")
    prov_data = _parse_json(files.get("provenance.json", '{"nodes":[]}'), "provenance.json")
    try:
        tools = [ToolContract.from_dict(t) for t in tools_data["tools"]]
        prov = [NodeProvenance.from_dict(n) for n in prov_data["nodes"]]
    except (KeyError, TypeError, ValueError) as error:
        raise PackageError(f"invalid package metadata: {error}") from error
    return LoadedPackage(manifest=manifest, ir=ir, tools=tools, provenance=prov,
                         root_dir=p if p.is_dir() else None)


def _load_signatures(files: dict[str, str], allowed: set[str] | None = None) -> dict[str, Signature]:
    sigs: dict[str, Signature] = {}
    for name, text in files.items():
        if name.startswith("signatures/") and name.endswith(".json"):
            if allowed is not None and name not in allowed:
                continue
            data = _parse_json(text, name)
            if not isinstance(data, dict):
                raise PackageError(f"{name} must be a JSON object")
            fmt = data.get("format", SIGNATURE_FORMAT)
            if fmt != SIGNATURE_FORMAT:
                raise PackageError(f"unsupported signature format {fmt!r} in {name}")
            _check_json_depth(data, name)
            try:
                sig = Signature.from_dict(data)
            except (KeyError, TypeError, ValueError) as error:
                raise PackageError(f"invalid signature {name}: {error}") from error
            sigs[sig.id] = sig
    return sigs


def _parse_json(text: str, label: str) -> Any:
    try:
        return json.loads(text)
    except (json.JSONDecodeError, RecursionError) as error:
        raise PackageError(f"{label} is not valid JSON: {error}") from error


def _check_json_depth(value: Any, label: str) -> None:
    """Reject nested JSON before recursive IR construction can overflow the stack."""
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            raise PackageError(f"{label} nesting depth exceeds {MAX_JSON_DEPTH}")
        if isinstance(current, dict):
            stack.extend((item, depth + 1) for item in current.values())
        elif isinstance(current, list):
            stack.extend((item, depth + 1) for item in current)


def _verify_manifest_files(manifest: Manifest, files: dict[str, str]) -> None:
    if not isinstance(manifest.files, dict):
        raise PackageError("manifest.files must be an object")
    listed: set[str] = set()
    for name in manifest.files:
        if not isinstance(name, str) or not name:
            raise PackageError("manifest.files contains an invalid file name")
        _check_member_name(name)
        if name == "manifest.json":
            raise PackageError("manifest.json cannot list itself in manifest.files")
        listed.add(name)
    actual = set(files) - {"manifest.json"}
    missing = sorted(listed - actual)
    if missing:
        raise PackageError(f"manifest references missing files: {', '.join(missing)}")
    unlisted = sorted(actual - listed)
    if unlisted:
        unlisted_sigs = [name for name in unlisted if name.startswith("signatures/")]
        if unlisted_sigs:
            raise PackageError(
                "unlisted signature files not in manifest.files: " + ", ".join(unlisted_sigs))
        raise PackageError("unlisted package files not in manifest.files: " + ", ".join(unlisted))


def _verify_digests(manifest: Manifest, files: dict[str, str]) -> None:
    for name, expected in manifest.files.items():
        if name == "manifest.json":
            continue
        if name not in files:
            raise PackageError(f"manifest references missing file {name!r}")
        actual = _sha256(files[name])
        if actual != expected:
            raise PackageError(f"digest mismatch for {name!r}: {actual} != {expected}")


def _check_member_name(name: str) -> None:
    if not isinstance(name, str) or not name:
        raise PackageError("unsafe package path: empty name")
    if "\x00" in name or "\\" in name:
        raise PackageError(f"unsafe package path {name!r}")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        raise PackageError(f"unsafe absolute package path {name!r}")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        raise PackageError(f"unsafe package path {name!r}")
    if str(path) != name:
        raise PackageError(f"unsafe package path {name!r}")


def _decode_file(data: bytes, name: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PackageError(f"invalid UTF-8 in package file {name!r}") from error


def _read_dir(root: Path) -> dict[str, str]:
    if root.is_symlink():
        raise PackageError(f"{root} is a symlink, not a package directory")
    if not root.is_dir():
        raise PackageError(f"{root} is not a package directory")
    out: dict[str, str] = {}
    total = 0
    count = 0
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        for dirname in dirnames:
            if (base / dirname).is_symlink():
                raise PackageError(f"symlink directory in package: {base / dirname}")
        for filename in filenames:
            fp = base / filename
            rel = fp.relative_to(root).as_posix()
            _check_member_name(rel)
            try:
                st = fp.lstat()
            except OSError as error:
                raise PackageError(f"cannot stat package file {rel!r}: {error}") from error
            if stat.S_ISLNK(st.st_mode):
                raise PackageError(f"symlink file in package: {rel!r}")
            if not stat.S_ISREG(st.st_mode):
                raise PackageError(f"non-regular file in package: {rel!r}")
            count += 1
            if count > MAX_ARCHIVE_ENTRIES:
                raise PackageError(f"package has too many files (limit {MAX_ARCHIVE_ENTRIES})")
            if st.st_size > MAX_FILE_BYTES:
                raise PackageError(f"package file {rel!r} is too large")
            if total + st.st_size > MAX_TOTAL_BYTES:
                raise PackageError("package total size is too large")
            # Read with a bound rather than trusting the stat size alone.
            try:
                with fp.open("rb") as handle:
                    data = handle.read(MAX_FILE_BYTES + 1)
            except OSError as error:
                raise PackageError(f"cannot read package file {rel!r}: {error}") from error
            if len(data) > MAX_FILE_BYTES:
                raise PackageError(f"package file {rel!r} is too large")
            total += len(data)
            if total > MAX_TOTAL_BYTES:
                raise PackageError("package total size is too large")
            out[rel] = _decode_file(data, rel)
    return out


def _read_zip(path: Path) -> dict[str, str]:
    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ARCHIVE_ENTRIES:
                raise PackageError(f"archive has too many entries (limit {MAX_ARCHIVE_ENTRIES})")
            out: dict[str, str] = {}
            seen: set[str] = set()
            declared_total = 0
            actual_total = 0
            for info in infos:
                name = info.filename
                _check_member_name(name)
                if name in seen:
                    raise PackageError(f"duplicate archive entry {name!r}")
                seen.add(name)
                mode = info.external_attr >> 16
                kind = stat.S_IFMT(mode)
                if stat.S_ISLNK(mode):
                    raise PackageError(f"symlink archive entry {name!r} is not allowed")
                if info.is_dir() or kind == stat.S_IFDIR:
                    raise PackageError(f"directory archive entry {name!r} is not allowed")
                if kind not in (0, stat.S_IFREG):
                    raise PackageError(f"unsafe archive entry type for {name!r}")
                declared = info.file_size
                if declared > MAX_FILE_BYTES:
                    raise PackageError(f"archive entry {name!r} is too large")
                declared_total += declared
                if declared_total > MAX_TOTAL_BYTES:
                    raise PackageError("archive total size is too large")
                if (declared >= _MIN_RATIO_CHECK_BYTES
                        and declared / max(info.compress_size, 1) > MAX_COMPRESSION_RATIO):
                    raise PackageError(f"archive entry {name!r} has excessive compression ratio")
                # Bound the read: a forged header could understate the real size.
                with zf.open(info) as handle:
                    data = handle.read(MAX_FILE_BYTES + 1)
                if len(data) > MAX_FILE_BYTES:
                    raise PackageError(f"archive entry {name!r} is too large")
                if (len(data) >= _MIN_RATIO_CHECK_BYTES
                        and len(data) / max(info.compress_size, 1) > MAX_COMPRESSION_RATIO):
                    raise PackageError(f"archive entry {name!r} has excessive compression ratio")
                actual_total += len(data)
                if actual_total > MAX_TOTAL_BYTES:
                    raise PackageError("archive total size is too large")
                out[name] = _decode_file(data, name)
            return out
    except PackageError:
        raise
    except zipfile.BadZipFile as e:
        raise PackageError(f"{path} is not a valid .jdsl archive") from e


__all__ = ["LoadedPackage", "PackageError", "load_package", "load_package_object"]
