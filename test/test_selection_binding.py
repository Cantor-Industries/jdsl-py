"""A selection must be applied to the collection it was made against.

A dynamic ref (`rows[$selected_index].id`) is a *position*, not an identity, and a
position only means something relative to one version of the list. If the list is
fetched again between the decision and the action — a retry, a refresh, a second
source — the same index silently names a different row and the protected action
runs on a row nobody chose.

The runtime cannot infer this from the index alone, so the leaf that produced the
index records the contents fingerprint of each collection it read. The consumer
revalidates that fingerprint before the action runs and refuses with a classified
`stale_selection` when it moved. That is a *version* check, not a semantic one: it
cannot prove the row is correct, only that the choice still refers to the list it
was made from.

Deliberately unchanged:

* an index that did not come from a leaf reading that collection (a `run()` input,
  an authored literal) carries no binding, so nothing is refused;
* a collection rebound to identical content has the same fingerprint, so a refresh
  that returns the same rows is not stale;
* authored trees keep raising (`RefStale` is a `KeyError`); compiled packages turn
  the same error into a traced FAILURE without calling the tool.
"""
from __future__ import annotations

import pytest

from jdsl import act, ref, root, seq, store
from jdsl.context import RunContext
from jdsl.ir.expr import RefError, RefStale, fingerprint
from jdsl.ir.schema import BehaviorIR, IRAction, IRPredict, IRSequence, Signature, SignatureInput, SignatureOutput
from jdsl.package.export import BehaviorPackage, export_jdsl
from jdsl.package.load import load_package
from jdsl.package.manifest import Manifest, ToolContract
from jdsl.tree import Predict, Status

INDEX_SCHEMA = {"type": "integer", "minimum": 0}
BEFORE = [{"id": "a0"}, {"id": "a1"}]
AFTER_SAME_LENGTH = [{"id": "b0"}, {"id": "b1"}]


class _Reply:
    def __init__(self, text: str) -> None:
        self.text = text

    def generate(self, **kwargs) -> str:
        return self.text


def _selector(reply: str = "0") -> Predict:
    return Predict(inputs=("rows",), outputs=("selection",),
                   output_schemas={"selection": INDEX_SCHEMA})


def _authored(*, first, second, reply="0", caller_index=None):
    """Select from `first` (unless the caller supplies the index), optionally
    refetch into `second`, then act.

    Authored trees raise on a bad ref (the author sees the mistake); the compiled
    test below covers the traced-FAILURE form of the same check."""
    calls: list = []

    def protect(row_id):
        calls.append(row_id)
        return {"id": row_id}

    def first_fetch(c):
        return [dict(r) for r in first]

    def second_fetch(c):
        return [dict(r) for r in second] if second is not None else []

    body = [store(act(first_fetch, c=ref("c")), "rows")]
    if caller_index is None:
        body.append(_selector(reply))
    if second is not None:
        body.append(store(act(second_fetch, c=ref("c")), "rows"))
    body.append(act(protect, row_id=ref("rows[$selection].id")))
    tree = root("r").do(seq(*body))
    initial = {"c": "c"}
    if caller_index is not None:
        initial["selection"] = caller_index
    return tree.tick(RunContext(blackboard=initial, model=_Reply(reply))), calls


# -- the hazard ---------------------------------------------------------------

def test_a_selection_is_not_applied_to_a_refetched_list():
    """Both lists have an element 0; without binding the action would silently run
    on `b0`, a row the selector never saw."""
    with pytest.raises(RefStale):
        _authored(first=BEFORE, second=AFTER_SAME_LENGTH)


def test_a_selection_is_applied_to_its_own_snapshot():
    status, calls = _authored(first=BEFORE, second=None)
    assert status is Status.SUCCESS
    assert calls == ["a0"]


def test_an_identical_refetch_is_not_stale():
    """A refresh that returns the same rows has not invalidated the position."""
    status, calls = _authored(first=BEFORE, second=BEFORE)
    assert status is Status.SUCCESS
    assert calls == ["a0"]


def test_a_reordering_counts_as_a_change():
    """Same rows, different order: index 0 now names a different row."""
    with pytest.raises(RefStale):
        _authored(first=BEFORE, second=list(reversed(BEFORE)))


# -- compiled packages report, rather than raise ------------------------------

