"""Offline tests for evals. A scripted model plays the agent, so the tests
show both a task that was really done and one that was only claimed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from nono.evals import Case, CaseResult, check, load_case, load_cases, report, run_case, run_suite
from nono.model import Completion, ModelError, ToolCall
from nono.trace import read_trace


class ScriptedModel:
    def __init__(self, script: list):
        self.script = list(script)
        self.calls: list[list[dict]] = []

    def complete(self, messages, tools, on_text=None):
        self.calls.append(list(messages))
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


CREATE = Case(name="create-file", prompt="Create hello.txt with the line: hello nono",
              checks=[{"type": "file_equals", "path": "hello.txt", "text": "hello nono"}])


def test_a_case_passes_when_the_agent_really_did_the_task():
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "write_file", {"path": "hello.txt", "content": "hello nono\n"})]),
        Completion(text="Done."),
    ])
    result = run_case(CREATE, model)
    assert result.passed
    assert (result.steps, result.tool_calls) == (2, 1)


def test_a_case_fails_when_the_agent_only_says_it_is_done():
    model = ScriptedModel([Completion(text="Done! I created hello.txt with the line.")])
    result = run_case(CREATE, model)
    assert not result.passed
    assert result.failures == ["hello.txt does not exist"]


def test_the_agent_works_in_a_fresh_folder_that_holds_the_case_files():
    case = Case(name="read", prompt="What is in a.txt?", files={"sub/a.txt": "plum"},
                checks=[{"type": "reply_contains", "text": "PLUM"}])
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "read_file", {"path": "sub/a.txt"})]),
        Completion(text="It says plum."),
    ])
    assert run_case(case, model).passed
    assert model.calls[1][-1]["content"] == "plum"       # the tool really read the file
    assert not Path("sub/a.txt").exists()                # and not in this repository


def test_commands_are_denied_during_an_eval():
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "run_command", {"command": "echo hi"})]),
        Completion(text="I could not run it."),
    ])
    run_case(CREATE, model)
    assert model.calls[1][-1]["content"].startswith("Denied: run_command is not allowed")


def test_a_failing_model_call_fails_the_case_and_not_the_run():
    result = run_case(CREATE, ScriptedModel([ModelError("HTTP 500")]))
    assert result.failures == ["the model call failed: HTTP 500"]


# ---- the checks

def test_file_checks(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
    assert check({"type": "file_exists", "path": "a.txt"}, tmp_path, "") is None
    assert check({"type": "file_exists", "path": "b.txt"}, tmp_path, "") == "b.txt does not exist"
    assert check({"type": "file_contains", "path": "a.txt", "text": "two"}, tmp_path, "") is None
    assert "does not contain" in check({"type": "file_contains", "path": "a.txt", "text": "six"}, tmp_path, "")
    assert check({"type": "file_lacks", "path": "a.txt", "text": "six"}, tmp_path, "") is None
    assert "still contains" in check({"type": "file_lacks", "path": "a.txt", "text": "one"}, tmp_path, "")
    assert check({"type": "file_equals", "path": "a.txt", "text": "one\ntwo"}, tmp_path, "") is None
    assert "is not exactly" in check({"type": "file_equals", "path": "a.txt", "text": "one"}, tmp_path, "")


def test_a_check_cannot_look_outside_the_folder(tmp_path):
    assert "outside the working directory" in check(
        {"type": "file_exists", "path": "../x"}, tmp_path, "")


def test_command_check_runs_in_the_folder(tmp_path):
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    good = {"type": "command_succeeds", "command": '{python} -c "import calc; assert calc.add(2, 3) == 5"'}
    bad = {"type": "command_succeeds", "command": '{python} -c "import calc; assert calc.add(2, 3) == 6"'}
    assert check(good, tmp_path, "") is None
    assert "did not succeed" in check(bad, tmp_path, "")


def test_an_unknown_check_type_fails_instead_of_passing(tmp_path):
    assert check({"type": "looks_good"}, tmp_path, "") == "unknown check type 'looks_good'"


# ---- cases on disk, and the report

def test_a_case_is_loaded_from_json(tmp_path):
    (tmp_path / "b-case.json").write_text(json.dumps({
        "prompt": "do it", "files": {"a.txt": "x"}, "max_steps": 4,
        "checks": [{"type": "file_exists", "path": "a.txt"}]}), encoding="utf-8")
    case = load_case(tmp_path / "b-case.json")
    assert (case.name, case.prompt, case.files, case.max_steps) == ("b-case", "do it", {"a.txt": "x"}, 4)


def test_a_case_without_checks_is_rejected(tmp_path):
    (tmp_path / "empty.json").write_text(json.dumps({"prompt": "do it"}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_case(tmp_path / "empty.json")


def test_the_cases_shipped_with_this_repository_load():
    names = [case.name for case in load_cases("evals")]
    assert "create-file" in names and len(names) >= 5


def test_the_report_lists_each_case_and_the_pass_rate():
    text = report([CaseResult("create-file", [], steps=2, tool_calls=1),
                   CaseResult("fix-bug", ["calc.py does not contain 'a + b'"], steps=10, tool_calls=9)])
    assert "PASS  create-file  2 steps, 1 tool calls" in text
    assert "FAIL  fix-bug      10 steps, 9 tool calls" in text
    assert "      - calc.py does not contain 'a + b'" in text
    assert text.endswith("1 of 2 passed (50%)")


def test_a_suite_runs_every_case_and_can_write_a_trace_for_each(tmp_path):
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "write_file", {"path": "hello.txt", "content": "hello nono"})]),
        Completion(text="Done."),
        Completion(text="Done."),                         # the second run only claims it
    ])
    second = Case(name="again", prompt=CREATE.prompt, checks=CREATE.checks)
    results = run_suite([CREATE, second], model, traces=tmp_path)
    assert [result.passed for result in results] == [True, False]
    kinds = [event["kind"] for event in read_trace(tmp_path / "create-file.jsonl")]
    assert kinds == ["user", "model", "tool", "model"]
    assert [event["kind"] for event in read_trace(tmp_path / "again.jsonl")] == ["user", "model"]
