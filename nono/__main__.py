"""The terminal entry point: python -m nono"""

from __future__ import annotations

import sys

from nono import __version__
from nono.loop import run_loop
from nono.model import ModelError, OpenAICompatModel
from nono.tools import default_tools

SYSTEM = ("You are Nono, a coding assistant running in the user's terminal. "
          "When you need to know about the project, look at its files with your tools "
          "instead of guessing. Keep answers short. Reply in the user's language.")


def show(kind: str, event: dict) -> None:
    """Print what the loop is doing, so it can be watched."""
    if kind == "tool_start":
        print(f"  · {event['tool']} {event['args']}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--version" in args:
        print(f"nono {__version__}")
        return 0
    try:
        model = OpenAICompatModel.from_env()
    except ModelError as exc:
        print(exc)
        return 1
    tools = default_tools(".")
    messages = [{"role": "system", "content": SYSTEM}]
    print("Nono is ready. Type exit to quit.")
    while True:
        try:
            text = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not text:
            continue
        if text in ("exit", "quit"):
            return 0
        messages.append({"role": "user", "content": text})
        try:
            result = run_loop(model, messages, tools, observer=show)
        except ModelError as exc:
            print(f"Error: {exc}")
            messages.pop()   # this message got no answer; do not keep it
            continue
        print(f"\nnono> {result.reply}")


if __name__ == "__main__":
    sys.exit(main())
