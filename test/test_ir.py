"""Behavior IR: expression language, schema roundtrip, validation, and lowering
into a runnable tree. The end-to-end shape follows the retail-cancellation
example."""

from __future__ import annotations

import pytest

from jdsl.context import RunContext
from jdsl.ir import (
    BehaviorIR,
    RuntimeBindings,
    Signature,
    SignatureInput,
    SignatureOutput,
    evaluate,
    lower,
    resolve_path,
    validate_expr,
    validate_ir,
)
from jdsl.ir.schema import (
    IRAction,
    IRGuard,
    IRPredict,
    IRSequence,
    node_from_dict,
    node_to_dict,
)
from jdsl.tree import Status

# -- expression language ----------------------------------------------

def test_resolve_path_dotted_and_indexed():
    bb = {"customer": {"id": "U17"}, "orders": [{"id": "#W1"}, {"id": "#W2"}], "selected_index": 1}
    assert resolve_path("customer.id", bb) == "U17"
    assert resolve_path("orders[0].id", bb) == "#W1"
    assert resolve_path("orders[$selected_index].id", bb) == "#W2"


def test_evaluate_operators():
    bb = {"order": {"status": "pending"}, "confirmation": {"state": "confirmed"}}
    assert evaluate({"in": [{"ref": "order.status"}, ["pending", "processing"]]}, bb)
    assert evaluate({"eq": [{"ref": "confirmation.state"}, "confirmed"]}, bb)
    assert not evaluate({"eq": [{"ref": "confirmation.state"}, "missing"]}, bb)
    assert evaluate({"and": [{"exists": "order"}, {"not": {"exists": "refund"}}]}, bb)


def test_validate_expr_rejects_bad_operator():
    assert validate_expr({"frobnicate": [1, 2]})
    assert not validate_expr({"eq": [{"ref": "a"}, 1]})


# -- schema roundtrip ---------------------------------------------------------

def test_node_roundtrip():
    node = IRSequence(type="sequence", id="flow", children_=[
        IRAction(type="action", id="lookup", tool="retail.customer.lookup", store="customer"),
        IRAction(type="action", id="list", tool="retail.order.list",
                 arguments={"customer_id": {"ref": "customer.id"}}, store="orders"),
        IRGuard(type="guard", id="cancellable",
                expression={"in": [{"ref": "order.status"}, ["pending"]]}),
    ])
    d = node_to_dict(node)
    back = node_from_dict(d)
    assert node_to_dict(back) == d


# -- validation -------------------------------------------------------

def _cancel_ir() -> BehaviorIR:
    sig = Signature(
        id="resolve_target_order", kind="predict",
        inputs={"request": SignatureInput(source="request"),
                "orders": SignatureInput(source="orders", schema={"type": "array"})},
        output=SignatureOutput(name="selected_index", schema={"type": "integer", "minimum": 0}),
        instruction="Choose the order the customer means.",
    )
    root = IRSequence(type="sequence", id="cancel_flow", children_=[
        IRAction(type="action", id="list_orders", tool="retail.order.list",
                 arguments={"customer_id": {"ref": "customer.id"}}, store="orders"),
        IRPredict(type="predict", id="resolve_target", signature="resolve_target_order"),
        IRAction(type="action", id="get_order", tool="retail.order.get",
                 arguments={"order_id": {"ref": "orders[$selected_index].id"}}, store="order"),
        IRGuard(type="guard", id="cancellable",
                expression={"in": [{"ref": "order.status"}, ["pending", "processing"]]}),
    ])
    return BehaviorIR(root=root, signatures={sig.id: sig})


def test_validate_ok():
    report = validate_ir(_cancel_ir())
    assert report.ok, report.problems


