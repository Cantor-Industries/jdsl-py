"""B09 P42/P43: canary secrets must not survive a redacting write on any surface.

The harness sees secrets, customer identifiers, and attacker-controlled text. This
module plants a distinctive canary on each surface the directive names — host
spool, SQLite and blobs, traces, package examples, compiler prompts, runtime
prompts, CLI output, and the TUI panel — and asserts the raw value is absent while
the run still works.

Redaction is opt-in (`HarnessStore.with_redaction`) and must not silently change
the default. A keyed pseudonym keeps equal values equal *within* a store so exact
lineage still works, and a different key makes two stores non-correlatable.
"""

from __future__ import annotations

import json
import zipfile

from jdsl import act, predict, ref, root, seq, store
from jdsl.context import RunContext
from jdsl.ir import BehaviorIR, IRPredict, Signature, SignatureInput, SignatureOutput
from jdsl.package import export_jdsl, load_package
from jdsl.package.authoring import package_from_root
from jdsl.package.proposal import package_from_proposal
from jdsl.trace import EventKind, JsonlTraceSink, ListTraceSink, Redactor, TraceEvent
from jdsl_harness.capture import CaptureCoordinator
from jdsl_harness.compiler.lineage import find_source
from jdsl_harness.compiler.model import LLMCompilerModel
from jdsl_harness.compiler.normalize import normalize_all
from jdsl_harness.store import HarnessStore

# Distinctive canaries: one matches a secret pattern, one is a scoped identifier
# reached through a configured JSON path.
SECRET = "sk-ant-api03-CANARYcanary1234567890abcdef"
EMAIL = "canary.person@example.com"


def _teacher():
    def lookup(email: str):
        return {"id": "U-CANARY-7", "email": email}

    def list_orders(customer_id: str):
        return [{"id": "W-CANARY-9", "status": "pending"}]

    return root("cancel").do(seq(
        store(act(lookup, email=ref("email")), "customer"),
        store(act(list_orders, customer_id=ref("customer_id")), "orders"),
    ))


def _store(tmp_path, **kwargs) -> HarnessStore:
    return HarnessStore.with_redaction(
        tmp_path / "h", json_paths=("id", "email", "order_id", "customer_id"), **kwargs)


def _redactor() -> Redactor:
    """A policy that covers the canaries this module plants."""
    return Redactor(key=b"k" * 32,
                    json_paths=("id", "email", "order_id", "customer", "customer_id"))


# -- spool + SQLite + blobs ---------------------------------------------------

def test_canary_is_absent_from_spool_sqlite_and_blobs(tmp_path):
    store_ = _store(tmp_path)
    coord = CaptureCoordinator(store_)
    cap = coord.start(host="test", adapter="pytest", note=f"note {SECRET} {EMAIL}")
    sink = store_.sink(cap)
    sink.emit(TraceEvent.new(EventKind.USER_MESSAGE, cap, "ep_1",
                             payload={"text": f"help {SECRET}", "email": EMAIL}))
    sink.emit(TraceEvent.new(EventKind.TOOL_CALL_STARTED, cap, "ep_1",
                             payload={"arguments": {"email": EMAIL, "order_id": "W-CANARY-9"},
                                      "result": SECRET}))
    blob_json = store_.blobs.put_json({"email": EMAIL, "note": SECRET})
    blob_text = store_.blobs.put_text(f"log line {SECRET}")

    # Every durable surface: raw spool bytes, SQLite rows, blob bytes.
    spool = store_.spool_path(cap).read_text(encoding="utf-8")
    assert SECRET not in spool and EMAIL not in spool and "W-CANARY-9" not in spool
    assert SECRET not in json.dumps(store_.list_captures(), default=str)
    assert EMAIL not in json.dumps(store_.list_captures(), default=str)
    assert SECRET not in store_.blobs.get(blob_json).decode()
    assert EMAIL not in store_.blobs.get(blob_json).decode()
    assert SECRET not in store_.blobs.get(blob_text).decode()

    # The run still works: the same values are present, only pseudonymized.
    stored = store_.capture_events(cap)
    assert any("«redacted:" in e.payload.get("result", "") for e in stored)
    assert stored[-1].verify_hash()  # hash covers the redacted body


