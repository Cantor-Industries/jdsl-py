"""B21 public development A2. Build a prose procedure from construction only."""

from copy import deepcopy

from . import b19, b21, public
from .b21_audit import replay, require


def evidence(family, rows):
    roots = {r.name: r for r in public.portfolio() if r.split == "construction" and r.family == family}
    require(len(rows) == len(roots) == 10 and {r["case"] for r in rows} == set(roots), "construction membership")
    observations = []
    for row in sorted(rows, key=lambda r: r["case"]):
        require(row["arm"] == "training", "role")
        host = replay(roots[row["case"]], row)
        require(b21.check(host) is row["success"], "evidence mismatch")
        # Drop identifiers and literal payloads. Preserve tool order, repetition,
        # observed statuses, output field names and the final checker grade.
        steps = []
        for step in host.audit:
            result = step.get("result")
            summary = step.get("error", type(result).__name__)
            if isinstance(result, dict):
                summary = sorted(result)
            elif isinstance(result, str) and result.isalpha() and len(result) < 16:
                summary = result
            elif isinstance(result, list):
                summary = ["list", len(result)]
            steps.append([step["name"], summary])
        observations.append({"passed": row["success"], "steps": steps})
    return {"family": family, "schema": b19.SCHEMAS[family], "policy": b19.POLICY[family], "observations": observations}


def freeze(packet, text):
    require(
        isinstance(text, str) and 0 < len(text.strip()) <= 3000 and "```" not in text, "empty or non-prose procedure"
    )
    body = {"family": packet["family"], "evidence": public.digest(packet), "text": text.strip()}
    return {**body, "digest": public.digest(body)}


def advisory(family, artifact, digest):
    """Bind a frozen family procedure to the same model adapter used by the direct arm."""
    body = {k: v for k, v in artifact.items() if k != "digest"}
    require(body["family"] == family and public.digest(body) == artifact["digest"] == digest, "procedure mismatch")
    return (
        "\nAdvisory procedure from prior executions. Follow the current policy and observations first.\n" + body["text"]
    )


def instructions(family, artifact, digest):
    return b19.prompt(family) + advisory(family, artifact, digest)


def with_memory(family, artifact, digest, ask):
    note = advisory(family, artifact, digest)

    def invoke(messages):
        require(messages and messages[0]["role"] == "system", "missing tool instructions")
        actual = deepcopy(messages)
        actual[0]["content"] += note
        return ask(actual)

    return invoke


def run_public(case, folder, agent, artifact, digest):
    """B19 live driver with an advisory procedure. Log the actual provider inputs."""
    require(type(case) is public.Root and case in public.portfolio(), "public cases only")
    sent = []

    def ask(messages):
        agent.owner = f"B21/A2/public/{case.name}"
        sent.append(deepcopy(messages))
        return agent(messages)

    bound = with_memory(case.family, artifact, digest, ask)
    bound.records = agent.records
    row, _ = b19.direct(case, "A2", folder, bound)
    for turn, messages in zip(row["turns"], sent, strict=True):
        turn["messages"] = messages
    row["artifact"] = digest
    return row


def prompts():
    import hashlib
    from zipfile import ZipFile

    from jdsl_harness.eval.construction import SYSTEM_A2

    from .b21_audit import BASE, read

    archive = BASE / "B20-evidence-01.zip"
    require(
        hashlib.sha256(archive.read_bytes()).hexdigest()
        == "87c7332e01264e778551c775f8045543a768390cd4c7c263641a6fc022fed54d",
        "B20 source",
    )
    out = {}
    with ZipFile(archive) as z:
        for f in "DFS":
            rows = read(z, f"b19-01/deepseek/{f}")
            packet = evidence(f, [r for r in rows if r["arm"] == "training"])
            messages = [
                {
                    "role": "system",
                    "content": SYSTEM_A2
                    + "Summarize the observed successful strategies and failures in at most 120 English words. "
                    "The tool log contains summarized return types or statuses. Give guidance for fresh inputs. "
                    "Respect the provided policy. Do not include literal IDs, example answers or code.",
                },
                {"role": "user", "content": public.encode(packet)},
            ]
            out[f] = (packet, messages)
    return out


def main():
    import argparse
    import sqlite3
    from contextlib import closing
    from pathlib import Path

    from . import b18_tinker as tinker

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokenizers", type=Path, required=True)
    parser.add_argument("--pricebook", type=Path)
    parser.add_argument("--live-output", type=Path)
    args = parser.parse_args()
    model = tinker.MODELS[0]
    packets = prompts()
    tokenizer = tinker.tokenizer_for(model, args.tokenizers)
    sizes = {f: len(tinker.encode_prompt(tokenizer, m)) for f, (_, m) in packets.items()}
    print("Teacher input tokens", sizes, flush=True)
    require(all(0 < n <= 8192 for n in sizes.values()), "input limit")
    if not args.live_output:
        return
    require(args.pricebook is not None, "live construction requires a current pricebook")
    with closing(sqlite3.connect(tinker.LEDGER.as_uri() + "?mode=ro", uri=True)) as db:
        exposure = db.execute(tinker.TOTAL).fetchone()[0]
        require(
            db.execute("SELECT COUNT(*) FROM calls").fetchone()[0] == 7103 and exposure == 1517266800,
            "expected intact B20 ledger, no repeat B21 calls",
        )
    output = args.live_output
    output.mkdir(parents=True, exist_ok=False)

    def save(name, data):
        with (output / name).open("x") as stream:
            stream.write(public.encode(data) + "\n")

    save(
        "plan.json",
        {
            "model": model,
            "limit": 256,
            "input_tokens": sizes,
            "exposure_nano": exposure,
            "messages": {k: m for k, (_, m) in packets.items()},
        },
    )
    sampler = tinker.Sampler(model, args.tokenizers, args.pricebook)
    try:
        save("price.json", sampler.rate)
        for family, (packet, messages) in packets.items():
            sampler.records = []
            sampler.owner = f"B21/A2/public/{family}"
            record = {"evidence": public.digest(packet), "owner": sampler.owner, "usage": sampler.records}
            try:
                text = sampler(messages)
                record["response"] = text
                require(sampler.records[0]["output_tokens"] < 256, "teacher response may be truncated")
                record["procedure"] = freeze(packet, text)
            except Exception as exc:
                record["failure"] = type(exc).__name__
                if sampler.failed or isinstance(exc, RuntimeError):
                    raise
            finally:
                save(family + ".json", record)
    finally:
        save("exposure.json", {"exposure_nano": sampler.ledger.exposure()})
        sampler.close()


if __name__ == "__main__":
    main()
