"""Offline tests for permissions and for the two tools that change files."""

from __future__ import annotations

import pytest

from nono.__main__ import terminal_asker
from nono.loop import run_loop
from nono.model import Completion, ToolCall
from nono.permissions import Permissions, describe_call
from nono.tools import Tool, ToolRegistry, default_tools


class ScriptedModel:
    def __init__(self, script: list[Completion]):
        self.script = list(script)
        self.calls: list[list[dict]] = []

    def complete(self, messages, tools):
        self.calls.append(list(messages))
        return self.script.pop(0)


class Answers:
    """A stand-in for the person: answers each question from a list and
    remembers what it was asked."""

    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.asked: list[tuple[str, dict]] = []

    def __call__(self, tool, args) -> str:
        self.asked.append((tool.name, args))
        return self.answers.pop(0)


def registry(permissions: Permissions) -> tuple[ToolRegistry, list[str]]:
    """A registry with one tool that reads and one that changes things. The
    list records every call that really ran."""
    ran: list[str] = []
    tools = ToolRegistry(permissions)
    tools.register(Tool(name="look", description="", parameters={"type": "object"},
                        fn=lambda: ran.append("look") or "seen"))
    tools.register(Tool(name="change", description="", parameters={"type": "object"},
                        fn=lambda target="x": ran.append(f"change {target}") or "changed",
                        changes=True))
    return tools, ran


def test_a_tool_that_only_reads_runs_without_asking():
    person = Answers()
    tools, ran = registry(Permissions(ask=person))
    assert tools.execute("look", {}) == "seen"
    assert person.asked == []


def test_a_tool_that_changes_things_asks_first_and_runs_on_yes():
    person = Answers("yes")
    tools, ran = registry(Permissions(ask=person))
    assert tools.execute("change", {"target": "a"}) == "changed"
    assert person.asked == [("change", {"target": "a"})]
    assert ran == ["change a"]


def test_a_refused_call_does_not_run_and_the_model_is_told():
    tools, ran = registry(Permissions(ask=Answers("no")))
    output = tools.execute("change", {"target": "a"})
    assert output.startswith("Denied: the user refused")
    assert ran == []


def test_yes_covers_one_call_only():
    person = Answers("yes", "no")
    tools, ran = registry(Permissions(ask=person))
    tools.execute("change", {"target": "a"})
    tools.execute("change", {"target": "a"})   # the same call again: asked again
    assert len(person.asked) == 2
    assert ran == ["change a"]


def test_always_covers_the_same_exact_call_but_not_other_arguments():
    person = Answers("always", "no")
    tools, ran = registry(Permissions(ask=person))
    tools.execute("change", {"target": "a"})
    tools.execute("change", {"target": "a"})   # remembered: not asked again
    tools.execute("change", {"target": "b"})   # different arguments: asked, refused
    assert [args for name, args in person.asked] == [{"target": "a"}, {"target": "b"}]
    assert ran == ["change a", "change a"]


def test_with_nobody_to_ask_a_changing_tool_is_refused():
    tools, ran = registry(Permissions())
    assert "nobody to ask" in tools.execute("change", {})
    assert ran == []


def test_a_registry_without_permissions_is_safe_by_default():
    ran: list[str] = []
    tools = ToolRegistry()
    tools.register(Tool(name="change", description="", parameters={"type": "object"},
                        fn=lambda: ran.append("change") or "changed", changes=True))
    assert tools.execute("change", {}).startswith("Denied")
    assert ran == []


def test_a_rule_overrides_the_default_in_both_directions():
    person = Answers()
    tools, ran = registry(Permissions(rules={"look": "deny", "change": "allow"}, ask=person))
    assert tools.execute("look", {}).startswith("Denied: look is not allowed")
    assert tools.execute("change", {}) == "changed"
    assert person.asked == []


def test_an_unknown_rule_value_is_rejected():
    with pytest.raises(ValueError):
        Permissions(rules={"look": "maybe"})


def test_the_loop_hands_a_refusal_to_the_model_as_the_tool_result():
    tools, ran = registry(Permissions(ask=Answers("no")))
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "change", {"target": "a"})]),
        Completion(text="I will not do that then."),
    ])
    result = run_loop(model, [{"role": "user", "content": "go"}], tools)
    assert result.reply == "I will not do that then."
    refusal = model.calls[1][-1]
    assert refusal["role"] == "tool" and refusal["tool_call_id"] == "c1"
    assert refusal["content"].startswith("Denied")


