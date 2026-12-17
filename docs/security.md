# Harness Security Model

This document describes the current trust boundaries of the JDSL harness. It is
an inventory of assets, actors, and controls, not a claim that the harness is a
sandbox or a multi-user service.

## Scope

The harness is designed for local development and controlled package execution.
The default ingest server binds to loopback. The host tools file, predicate file,
and model adapter are trusted local code supplied by the operator. A `.jdsl`
package is not trusted merely because it loads successfully; package validation
checks structure and digests, while host bindings still determine what external
side effects are possible.

## Assets and Boundaries

| Asset or boundary | Current exposure | Current control | Remaining risk |
| --- | --- | --- | --- |
| Ingest daemon | Local HTTP server receives canonical events and host hook payloads. | Loopback-only binding, per-capture tokens, allowed-origin checks, request-size limits, and per-capture rate limits. Malformed adapter requests fail open to the host with an error response; authentication failures are rejected. | Capture listing and summaries are still local unauthenticated reads, and there is no multi-user authorization model. |
| Captured events | Tool arguments, results, messages, state references, and blobs may contain secrets, PII, or attacker-controlled text. | `Redactor` supports secret patterns, email/card-like patterns, key names, and configured JSON paths. `HarnessStore.with_redaction(...)` applies it before the JSONL spool, SQLite metadata/notes, and blobs are written, so stored hashes cover the redacted body. Keyed pseudonyms (an HMAC over the value with a per-store key) keep equal identifiers equal for lineage while making two stores non-correlatable. Retention is explicit: `purge_capture`, `purge_expired` and `purge_captures` delete a capture's spool, index rows and unreferenced blobs, leaving a content-free tombstone in `purge_log`; `capture purge` exposes this. | Redaction is **opt-in**: a plain `HarnessStore(root)` stores raw values. Purging is per capture (a hash-chained spool cannot lose single events); no automatic schedule runs, and the TUI/CLI display path is the only non-durable surface covered by default. |
| SQLite and JSONL store | Capture metadata and append-only event spools are written under `JDSL_HARNESS_HOME`. | Local filesystem permissions, hash-chained trace events, and capture-granularity purge with a content-free tombstone (`purge_log`). Shared blobs are removed only when nothing still references them; `orphaned_blobs()` finds crash leftovers. A retention window counts from `created_at` and an unparseable timestamp is treated as expired. | No automatic schedule, quota, repair command, or multi-user isolation. |
| Compiler input | Normalization and candidate extraction consume captured events. | The baseline compiler is heuristic and deterministic; compiled structure is built from a closed Behavior IR vocabulary. | Captured content is still untrusted data. Model-backed compiler roles need evidence delimiting and deterministic proposal verification before use. |
| `.jdsl` package | Archives may be received from another person or process. | Manifest digests, format checks, IR validation, safe guard-expression language, and no host-code imports. | No signing, archive resource limits, explicit schema limits, or package policy requiring trusted signatures. |
| Host bindings | `TOOLS`, `PREDICATES`, and model adapters are imported local Python code. | Package names logical capabilities; binding fails when required capabilities are missing. | These files are trusted code and are not sandboxed by the package runtime. |
| Package runtime | Bound tools and residual model leaves can perform effects requested by the policy. | Capability binding, tool contracts, structural validation, explicit effect metadata, per-run budgets, and host-boundary enforcement: `guard_tools` consults an operator `EffectPolicy` before dispatch, raises on denial, supports dry run, and requires approval when the policy says so (no approver means no). `package run` denies effects unless `--policy` grants them or `--allow-effects` is explicit. | Process isolation is not complete, and no production policy file ships -- an operator must write one. A package can still do whatever the tools it is bound to can do. |

## Actors

- **Operator:** controls the local checkout, credentials, host bindings, and
  package execution environment.
- **Host plugin or hook:** forwards observations from Claude Code, Gemini CLI, or
  OpenCode. Host-side shims fail open so telemetry failure does not block the
  host operation.
- **Local process or browser:** may reach a loopback HTTP service unless the
  operator adds external isolation. Event writes require the per-capture token.
- **Captured task or tool result:** may contain prompt-injection text. It is
  evidence for compilation, not trusted compiler instructions. A schema-valid
  wrong reply is *not* caught by the schema; the independent checker and the host
  authority gate are what stop a protected effect (see P46/P47).
- **Package author or distributor:** may provide a malformed or unsafe policy;
  digest verification authenticates file consistency, not correctness or origin.
- **Host tool author:** supplies the trusted callable implementations that are
  bound to logical capabilities at runtime.

## Current Non-Goals

The current harness does not claim to provide:

- a network-exposed or multi-user secure ingest service;
- a sandbox for Python tool bindings or model adapters;
- automatic secret removal from every capture path;
- cryptographic package signing or publisher identity;
- universal correctness proof from replay;
- protection against a compromised operator account or filesystem;
- immunity to prompt injection: the schema rejects malformed replies, but a
  schema-valid wrong reply is only caught by the independent checker and the
  host authority gate, and not at all when the host would permit the wrong
  choice too;
