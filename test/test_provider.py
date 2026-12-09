"""Provider dispatch and key rotation — backends are faked, never called."""

from __future__ import annotations

import pytest

from jdsl import ToolCall, config, provider
from jdsl.context import ModelTurn
from jdsl.router import NoKeysError


def test_generate_dispatches_by_model_prefix(isolated_config, monkeypatch):
    config.add_keys("anthropic", ["k"])
    config.add_keys("deepseek", ["k"])
    config.add_keys("tinker", ["k"])
    monkeypatch.setattr(provider, "_anthropic_generate", lambda **kw: "ANTHROPIC")
    monkeypatch.setattr(provider, "_openai_compatible_generate", lambda **kw: f"OAI:{kw['provider']}")
    monkeypatch.setattr(provider, "_tinker_generate", lambda **kw: f"TINKER:{kw['provider']}")

    lm = provider.LanguageModel()
    assert lm.generate(system="", messages=[], model_id="claude-opus-4-8") == "ANTHROPIC"
    assert lm.generate(system="", messages=[], model_id="deepseek-chat") == "OAI:deepseek"
    assert lm.generate(system="", messages=[], model_id="thinkingmachines/Inkling") == "TINKER:tinker"
    # Tinker-hosted, non-Inkling ids route to the same backend
    model_id = "deepseek-ai/DeepSeek-V4.1-Flash:peft:262144"
    assert lm.generate(system="", messages=[], model_id=model_id) == "TINKER:tinker"


def test_tinker_completion_prompt():
    assert provider._to_completion_prompt("be concise", [{"role": "user", "content": "hello"}]) == (
        "System: be concise\nUser: hello\nAssistant:"
    )


def test_tinker_converse_uses_chat_backend(isolated_config, monkeypatch):
    """Tinker serves tool calling on /chat/completions, so `react` works."""
    config.add_keys("tinker", ["k"])
    monkeypatch.setattr(provider, "_openai_converse", lambda **kw: ModelTurn(text="done"))
    turn = provider.LanguageModel().converse(
        system="", messages=[], tools=[], model_id="thinkingmachines/Inkling")
    assert turn.text == "done"


def test_generate_rotates_key_on_auth_error(isolated_config, monkeypatch):
    config.add_keys("deepseek", ["k1", "k2"])
    seen: list[str] = []
    n = {"i": 0}

    def flaky(**kw):
        seen.append(kw["api_key"])
        n["i"] += 1
        if n["i"] == 1:
            raise provider._RetryableAuthError
        return "ok"

    monkeypatch.setattr(provider, "_openai_compatible_generate", flaky)
    lm = provider.LanguageModel()
    assert lm.generate(system="", messages=[], model_id="deepseek-chat") == "ok"
    assert seen == ["k1", "k2"]  # rotated to the second key after the failure


def test_generate_raises_after_max_attempts(isolated_config, monkeypatch):
    config.add_keys("deepseek", ["k"])

    def always(**kw):
        raise provider._RetryableAuthError

    monkeypatch.setattr(provider, "_openai_compatible_generate", always)
    with pytest.raises(RuntimeError, match="failed after"):
        provider.LanguageModel().generate(system="", messages=[], model_id="deepseek-chat")


def test_generate_retries_transient_errors_with_backoff(isolated_config, monkeypatch):
    """P21: timeouts/5xx retry with exponential backoff and do not rotate keys."""
    config.add_keys("deepseek", ["k1", "k2"])
    seen: list[str] = []
    sleeps: list[float] = []

    def flaky(**kw):
        seen.append(kw["api_key"])
        if len(seen) < 3:
            raise provider._RetryableTransientError
        return "ok"

    monkeypatch.setattr(provider, "_openai_compatible_generate", flaky)
    monkeypatch.setattr(provider.time, "sleep", sleeps.append)
    assert provider.LanguageModel().generate(
        system="", messages=[], model_id="deepseek-chat") == "ok"
    assert seen == ["k1", "k1", "k1"]  # transient retries are separate from key rotation
    assert sleeps == [provider._BACKOFF_BASE_SECONDS,
                      provider._BACKOFF_BASE_SECONDS * 2]


