"""Shared B18 Tinker sampling budget. All ledger amounts are integer nanodollars."""

import sqlite3
from contextlib import closing
from pathlib import Path

MODELS = (
    "deepseek-ai/DeepSeek-V4.1-Flash-1214:peft:262144",
    "Qwen/Qwen3.5-4B:peft:262144",
)
# https://tinker-docs.thinkingmachines.ai/tinker/models.json, full prefill and sample
RATES = {MODELS[0]: (350, 1400), MODELS[1]: (100, 500)}
LIMIT = 200_000_000_000
LEDGER = Path(__file__).resolve().parents[3] / "benchmarks/v0.1/raw/b18-spend.sqlite"
TOTAL = "SELECT COALESCE(SUM(COALESCE(charged,reserved)),0) FROM calls"


class Ledger:
    def __init__(self, path=LEDGER):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY, model TEXT, owner TEXT, inputs INTEGER, max_output INTEGER,
                reserved INTEGER, outputs INTEGER, charged INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP)""")

    def exposure(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(TOTAL).fetchone()[0]

    def reserve(self, model, owner, inputs, limit):
        if model not in MODELS or any(type(x) is not int or x <= 0 for x in (inputs, limit)) or inputs + limit > 262144:
            raise ValueError("model or token limits outside authority")
        prefill, sample = RATES[model]
        worst = inputs * prefill + limit * sample
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(TOTAL).fetchone()[0] + worst > LIMIT:
                raise ValueError("B18 cumulative USD ceiling")
            return db.execute(
                "INSERT INTO calls(model,owner,inputs,max_output,reserved) VALUES(?,?,?,?,?)",
                (model, owner, inputs, limit, worst),
            ).lastrowid

    def settle(self, number, outputs):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT model,inputs,max_output FROM calls WHERE id=? AND charged IS NULL", (number,)
            ).fetchone()
            if not row or type(outputs) is not int or not 0 <= outputs <= row[2]:
                raise ValueError("invalid or duplicate settlement")
            prefill, sample = RATES[row[0]]
            charged = row[1] * prefill + outputs * sample
            db.execute("UPDATE calls SET outputs=?,charged=? WHERE id=?", (outputs, charged, number))
            return charged


SLUGS = {MODELS[0]: "deepseek", MODELS[1]: "qwen"}
TOKENIZERS = {
    MODELS[0]: (
        "deepseek-ai/DeepSeek-V4.1-Flash",
        "314113f8a7dadb388215396ba5fbee2c610a04d6",
        "d959d804d5101b79a49b6ff1bf3c54cd5affa9a5a78c503d925f3090040b31c3",
        "6ac8c8dc065ed118161d02dd532749ae3f52c243deac27872134fae2f50d8547",
        "c90dfa01249db1be4245780a052ede752e1361c612ac6d08e2bdada7d599476b",
    ),
    MODELS[1]: (
        "Qwen/Qwen3.5-4B",
        "851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a",
        "a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715",
        "316230d6a809701f4db5ea8f8fc862bc3a6f3229c937c174e674ff3ca0a64ac8",
        "5f9e4d4901a92b997e463c1f46055088b6cca5ca61a6522d1b9f64c4bb81cb42",
    ),
}


def tokenizer_for(model, folder):
    import hashlib

    from transformers import AutoTokenizer

    root = folder / SLUGS[model]
    files = ("chat_template.jinja", "tokenizer_config.json", "tokenizer.json")
    if tuple(hashlib.sha256((root / k).read_bytes()).hexdigest() for k in files) != TOKENIZERS[model][2:]:
        raise ValueError("tokenizer identity mismatch")
    tok = AutoTokenizer.from_pretrained(root, local_files_only=True, trust_remote_code=False)
    if tok.eos_token_id is None or not tok.chat_template:
        raise ValueError("missing chat template or stop token")
    encode_prompt(tok, [{"role": "user", "content": "D01 tokenization check"}])
    return tok


def encode_prompt(tokenizer, messages):
    options = dict(add_generation_prompt=True, enable_thinking=False)
    text = tokenizer.apply_chat_template(messages, tokenize=False, **options)
    ids = tokenizer.encode(text, add_special_tokens=False)
    if not ids or ids != tokenizer.apply_chat_template(messages, tokenize=True, return_dict=False, **options):
        raise ValueError("tokenization mismatch")
    return ids


class Sampler:
    """One authenticated sampling session. Only retrieval polls may repeat."""

    def __init__(self, model, tokenizers, pricebook):
        import asyncio
        import json
        import logging
        from decimal import Decimal

        from dotenv import dotenv_values
        from tinker._client import AsyncTinker

        logging.getLogger("httpx").setLevel(logging.ERROR)
        logging.getLogger("tinker").setLevel(logging.ERROR)
        self.model = model
        self.ledger = Ledger()
        self.session = None
        self.owner = None
        self.records = []
        self.failed = False
        self.seq = 0
        self.tokenizer = tokenizer_for(model, tokenizers)
        (self.rate,) = [row for row in json.loads(pricebook.read_text()) if row["tinker_id"] == model]
        rates = tuple(Decimal(self.rate[k].removeprefix("$")) * 1000 for k in ("prefill", "sample"))
        if rates != RATES[model] or Decimal(self.rate["cached_prefill"].removeprefix("$")) * 1000 > rates[0]:
            raise ValueError("pricing drift")
        self.runner = asyncio.Runner()
        key = dotenv_values(LEDGER.parents[3] / ".env", interpolate=False).get("TINKER_API_KEY")
        if not key:
            raise ValueError("Tinker credential unavailable")
        self.client = AsyncTinker(
            api_key=key, max_retries=0, timeout=60, base_url="https://tinker.thinkingmachines.dev/services/tinker-prod"
        )
        self.runner.run(self.start())

    async def start(self):
        import tinker
        from tinker import types

        service = self.client.service
        result = await service.get_server_capabilities()
        entries = [item if isinstance(item, dict) else item.model_dump() for item in result.supported_models]
        (matched,) = [r for r in entries if r["model_name"] == self.model]
        if (
            matched["sampleable"] is not True
            or matched["tokenizer_id"] != TOKENIZERS[self.model][0]
            or matched["max_context_length"] != 262144
        ):
            raise ValueError("authenticated capabilities changed")
        self.capability = {k: matched[k] for k in ("model_name", "tokenizer_id", "max_context_length", "sampleable")}
        session = await service.create_session(
            request=types.CreateSessionRequest(tags=["jdsl-b18"], user_metadata=None, sdk_version=tinker.__version__)
        )
        sampling = await service.create_sampling_session(
            request=types.CreateSamplingSessionRequest(
                session_id=session.session_id, sampling_session_seq_id=0, base_model=self.model
            )
        )
        self.session = sampling.sampling_session_id

    def close(self):
        self.runner.run(self.client.close())
        self.runner.close()

    async def sample(self, inputs, limit):
        import asyncio

        from tinker import types

        req = types.SampleRequest(
            sampling_session_id=self.session,
            seq_id=self.seq,
            num_samples=1,
            prompt=types.ModelInput.from_ints(inputs),
            prompt_logprobs=False,
            sampling_params=types.SamplingParams(temperature=0, max_tokens=limit, stop=[self.tokenizer.eos_token_id]),
        )
        self.seq += 1
        future = await self.client.sampling.asample(
            request=req, max_retries=0, extra_headers={"X-Tinker-Sampling-Backpressure": "1"}
        )
        for _ in range(30):
            try:
                raw = await self.client.futures.with_raw_response.retrieve(
                    request=types.FutureRetrieveRequest(request_id=future.request_id), max_retries=0
                )
            except Exception as exc:
                if getattr(exc, "status_code", None) != 408:
                    raise
                continue
            result = await raw.json()
            if "sequences" in result:
                (sequence,) = result["sequences"]
                return sequence["tokens"]
            if "error" in result:
                raise RuntimeError("Tinker sample failed")
            await asyncio.sleep(1)
        raise TimeoutError("retrieval timeout")

    def __call__(self, messages):
        return self.runner.run(self.generate(messages, self.owner, self.records))

    async def generate(self, messages, owner, records):
        from time import perf_counter

        if self.failed or not owner:
            raise ValueError("sampling disabled after uncertain request or missing owner")
        limit = 256
        tokens = encode_prompt(self.tokenizer, messages)
        if len(tokens) > 8192:
            raise ValueError("pilot input limit")
        number = self.ledger.reserve(self.model, owner, len(tokens), limit)
        record = dict(id=number, input_tokens=len(tokens), output_tokens=None, usd=None)
        records.append(record)
        start = perf_counter()
        try:
            ids = await self.sample(tokens, limit)
            charged = self.ledger.settle(number, len(ids))
            record.update(output_tokens=len(ids), usd=charged / 1e9)
            return self.tokenizer.decode(ids, skip_special_tokens=True).strip()
        except Exception as exc:
            self.failed = self.failed or getattr(exc, "status_code", None) in (401, 402, 403)
            record.update(error=type(exc).__name__, status=getattr(exc, "status_code", None))
            raise RuntimeError(f"unresolved provider call {number}: {type(exc).__name__}") from None
        finally:
            record["seconds"] = perf_counter() - start
