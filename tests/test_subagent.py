"""Offline tests for sub-agents: a fresh context that returns only its result."""

from __future__ import annotations

from nono.loop import run_loop
from nono.model import Completion, ModelError, ToolCall
from nono.permissions import Permissions
from nono.subagent import SUB_SYSTEM, delegate_tool
from nono.tools import Tool, ToolRegistry, default_tools


class ScriptedModel:
    """One script serves the main agent and the sub-agent, in the order the
    calls happen: main, then the sub-agent's calls, then main again."""

    def __init__(self, script: list):
        self.script = list(script)
        self.calls: list[dict] = []

    def complete(self, messages, tools, on_text=None):
        self.calls.append({"messages": list(messages),
                           "tools": [tool["function"]["name"] for tool in tools]})
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def tools_with_delegate(tmp_path, model, **options) -> ToolRegistry:
    tools = default_tools(tmp_path, Permissions(rules={"write_file": "allow"}))
    tools.register(delegate_tool(model, tools, **options))
    return tools


def delegating_script(*sub_agent_steps: Completion) -> list:
    return [Completion(tool_calls=[ToolCall("m1", "delegate", {"task": "Find the secret word."})]),
            *sub_agent_steps,
            Completion(text="The word is plum.")]


def test_the_sub_agent_starts_with_only_its_system_prompt_and_the_task(tmp_path):
    model = ScriptedModel(delegating_script(Completion(text="plum")))
    messages = [{"role": "system", "content": "main rules"},
                {"role": "user", "content": "my password is hunter2; now find the word"}]
    run_loop(model, messages, tools_with_delegate(tmp_path, model))
    sub_agent_saw = model.calls[1]["messages"]
    assert sub_agent_saw == [{"role": "system", "content": SUB_SYSTEM},
                             {"role": "user", "content": "Find the secret word."}]
    assert "hunter2" not in str(sub_agent_saw)       # nothing of the main conversation


def test_the_main_agent_gets_only_the_final_reply(tmp_path):
    (tmp_path / "notes.txt").write_text("a very long file about plums " * 50, encoding="utf-8")
    model = ScriptedModel(delegating_script(
        Completion(tool_calls=[ToolCall("s1", "read_file", {"path": "notes.txt"})]),
        Completion(text="The word is plum (notes.txt)."),
    ))
    messages = [{"role": "user", "content": "find the word"}]
    result = run_loop(model, messages, tools_with_delegate(tmp_path, model))
    assert result.reply == "The word is plum."
    # The main conversation: question, delegate call, one result, answer.
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "assistant"]
    assert messages[2] == {"role": "tool", "tool_call_id": "m1",
                           "content": "The word is plum (notes.txt)."}
    assert "a very long file" not in str(messages)   # the sub-agent's reading stayed behind


def test_the_sub_agent_has_only_tools_that_read_and_cannot_delegate(tmp_path):
    model = ScriptedModel(delegating_script(Completion(text="plum")))
    run_loop(model, [{"role": "user", "content": "go"}], tools_with_delegate(tmp_path, model))
    main_tools, sub_tools = model.calls[0]["tools"], model.calls[1]["tools"]
    assert {"write_file", "run_command", "delegate"} <= set(main_tools)
    assert sub_tools == ["read_file", "list_dir", "grep", "glob"]


def test_a_sub_agent_cannot_change_a_file_even_if_the_rules_would_allow_it(tmp_path):
    model = ScriptedModel(delegating_script(
        Completion(tool_calls=[ToolCall("s1", "write_file", {"path": "x.txt", "content": "x"})]),
        Completion(text="I could not write."),
    ))
    run_loop(model, [{"role": "user", "content": "go"}], tools_with_delegate(tmp_path, model))
    assert not (tmp_path / "x.txt").exists()
    assert "there is no tool named write_file" in str(model.calls[2]["messages"][-1])


def test_a_sub_agent_that_runs_out_of_steps_still_reports(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    reads = [Completion(tool_calls=[ToolCall(f"s{i}", "read_file", {"path": "a.txt"})]) for i in range(2)]
    model = ScriptedModel(delegating_script(*reads, Completion(text="Only partly done.")))
    messages = [{"role": "user", "content": "go"}]
    run_loop(model, messages, tools_with_delegate(tmp_path, model, max_steps=2))
    assert messages[2]["content"] == "Only partly done."
    assert model.calls[3]["tools"] == []             # the sub-agent's last call had no tools


def test_a_failing_sub_agent_is_an_error_result_not_a_crash(tmp_path):
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("m1", "delegate", {"task": "x"})]),
        ModelError("HTTP 500"),
        Completion(text="The sub-agent failed, so I looked myself."),
    ])
    messages = [{"role": "user", "content": "go"}]
    result = run_loop(model, messages, tools_with_delegate(tmp_path, model))
    assert result.reply.startswith("The sub-agent failed")
    assert messages[2]["content"].startswith("Error: delegate failed: ModelError")


def test_an_empty_reply_is_stated(tmp_path):
    model = ScriptedModel(delegating_script(Completion(text="  ")))
    messages = [{"role": "user", "content": "go"}]
    run_loop(model, messages, tools_with_delegate(tmp_path, model))
    assert messages[2]["content"] == "The sub-agent finished without a reply."


def test_the_sub_agent_can_be_watched(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    seen: list[str] = []
    model = ScriptedModel(delegating_script(
        Completion(tool_calls=[ToolCall("s1", "read_file", {"path": "a.txt"})]),
        Completion(text="plum"),
    ))
    tools = tools_with_delegate(tmp_path, model,
                                observer=lambda kind, event: seen.append(f"{kind}:{event.get('tool')}"))
    run_loop(model, [{"role": "user", "content": "go"}], tools)
    assert "tool_start:read_file" in seen


def test_read_only_keeps_the_tools_that_change_nothing():
    registry = ToolRegistry()
    for name, changes in (("look", False), ("change", True), ("other", False)):
        registry.register(Tool(name=name, description="", parameters={}, fn=lambda: "", changes=changes))
    names = [schema["function"]["name"] for schema in registry.read_only(exclude={"other"}).schemas()]
    assert names == ["look"]


def test_the_sub_agent_makes_room_in_its_own_conversation_only(tmp_path):
    (tmp_path / "notes.txt").write_text("plum\n", encoding="utf-8")
    model = ScriptedModel(delegating_script(
        Completion(tool_calls=[ToolCall("s1", "read_file", {"path": "notes.txt"})]),
        Completion(text="plum")))
    prepared: list[list[str]] = []
    tools = tools_with_delegate(
        tmp_path, model, prepare=lambda conversation: prepared.append(
            [m["role"] for m in conversation]))
    run_loop(model, [{"role": "user", "content": "find the word"}], tools)
    # Called before each of the sub-agent's two model calls, with the
    # sub-agent's conversation, never the main one.
    assert prepared == [["system", "user"], ["system", "user", "assistant", "tool"]]
