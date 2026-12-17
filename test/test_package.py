"""Behavior package: export to dir/.jdsl, deterministic bytes, digest
verification, structural loader rules, bind + run."""

from __future__ import annotations

import hashlib
import json
import os
import zipfile

import pytest

from jdsl.context import RunContext
from jdsl.ir.schema import (
    BehaviorIR,
    IRAction,
    IRGuard,
    IRPredict,
    IRSequence,
    Signature,
    SignatureInput,
    SignatureOutput,
)
from jdsl.package import (
    BehaviorPackage,
    Manifest,
    PackageError,
    ToolContract,
    ToolEffects,
    export_dir,
    export_jdsl,
    load_package,
    load_package_object,
    package_digest,
)
from jdsl.package.manifest import NodeProvenance
from jdsl.tree import Status


def _pkg() -> BehaviorPackage:
    sig = Signature(
        id="resolve_target_order", kind="predict",
        inputs={"request": SignatureInput(source="request"),
                "orders": SignatureInput(source="orders", schema={"type": "array"})},
        output=SignatureOutput(name="selected_index", schema={"type": "integer", "minimum": 0}),
        instruction="Choose the order the customer means.",
    )
    root = IRSequence(type="sequence", id="cancel_flow", children_=[
        IRAction(type="action", id="list_orders", tool="retail.order.list",
                 arguments={"customer_id": {"ref": "customer.id"}}, store="orders"),
        IRPredict(type="predict", id="resolve_target", signature="resolve_target_order"),
        IRAction(type="action", id="get_order", tool="retail.order.get",
                 arguments={"order_id": {"ref": "orders[$selected_index].id"}}, store="order"),
        IRGuard(type="guard", id="cancellable",
                expression={"in": [{"ref": "order.status"}, ["pending", "processing"]]}),
    ])
    ir = BehaviorIR(root=root, signatures={sig.id: sig})
    manifest = Manifest(
        name="retail-cancellation", version="0.1.0", task_family="retail-support",
        required_capabilities=["retail.order.list", "retail.order.get"],
        source={"capture_fidelity": "F3", "episode_count": 3},
        verification={"status": "passed", "replay_coverage": 1.0},
    )
    tools = [
        ToolContract("retail.order.list", effects=ToolEffects(read_only=True)),
        ToolContract("retail.order.get", effects=ToolEffects(read_only=True)),
    ]
    prov = [NodeProvenance(node_id="cancellable", evidence_grade="E3",
                           rationale_summary="policy: only pending/processing cancellable")]
    return BehaviorPackage(manifest=manifest, ir=ir, tools=tools, provenance=prov,
                           tests={"replay": [{"episode": "ep_1", "ok": True}]})


def test_export_dir_and_load_and_run(tmp_path, fake_model):
    export_dir(_pkg(), tmp_path / "pkg")
    loaded = load_package(tmp_path / "pkg")
    assert loaded.name == "retail-cancellation"
    assert loaded.permissions() == {"reads": ["retail.order.get", "retail.order.list"], "writes": []}

    orders = [{"id": "#W1", "status": "shipped"}, {"id": "#W2", "status": "pending"}]
    tools = {"retail.order.list": lambda customer_id: orders,
             "retail.order.get": lambda order_id: next(o for o in orders if o["id"] == order_id)}
    root = loaded.as_root(tools)
    ctx = RunContext(blackboard={"customer": {"id": "U17"}, "request": "cancel"}, model=fake_model("1"))
    assert root.tick(ctx) is Status.SUCCESS
    assert ctx.blackboard["order"]["id"] == "#W2"


def test_jdsl_is_deterministic(tmp_path):
    a = export_jdsl(_pkg(), tmp_path / "a")
    b = export_jdsl(_pkg(), tmp_path / "b")
    assert a.read_bytes() == b.read_bytes()
    assert package_digest(_pkg()) == package_digest(_pkg())
    assert zipfile.is_zipfile(a)


def test_jdsl_roundtrip(tmp_path, fake_model):
    path = export_jdsl(_pkg(), tmp_path / "retail")
    loaded = load_package(path)
    assert loaded.manifest.verification["status"] == "passed"
    root = loaded.as_root({"retail.order.list": lambda customer_id: [{"id": "#W2", "status": "pending"}],
                           "retail.order.get": lambda order_id: {"id": "#W2", "status": "pending"}})
    ctx = RunContext(blackboard={"customer": {"id": "U17"}, "request": "cancel"}, model=fake_model("0"))
    assert root.tick(ctx) is Status.SUCCESS


def test_in_memory_package_uses_verified_loader_path():
    loaded = load_package_object(_pkg())

    assert loaded.name == "retail-cancellation"
    assert loaded.ir.signatures["resolve_target_order"].output.name == "selected_index"
    assert loaded.root_dir is None


