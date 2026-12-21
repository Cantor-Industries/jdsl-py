# Quickstart

## Install

This page gets you from a fresh install to a running skill or harness capture.

### pip (recommended)

```bash
pip install jdsl
```

Requires Python ≥ 3.11. After install:

```bash
jdsl run examples/greeter.py
```

For the TUI workbench:

```bash
pip install "jdsl[tui]"
jdsl tui
```

### Quick install (curl)

The curl installer bundles the harness dependency alongside the CLI:

```bash
curl -fsSL https://cantor-industries.github.io/jdsl-py/install.sh | bash
```

To replace an older curl installation, either run `jdsl uninstall` first or use
the installer directly when the old CLI does not have that command:

```bash
curl -fsSL https://cantor-industries.github.io/jdsl-py/install.sh | bash -s -- --uninstall
curl -fsSL https://cantor-industries.github.io/jdsl-py/install.sh | bash -s -- --version 0.6.3
```

Uninstall removes the CLI and its PATH entry but preserves harness captures and
provider credentials.

### Development setup (uv)

```bash
uv sync
uv run jdsl --help
uv run pytest
```

The test suite is offline. Provider calls are faked in tests.

For a complete harness capture, start the local ingest server and then follow
[Harness Usage](harness_usage.md). Host plugins are installed separately because
Claude Code, Gemini CLI, and OpenCode each have their own plugin directory.

For an interactive skill-authoring workbench:

```bash
jdsl tui
```

See [Skill Authoring TUI](tui.md). Capture and compilation remain CLI/API
workflows; the workbench does not start ingest or manage captures.

## Run a Deterministic Skill

`examples/greeter.py` has no model leaves, so it needs no API key.

```bash
uv run jdsl show examples/greeter.py
uv run jdsl run examples/greeter.py
```

`show` renders the tree without executing it. `run` imports every module-level
`root(...)` skill in the file and executes it.

## Seed Inputs

Inputs become blackboard keys for that run.

```bash
uv run jdsl run examples/gate.py -i role=admin
uv run jdsl run examples/gate.py -i role=guest
uv run jdsl run examples/gate.py -i role=banned
```

Inside a tree, `ref("role")` resolves from the same blackboard. Missing refs
raise with a message telling you to seed the key or produce it earlier.

## Run an LLM-Backed Skill

Set a key for the provider implied by your model id:

```bash
echo 'DEEPSEEK_API_KEY=sk-...' >> .env
uv run jdsl run examples/triage.py
```

The skill uses `predict("message -> category")`. The model writes `category`,
then normal tree guards decide which action runs.

## Write the Smallest Skill

```python
from jdsl import act, root, seq, store, tool

@tool
def greet(name: str) -> str:
    return f"hello {name}"

skill = root("Greeter").do(seq(store(act(greet, "Ada"), "message")))

ctx = skill.run()
print(ctx.blackboard["message"])
```

Use [Concepts](concepts.md) next if the blackboard and status rules are new.
Use [API Reference](api.md) when you need exact combinator behavior.
