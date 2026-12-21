# Behavior packages

A `.jdsl` archive contains a restricted policy, logical tool contracts,
verification evidence and provenance. It does not contain the Python tool
implementations that perform host actions.

## Contents

| File | Role |
| --- | --- |
| `manifest.json` | Identity, format, required capabilities, verification, file hashes and input evidence |
| `behavior.json` | Behavior IR—not arbitrary Python |
| `tools.json` | Logical capability schemas and effect declarations |
| `signatures/*.json` | Typed residual `predict`/`react` inputs and outputs |
| `provenance.json` | Observed support, rationale, lineage and compiler metadata |
| `tests/*.jsonl` | Replay, signature or guard evidence when present |

The loader validates the complete manifest, path/entry/file-set limits,
compression and archive structure, IR and digests. It does not prove task
correctness or publisher identity. Packages are not cryptographically signed.

## From capture to archive

```bash
jdsl capture inspect cap_retail
jdsl compile cap_retail --name retail --out retail.jdsl
jdsl package inspect retail.jdsl
jdsl package verify retail.jdsl
```

Compilation rejects unsupported/divergent structure rather than inventing
procedure. Replay obligations distinguish pass, fail, unknown and
not-applicable; empty denominators are unknown. Inspect
[Compiler Pipeline](compiler.md) before reading a replay score as evidence.

## Bind trusted capabilities

Create a local Python file with callables keyed by the **logical ids** reported
in `package inspect`:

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

`PREDICATES` is optional for packages with named host guard functions. Missing
required tool bindings fail before execution. Package code never imports host
tool implementations itself; the CLI imports the file you explicitly supply.

```bash
jdsl package inspect retail.jdsl --policy policy.json
jdsl package run retail.jdsl --tools tools.py \
  --input email=ada@example.com --input request='cancel my order' \
  --policy policy.json --dry-run
```

These names and inputs are illustrative. Use your package's actual capability
ids and inputs. Declared `read_only` calls bypass effect gating; dry-run skips
only classified effectful dispatch and still imports Python, executes reads and
can call residual models. See [Security, storage and retention](security.md).

## Refs and residual judgment

```json
{"customer_id": {"ref": "customer.id"}}
{"order_id": {"ref": "orders[$selected_index].id"}}
{"region": {"const": "us-east"}}
```

The first value is exact dataflow. The second pairs exact path resolution with
a declared model-selected index. The third is an invariant represented as a
constant. A residual `predict` or `react` signature is used when evidence does
not justify replacing judgment with structure.

A residual is explicit in the IR and can require a configured model at runtime.
It does not turn into hidden Python code. Policy guards in the IR and operator
effect authorization are separate: the former shapes behavior; only the latter
grants protected effects.

## What packages do not promise

- source traces or digests prove universal correctness;
- a read-only declaration makes arbitrary Python safe;
- a package sandbox isolates bindings, environment, filesystem or model calls;
- replay is held-out fresh execution;
- a well-typed model output is correct;
- package provenance authenticates a publisher.

Use trusted bindings, measured execution on fresh cases, and an operator-owned
policy. The full practical workflow is in [Capture, compile and
run](harness_usage.md), and the package runtime source is covered in
[Package Runtime](code/packages.md).