def test_digest_tamper_rejected(tmp_path):
    root = export_dir(_pkg(), tmp_path / "pkg")
    behavior = root / "behavior.json"
    behavior.write_text(behavior.read_text().replace("retail.order.list", "retail.order.evil"))
    with pytest.raises(PackageError, match="digest mismatch"):
        load_package(root)


def test_missing_capability_binding_rejected(tmp_path):
    loaded = load_package(export_dir(_pkg(), tmp_path / "pkg"))
    with pytest.raises(PackageError, match="not bound"):
        loaded.bind({"retail.order.list": lambda customer_id: []})  # get missing


def test_unsupported_format_rejected(tmp_path):
    pkg = _pkg()
    pkg.manifest.format = "jdsl.package.v999"
    with pytest.raises(PackageError, match="unsupported package format"):
        load_package(export_dir(pkg, tmp_path / "pkg"))


# -- P44: untrusted archive / package boundaries --------------------------

def _zip_entries(path):
    with zipfile.ZipFile(path) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _write_zip(entries, path):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, payload in entries.items():
            zf.writestr(name, payload)
    return path


def _write_manifest(entries, mutate):
    manifest = json.loads(entries["manifest.json"])
    mutate(manifest)
    entries["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8")
    return entries


def _replace_digested(entries, name, payload):
    entries[name] = payload
    digest = "sha256:" + hashlib.sha256(payload).hexdigest()

    def update(manifest):
        manifest["files"][name] = digest

    return _write_manifest(entries, update)


def _base_zip(tmp_path):
    return export_jdsl(_pkg(), tmp_path / "base")


def test_unlisted_package_files_rejected_dir_and_zip(tmp_path):
    root = export_dir(_pkg(), tmp_path / "pkg")
    (root / "extra.txt").write_text("x", encoding="utf-8")
    with pytest.raises(PackageError, match="unlisted"):
        load_package(root)

    entries = _zip_entries(_base_zip(tmp_path))
    entries["extra.txt"] = b"x"
    with pytest.raises(PackageError, match="unlisted"):
        load_package(_write_zip(entries, tmp_path / "extra.jdsl"))


def test_archive_path_traversal_and_absolute_names_rejected(tmp_path):
    entries = _zip_entries(_base_zip(tmp_path))
    for bad_name in ("../escape.txt", "/etc/passwd", "a/../../escape.txt", "a\\b.txt"):
        bad = dict(entries)
        bad[bad_name] = b"x"
        with pytest.raises(PackageError, match="invalid|unsafe|path"):
            load_package(_write_zip(bad, tmp_path / f"{abs(hash(bad_name))}.jdsl"))


def test_duplicate_archive_names_rejected(tmp_path):
    path = tmp_path / "duplicate.jdsl"
    source = _base_zip(tmp_path)
    with zipfile.ZipFile(path, "w") as out, zipfile.ZipFile(source) as src:
        for info in src.infolist():
            out.writestr(info.filename, src.read(info.filename))
        out.writestr("extra.txt", b"one")
        out.writestr("extra.txt", b"two")
    with pytest.raises(PackageError, match="duplicate"):
        load_package(path)


