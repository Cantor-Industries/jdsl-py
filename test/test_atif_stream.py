"""The native event writer also works on the Python 3.11 installation without the ATIF SDK."""

import json
import sys

import pytest

from jdsl import act, ref, root, seq
from jdsl_harness.atif import AtifError, AtifEventWriter, read_atif


def test_runtime_stream_without_sdk(tmp_path, monkeypatch):
    def echo(value: str):
        return value

    monkeypatch.setitem(sys.modules, "atif", None)
    path = tmp_path / "direct.atif-e.jsonl"
    skill = root("check").do(seq(act(echo, value=ref("query"))))
    with AtifEventWriter(path) as sink:
        skill.run(trace_sink=sink, query="café")
    header, *records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert header["meta"]["schema_version"] == "ATIF-v2.0"
    assert header["meta"]["document_type"] == "events"
    events = [r["event"] for r in records if r["type"] == "event"]
    (start,) = [e for e in events if "step" in e]
    (result,) = [e["action"] for e in events if "action" in e]
    assert start["step"]["actions"][0]["arguments"] == {"value": "café"}
    assert result["action_id"] == start["event_id"]
    assert result["output"] == [{"text": "café"}]
    assert events[-1]["trajectory"]["status"] == "completed"
    with pytest.raises(AtifError, match="Python 3.12"):
        read_atif(path)