def test_redaction_is_off_by_default(tmp_path):
    """Opt-in until the separate default-flip change: a plain store keeps values."""
    default_store = HarnessStore(tmp_path / "plain")
    cap = "cap_plain"
    default_store.start_capture(cap, note=f"note {SECRET}")
    default_store.ingest(TraceEvent.new(EventKind.USER_MESSAGE, cap, "ep", payload={"text": SECRET}))
    assert SECRET in default_store.spool_path(cap).read_text(encoding="utf-8")
    assert default_store.list_captures()[0]["note"] == f"note {SECRET}"
    assert default_store.redaction_policy() == {"enabled": False}


def test_keyed_pseudonyms_preserve_lineage_and_scope(tmp_path):
    """Equal values keep one pseudonym (lineage) but another store cannot match it."""
    a = _store(tmp_path / "a")
    b = _store(tmp_path / "b")
    value = "W-CANARY-9"
    pa = a.redact_value({"order_id": value})["order_id"]
    pb = b.redact_value({"order_id": value})["order_id"]
    assert pa == a.redact_value({"order_id": value})["order_id"]  # same store: equal
    assert pa != pb                                              # another key: unrelated
    assert value not in pa and value not in pb                    # not reversible text

    # Lineage over a redacted capture still finds the exact flow.
    coord = CaptureCoordinator(a)
    cap = coord.start()
    _teacher().run(trace_sink=a.sink(cap), capture_id=cap, episode_id="ep_1",
                   email=EMAIL, customer_id="U-CANARY-7")
    norm = [ep for ep in normalize_all(a.capture_episodes(cap))
            if not ep.episode_id.startswith("_")]
    flows = {(s.arg_lineage.get(k), f"{s.logical_tool}.{k}")
             for s in norm[0].steps for k in s.arguments if s.arg_lineage.get(k)}
    assert ("customer.id", "list_orders.customer_id") in flows
    # find_source over redacted state still matches the redacted argument value
    redacted_state = a.redact_value({"customer": {"id": "U-CANARY-7"}})
    assert find_source(redacted_state["customer"]["id"], redacted_state) == "customer.id"


def test_a_redacted_jsonl_sink_written_directly_keeps_a_valid_chain(tmp_path):
    path = tmp_path / "direct.jsonl"
    sink = JsonlTraceSink(path, redactor=Redactor(key=b"k" * 32))
    raw = TraceEvent.new(EventKind.TOOL_CALL_COMPLETED, "c", "e", payload={"result": SECRET})
    sink.emit(raw)
    assert SECRET not in path.read_text(encoding="utf-8")
    from jdsl.trace import read_events, verify_chain
    assert verify_chain(read_events(path)) == []


# -- package examples ---------------------------------------------------------

def _packaged_tree():
    node = predict("customer -> category", id="classify")
    node.examples = [{"input": {"customer": EMAIL}, "output": {"category": SECRET}}]
    node.instructions = f"Classify for {EMAIL}."
    return root("classify").do(seq(node))


def test_canary_in_authored_signature_examples_never_reaches_the_package(tmp_path):
    package = package_from_root(
        _packaged_tree(), tool_contracts={}, redactor=Redactor(key=b"k" * 32))
    files = package.files()
    for text in files.values():
        assert SECRET not in text and EMAIL not in text
    archive = export_jdsl(package, tmp_path / "pkg")
    with zipfile.ZipFile(archive) as zf:
        for name in zf.namelist():
            body = zf.read(name).decode("utf-8")
            assert SECRET not in body and EMAIL not in body
    loaded = load_package(archive)  # still a valid, digest-consistent package
    signature = loaded.ir.signatures["predict_0"]
    assert "«redacted" in signature.instruction
    assert "«redacted" in json.dumps(signature.examples, ensure_ascii=False)


def test_canary_in_a_model_proposal_never_reaches_the_package(tmp_path):
    proposal = {
        "behavior": {"format": "jdsl.behavior.v1",
                     "root": {"type": "predict", "id": "answer", "signature": "answer_sig"}},
        "signatures": {"answer_sig": {
            "id": "answer_sig", "kind": "predict",
            "inputs": {"request": {"source": "request", "schema": {"type": "string"}}},
            "output": {"name": "answer", "schema": {"type": "string"}},
            "instruction": f"Answer for {EMAIL}.",
            "examples": [{"input": {"request": EMAIL}, "output": {"answer": SECRET}}],
        }},
    }
    package = package_from_proposal(
        "proposal", json.dumps(proposal), tool_contracts={},
        redactor=Redactor(key=b"k" * 32))
    for text in package.files().values():
        assert SECRET not in text and EMAIL not in text


