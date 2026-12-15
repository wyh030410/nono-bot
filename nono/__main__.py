"""The terminal entry point: python -m nono"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from nono import __version__
from nono.loop import run_loop
from nono.model import Model, ModelError, OpenAICompatModel
from nono.permissions import Asker, Permissions, describe_call
from nono.session import SESSIONS_DIR, Session, repair
from nono.tools import ToolRegistry, default_tools

SYSTEM = ("You are Nono, a coding assistant running in the user's terminal. "
          "When you need to know about the project, look at its files with your tools "
          "instead of guessing. Tools that change files or run commands ask the user "
          "first; if a call is denied, do not repeat it. Keep answers short. Reply in the user's language.")


def open_session(resume: bool, directory: str | Path = SESSIONS_DIR) -> tuple[Session, list[dict], str]:
    """Choose the session to write to. When resuming, also load what it
    already holds. Returns the session, its saved messages, and one line to
    show the user."""
    if resume:
        session = Session.latest(directory)
        if session is not None:
            history = session.load()
            return session, history, f"Resumed {session.path} ({len(history)} messages)."
    session = Session.create(directory)
    note = f"Saving this session to {session.path}"
    if resume:
        note = "No saved session here yet. " + note
    return session, [], note


def terminal_asker(read: Callable[[str], str] = input,
                   write: Callable[[str], None] = print) -> Asker:
    """Build the function that asks the person about one tool call. Anything
    other than a clear yes counts as no, and so does closing the terminal."""
    answers = {"y": "yes", "yes": "yes", "a": "always", "always": "always"}

    def ask(tool, args) -> str:
        write(f"\nNono wants to run {tool.name}:")
        for line in describe_call(args):
            write("    " + line)
        try:
            answer = read("Allow? [y]es / [n]o / [a]lways for this exact call > ")
        except (EOFError, KeyboardInterrupt):
            return "no"
        return answers.get(answer.strip().lower(), "no")

    return ask


def chat(model: Model, tools: ToolRegistry, session: Session, history: list[dict],
         read: Callable[[str], str] = input, write: Callable[[str], None] = print) -> int:
    """Talk until the user leaves. `read` and `write` are the keyboard and
    the screen; tests replace them with scripted ones."""
    messages = [{"role": "system", "content": SYSTEM}, *history]

    def show(kind: str, event: dict) -> None:
        """Print what the loop is doing, so it can be watched."""
        if kind == "tool_start":
            write(f"  · {event['tool']} {event['args']}")

    while True:
        try:
            text = read("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            write("")
            return 0
        if not text:
            continue
        if text in ("exit", "quit"):
            return 0
        message = {"role": "user", "content": text}
        messages.append(message)
        session.append(message)
        try:
            result = run_loop(model, messages, tools, observer=show, record=session.append)
        except ModelError as exc:
            # The message stays where it is: the session file is append-only,
            # and the model will see it together with whatever is sent next.
            write(f"Error: {exc}")
            continue
        except KeyboardInterrupt:
            # Ctrl-C in the middle of a turn can leave a tool call without a
            # result. Close it, so the next request is still valid.
            messages[:] = repair(messages)
            write("\nInterrupted. The conversation so far is kept.")
            continue
        write(f"\nnono> {result.reply}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nono", description="Nono: a terminal agent harness.")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument("-c", "--continue", dest="resume", action="store_true",
                        help="pick up the most recent session saved in this directory")
    args = parser.parse_args(argv)
    if args.version:
        print(f"nono {__version__}")
        return 0
    try:
        model = OpenAICompatModel.from_env()
    except ModelError as exc:
        print(exc)
        return 1
    session, history, note = open_session(args.resume)
    print("Nono is ready. Type exit to quit.")
    print(note)
    tools = default_tools(".", Permissions(ask=terminal_asker()))
    return chat(model, tools, session, history)


if __name__ == "__main__":
    sys.exit(main())
