"""A typed leaf output must not smuggle a non-index past its declared schema.

The residual path hands a model-produced position to a protected action as a list
index. The schema on that output (`{"type": "integer", "minimum": 0}`) is the
gate: whatever it accepts is trusted enough to select a row, so it must accept
only genuine non-negative integers.

Python makes `bool` a subclass of `int`, so `isinstance(value, int)` is not
enough: `True` is `1`, passes an integer schema, and selects the second row. A
model that answers `true` (or an `enum: [0, 1]` containing a bool) would then call
the protected action with a row it never chose instead of refusing.

Two input paths reach `_coerce`: a lone output receives the raw model text, while
several outputs are parsed from a JSON envelope and can therefore carry real
JSON scalars (`true`, `1.0`), not just strings. The boolean gap only shows on the
JSON path — a literal `"true"` string is already rejected by `int()`.

These tests pin the leaf-level gate only. They do not claim the gate makes the
selection semantically *right*: an in-range but wrong index is still a wrong
selection, caught by the independent checker rather than here.
"""
from __future__ import annotations

import pytest

from jdsl import act, ref, root, seq
from jdsl.context import RunContext
from jdsl.tree import Predict, Status

INDEX_SCHEMA = {"type": "integer", "minimum": 0}
CANDIDATES = ["a", "b"]


class _Reply:
    def __init__(self, text: str) -> None:
        self.text = text

    def generate(self, **kwargs) -> str:
        return self.text


def _run(reply: str, *, schema: dict | None = INDEX_SCHEMA, outputs=("selection",)):
    """Run `predict -> protected action`; report status, the arguments the action
    actually received, and the blackboard afterwards."""
    calls: list = []

    def protected(target):
        calls.append(target)
        return {"target": target}

    node = Predict(inputs=("candidates",), outputs=outputs,
                   output_schemas={"selection": schema} if schema else None)
    tree = root("r").do(seq(node, act(protected, target=ref("selection"))))
    ctx = RunContext(blackboard={"candidates": list(CANDIDATES)}, model=_Reply(reply))
    return tree.tick(ctx), calls, ctx


# -- a bool is not a position (JSON path) -------------------------------------

@pytest.mark.parametrize("literal", ["true", "false"])
def test_a_json_boolean_does_not_satisfy_an_integer_schema(literal):
    status, calls, ctx = _run(f'{{"selection": {literal}}}',
                              outputs=("selection", "reason"))
    assert status is Status.FAILURE
    assert calls == []
    assert "selection" not in ctx.blackboard


def test_a_boolean_enum_value_does_not_match_a_numeric_enum():
    """`True in [0, 1]` is True in Python, so membership alone would accept it."""
    status, calls, _ = _run('{"selection": true, "reason": "either"}',
                            schema={"type": "integer", "enum": [0, 1]},
                            outputs=("selection", "reason"))
    assert status is Status.FAILURE
    assert calls == []


def test_a_boolean_does_not_match_an_untyped_numeric_enum():
    """No explicit `type`, so the boolean check above does not fire; the enum must
    still refuse a bool that merely compares equal to a listed number."""
    status, calls, _ = _run('{"selection": true, "reason": "either"}',
                            schema={"enum": [0, 1]},
                            outputs=("selection", "reason"))
    assert status is Status.FAILURE
    assert calls == []


def test_a_string_enum_still_matches_its_members():
    status, calls, ctx = _run('{"selection": "yes", "reason": "ok"}',
                              schema={"type": "string", "enum": ["yes", "no"]},
                              outputs=("selection", "reason"))
    assert status is Status.SUCCESS
    assert calls == ["yes"]


def test_a_json_float_is_not_a_position():
    """`2.0` is a float, not a row number — reject rather than truncate."""
    status, calls, _ = _run('{"selection": 2.0, "reason": "second"}',
                            outputs=("selection", "reason"))
    assert status is Status.FAILURE
    assert calls == []


# -- the same rejections on the free-text path --------------------------------

@pytest.mark.parametrize("reply", ["true", "1.5", "-1", "abc", "", "1 or 2",
                                   "order 1", "[0, 1]", '"1"'])
def test_non_integer_text_refuses_the_action(reply):
    status, calls, _ = _run(reply)
    assert status is Status.FAILURE
    assert calls == []


# -- the accepted cases stay accepted ----------------------------------------

def test_a_padded_digit_is_still_the_same_position():
    """Whitespace around one integer is formatting, not ambiguity."""
    status, calls, ctx = _run(" 1 ")
    assert status is Status.SUCCESS
    assert calls == [1]
    assert ctx.blackboard["selection"] == 1


def test_a_json_integer_is_accepted():
    status, calls, ctx = _run('{"selection": 1, "reason": "second"}',
                              outputs=("selection", "reason"))
    assert status is Status.SUCCESS
    assert calls == [1]
    assert ctx.blackboard["selection"] == 1


def test_an_untyped_output_is_unchanged():
    """No schema (the authoring default) keeps the free-text pass-through."""
    status, calls, ctx = _run("true", schema=None)
    assert status is Status.SUCCESS
    assert calls == ["true"]
    assert ctx.blackboard["selection"] == "true"


def test_a_boolean_schema_still_accepts_a_boolean():
    """The fix must reject a bool from a *numeric* slot, not break real booleans."""
    status, calls, ctx = _run('{"selection": true, "reason": "yes"}',
                              schema={"type": "boolean"},
                              outputs=("selection", "reason"))
    assert status is Status.SUCCESS
    assert calls == [True]
    assert ctx.blackboard["selection"] is True



# -- multi-output leaves are atomic ------------------------------------------

def test_a_rejected_output_writes_none_of_the_outputs():
    """A rejected leaf must not leave a half-filled blackboard: a good field
    would otherwise be readable by the next node while the bad one is absent."""
    status, calls, ctx = _run('{"selection": true, "reason": "either one"}',
                              outputs=("selection", "reason"))
    assert status is Status.FAILURE
    assert calls == []
    assert "selection" not in ctx.blackboard
    assert "reason" not in ctx.blackboard
