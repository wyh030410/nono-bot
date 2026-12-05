"""Offline tests for sessions: saving a conversation and reading it back."""

from __future__ import annotations

import json
import os
from datetime import datetime

from nono.loop import run_loop
from nono.model import Completion, ToolCall
from nono.session import INTERRUPTED, Session, repair
from nono.tools import Tool, ToolRegistry


class ScriptedModel:
    def __init__(self, script: list[Completion]):
        self.script = list(script)

    def complete(self, messages, tools):
        return self.script.pop(0)


def echo_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(Tool(name="echo", description="Return the text unchanged",
                           parameters={"type": "object", "properties": {"text": {"type": "string"}}},
                           fn=lambda text: f"echo: {text}"))
    return registry


def call_message(*ids: str) -> dict:
    """An assistant message that asks for one echo call per id."""
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": "echo", "arguments": "{}"}}
        for call_id in ids]}


def test_messages_come_back_in_order(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    saved = [{"role": "user", "content": "你好"}, {"role": "assistant", "content": "hello"}]
    for message in saved:
        session.append(message)
    assert session.load() == saved


def test_file_holds_one_json_line_per_message(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    session.append({"role": "user", "content": "你好"})
    session.append({"role": "assistant", "content": "hello"})
    lines = (tmp_path / "s.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["message"] == {"role": "user", "content": "你好"}
    assert "time" in first
    assert "你好" in lines[0]            # readable text, not \u escapes


def test_new_session_writes_nothing_until_the_first_message(tmp_path):
    session = Session.create(tmp_path / "sessions", now=datetime(2026, 12, 5, 9, 0, 0))
    assert session.path.name.startswith("20261205-090000-")
    assert not session.path.exists()
    assert session.load() == []
    session.append({"role": "user", "content": "hi"})
    assert session.path.exists()


def test_a_line_cut_short_by_a_crash_is_skipped(tmp_path):
    path = tmp_path / "s.jsonl"
    session = Session(path)
    session.append({"role": "user", "content": "hi"})
    with path.open("a", encoding="utf-8") as file:
        file.write('{"time": "2026-12-05T09:00:00", "message": {"role": "assis')
    assert session.load() == [{"role": "user", "content": "hi"}]


def test_a_message_saved_after_a_cut_line_is_not_lost(tmp_path):
    path = tmp_path / "s.jsonl"
    session = Session(path)
    session.append({"role": "user", "content": "before"})
    with path.open("a", encoding="utf-8") as file:
        file.write('{"time": "2026-12-05T09:00:00", "message": {"role": "assis')   # no line break
    session.append({"role": "user", "content": "after"})
    # The new message starts on its own line, so only the cut line is lost.
    assert [m["content"] for m in session.load()] == ["before", "after"]


def test_latest_is_the_most_recently_used_session(tmp_path):
    assert Session.latest(tmp_path / "missing") is None
    old, new = Session(tmp_path / "a.jsonl"), Session(tmp_path / "b.jsonl")
    new.append({"role": "user", "content": "new"})
    old.append({"role": "user", "content": "old"})
    os.utime(new.path, (1000, 1000))
    os.utime(old.path, (2000, 2000))    # "old" was written to last
    assert Session.latest(tmp_path).path == old.path


def test_repair_answers_a_tool_call_that_never_finished():
    messages = [{"role": "user", "content": "go"}, call_message("a", "b"),
                {"role": "tool", "tool_call_id": "a", "content": "echo: 1"}]
    fixed = repair(messages)
    assert fixed[:3] == messages
    assert fixed[3] == {"role": "tool", "tool_call_id": "b", "content": INTERRUPTED}
    assert repair(fixed) == fixed       # repairing twice changes nothing


def test_repair_puts_the_placeholder_before_later_messages():
    messages = [call_message("a"), {"role": "user", "content": "are you there?"}]
    fixed = repair(messages)
    assert [m["role"] for m in fixed] == ["assistant", "tool", "user"]
    assert fixed[1]["tool_call_id"] == "a"


def test_repair_drops_a_result_whose_call_is_missing():
    messages = [{"role": "user", "content": "go"},
                {"role": "tool", "tool_call_id": "x", "content": "orphan"},
                {"role": "assistant", "content": "done"}]
    assert [m["role"] for m in repair(messages)] == ["user", "assistant"]


def test_repair_leaves_a_complete_conversation_alone():
    messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "go"},
                call_message("a"), {"role": "tool", "tool_call_id": "a", "content": "echo: 1"},
                {"role": "assistant", "content": "done"}]
    assert repair(messages) == messages


def test_a_whole_turn_is_saved_as_it_happens(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "echo", {"text": "abc"})]),
        Completion(text="done"),
    ])
    first = {"role": "user", "content": "go"}
    messages = [first]
    session.append(first)
    run_loop(model, messages, echo_registry(), record=session.append)
    # What is on disk is exactly what is in memory.
    assert session.load() == messages
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "assistant"]


def test_a_turn_interrupted_mid_tool_loads_as_a_valid_conversation(tmp_path):
    session = Session(tmp_path / "s.jsonl")

    def explode(text: str) -> str:
        raise KeyboardInterrupt

    registry = ToolRegistry()
    registry.register(Tool(name="echo", description="", parameters={"type": "object"}, fn=explode))
    model = ScriptedModel([Completion(tool_calls=[ToolCall("c1", "echo", {"text": "x"})])])
    first = {"role": "user", "content": "go"}
    session.append(first)
    try:
        run_loop(model, [first], registry, record=session.append)
    except KeyboardInterrupt:
        pass
    loaded = session.load()
    assert [m["role"] for m in loaded] == ["user", "assistant", "tool"]
    assert loaded[-1] == {"role": "tool", "tool_call_id": "c1", "content": INTERRUPTED}
