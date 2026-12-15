"""Tracing: a record of what the agent did, and how long each step took.

The session file (nono/session.py) records what was said. A trace records
what happened: every model call and every tool call, in order, with its
duration. When a turn is slow, wrong or expensive, the trace shows where.

A trace is JSON Lines, one event per line:

    {"time": "...", "kind": "user", "ms": 0, "text": "fix the bug"}
    {"time": "...", "kind": "model", "ms": 2140, "step": 1, "tool_calls": 1, "text": ""}
    {"time": "...", "kind": "tool", "ms": 12, "tool": "read_file", "args": {...}, "output": "..."}

`ms` is the time since the previous event. For a "model" event that is how
long the model took; for a "tool" event, how long the tool took.

The tracer is an observer (nono/loop.py): the loop already tells observers
about everything it does, so tracing needed no change to the loop.

    python -m nono --trace              write a trace next to the session
    python -m nono.trace FILE           print a summary of a trace
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

TRACES_DIR = Path(".nono") / "traces"
MAX_TEXT_CHARS = 2_000     # how much of a reply or a tool output one event keeps


def _short(text: str) -> str:
    if len(text) <= MAX_TEXT_CHARS:
        return text
    return text[:MAX_TEXT_CHARS] + f" [... {len(text)} characters in total]"


class Tracer:
    """Writes one line per event. Use an instance as an observer."""

    def __init__(self, path: str | Path, clock: Callable[[], float] = time.monotonic):
        self.path = Path(path)
        self.clock = clock
        self._last: float | None = None

    def __call__(self, kind: str, event: dict[str, Any]) -> None:
        if kind == "tool_start":
            # Marks the moment a tool begins, so the "tool" event that
            # follows measures the tool alone. Not written.
            self._last = self.clock()
            return
        now = self.clock()
        elapsed = 0 if self._last is None else round((now - self._last) * 1000)
        self._last = now
        entry: dict[str, Any] = {"time": datetime.now().astimezone().isoformat(timespec="seconds"),
                                 "kind": kind, "ms": elapsed}
        for key, value in event.items():
            entry[key] = _short(value) if isinstance(value, str) else value
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    def prefixed(self, prefix: str) -> Callable[[str, dict[str, Any]], None]:
        """An observer that writes to this trace with a prefix on each kind.
        A sub-agent's events are recorded this way, as "sub.model", "sub.tool"."""
        def observe(kind: str, event: dict[str, Any]) -> None:
            self("tool_start" if kind == "tool_start" else f"{prefix}.{kind}", event)
        return observe


def read_trace(path: str | Path) -> list[dict[str, Any]]:
    events = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def failed(output: str) -> bool:
    """Whether a tool result reports a failure or a refusal."""
    return output.startswith(("Error:", "Denied:", "Timed out"))


def summarize(events: list[dict[str, Any]]) -> dict[str, Any]:
    """The numbers worth knowing about a trace."""
    model = [e for e in events if e.get("kind", "").endswith("model")]
    tools = [e for e in events if e.get("kind", "").endswith("tool")]
    return {
        "turns": sum(1 for e in events if e.get("kind") == "user"),
        "model_calls": len(model),
        "model_ms": sum(e.get("ms", 0) for e in model),
        "tool_calls": len(tools),
        "tool_ms": sum(e.get("ms", 0) for e in tools),
        "tool_failures": sum(1 for e in tools if failed(str(e.get("output", "")))),
        "by_tool": dict(Counter(e.get("tool", "?") for e in tools).most_common()),
    }


def format_summary(summary: dict[str, Any]) -> str:
    lines = [
        f"turns:        {summary['turns']}",
        f"model calls:  {summary['model_calls']}  ({summary['model_ms'] / 1000:.1f} s)",
        f"tool calls:   {summary['tool_calls']}  ({summary['tool_ms'] / 1000:.1f} s), "
        f"{summary['tool_failures']} failed or refused",
    ]
    lines += [f"  {name:<14}{count}" for name, count in summary["by_tool"].items()]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m nono.trace FILE")
        return 2
    try:
        events = read_trace(args[0])
    except OSError as exc:
        print(f"Cannot read {args[0]}: {exc}")
        return 1
    print(format_summary(summarize(events)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
