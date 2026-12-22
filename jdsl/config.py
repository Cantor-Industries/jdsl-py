"""Credential storage + provider inference. Keys live in
~/.local/share/recon/auth.json as {"<provider>": {"api_keys": [...]}}, and a
.env in the working directory is loaded on import."""

from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()  # so DEEPSEEK_API_KEY etc. are picked up without exporting

SUPPORTED_PROVIDERS = ("anthropic", "openai", "deepseek", "google", "tinker")

ENV_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "google": "GOOGLE_API_KEY",
    "tinker": "TINKER_API_KEY",
}

# OpenAI-compatible base URLs (Anthropic uses its own SDK, so it's absent).
BASE_URLS = {
    "deepseek": "https://api.deepseek.com",
    "openai": None,
    "tinker": "https://tinker.thinkingmachines.dev/services/tinker-prod/oai/api/v1",
    # Exact `:serving` IDs use the production serving endpoint, not the legacy
    # training/sampling base URL. Selection is model-specific and offline.
    "tinker_serving": "https://serving.thinkingmachines.dev/prod/oai/api/v1",
}

# Model-id organizations hosted only on Tinker. Native DeepSeek's own API uses
# bare ids (`deepseek-chat`), so an `org/model` id from one of these means
# Tinker — including `openai/*`, which is Tinker's gpt-oss weights, not the
# OpenAI API (that one uses bare `gpt-*` ids).
TINKER_ORGS = ("thinkingmachines", "deepseek-ai", "qwen", "moonshotai", "nvidia", "zai-org", "openai")


def provider_for_model(model_id: str) -> str:
    name = model_id.lower()
    org = name.split("/", 1)[0] if "/" in name else ""
    # Tinker checkpoints and extended-context variants: `<org>/<model>:peft:<ctx>`
    # (plus the free tier's `:free`), which no other provider uses.
    if ":peft:" in name or name.endswith(":free"):
        return "tinker"
    # `<org>/<model>` from a Tinker-hosted org wins over any bare-prefix rule:
    # DeepSeek's own API has no `deepseek-ai/...` ids, only `deepseek-chat`.
    if org in TINKER_ORGS:
        return "tinker"
    if name.startswith("claude"):
        return "anthropic"
    if name.startswith("deepseek"):
        return "deepseek"
    if name.startswith(("gpt", "o1", "o3", "o4")):
        return "openai"
    if name.startswith("gemini"):
        return "google"
    if name.startswith("inkling"):
        return "tinker"
    return "anthropic"


def base_url_for_model(model_id: str) -> str | None:
    """Resolve the documented endpoint without a provider network request."""
    if model_id.endswith(":serving"):
        return BASE_URLS["tinker_serving"]
    provider = provider_for_model(model_id)
    return BASE_URLS.get(provider) if provider != "tinker" else None


def tinker_base_url_for_model(model_id: str) -> str:
    """Select Tinker's serving or legacy training endpoint only for Tinker IDs."""
    if provider_for_model(model_id) != "tinker":
        raise ValueError("a Tinker endpoint requires an exact Tinker model ID")
    return BASE_URLS["tinker_serving"] if model_id.endswith(":serving") else BASE_URLS["tinker"]


def config_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    return Path(base) / "recon"


def auth_path() -> Path:
    return config_dir() / "auth.json"


def load() -> dict[str, dict[str, list[str]]]:
    path = auth_path()
    return json.loads(path.read_text()) if path.exists() else {}


def save(config: dict[str, dict[str, list[str]]]) -> None:
    path = auth_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2))


def add_keys(provider: str, keys: list[str]) -> list[str]:
    """Merge keys into provider's list, de-duplicating. Returns the merged list."""
    if provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"Unknown provider {provider!r}. Supported: {', '.join(SUPPORTED_PROVIDERS)}.")
    config = load()
    merged = list(config.get(provider, {}).get("api_keys", []))
    for key in keys:
        if key not in merged:
            merged.append(key)
    config[provider] = {"api_keys": merged}
    save(config)
    return merged


def keys_for(provider: str) -> list[str]:
    """Stored keys for provider, else the provider's env var."""
    stored = load().get(provider, {}).get("api_keys", [])
    if stored:
        return list(stored)
    env_value = os.environ.get(ENV_KEYS.get(provider, ""))
    return [env_value] if env_value else []
