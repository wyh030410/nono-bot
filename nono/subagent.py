"""Sub-agents: a fresh context for one sub-task.

Some sub-tasks are noisy. "Find where sessions are written" may take ten
searches and five file reads, and all of that text would stay in the
conversation for the rest of the session, although only the answer matters.

A sub-agent is the same loop (nono/loop.py), run again with a conversation
of its own:

    main agent                              sub-agent
    ----------                              ---------
    calls delegate(task)   ------------->   [system prompt, task]
                                            searches, reads, searches ...
    gets one tool result   <-------------   its final reply
    (the reply, nothing else)               (its conversation is thrown away)

Two things cross the boundary, and both are plain text: the task goes in,
the final reply comes out. The sub-agent sees nothing of the main
conversation, so the task must say everything it needs. The main agent sees
nothing of the sub-agent's work, so the reply must be complete on its own.

A sub-agent here gets only the tools that read. It cannot change anything,
it cannot ask the user, and it cannot start sub-agents of its own.
"""

from __future__ import annotations

from nono.loop import Observer, Preparer, run_loop
from nono.model import Model
from nono.tools import Tool, ToolRegistry

SUB_SYSTEM = (
    "You are a sub-agent of Nono, a coding assistant. Another agent gave you one task; "
    "no person is reading along, and nobody can answer questions.\n"
    "- You know nothing but the task. Use your tools to find out what you need.\n"
    "- You can only read. Do not try to change anything.\n"
    "- When you are done, reply with the result and nothing else. Your reply is the only "
    "thing the other agent will see, so make it complete: state what you found, with file "
    "paths and line numbers, and say plainly what you could not find."
)

SUB_MAX_STEPS = 15
TOOL_NAME = "delegate"


def delegate_tool(model: Model, tools: ToolRegistry, system: str = SUB_SYSTEM,
                  max_steps: int = SUB_MAX_STEPS, observer: Observer | None = None,
                  prepare: Preparer | None = None) -> Tool:
    """Build the tool that runs a sub-agent. `tools` is the main agent's
    registry; the sub-agent gets the read-only part of it. `prepare` keeps
    the sub-agent's own conversation inside the window (nono/context.py):
    fifteen steps of reading can fill it as surely as a long chat."""

    def delegate(task: str) -> str:
        # A new list: this is the whole of the sub-agent's context. Nothing
        # of the main conversation is copied in.
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": task}]
        result = run_loop(model, messages, tools.read_only(exclude={TOOL_NAME}),
                          max_steps=max_steps, observer=observer, prepare=prepare)
        # Only the final reply leaves. `messages` is dropped when this returns.
        return result.reply.strip() or "The sub-agent finished without a reply."

    return Tool(
        name=TOOL_NAME,
        description="Hand a self-contained research task to a sub-agent and get back only its "
                    "final answer. Use it for a search that would take many tool calls when you "
                    "need the conclusion and not the details. The sub-agent sees nothing of this "
                    "conversation and can only read, so write a task that says exactly what to "
                    "find and what to report.",
        parameters={"type": "object",
                    "properties": {"task": {"type": "string",
                                            "description": "The full task, with all the context it needs"}},
                    "required": ["task"]},
        fn=delegate,
    )