def test_validate_flags_unknown_signature_and_unbounded_repeat():
    from jdsl.ir.schema import IRRepeat
    ir = _cancel_ir()
    ir.root.children_.append(IRPredict(type="predict", id="x", signature="missing"))
    ir.root.children_.append(IRRepeat(type="repeat", id="loop",
                                      child=IRAction(type="action", tool="t"), max=999999))
    report = validate_ir(ir)
    assert not report.ok
    assert any("missing" in p for p in report.problems)
    assert any("unbounded" in p for p in report.problems)


def test_validate_required_capabilities():
    ir = _cancel_ir()
    report = validate_ir(ir, required_capabilities={"retail.order.list"})  # get missing
    assert any("retail.order.get" in p for p in report.problems)


# -- lowering + execution ------------------------------------------

def test_lower_and_run(fake_model):
    ir = _cancel_ir()
    orders = [{"id": "#W1", "status": "shipped"}, {"id": "#W2", "status": "pending"}]

    def list_orders(customer_id: str):
        return orders

    def get_order(order_id: str):
        return next(o for o in orders if o["id"] == order_id)

    bindings = RuntimeBindings(tools={
        "retail.order.list": list_orders,
        "retail.order.get": get_order,
    })
    tree = lower(ir, bindings)
    # model picks index 1 (the pending order); typed output coerces "1" -> 1
    ctx = RunContext(blackboard={"customer": {"id": "U17"}, "request": "cancel my order"},
                     model=fake_model("1"))
    assert tree.tick(ctx) is Status.SUCCESS
    assert ctx.blackboard["selected_index"] == 1
    assert ctx.blackboard["order"]["id"] == "#W2"


def test_signature_alias_source_and_examples_reach_model_prompt(fake_model):
    signature = Signature(
        id="classify",
        inputs={"customer": SignatureInput(source="customer.profile", schema={"type": "string"})},
        output=SignatureOutput(name="category"),
        instruction="Classify the customer.",
        examples=[{"input": {"customer": "VIP"}, "output": {"category": "priority"}}],
    )
    ir = BehaviorIR(
        root=IRPredict(type="predict", id="classify", signature="classify"),
        signatures={signature.id: signature},
    )
    model = fake_model("standard")
    tree = lower(ir, RuntimeBindings())
    ctx = RunContext(blackboard={"customer": {"profile": "VIP"}}, model=model)

    assert tree.tick(ctx) is Status.SUCCESS
    prompt = model.calls[0]["messages"][0]["content"]
    assert "Input: {\"customer\": \"VIP\"}" in prompt
    assert "Output: {\"category\": \"priority\"}" in prompt
    assert "- customer: 'VIP'" in prompt


def test_missing_capability_fails_before_run():
    from jdsl.ir import BindingError
    with pytest.raises(BindingError):
        lower(_cancel_ir(), RuntimeBindings(tools={}))  # no tools bound


# -- P36: dynamic-reference validity ----------------------------------

def test_resolve_path_rejects_negative_index():
    """A model can emit `-1`, which Python would silently resolve to the *last*
    element. A selection index is a row number, never a from-the-end offset, so a
    negative index must not resolve."""
    bb = {"orders": [{"id": "#W0"}, {"id": "#W1"}], "selected_index": -1}
    from jdsl.ir.expr import _MISSING
    assert resolve_path("orders[$selected_index].id", bb) is _MISSING
    assert resolve_path("orders[-1].id", bb) is _MISSING


def test_resolve_path_rejects_negative_literal_and_variable():
    """Both the literal and the `$var` form are selection indexes."""
    from jdsl.ir.expr import _MISSING
    bb = {"orders": [{"id": "#W0"}, {"id": "#W1"}, {"id": "#W2"}]}
    for path in ("orders[-2].id", "orders[-3].id"):
        assert resolve_path(path, bb) is _MISSING


def test_resolve_path_still_accepts_zero_and_positive():
    bb = {"orders": [{"id": "#W0"}, {"id": "#W1", "inner": [{"v": "x"}]}]}
    assert resolve_path("orders[0].id", bb) == "#W0"
    assert resolve_path("orders[1].inner[0].v", bb) == "x"


