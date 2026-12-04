"""循环的离线测试：不联网、不花钱、每次结果都一样。

ScriptedModel 是一个假模型，按事先写好的剧本一条条回放回复。
这样就能精确地测"模型这样回答时，循环会怎么做"。
"""

from __future__ import annotations

from nono.loop import LIMIT_NOTE, run_loop
from nono.model import Completion, ToolCall, parse_completion
from nono.tools import Tool, ToolRegistry, default_tools


class ScriptedModel:
    def __init__(self, script: list[Completion]):
        self.script = list(script)
        self.calls: list[dict] = []   # 记下每次被调用时收到了什么

    def complete(self, messages, tools):
        self.calls.append({"messages": list(messages), "tools": tools})
        return self.script.pop(0)


def echo_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(Tool(name="echo", description="原样返回",
                           parameters={"type": "object", "properties": {"text": {"type": "string"}}},
                           fn=lambda text: f"echo: {text}"))
    return registry


def test_plain_reply_ends_the_turn():
    model = ScriptedModel([Completion(text="你好")])
    messages = [{"role": "user", "content": "hi"}]
    result = run_loop(model, messages, echo_registry())
    assert result.reply == "你好"
    assert result.steps == 1
    assert messages[-1] == {"role": "assistant", "content": "你好"}


def test_tool_call_runs_and_result_goes_back_to_model():
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall(id="c1", name="echo", args={"text": "abc"})]),
        Completion(text="完成"),
    ])
    messages = [{"role": "user", "content": "go"}]
    result = run_loop(model, messages, echo_registry())
    assert result.reply == "完成"
    assert result.steps == 2
    # 第二次问模型时，它能看到工具结果，并且编号对得上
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
        Completion(text="算了"),
    ])
    result = run_loop(model, [{"role": "user", "content": "go"}], echo_registry())
    assert result.reply == "算了"
    assert result.tool_calls[0]["output"].startswith("错误：没有叫")
    assert result.tool_calls[1]["output"].startswith("错误：echo 执行失败")


def test_step_limit_asks_once_more_without_tools():
    runaway = [Completion(tool_calls=[ToolCall(f"c{i}", "echo", {"text": "x"})]) for i in range(3)]
    model = ScriptedModel(runaway + [Completion(text="目前只知道这些")])
    messages = [{"role": "user", "content": "go"}]
    result = run_loop(model, messages, echo_registry(), max_steps=3)
    assert result.limit_reached
    assert result.reply == "目前只知道这些"
    last_call = model.calls[-1]
    assert last_call["tools"] == []                           # 最后一次不给工具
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


def test_builtin_tools_stay_inside_the_workdir(tmp_path):
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    tools = default_tools(tmp_path)
    assert tools.execute("read_file", {"path": "a.txt"}) == "hello"
    assert tools.execute("list_dir", {}) == "sub/\na.txt"
    assert "工作目录之外" in tools.execute("read_file", {"path": "../secret"})


def test_parse_completion_handles_bad_json_arguments():
    payload = {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "c1", "function": {"name": "echo", "arguments": "{not json"}}]}}]}
    completion = parse_completion(payload)
    assert completion.text == ""
    assert completion.tool_calls[0].args == {"_raw_arguments": "{not json"}
