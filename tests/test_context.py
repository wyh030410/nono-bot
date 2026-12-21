"""Offline tests for context management: estimating, trimming and compacting."""

from __future__ import annotations

from nono.__main__ import chat
from nono.context import (SUMMARY_HEADER, TRIMMED, ContextManager, estimate_tokens, render, trim)
from nono.loop import run_loop
from nono.model import Completion, ToolCall
from nono.session import Session
from nono.tools import Tool, ToolRegistry


class ScriptedModel:
    def __init__(self, script: list[Completion]):
        self.script = list(script)
        self.calls: list[dict] = []

    def complete(self, messages, tools):
        self.calls.append({"messages": list(messages), "tools": tools})
        return self.script.pop(0)


def user(text: str) -> dict:
    return {"role": "user", "content": text}


def assistant(text: str) -> dict:
    return {"role": "assistant", "content": text}


def call(call_id: str) -> dict:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]}


def result(call_id: str, content: str) -> dict:
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def long_conversation() -> list[dict]:
    """A system prompt, then three rounds of question, tool call, long
    result and answer."""
    messages = [{"role": "system", "content": "rules"}]
    for number in range(3):
        messages += [user(f"question {number}"), call(f"c{number}"),
                     result(f"c{number}", "x" * 4000), assistant(f"answer {number}")]
    return messages


# ---- estimating

def test_more_text_means_more_tokens():
    assert estimate_tokens([user("a" * 400)]) > estimate_tokens([user("a" * 40)])


def test_english_is_about_four_characters_per_token():
    assert 90 <= estimate_tokens([user("a" * 400)]) <= 120


def test_chinese_counts_about_one_token_per_character():
    assert estimate_tokens([user("你" * 400)]) >= 400


# ---- trimming

def test_trim_replaces_old_long_tool_results_only():
    messages = long_conversation()
    assert trim(messages, keep_recent=4) == 2
    assert messages[3]["content"] == TRIMMED and messages[7]["content"] == TRIMMED
    assert messages[11]["content"] == "x" * 4000        # recent: untouched
    assert messages[3]["tool_call_id"] == "c0"          # still answers its call
    assert messages[1] == user("question 0")            # other messages untouched


def test_trim_leaves_short_results_alone():
    messages = [user("q"), call("c1"), result("c1", "short"), assistant("a")]
    assert trim(messages, keep_recent=0) == 0


def test_trim_does_not_change_a_message_held_elsewhere():
    original = result("c1", "x" * 4000)
    messages = [user("q"), call("c1"), original, assistant("a")]
    trim(messages, keep_recent=0)
    assert original["content"] == "x" * 4000


# ---- fitting

def test_nothing_happens_while_there_is_room():
    model = ScriptedModel([])
    messages = long_conversation()
    before = list(messages)
    assert ContextManager(model, budget=1_000_000).fit(messages) is None
    assert messages == before and model.calls == []


def test_trimming_is_tried_first_and_can_be_enough():
    model = ScriptedModel([])                   # a summary would need a model call
    messages = long_conversation()
    change = ContextManager(model, budget=1500, keep_recent=4).fit(messages)
    assert change.kind == "trimmed"
    assert model.calls == []


def test_compaction_replaces_the_older_part_with_a_summary():
    model = ScriptedModel([Completion(text="The user asked three questions.")])
    messages = long_conversation()
    change = ContextManager(model, budget=10, keep_recent=4).fit(messages)
    assert change.kind == "compacted" and change.kept == 4
    assert messages[0] == {"role": "system", "content": "rules"}     # the system prompt stays
    assert messages[1] == change.summary
    assert messages[1]["content"] == f"{SUMMARY_HEADER}\n\nThe user asked three questions."
    assert messages[2:] == [user("question 2"), call("c2"), result("c2", "x" * 4000),
                            assistant("answer 2")]


def test_an_empty_summary_never_replaces_the_conversation():
    model = ScriptedModel([Completion(text="   ")])
    messages = long_conversation()
    before = [dict(message) for message in messages]
    change = ContextManager(model, budget=10, keep_recent=4).fit(messages)
    # The old tool results were still trimmed, but every message is there.
    assert change.kind == "trimmed"
    assert len(messages) == len(before)
    assert [m.get("role") for m in messages] == [m.get("role") for m in before]
    assert messages[1] == user("question 0")


