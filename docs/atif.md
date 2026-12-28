# Agent Trajectory Interchange Format

JDSL uses the [ATIF v2.0 specification](https://atif.harborframework.com/spec/v2.0)
and the [official Python SDK](https://atif.harborframework.com/guides/sdks-and-tooling).
Use Python 3.12 or newer for the complete integration. A normal JDSL install
includes the SDK on those versions. Python 3.11 can write fresh event streams
without the SDK. Reading, resuming and consolidating require the SDK.

## Read an agent trace

Use a fresh local capture ID. If you omit `--capture` on ATIF input, JDSL
generates and prints one. The import does not execute tools or call a model.

```bash
jdsl capture import session.atif.jsonl --capture example
jdsl capture inspect example
jdsl capture export example -o review.atif.jsonl
```

The importer also accepts `.atif-e.jsonl` events, headerless v2 event streams
and legacy ATIF v1.x `trajectory.json` files. Use `--format atif` for
unconventional filenames or `--format jsonl` for JDSL's existing episode
format. File outputs are exclusive. Choose a fresh path for each export.

For a native Codex or Claude Code session export, name the source explicitly.
These SDK adapters read the given file only. There is no agent-history
discovery, account lookup or connection to an agent service.

```bash
jdsl capture import rollout.jsonl --format codex --capture codex-demo
jdsl capture import conversation.jsonl --format claude-code --capture claude-demo
```

Use `read_atif(path, source_format="codex")` or
`import_atif(store, path, source_format="claude-code")` in Python.

For conversion without storing a capture, run

```bash
jdsl capture consolidate session.atif-e.jsonl -o session.atif.jsonl
```

The SDK validates the input, merges response slices and action updates, and
resolves lineage. This also upgrades legacy JSON. The output is validated
before it becomes visible. A malformed input leaves the source unchanged.

## Record new events

For a trusted JDSL skill file, use the normal run command with an event path.
This executes the Python file and its skills. The CLI applies its default
secret redactor to the trace without changing the inputs seen by the skills.
Each root skill has a separate trajectory within the run's session.

```bash
jdsl run skills.py --atif-events run.atif-e.jsonl
jdsl capture consolidate run.atif-e.jsonl -o run.atif.jsonl
```

Start the usual local ingestion server with an additional output path.
Existing host hooks and the capture token protocol work as before.

```bash
jdsl harness serve --atif-events live.atif-e.jsonl
```

The stream contains all captures received by that server process. Each capture
maps to a session and each episode maps to a trajectory. Native tool calls keep
their name and arguments. A completion refers to its start by action ID.
The writer flushes a JSON line after each event. Only one writer should own
the file. Stop it before resuming or consolidating a finished log.

```bash
jdsl harness serve --atif-events live.atif-e.jsonl --resume-atif
```

Resume accepts intact event files created by this writer. It restores pending
correlations from existing rows. It cannot recreate host state lost by an
external agent. A torn final line is never truncated. If the mirror fails,
the native spool remains available for a fresh export.

```bash
jdsl capture export example -o recovered.atif-e.jsonl
jdsl capture export example -o recovered.atif.jsonl
```

The first command projects the stored native events. The second writes
consolidated trajectories. Use `--format events` or `--format trajectories`
to override suffix selection. An event export is a new projection and can
have different IDs and timing from an imported stream.

## Python

```python
from pathlib import Path

from jdsl_harness.atif import export_atif, import_atif, read_atif
from jdsl_harness.store import HarnessStore

path = Path("session.atif.jsonl")
document = read_atif(path)
for trajectory in document.trajectories:
    print(trajectory.trajectory_id, trajectory.trajectory.status, len(trajectory.steps))

store = HarnessStore(Path("traces"))
capture_id = import_atif(store, path)
episodes = store.capture_episodes(capture_id)
export_atif(store, capture_id, Path("checked.atif.jsonl"))
```

If you plan to compile a procedure, assess the imported episodes independently.
Use the existing `CaptureCoordinator(store).mark_outcome(...)` API to record a
verdict after checking the task outcome. A completed ATIF session supplies no
grade. The existing compiler can still reject a graded trace, for example
when a constant-only call provides no bindings to replay. Local scores and
annotations are exported alongside the original trajectory as extensions.
Importing those extensions preserves the observations without granting them
authority to grade a new capture.

For a live mirror, wrap calls to `store.ingest` or any sink returned by
`store.sink` in `with store.stream_atif("run.atif-e.jsonl"):`. A direct
`AtifEventWriter` from `jdsl_harness.atif` is also a trace sink for
`skill.run(trace_sink=writer, ...)`. Direct sinks write what they receive.

## Evidence and privacy

- Each imported trajectory receives a local episode ID. Foreign IDs remain
  metadata. Shared prefixes of delta branches are available to the compiler.
  An intact, unredacted import retains the SDK's consolidated records for
  re-export, including sessions, multimodal content, branches and extensions.
- Only recorded tool calls contribute executions. Rejected approvals are
  proposals, failed calls remain failures and missing results remain open.
  Trajectory completion alone supplies no task success verdict. Imports
  confer no tool authority.
- Token counts and cost come from observed metrics. Unknown costs stay
  unknown. JDSL-specific observations use the `org.jdsl.trace` namespace.
- Treat files as sensitive. Redaction is opt-in. For sensitive captures,
  use `HarnessStore.with_redaction(...)` before ingest. Its mirror sees
  the redacted events. A redacted import omits the extra original records
  to prevent duplicate unredacted payloads, so its re-export is a projection.
  Direct consolidation preserves input content and does not redact it.
- Exported files are independent of the native store's retention policy.
  Handle external media and blob references separately. JDSL does not
  retrieve linked assets or run recorded code.
