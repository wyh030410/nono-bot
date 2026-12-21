"""Offline tests for streaming: reading an event stream, and showing it."""

from __future__ import annotations

import json

import pytest

from nono.__main__ import chat
from nono.loop import run_loop
from nono.model import Completion, ModelError, ToolCall, iter_sse, read_stream
from nono.session import Session
from nono.tools import Tool, ToolRegistry


def event(delta: dict) -> bytes:
    """One line of an event stream, as the service sends it."""
    return b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode("utf-8") + b"\n"


DONE = b"data: [DONE]\n"


def test_iter_sse_yields_the_json_of_each_data_line():
    lines = [b": keep-alive\n", b"\n", b'data: {"a": 1}\n', b"\n", b"event: ping\n",
             b'data: {"a": 2}\n', DONE, b'data: {"a": 3}\n']
    assert list(iter_sse(lines)) == [{"a": 1}, {"a": 2}]     # nothing after [DONE]


def test_iter_sse_skips_a_line_it_cannot_read():
    assert list(iter_sse([b"data: {broken\n", b'data: {"ok": true}\n'])) == [{"ok": True}]


def test_text_pieces_are_handed_over_as_they_arrive_and_joined():
    pieces: list[str] = []
    lines = [event({"role": "assistant", "content": ""}), event({"content": "Hel"}),
             event({"content": "lo"}), event({}), DONE]
    completion = read_stream(lines, pieces.append)
    assert pieces == ["Hel", "lo"]
    assert completion == Completion(text="Hello")


def test_a_tool_call_is_joined_from_its_fragments():
    lines = [
        event({"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": ""}}]}),
        event({"tool_calls": [{"index": 0, "function": {"arguments": '{"pa'}}]}),
        event({"tool_calls": [{"index": 0, "function": {"arguments": 'th": "a.txt"}'}}]}),
        DONE,
    ]
    completion = read_stream(lines, lambda piece: None)
    assert completion.tool_calls == [ToolCall(id="c1", name="read_file", args={"path": "a.txt"})]


def test_two_tool_calls_in_one_stream_are_kept_apart_by_index():
    lines = [
        event({"tool_calls": [{"index": 0, "id": "a", "function": {"name": "one", "arguments": "{}"}}]}),
        event({"tool_calls": [{"index": 1, "id": "b", "function": {"name": "two", "arguments": '{"x"'}}]}),
        event({"tool_calls": [{"index": 1, "function": {"arguments": ": 2}"}}]}),
        DONE,
    ]
    calls = read_stream(lines, lambda piece: None).tool_calls
    assert calls == [ToolCall("a", "one", {}), ToolCall("b", "two", {"x": 2})]


def test_an_error_inside_the_stream_is_raised():
    with pytest.raises(ModelError):
        read_stream([b'data: {"error": {"message": "overloaded"}}\n'], lambda piece: None)


# ---- the loop and the terminal

class StreamingModel:
    """Replays a script. When asked to stream, it hands each reply's text
    over two characters at a time, like a real stream would."""

    def __init__(self, script: list[Completion]):
        self.script = list(script)
        self.streamed: list[bool] = []

    def complete(self, messages, tools, on_text=None):
        completion = self.script.pop(0)
        self.streamed.append(on_text is not None)
        if on_text is not None:
            for start in range(0, len(completion.text), 2):
                on_text(completion.text[start:start + 2])
        return completion


def echo_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(Tool(name="echo", description="", parameters={"type": "object"},
                           fn=lambda text: f"echo: {text}"))
    return registry


def keyboard(*lines: str):
    pending = list(lines)

    def read(prompt: str) -> str:
        if not pending:
            raise EOFError
        return pending.pop(0)

    return read


def test_the_loop_streams_only_when_asked():
    model = StreamingModel([Completion(text="hello"), Completion(text="hello")])
    pieces: list[str] = []
    run_loop(model, [{"role": "user", "content": "hi"}], echo_registry(), on_text=pieces.append)
    run_loop(model, [{"role": "user", "content": "hi"}], echo_registry())
    assert model.streamed == [True, False]
    assert "".join(pieces) == "hello"


def run_chat(tmp_path, model, *typed: str, stream: bool = True) -> tuple[str, Session]:
    """Run a chat and return everything that reached the screen, in order."""
    screen: list[str] = []
    session = Session(tmp_path / "s.jsonl")
    chat(model, echo_registry(), session, [], read=keyboard(*typed),
         write=lambda line: screen.append(line + "\n"),
         stream=screen.append if stream else None)
    return "".join(screen), session


def test_a_streamed_reply_is_shown_once_piece_by_piece(tmp_path):
    screen, session = run_chat(tmp_path, StreamingModel([Completion(text="hello")]), "hi")
    assert "\nnono> hello\n" in screen
    assert screen.count("hello") == 1             # not printed a second time at the end
    assert session.load()[-1] == {"role": "assistant", "content": "hello"}   # saved whole


def test_text_before_a_tool_call_gets_its_own_line(tmp_path):
    model = StreamingModel([
        Completion(text="Let me look.", tool_calls=[ToolCall("c1", "echo", {"text": "x"})]),
        Completion(text="Done."),
    ])
    screen, _ = run_chat(tmp_path, model, "go")
    assert screen.index("nono> Let me look.\n") < screen.index("· echo") < screen.index("nono> Done.\n")


def test_without_streaming_the_reply_is_shown_when_complete(tmp_path):
    model = StreamingModel([Completion(text="hello")])
    screen, _ = run_chat(tmp_path, model, "hi", stream=False)
    assert model.streamed == [False]
    assert "\nnono> hello\n" in screen


def test_a_reply_without_text_still_shows_a_line(tmp_path):
    screen, _ = run_chat(tmp_path, StreamingModel([Completion(text="")]), "hi")
    assert "nono> (no reply)\n" in screen
