# Providers, Models, and Keys

## Provider Inference

You never name a provider in a skill, only a model id. The provider is derived
from the id:

| Model id prefix | Provider | Backend |
| --------------- | -------- | ------- |
| `claude-*` | `anthropic` | Anthropic SDK |
| `deepseek-*` (bare, e.g. `deepseek-chat`) | `deepseek` | OpenAI SDK with `https://api.deepseek.com` |
| `deepseek-ai/*` | `tinker` | OpenAI SDK chat completions |
| `gpt-*`, `o1/o3/o4-*` | `openai` | OpenAI SDK |
| `gemini-*` | `google` | provider slot exists; backend is not wired yet |
| `thinkingmachines/*`, `inkling*` | `tinker` | OpenAI SDK chat completions |
| `qwen/*`, `moonshotai/*`, `nvidia/*`, `zai-org/*`, `openai/*` | `tinker` | OpenAI SDK chat completions |
| any id containing `:peft:` or ending `:free` | `tinker` | OpenAI SDK chat completions |

```python
root("S").model("deepseek-chat")   # DeepSeek's own API
root("S").model("claude-opus-4-8") # Anthropic
root("S").model("deepseek-ai/DeepSeek-V4.1-Flash:peft:262144")  # Tinker
```

DeepSeek has two homes: the `deepseek-ai/<org-id>` form with `:peft:` is
Tinker's copy, while bare `deepseek-chat`-style ids go to DeepSeek's own API.
Tinker models use the OpenAI SDK's `chat.completions` endpoint (tool calling,
streaming, and `reasoning_content` all work); Base models such as
`Qwen/Qwen3.5-9B-Base` transparently fall back to `completions`. See
`docs/draft/tinker_usage.md` for the full, verified Tinker guide. OpenAI-compatible
chat calls use `temperature=0` for stable structured output.

## Keys

Keys are resolved per provider, in order:

1. Stored config at `~/.local/share/recon/auth.json`
   (`{"<provider>": {"api_keys": [...]}}`).
2. The provider's environment variable: `ANTHROPIC_API_KEY`,
   `DEEPSEEK_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, or `TINKER_API_KEY`.

A `.env` in the working directory is loaded automatically via `python-dotenv`,
so adding `DEEPSEEK_API_KEY=...` to `.env` is enough. `.env` is gitignored; do
not commit keys.

Store keys explicitly with the CLI:

```bash
jdsl config add -p deepseek sk-...
jdsl config list
```

`config list` masks key values.

For Tinker, set `TINKER_API_KEY` and use a Tinker model id such as
`thinkingmachines/Inkling` or `deepseek-ai/DeepSeek-V4.1-Flash:peft:262144`:

```python
root("classify").model("deepseek-ai/DeepSeek-V4.1-Flash:peft:262144")
```

Tinker supports both `predict` and `react` leaves. Chat models get the
`chat.completions` endpoint (with tool calling and native reasoning); Base models
fall back to text completion. Because reasoning tokens are billed from the same
`max_tokens` budget, jdsl gives Tinker calls a 4096-token ceiling and raises
rather than recording an empty prediction if a model exhausts it while still
thinking. Instruct the model in the `predict` signature as usual; if your id
lacks the `:peft:` suffix it will be rejected with `400 Sampling is not
supported`, so copy ids verbatim from `docs/draft/tinker_usage.md`.

## Routing and Rotation

Each provider gets a `RoundRobinRouter` over its key list. On auth, permission,
or rate-limit errors, the router rotates to the next key and retries up to five
attempts.

Persistent per-key status tracking is not implemented yet.

## Model Injection in Tests

Skills accept an explicit model object:

```python
ctx = skill.run(model=fake_model("billing"), message="double charged")
```

The object only needs the `LanguageModel` shape used by the leaf: `generate` for
`predict`, and `converse` for `react`. The repository tests use this path to stay
offline.

## Adding a Provider

1. Add it to `SUPPORTED_PROVIDERS`, `ENV_KEYS`, and, if OpenAI-compatible,
   `BASE_URLS` in `jdsl/config.py`.
2. Teach `provider_for_model` the model-id prefix.
3. If it is not OpenAI-compatible, add a backend function in `jdsl/provider.py`
   and dispatch to it in `LanguageModel.generate` or `LanguageModel.converse`.
