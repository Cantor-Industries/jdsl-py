"""The LLM backend. LanguageModel.generate dispatches by model-id prefix,
pulls keys from per-provider routers, and rotates them on auth/rate-limit
failures. Tinker models use its OpenAI-compatible chat-completions API."""

from __future__ import annotations

import json
import math
import time
from typing import Any

from jdsl import config
from jdsl.context import ModelTurn, ToolCall
from jdsl.router import RoundRobinRouter
from jdsl.telemetry import InferenceRecord, InferenceTelemetry, response_metadata

DEFAULT_MODEL = "claude-opus-4-8"
_MAX_ATTEMPTS = 5
_TRANSIENT_ATTEMPTS = 5
_BACKOFF_BASE_SECONDS = 0.5

# Tinker chat models burn reasoning tokens from the same budget as the answer
# (a hybrid model like DeepSeek-V4.1-Flash spends 30-150 tokens thinking before
# it emits anything), so a small cap yields `finish_reason=length` with no text.
# This is an output ceiling, not a cost: unused tokens are never billed.
_TINKER_MAX_TOKENS = 4096


class _RetryableAuthError(Exception):
    """Marker: an auth/balance/rate-limit failure worth rotating keys for."""


class _AdmissionDenied(Exception):
    """A local guard denied this transport attempt; it must never be retried."""


class _RetryableTransientError(Exception):
    """Marker: a timeout, connection failure, or 5xx worth retrying with backoff."""


class LanguageModel:
    """Provider-dispatching language model with key rotation."""

    def __init__(self, *, telemetry: InferenceTelemetry | None = None, clock=None, sleep=None, admission=None) -> None:
        self._routers: dict[str, RoundRobinRouter] = {}
        self._request_options: dict[str, Any] | None = None
        self._provider_options: dict[str, Any] = {}
        self.telemetry = telemetry if telemetry is not None else InferenceTelemetry()
        self._clock = clock or time.monotonic
        self._sleep = sleep or time.sleep
        # Optional shared pre-dispatch policy for a separately authorized live
        # evaluator. None keeps the established no-cap API exactly as before.
        self._admission = admission
        self._attempt_admission = None
        self._request_guard = None

    def _admit_request(self, kwargs: dict[str, Any]) -> None:
        if self._request_guard is not None:
            # An offline or non-generating tokenizer validates the exact request;
            # this callback never performs provider inference itself.
            self._request_guard(**kwargs)

    def _timed_request_options(self, options: dict[str, Any] | None) -> dict[str, Any] | None:
        timeout = getattr(self, "_transport_timeout_seconds", None)
        if timeout is None:
            return options
        return {**(options or {}), "timeout_seconds": timeout}

    @classmethod
    def from_config(cls) -> LanguageModel:
        return cls()

    def _router(self, provider: str) -> RoundRobinRouter:
        if provider not in self._routers:
            self._routers[provider] = RoundRobinRouter(provider)
        return self._routers[provider]

    def _generate_request(
        self, *, provider: str, model: str, system: str, messages: list[dict], operation: str, tools=None
    ) -> dict:
        """Resolve optional decoding values shared with budget reservations.

        No configured guard means ``request_options=None`` and preserves the
        established public APIs' limits and zero-temperature sampling.
        """
        return {
            "provider": provider,
            "model": model,
            "system": system,
            "messages": messages,
            "operation": operation,
            "tools": tools,
            "request_options": self._request_options,
        }

    def generate(self, *, system: str, messages: list[dict[str, str]], model_id: str | None = None) -> str:
        model = model_id or DEFAULT_MODEL
        provider = config.provider_for_model(model)
        if provider == "anthropic":
            backend = _anthropic_generate
        elif provider == "tinker":
            backend = _tinker_generate
        else:
            backend = _openai_compatible_generate
        request = self._generate_request(
            provider=provider, model=model, system=system, messages=messages, operation="generate"
        )
        return self._infer(
            backend,
            "generate",
            provider,
            model,
            system=system,
            messages=messages,
            request_options=self._timed_request_options(request["request_options"]),
        )

    def converse(
        self, *, system: str, messages: list[dict], tools: list[dict], model_id: str | None = None
    ) -> ModelTurn:
        """One tool-calling turn. `messages` is neutral history (user/assistant/tool
        items), `tools` is neutral specs (name/description/parameters). Returns a
        ModelTurn: final text, or tool calls to run and feed back. Used by react."""
        model = model_id or DEFAULT_MODEL
        provider = config.provider_for_model(model)
        backend = _anthropic_converse if provider == "anthropic" else _openai_converse
        request = self._generate_request(
            provider=provider, model=model, system=system, messages=messages, operation="converse", tools=tools
        )
        return self._infer(
            backend,
            "converse",
            provider,
            model,
            system=system,
            messages=messages,
            tools=tools,
            request_options=self._timed_request_options(request["request_options"]),
        )

    def _infer(self, backend, operation, provider, model, **kwargs):
        """Make one observable model call using the established retry policy."""
        if self._admission is not None and not self._admission(model, operation):
            raise RuntimeError("provider admission budget denied the requested live call")
        router = self._router(provider)
        responses, attempts, auth_retries, transient_retries = [], 0, 0, 0
        last_error = failure = None
        started = self._clock()
        try:
            while attempts < _MAX_ATTEMPTS:
                self.last_responses = []
                # Resolve credentials after reserving this specific HTTP attempt:
                # a missing/rotated key cannot evade transport or usage accounting.
                api_key = None
                try:
                    # Every first request and retry consumes one independent
                    # transport reservation before the backend can be entered.
                    if self._attempt_admission is not None and not self._attempt_admission(model, operation):
                        raise _AdmissionDenied("provider transport-attempt budget denied this request")
                    attempts += 1
                    self._admit_request(kwargs)
                    api_key = router.current()
                    reply = backend(
                        api_key=api_key, provider=provider, model=model, telemetry=self.last_responses, **kwargs
                    )
                    for response in self.last_responses:
                        self.telemetry.validate_response(response, provider, model)
                    responses.extend(self.last_responses)
                    return reply
                except _AdmissionDenied as error:
                    # Local cap denial stops retrying immediately, before the
                    # next transport. RuntimeError preserves the public guard API.
                    responses.extend(self.last_responses)
                    failure = RuntimeError(str(error))
                    raise failure from error
                except ValueError as error:
                    responses.extend(self.last_responses)
                    failure = error
                    raise
                except _RetryableAuthError as err:
                    last_error = err.__cause__ or err
                    auth_retries += 1
                    responses.extend(self.last_responses)
                    if attempts >= _MAX_ATTEMPTS:
                        break
                    router.rotate()
                except _RetryableTransientError as err:
                    last_error = err.__cause__ or err
                    transient_retries += 1
                    responses.extend(self.last_responses)
                    if transient_retries >= _TRANSIENT_ATTEMPTS:
                        break
                    self._sleep(_BACKOFF_BASE_SECONDS * (2 ** (transient_retries - 1)))
                except Exception as error:
                    # A response received before parsing/content validation failed
                    # is still real work. Re-raise the original exception type.
                    responses.extend(self.last_responses)
                    failure = error
                    raise
                finally:
                    release_attempt = getattr(self, "_release_attempt", None)
                    if release_attempt is not None:
                        release_attempt()
                    # Auth rotation is process-local and can outlive this call;
                    # do not leave credential material in a persisted snapshot.
                    self.last_responses = []
            failure = RuntimeError(
                f"LanguageModel.{operation} failed after {attempts} attempts for provider {provider!r}."
            )
            raise failure from last_error
        except BaseException as error:
            failure = failure if failure is not None else error
            raise
        finally:
            runtime_cost = [row.runtime_cost for row in responses if row.runtime_cost is not None]
            self.telemetry.append(
                InferenceRecord(
                    provider=provider,
                    model_id=model,
                    operation=operation,
                    attempts=attempts,
                    auth_retries=auth_retries,
                    transient_retries=transient_retries,
                    latency_seconds=max(self._clock() - started, 0.0),
                    responses=responses,
                    endpoint_fallbacks=sum(row.endpoint == "completions" for row in responses),
                    ok=failure is None,
                    error=repr(failure) if failure is not None else None,
                    runtime_cost=runtime_cost or None,
                )
            )