def test_generate_raises_after_transient_attempts(isolated_config, monkeypatch):
    """P21: a permanent transient failure stops at the small transient bound."""
    config.add_keys("deepseek", ["k1", "k2"])
    calls: list[str] = []
    sleeps: list[float] = []

    def always(**kw):
        calls.append(kw["api_key"])
        raise provider._RetryableTransientError

    monkeypatch.setattr(provider, "_openai_compatible_generate", always)
    monkeypatch.setattr(provider.time, "sleep", sleeps.append)
    with pytest.raises(RuntimeError, match="failed after"):
        provider.LanguageModel().generate(system="", messages=[], model_id="deepseek-chat")
    assert len(calls) == provider._TRANSIENT_ATTEMPTS
    assert calls == ["k1"] * provider._TRANSIENT_ATTEMPTS
    assert len(sleeps) == provider._TRANSIENT_ATTEMPTS - 1


def test_converse_retries_transient_errors(isolated_config, monkeypatch):
    config.add_keys("deepseek", ["k"])
    calls: list[int] = []
    sleeps: list[float] = []

    def flaky(**kw):
        calls.append(1)
        if len(calls) == 1:
            raise provider._RetryableTransientError
        return ModelTurn(text="done")

    monkeypatch.setattr(provider, "_openai_converse", flaky)
    monkeypatch.setattr(provider.time, "sleep", sleeps.append)
    turn = provider.LanguageModel().converse(
        system="", messages=[], tools=[], model_id="deepseek-chat")
    assert turn.text == "done"
    assert len(calls) == 2
    assert sleeps == [provider._BACKOFF_BASE_SECONDS]


def test_generate_without_keys_raises(isolated_config):
    with pytest.raises(NoKeysError):
        provider.LanguageModel().generate(system="", messages=[], model_id="deepseek-chat")


# --- neutral <-> provider conversion (the native function-calling wire format) ---

def _history():
    """A full round: user, assistant-with-call, tool-result."""
    return [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "let me look",
         "tool_calls": [ToolCall(id="c1", name="lookup", arguments={"city": "Paris"})]},
        {"role": "tool", "tool_call_id": "c1", "name": "lookup", "content": "2.1M"},
    ]


def test_to_openai_shapes_tool_calls_and_results():
    out = provider._to_openai(_history())
    assert out[0] == {"role": "user", "content": "hi"}
    assert out[1]["role"] == "assistant"
    call = out[1]["tool_calls"][0]
    assert call["id"] == "c1" and call["function"]["name"] == "lookup"
    assert call["function"]["arguments"] == '{"city": "Paris"}'  # JSON-encoded string
    assert out[2] == {"role": "tool", "tool_call_id": "c1", "content": "2.1M"}


class _TinkerClient:
    """Fake OpenAI client: records requests, replays canned chat/completions replies."""

    def __init__(self, seen, chat=None, chat_error=None, completion=None):
        self._seen = seen
        self._chat = chat
        self._chat_error = chat_error
        self._completion = completion

        outer = self

        class _Endpoint:
            def __init__(self, kind):
                self._kind = kind

            def create(self, **kwargs):
                outer._seen.append((self._kind, kwargs))
                if self._kind == "chat":
                    if outer._chat_error is not None:
                        raise outer._chat_error
                    return outer._chat
                return outer._completion

        self.chat = type("Chat", (), {"completions": _Endpoint("chat")})()
        self.completions = _Endpoint("completions")


def _chat_reply(text="ok", finish_reason="stop"):
    message = type("Message", (), {"content": text})()
    return type("Response", (), {"choices": [type("Choice", (), {
        "message": message, "finish_reason": finish_reason})()]})()


def _completion_reply(text="ok"):
    return type("Response", (), {"choices": [type("Choice", (), {"text": text})()]})()


