# Security, storage, and retention

The harness is for local development and controlled package execution. It is
not a multi-user service, a Python sandbox, or a substitute for host
authorization. A `.jdsl` package is untrusted input until the operator decides
otherwise, even if it loads successfully.

## Boundaries at a glance

| Component | Implemented control | What it does not establish |
| --- | --- | --- |
| Loopback ingest | Loopback-only bind, Host/Origin checks, capture-token writes, body-size limits and per-capture rate limits | Capture-list/summary GETs are unauthenticated **local** reads; no multi-user authorization |
| Trace storage | Hash-chained append-only events, SQLite index, content-addressed blobs and explicit purge | Tamper evidence is not trusted origin; no automatic retention, quota, or multi-user isolation |
| Durable redaction | Opt-in `HarnessStore.with_redaction(...)` before store-owned event, metadata and blob writes | Ordinary CLI/server stores are raw; retroactive cleaning, third-party log scrubbing and derivative deletion are not automatic |
| Package archive | Path/traversal/symlink/duplicate checks, entry/size/compression/depth limits, complete manifest and digest validation | No publisher signature, identity, correctness proof or safe host tool |
| Package execution | Restricted Behavior IR, explicit logical bindings and runtime budgets | Host Python and model adapters remain trusted, unsandboxed code |
| Classified effects | `EffectPolicy` grants, preconditions, approvals, denials, dry-run and an effect ledger | Declared `read_only` tools bypass this gate; their classification and Python implementation still need review |
| Evidence | Capture fidelity, exact lineage and independent execution checkers | No inference of private model reasoning, universal correctness or production safety |

The trusted actors are the operator, the local bindings file and the host/tool
implementations. Packages, captured text and tool results may contain malicious
or prompt-injection content. Schema validation can reject a malformed model
answer, not a well-typed wrong answer. A compromised binding can exercise its
own Python authority.

## Classified effect policy

The operator writes a JSON policy. Granting an effect is separate from the
package's decision to request it and separate from a compiled/learned guard.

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

- `default: deny` refuses **unlisted classified-effectful** capabilities.
  `default: audit` permits and records them; use it only as a monitor.
- A grant may carry preconditions, all of which must hold, using safe guard
  expressions (`eq`, `ne`, `lt`, `lte`, `gt`, `gte`, `in`, `exists`, `not`,
  `and`, and `or`). Missing/null/wrong-typed required values fail closed.
- A malformed policy, unknown schema/operator, duplicate tool, or approval for
  an ungranted tool raises `PolicyError` on load.
- `require_approval` requires an explicit approver. `--approve` is a blanket
  approval for designated effects in that invocation, not an interactive
  confirmation for each call.

### Important classification qualification

`guard_tools` trusts a capability's declared `ToolEffects.read_only` value. Such
calls run without consulting the effect policy, even with the empty policy.
Unknown capabilities and calls with no effects mapping are conservatively
classified as effectful. Read-only changes no external state in the intended
contract, but can still perform I/O, spend inference or return sensitive data.

Therefore “effects denied by default” applies to calls **classified as
effectful**. Review `package inspect`, the actual tool implementations, and
capability effects metadata. `package inspect` never binds a tool or executes
the package.

### Fresh state versus CLI inputs

Programmatic `guard_tools(..., world=...)` or
`guard_tools(..., state_provider=...)` can provide a state snapshot from the
host before dispatch. A precondition sees what that provider supplies; it
cannot magically query your external system.

The current `jdsl package run` CLI supplies its parsed `--input` dictionary as
precondition state. It does **not** fetch a fresh customer/order snapshot before
each tool. The example above therefore needs appropriate `order.status` input.
For live authorization decisions, embed the package and provide a fresh,
trusted `state_provider`.

## Inspect, dry-run, execute

```bash
jdsl package inspect retail.jdsl --policy policy.json
jdsl package verify retail.jdsl
jdsl package run retail.jdsl -t tools.py --dry-run -i email=ada@example.com
jdsl package run retail.jdsl -t tools.py --policy policy.json --dry-run -i ...
jdsl package run retail.jdsl -t tools.py --policy policy.json -i ...
```

`package inspect --policy` is the non-executing static view: it lists declared
writes and what the policy might grant. It is not a state-dependent runtime
verdict.

`package run` passes the package's effect metadata to `guard_tools`. With no
policy, classified effectful dispatch is denied and exits non-zero.
`--allow-effects` removes the gate for all effectful calls and is solely an
explicit development escape hatch. Dry-run records a permitted effect but does
not dispatch it.

