"""Offline tests for slash commands."""

from __future__ import annotations

from nono.__main__ import chat
from nono.commands import COMMANDS
from nono.context import SUMMARY_HEADER, ContextManager
from nono.model import Completion, ModelError
from nono.permissions import Permissions
from nono.session import Session
from nono.tools import default_tools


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


def keyboard(*lines: str):
    pending = list(lines)

    def read(prompt: str) -> str:
        if not pending:
            raise EOFError
        return pending.pop(0)

    return read


def run_chat(tmp_path, script: list, *typed: str, budget: int = 1_000_000):
    model = ScriptedModel(script)
    shown: list[str] = []
    session = Session(tmp_path / "sessions" / "first.jsonl")
    chat(model, default_tools(tmp_path, Permissions()), session, [], read=keyboard(*typed),
         write=shown.append, system="rules",
         context=ContextManager(model, budget=budget, keep_recent=2))
    return model, shown, session


def test_a_command_is_not_sent_to_the_model_or_saved(tmp_path):
    model, shown, session = run_chat(tmp_path, [], "/help")
    assert model.calls == []
    assert session.load() == []
    assert not session.path.exists()


def test_help_lists_every_command(tmp_path):
    _, shown, _ = run_chat(tmp_path, [], "/help")
    text = "\n".join(shown)
    assert all(f"/{name}" in text for name in COMMANDS)


def test_an_unknown_command_points_to_help(tmp_path):
    _, shown, _ = run_chat(tmp_path, [], "/nope now")
    assert "There is no command /nope. Type /help for the list." in shown


def test_tools_shows_which_tools_ask_first(tmp_path):
    _, shown, _ = run_chat(tmp_path, [], "/tools")
    text = "\n".join(shown)
    assert "read_file    runs without asking" in text
    assert "write_file   asks first" in text


def test_exit_ends_the_chat(tmp_path):
    model, _, _ = run_chat(tmp_path, [Completion(text="never asked")], "/exit", "hello")
    assert model.calls == []


def test_clear_starts_a_new_session_file_and_forgets_the_conversation(tmp_path):
    model, shown, first = run_chat(
        tmp_path, [Completion(text="noted"), Completion(text="I do not know")],
        "my name is Yuhui", "/clear", "what is my name?")
    # The model's second call holds the system prompt and the new question only.
    assert model.calls[1] == [{"role": "system", "content": "rules"},
                              {"role": "user", "content": "what is my name?"}]
    # The first file keeps the first conversation; the second one is separate.
    assert [m["content"] for m in first.load()] == ["my name is Yuhui", "noted"]
    files = sorted((tmp_path / "sessions").glob("*.jsonl"))
    assert len(files) == 2
    other = next(file for file in files if file != first.path)
    assert [m["content"] for m in Session(other).load()] == ["what is my name?", "I do not know"]


def test_compact_summarizes_now_and_saves_it(tmp_path):
    script = [Completion(text="one"), Completion(text="two"), Completion(text="the summary")]
    model, shown, session = run_chat(tmp_path, script, "first", "second", "/compact")
    assert any(line.startswith("Summarized the older part") for line in shown)
    loaded = session.load()
    assert loaded[0]["content"] == f"{SUMMARY_HEADER}\n\nthe summary"
    assert [m["content"] for m in loaded[1:]] == ["second", "two"]


def test_compact_with_too_little_to_summarize_says_so(tmp_path):
    model, shown, _ = run_chat(tmp_path, [], "/compact")
    assert "There is too little to summarize yet." in shown
    assert model.calls == []


def test_compact_reports_a_model_error_and_keeps_the_conversation(tmp_path):
    script = [Completion(text="one"), Completion(text="two"), ModelError("HTTP 500"),
              Completion(text="three")]
    model, shown, session = run_chat(tmp_path, script, "first", "second", "/compact", "third")
    assert "Error: HTTP 500" in shown
    assert [m["content"] for m in session.load()] == ["first", "one", "second", "two", "third", "three"]


def test_compact_with_an_empty_summary_keeps_the_conversation(tmp_path):
    script = [Completion(text="one"), Completion(text="two"), Completion(text=""),
              Completion(text="three")]
    model, shown, session = run_chat(tmp_path, script, "first", "second", "/compact", "third")
    assert "Error: the summary came back empty, so the conversation was kept as it was" in shown
    assert [m["content"] for m in session.load()] == ["first", "one", "second", "two", "third", "three"]
