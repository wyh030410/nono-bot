"""Tools: the model's hands.

A tool is three things:
    1. a name and a description, which the model reads to decide when to use it
    2. a JSON Schema for its arguments, which tells the model how to fill them in
    3. a Python function that does the work and returns a string for the model

ToolRegistry is where tools are registered. The loop asks it two questions:
"which tools are there?" and "run this one for me".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# A very long result would flood the context. A blunt cut for now; finer
# context management comes later.
MAX_OUTPUT_CHARS = 20_000


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., str]

    def schema(self) -> dict[str, Any]:
        """The tool description in the shape the OpenAI API expects."""
        return {"type": "function",
                "function": {"name": self.name, "description": self.description,
                             "parameters": self.parameters}}


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def execute(self, name: str, args: dict[str, Any]) -> str:
        """Run one tool call. Every failure comes back as text, never as an
        exception: the model reads the error and can try another way, and the
        loop does not crash."""
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: there is no tool named {name}"
        try:
            output = str(tool.fn(**args))
        except Exception as exc:
            return f"Error: {name} failed: {type(exc).__name__}: {exc}"
        if len(output) > MAX_OUTPUT_CHARS:
            output = (output[:MAX_OUTPUT_CHARS]
                      + f"\n\n[The result is {len(output)} characters long; "
                        f"only the first {MAX_OUTPUT_CHARS} are shown.]")
        return output


# ---- Two built-in read-only tools. Tools that change things (writing files,
# running commands) wait until the permission system exists.

def _inside(root: Path, path: str) -> Path:
    """Keep a path the model gave inside the working directory."""
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"{path} is outside the working directory")
    return target


def default_tools(root: str | Path = ".") -> ToolRegistry:
    root = Path(root).resolve()

    def read_file(path: str) -> str:
        return _inside(root, path).read_text(encoding="utf-8")

    def list_dir(path: str = ".") -> str:
        entries = sorted(_inside(root, path).iterdir(), key=lambda p: (p.is_file(), p.name))
        return "\n".join(p.name + ("/" if p.is_dir() else "") for p in entries) or "(empty directory)"

    registry = ToolRegistry()
    registry.register(Tool(
        name="read_file",
        description="Read the whole content of one text file in the working directory.",
        parameters={"type": "object",
                    "properties": {"path": {"type": "string", "description": "A relative path"}},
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
    return registry