!!! danger "Dry-run is not a sandbox"
    `--tools` imports a local Python module first. Dry-run still runs declared
    read-only tools and residual model calls; imports can do arbitrary things
    before the gate exists. Use only trusted modules, with an explicit provider
    and spending decision. It cannot restore data or credentials accessed by
    untrusted Python.

At a lower level, native authored JDSL tool contracts can mark no-op side
effects, timed-out effects as uncertain, and per-run model/tool/output budgets.
A timed-out worker may have committed an effect; do not equate a stopped caller
with a rolled-back external operation.

## Capture server

`jdsl harness serve` binds `127.0.0.1:8848` by default. Non-loopback host values
are rejected. Host hooks write through:

```text
POST /hook/claude?cap=<capture-id>
POST /hook/gemini?cap=<capture-id>
POST /hook/opencode?cap=<capture-id>
POST /ingest
X-JDSL-Capture-Token: <capture-token>
```

The supplied token is compared to the stored hash. Validate your host agent's
plugin before assuming full tool-result or model context is available.

Malformed bodies, credentials, Host/Origin, size and rate limits have explicit
400/401/403/413/429 responses; unexpected adapter failures may return HTTP 200
with `{"ok": false}` to preserve the host loop. Capture is best-effort and
capture shims fail open for observation. This policy does not extend to effect
authorization, which fails closed for a classified denied effect.

## Store and retention

The default location is `~/.local/share/jdsl-harness`, overridable with
`JDSL_HARNESS_HOME`.

```text
harness.db                 # metadata and rebuildable event/episodes index
captures/<capture>.jsonl  # canonical, hash-chained event spool
blobs/sha256/<digest>      # content-addressed data
redaction.key              # only when keyed redaction is created
```

### Durable redaction

```python
from jdsl_harness.store import HarnessStore

store = HarnessStore.with_redaction(
    "/tmp/private-harness",
    json_paths=("customer.email", "customer_id", "order_id"),
    key_names=("authorization", "api_key"),
)
```

Store-owned JSONL, SQLite metadata/notes and blobs are redacted before hashing
or writing. A per-store HMAC key produces stable pseudonyms for exact lineage
within that store and non-correlating values between stores. The key needs
normal secret handling; one-way pseudonyms are not restoration of raw inputs.

The normal CLI and ingest server use a plain `HarnessStore`, with durable
redaction off. Their current command flags do not enable this programmatic
option. Display paths may redact terminal output or model-facing blackboard
values separately; that is not the same as raw capture persistence. Package
builders accept redactors too, but verify exported examples, instructions and
provenance rather than assuming a safeguard.

### Purge

```bash
jdsl capture purge cap_abc --reason 'data-subject request'
jdsl capture purge --older-than-days 30 --reason retention
jdsl capture purge --all --yes --reason retention
```

Purge deletes the capture's spool and index, blobs unused by surviving captures,
and compacts SQLite with checkpoint/VACUUM. A content-free tombstone retains its
id, time, reason and event/blob/byte counts. Deleting rows alone is not enough:
tests also scan for the removal of content bytes.

The age filter executes immediately and uses each capture's `created_at`; it
does not wait for a confirmation prompt. Use explicit ids for confirmation or
`--yes` for deliberate automation. Capture-granularity deletion preserves the
hash chain; individual-event rewriting is not offered.

There is no scheduled job, storage quota or automatic purge of independently
exported `.jdsl` packages, copied data, provider-side logs, or the redaction
key. `orphaned_blobs()` can identify crash leftovers, but there is no public
repair command. Operators must connect retention commands to their own scheduler
and data-use policy.

## Current non-goals

- signed packages, publisher identity or externally anchored provenance;
- arbitrary Python/tool/model-process isolation;
- multi-user server authorization and strong tenant boundaries;
- automatic encryption or complete secret removal across every capture path;
- safety from a compromised operator, binding, host or filesystem;
- automatic prompt-injection defense or correctness from successful replay;
- secure execution of arbitrary generated Python.

The A5 generated-code comparison arm is an experimental benchmark component,
not a production sandbox. Its OS network namespace may be unavailable, in which
case generic source stays unexecuted. No environment/filesystem/credential/containment
claim is made beyond the declared boundary; see [Evaluation](evaluation.md#a5-isolation-boundary).
