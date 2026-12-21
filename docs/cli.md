# CLI

The `jdsl` command runs authored skills, manages the capture/compile loop, and
executes packages. It is not a remote control plane or a model service.

```text
jdsl run / show / config
jdsl capture start / list / inspect / import / purge
jdsl harness serve
jdsl compile
jdsl package inspect / verify / run
jdsl tui
```

## Skills and providers

```bash
uv run jdsl show examples/gate.py
uv run jdsl run examples/greeter.py
uv run jdsl run examples/gate.py --input role=admin
```

`show` prints the structure without execution. `run` imports the Python file and
runs every module-level `root(...)` skill; importing it executes its Python.
Repeated `-i/--input key=value` values arrive as strings.

```bash
uv run jdsl config add --provider deepseek sk-...
uv run jdsl config list
```

Provider credentials live at `~/.local/share/recon/auth.json`; `config list`
masks values. See [Providers](providers.md).

## Capture

Set the store when an isolated local experiment is preferable. Both the ingest
server and capture commands must use the same value.

```bash
export JDSL_HARNESS_HOME=/tmp/jdsl-harness
jdsl harness serve --host 127.0.0.1 --port 8848
```

In the host-plugin shell:

```bash
jdsl capture start --host claude-code --adapter hooks --note 'example'
export JDSL_CAPTURE_ID=cap_...
export JDSL_CAPTURE_TOKEN=...
export JDSL_INGEST_URL=http://127.0.0.1:8848
export JDSL_HOOK_TIMEOUT=0.5
```

The default store is `~/.local/share/jdsl-harness`. Capture ids/tokens come from
`capture start`; host adapters and endpoints are documented in
[Host plugins](plugins.md).

Inspect, import, or delete evidence:

```bash
jdsl capture list
jdsl capture inspect "$JDSL_CAPTURE_ID"
jdsl capture import runs.jsonl --capture cap_imported
jdsl capture purge cap_imported --reason 'retention request'
jdsl capture purge --older-than-days 30 --reason retention
```

See [Capture, compile and run](harness_usage.md) for JSONL input format and the
native API, and [Security, storage and retention](security.md) for raw versus
redacted persistence and immediate age-filter purge behavior.

## Compile

```bash
jdsl compile cap_imported --name retail --out retail.jdsl
jdsl compile cap_imported --name retail --out retail.jdsl --infer-residuals
jdsl compile cap_imported --name retail --out retail.jdsl --infer-guards
```

Residual/guard inference is experimental and off by default. Deterministic
control flow, exact refs and verification remain distinct from optional model
leaves and evidence-gated guards.

## Packages

```bash
jdsl package inspect retail.jdsl
jdsl package inspect retail.jdsl --policy policy.json
jdsl package verify retail.jdsl
jdsl package run retail.jdsl --tools tools.py \
  --input email=ada@example.com --input request='cancel my order'
```

Inspection reads contracts/effects and declarations without executing the
package. `--policy` adds its static grant view. `verify` checks manifest,
structure, bounded package loading and file digests—not correctness or publisher
identity.

Execution requires `--tools` pointing at trusted local Python exposing `TOOLS`
and optional `PREDICATES`. Use `--model MODEL_ID` for residual leaves and supply
every declared input. Policies control classified effectful calls:

| Option | Effect behavior |
| --- | --- |
| no policy | Classified effectful dispatch is denied |
| `--policy FILE` | Grants/preconditions/approvals supplied by the operator |
| `--approve` | Approves policy-designated effects for this invocation |
| `--dry-run` | Skips permitted classified effect dispatch, records intentions |
| `--allow-effects` | Removes the policy gate; development-only escape hatch |

Declared read-only tools are outside this effect gate. Dry-run imports Python
and can execute declared reads and model calls. Read the
[security qualifications](security.md#important-classification-qualification)
and [CLI state semantics](security.md#fresh-state-versus-cli-inputs) before
running a real system.

## Workbench and uninstall

```bash
jdsl tui
```

This is the **skill-authoring workbench** for editing, validating and running
restricted Behavior IR packages. It does not start the capture server or manage
captures; use the commands above or the [authoring guide](tui.md).

```bash
jdsl uninstall
jdsl uninstall --yes
```

The CLI removes a curl-installed executable while preserving captures and
provider credentials by default. See `jdsl uninstall --help` for its explicit
options.

Failures in configuration, input parsing, required bindings, package loading,
verification or classified effect denial exit non-zero. Authored runtime tool
exceptions propagate unless handled by your own skill. Host observation hooks,
in contrast, fail open to avoid disrupting agent execution.