def _anthropic_generate(*, api_key, provider, model, system, messages, telemetry=None, request_options=None) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    try:
        response = client.messages.create(
            model=model,
            max_tokens=(request_options or {}).get("max_tokens", 16000),
            system=system or anthropic.NOT_GIVEN,
            messages=messages,
        )  # type: ignore[arg-type]
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (anthropic.APITimeoutError, anthropic.APIConnectionError, anthropic.InternalServerError) as err:
        raise _RetryableTransientError from err
    if telemetry is not None:
        telemetry.append(response_metadata(response, "messages"))
    return "".join(b.text for b in response.content if getattr(b, "type", None) == "text")


def _openai_compatible_generate(
    *, api_key, provider, model, system, messages, telemetry=None, request_options=None
) -> str:
    import openai

    client = openai.OpenAI(
        api_key=api_key,
        base_url=(config.tinker_base_url_for_model(model) if provider == "tinker" else config.BASE_URLS.get(provider)),
        **_transport_kwargs(request_options),
    )
    chat = ([{"role": "system", "content": system}] if system else []) + list(messages)
    try:
        # temperature=0 so predict leaves decode deterministically
        options = {
            "model": model,
            "max_tokens": (request_options or {}).get("max_tokens", 16000),
            "temperature": (request_options or {}).get("temperature", 0),
            "messages": chat,
        }
        if request_options is not None and "seed" in request_options:
            options["seed"] = request_options["seed"]
        response = client.chat.completions.create(**options)  # type: ignore[arg-type]
    except (openai.AuthenticationError, openai.PermissionDeniedError, openai.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as err:
        raise _RetryableTransientError from err
    if telemetry is not None:
        telemetry.append(response_metadata(response, "chat.completions"))
    return response.choices[0].message.content or ""


def _tinker_generate(*, api_key, provider, model, system, messages, telemetry=None, request_options=None) -> str:
    """Generate from Tinker's OpenAI-compatible inference API.

    Tinker serves chat/instruction-tuned models on `/chat/completions`, which is
    what jdsl wants for `predict` leaves. Its pretrained *base* models reject
    chat ("Base model ... is not a chat model"), so those fall back to the raw
    `/completions` text-continuation endpoint.
    """
    import openai

    client = openai.OpenAI(
        api_key=api_key, base_url=config.tinker_base_url_for_model(model), **_transport_kwargs(request_options)
    )
    chat = ([{"role": "system", "content": system}] if system else []) + [
        {"role": m["role"], "content": m["content"]} for m in messages
    ]
    max_tokens = (request_options or {}).get("max_tokens", _TINKER_MAX_TOKENS)
    temperature = (request_options or {}).get("temperature", 0)
    options = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        **((request_options or {}).get("provider_options") or {}),
    }
    if request_options is not None and "seed" in request_options:
        options["seed"] = request_options["seed"]
    try:
        try:
            response = client.chat.completions.create(**options, messages=chat)  # type: ignore[arg-type]
            if telemetry is not None:
                telemetry.append(response_metadata(response, "chat.completions"))
        except openai.BadRequestError as err:
            # Exact serving deployments are chat-only in the guarded pilot. A
            # second SDK request cannot be hidden inside one admitted attempt.
            if "is not a chat model" not in str(err) or model.endswith(":serving"):
                raise
            response = client.completions.create(**options, prompt=_to_completion_prompt(system, messages))
            if telemetry is not None:
                telemetry.append(response_metadata(response, "completions"))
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
            f"Tinker model {model!r} hit its {max_tokens}-token limit while still "
            "reasoning and returned no answer text; raise max_tokens or pass "
            "reasoning_effort=False for a hybrid model."
        )
    return text


