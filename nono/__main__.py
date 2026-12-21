"""The terminal entry point: python -m nono"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

from nono import __version__
from nono.commands import ChatState, dispatch, is_command
from nono.context import DEFAULT_BUDGET, ContextManager
from nono.loop import Observer, run_loop
from nono.memory import MemoryStore, memory_tools
from nono.model import Model, ModelError, OpenAICompatModel
from nono.permissions import Asker, Permissions, describe_call, summarize_call
from nono.prompt import IDENTITY, build_system_prompt, environment
from nono.session import SESSIONS_DIR, Session, repair
from nono.skills import Skill, find_skills, skill_tool, skills_index
from nono.subagent import SUB_SYSTEM, delegate_tool
from nono.tools import ToolRegistry, default_tools
from nono.trace import TRACES_DIR, Tracer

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
         read: Callable[[str], str] = input, write: Callable[[str], None] = print,
         system: str = IDENTITY, context: ContextManager | None = None,
         stream: Callable[[str], None] | None = None,
         skills: list[Skill] | None = None, memory: MemoryStore | None = None,
         trace: Observer | None = None) -> int:
    """Talk until the user leaves. `read` and `write` are the keyboard and
    the screen; tests replace them with scripted ones. `system` is the system
    prompt, built once at the start (nono/prompt.py). `context` keeps the
    conversation inside the model's window (nono/context.py). `stream` prints
    a piece of text without ending the line; with it, replies are shown as
    they arrive. `trace` is told about every event, for a record of what
    happened (nono/trace.py)."""
    state = ChatState(model=model, tools=tools, session=session,
                      messages=[{"role": "system", "content": system}, *history],
                      write=write, context=context, skills=list(skills or []),
                      memory=memory)
    messages = state.messages
    # Streaming display: `line_open` is True while a reply is being printed
    # piece by piece. `shown_live` says whether the latest reply was.
    line_open = shown_live = False

    def show_piece(piece: str) -> None:
        nonlocal line_open
        if not line_open:
            stream("\nnono> ")
            line_open = True
        stream(piece)

    def end_line() -> None:
        nonlocal line_open, shown_live
        shown_live = line_open
        if line_open:
            stream("\n")
            line_open = False

    def make_room(conversation: list[dict]) -> None:
        """Called before every model call."""
        if context is None:
            return
        change = context.fit(conversation)
        if change is None:
            return
        if change.kind == "compacted":
            # Saved as one more line, so resuming gives this same conversation.
            state.session.record_compaction(change.summary, change.kept)
            write("  · the conversation was long, so its older part was summarized")
        else:
            write("  · old tool results were removed to make room")

    def show(kind: str, event: dict) -> None:
        """Print what the loop is doing, so it can be watched."""
        if trace is not None:
            trace(kind, event)
        if kind == "model":
            end_line()      # one model reply is complete
        elif kind == "tool_start":
            write(f"  · {event['tool']} {summarize_call(event['args'])}")

    while not state.done:
        try:
            text = read("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            write("")
            return 0
        if not text:
            continue
        if text in ("exit", "quit"):
            return 0
        if is_command(text):
            dispatch(state, text)
            continue
        if trace is not None:
            trace("user", {"text": text})
        message = {"role": "user", "content": text}
        messages.append(message)
        state.session.append(message)
        try:
            result = run_loop(model, messages, tools, observer=show,
                              # A lambda, not the method: /clear replaces the session.
                              record=lambda new: state.session.append(new),
                              prepare=make_room,
                              on_text=show_piece if stream is not None else None)
        except ModelError as exc:
            # The message stays where it is: the session file is append-only,
            # and the model will see it together with whatever is sent next.
            end_line()
            write(f"Error: {exc}")
            continue
        except KeyboardInterrupt:
            # Ctrl-C in the middle of a turn can leave a tool call without a
            # result. Close it, so the next request is still valid.
            end_line()
            messages[:] = repair(messages)
            write("\nInterrupted. The conversation so far is kept.")
            continue
        except Exception as exc:
            # A bug in the harness should cost one turn, not the session:
            # everything said so far is already on disk.
            end_line()
            messages[:] = repair(messages)
            write(f"\nError: something went wrong inside Nono ({type(exc).__name__}: {exc}). "
                  "The conversation so far is kept.")
            continue
        if not shown_live:
            write(f"\nnono> {result.reply.strip() or '(no reply)'}")
    return 0


def print_piece(piece: str) -> None:
    """Print without ending the line, and at once: output is normally held
    back until a line is complete, which would defeat streaming."""
    print(piece, end="", flush=True)


def show_sub_agent(kind: str, event: dict) -> None:
    """Print a sub-agent's tool calls, indented under the delegate call that
    started it, so its work can be watched even though it is not kept."""
    if kind == "tool_start":
        print(f"      · {event['tool']} {summarize_call(event['args'])}")


def context_budget() -> int:
    """The token budget, from NONO_CONTEXT_TOKENS when it holds a number."""
    try:
        return max(1, int(os.environ["NONO_CONTEXT_TOKENS"]))
    except (KeyError, ValueError):
        return DEFAULT_BUDGET


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nono", description="Nono: a terminal agent harness.")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument("-c", "--continue", dest="resume", action="store_true",
                        help="pick up the most recent session saved in this directory")
    parser.add_argument("--trace", action="store_true",
                        help="record every model call and tool call under .nono/traces")
    parser.add_argument("--no-stream", action="store_true",
                        help="wait for each reply to be complete before showing it")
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
    print("Nono is ready. Type /help for commands, /exit to quit.")
    print(note)
    tools = default_tools(".", Permissions(ask=terminal_asker()))
    skills = find_skills(".")
    if skills:
        tools.register(skill_tool(skills))
    memory = MemoryStore()
    for tool in memory_tools(memory):
        tools.register(tool)
    tracer = Tracer(TRACES_DIR / session.path.name) if args.trace else None
    if tracer is not None:
        print(f"Tracing to {tracer.path}")
    sub_trace = tracer.prefixed("sub") if tracer is not None else None

    def watch_sub_agent(kind: str, event: dict) -> None:
        show_sub_agent(kind, event)
        if sub_trace is not None:
            sub_trace(kind, event)

    # The sub-agent gets a context manager of its own: its conversation is
    # separate, and so is the decision when to make room in it.
    tools.register(delegate_tool(
        model, tools, system=f"{SUB_SYSTEM}\n\n# Environment\n\n{environment('.')}",
        observer=watch_sub_agent,
        prepare=ContextManager(model, budget=context_budget()).fit))
    # The memory index is read once, here. A fact saved during this session
    # is already in the conversation; it joins the prompt at the next start.
    system = build_system_prompt(".", skills=skills_index(skills), memory=memory.index())
    return chat(model, tools, session, history, system=system,
                context=ContextManager(model, budget=context_budget()),
                stream=None if args.no_stream else print_piece, skills=skills,
                memory=memory, trace=tracer)


if __name__ == "__main__":
    sys.exit(main())
