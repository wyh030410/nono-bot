"""Tools: the model's hands.

A tool is four things:
    1. a name and a description, which the model reads to decide when to use it
    2. a JSON Schema for its arguments, which tells the model how to fill them in
    3. a Python function that does the work and returns a string for the model
    4. a flag that says whether it changes anything, which the permission
       system reads (nono/permissions.py)

ToolRegistry is where tools are registered. The loop asks it two questions:
"which tools are there?" and "run this one for me".
"""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nono.command import DEFAULT_TIMEOUT, run_command
from nono.model import RAW_ARGUMENTS
from nono.permissions import Permissions

# A very long result would flood the context. Every result is cut at this
# length; read_file stops a little earlier, at a line break, and says how to
# read on (nono/context.py removes old results later on).
MAX_OUTPUT_CHARS = 20_000
READ_MAX_CHARS = MAX_OUTPUT_CHARS - 200

# Search tools do not look inside these folders: they hold no source, and
# some of them are huge.
SKIP_DIRS = {".git", ".nono", ".venv", "node_modules", "__pycache__", ".pytest_cache"}
MAX_MATCHES = 100        # lines returned by grep
MAX_PATHS = 200          # paths returned by glob
MAX_SEARCH_BYTES = 1_000_000
MAX_LINE_CHARS = 300


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., str]
    changes: bool = False   # True when the tool changes something outside the conversation

    def schema(self) -> dict[str, Any]:
        """The tool description in the shape the OpenAI API expects."""
        return {"type": "function",
                "function": {"name": self.name, "description": self.description,
                             "parameters": self.parameters}}


class ToolRegistry:
    def __init__(self, permissions: Permissions | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        # Without an asker, the default permissions allow tools that only read
        # and refuse the ones that change things: safe unless told otherwise.
        self.permissions = permissions or Permissions()

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def read_only(self, exclude: set[str] | frozenset[str] = frozenset()) -> ToolRegistry:
        """A new registry with only the tools that change nothing, minus the
        named ones. Sub-agents work with this (nono/subagent.py)."""
        subset = ToolRegistry(self.permissions)
        for tool in self._tools.values():
            if not tool.changes and tool.name not in exclude:
                subset.register(tool)
        return subset

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def execute(self, name: str, args: dict[str, Any]) -> str:
        """Run one tool call. Every failure comes back as text, never as an
        exception: the model reads the error and can try another way, and the
        loop does not crash."""
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: there is no tool named {name}"
        # Arguments are checked before anything else, so the person is never
        # asked to approve a call that could not run anyway.
        problem = check_args(tool, args)
        if problem is not None:
            return f"Error: {problem}"
        # The one gate every call passes through. A refusal is handed to the
        # model as the result, like any other failure.
        refusal = self.permissions.check(tool, args)
        if refusal is not None:
            return refusal
        try:
            output = str(tool.fn(**args))
        except Exception as exc:
            return f"Error: {name} failed: {type(exc).__name__}: {exc}"
        if len(output) > MAX_OUTPUT_CHARS:
            output = (output[:MAX_OUTPUT_CHARS]
                      + f"\n\n[The result is {len(output)} characters long; "
                        f"only the first {MAX_OUTPUT_CHARS} are shown.]")
        return output


def check_args(tool: Tool, args: Any) -> str | None:
    """Check a call's arguments against the tool's schema: an object, every
    required name present, no unknown names. Returns None when they fit, or
    one line the model can act on. Types are not checked; the tool itself
    reports a value it cannot use."""
    if isinstance(args, dict) and RAW_ARGUMENTS in args:
        return (f"the arguments for {tool.name} were not valid JSON, so the call did not run. "
                f"They were: {str(args[RAW_ARGUMENTS])[:200]}")
    if not isinstance(args, dict):
        return (f"the arguments for {tool.name} must be a JSON object with named values, "
                f"not {type(args).__name__}")
    # A schema without "properties" accepts any names, as in JSON Schema.
    known = tool.parameters.get("properties")
    missing = [key for key in tool.parameters.get("required") or [] if key not in args]
    unknown = [key for key in args if known is not None and key not in known]
    if missing:
        return f"{tool.name} needs {', '.join(missing)}; the call did not run"
    if unknown:
        return (f"{tool.name} has no argument named {', '.join(unknown)}; "
                f"its arguments are: {', '.join(known or []) or 'none'}")
    return None


# ---- The built-in tools. The ones that change things are marked with
# changes=True, so the permission system asks before they run.

def _inside(root: Path, path: str) -> Path:
    """Keep a path the model gave inside the working directory."""
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"{path} is outside the working directory")
    return target