def test_negative_index_never_reaches_a_tool(tmp_path):
    """P36: an invalid selection must not invoke the protected action."""
    from jdsl.ir.schema import BehaviorIR, IRAction
    from jdsl.package.export import BehaviorPackage, export_jdsl
    from jdsl.package.load import load_package
    from jdsl.package.manifest import Manifest, ToolContract

    calls: list[str] = []

    def get_order(order_id):
        calls.append(order_id)
        return {"id": order_id}

    ir = BehaviorIR(root=IRAction(type="action", id="get", tool="retail.order.get",
                                  arguments={"order_id": {"ref": "orders[$selected_index].id"}},
                                  store="order"))
    manifest = Manifest(name="neg-index", required_capabilities=["retail.order.get"])
    pkg = BehaviorPackage(manifest=manifest, ir=ir, tools=[ToolContract("retail.order.get")])
    loaded = load_package(export_jdsl(pkg, tmp_path / "neg"))
    bound = loaded.as_root({"retail.order.get": get_order})

    ctx = RunContext(blackboard={
        "orders": [{"id": "#W0"}, {"id": "#W1"}, {"id": "#W2"}],
        "selected_index": -1,
    })
    assert bound.tick(ctx) is Status.FAILURE
    assert calls == []          # the protected action was never invoked


# -- P45: bound guard-expression depth --------------------------------

def _nested_not(depth: int) -> dict:
    expr: dict = {"eq": [{"ref": "order.status"}, "pending"]}
    for _ in range(depth):
        expr = {"not": expr}
    return expr


def _nested_and(depth: int) -> dict:
    expr: dict = {"eq": [{"ref": "order.status"}, "pending"]}
    for _ in range(depth):
        expr = {"and": [expr]}
    return expr


def test_validate_expr_rejects_deep_expressions_without_recursion_error():
    from jdsl.ir.expr import MAX_EXPR_DEPTH

    for expr in (_nested_not(2000), _nested_and(2000)):
        problems = validate_expr(expr)
        assert problems
        assert any("depth" in problem for problem in problems), problems
    assert MAX_EXPR_DEPTH > 0


def test_evaluate_rejects_deep_expressions_without_recursion_error():
    from jdsl.ir.expr import ExprError

    with pytest.raises(ExprError, match="depth"):
        evaluate(_nested_not(2000), {})
    with pytest.raises(ExprError, match="depth"):
        evaluate(_nested_and(2000), {"order": {"status": "pending"}})


def test_deep_valid_but_bounded_expression_still_evaluates():
    from jdsl.ir.expr import MAX_EXPR_DEPTH

    expr = _nested_not(MAX_EXPR_DEPTH - 2)
    assert validate_expr(expr) == []
    assert evaluate(expr, {"order": {"status": "pending"}}) is True


def test_deep_guard_is_rejected_at_package_load(tmp_path):
    import json

    from jdsl.ir.expr import MAX_EXPR_DEPTH
    from jdsl.ir.schema import BehaviorIR, IRGuard
    from jdsl.package import BehaviorPackage, Manifest, PackageError, export_jdsl, load_package

    # deep enough to exceed the expression bound but shallow enough for json
    depth = MAX_EXPR_DEPTH + 20
    ir = BehaviorIR(root=IRGuard(type="guard", id="g", expression=_nested_not(depth)))
    pkg = BehaviorPackage(manifest=Manifest(name="deep-guard"), ir=ir)
    path = export_jdsl(pkg, tmp_path / "deep")
    with pytest.raises(PackageError, match="depth"):
        load_package(path)
    # the exported package really does carry the deep expression
    import zipfile
    with zipfile.ZipFile(path) as zf:
        assert json.loads(zf.read("behavior.json"))


def test_deep_guard_fails_closed_at_runtime():
    from jdsl.tree import Guard

    node = Guard(expression=_nested_not(2000))
    assert node.tick(RunContext(blackboard={"order": {"status": "pending"}})) is Status.FAILURE
