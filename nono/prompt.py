"""The system prompt: built from layers, the most stable layer first.

The system prompt is the first message of every request. It is not one
string written once; it is assembled at every start from several sources:

    1. identity and rules     who Nono is and how it works; changes only when
                              Nono itself changes
    2. project instructions   the project's NONO.md; changes when the project
                              owner edits it
    3. skills                 one line per skill in .nono/skills; changes
                              when a skill is added (nono/skills.py)
    4. memory                 one line per fact saved in earlier sessions;
                              changes whenever one is saved (nono/memory.py)
    5. environment            the folder, the system, the date; changes from
                              one machine or one day to the next

The order is from most stable to least stable, for two reasons:

    - Model services can reuse their work on a request's beginning when it
      is identical to an earlier request's beginning (prompt caching). One
      changed character ends the reusable part. Putting what changes at the
      end keeps the reusable part as long as possible.
    - A fixed order makes the prompt easy to read and to debug.

The prompt is never saved in a session (see nono/session.py), so editing
NONO.md reaches a resumed session too.
"""

from __future__ import annotations

import platform
from datetime import date
from pathlib import Path

from nono.memory import GUIDANCE as MEMORY_GUIDANCE

INSTRUCTIONS_FILE = "NONO.md"
MAX_INSTRUCTIONS_CHARS = 20_000

IDENTITY = (
    "You are Nono, a coding assistant running in the user's terminal.\n"
    "\n"
    "How you work:\n"
    "- When you need to know about the project, look at its files with your tools "
    "instead of guessing.\n"
    "- Use grep and glob to find things before reading whole files.\n"
    "- Tools that change files or run commands ask the user first. If a call is "
    "denied, do not repeat it.\n"
    "- After changing code, run the project's tests when there are any.\n"
    "- Keep answers short. Reply in the user's language."
)


def load_instructions(root: str | Path = ".") -> str:
    """The project's own instructions, or an empty string when there are none."""
    path = Path(root) / INSTRUCTIONS_FILE
    try:
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    if len(text) > MAX_INSTRUCTIONS_CHARS:
        text = (text[:MAX_INSTRUCTIONS_CHARS]
                + f"\n\n[{INSTRUCTIONS_FILE} is {len(text)} characters long; "
                  f"only the first {MAX_INSTRUCTIONS_CHARS} are included.]")
    return text


def environment(root: str | Path = ".", today: date | None = None) -> str:
    """Facts about where Nono is running. The date has no time of day on
    purpose: a clock would make every request's prompt different."""
    return (f"Working directory: {Path(root).resolve()}\n"
            f"System: {platform.system()}\n"
            f"Date: {(today or date.today()).isoformat()}")


def build_system_prompt(root: str | Path = ".", today: date | None = None,
                        skills: str = "", memory: str | None = None) -> str:
    """Assemble the layers, the most stable first. An empty layer is left
    out. `skills` is the skills index (nono/skills.py). `memory` is the
    memory index (nono/memory.py); None means memory is off, while an empty
    string means it is on and nothing has been saved yet."""
    layers = [IDENTITY]
    instructions = load_instructions(root)
    if instructions:
        layers.append(f"# Project instructions\n\n"
                      f"The project owner wrote these in {INSTRUCTIONS_FILE}. Follow them.\n\n"
                      f"{instructions}")
    if skills:
        layers.append("# Skills\n\n"
                      "Each line is a skill: instructions for one kind of task. When a task "
                      "matches a description, call read_skill with the name before you start.\n\n"
                      f"{skills}")
    if memory is not None:
        layers.append(f"# Memory\n\n{MEMORY_GUIDANCE}\n\n{memory or '(nothing saved yet)'}")
    layers.append(f"# Environment\n\n{environment(root, today)}")
    return "\n\n".join(layers)