def test_symlink_entries_rejected_dir_and_zip(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    root = export_dir(_pkg(), tmp_path / "pkg")
    os.symlink(outside, root / "link.txt")
    with pytest.raises(PackageError, match="symlink|unsafe|regular"):
        load_package(root)

    source = _base_zip(tmp_path)
    path = tmp_path / "symlink.jdsl"
    with zipfile.ZipFile(path, "w") as out, zipfile.ZipFile(source) as src:
        for info in src.infolist():
            out.writestr(info.filename, src.read(info.filename))
        info = zipfile.ZipInfo("link.txt")
        info.external_attr = (0o120777) << 16
        out.writestr(info, "/etc/passwd")
    with pytest.raises(PackageError, match="symlink|unsafe|regular|entry"):
        load_package(path)


def test_manifest_must_list_every_file_and_only_existing_files(tmp_path):
    root = export_dir(_pkg(), tmp_path / "pkg")
    (root / "behavior.json").unlink()
    with pytest.raises(PackageError, match="missing"):
        load_package(root)

    entries = _zip_entries(_base_zip(tmp_path))
    _write_manifest(entries, lambda m: m["files"].pop("behavior.json"))
    with pytest.raises(PackageError, match="missing|unlisted"):
        load_package(_write_zip(entries, tmp_path / "omitted.jdsl"))


def test_manifest_cannot_list_itself(tmp_path):
    entries = _zip_entries(_base_zip(tmp_path))
    _write_manifest(entries, lambda m: m["files"].__setitem__(
        "manifest.json", "sha256:" + "0" * 64))
    with pytest.raises(PackageError, match="manifest"):
        load_package(_write_zip(entries, tmp_path / "self.jdsl"))


def test_archive_entry_count_and_size_limits(tmp_path, monkeypatch):
    import jdsl.package.load as loader

    entries = _zip_entries(_base_zip(tmp_path))
    monkeypatch.setattr(loader, "MAX_ARCHIVE_ENTRIES", 2)
    with pytest.raises(PackageError, match="entries|too many"):
        load_package(_write_zip(entries, tmp_path / "many.jdsl"))

    monkeypatch.setattr(loader, "MAX_ARCHIVE_ENTRIES", 1000)
    monkeypatch.setattr(loader, "MAX_FILE_BYTES", 16)
    with pytest.raises(PackageError, match="too large|size"):
        load_package(_write_zip(entries, tmp_path / "big.jdsl"))

    monkeypatch.setattr(loader, "MAX_FILE_BYTES", 1024 * 1024)
    monkeypatch.setattr(loader, "MAX_TOTAL_BYTES", 32)
    with pytest.raises(PackageError, match="too large|size"):
        load_package(_write_zip(entries, tmp_path / "total.jdsl"))


def test_archive_compression_ratio_and_lying_size_bounds(tmp_path, monkeypatch):
    import jdsl.package.load as loader

    entries = _zip_entries(_base_zip(tmp_path))
    entries["bomb.txt"] = b"0" * 100_000
    monkeypatch.setattr(loader, "MAX_COMPRESSION_RATIO", 10)
    with pytest.raises(PackageError, match="compression|ratio"):
        load_package(_write_zip(entries, tmp_path / "ratio.jdsl"))


def test_directory_limits_reject_before_reading(tmp_path, monkeypatch):
    import jdsl.package.load as loader

    root = export_dir(_pkg(), tmp_path / "pkg")
    (root / "huge.txt").write_text("x" * 200, encoding="utf-8")
    monkeypatch.setattr(loader, "MAX_FILE_BYTES", 100)
    with pytest.raises(PackageError, match="too large|size"):
        load_package(root)


def test_malformed_json_and_non_utf8_rejected_as_package_error(tmp_path):
    entries = _zip_entries(_base_zip(tmp_path))
    bad_manifest = dict(entries)
    bad_manifest["manifest.json"] = b"{not json"
    with pytest.raises(PackageError, match="manifest|JSON|json"):
        load_package(_write_zip(bad_manifest, tmp_path / "badjson.jdsl"))

    bad_utf = dict(entries)
    bad_utf["README.md"] = b"\xff\xfe"
    _replace_digested(bad_utf, "README.md", b"\xff\xfe")
    with pytest.raises(PackageError, match="UTF-8|decode|invalid"):
        load_package(_write_zip(bad_utf, tmp_path / "badutf.jdsl"))


def test_unsupported_behavior_and_signature_formats_rejected(tmp_path):
    entries = _zip_entries(_base_zip(tmp_path))
    behavior = json.loads(entries["behavior.json"])
    behavior["format"] = "jdsl.behavior.v999"
    _replace_digested(entries, "behavior.json",
                      json.dumps(behavior).encode("utf-8"))
    with pytest.raises(PackageError, match="unsupported"):
        load_package(_write_zip(entries, tmp_path / "badbehavior.jdsl"))

    entries = _zip_entries(_base_zip(tmp_path))
    sig_name = next(name for name in entries if name.startswith("signatures/"))
    sig = json.loads(entries[sig_name])
    sig["format"] = "jdsl.signature.v999"
    _replace_digested(entries, sig_name, json.dumps(sig).encode("utf-8"))
    with pytest.raises(PackageError, match="unsupported"):
        load_package(_write_zip(entries, tmp_path / "badsig.jdsl"))


def test_deeply_nested_behavior_json_rejected_without_recursion_error(tmp_path):
    entries = _zip_entries(_base_zip(tmp_path))
    node = {"type": "action", "id": "leaf", "tool": "retail.order.list", "store": "orders"}
    for i in range(400):
        node = {"type": "sequence", "id": f"seq_{i}", "children": [node]}
    behavior = {"format": "jdsl.behavior.v1", "root": node}
    _replace_digested(entries, "behavior.json", json.dumps(behavior).encode("utf-8"))
    with pytest.raises(PackageError):
        load_package(_write_zip(entries, tmp_path / "deep.jdsl"))


def test_consistent_manifest_tamper_is_integrity_only_limitation(tmp_path):
    """D10 remains a documented limitation: digests catch accidents, not an
    attacker who edits a file and updates manifest.files consistently. Signing is
    separate and not claimed here."""
    entries = _zip_entries(_base_zip(tmp_path))
    manifest = json.loads(entries["manifest.json"])
    manifest["task_family"] = "tampered"
    entries["manifest.json"] = json.dumps(manifest).encode("utf-8")
    loaded = load_package(_write_zip(entries, tmp_path / "tampered.jdsl"))
    assert loaded.manifest.task_family == "tampered"