def test_the_estimate_counts_mixed_text_the_same_fast_way():
    messages = [user("abcd" * 1000 + "中文" * 500)]
    # 4,000 ASCII letters are 1,000 tokens; 1,000 Chinese characters are 1,000
    # more; the JSON around the text adds a few ASCII characters.
    assert 2000 <= estimate_tokens(messages) <= 2010


def test_the_summarizer_gets_the_older_part_as_text_and_no_tools():
    model = ScriptedModel([Completion(text="summary")])
    messages = long_conversation()
    ContextManager(model, budget=10, keep_recent=4).compact(messages)
    request = model.calls[0]
    assert request["tools"] == []
    assert [m["role"] for m in request["messages"]] == ["system", "user"]
    text = request["messages"][1]["content"]
    assert "user: question 0" in text and "[called read_file with {}]" in text
    assert "question 2" not in text             # the recent part is not summarized


def test_a_tool_result_is_never_separated_from_its_call():
    model = ScriptedModel([Completion(text="summary")])
    messages = [user("q0"), assistant("a0"), user("q1"), call("c1"), result("c1", "data"),
                assistant("a1")]
    # keep_recent=2 would start the recent part at the tool result.
    change = ContextManager(model, budget=1, keep_recent=2).compact(messages)
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "assistant"]
    assert messages[1] == call("c1") and change.kept == 3


def test_too_little_to_summarize_is_left_alone():
    model = ScriptedModel([])
    messages = [{"role": "system", "content": "rules"}, user("x" * 9000)]
    assert ContextManager(model, budget=1).fit(messages) is None
    assert model.calls == []


def test_render_cuts_a_very_long_message():
    assert "[... 9000 characters in total]" in render([user("y" * 9000)])


# ---- in the loop, and on disk

def echo_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(Tool(name="echo", description="", parameters={"type": "object"},
                           fn=lambda text: f"echo: {text}"))
    return registry


def test_the_loop_prepares_the_conversation_before_every_model_call():
    sizes = []
    model = ScriptedModel([Completion(tool_calls=[ToolCall("c1", "echo", {"text": "a"})]),
                           Completion(text="done")])
    run_loop(model, [user("go")], echo_registry(), prepare=lambda messages: sizes.append(len(messages)))
    assert sizes == [1, 3]


def test_a_compaction_is_saved_and_resuming_gives_the_same_conversation(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    history = long_conversation()[1:]
    for message in history:
        session.append(message)
    model = ScriptedModel([Completion(text="summary of the start"), Completion(text="answer 3")])
    shown: list[str] = []
    typed = iter(["question 3"])

    def read(prompt: str) -> str:
        try:
            return next(typed)
        except StopIteration:
            raise EOFError from None

    chat(model, echo_registry(), session, history, read=read, write=shown.append,
         system="rules", context=ContextManager(model, budget=10, keep_recent=3))
    assert any("summarized" in line for line in shown)
    sent = model.calls[1]["messages"]             # what the model saw for the real answer
    assert sent[1]["content"].startswith(SUMMARY_HEADER)
    assert sent[-1] == user("question 3")
    # Reading the file back gives what was sent, plus the answer.
    assert session.load() == sent[1:] + [assistant("answer 3")]
    # The file was only appended to: the first message is still its first line.
    assert '"question 0"' in session.path.read_text(encoding="utf-8").splitlines()[0]


def test_an_unreadable_compaction_line_changes_nothing(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    session.append(user("one"))
    session._write({"compaction": {"message": "not a message", "keep": 1}})
    session.append(user("two"))
    assert session.load() == [user("one"), user("two")]


def test_a_compaction_that_keeps_nothing_leaves_only_the_summary(tmp_path):
    session = Session(tmp_path / "s.jsonl")
    session.append(user("one"))
    session.record_compaction(user("summary"), keep=0)
    session.append(user("two"))
    assert session.load() == [user("summary"), user("two")]