def _transport_kwargs(request_options: dict[str, Any] | None) -> dict[str, float]:
    """Apply only an explicitly admitted request timeout; preserve legacy defaults."""
    if request_options is None or request_options.get("timeout_seconds") is None:
        return {}
    timeout = request_options["timeout_seconds"]
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("an admitted transport timeout must be a positive finite number")
    # The guarded pilot owns one admission reservation per actual SDK request.
    # SDK-internal retrying would bypass transport counters and USD reservations.
    return {"timeout": timeout, "max_retries": 0}


def _anthropic_converse(
    *, api_key, provider, model, system, messages, tools, telemetry=None, request_options=None
) -> ModelTurn:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    specs = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
    try:
        response = client.messages.create(
            model=model,
            max_tokens=(request_options or {}).get("max_tokens", 16000),
            temperature=(request_options or {}).get("temperature", 0),
            system=system or anthropic.NOT_GIVEN,
            tools=specs,  # type: ignore[arg-type]
            messages=_to_anthropic(messages),
        )  # type: ignore[arg-type]
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (anthropic.APITimeoutError, anthropic.APIConnectionError, anthropic.InternalServerError) as err:
        raise _RetryableTransientError from err
    if telemetry is not None:
        telemetry.append(response_metadata(response, "messages"))
    text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
    calls = [
        ToolCall(id=b.id, name=b.name, arguments=dict(b.input))  # type: ignore[arg-type]
        for b in response.content
        if getattr(b, "type", None) == "tool_use"
    ]
    return ModelTurn(text=text, tool_calls=calls)


def _openai_converse(
    *, api_key, provider, model, system, messages, tools, telemetry=None, request_options=None
) -> ModelTurn:
    import openai

    client = openai.OpenAI(
        api_key=api_key,
        base_url=(config.tinker_base_url_for_model(model) if provider == "tinker" else config.BASE_URLS.get(provider)),
        **_transport_kwargs(request_options),
    )
    specs = [{"type": "function", "function": t} for t in tools]
    chat = ([{"role": "system", "content": system}] if system else []) + _to_openai(messages)
    options = {
        "model": model,
        "max_tokens": (request_options or {}).get("max_tokens", 16000),
        "temperature": (request_options or {}).get("temperature", 0),
        "tools": specs,
        "messages": chat,
        **((request_options or {}).get("provider_options") or {}),
    }
    if request_options is not None and "seed" in request_options:
        options["seed"] = request_options["seed"]
    try:
        response = client.chat.completions.create(**options)  # type: ignore[arg-type]
    except (openai.AuthenticationError, openai.PermissionDeniedError, openai.RateLimitError) as err:
        raise _RetryableAuthError from err
    except (openai.APITimeoutError, openai.APIConnectionError, openai.InternalServerError) as err:
        raise _RetryableTransientError from err
    if telemetry is not None:
        telemetry.append(response_metadata(response, "chat.completions"))
    msg = response.choices[0].message
    calls = [
        ToolCall(id=c.id, name=c.function.name, arguments=json.loads(c.function.arguments or "{}"))
        for c in (msg.tool_calls or [])
    ]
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
            if m.get("content"):
                content.append({"type": "text", "text": m["content"]})
            content += [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in m.get("tool_calls", [])
            ]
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
                entry["tool_calls"] = [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                    for c in m["tool_calls"]
                ]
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