# ---- the question shown in the terminal

def keyboard(*lines: str):
    pending = list(lines)

    def read(prompt: str) -> str:
        if not pending:
            raise EOFError
        return pending.pop(0)

    return read


def ask_in_terminal(*typed: str) -> tuple[str, list[str]]:
    shown: list[str] = []
    ask = terminal_asker(read=keyboard(*typed), write=shown.append)
    tool = Tool(name="write_file", description="", parameters={}, fn=lambda: "", changes=True)
    return ask(tool, {"path": "a.txt", "content": "one\ntwo"}), shown


def test_the_terminal_question_shows_the_exact_call():
    answer, shown = ask_in_terminal("y")
    assert answer == "yes"
    text = "\n".join(shown)
    assert "write_file" in text and "path: a.txt" in text and "| two" in text


def test_only_a_clear_yes_counts_as_yes():
    assert ask_in_terminal("a")[0] == "always"
    assert ask_in_terminal("")[0] == "no"
    assert ask_in_terminal("maybe")[0] == "no"
    assert ask_in_terminal()[0] == "no"      # the terminal was closed


def test_a_long_argument_is_cut_and_the_cut_is_stated():
    lines = describe_call({"content": "x" * 5000})
    assert lines[-1] == "  | ... (5000 characters in total)"


def test_a_line_break_at_the_end_is_not_reported_as_a_cut():
    assert describe_call({"content": "hi\n"}) == ["content: hi"]
    assert describe_call({"content": "one\ntwo\n"}) == ["content:", "  | one", "  | two"]


# ---- write_file and edit_file

def file_tools(tmp_path) -> ToolRegistry:
    return default_tools(tmp_path, Permissions(rules={"write_file": "allow", "edit_file": "allow"}))


def test_write_file_creates_a_file_and_its_folders(tmp_path):
    tools = file_tools(tmp_path)
    output = tools.execute("write_file", {"path": "notes/a.txt", "content": "hello\n"})
    assert output == "Created notes/a.txt (6 characters)."
    assert (tmp_path / "notes" / "a.txt").read_bytes() == b"hello\n"
    assert tools.execute("write_file", {"path": "notes/a.txt", "content": "x"}).startswith("Replaced")


def test_edit_file_replaces_text_that_appears_once(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one\ntwo\nthree\n")
    tools = file_tools(tmp_path)
    assert tools.execute("edit_file", {"path": "a.txt", "old": "two", "new": "2"}) == "Edited a.txt."
    assert (tmp_path / "a.txt").read_bytes() == b"one\n2\nthree\n"


def test_edit_file_refuses_text_that_is_missing_or_not_unique(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"same\nsame\n")
    tools = file_tools(tmp_path)
    assert "was not found" in tools.execute("edit_file", {"path": "a.txt", "old": "other", "new": "x"})
    assert "appears 2 times" in tools.execute("edit_file", {"path": "a.txt", "old": "same", "new": "x"})
    assert (tmp_path / "a.txt").read_bytes() == b"same\nsame\n"


def test_edit_file_keeps_windows_line_endings(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one\r\ntwo\r\n")
    tools = file_tools(tmp_path)
    tools.execute("edit_file", {"path": "a.txt", "old": "one\ntwo", "new": "1\n2"})
    assert (tmp_path / "a.txt").read_bytes() == b"1\r\n2\r\n"


def test_changing_tools_stay_inside_the_workdir(tmp_path):
    tools = file_tools(tmp_path)
    output = tools.execute("write_file", {"path": "../escape.txt", "content": "x"})
    assert "outside the working directory" in output
    assert not (tmp_path.parent / "escape.txt").exists()


def test_the_default_file_tools_ask_before_writing(tmp_path):
    person = Answers("no")
    tools = default_tools(tmp_path, Permissions(ask=person))
    assert tools.execute("write_file", {"path": "a.txt", "content": "x"}).startswith("Denied")
    assert person.asked == [("write_file", {"path": "a.txt", "content": "x"})]
    assert not (tmp_path / "a.txt").exists()


def test_a_call_is_summarized_on_one_line_for_the_running_display():
    from nono.permissions import summarize_call
    assert summarize_call({"path": "a.txt", "timeout": 5}) == "path='a.txt', timeout=5"
    assert summarize_call({"command": "y" * 80}) == f"command={'y' * 60!r}... (80 characters)"