def _walk(start: Path) -> Iterator[Path]:
    """Every file under a folder (or the file itself), in a stable order,
    without entering the folders in SKIP_DIRS."""
    if start.is_file():
        yield start
        return
    for folder, dirs, files in os.walk(start):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            yield Path(folder) / name


def default_tools(root: str | Path = ".", permissions: Permissions | None = None) -> ToolRegistry:
    root = Path(root).resolve()

    def read_file(path: str, offset: int = 1, limit: int = 0) -> str:
        try:
            text = _inside(root, path).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise ValueError(f"{path} is not a UTF-8 text file") from None
        lines = text.splitlines(keepends=True)
        offset, limit = int(offset), int(limit)
        if offset < 1 or (lines and offset > len(lines)):
            raise ValueError(f"offset must be between 1 and {max(1, len(lines))}; "
                             f"{path} has {len(lines)} lines")
        wanted = lines[offset - 1:offset - 1 + limit] if limit > 0 else lines[offset - 1:]
        # Take whole lines while they fit, so a long file is never cut mid-line
        # and the model always knows where to go on from.
        shown: list[str] = []
        size = 0
        for line in wanted:
            if shown and size + len(line) > READ_MAX_CHARS:
                break
            shown.append(line)
            size += len(line)
        last = offset - 1 + len(shown)
        if offset == 1 and last == len(lines):
            return text            # the whole file, exactly as it is
        note = f"[Lines {offset}-{last} of {len(lines)}."
        if last < len(lines):
            note += f" Call read_file with offset={last + 1} to read on."
        body = "".join(shown)
        return f"{body}{'' if body.endswith(chr(10)) else chr(10)}{note}]"

    def list_dir(path: str = ".") -> str:
        entries = sorted(_inside(root, path).iterdir(), key=lambda p: (p.is_file(), p.name))
        return "\n".join(p.name + ("/" if p.is_dir() else "") for p in entries) or "(empty directory)"

    def write_file(path: str, content: str) -> str:
        target = _inside(root, path)
        existed = target.exists()
        target.parent.mkdir(parents=True, exist_ok=True)
        # Bytes, not text mode: the content is saved exactly as the model
        # wrote it, with no line-ending translation.
        target.write_bytes(content.encode("utf-8"))
        return f"{'Replaced' if existed else 'Created'} {path} ({len(content)} characters)."

    def edit_file(path: str, old: str, new: str) -> str:
        target = _inside(root, path)
        raw = target.read_bytes().decode("utf-8")
        # Match on "\n" line endings, and put "\r\n" back afterwards if the
        # file used them, so an edit never rewrites every line ending.
        crlf = "\r\n" in raw
        text = raw.replace("\r\n", "\n")
        old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
        count = text.count(old)
        if count == 0:
            raise ValueError(f"the text to replace was not found in {path}; "
                             "read the file again and copy the text exactly")
        if count > 1:
            raise ValueError(f"the text to replace appears {count} times in {path}; "
                             "include more of the surrounding lines so it is unique")
        text = text.replace(old, new)
        if crlf:
            text = text.replace("\n", "\r\n")
        target.write_bytes(text.encode("utf-8"))
        return f"Edited {path}."

    def grep(pattern: str, path: str = ".", include: str = "") -> str:
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"{pattern!r} is not a valid regular expression: {exc}") from exc
        matches: list[str] = []
        for file in _walk(_inside(root, path)):
            if include and not fnmatch.fnmatch(file.name, include):
                continue
            try:
                if file.stat().st_size > MAX_SEARCH_BYTES:
                    continue
                lines = file.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError):
                continue   # unreadable or not text: nothing to search
            name = file.relative_to(root).as_posix()
            for number, line in enumerate(lines, start=1):
                if regex.search(line):
                    if len(matches) == MAX_MATCHES:
                        matches.append(f"[Stopped after {MAX_MATCHES} matches; "
                                       "narrow the pattern or the path.]")
                        return "\n".join(matches)
                    matches.append(f"{name}:{number}: {line.strip()[:MAX_LINE_CHARS]}")
        return "\n".join(matches) or "No matches."

    def glob(pattern: str) -> str:
        found: list[str] = []
        for match in sorted(root.glob(pattern)):
            relative = match.resolve()
            if root not in relative.parents or SKIP_DIRS & set(match.relative_to(root).parts):
                continue
            found.append(match.relative_to(root).as_posix() + ("/" if match.is_dir() else ""))
        if len(found) > MAX_PATHS:
            found = found[:MAX_PATHS] + [f"[{len(found)} paths match; only the first "
                                         f"{MAX_PATHS} are shown.]"]
        return "\n".join(found) or "No paths match."

    def command(command: str, timeout: float = DEFAULT_TIMEOUT) -> str:
        return run_command(command, root, timeout)

    registry = ToolRegistry(permissions)
    registry.register(Tool(
        name="read_file",
        description="Read one text file in the working directory. A long file comes in parts: "
                    "the result then says which lines it holds and where to go on from.",
        parameters={"type": "object",
                    "properties": {"path": {"type": "string", "description": "A relative path"},
                                   "offset": {"type": "integer",
                                              "description": "The first line to read, counting from 1"},
                                   "limit": {"type": "integer",
                                             "description": "How many lines to read; "
                                                            "defaults to as many as fit"}},
                    "required": ["path"]},
        fn=read_file,
    ))
    registry.register(Tool(
        name="list_dir",
        description="List the files and folders inside a folder of the working directory.",
        parameters={"type": "object",
                    "properties": {"path": {"type": "string",
                                            "description": "A relative path; defaults to the current directory"}}},
        fn=list_dir,
    ))
    registry.register(Tool(
        name="write_file",
        description="Create a text file, or replace the whole content of an existing one. "
                    "To change part of a file, use edit_file instead.",
        parameters={"type": "object",
                    "properties": {"path": {"type": "string", "description": "A relative path"},
                                   "content": {"type": "string", "description": "The full new content"}},
                    "required": ["path", "content"]},
        fn=write_file,
        changes=True,
    ))
    registry.register(Tool(
        name="edit_file",
        description="Replace one piece of text in a file. `old` must appear in the file "
                    "exactly once, so include enough surrounding lines to make it unique.",
        parameters={"type": "object",
                    "properties": {"path": {"type": "string", "description": "A relative path"},
                                   "old": {"type": "string", "description": "The exact text to replace"},
                                   "new": {"type": "string", "description": "The text to put in its place"}},
                    "required": ["path", "old", "new"]},
        fn=edit_file,
        changes=True,
    ))
    registry.register(Tool(
        name="grep",
        description="Search file contents with a regular expression. Returns matching "
                    "lines as path:line: text.",
        parameters={"type": "object",
                    "properties": {"pattern": {"type": "string", "description": "A Python regular expression"},
                                   "path": {"type": "string",
                                            "description": "A file or folder to search; defaults to everything"},
                                   "include": {"type": "string",
                                               "description": "Only search files whose name matches, e.g. *.py"}},
                    "required": ["pattern"]},
        fn=grep,
    ))
    registry.register(Tool(
        name="glob",
        description="Find files by name pattern, e.g. **/*.py or tests/test_*.py.",
        parameters={"type": "object",
                    "properties": {"pattern": {"type": "string", "description": "A relative glob pattern"}},
                    "required": ["pattern"]},
        fn=glob,
    ))
    registry.register(Tool(
        name="run_command",
        description="Run one shell command in the working directory and return its exit code "
                    "and output. It cannot be typed into while it runs, so never start "
                    "anything interactive or anything that does not end by itself.",
        parameters={"type": "object",
                    "properties": {"command": {"type": "string", "description": "The command line"},
                                   "timeout": {"type": "number",
                                               "description": f"Seconds to wait; defaults to {DEFAULT_TIMEOUT}"}},
                    "required": ["command"]},
        fn=command,
        changes=True,
    ))
    return registry
