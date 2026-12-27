"""Training-only development builders."""

from pathlib import Path
from time import perf_counter

from jdsl_harness.eval.comparison import freeze_execution

from .public import capture, digest, encode


def build(cases, directory):
    records = []
    episodes = []
    for case in cases:
        captured, record = capture(case)
        records.append(record)
        episodes.extend(captured)
    if len(episodes) != 10:
        raise ValueError("ten episodes required")
    directory = Path(directory)
    (directory / "training.json").write_text(encode(records))
    slots = {}
    for arm in ("A2", "A4", "A5", "A8"):
        start = perf_counter()
        slot = slots[arm] = dict(evidence=digest(records), received=[digest(r) for r in records])
        try:
            if arm == "A8":
                result = freeze_execution(
                    episodes,
                    key=cases[0].family + "_a8",
                    directory=directory,
                    infer_residuals=False,
                    infer_guards=True,
                    infer_admissibility=False,
                )
                data = result.bytes
            else:
                data = fixture(arm, records, directory)
            (directory / arm).write_bytes(data)
            slot["hash"] = digest(data.hex())
        except Exception as exc:
            slot["error"] = f"{type(exc).__name__}: {exc}"
            if arm == "A8":
                reproduce(episodes, directory)
        slot["seconds"] = perf_counter() - start
    return slots


def fixture(arm, records, directory):
    import inspect

    from jdsl import act, ref, root, seq, store, tool
    from jdsl.package import ToolContract, export_jdsl, package_from_root

    tools = sorted({r["name"] for rec in records for r in rec["trace"]})
    first = records[0]["trace"][0]["name"]
    if arm == "A2":
        return (
            f"Begin with {first}. Use observed identifiers. "
            "Resolve uncertain writes by status before retrying. Preserve exceptions. "
            "Observed operations: " + ", ".join(tools)
        ).encode()
    if arm == "A5":
        from .drivers import scripted

        return (f"FIRST = {first!r}\n" + inspect.getsource(scripted)).encode()

    nodes = []
    used = set()

    def add(name, key="", value=None):
        def operation(key, value=None):
            raise RuntimeError("bind before execution")

        instrument = tool(name=name, description=name)(operation)
        used.add(name)
        dest = f"out{len(nodes)}"
        nodes.append(store(act(instrument, key=key, id=dest, **({} if value is None else {"value": value})), dest))
        return dest

    # Local straight-line fixture: use the modal observed path, binding
    # exact scalar dependencies to prior tool results.
    from collections import Counter

    def shape(rec):
        return tuple(r["name"] for r in rec["trace"])

    mode = Counter(map(shape, records)).most_common(1)[0][0]
    examples = [rec["trace"] for rec in records if shape(rec) == mode]

    def bind(vals):
        if isinstance(vals[0], (dict, list)):
            return encode(vals[0])
        if len(set(vals)) > 1:
            for i in reversed(range(len(nodes))):
                sources = [e[i]["result"] for e in examples]
                if sources == vals:
                    return ref(f"out{i}")
                if isinstance(sources[0], list):
                    for j in range(len(sources[0])):
                        if [s[j] for s in sources] == vals:
                            return ref(f"out{i}[{j}]")
        return vals[0]

    import json

    examples = json.loads(encode(examples))
    for i, name in enumerate(mode):
        add(name, bind([e[i]["key"] for e in examples]), bind([e[i]["value"] for e in examples]))
    tree = root("public-local").do(seq(*nodes))
    tree.contracts = {name: ToolContract(name) for name in used}
    tree.required_capabilities = sorted(used)
    return export_jdsl(package_from_root(tree, tool_contracts=tree.contracts), directory / "local.jdsl").read_bytes()


def reproduce(episodes, directory):
    from tempfile import TemporaryDirectory

    def fails(items):
        with TemporaryDirectory() as tmp:
            try:
                freeze_execution(items, key="minimal", directory=tmp, infer_guards=True)
            except Exception as exc:
                return str(exc)
        return None

    subset = list(range(len(episodes)))
    for i in reversed(subset.copy()):
        remaining = [j for j in subset if j != i]
        if remaining and fails([episodes[j] for j in remaining]):
            subset = remaining
    (directory / "reproducer.json").write_text(encode(dict(indices=subset, error=fails([episodes[i] for i in subset]))))
