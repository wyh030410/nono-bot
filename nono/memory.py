"""Memory: what outlives a session.

A session file (nono/session.py) holds everything that was said, but a new
conversation starts empty. Memory is the small part worth carrying over: a
handful of facts, each in its own file under .nono/memory/.

    .nono/memory/
        test-command.md

    ---
    summary: Run tests with `python -m pytest -q`; the user wants no other flags.
    ---
    Said on 2026-12-27 after a run with -v printed too much.

What should be remembered, and what should not:

    yes   the user's preferences and corrections
          decisions and the reasons for them
          facts about the project that the code does not show
    no    what the code, the git history or NONO.md already says
          the state of the task in progress (the session holds that)
          anything that will be untrue next week

Memory works like skills (nono/skills.py). An index, one line per memory, is
in the system prompt at every start; the full text is read with a tool when
needed. The difference is who writes it: skills are written by people, and
memories are written by the model, through a tool that asks the user first.
So the user sees every fact before it is kept, and can refuse.

Memory is private: .nono/memory/ is not committed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from nono.skills import parse_front_matter
from nono.tools import Tool

MEMORY_DIR = Path(".nono") / "memory"

# A memory's name becomes a file name, so it is kept to a safe, plain shape.
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,49}$")

GUIDANCE = (
    "Facts saved in earlier sessions, one per line. Call recall with a name to read "
    "the full text. Call remember to save something new when the user states a "
    "preference, corrects you, or decides something whose reason the code does not "
    "show. Do not save what the code, the git history or the project instructions "
    "already say, and do not save the state of the current task."
)


@dataclass
class Memory:
    name: str
    summary: str
    content: str = ""


class MemoryStore:
    """The memories of one project: one file each, in one folder."""

    def __init__(self, directory: str | Path = MEMORY_DIR):
        self.directory = Path(directory)

    def _path(self, name: str) -> Path:
        if not NAME.match(name):
            raise ValueError(f"{name!r} is not a valid name: use lowercase letters, "
                             "digits and hyphens, such as test-command")
        return self.directory / f"{name}.md"

    def all(self) -> list[Memory]:
        """Every memory, in name order. A file that cannot be read is skipped."""
        memories = []
        for path in sorted(self.directory.glob("*.md")):
            try:
                fields, body = parse_front_matter(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
            if NAME.match(path.stem) and fields.get("summary"):
                memories.append(Memory(path.stem, fields["summary"], body))
        return memories

    def get(self, name: str) -> Memory | None:
        return next((memory for memory in self.all() if memory.name == name), None)

    def save(self, memory: Memory) -> bool:
        """Write one memory. Returns True when it replaced an older one."""
        path = self._path(memory.name)
        summary = " ".join(memory.summary.split())    # one line, whatever was given
        if not summary:
            raise ValueError("the summary must not be empty")
        existed = path.exists()
        self.directory.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\nsummary: {summary}\n---\n{memory.content.strip()}\n",
                        encoding="utf-8")
        return existed

    def delete(self, name: str) -> bool:
        """Remove one memory. Returns False when there was none."""
        path = self._path(name)
        if not path.exists():
            return False
        path.unlink()
        return True

    def index(self) -> str:
        """The lines that go in the system prompt: one per memory."""
        return "\n".join(f"- {memory.name}: {memory.summary}" for memory in self.all())


def memory_tools(store: MemoryStore) -> list[Tool]:
    """The three tools the model uses on memory. The two that change it are
    marked, so the permission system shows the user what is about to be kept."""

    def remember(name: str, summary: str, content: str = "") -> str:
        replaced = store.save(Memory(name, summary, content))
        return f"{'Updated' if replaced else 'Saved'} the memory {name}."

    def recall(name: str) -> str:
        memory = store.get(name)
        if memory is None:
            names = ", ".join(m.name for m in store.all()) or "none"
            raise ValueError(f"there is no memory named {name}; the memories are: {names}")
        return f"{memory.summary}\n\n{memory.content}".strip()

    def forget(name: str) -> str:
        if not store.delete(name):
            raise ValueError(f"there is no memory named {name}")
        return f"Removed the memory {name}."

    return [
        Tool(name="remember",
             description="Save one fact for later sessions, or replace the memory with the same "
                         "name. One fact per memory. Check the memory list first and update an "
                         "existing memory instead of saving a second one about the same thing.",
             parameters={"type": "object",
                         "properties": {
                             "name": {"type": "string",
                                      "description": "Lowercase words joined by hyphens, e.g. test-command"},
                             "summary": {"type": "string",
                                         "description": "The fact in one line; this line is shown at every start"},
                             "content": {"type": "string",
                                         "description": "Optional detail: the reason, and when it was said"}},
                         "required": ["name", "summary"]},
             fn=remember, changes=True),
        Tool(name="recall",
             description="Read the full text of one memory from the list in the system prompt.",
             parameters={"type": "object",
                         "properties": {"name": {"type": "string", "description": "The memory's name"}},
                         "required": ["name"]},
             fn=recall),
        Tool(name="forget",
             description="Remove one memory that is wrong or no longer true.",
             parameters={"type": "object",
                         "properties": {"name": {"type": "string", "description": "The memory's name"}},
                         "required": ["name"]},
             fn=forget, changes=True),
    ]
