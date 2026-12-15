"""Offline tests for tracing."""

from __future__ import annotations

from nono.__main__ import chat
from nono.loop import run_loop
from nono.model import Completion, ToolCall
from nono.session import Session
from nono.tools import Tool, ToolRegistry
from nono.trace import Tracer, format_summary, main, read_trace, summarize


class ScriptedModel:
    def __init__(self, script: list[Completion]):
        self.script = list(script)

    def complete(self, messages, tools, on_text=None):
        return self.script.pop(0)


class Clock:
    """A clock that moves only when told to, so durations are exact."""

    def __init__(self):
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def registry(clock: Clock | None = None) -> ToolRegistry:
    def echo(text: str) -> str:
        if clock is not None:
            clock.now += 0.25            # the tool "takes" a quarter of a second
        return f"echo: {text}"

    tools = ToolRegistry()
    tools.register(Tool(name="echo", description="", parameters={"type": "object"}, fn=echo))
    return tools


def one_tool_turn() -> list[Completion]:
    return [Completion(tool_calls=[ToolCall("c1", "echo", {"text": "a"})]), Completion(text="done")]


def test_every_model_call_and_tool_call_becomes_one_line(tmp_path):
    tracer = Tracer(tmp_path / "t.jsonl")
    run_loop(ScriptedModel(one_tool_turn()), [{"role": "user", "content": "go"}], registry(),
             observer=tracer)
    events = read_trace(tracer.path)
    assert [event["kind"] for event in events] == ["model", "tool", "model"]
    assert events[1]["tool"] == "echo" and events[1]["args"] == {"text": "a"}
    assert events[1]["output"] == "echo: a"
    assert events[2]["text"] == "done"


def test_a_tool_event_measures_the_tool_alone(tmp_path):
    clock = Clock()
    tracer = Tracer(tmp_path / "t.jsonl", clock=clock)
    run_loop(ScriptedModel(one_tool_turn()), [{"role": "user", "content": "go"}], registry(clock),
             observer=tracer)
    assert read_trace(tracer.path)[1]["ms"] == 250


def test_a_long_output_is_cut_in_the_trace(tmp_path):
    tracer = Tracer(tmp_path / "t.jsonl")
    tracer("tool", {"tool": "read_file", "args": {}, "output": "x" * 9000})
    output = read_trace(tracer.path)[0]["output"]
    assert len(output) < 2100 and output.endswith("[... 9000 characters in total]")


def test_a_sub_agent_writes_to_the_same_trace_with_a_prefix(tmp_path):
    tracer = Tracer(tmp_path / "t.jsonl")
    sub = tracer.prefixed("sub")
    sub("tool_start", {"tool": "grep", "args": {}})
    sub("tool", {"tool": "grep", "args": {}, "output": "No matches."})
    assert [event["kind"] for event in read_trace(tracer.path)] == ["sub.tool"]


def test_chat_traces_the_user_turn_and_the_loop(tmp_path):
    tracer = Tracer(tmp_path / "t.jsonl")
    typed = ["go"]

    def read(prompt: str) -> str:
        if not typed:
            raise EOFError
        return typed.pop(0)

    chat(ScriptedModel(one_tool_turn()), registry(), Session(tmp_path / "s.jsonl"), [],
         read=read, write=lambda line: None, trace=tracer)
    events = read_trace(tracer.path)
    assert [event["kind"] for event in events] == ["user", "model", "tool", "model"]
    assert events[0]["text"] == "go"


def test_the_summary_counts_calls_time_and_failures():
    events = [
        {"kind": "user", "ms": 0},
        {"kind": "model", "ms": 2000},
        {"kind": "tool", "ms": 30, "tool": "grep", "output": "a.py:1: x"},
        {"kind": "tool", "ms": 20, "tool": "write_file", "output": "Denied: the user refused"},
        {"kind": "sub.tool", "ms": 50, "tool": "grep", "output": "Error: grep failed"},
        {"kind": "model", "ms": 1000},
    ]
    summary = summarize(events)
    assert summary == {"turns": 1, "model_calls": 2, "model_ms": 3000, "tool_calls": 3,
                       "tool_ms": 100, "tool_failures": 2, "by_tool": {"grep": 2, "write_file": 1}}
    text = format_summary(summary)
    assert "model calls:  2  (3.0 s)" in text and "2 failed or refused" in text


def test_a_broken_line_in_a_trace_is_skipped(tmp_path):
    path = tmp_path / "t.jsonl"
    path.write_text('{"kind": "user", "ms": 0}\n{broken\n', encoding="utf-8")
    assert read_trace(path) == [{"kind": "user", "ms": 0}]


def test_the_trace_command_prints_a_summary(tmp_path, capsys):
    tracer = Tracer(tmp_path / "t.jsonl")
    run_loop(ScriptedModel(one_tool_turn()), [{"role": "user", "content": "go"}], registry(),
             observer=tracer)
    assert main([str(tracer.path)]) == 0
    assert "tool calls:   1" in capsys.readouterr().out
    assert main([str(tmp_path / "missing.jsonl")]) == 1
    assert main([]) == 2
