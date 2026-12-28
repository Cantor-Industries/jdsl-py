# Capture, compile, and run

Start with a few successful tool-using episodes. The harness gives you an
inspectable package, not a Python script downloaded from a model.

```bash
uv sync
export JDSL_HARNESS_HOME=/tmp/jdsl-harness
```

The default store is `~/.local/share/jdsl-harness`. The CLI and server must see
the same `JDSL_HARNESS_HOME` value. Use a separate directory for experiments.

## 1. Capture episodes

Choose the highest-fidelity source available. All sources produce the same
`jdsl.trace.v1` events and feed the same compiler.

| Source | Choose when | What it observes |
| --- | --- | --- |
| Native jdsl | You already author a jdsl skill | Tools, values, blackboard writes, model events, outcomes |
| `ToolGateway` / MCP proxy | You can route ordinary or MCP tools through jdsl | Tool identity, arguments, results/errors, optional state |
| Host hook | You use Claude Code, Gemini CLI, or OpenCode | What that host exposes through its hook |
| JSONL import | You already have episode logs | Only the fields present in each log |
| [ATIF interchange](atif.md) | You have ATIF v1 JSON, v2 events or v2 trajectories, or want to stream a live capture | The recorded agent messages, tool calls and observations |

### Native jdsl

Create a capture, attach its sink to each episode, then record an independently
observed outcome:

```python
from jdsl_harness.capture import CaptureCoordinator
from jdsl_harness.store import HarnessStore

store = HarnessStore.with_redaction(
    "/tmp/jdsl-harness",
    json_paths=("customer.email", "customer_id", "order_id"),
)
capture = CaptureCoordinator(store)
session = capture.start_session(host="jdsl", adapter="native")

skill.run(
    trace_sink=store.sink(session.capture_id),
    capture_id=session.capture_id,
    episode_id="ep_0",
    email="ada@example.com",
    request="cancel my order",
)
capture.mark_outcome(session.capture_id, "ep_0", verdict="success")
capture.finish(session.capture_id)
print(session.capture_id)
```

`skill` is your own `root(...).do(...)` value from the
[Quickstart](quickstart.md); bind its tools to the same local store when
capturing effects. Reuse the session id for further episodes, each with a unique
episode id. A claimed outcome should come from the task/checker, not from the
compiled package itself.

Durable redaction is the programmatic `HarnessStore.with_redaction(...)` option
shown here. The CLI/server currently construct plain stores; exporting
`JDSL_HARNESS_HOME` alone does not enable redaction. Display redaction is
separate.

For ordinary callables, wrap each tool with
`ToolGateway(store.sink(capture_id), capture_id=..., episode_id=...).wrap(...)`.
The wrapper records the original call and result without replacing its return
value. For MCP recording, see the [compiler API](reference/compiler.md).

### Host hooks

Run the loopback daemon in one terminal:

```bash
jdsl harness serve
```

In another terminal, create a token-protected capture:

```bash
jdsl capture start --host opencode --adapter plugin
# capture_id=cap_...
# capture_token=...

export JDSL_CAPTURE_ID=cap_...
export JDSL_CAPTURE_TOKEN=...
export JDSL_INGEST_URL=http://127.0.0.1:8848
export JDSL_HOOK_TIMEOUT=0.5
```

Install the corresponding shim from `plugins/`. The token is a capture secret;
do not print it in a shared log. Then run the host tasks you intend to capture.
See [host plugins](plugins.md) and [OpenCode setup](opencode.md).

Hooks are observation-only and fail open: an unavailable daemon must not stop
the agent's tool. Inspect capture fidelity and dropped events before treating a
recording as complete.

### ATIF trajectories

Use `jdsl capture import run.atif.jsonl --capture external-1` with a new capture ID.
Use `jdsl capture export external-1 -o out.atif.jsonl` to write a consolidated file.
See [ATIF interchange](atif.md) for live streaming, consolidation, resuming and privacy.

### Existing JSONL logs

Create the target capture first:

```bash
jdsl capture start --host imported --adapter jsonl
jdsl capture import runs.jsonl --capture cap_...
```

Every non-empty line is one episode. `episode_id`, `steps`, and `outcome` are
expected; blanks and additional fields are ignored by the importer.

```json
{"episode_id":"ep_0","steps":[{"tool":"lookup_customer","arguments":{"email":"ada@example.com"},"result":{"id":"C1"}},{"tool":"list_orders","arguments":{"customer_id":"C1"},"result":[{"id":"O1","status":"pending"}]}],"outcome":{"verdict":"success"}}
```

A step accepts `tool` or `name`, `arguments` or `args`, and `result` or `output`;
an `error` records a failed call. Include explicit outcomes and any extra
evidence your task needs. Import cannot recover state or model reasoning absent
from the log.

## 2. Inspect lineage

```bash
jdsl capture list
jdsl capture inspect cap_...
```

The inspection report includes tool steps, exact value flows, deterministic
candidates, unresolved semantic decisions, retries, and episode success.
Review contested or missing evidence before compiling.

## 3. Compile a package

```bash
jdsl compile cap_... --name retail --out retail.jdsl
```

The default compiler is deterministic and conservative. It recovers supported
control/dataflow structure and reports unresolved choices and guard candidates.
These opt-in options are experimental:

