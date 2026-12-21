"""Context management: keeping the conversation inside the model's window.

A model reads a limited amount of text per request: its context window,
measured in tokens (a token is a piece of a word). Every request sends the
whole conversation, so a long session grows until the service refuses it.

Nono watches the size before each model call. When the conversation passes
its budget, it makes room in two steps, the cheap one first:

    1. trim      replace old, long tool results with a one-line note. The
                 model already used them, and it can run the tool again.
    2. compact   ask the model to summarize the older part, and replace that
                 part with the summary. The recent messages are kept as they
                 are, because that is where the work is happening.

Neither step runs while there is room. Changing old messages makes the
service redo work it could have reused (see nono/prompt.py), so Nono only
pays that price when it must.

The session file is still only appended to: a compaction is one more line
that says "from here on, the conversation is this summary plus the last N
messages" (see nono/session.py). The full history stays in the file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from nono.model import Model, ModelError

DEFAULT_BUDGET = 100_000     # tokens; set NONO_CONTEXT_TOKENS to match your model
KEEP_RECENT = 10             # messages at the end that are never trimmed or summarized
TRIM_MIN_CHARS = 500         # shorter tool results are not worth removing
RENDER_MAX_CHARS = 2_000     # how much of one message the summarizer is shown

TRIMMED = "[This old tool result was removed to save space. Run the tool again if you need it.]"

SUMMARY_HEADER = "[Summary of the earlier conversation, which was removed to make room]"

SUMMARY_INSTRUCTIONS = (
    "You will be given the earlier part of a conversation between a user and a coding "
    "assistant. Write a summary that lets the assistant continue the work without the "
    "original text. Include:\n"
    "- what the user wants, in their own words where it matters\n"
    "- what was decided, and why\n"
    "- which files were read or changed, and what was learned about them\n"
    "- what is finished and what is still to do\n"
    "- anything the user asked to be remembered\n"
    "Keep file paths, names and commands exact. Add nothing that is not in the conversation."
)


def estimate_tokens(messages: list[dict[str, Any]]) -> int:
    """A rough token count, without a tokenizer. English text averages about
    four characters per token; Chinese, Japanese and Korean characters are
    about one token each. It is an estimate: a budget should leave a margin."""
    ascii_chars = other_chars = 0
    for message in messages:
        text = json.dumps(message, ensure_ascii=False)
        # Dropping the non-ASCII characters counts the ASCII ones in C, which
        # is far faster than a Python loop over every character.
        ascii_count = len(text.encode("ascii", "ignore"))
        ascii_chars += ascii_count
        other_chars += len(text) - ascii_count
    return ascii_chars // 4 + other_chars


def trim(messages: list[dict[str, Any]], keep_recent: int = KEEP_RECENT) -> int:
    """Replace long tool results outside the last `keep_recent` messages with
    a short note. Returns how many were replaced. The message itself stays, so
    every tool call still has its result."""
    replaced = 0
    for index in range(max(0, len(messages) - keep_recent)):
        message = messages[index]
        content = message.get("content") or ""
        if message.get("role") == "tool" and len(content) >= TRIM_MIN_CHARS:
            # A new dict: the old one may be held elsewhere and must not change.
            messages[index] = {**message, "content": TRIMMED}
            replaced += 1
    return replaced


def render(messages: list[dict[str, Any]]) -> str:
    """The older messages as plain text, for the summarizer to read."""
    parts = []
    for message in messages:
        text = message.get("content") or ""
        for call in message.get("tool_calls") or []:
            function = call.get("function", {})
            text += f"\n[called {function.get('name')} with {function.get('arguments')}]"
        text = text.strip()
        if len(text) > RENDER_MAX_CHARS:
            text = text[:RENDER_MAX_CHARS] + f" [... {len(text)} characters in total]"
        parts.append(f"{message.get('role')}: {text}")
    return "\n\n".join(parts)


class EmptySummary(ModelError):
    """The summarizer answered with nothing. Replacing the older messages with
    an empty summary would lose them, so the conversation is left as it is."""


@dataclass
class Change:
    """What fit() did to the conversation."""
    kind: str                               # "trimmed" or "compacted"
    summary: dict[str, Any] | None = None   # the summary message, when compacted
    kept: int = 0                           # how many recent messages follow the summary


class ContextManager:
    def __init__(self, model: Model, budget: int = DEFAULT_BUDGET, keep_recent: int = KEEP_RECENT):
        self.model = model
        self.budget = budget
        self.keep_recent = keep_recent

    def fit(self, messages: list[dict[str, Any]]) -> Change | None:
        """Make room when the conversation is over budget. Changes `messages`
        in place and reports what it did, or None when nothing was needed."""
        if estimate_tokens(messages) <= self.budget:
            return None
        trimmed = trim(messages, self.keep_recent)
        if trimmed and estimate_tokens(messages) <= self.budget:
            return Change("trimmed")
        try:
            change = self.compact(messages)
        except EmptySummary:
            change = None    # over budget, but nothing is lost; the next call tries again
        return change or (Change("trimmed") if trimmed else None)

    def compact(self, messages: list[dict[str, Any]]) -> Change | None:
        """Replace everything but the system prompt and the recent messages
        with a summary. Returns None when there is too little to summarize."""
        start = 1 if messages and messages[0].get("role") == "system" else 0
        cut = max(start, len(messages) - self.keep_recent)
        # A tool result must stay with the call it answers. If the recent part
        # would begin with a result, move the cut back to include its call.
        while cut > start and messages[cut].get("role") == "tool":
            cut -= 1
        if cut - start < 2:
            return None
        request = [{"role": "system", "content": SUMMARY_INSTRUCTIONS},
                   {"role": "user", "content": render(messages[start:cut])}]
        text = self.model.complete(request, []).text.strip()
        if not text:
            raise EmptySummary("the summary came back empty, so the conversation was kept as it was")
        summary = {"role": "user", "content": f"{SUMMARY_HEADER}\n\n{text}"}
        recent = messages[cut:]
        messages[start:] = [summary, *recent]
        return Change("compacted", summary=summary, kept=len(recent))
