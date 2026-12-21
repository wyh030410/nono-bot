"""Permissions: who decides whether a tool call may run.

Every tool call gets one of three decisions before it runs:

    allow   run it without asking
    ask     show the exact call to the person and wait for an answer
    deny    never run it

The default follows one question: does the tool change anything? A tool that
only reads is allowed. A tool that changes things (a file, a process) asks.
A rule can override the default for one tool by name.

An approval covers one exact call: this tool with these arguments. Saying yes
to "write a.txt" says nothing about "write b.txt". Even "always" remembers
only that exact call, and only until Nono exits.

A refusal is not an error in the harness. It comes back to the model as the
tool's result, in plain text, so the model can read it and choose another way.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from nono.tools import Tool

ALLOW, ASK, DENY = "allow", "ask", "deny"

# An asker shows one call to the person and returns "yes", "no" or "always".
Asker = Callable[["Tool", dict[str, Any]], str]


class Permissions:
    def __init__(self, rules: dict[str, str] | None = None, ask: Asker | None = None):
        self.rules = dict(rules or {})
        for name, decision in self.rules.items():
            if decision not in (ALLOW, ASK, DENY):
                raise ValueError(f"The rule for {name} must be allow, ask or deny, not {decision!r}")
        self.ask = ask
        self._approved: set[str] = set()   # exact calls the person answered "always" to

    def decide(self, tool: Tool) -> str:
        """The decision for a tool, before anyone is asked."""
        if tool.name in self.rules:
            return self.rules[tool.name]
        return ASK if tool.changes else ALLOW

    def check(self, tool: Tool, args: dict[str, Any]) -> str | None:
        """Return None when the call may run, or the refusal to hand to the
        model when it may not."""
        decision = self.decide(tool)
        if decision == ALLOW:
            return None
        if decision == DENY:
            return (f"Denied: {tool.name} is not allowed in this session. "
                    "Do not try it again; tell the user what you wanted to do.")
        key = call_key(tool.name, args)
        if key in self._approved:
            return None
        if self.ask is None:
            # Nobody is there to answer, so the safe answer is no.
            return (f"Denied: {tool.name} needs the user's approval, "
                    "and there is nobody to ask right now.")
        answer = self.ask(tool, args)
        if answer == "always":
            self._approved.add(key)
            return None
        if answer == "yes":
            return None
        return (f"Denied: the user refused this call to {tool.name}. "
                "Do not repeat it; ask the user what they want instead.")


def call_key(name: str, args: dict[str, Any]) -> str:
    """One exact call as a string. Sorting the keys makes two calls with the
    same arguments in a different order count as the same call."""
    return json.dumps([name, args], sort_keys=True, ensure_ascii=False, default=str)


def describe_call(args: dict[str, Any], max_lines: int = 12, max_chars: int = 600) -> list[str]:
    """The arguments of a call as lines to show the person. A long value is
    cut, and the cut is stated, so the person knows they did not see it all."""
    lines: list[str] = []
    for key, value in args.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        shown = text[:max_chars].splitlines()[:max_lines] or [""]
        # A line break at the very end is not shown as a line, and is not a cut.
        cut = len("\n".join(shown)) < len(text.rstrip("\n"))
        if len(shown) == 1 and not cut:
            lines.append(f"{key}: {shown[0]}")
            continue
        lines.append(f"{key}:")
        lines.extend("  | " + line for line in shown)
        if cut:
            lines.append(f"  | ... ({len(text)} characters in total)")
    return lines


def summarize_call(args: Any, width: int = 60) -> str:
    """A call's arguments on one short line, for the running display. The
    full call is shown by describe_call when the person is asked about it."""
    if not isinstance(args, dict):
        return str(args)[:width]
    parts = []
    for key, value in args.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        first = text.split("\n", 1)[0]
        if len(first) > width or first != text:
            parts.append(f"{key}={first[:width]!r}... ({len(text)} characters)")
        else:
            parts.append(f"{key}={text!r}" if isinstance(value, str) else f"{key}={text}")
    return ", ".join(parts)
