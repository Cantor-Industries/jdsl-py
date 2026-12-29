"""Opt-in acquisition of public, pinned datasets. Run separately from offline evaluation."""

import argparse
import hashlib
import json
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

sys.path.insert(0, str(Path.cwd()))
from jdsl_harness.eval.external_sources import AGENTLOGS, COMMONS, PINNED_INVENTORY, validate
from jdsl_harness.eval.swe_trajectory_probe import REVISION, RUNS

HF = "https://huggingface.co"


def metadata(source):
    repo, revision = source
    if source == COMMONS:
        suffix = "sessions/claude_code"
        pattern = r"sessions/claude_code/[a-z0-9-]+\.jsonl"
        count = 28
    else:
        suffix = "agent_session_logs?limit=2"
        pattern = r"agent_session_logs/part_0000[01]_of_00505\.parquet"
        count = 2
    with urlopen(f"{HF}/api/datasets/{repo}/tree/{revision}/{suffix}", timeout=45) as response:
        listing = json.load(response)
    files = [
        dict(path=f["path"], size=f["size"], oid=f["oid"], sha256=f.get("lfs", {}).get("oid"))
        for f in listing
        if re.fullmatch(pattern, f["path"])
    ]
    if len({f["path"] for f in files}) != count or len(files) != count:
        raise ValueError("unexpected dataset inventory")
    return files


def fetch(source, folder, item):
    repo, revision = source
    filename = item["path"]
    dest = folder / Path(filename).name
    if not dest.exists():
        for attempt in range(3):
            try:
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    target = Path(tmp) / "source"
                    url = f"{HF}/datasets/{repo}/resolve/{revision}/{filename}"
                    with urlopen(url, timeout=90) as resp, target.open("xb") as stream:
                        total = 0
                        for chunk in iter(lambda: resp.read(1024 * 1024), b""):
                            total += len(chunk)
                            if total > item["size"]:
                                raise ValueError("unexpected file size")
                            stream.write(chunk)
                    validate(target, item)
                    dest.hardlink_to(target)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(2**attempt)
    return {**item, "sha256": validate(dest, item)}


def acquire(source, folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = metadata(source)
    with ThreadPoolExecutor(max_workers=4 if source == COMMONS else 1) as pool:
        records = list(pool.map(lambda f: fetch(source, folder, f), files))
    manifest = dict(dataset=source[0], revision=source[1], files=records)
    if hashlib.sha256(json.dumps(manifest, indent=2).encode()).hexdigest() != PINNED_INVENTORY[source]:
        raise ValueError("pinned inventory mismatch")
    lock = folder / "manifest.json"
    if lock.exists():
        if json.loads(lock.read_text()) != manifest:
            raise ValueError("manifest changed")
    else:
        with lock.open("x") as f:
            json.dump(manifest, f, indent=2)
    print(source, len(records), sum(r["size"] for r in records))


def finqa(folder):
    from jdsl_harness.eval.finqa_probe import DEV_SHA, REVISION

    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = folder / "dev.json"
    if not dest.exists():
        with urlopen(f"https://raw.githubusercontent.com/czyssrs/FinQA/{REVISION}/dataset/dev.json", timeout=90) as f:
            body = f.read(10954659)
        if hashlib.sha256(body).hexdigest() != DEV_SHA:
            raise ValueError("wrong dev split")
        with dest.open("xb") as f:
            f.write(body)
    if hashlib.sha256(dest.read_bytes()).hexdigest() != DEV_SHA:
        raise ValueError("wrong dev split")


RAW = f"https://raw.githubusercontent.com/SWE-bench/experiments/{REVISION}/evaluation/verified"

S3 = "https://swe-bench-submissions.s3.amazonaws.com/bash-only"


def swe_fetch(item):
    path, url = item
    if not path.exists():
        for attempt in range(4):
            try:
                with urlopen(url, timeout=55) as f:
                    data = f.read(16000001)
                break
            except OSError as exc:
                if isinstance(exc, HTTPError) and exc.code in (403, 404):
                    return None
                if attempt == 3:
                    raise
                time.sleep(2**attempt)
        if len(data) > 16000000:
            raise ValueError("unexpected size")
        with path.open("xb") as f:
            f.write(data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def swe_acquire(out):
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    details = {}
    files = {}
    for model in RUNS:
        folder = out / model
        folder.mkdir(exist_ok=True)
        for filename in ("metadata.yaml", "per_instance_details.json"):
            item = folder / filename
            files[str(item.relative_to(out))] = swe_fetch((item, f"{RAW}/{model}/{filename}"))
        meta = (folder / "metadata.yaml").read_text()
        if any(f"s3://swe-bench-submissions/bash-only/{model}/{part}" not in meta for part in ("logs", "trajs")):
            raise ValueError("unexpected artifact location")
        details[model] = json.loads((folder / "per_instance_details.json").read_text())
    common = set.intersection(*(set(d) for d in details.values()))
    tasks = sorted(name for name in common if re.fullmatch(r"astropy__astropy-[0-9]+", name))[:4]
    if len(tasks) != 4:
        raise ValueError("missing matched tasks")
    targets = []
    for model in RUNS:
        for task in tasks:
            folder = out / model / task
            folder.mkdir(exist_ok=True)
            for part, filename in (
                ("trajs", task + ".traj"),
                ("trajs", task + ".patch"),
                ("logs", "report.json"),
                ("logs", "patch.diff"),
            ):
                targets.append((folder / filename, f"{S3}/{model}/{part}/{task}/{filename}"))
    with ThreadPoolExecutor(max_workers=2) as pool:
        for (path, _), digest in zip(targets, pool.map(swe_fetch, targets), strict=True):
            files[str(path.relative_to(out))] = digest
    with (out / "manifest.json").open("x") as f:
        json.dump(dict(tasks=tasks, models=RUNS, revision=REVISION, files=files), f, indent=2)
    print(tasks, len(files))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=("commons", "agentlogs", "finqa", "swe"))
    parser.add_argument("--save-to", type=Path, required=True)
    args = parser.parse_args()
    if args.dataset == "finqa":
        finqa(args.save_to)
    elif args.dataset == "swe":
        swe_acquire(args.save_to)
    else:
        acquire(COMMONS if args.dataset == "commons" else AGENTLOGS, args.save_to)
