"""Pinned source inventory and read-only checks for local public inputs."""

import hashlib
import json
from pathlib import Path

COMMONS = ("trace-commons/agent-traces", "112ebd4d03ce852b00e935d523107c3d0c9a65bf")

AGENTLOGS = ("risenlab/agentlogs", "26d873c4774c19038b3bfe53acf5931bf5d5798f")

PINNED_INVENTORY = {
    COMMONS: "0b58284656d497d10fbb3d98de7016c531078063e435f62fb747289864d4f4b3",
    AGENTLOGS: "320419564be09cba32d3a74c11b7cf2510257d714dc1fff03f0d94fd5b674413",
}


def validate(path, item):
    size = path.stat().st_size
    if size != item["size"]:
        raise ValueError("wrong file length")
    sha = hashlib.sha256()
    blob = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(chunk)
            blob.update(chunk)
    if item["sha256"] is not None:
        if sha.hexdigest() != item["sha256"]:
            raise ValueError("content hash mismatch")
    elif blob.hexdigest() != item["oid"]:
        raise ValueError("git object identity mismatch")
    return sha.hexdigest()


def checked_files(source, folder):
    """Validate a local acquisition without making a network request."""
    data = (folder / "manifest.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != PINNED_INVENTORY[source]:
        raise ValueError("pinned inventory mismatch")
    doc = json.loads(data)
    if (doc["dataset"], doc["revision"]) != source:
        raise ValueError("unexpected source revision")
    files = []
    for item in doc["files"]:
        path = folder / Path(item["path"]).name
        if path.is_symlink() or validate(path, item) != item["sha256"]:
            raise ValueError("source mismatch")
        files.append(path)
    if len(files) != len(set(files)) or len(files) != (28 if source == COMMONS else 2):
        raise ValueError("wrong source count")
    return files
