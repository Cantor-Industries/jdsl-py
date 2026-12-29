"""Contract tests for the public trajectory diagnostic. Never execute logged tools."""

from types import SimpleNamespace

import pytest

from jdsl_harness.eval.external_trajectories import call_counts


def test_call_pairs_are_checked_by_identity():
    def event(kind, key):
        return SimpleNamespace(kind="tool.call." + kind, event_id=key, parent_event_id=key)

    rows = [event("started", "a"), event("started", "b"), event("failed", "b"), event("proposed", "c")]
    assert call_counts(rows) == dict(started=2, completed=0, failed=1, incomplete=1, proposed=1)
    with pytest.raises(ValueError):
        call_counts(rows + [event("completed", "b")])
    with pytest.raises(ValueError):
        call_counts([event("completed", "ghost")])


def test_match_requires_actual_file_and_same_episode():
    from jdsl_harness.eval.external_trajectories import gre

    def step(name, path=None):
        return SimpleNamespace(host_tool=name, arguments={"file_path": path})

    assert gre([step("Grep"), step("Read", "a"), step("Edit", "a")]) == (True, True)
    assert gre([step("Grep"), step("Read"), step("Edit")]) == (True, False)
    assert gre([step("Grep"), step("Read", "a")]) == (False, False)
    assert gre([step("Edit", "a")]) == (False, False)


def test_agentlogs_call_identity_and_missing_results():
    from jdsl_harness.eval.agentlogs import extract

    calls = [dict(id=name, function_name="read", function_arguments='{"id":1}') for name in ("a", "b")]
    rows = [
        dict(entry_index=0, parsed=True, data=dict(choices=[dict(message=dict(tool_calls=calls))])),
        dict(entry_index=1, parsed=True, data=dict(role="tool", tool_call_id="b", content="ok")),
    ]
    events, stats = extract(rows)
    assert [e["id"] for e in events] == ["a", "b"]
    assert events[1]["output"] == "ok" and "output" not in events[0]
    assert stats["missing"] == 1
    rows.append(dict(rows[1], entry_index=2))
    with pytest.raises(ValueError, match="duplicate"):
        extract(rows)


def test_agentlogs_repeated_and_late_announcements_are_not_fresh_decisions():
    from jdsl_harness.eval.agentlogs import extract

    def row(index, value):
        tool = dict(id="id1", function_name="view", function_arguments=value)
        return dict(entry_index=index, parsed=True, data={"choices": [{"delta": {"tool_calls": [tool]}}]})

    rows = [
        dict(entry_index=0, parsed=True, data=dict(role="tool", tool_call_id="id1", content="x")),
        row(1, "{}"),
        row(2, "{}"),
        row(3, '{"bad":true}'),
    ]
    calls, stats = extract(rows)
    assert len(calls) == 1 and stats["repeated"] == 1 and stats["ambiguous_ids"] == 1
    assert stats["out_of_order"] == 1 and calls[0]["end"] == 0


def test_only_observed_sequential_calls_count():
    from jdsl_harness.eval.agentlogs import windows

    rows = [dict(start=i, end=i + 1, arguments={}, agent=None, tool="lookup", output=["ok"]) for i in range(0, 6, 2)]
    assert len(list(windows(rows))) == 1
    for change in ({"agent": "different"}, {"end": 4}, {"output": None}, {"conflicts": [1]}, {"end": 1}):
        assert not list(windows([rows[0], dict(rows[1], **change), rows[2]]))


def test_finqa_table_selection_has_no_answer_access():
    from jdsl_harness.eval.finqa_probe import select

    table = [["revenue", "2017", "2016"], ["sales", "$ 120", "100"]]
    assert select("percent change in sales from 2016 to 2017", table) == dict(left=120, right=100, divisor=100)
    assert select("percent change", table) is None
    assert select("percent change from 2016 to 2017", []) is None


