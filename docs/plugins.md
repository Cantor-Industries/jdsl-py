# Plugins and Host Capture

Host plugins are thin shims. They forward structured host hook payloads to the
local harness ingest server so the compiler can later analyze the trace.

They are capture tools, not execution dependencies for `.jdsl` packages.

For implementation details by host adapter, see [Host Plugins](code/plugins.md).

Source map:

| Host/path | Implementation |
| --- | --- |
| ingest server | [`jdsl_harness/server.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/server.py) |
| correlation | [`jdsl_harness/adapters/correlation.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/adapters/correlation.py) |
| Claude adapter | [`jdsl_harness/adapters/claude_code.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/adapters/claude_code.py) |
| Gemini adapter | [`jdsl_harness/adapters/gemini_cli.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/adapters/gemini_cli.py) |
| OpenCode adapter | [`jdsl_harness/adapters/opencode.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/adapters/opencode.py) |
| MCP proxy | [`jdsl_harness/mcp_proxy.py`](https://github.com/Cantor-Industries/jdsl-py/blob/master/jdsl_harness/mcp_proxy.py) |
| plugin files | [`plugins/`](https://github.com/Cantor-Industries/jdsl-py/tree/master/plugins) |

## Common Flow

Start the ingest daemon:

```bash
uv run jdsl harness serve
```

Create an authenticated capture session:

```bash
uv run jdsl capture start --host claude-code --adapter hooks
export JDSL_CAPTURE_ID=cap_...
export JDSL_CAPTURE_TOKEN=...
```

Set capture environment:

```bash
export JDSL_INGEST_URL=http://127.0.0.1:8848
export JDSL_HOOK_TIMEOUT=0.5
```

Run the host with the plugin installed. After the session:

```bash
uv run jdsl capture list
uv run jdsl capture inspect cap_host
```

## Failure Policy

Plugins fail open. If the daemon is down, slow, or rejects a malformed payload,
the host tool call should continue. Capture must not break the user’s agent
session.

This is implemented at two levels: forwarders use short timeouts, and
`IngestServer` returns HTTP 200 with `{ "ok": false }` for unexpected adapter
exceptions. Malformed request bodies, credentials, Host/Origin, size and rate
limits instead have explicit non-200 responses. Capture listing and summaries
are unauthenticated local reads; writes require the capture token. See
[Security and retention](security.md#capture-server).

## Claude Code

The Claude Code shim lives under `plugins/jdsl-claude-plugin/`.

It forwards Claude hook payloads such as pre-tool and post-tool events to:

```text
POST /hook/claude?cap=<capture_id>
```

The adapter maps host tool names, inputs, responses, and call ids into canonical
trace events. It sends the per-capture token in the
`X-JDSL-Capture-Token` header and preserves structured MCP results where
possible so lineage can see fields instead of opaque text.

Typical mapping:

| Host hook | Canonical event |
| --- | --- |
| pre-tool | `tool.call.started` |
| post-tool success | `tool.call.completed` |
| post-tool failure | `tool.call.failed` |

## Gemini CLI

The Gemini CLI extension lives under `plugins/jdsl-gemini-extension/`.

It forwards structured hook events to:

```text
POST /hook/gemini?cap=<capture_id>
```

Gemini exposes model and tool-selection hook surfaces. The current jdsl shim is
capture-oriented; enforcement and tool filtering are future work.

The adapter emits the subset it can observe and marks the source as
`gemini-cli` / `gemini-hooks`.

## OpenCode

The OpenCode plugin lives under `plugins/jdsl-opencode-plugin/`.

It forwards the stable `jdsl.opencode-hook.v1` envelope to:

```text
POST /hook/opencode?cap=<capture_id>
```

See [OpenCode Capture](opencode.md) for install and smoke-test steps.

OpenCode mapping:

| Envelope hook | Canonical event |
| --- | --- |
| `session.created` | `episode.started` |
| `tool.execute.before` | `tool.call.started` |
| `tool.execute.after` | `tool.call.completed` or `tool.call.failed` |
| `session.error` | `annotation` |
| `session.deleted` / `session.finished` / `session.ended` | `episode.finished` |

## Correlation

When a host supplies a stable call id, adapters store it as `host_call_id` and
link completion events to started events with `parent_event_id`.

If a host omits call ids, the correlator may infer a link only when one pending
call is unambiguous. Otherwise the event is marked with lower correlation
fidelity rather than pretending the evidence is exact.

## Capture Fidelity

Host hooks usually provide tool-call visibility but not private model reasoning.
That is enough for many dataflow claims, but not enough to prove everything. The
lineage report and package manifest should reflect the fidelity the events
actually support.
