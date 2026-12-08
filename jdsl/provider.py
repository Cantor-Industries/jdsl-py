"""The LLM backend. LanguageModel.generate dispatches by model-id prefix,
pulls keys from per-provider routers, and rotates them on auth/rate-limit
failures. Tinker models use its OpenAI-compatible chat-completions API."""

from __future__ import annotations

import json
import time

from jdsl import config
from jdsl.context import ModelTurn, ToolCall
from jdsl.router import RoundRobinRouter

DEFAULT_MODEL = "claude-opus-4-8"
_MAX_ATTEMPTS = 5
_TRANSIENT_ATTEMPTS = 3
_BACKOFF_BASE_SECONDS = 0.5

# Tinker chat models burn reasoning tokens from the same budget as the answer
# (a hybrid model like DeepSeek-V4.1-Flash spends 30-150 tokens thinking before
# it emits anything), so a small cap yields `finish_reason=length` with no text.
# This is an output ceiling, not a cost: unused tokens are never billed.
_TINKER_MAX_TOKENS = 4096


class _RetryableAuthError(Exception):
    """Marker: an auth/balance/rate-limit failure worth rotating keys for."""


class _RetryableTransientError(Exception):
    """Marker: a timeout, connection failure, or 5xx worth retrying with backoff."""


class LanguageModel:
    """Provider-dispatching language model with key rotation."""

    def __init__(self) -> None:
        self._routers: dict[str, RoundRobinRouter] = {}

    @classmethod
    def from_config(cls) -> LanguageModel: return cls()

    def _router(self, provider: str) -> RoundRobinRouter:
        if provider not in self._routers: self._routers[provider] = RoundRobinRouter(provider)
        return self._routers[provider]

    def generate(self, *, system: str, messages: list[dict[str, str]], model_id: str | None = None) -> str:
        model = model_id or DEFAULT_MODEL
        provider = config.provider_for_model(model)
        router = self._router(provider)
        if provider == "anthropic":
            backend = _anthropic_generate
        elif provider == "tinker":
            backend = _tinker_generate
        else:
            backend = _openai_compatible_generate
        last_error: Exception | None = None
        transient_attempts = 0
        attempts = 0
        while attempts < _MAX_ATTEMPTS:
            attempts += 1
            try:
                return backend(api_key=router.current(), provider=provider, model=model,
                               system=system, messages=messages)
            except _RetryableAuthError as err:
                last_error = err.__cause__ or err
                router.rotate()
            except _RetryableTransientError as err:
                last_error = err.__cause__ or err
                transient_attempts += 1
                if transient_attempts >= _TRANSIENT_ATTEMPTS:
                    break
                time.sleep(_BACKOFF_BASE_SECONDS * (2 ** (transient_attempts - 1)))
        raise RuntimeError(f"LanguageModel.generate failed after {attempts} attempts "
                           f"for provider {provider!r}.") from last_error

    def converse(self, *, system: str, messages: list[dict], tools: list[dict],
                 model_id: str | None = None) -> ModelTurn:
        """One tool-calling turn. `messages` is neutral history (user/assistant/tool
        items), `tools` is neutral specs (name/description/parameters). Returns a
        ModelTurn: final text, or tool calls to run and feed back. Used by react."""
        model = model_id or DEFAULT_MODEL
        provider = config.provider_for_model(model)
        router = self._router(provider)
        backend = _anthropic_converse if provider == "anthropic" else _openai_converse
        last_error: Exception | None = None
        transient_attempts = 0
        attempts = 0
        while attempts < _MAX_ATTEMPTS:
            attempts += 1
            try:
                return backend(api_key=router.current(), provider=provider, model=model,
                               system=system, messages=messages, tools=tools)
            except _RetryableAuthError as err:
                last_error = err.__cause__ or err
                router.rotate()
            except _RetryableTransientError as err:
                last_error = err.__cause__ or err
                transient_attempts += 1
                if transient_attempts >= _TRANSIENT_ATTEMPTS:
                    break
                time.sleep(_BACKOFF_BASE_SECONDS * (2 ** (transient_attempts - 1)))
        raise RuntimeError(f"LanguageModel.converse failed after {attempts} attempts "
                           f"for provider {provider!r}.") from last_error


def _anthropic_generate(*, api_key, provider, model, system, messages) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    try:
        response = client.messages.create(model=model, max_tokens=16000,
                                           system=system or anthropic.NOT_GIVEN,
                                           messages=messages)  # type: ignore[arg-type]
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (anthropic.APITimeoutError, anthropic.APIConnectionError, anthropic.InternalServerError) as err:
        raise _RetryableTransientError from err
    return "".join(b.text for b in response.content if getattr(b, "type", None) == "text")