# -- compiler + runtime prompts ----------------------------------------------

def test_compiler_model_prompt_is_redacted_before_it_is_sent():
    class Capture:
        def __init__(self):
            self.prompts: list[str] = []

        def generate(self, *, system, messages, model_id=None):
            self.prompts.append(messages[0]["content"])
            return json.dumps({"instruction": "Classify the request."})

    model = Capture()
    compiler = LLMCompilerModel(model, redactor=Redactor(key=b"k" * 32))
    signature = Signature(
        id="sig", inputs={"request": SignatureInput(source="request")},
        output=SignatureOutput(name="answer", schema={"type": "string",
                                                      "description": f"secret {SECRET}"}))
    compiler.word_instruction(signature, [])
    assert model.prompts, "the compiler model was not called"
    assert SECRET not in model.prompts[0]
    assert "«redacted" in model.prompts[0]


def test_runtime_prompt_and_model_events_are_redacted_but_the_blackboard_is_raw():
    signature = Signature(
        id="classify", inputs={"customer": SignatureInput(source="customer")},
        output=SignatureOutput(name="category"),
        instruction=f"Classify {EMAIL}.",
    )
    ir = BehaviorIR(root=IRPredict(type="predict", id="classify", signature="classify"),
                    signatures={signature.id: signature})
    from jdsl.ir import RuntimeBindings, lower
    calls: list[str] = []

    class Model:
        def generate(self, *, system, messages, model_id=None):
            calls.append(messages[0]["content"])
            return "priority"

    sink = ListTraceSink()
    redactor = Redactor(key=b"k" * 32, json_paths=("email",))
    ctx = RunContext(blackboard={"customer": {"email": EMAIL, "note": SECRET}},
                     model=Model(), trace_sink=sink, redactor=redactor)
    assert lower(ir, RuntimeBindings()).tick(ctx).value == "success"

    assert EMAIL not in calls[0] and SECRET not in calls[0]
    requested = [e for e in sink.events if e.kind == EventKind.MODEL_REQUESTED]
    assert EMAIL not in json.dumps(requested[0].payload, default=str)
    assert SECRET not in json.dumps(requested[0].payload, default=str)
    # the run itself still reasoned over the raw values
    assert ctx.blackboard["customer"]["email"] == EMAIL


# -- CLI and TUI display ------------------------------------------------------

def test_cli_run_output_masks_canary(tmp_path):
    from typer.testing import CliRunner

    from jdsl.cli import app

    f = tmp_path / "s.py"
    f.write_text(
        "from jdsl import act, root, seq, store\n"
        f'skill = root("Echo").do(seq(store(act(lambda: "{SECRET}"), "out"),'
        f' store(act(lambda: "{EMAIL}"), "email")))\n',
        encoding="utf-8")
    result = CliRunner().invoke(app, ["run", str(f)])
    assert result.exit_code == 0, result.output
    assert SECRET not in result.output
    assert EMAIL not in result.output
    assert "«redacted»" in result.output


def test_tui_run_panel_masks_canary():
    import asyncio

    from textual.app import App

    from jdsl.tui.run_panel import RunPanel

    class PanelApp(App):
        def compose(self):
            yield RunPanel(id="run-panel")

    async def exercise() -> str:
        async with PanelApp().run_test() as pilot:
            panel = pilot.app.query_one("#run-panel", RunPanel)
            panel.show_blackboard({"out": SECRET, "email": EMAIL})
            await pilot.pause()
            return str(panel.query_one("#run-log").render())

    rendered = asyncio.run(exercise())
    assert SECRET not in rendered and EMAIL not in rendered


# -- policy metadata ---------------------------------------------------------

def test_capture_records_the_redaction_policy_it_was_written_under(tmp_path):
    store_ = _store(tmp_path)
    coord = CaptureCoordinator(store_)
    cap = coord.start(host="test", adapter="pytest")
    policy = json.loads(store_.list_captures()[0]["redaction_policy"])
    assert policy["enabled"] is True
    assert policy["pseudonymized"] is True
    assert "jsonl_spool" in policy["surfaces"]
    assert store_.list_captures()[0]["capture_id"] == cap
