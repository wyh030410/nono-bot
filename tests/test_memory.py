"""Offline tests for memory: facts that outlive a session."""

from __future__ import annotations

from datetime import date

from nono.__main__ import chat
from nono.memory import Memory, MemoryStore, memory_tools
from nono.model import Completion, ToolCall
from nono.permissions import Permissions
from nono.prompt import build_system_prompt
from nono.session import Session
from nono.tools import ToolRegistry

DAY = date(2026, 12, 27)


def registry(store: MemoryStore, permissions: Permissions | None = None) -> ToolRegistry:
    tools = ToolRegistry(permissions or Permissions(rules={"remember": "allow", "forget": "allow"}))
    for tool in memory_tools(store):
        tools.register(tool)
    return tools


def test_a_saved_memory_can_be_read_back(tmp_path):
    store = MemoryStore(tmp_path)
    assert store.save(Memory("test-command", "Run tests with pytest -q.", "Said on Dec 27.")) is False
    assert store.get("test-command") == Memory("test-command", "Run tests with pytest -q.",
                                               "Said on Dec 27.")


def test_a_memory_survives_a_new_store_on_the_same_folder(tmp_path):
    MemoryStore(tmp_path).save(Memory("language", "The user writes in Chinese."))
    assert MemoryStore(tmp_path).index() == "- language: The user writes in Chinese."


def test_saving_under_the_same_name_replaces_the_memory(tmp_path):
    store = MemoryStore(tmp_path)
    store.save(Memory("editor", "Uses Vim."))
    assert store.save(Memory("editor", "Uses VS Code.")) is True
    assert [memory.summary for memory in store.all()] == ["Uses VS Code."]


def test_the_summary_is_kept_on_one_line(tmp_path):
    store = MemoryStore(tmp_path)
    store.save(Memory("style", "Short\nanswers,\n no emoji."))
    assert store.index() == "- style: Short answers, no emoji."


def test_a_name_that_is_not_a_plain_slug_is_refused(tmp_path):
    tools = registry(MemoryStore(tmp_path))
    for name in ("../escape", "Has Spaces", "", "UPPER"):
        output = tools.execute("remember", {"name": name, "summary": "x"})
        assert "is not a valid name" in output
    assert list(tmp_path.parent.glob("escape*")) == []


def test_an_empty_summary_is_refused(tmp_path):
    tools = registry(MemoryStore(tmp_path))
    assert "must not be empty" in tools.execute("remember", {"name": "a", "summary": "  "})


def test_recall_returns_the_summary_and_the_detail(tmp_path):
    store = MemoryStore(tmp_path)
    store.save(Memory("editor", "Uses VS Code.", "Switched in December."))
    tools = registry(store)
    assert tools.execute("recall", {"name": "editor"}) == "Uses VS Code.\n\nSwitched in December."
    assert "the memories are: editor" in tools.execute("recall", {"name": "nope"})


def test_forget_removes_a_memory(tmp_path):
    store = MemoryStore(tmp_path)
    store.save(Memory("editor", "Uses Vim."))
    tools = registry(store)
    assert tools.execute("forget", {"name": "editor"}) == "Removed the memory editor."
    assert store.all() == []
    assert "there is no memory named editor" in tools.execute("forget", {"name": "editor"})


def test_saving_and_forgetting_ask_the_user_first_but_recalling_does_not(tmp_path):
    store = MemoryStore(tmp_path)
    store.save(Memory("editor", "Uses Vim."))
    asked: list[str] = []
    tools = registry(store, Permissions(ask=lambda tool, args: asked.append(tool.name) or "no"))
    assert tools.execute("remember", {"name": "a", "summary": "b"}).startswith("Denied")
    assert tools.execute("forget", {"name": "editor"}).startswith("Denied")
    assert tools.execute("recall", {"name": "editor"}).startswith("Uses Vim.")
    assert asked == ["remember", "forget"]
    assert [memory.name for memory in store.all()] == ["editor"]     # nothing changed


def test_a_file_that_is_not_a_memory_is_skipped(tmp_path):
    (tmp_path / "notes.md").write_text("no front matter", encoding="utf-8")
    (tmp_path / "Bad Name.md").write_text("---\nsummary: x\n---\n", encoding="utf-8")
    assert MemoryStore(tmp_path).all() == []


def test_a_folder_that_does_not_exist_is_an_empty_memory(tmp_path):
    assert MemoryStore(tmp_path / "none").all() == []


# ---- in the system prompt

def test_the_memory_index_is_a_layer_between_skills_and_environment(tmp_path):
    prompt = build_system_prompt(tmp_path, today=DAY, skills="- a: b",
                                 memory="- editor: Uses VS Code.")
    assert "- editor: Uses VS Code." in prompt
    assert prompt.index("# Skills") < prompt.index("# Memory") < prompt.index("# Environment")


def test_an_empty_memory_still_tells_the_model_it_can_remember(tmp_path):
    prompt = build_system_prompt(tmp_path, today=DAY, memory="")
    assert "# Memory" in prompt and "(nothing saved yet)" in prompt
    assert "# Memory" not in build_system_prompt(tmp_path, today=DAY)     # off: no layer


# ---- across two sessions

class ScriptedModel:
    def __init__(self, script: list[Completion]):
        self.script = list(script)
        self.calls: list[list[dict]] = []

    def complete(self, messages, tools, on_text=None):
        self.calls.append(list(messages))
        return self.script.pop(0)


def keyboard(*lines: str):
    pending = list(lines)

    def read(prompt: str) -> str:
        if not pending:
            raise EOFError
        return pending.pop(0)

    return read


def test_a_fact_saved_in_one_session_is_in_the_prompt_of_the_next(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    # Session one: the model saves a fact, and the user approves it.
    first = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "remember", {
            "name": "test-command", "summary": "Run tests with pytest -q."})]),
        Completion(text="I will remember that."),
    ])
    tools = registry(store, Permissions(ask=lambda tool, args: "yes"))
    chat(first, tools, Session(tmp_path / "one.jsonl"), [], read=keyboard("use pytest -q"),
         write=lambda line: None,
         system=build_system_prompt(tmp_path, today=DAY, memory=store.index()))
    assert "test-command" not in first.calls[0][0]["content"]
    # Session two: a new conversation, a new session file, the same memory folder.
    second = ScriptedModel([Completion(text="pytest -q")])
    chat(second, registry(store), Session(tmp_path / "two.jsonl"), [],
         read=keyboard("how do I run the tests?"), write=lambda line: None,
         system=build_system_prompt(tmp_path, today=DAY, memory=store.index()))
    assert "- test-command: Run tests with pytest -q." in second.calls[0][0]["content"]
    assert len(second.calls[0]) == 2          # the prompt and the question: no old messages


def test_the_memory_command_lists_what_is_remembered(tmp_path):
    store = MemoryStore(tmp_path / "memory")
    shown: list[str] = []
    chat(ScriptedModel([]), registry(store), Session(tmp_path / "s.jsonl"), [],
         read=keyboard("/memory"), write=shown.append, memory=store)
    assert "Nothing is remembered yet." in shown
    store.save(Memory("editor", "Uses VS Code."))
    chat(ScriptedModel([]), registry(store), Session(tmp_path / "s.jsonl"), [],
         read=keyboard("/memory"), write=shown.append, memory=store)
    assert "  editor: Uses VS Code." in shown
