"""A semantic leaf must be able to decline, and declining must be usable.

The directive asks a semantic leaf to "return constrained selection or abstain".
Today it cannot. Every non-selection is `FAILURE`, so three different situations
arrive at the caller as the same thing:

* the model answered, and its answer was unusable (prose, an out-of-range index);
* the model answered nothing (empty output, unparseable envelope);
* the model answered *correctly* that the candidates do not determine the choice.

The third is not an error. It is the honest outcome when no row is admissible, and
collapsing it into `FAILURE` means a caller cannot distinguish "the leaf is broken"
from "the leaf looked and the answer is genuinely undecidable" — so it cannot
escalate the second case, and it must treat both as a hard stop.

`allow_abstain` makes the distinction explicit and opt-in:

* a declared abstain token is recognised and returns `Status.ABSTAINED`;
* nothing is written to the blackboard, so a partial or stale value cannot be
  consumed by a later node;
* a protected action downstream is never invoked: `ABSTAINED` is not SUCCESS, so
  a `seq` stops, and `ABSTAINED` propagates rather than being flattened;
* an abstain that was *not* asked for is still a validation failure — a leaf that
  silently accepts "abstain" as prose would turn a broken response into a policy
  decision.

The default is unchanged: with `allow_abstain` false, the token is just another
unparseable answer.
"""
from __future__ import annotations

import pytest

from jdsl import act, ref, root, seq
from jdsl.context import RunContext
from jdsl.ir.schema import BehaviorIR, IRAction, IRPredict, IRSequence, Signature, SignatureInput, SignatureOutput
from jdsl.package.export import BehaviorPackage, export_jdsl
from jdsl.package.load import load_package
from jdsl.package.manifest import Manifest, ToolContract
from jdsl.tree import Predict, Status

INDEX = {"type": "integer", "minimum": 0}
CANDIDATES = ["a", "b"]


class _Reply:
    def __init__(self, text: str) -> None:
        self.text = text

    def generate(self, **kwargs) -> str:
        return self.text


def _tree(*, allow_abstain: bool, outputs=("selection",)):
    calls: list = []

    def protect(target):
        calls.append(target)
        return {"target": target}

    node = Predict(inputs=("candidates",), outputs=outputs,
                   output_schemas={"selection": INDEX},
                   allow_abstain=allow_abstain)
    tree = root("r").do(seq(node, act(protect, target=ref("selection"))))
    return tree, calls


def _run(reply: str, *, allow_abstain=True, outputs=("selection",)):
    tree, calls = _tree(allow_abstain=allow_abstain, outputs=outputs)
    ctx = RunContext(blackboard={"candidates": list(CANDIDATES)}, model=_Reply(reply))
    return tree.tick(ctx), calls, ctx


# -- a declared abstention is its own outcome --------------------------------

@pytest.mark.parametrize("reply", ["abstain", "ABSTAIN", " Abstain. "])
def test_a_declared_abstention_is_recognised(reply):
    status, calls, ctx = _run(reply)
    assert status is Status.ABSTAINED
    assert calls == []
    assert "selection" not in ctx.blackboard


def test_abstention_stops_the_sequence_and_never_reaches_the_action():
    """The protected action must not run. `seq` stops on any non-SUCCESS, and the
    abstention propagates rather than being turned into a plain failure."""
    status, calls, _ = _run("abstain")
    assert calls == []
    assert status is Status.ABSTAINED


def test_abstention_is_distinguishable_from_failure():
    """The whole point: a caller can escalate "undecidable" separately from
    "broken"."""
    abstained, _, _ = _run("abstain")
    failed, _, _ = _run("not a number")
    assert abstained is Status.ABSTAINED
    assert failed is Status.FAILURE
    assert abstained is not failed


def test_abstention_writes_no_partial_value():
    """A declining leaf must not leave a half-filled blackboard: a later node would
    otherwise consume a value the leaf explicitly did not decide."""
    status, _, ctx = _run('{"selection": null, "reason": "no admissible row"}',
                          outputs=("selection", "reason"))
    assert status is Status.ABSTAINED
    assert "selection" not in ctx.blackboard
    assert "reason" not in ctx.blackboard


