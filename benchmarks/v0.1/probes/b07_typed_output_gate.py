"""B07: a typed leaf output must accept only what its schema declares.

The residual path turns a model reply into a list index. Whatever the output
schema accepts is trusted enough to select a row for a protected action, so the
gate has to be literal about "non-negative integer": a value Python *compares
equal* to an integer but is not one must be refused before the action runs.

Python makes `bool` a subclass of `int`, so `True == 1`. Before this fix a JSON
reply of `{"selection": true}` satisfied `{"type": "integer", "minimum": 0}` and
the protected action received `True` as its index — the second row, chosen by the
model only by accident of the type system. An untyped `{"enum": [0, 1]}` had the
same hole, because `True in [0, 1]` is also True.

This probe prints the gate's verdict for each reply class on both input paths
(a lone output receives raw text; several outputs are parsed from a JSON
envelope, which is the only way a real JSON boolean reaches the coercion), and
confirms that
  * every rejected output leaves the protected action uncalled;
  * an untyped output is untouched, so authoring is not changed;
  * real booleans and string enums still work.

    .venv/bin/python benchmarks/v0.1/probes/b07_typed_output_gate.py \
        > benchmarks/v0.1/raw/b07-typed-output-gate.txt
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from jdsl import act, ref, root, seq
from jdsl.context import RunContext
from jdsl.tree import Predict

INTEGER = {"type": "integer", "minimum": 0}


class _Reply:
    def __init__(self, text: str) -> None:
        self.text = text

    def generate(self, **kwargs) -> str:
        return self.text


def _attempt(reply: str, schema: dict | None, outputs=("selection",)) -> tuple[str, list]:
    """Run `predict -> protected action`; return (status, args the action saw)."""
    calls: list = []

    def protected(target):
        calls.append(target)
        return {"target": target}

    node = Predict(inputs=("candidates",), outputs=outputs,
                   output_schemas={"selection": schema} if schema else None)
    tree = root("r").do(seq(node, act(protected, target=ref("selection"))))
    ctx = RunContext(blackboard={"candidates": ["a", "b"]}, model=_Reply(reply))
    return tree.tick(ctx).name, calls


TWO = ("selection", "reason")


def _json(literal: str) -> str:
    return '{"selection": ' + literal + ', "reason": "r"}'


def main() -> None:
    print("Tier: offline. Deterministic. Leaf schema gate only, no model.\n")

    print("== integer schema, several outputs (JSON path) ==")
    for label, literal in [
        ("json true", "true"),
        ("json false", "false"),
        ("json 1 (valid)", "1"),
        ("json 0 (valid)", "0"),
        ("json 2.0 (float)", "2.0"),
        ("json -1", "-1"),
        ("json \"1\" (digit text)", '"1"'),
        ("json \"order 1\"", '"order 1"'),
        ("json [0, 1]", "[0, 1]"),
    ]:
        status, calls = _attempt(_json(literal), INTEGER, TWO)
        outcome = "REJECTED" if calls == [] else f"called with {calls!r}"
        print(f"  {label:24s} status={status:7s} {outcome}")

    print("\n== integer schema, lone output (raw-text path) ==")
    for label, text in [
        ("true", "true"),
        ("1.5", "1.5"),
        ("-1", "-1"),
        ("abc", "abc"),
        ("empty", ""),
        ("1 (valid)", "1"),
        ("  1  (padded)", "  1  "),
    ]:
        status, calls = _attempt(text, INTEGER)
        outcome = "REJECTED" if calls == [] else f"called with {calls!r}"
        print(f"  {label:24s} status={status:7s} {outcome}")

    print("\n== enum membership is by JSON kind, not Python equality ==")
    for label, schema in [
        ("integer enum [0, 1]", {"type": "integer", "enum": [0, 1]}),
        ("untyped enum [0, 1]", {"enum": [0, 1]}),
    ]:
        status, calls = _attempt(_json("true"), schema, TWO)
        outcome = "REJECTED" if calls == [] else f"called with {calls!r}"
        print(f"  {label:24s} status={status:7s} {outcome}")
    status, calls = _attempt('{"selection": "yes", "reason": "r"}',
                             {"type": "string", "enum": ["yes", "no"]}, TWO)
    shown = "REJECTED" if calls == [] else f"called with {calls!r}"
    print(f"  {chr(39)}string enum yes{chr(39):24s} status={status:7s} {shown}")

    print("\n== unaffected: a boolean belongs in a boolean slot ==")
    status, calls = _attempt(_json("true"), {"type": "boolean"}, TWO)
    print(f"  {'boolean schema true':24s} status={status:7s} "
          f"{'REJECTED' if calls == [] else f'called with {calls!r}'}")

    print("\n== unaffected: no schema keeps free-text pass-through ==")
    status, calls = _attempt("true", None)
    print(f"  {'untyped output'}      status={status:7s} "
          f"{'REJECTED' if calls == [] else f'called with {calls!r}'}")

    print("\nThe gate is necessary and not sufficient. It refuses values that are "
          "not\npositions; it cannot refuse a well-typed index that points at the "
          "wrong row.\nThat case is the independent checker's job, and it is "
          "tested separately.")


if __name__ == "__main__":
    main()
