"""The loop: the heart of the harness.

Every agent framework comes down to this while-loop:

    repeat:
        reply = model(conversation, tools)        # reason
        if the reply asks for tools:
            results = run(tool calls)             # act
            append the results to the conversation  # observe
        else:
            stop and hand the reply to the person

Two ways out:
    1. the model stops asking for tools: the natural end of a turn
    2. the step limit is reached: ask once more without tools, so the model
       answers from what it already gathered and the turn's work is not lost
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from nono.model import Completion, Model, TextHandler
from nono.tools import ToolRegistry

# An observer is told about everything that happens in the loop. The terminal
# display, logs and later tracing all plug in here, and the loop itself never
# needs to know who is watching.
Observer = Callable[[str, dict[str, Any]], None]

# A recorder is handed every message the loop adds to the conversation, at the
# moment it is added. A session uses it to save the turn as it happens
# (nono/session.py), so a crash loses nothing that was already said.
Recorder = Callable[[dict[str, Any]], None]

# A preparer is called with the conversation right before each model call and
# may change it in place. Context management uses it to make room
# (nono/context.py).
Preparer = Callable[[list[dict[str, Any]]], None]

LIMIT_NOTE = ("You have reached the step limit for this turn and cannot call any more tools. "
              "Answer now from what you already gathered, and say what is missing.")


@dataclass
class LoopResult:
    reply: str
    steps: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    limit_reached: bool = False


def run_loop(model: Model, messages: list[dict], tools: ToolRegistry,
             max_steps: int = 10, observer: Observer | None = None,
             record: Recorder | None = None, prepare: Preparer | None = None,
             on_text: TextHandler | None = None) -> LoopResult:
    """Run one turn. `messages` is appended to in place: when the call
    returns, it is the full record of the turn. With `on_text`, replies are
    streamed and each piece of text is handed over as it arrives."""
    notify = observer or (lambda kind, event: None)
    result = LoopResult(reply="")

    def ask(schemas: list[dict]) -> Completion:
        if on_text is None:
            return model.complete(messages, schemas)
        return model.complete(messages, schemas, on_text=on_text)

    def add(message: dict[str, Any]) -> None:
        """The only way a message enters the conversation: append it, then
        hand it to the recorder."""
        messages.append(message)
        if record is not None:
            record(message)

    for step in range(1, max_steps + 1):
        result.steps = step

        # ---- reason: one model call with the whole conversation so far
        if prepare is not None:
            prepare(messages)
        completion = ask(tools.schemas())
        notify("model", {"step": step, "text": completion.text,
                         "tool_calls": len(completion.tool_calls)})

        assistant: dict[str, Any] = {"role": "assistant", "content": completion.text}
        if completion.tool_calls:
            assistant["tool_calls"] = [
                {"id": call.id, "type": "function",
                 "function": {"name": call.name,
                              "arguments": json.dumps(call.args, ensure_ascii=False)}}
                for call in completion.tool_calls
            ]
        add(assistant)

        # ---- exit 1: no tool calls, so the model is talking to the person
        if not completion.tool_calls:
            result.reply = completion.text
            return result

        # ---- act and observe: run each tool and feed its result back.
        # Every tool call needs a matching tool message, or the API refuses
        # the next request.
        for call in completion.tool_calls:
            notify("tool_start", {"tool": call.name, "args": call.args})
            output = tools.execute(call.name, call.args)
            event = {"tool": call.name, "args": call.args, "output": output}
            result.tool_calls.append(event)
            notify("tool", event)
            add({"role": "tool", "tool_call_id": call.id, "content": output})

    # ---- exit 2: out of steps. Ask once more, without tools.
    result.limit_reached = True
    add({"role": "user", "content": LIMIT_NOTE})
    completion = ask([])
    notify("model", {"step": max_steps + 1, "text": completion.text, "tool_calls": 0, "final": True})
    add({"role": "assistant", "content": completion.text})
    result.reply = completion.text
    return result
