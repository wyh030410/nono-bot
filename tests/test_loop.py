"""Offline tests for the loop: no network, no cost, the same result every run.

ScriptedModel is a fake model that replays replies from a script, one per
call. That makes it possible to test exactly what the loop does when the
model answers a certain way.
"""

from __future__ import annotations

from nono.loop import LIMIT_NOTE, run_loop
from nono.model import Completion, ToolCall, parse_completion
from nono.tools import Tool, ToolRegistry, default_tools


class ScriptedModel:
    def __init__(self, script: list[Completion]):
        self.script = list(script)
        self.calls: list[dict] = []   # what each call received

    def complete(self, messages, tools):
        self.calls.append({"messages": list(messages), "tools": tools})
        return self.script.pop(0)


def echo_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(Tool(name="echo", description="Return the text unchanged",
                           parameters={"type": "object", "properties": {"text": {"type": "string"}}},
                           fn=lambda text: f"echo: {text}"))
    return registry


def test_plain_reply_ends_the_turn():
    model = ScriptedModel([Completion(text="hello")])
    messages = [{"role": "user", "content": "hi"}]
    result = run_loop(model, messages, echo_registry())
    assert result.reply == "hello"
    assert result.steps == 1
    assert messages[-1] == {"role": "assistant", "content": "hello"}


def test_tool_call_runs_and_result_goes_back_to_model():
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall(id="c1", name="echo", args={"text": "abc"})]),
        Completion(text="done"),
    ])
    messages = [{"role": "user", "content": "go"}]
    result = run_loop(model, messages, echo_registry())
    assert result.reply == "done"
    assert result.steps == 2
    # on its second call the model sees the tool result, with the matching id
    tool_message = model.calls[1]["messages"][-1]
    assert tool_message == {"role": "tool", "tool_call_id": "c1", "content": "echo: abc"}


def test_every_tool_call_gets_a_result():
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("a", "echo", {"text": "1"}),
                               ToolCall("b", "echo", {"text": "2"})]),
        Completion(text="ok"),
    ])
    messages = [{"role": "user", "content": "go"}]
    run_loop(model, messages, echo_registry())
    answered = [m["tool_call_id"] for m in messages if m["role"] == "tool"]
    assert answered == ["a", "b"]


def test_tool_error_is_text_not_a_crash():
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "no_such_tool", {})]),
        Completion(tool_calls=[ToolCall("c2", "echo", {"wrong": 1})]),
        Completion(text="never mind"),
    ])
    result = run_loop(model, [{"role": "user", "content": "go"}], echo_registry())
    assert result.reply == "never mind"
    assert result.tool_calls[0]["output"].startswith("Error: there is no tool named")
    assert result.tool_calls[1]["output"].startswith("Error: echo has no argument named wrong")


def test_step_limit_asks_once_more_without_tools():
    runaway = [Completion(tool_calls=[ToolCall(f"c{i}", "echo", {"text": "x"})]) for i in range(3)]
    model = ScriptedModel(runaway + [Completion(text="this is all I know")])
    messages = [{"role": "user", "content": "go"}]
    result = run_loop(model, messages, echo_registry(), max_steps=3)
    assert result.limit_reached
    assert result.reply == "this is all I know"
    last_call = model.calls[-1]
    assert last_call["tools"] == []                           # the last call gets no tools
    assert last_call["messages"][-1]["content"] == LIMIT_NOTE


def test_observer_sees_tool_events():
    seen = []
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "echo", {"text": "a"})]),
        Completion(text="done"),
    ])
    run_loop(model, [{"role": "user", "content": "go"}], echo_registry(),
             observer=lambda kind, event: seen.append(kind))
    assert seen == ["model", "tool_start", "tool", "model"]


def test_recorder_gets_every_message_the_loop_adds():
    recorded = []
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "echo", {"text": "a"})]),
        Completion(text="done"),
    ])
    messages = [{"role": "user", "content": "go"}]
    run_loop(model, messages, echo_registry(), record=recorded.append)
    # Everything after the user's own message came from the loop, in order.
    assert recorded == messages[1:]
    assert [m["role"] for m in recorded] == ["assistant", "tool", "assistant"]


def test_recorder_also_gets_the_step_limit_note():
    recorded = []
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "echo", {"text": "a"})]),
        Completion(text="that is all"),
    ])
    run_loop(model, [{"role": "user", "content": "go"}], echo_registry(),
             max_steps=1, record=recorded.append)
    assert [m["role"] for m in recorded] == ["assistant", "tool", "user", "assistant"]
    assert recorded[2]["content"] == LIMIT_NOTE


def test_builtin_tools_stay_inside_the_workdir(tmp_path):
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    tools = default_tools(tmp_path)
    assert tools.execute("read_file", {"path": "a.txt"}) == "hello"
    assert tools.execute("list_dir", {}) == "sub/\na.txt"
    assert "outside the working directory" in tools.execute("read_file", {"path": "../secret"})


def test_parse_completion_handles_bad_json_arguments():
    payload = {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "c1", "function": {"name": "echo", "arguments": "{not json"}}]}}]}
    completion = parse_completion(payload)
    assert completion.text == ""
    assert completion.tool_calls[0].args == {"_raw_arguments": "{not json"}