# -- opt-in only -------------------------------------------------------------

@pytest.mark.parametrize("reply", ["abstain", "ABSTAIN"])
def test_without_the_flag_abstain_is_just_an_unusable_answer(reply):
    """A leaf that did not declare abstention must not treat the word as a
    decision: that would turn a broken response into a policy outcome."""
    status, calls, ctx = _run(reply, allow_abstain=False)
    assert status is Status.FAILURE
    assert calls == []
    assert "selection" not in ctx.blackboard


def test_a_real_answer_still_works_with_abstention_allowed():
    status, calls, ctx = _run("1")
    assert status is Status.SUCCESS
    assert calls == [1]
    assert ctx.blackboard["selection"] == 1


def test_an_invalid_answer_is_still_a_failure_not_an_abstention():
    """Only the declared token abstains; garbage remains garbage."""
    status, calls, _ = _run("1.5")
    assert status is Status.FAILURE
    assert status is not Status.ABSTAINED
    assert calls == []


def test_a_boolean_abstention_word_does_not_bypass_the_gate():
    """`false` must remain a rejected index, not read as "do not act"."""
    status, calls, _ = _run("false")
    assert status is Status.FAILURE
    assert calls == []


# -- the outcome composes ----------------------------------------------------

def test_abstention_propagates_through_a_sequence():
    inner = Status.ABSTAINED
    from jdsl.tree import Sequence
    seen: list = []

    class Leaf:
        def tick(self, ctx):
            seen.append(1)
            return inner

        def label(self):
            return "leaf"

        def effective_id(self):
            return None

    seq_node = Sequence(children=[Leaf(), Leaf()])
    assert seq_node.tick(RunContext()) is Status.ABSTAINED
    assert seen == [1]           # stopped after the first child


def test_a_selector_treats_abstention_as_a_failed_lane():
    """A selector tries the next lane, which is what makes abstention useful in a
    compiled fallback: the leaf declines and the declared fallback takes over."""
    from jdsl.tree import Selector

    class Leaf:
        def __init__(self, status):
            self.status = status

        def tick(self, ctx):
            return self.status

        def label(self):
            return "l"

        def effective_id(self):
            return None

    assert Selector(children=[Leaf(Status.ABSTAINED), Leaf(Status.SUCCESS)]).tick(
        RunContext()) is Status.SUCCESS
    assert Selector(children=[Leaf(Status.ABSTAINED)]).tick(RunContext()) is Status.FAILURE


# -- the token reaches a compiled leaf --------------------------------------

def _package(tmp_path, *, allow_abstain: bool):
    calls: list = []

    def protect(target):
        calls.append(target)
        return {"target": target}

    sig = Signature(id="pick", inputs={"candidates": SignatureInput(source="candidates")},
                    output=SignatureOutput(name="selection", schema=INDEX))
    sig.context_policy["allow_abstain"] = allow_abstain
    ir = BehaviorIR(root=IRSequence(type="sequence", id="flow", children_=[
        IRPredict(type="predict", id="pick", signature="pick"),
        IRAction(type="action", id="protect", tool="t.protect",
                 arguments={"target": {"ref": "selection"}}),
    ]), signatures={"pick": sig})
    pkg = BehaviorPackage(
        manifest=Manifest(name="p", required_capabilities=["t.protect"]),
        ir=ir, tools=[ToolContract("t.protect")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg"))
    return loaded.as_root({"t.protect": protect}), calls


def test_abstention_allowed_by_the_signature_reaches_the_compiled_leaf(tmp_path):
    bound, calls = _package(tmp_path, allow_abstain=True)
    ctx = RunContext(blackboard={"candidates": list(CANDIDATES)}, model=_Reply("abstain"))
    assert bound.tick(ctx) is Status.ABSTAINED
    assert calls == []


def test_a_signature_that_does_not_allow_abstention_refuses_it(tmp_path):
    bound, calls = _package(tmp_path, allow_abstain=False)
    ctx = RunContext(blackboard={"candidates": list(CANDIDATES)}, model=_Reply("abstain"))
    assert bound.tick(ctx) is Status.FAILURE
    assert calls == []