def test_tinker_generate_uses_chat_completions(monkeypatch):
    seen: list[tuple[str, dict]] = []
    monkeypatch.setattr("openai.OpenAI", lambda **kw: _TinkerClient(seen, chat=_chat_reply("4")))

    assert provider._tinker_generate(
        api_key="k", provider="tinker", model="deepseek-ai/DeepSeek-V4.1-Flash:peft:262144",
        system="be terse", messages=[{"role": "user", "content": "2+2?"}],
    ) == "4"
    kind, kwargs = seen[0]
    assert kind == "chat"
    assert kwargs["temperature"] == 0
    # enough budget for pre-answer reasoning tokens (the old cap was 256)
    assert kwargs["max_tokens"] == provider._TINKER_MAX_TOKENS > 256
    assert kwargs["messages"] == [
        {"role": "system", "content": "be terse"},
        {"role": "user", "content": "2+2?"},
    ]


def test_tinker_generate_falls_back_to_completions_for_base_models(monkeypatch):
    class BadRequestError(Exception):
        pass

    seen: list[tuple[str, dict]] = []
    err = BadRequestError("Error code: 400 - {'detail': \"Base model 'Qwen/Qwen3.5-9B-Base' is not a chat model.\"}")
    monkeypatch.setattr("openai.OpenAI", lambda **kw: _TinkerClient(
        seen, chat_error=err, completion=_completion_reply(" Paris")))
    monkeypatch.setattr("openai.BadRequestError", BadRequestError)

    assert provider._tinker_generate(
        api_key="k", provider="tinker", model="Qwen/Qwen3.5-9B-Base",
        system="", messages=[{"role": "user", "content": "The capital of France is"}],
    ) == " Paris"
    assert [kind for kind, _ in seen] == ["chat", "completions"]
    assert seen[1][1]["prompt"] == "User: The capital of France is\nAssistant:"


def test_tinker_generate_propagates_unrelated_bad_requests(monkeypatch):
    class BadRequestError(Exception):
        pass

    seen: list[tuple[str, dict]] = []
    err = BadRequestError("Error code: 400 - {'detail': 'Sampling is not supported for deepseek-ai/x.'}")
    monkeypatch.setattr("openai.OpenAI", lambda **kw: _TinkerClient(seen, chat_error=err))
    monkeypatch.setattr("openai.BadRequestError", BadRequestError)

    with pytest.raises(Exception, match="Sampling is not supported"):
        provider._tinker_generate(
            api_key="k", provider="tinker", model="deepseek-ai/x",
            system="", messages=[{"role": "user", "content": "hi"}])
    assert [kind for kind, _ in seen] == ["chat"]  # no pointless retry as a completion


def test_tinker_generate_reports_reasoning_starvation(monkeypatch):
    seen: list[tuple[str, dict]] = []
    monkeypatch.setattr("openai.OpenAI", lambda **kw: _TinkerClient(
        seen, chat=_chat_reply(None, finish_reason="length")))

    with pytest.raises(RuntimeError, match="reasoning"):
        provider._tinker_generate(
            api_key="k", provider="tinker", model="deepseek-ai/DeepSeek-V4.1-Flash:peft:262144",
            system="", messages=[{"role": "user", "content": "hi"}])


def test_to_anthropic_shapes_tool_use_and_result():
    out = provider._to_anthropic(_history())
    assert out[0] == {"role": "user", "content": "hi"}
    blocks = out[1]["content"]
    assert blocks[0] == {"type": "text", "text": "let me look"}
    assert blocks[1] == {"type": "tool_use", "id": "c1", "name": "lookup", "input": {"city": "Paris"}}
    # tool result is a *user*-role tool_result block (Anthropic's shape)
    assert out[2]["role"] == "user"
    assert out[2]["content"][0] == {"type": "tool_result", "tool_use_id": "c1", "content": "2.1M"}


def test_to_anthropic_coalesces_consecutive_tool_results():
    history = [
        {"role": "assistant", "content": "",
         "tool_calls": [ToolCall(id="a", name="t", arguments={}), ToolCall(id="b", name="t", arguments={})]},
        {"role": "tool", "tool_call_id": "a", "name": "t", "content": "r1"},
        {"role": "tool", "tool_call_id": "b", "name": "t", "content": "r2"},
    ]
    out = provider._to_anthropic(history)
    # both results land in one user turn (Anthropic rejects split tool_result turns)
    assert len(out) == 2
    assert [b["tool_use_id"] for b in out[1]["content"]] == ["a", "b"]