def test_finqa_strict_program_and_issuer_split():
    from jdsl_harness.eval.finqa_probe import TARGET, training

    program = "subtract(5, 3), divide(#0, 3)"
    assert TARGET.fullmatch(program)
    assert not TARGET.fullmatch(program + ", multiply(#1, const_100)")
    assert training({"id": "issuer/2014/a"}) == training({"id": "issuer/2019/b"})


def test_atif_tool_projection_roundtrip(tmp_path):
    import json

    from jdsl_harness.eval.agentlogs import records, validate_atif

    pytest.importorskip("atif")
    first = dict(
        tool="read",
        arguments=dict(path="sample"),
        id="r",
        start=0,
        end=1,
        output=[{"type": "text", "text": "untrusted data"}],
    )
    pending = dict(tool="view", arguments={}, id="v", start=2)
    calls = [first, pending]
    path = tmp_path / "tools.atif.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records("test", calls)))
    counts = validate_atif(path, calls)
    assert counts == dict(graded=0, started=2, incomplete=1, completed=1, failed=0, proposed=0)


def test_split_counts_sessions_once_and_never_ranks_by_confirmation():
    from jdsl_harness.eval.trajectory_reuse import rank

    training = [["a", "b", "c"], 9]
    held = [["x", "y", "z"], 10]
    rows = [dict(index=i, session=str(i), patterns=[]) for i in range(1000)]
    for i in (0, 1, 999):
        rows[i]["patterns"].append(training)
    for row in rows[800:]:
        row["patterns"].append(held)
    summary = rank(rows)
    assert summary["leading"] == [dict(tools=("a", "b", "c"), discovery=2, remaining=1)]
    assert summary["recurring_in_remaining"] == 1
    rows[-1]["session"] = "1"
    with pytest.raises(ValueError):
        rank(rows)


def test_no_swe_grade_from_metadata_or_unmatched_artifacts():
    from jdsl_harness.eval.swe_trajectory_probe import grade

    traj = {"info": {"submission": "patch"}}
    report = dict(
        resolved=True,
        patch_successfully_applied=True,
        tests_status={k: {"success": ["example"], "failure": []} for k in ("FAIL_TO_PASS", "PASS_TO_PASS")},
    )
    assert grade(traj, None, report, True) is None
    assert grade(traj, b"patch", None, True) is None
    assert grade(traj, b"patch", report, True) is True
    with pytest.raises(ValueError):
        grade(traj, b"different", report, True)
    with pytest.raises(ValueError):
        grade(traj, b"patch", report, False)
    report["tests_status"]["FAIL_TO_PASS"]["failure"].append("no")
    with pytest.raises(ValueError):
        grade(traj, b"patch", report, True)


def test_unverified_finqa_package_never_runs(tmp_path):
    import hashlib
    import json

    from jdsl_harness.eval import finqa_probe as fin

    (tmp_path / "slot.json").write_text(json.dumps({"artifact": None}))
    (tmp_path / "A8.jdsl").write_bytes(b"rejected artifact is present")
    data = json.dumps(
        [dict(question="2016 to 2017 change in sales", table=[["sales", "2016", "2017"], ["sales", "12", "14"]])]
    )
    (tmp_path / "questions.json").write_text(data)
    (tmp_path / "plan.json").write_text(
        json.dumps(
            dict(
                questions=hashlib.sha256(data.encode()).hexdigest(),
                source=hashlib.sha256(fin.Path(fin.__file__).read_bytes()).hexdigest(),
            )
        )
    )
    fin.execute(tmp_path)
    row = json.loads((tmp_path / "predictions.jsonl").read_text())
    assert row["request"] and not row["operations"] and row["prediction"] is None
    assert row["error"] == "construction_failure"
    with pytest.raises(FileExistsError):
        fin.execute(tmp_path)


def test_source_tamper_fails_before_import(tmp_path):
    from jdsl_harness.eval.external_sources import COMMONS, checked_files

    (tmp_path / "manifest.json").write_text("{}")
    with pytest.raises(ValueError, match="inventory"):
        checked_files(COMMONS, tmp_path)
