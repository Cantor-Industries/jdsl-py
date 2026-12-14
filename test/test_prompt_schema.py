"""The leaf should see the constraint it is judged against.

`render_signature_prompt` shows the inputs and then asks for the output. It never
states what a valid output looks like, so a model asked for `selected_index` knows
only the field's name. Given two candidates it has no in-prompt reason not to
answer `4`, and a leaf that must abstain is not told that abstaining is an option.

The leaf validates afterwards, so nothing unsafe gets through — but the useful
failure to prevent is the one where the model could have answered correctly and
was not told the rules. Three things are worth showing:

* the declared schema, in words a model reads rather than as JSON (`type`,
  `enum`, `minimum`, `maximum`);
* the concrete bound when it is knowable, which is what turns "an integer" into
  "0 or 1";
* that declining is permitted, when the leaf allows it — otherwise the model does
  not know abstention is an available answer.

Nothing here changes validation. It changes what the model is told, so a
malformed reply becomes less likely rather than merely rejected. The rendering is
also stable and schema-driven, with no domain vocabulary, so it applies to any
leaf.
"""
from __future__ import annotations

from jdsl.tree import Predict, render_signature_prompt

INDEX = {"type": "integer", "minimum": 0}


def _prompt(schema=None, *, outputs=("selection",), allow_abstain=False):
    return render_signature_prompt(None, ("candidates",), outputs, [],
                                   schemas={"selection": schema} if schema else None,
                                   allow_abstain=allow_abstain)


def test_the_declared_type_is_stated():
    assert "whole number" in _prompt(INDEX)


def test_the_minimum_is_stated():
    prompt = _prompt(INDEX)
    assert "at least 0" in prompt or ">= 0" in prompt or "0 or greater" in prompt


def test_an_enum_lists_its_allowed_values():
    schema = {"type": "string", "enum": ["yes", "no"]}
    prompt = render_signature_prompt(None, ("q",), ("answer",), [], schemas={"answer": schema})
    assert "yes" in prompt and "no" in prompt


def test_an_upper_bound_is_stated_when_the_schema_has_one():
    prompt = _prompt({"type": "integer", "minimum": 0, "maximum": 1})
    assert "from 0 to 1" in prompt


def test_no_bound_is_invented_when_the_schema_has_none():
    """The prompt must not claim a range the schema does not declare: that would
    be a rule the model is held to and the validator does not enforce."""
    prompt = _prompt(INDEX)
    assert "at most" not in prompt and "<= " not in prompt


def test_abstention_is_offered_only_when_allowed():
    with_flag = _prompt(INDEX, allow_abstain=True)
    without = _prompt(INDEX, allow_abstain=False)
    assert "abstain" in with_flag.lower()
    assert "abstain" not in without.lower()


def test_the_abstention_instruction_names_the_token_the_leaf_accepts():
    """The prompt must not offer a word the parser rejects."""
    from jdsl.tree import ABSTAIN_TOKEN

    assert ABSTAIN_TOKEN in _prompt(INDEX, allow_abstain=True).lower()


def test_a_schema_less_leaf_prompt_is_unchanged():
    """The authoring default has no schema, so nothing is stated about the type."""
    prompt = render_signature_prompt(None, ("q",), ("answer",), [])
    assert "integer" not in prompt
    assert "abstain" not in prompt.lower()


def test_the_output_instruction_is_still_the_last_line():
    """The final sentence is the one a model follows most closely; the constraint
    is stated before it, not after."""
    assert _prompt(INDEX).splitlines()[-1].startswith("Provide selection")


def test_the_schema_line_is_deterministic():
    assert _prompt(INDEX) == _prompt(INDEX)


def test_several_outputs_each_get_their_constraint():
    prompt = render_signature_prompt(
        None, ("c",), ("selection", "reason"), [],
        schemas={"selection": INDEX, "reason": {"type": "string"}})
    assert "selection must be" in prompt
    assert "reason must be" in prompt


def test_an_enum_is_quoted_so_its_members_are_unambiguous():
    prompt = render_signature_prompt(None, ("q",), ("answer",), [],
                                     schemas={"answer": {"type": "string", "enum": ["yes", "no"]}})
    assert '"yes"' in prompt and '"no"' in prompt


# -- the bound is checked, not only described --------------------------------

def test_a_declared_maximum_is_enforced_by_the_leaf():
    """If the prompt states a bound it must also be the bound that rejects."""
    node = Predict(inputs=("c",), outputs=("selection",),
                   output_schemas={"selection": {"type": "integer", "minimum": 0, "maximum": 1}})
    assert node._coerce("selection", "1") == (1, True)
    assert node._coerce("selection", "2") == (2, False)


def test_the_leaf_can_be_bounded_by_its_own_candidate_list():
    """A bounded selection knows its upper limit, so an out-of-range answer is
    rejected at the leaf rather than later at the ref."""
    node = Predict(inputs=("candidates",), outputs=("selection",),
                   output_schemas={"selection": INDEX}, bound_to="candidates")
    assert node._coerce("selection", "1", blackboard={"candidates": ["a", "b"]}) == (1, True)
    assert node._coerce("selection", "2", blackboard={"candidates": ["a", "b"]}) == (2, False)


def test_the_bound_is_stated_in_the_prompt():
    prompt = render_signature_prompt(None, ("candidates",), ("selection",), [],
                                     schemas={"selection": INDEX},
                                     bound_values={"selection": 2})
    assert "at most" in prompt or "0 to 1" in prompt or "0 or 1" in prompt


def test_an_unbounded_leaf_still_accepts_an_index_the_bound_would_reject():
    """Opt-in: without `bound_to`, nothing about the count is assumed, so the IR of
    every existing package is unchanged."""
    node = Predict(inputs=("candidates",), outputs=("selection",),
                   output_schemas={"selection": INDEX})
    assert node._coerce("selection", "5", blackboard={"candidates": ["a", "b"]}) == (5, True)