```bash
jdsl compile cap_... --out retail.jdsl --infer-residuals
jdsl compile cap_... --out retail.jdsl --infer-guards
```

Guard emission requires the compiler's evidence/validation gate; supplying an
authoritative policy can narrow permissions but never widens host authority.

Programmatic compilation accepts held-out replay and an optional compiler model:

```python
from jdsl_harness.compiler import compile_behavior

result = compile_behavior(
    store.capture_episodes("cap_..."),
    name="retail",
    held_out_fraction=0.33,
    infer_residuals=True,
)
print(result.report())
package = result.package
```

`held_out_fraction` deterministically splits normalized episodes before mining.
The held-out report is still replay of recorded episodes, not execution in a
fresh environment. No compiler model is used by the CLI options above; a
`CompilerModel` can propose residual wording but cannot bypass structural
verification.

## 4. Bind host tools

A package names logical capabilities; it does not ship their Python
implementations. Supply every required tool by id in a local bindings file:

```python
# tools.py

def lookup_customer(email: str):
    return {"id": "C1", "email": email}


def list_orders(customer_id: str):
    return [{"id": "O1", "status": "pending"}]


def get_order(order_id: str):
    return {"id": order_id, "status": "pending"}


TOOLS = {
    "lookup_customer": lookup_customer,
    "list_orders": list_orders,
    "get_order": get_order,
}
```

Match the ids printed by `package inspect`, not necessarily these illustrative
names. `TOOLS` is required. Optional `PREDICATES` maps named guard functions to
callables only when the package uses them.

## 5. Inspect and execute

```bash
jdsl package inspect retail.jdsl
jdsl package verify retail.jdsl
jdsl package run retail.jdsl --tools tools.py \
  --input email=ada@example.com \
  --input request='cancel my order'
```

Inputs are repeated `key=value` arguments and arrive as strings. If residual
model leaves remain, select a configured model:

```bash
jdsl package run retail.jdsl -t tools.py --model deepseek-chat \
  -i email=ada@example.com -i request='cancel my order'
```

Read [Providers](providers.md) before enabling a live model. Missing bindings
or unresolved inputs fail rather than being silently filled in.

## Effects: deny unless the host grants

For an effectful package, start with inspection and dry-run:

```bash
jdsl package inspect retail.jdsl --policy policy.json
jdsl package run retail.jdsl -t tools.py --dry-run -i ...
jdsl package run retail.jdsl -t tools.py --policy policy.json --dry-run -i ...
jdsl package run retail.jdsl -t tools.py --policy policy.json -i ...
```

Without `--policy`, effects are denied. `--allow-effects` is an explicit,
ungated development escape hatch, not a production recommendation. Tools the
package declares read-only are not host-effect-gated; all others, including
undeclared capabilities passed to `guard_tools`, default to effectful.

```json
{
  "format": "jdsl.effect_policy.v1",
  "default": "deny",
  "tools": [
    {
      "tool": "cancel_order",
      "preconditions": [
        {"eq": [{"ref": "order.status"}, {"const": "pending"}]}
      ]
    }
  ],
  "require_approval": ["cancel_order"]
}
```

Add `--approve` only after reviewing the policy and intended run. With no
approver, required approval is a denial. A denial raises and exits non-zero; it
does not dispatch the tool.

!!! warning "Python bindings are trusted code"
    Loading `tools.py` executes Python with your permissions. Dry-run prevents
    guarded tool dispatch, not module import side effects, read-only tool calls,
    or residual model calls. For real-world preconditions, use programmatic
    `guard_tools(..., state_provider=...)` to supply fresh host state.

See [Security and operations](security.md) for state semantics and policy
operators.

## Store, redaction, and deletion

A store contains:

```text
harness.db
captures/<capture_id>.jsonl
blobs/sha256/<digest>
```

A plain `HarnessStore(root)` records raw values. Use
`HarnessStore.with_redaction(root, json_paths=..., key_names=...)` **before**
capturing if values should be pseudonymized on durable writes. It covers the
store-owned event stream, metadata/notes, and blobs. It does not retroactively
clean existing captures or sanitize every third-party log.

```bash
jdsl capture purge cap_... --reason 'retention request'
jdsl capture purge --older-than-days 30 --reason retention
jdsl capture purge --all --yes
```

Purge is capture-granularity and irreversible. It removes indexed events,
spools, and unreferenced blobs, leaves a content-free tombstone, and compacts
SQLite. No automatic retention timer is installed.

## Small CLI reference

| Commands | Purpose |
| --- | --- |
| `jdsl harness serve` | Run loopback ingest (default `127.0.0.1:8848`) |
| `jdsl capture start / list / inspect / import / purge` | Manage observation evidence |
| `jdsl compile CAPTURE --out FILE` | Compile and export restricted Behavior IR |
| `jdsl package inspect / verify` | Read contracts/effects; check structure and digests |
| `jdsl package run FILE -t tools.py` | Bind trusted tools and execute |
| `jdsl tui` | Open the package authoring workbench, not the capture console |

For source APIs, see [Harness Compiler API](reference/compiler.md). For testing
claims, see [Evaluation and telemetry](evaluation.md).