def _stale_package(tmp_path):
    calls: list = []
    fetched: list[int] = []

    def list_rows():
        fetched.append(1)
        rows = BEFORE if len(fetched) == 1 else AFTER_SAME_LENGTH
        return [dict(r) for r in rows]

    def protect(row_id):
        calls.append(row_id)
        return {"id": row_id}

    # hand-built IR: predict reads `rows`, a second fetch overwrites `rows`, then
    # the action indexes the (now different) list with the selected position.
    sig = Signature(id="pick", inputs={"rows": SignatureInput(source="rows")},
                    output=SignatureOutput(name="selection", schema=INDEX_SCHEMA))
    ir = BehaviorIR(root=IRSequence(type="sequence", id="seq"),
                    signatures={"pick": sig})
    # the sequence is what compile_behavior would emit; built explicitly here so
    # the stale window is controlled by the test.
    ir.root = IRSequence(type="sequence", id="seq", children_=[
        IRAction(type="action", id="list1", tool="t.rows", store="rows"),
        IRPredict(type="predict", id="pick", signature="pick"),
        IRAction(type="action", id="list2", tool="t.rows", store="rows"),
        IRAction(type="action", id="protect", tool="t.protect",
                 arguments={"row_id": {"ref": "rows[$selection].id"}}),
    ])
    pkg = BehaviorPackage(
        manifest=Manifest(name="p", required_capabilities=["t.rows", "t.protect"]),
        ir=ir, tools=[ToolContract("t.rows"), ToolContract("t.protect")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "pkg"))
    tools = {"t.rows": list_rows, "t.protect": protect}
    return loaded.as_root(tools), calls


def test_a_compiled_package_refuses_a_stale_selection(tmp_path):
    from jdsl.trace import EventKind, ListTraceSink

    bound, calls = _stale_package(tmp_path)
    sink = ListTraceSink()
    ctx = RunContext(model=_Reply("0"), trace_sink=sink)
    assert bound.tick(ctx) is Status.FAILURE
    assert calls == []
    failed = [e for e in sink.events if e.kind == EventKind.TOOL_CALL_FAILED]
    assert failed[-1].payload["error_reason"] == "stale_selection"


# -- unchanged paths ----------------------------------------------------------

def test_a_run_input_index_is_not_checked():
    """A caller-supplied index carries no recorded snapshot, so a refetch is
    indistinguishable from a deliberate choice. Existing behaviour is preserved."""
    status, calls = _authored(first=BEFORE, second=AFTER_SAME_LENGTH,
                              caller_index=0)
    assert status is Status.SUCCESS
    assert calls == ["b0"]


def test_an_authored_literal_index_is_not_checked():
    calls: list = []

    def protect(row_id):
        calls.append(row_id)
        return {"id": row_id}

    def first_fetch(c):
        return [dict(r) for r in BEFORE]

    def second_fetch(c):
        return [dict(r) for r in AFTER_SAME_LENGTH]

    tree = root("r").do(seq(
        store(act(first_fetch, c=ref("c")), "rows"),
        store(act(second_fetch, c=ref("c")), "rows"),
        act(protect, row_id=ref("rows[0].id")),
    ))
    assert tree.tick(RunContext(blackboard={"c": "c"})) is Status.SUCCESS
    assert calls == ["b0"]


# -- a nested selection binds its own sublist ---------------------------------

NESTED = [{"items": [{"id": "x"}, {"id": "y"}]}]


def test_a_nested_selection_binds_the_sublist_it_indexed():
    from jdsl.ir.expr import binding_conflicts

    binding = {"i": {"groups[0].items": fingerprint(NESTED[0]["items"])}}
    assert binding_conflicts("groups[0].items[$i].id",
                             {"groups": NESTED, "i": 1}, binding) is None

    rewritten = [{"items": [{"id": "z"}, {"id": "w"}]}]
    assert binding_conflicts("groups[0].items[$i].id",
                             {"groups": rewritten, "i": 1}, binding) is not None


def test_a_binding_on_another_collection_does_not_affect_this_path():
    from jdsl.ir.expr import binding_conflicts

    binding = {"i": {"groups[0].items": fingerprint(NESTED[0]["items"])}}
    assert binding_conflicts("other[$i].id", {"other": [{"id": "a"}], "i": 0},
                             binding) is None


# -- the fingerprint itself ---------------------------------------------------


