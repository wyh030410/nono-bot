"""Slash commands: instructions to Nono itself, not to the model.

A line that begins with "/" is handled by the harness. It is never sent to
the model and never saved in the session. Commands are for things the model
should not decide, or cannot do: starting over, compacting now, leaving.

A command is a name, one line of help, and a function. The function gets the
state of the chat and whatever was typed after the name.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from nono.context import ContextManager
from nono.memory import MemoryStore
from nono.model import Model, ModelError
from nono.permissions import ALLOW, DENY
from nono.session import Session
from nono.skills import Skill
from nono.tools import ToolRegistry


@dataclass
class ChatState:
    """Everything one chat holds. Commands read it and change it."""
    model: Model
    tools: ToolRegistry
    session: Session
    messages: list[dict[str, Any]]
    write: Callable[[str], None]
    context: ContextManager | None = None
    skills: list[Skill] = field(default_factory=list)
    memory: MemoryStore | None = None
    done: bool = False          # set by /exit; the chat ends after the command


@dataclass
class Command:
    name: str
    help: str
    run: Callable[[ChatState, str], None]


def _help(state: ChatState, rest: str) -> None:
    for command in COMMANDS.values():
        state.write(f"  /{command.name:<9}{command.help}")


def _tools(state: ChatState, rest: str) -> None:
    labels = {ALLOW: "runs without asking", DENY: "never runs"}
    for schema in state.tools.schemas():
        tool = state.tools.get(schema["function"]["name"])
        label = labels.get(state.tools.permissions.decide(tool), "asks first")
        state.write(f"  {tool.name:<13}{label}")


def _skills(state: ChatState, rest: str) -> None:
    if not state.skills:
        state.write("This project has no skills. A skill is a folder with a SKILL.md "
                    "file under .nono/skills/.")
    for skill in state.skills:
        state.write(f"  {skill.name}: {skill.description}")


def _memory(state: ChatState, rest: str) -> None:
    memories = state.memory.all() if state.memory is not None else []
    if not memories:
        state.write("Nothing is remembered yet.")
    for memory in memories:
        state.write(f"  {memory.name}: {memory.summary}")


def _clear(state: ChatState, rest: str) -> None:
    # The old file is left as it is. A new session is a new file, and the
    # conversation in memory goes back to the system prompt alone.
    state.session = Session.create(state.session.path.parent)
    del state.messages[1:]
    state.write(f"Started a new conversation. Saving it to {state.session.path}")


def _compact(state: ChatState, rest: str) -> None:
    if state.context is None:
        state.write("Context management is off.")
        return
    try:
        change = state.context.compact(state.messages)
    except ModelError as exc:
        state.write(f"Error: {exc}")
        return
    if change is None:
        state.write("There is too little to summarize yet.")
        return
    state.session.record_compaction(change.summary, change.kept)
    state.write(f"Summarized the older part; the last {change.kept} messages are kept as they are.")


def _exit(state: ChatState, rest: str) -> None:
    state.done = True


COMMANDS: dict[str, Command] = {command.name: command for command in (
    Command("help", "show this list", _help),
    Command("tools", "list the tools and whether each one asks first", _tools),
    Command("skills", "list this project's skills", _skills),
    Command("memory", "list what Nono remembers from earlier sessions", _memory),
    Command("compact", "summarize the older part of the conversation now", _compact),
    Command("clear", "start a new conversation in a new session file", _clear),
    Command("exit", "leave Nono", _exit),
)}


def is_command(text: str) -> bool:
    return text.startswith("/")


def dispatch(state: ChatState, text: str) -> None:
    """Run the command a line of input names."""
    name, _, rest = text[1:].partition(" ")
    command = COMMANDS.get(name.lower())
    if command is None:
        state.write(f"There is no command /{name}. Type /help for the list.")
        return
    command.run(state, rest.strip())