- an authoritative policy supplier: learned guards are not authority, and a
  package's claims are not either. A host authority now exists
  (`jdsl_harness.policy.EffectPolicy` + `guard_tools`), but it is only as good as
  the operator's file: no default policy ships, and a tool is bound to whatever
  code the operator supplied;
- enforcement against a hostile *host*: the policy gate assumes the operator's
  tools and policy file are trustworthy local code. A compromised tool binding can
  do what its Python can do, and the gate does not sandbox it;
- a scheduled retention job: purge exists and is tested, but nothing runs it on a
  timer. An operator (or a cron entry) must call it;
- a proof of safety from the adversarial run: 1,000 offline simulated cases with
  zero observed forbidden effects give a one-sided 95% bound of ~2.2% over the 133
  rows that actually presented an effect, not a zero rate. The rows are correlated
  (shared artifacts, worlds and seeds) and a scripted leaf is not a live model.

## Security Work Queue

The next security changes should be delivered as independently tested slices:

1. ~~Apply shared redaction before durable persistence~~ (P42/P43, done as an
   opt-in store option: `HarnessStore.with_redaction`). A later slice flips the
   default and records the policy in package provenance.
2. ~~Harden package loading and resource limits, with distinct validation errors~~
   (P44, done).
3. ~~Enforce runtime effect policies, dry-run behavior, and per-run budgets~~
   (P47/P48 in the evaluation tier, done).
4. ~~Supply a production policy and enforce it at the host boundary~~ (done).
   `jdsl_harness.policy` loads an operator `EffectPolicy` as data; malformed or
   missing policy fails closed. `jdsl_harness.enforcement.guard_tools` applies it
   before dispatch with dry-run and approval. `package run` denies effects unless
   granted, and `package inspect --policy` reports the static verdict without
   executing. An operator still has to *write* the policy file.
5. ~~Add a retention/purge policy~~ (done). Purge is capture-granularity with a
   content-free tombstone, and blob removal respects sharing.
6. Add package signatures and provenance that records capture, compiler, redaction,
   and verification identities. Deferred: needs a declared crypto dependency and
   a key-trust model (an optional `[signing]` extra, failing closed when a trusted
   key policy is configured without it).

Real customer capture stays forbidden until the controls here are paired with a
data-use agreement. Retention/purge no longer blocks that; the agreement does,
and its terms are an owner decision, not a code change.

## Effect Policy and Retention

Two operator-controlled controls decide what a production run may do and how long
captured data lives. Both are configuration the operator writes; neither is
inferred from a package.

### Effect policy

A policy is a JSON file naming the capabilities a host grants, and the
preconditions that must hold at call time:

```json
{
  "format": "jdsl.effect_policy.v1",
  "default": "deny",
  "tools": [
    {
      "tool": "cancel_order",
      "preconditions": [{"eq": [{"ref": "order.status"}, {"const": "pending"}]}]
    }
  ],
  "require_approval": ["cancel_order"]
}
```

- `default` is `deny` or `audit`. `deny` is the safe default: an unlisted
  capability is refused. `audit` permits an unlisted capability and records the
  decision; choose it only when the gate is a monitor, not a control.
- `preconditions` are guard expressions over the *host's* state, evaluated against
  a fresh snapshot on every call. A missing field fails the precondition, so an
  absent value denies rather than allows.
- `require_approval` names capabilities that need an explicit approver. With no
  approver configured the answer is no.
- The file is validated on load. A missing file, bad JSON, unknown format,
  invalid expression, excessive nesting, duplicate tool, or an approval gate on
  an ungranted tool all raise `PolicyError`. An unreadable policy never becomes
  "allow everything".

Govern a run:

```console
jdsl package inspect pkg.jdsl --policy policy.json   # static verdict, nothing runs
jdsl package run pkg.jdsl -t tools.py --policy policy.json
jdsl package run pkg.jdsl -t tools.py --policy policy.json --dry-run
```

Without `--policy`, `package run` denies every effect and says so; `--allow-effects`
is the explicit development escape hatch. A denial exits non-zero and prints the
blocked record.

### Retention and purge

```console
jdsl capture purge cap_abc123 --reason "data-subject request"
jdsl capture purge --older-than-days 30 --reason retention
jdsl capture purge --all --yes
```

Purge deletes a capture's spool, index rows and any blob no surviving capture
still references. It leaves a tombstone (id, time, reason, event and byte counts)
so "was this deleted, and when" is answerable without keeping content. Purging
twice is a no-op. The retention window counts from `created_at`, and a capture
whose timestamp cannot be parsed is treated as expired rather than kept forever.

Deleting rows is not deleting bytes. SQLite keeps freed pages in the database file
and recent content in the write-ahead log, so purge also checkpoints and `VACUUM`s
the database (`compact()`); a batch compacts once at the end. The test suite scans
every file under the store for a canary after a purge, because "the row is gone"
and "the text is gone" are different claims and only the second one matters.

Reasons a purge is per capture rather than per event: the spool is append-only and
each event's hash covers the one before it, so removing a single event would
invalidate every chain after it -- and a capture is the unit a retention window or
a data-use agreement is actually about. Nothing runs purge on a schedule; wire
`capture purge --older-than-days N` into whatever scheduler you already trust.