def _openai_compatible_generate(*, api_key, provider, model, system, messages) -> str:
    import openai
    client = openai.OpenAI(api_key=api_key, base_url=config.BASE_URLS.get(provider))
    chat = ([{"role": "system", "content": system}] if system else []) + list(messages)
    try:
        # temperature=0 so predict leaves decode deterministically
        response = client.chat.completions.create(model=model, max_tokens=16000, temperature=0,
                                                  messages=chat)  # type: ignore[arg-type]
    except (openai.AuthenticationError, openai.PermissionDeniedError, openai.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as err:
        raise _RetryableTransientError from err
    return response.choices[0].message.content or ""


def _tinker_generate(*, api_key, provider, model, system, messages) -> str:
    """Generate from Tinker's OpenAI-compatible inference API.

    Tinker serves chat/instruction-tuned models on `/chat/completions`, which is
    what jdsl wants for `predict` leaves. Its pretrained *base* models reject
    chat ("Base model ... is not a chat model"), so those fall back to the raw
    `/completions` text-continuation endpoint.
    """
    import openai
    client = openai.OpenAI(api_key=api_key, base_url=config.BASE_URLS[provider])
    chat = ([{"role": "system", "content": system}] if system else []) + [
        {"role": m["role"], "content": m["content"]} for m in messages]
    try:
        try:
            response = client.chat.completions.create(
                model=model, max_tokens=_TINKER_MAX_TOKENS, temperature=0,
                messages=chat)  # type: ignore[arg-type]
        except openai.BadRequestError as err:
            if "is not a chat model" not in str(err):
                raise
            response = client.completions.create(
                model=model, max_tokens=_TINKER_MAX_TOKENS, temperature=0,
                prompt=_to_completion_prompt(system, messages))
            return response.choices[0].text or ""
    except (openai.AuthenticationError, openai.PermissionDeniedError, openai.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as err:
        raise _RetryableTransientError from err
    choice = response.choices[0]
    text = choice.message.content or ""
    if not text and choice.finish_reason == "length":
        # Reasoning models spend the budget thinking first; an empty reply means
        # the cap was hit before any answer token. Surface it instead of letting
        # a leaf record a blank string as a successful prediction.
        raise RuntimeError(
            f"Tinker model {model!r} hit its {_TINKER_MAX_TOKENS}-token limit while still "
            "reasoning and returned no answer text; raise _TINKER_MAX_TOKENS or pass "
            "reasoning_effort=False for a hybrid model.")
    return text


def _anthropic_converse(*, api_key, provider, model, system, messages, tools) -> ModelTurn:
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    specs = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
    try:
        response = client.messages.create(model=model, max_tokens=16000, temperature=0,
                                           system=system or anthropic.NOT_GIVEN,
                                           tools=specs,  # type: ignore[arg-type]
                                           messages=_to_anthropic(messages))  # type: ignore[arg-type]
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (anthropic.APITimeoutError, anthropic.APIConnectionError, anthropic.InternalServerError) as err:
        raise _RetryableTransientError from err
    text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
    calls = [ToolCall(id=b.id, name=b.name, arguments=dict(b.input))  # type: ignore[arg-type]
             for b in response.content if getattr(b, "type", None) == "tool_use"]
    return ModelTurn(text=text, tool_calls=calls)


def _openai_converse(*, api_key, provider, model, system, messages, tools) -> ModelTurn:
    import openai
    client = openai.OpenAI(api_key=api_key, base_url=config.BASE_URLS.get(provider))
    specs = [{"type": "function", "function": t} for t in tools]
    chat = ([{"role": "system", "content": system}] if system else []) + _to_openai(messages)
    try:
        response = client.chat.completions.create(model=model, max_tokens=16000, temperature=0,
                                                  tools=specs,  # type: ignore[arg-type]
                                                  messages=chat)  # type: ignore[arg-type]
    except (openai.AuthenticationError, openai.PermissionDeniedError, openai.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as err:
        raise _RetryableTransientError from err
    msg = response.choices[0].message
    calls = [ToolCall(id=c.id, name=c.function.name, arguments=json.loads(c.function.arguments or "{}"))
             for c in (msg.tool_calls or [])]
    return ModelTurn(text=msg.content or "", tool_calls=calls)


def _to_anthropic(messages: list[dict]) -> list[dict]:
    """Neutral history -> Anthropic messages. Tool results are user-role
    tool_result blocks; consecutive ones coalesce into a single user turn."""
    out: list[dict] = []
    for m in messages:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["content"]})
        elif m["role"] == "assistant":
            content: list[dict] = []
            if m.get("content"): content.append({"type": "text", "text": m["content"]})
            content += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                        for c in m.get("tool_calls", [])]
            out.append({"role": "assistant", "content": content})
        else:  # tool result
            block = {"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
    return out


def _to_openai(messages: list[dict]) -> list[dict]:
    """Neutral history -> OpenAI chat messages (tool_calls on assistant, tool role)."""
    out: list[dict] = []
    for m in messages:
        if m["role"] == "user":
            out.append({"role": "user", "content": m["content"]})
        elif m["role"] == "assistant":
            entry: dict = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                entry["tool_calls"] = [{"id": c.id, "type": "function",
                                        "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                                       for c in m["tool_calls"]]
            out.append(entry)
        else:  # tool result
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
    return out


def _to_completion_prompt(system: str, messages: list[dict]) -> str:
    """Render neutral conversation history as the plain text Tinker expects."""
    lines: list[str] = []
    if system:
        lines.append(f"System: {system}")
    for message in messages:
        role = message["role"]
        label = {"user": "User", "assistant": "Assistant", "tool": "Tool"}.get(role, role.title())
        content = message.get("content", "")
        if role == "tool" and message.get("name"):
            label = f"Tool ({message['name']})"
        lines.append(f"{label}: {content}")
    lines.append("Assistant:")
    return "\n".join(lines)


__all__ = ["LanguageModel", "DEFAULT_MODEL"]