def test_fingerprint_ignores_key_order_and_tracks_content():
    assert fingerprint([{"id": "a", "n": 1}]) == fingerprint([{"n": 1, "id": "a"}])
    assert fingerprint([{"id": "a"}]) != fingerprint([{"id": "b"}])
    assert (fingerprint([{"id": "a"}, {"id": "b"}])
            != fingerprint([{"id": "b"}, {"id": "a"}]))


def test_fingerprint_never_raises_on_unencodable_values():
    assert isinstance(fingerprint({object()}), str)


def test_staleness_is_its_own_reason_and_a_key_error():
    err = RefStale("rows[$selection].id")
    assert err.reason == "stale_selection"
    assert isinstance(err, RefError)
    assert isinstance(err, KeyError)


# -- a tail change does not move a row that is still where it was -------------

def test_an_appended_row_does_not_stale_a_selection_below_it():
    """A position means 'the element at this index'. Appending to the end of the
    list changes the list, but not what index 0 refers to, so a selection of an
    earlier row is still valid. Refusing it would reject correct work."""
    from jdsl.ir.expr import binding_conflicts

    before = [{"id": "a0"}]
    after = [{"id": "a0"}, {"id": "a2"}]
    binding = {"i": {"rows": fingerprint(before)}}
    assert binding_conflicts("rows[$i].id", {"rows": after, "i": 0}, binding) is None


def test_removing_a_later_row_does_not_stale_an_earlier_selection():
    from jdsl.ir.expr import binding_conflicts

    before = [{"id": "a0"}, {"id": "a1"}, {"id": "a2"}]
    after = [{"id": "a0"}, {"id": "a1"}]
    binding = {"i": {"rows": fingerprint(before[:2])}}   # a binding is the prefix
    assert binding_conflicts("rows[$i].id", {"rows": after, "i": 1}, binding) is None


def test_a_change_at_or_before_the_selected_index_is_still_stale():
    """The relaxation is exactly 'rows after the selection moved (or did not)'.
    Anything that changes which row sits at the index is still refused."""
    from jdsl.ir.expr import binding_conflicts

    before = [{"id": "a0"}, {"id": "a1"}]
    binding = {"i": {"rows": fingerprint(before)}}

    # a new row inserted before the selection shifts the chosen row down
    inserted = [{"id": "a9"}, {"id": "a0"}, {"id": "a1"}]
    assert binding_conflicts("rows[$i].id", {"rows": inserted, "i": 1}, binding) is not None
    # the selected row itself was replaced
    replaced = [{"id": "a0"}, {"id": "x1"}]
    assert binding_conflicts("rows[$i].id", {"rows": replaced, "i": 1}, binding) is not None


def test_a_selection_at_the_end_is_stale_when_that_row_changes():
    before = [{"id": "a0"}, {"id": "a1"}]
    from jdsl.ir.expr import binding_conflicts

    binding = {"i": {"rows": fingerprint(before)}}
    assert binding_conflicts("rows[$i].id", {"rows": [{"id": "a0"}, {"id": "a2"}], "i": 1},
                             binding) is not None


def test_an_out_of_range_append_is_not_stale_but_still_unresolvable():
    """When the list shrank below the index there is no row at the position; that
    is an ordinary unresolved ref, not a stale version, and the distinction is
    reported by the resolver rather than the binding check."""
    from jdsl.ir.expr import binding_conflicts

    before = [{"id": "a0"}, {"id": "a1"}]
    binding = {"i": {"rows": fingerprint(before)}}
    assert binding_conflicts("rows[$i].id", {"rows": [{"id": "a0"}], "i": 1}, binding) is None


def test_the_prefix_after_the_selected_row_is_not_part_of_the_binding():
    """`rows[$i].id` reads one value at `$i`; it does not care that a later row's
    shape changed."""
    from jdsl.ir.expr import binding_conflicts

    before = [{"id": "a0"}, {"id": "a1"}]
    after = [{"id": "a0"}, {"id": "a1", "extra": 1}]
    # index 0's prefix is just the first row
    binding = {"i": {"rows": fingerprint(before[:1])}}
    assert binding_conflicts("rows[$i].id", {"rows": after, "i": 0}, binding) is None
    # the row at index 1 did change in that version, so its own binding is stale
    assert binding_conflicts("rows[$i].id", {"rows": after, "i": 1},
                             {"i": {"rows": fingerprint(before)}}) is not None
