"""Offline tests for the terminal entry point."""

from __future__ import annotations

from nono import __version__
from nono.__main__ import chat, main, open_session
from nono.model import Completion, ModelError, ToolCall
from nono.prompt import IDENTITY
from nono.session import INTERRUPTED, Session
from nono.tools import Tool, ToolRegistry


class ScriptedModel:
    """Replays a script. An item that is an exception is raised instead of
    returned, to act out a failing or interrupted model call."""

    def __init__(self, script: list):
        self.script = list(script)
        self.calls: list[list[dict]] = []

    def complete(self, messages, tools):
        self.calls.append(list(messages))
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def keyboard(*lines: str):
    """A stand-in for input(): hands out the lines one by one, then acts as
    if the user closed the terminal."""
    pending = list(lines)

    def read(prompt: str) -> str:
        if not pending:
            raise EOFError
        return pending.pop(0)

    return read


def echo_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(Tool(name="echo", description="Return the text unchanged",
                           parameters={"type": "object", "properties": {"text": {"type": "string"}}},
                           fn=lambda text: f"echo: {text}"))
    return registry


def test_version_flag_prints_version_and_exits(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"nono {__version__}"


def test_open_session_starts_fresh_by_default(tmp_path):
    Session(tmp_path / "old.jsonl").append({"role": "user", "content": "earlier"})
    session, history, note = open_session(resume=False, directory=tmp_path)
    assert history == []
    assert session.path.name != "old.jsonl"
    assert str(session.path) in note


def test_open_session_resumes_the_latest_one(tmp_path):
    Session(tmp_path / "old.jsonl").append({"role": "user", "content": "earlier"})
    session, history, note = open_session(resume=True, directory=tmp_path)
    assert session.path.name == "old.jsonl"
    assert history == [{"role": "user", "content": "earlier"}]
    assert note.startswith("Resumed") and "1 messages" in note


def test_open_session_resume_with_nothing_saved_starts_fresh(tmp_path):
    session, history, note = open_session(resume=True, directory=tmp_path / "none")
    assert history == []
    assert note.startswith("No saved session here yet.")


def test_chat_saves_the_turn_and_shows_the_reply(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    model = ScriptedModel([Completion(text="hello")])
    shown: list[str] = []
    assert chat(model, echo_registry(), session, [], read=keyboard("hi"), write=shown.append) == 0
    assert "\nnono> hello" in shown
    assert session.load() == [{"role": "user", "content": "hi"},
                              {"role": "assistant", "content": "hello"}]


def test_chat_resumed_history_reaches_the_model_after_the_system_prompt(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    history = [{"role": "user", "content": "my name is Yuhui"},
               {"role": "assistant", "content": "noted"}]
    model = ScriptedModel([Completion(text="Yuhui")])
    chat(model, echo_registry(), session, history, read=keyboard("what is my name?"),
         write=lambda line: None)
    sent = model.calls[0]
    assert sent[0] == {"role": "system", "content": IDENTITY}
    assert sent[1:3] == history
    assert sent[3] == {"role": "user", "content": "what is my name?"}
    # The system prompt is rebuilt at every start and never written to the file.
    assert all(m["role"] != "system" for m in session.load())


def test_chat_sends_the_system_prompt_it_was_given(tmp_path):
    model = ScriptedModel([Completion(text="ok")])
    chat(model, echo_registry(), Session(tmp_path / "s.jsonl"), [], read=keyboard("hi"),
         write=lambda line: None, system="custom prompt")
    assert model.calls[0][0] == {"role": "system", "content": "custom prompt"}


def test_chat_keeps_going_after_a_model_error(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    model = ScriptedModel([ModelError("HTTP 500"), Completion(text="back")])
    shown: list[str] = []
    chat(model, echo_registry(), session, [], read=keyboard("one", "two"), write=shown.append)
    assert "Error: HTTP 500" in shown
    assert "\nnono> back" in shown
    # The first message was kept, so the model sees both on the second try.
    assert [m["content"] for m in model.calls[1] if m["role"] == "user"] == ["one", "two"]


def test_chat_ctrl_c_mid_turn_leaves_a_valid_conversation(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "echo", {"text": "x"})]),
        KeyboardInterrupt(),                 # Ctrl-C while waiting for the model
        Completion(text="still here"),
    ])
    shown: list[str] = []
    chat(model, echo_registry(), session, [], read=keyboard("go", "hello?"), write=shown.append)
    assert any("Interrupted" in line for line in shown)
    assert "\nnono> still here" in shown
    assert [m["role"] for m in session.load()] == ["user", "assistant", "tool", "user", "assistant"]


def test_chat_ctrl_c_during_a_tool_closes_the_open_call(tmp_path):
    session = Session(tmp_path / "s.jsonl")

    def stuck(text: str) -> str:
        raise KeyboardInterrupt

    registry = ToolRegistry()
    registry.register(Tool(name="echo", description="", parameters={"type": "object"}, fn=stuck))
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "echo", {"text": "x"})]),
        Completion(text="ok"),
    ])
    chat(model, registry, session, [], read=keyboard("go", "next"), write=lambda line: None)
    # What the model received on the next turn has a result for the open call...
    sent = model.calls[1]
    assert {"role": "tool", "tool_call_id": "c1", "content": INTERRUPTED} in sent
    # ...and reading the file back gives that same conversation.
    assert session.load() == sent[1:] + [{"role": "assistant", "content": "ok"}]


def test_chat_survives_a_bug_inside_the_harness(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    model = ScriptedModel([RuntimeError("a bug"), Completion(text="back")])
    shown: list[str] = []
    chat(model, echo_registry(), session, [], read=keyboard("one", "two"), write=shown.append)
    assert any("Error: something went wrong inside Nono (RuntimeError: a bug)" in line
               for line in shown)
    assert "\nnono> back" in shown


def test_a_long_argument_is_shown_on_one_short_line(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    long_text = "first line\n" + "x" * 5000
    model = ScriptedModel([Completion(tool_calls=[ToolCall("c1", "echo", {"text": long_text})]),
                           Completion(text="done")])
    shown: list[str] = []
    chat(model, echo_registry(), session, [], read=keyboard("go"), write=shown.append)
    assert "  · echo text='first line'... (5011 characters)" in shown
