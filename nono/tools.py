"""工具：模型的"手"。

一个工具就是三样东西：
    1. 名字和描述 —— 给模型看的，它据此决定什么时候用
    2. 参数的 JSON Schema —— 告诉模型参数该怎么填
    3. 一个 Python 函数 —— 真正干活的，返回一段字符串给模型看

ToolRegistry 是工具的登记处：循环问它"有哪些工具"和"帮我执行这个"。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_OUTPUT_CHARS = 20_000   # 工具结果太长会撑爆上下文，先一刀切，以后再做精细的压缩


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., str]

    def schema(self) -> dict[str, Any]:
        """OpenAI 接口要求的工具描述格式。"""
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
        """执行一次工具调用。出任何错都返回一段文字，而不是抛异常：
        模型读到错误信息后可以自己换个办法，循环不会因此崩掉。"""
        tool = self._tools.get(name)
        if tool is None:
            return f"错误：没有叫 {name} 的工具"
        try:
            output = str(tool.fn(**args))
        except Exception as exc:
            return f"错误：{name} 执行失败：{type(exc).__name__}: {exc}"
        if len(output) > MAX_OUTPUT_CHARS:
            output = (output[:MAX_OUTPUT_CHARS]
                      + f"\n\n[结果共 {len(output)} 个字符，只显示了前 {MAX_OUTPUT_CHARS} 个]")
        return output


# ---- 两个只读的内置工具。会改东西的工具（写文件、跑命令）等权限系统做好再加。

def _inside(root: Path, path: str) -> Path:
    """把模型给的路径限制在工作目录里，防止它读到别处去。"""
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"{path} 在工作目录之外")
    return target


def default_tools(root: str | Path = ".") -> ToolRegistry:
    root = Path(root).resolve()

    def read_file(path: str) -> str:
        return _inside(root, path).read_text(encoding="utf-8")

    def list_dir(path: str = ".") -> str:
        entries = sorted(_inside(root, path).iterdir(), key=lambda p: (p.is_file(), p.name))
        return "\n".join(p.name + ("/" if p.is_dir() else "") for p in entries) or "(空目录)"

    registry = ToolRegistry()
    registry.register(Tool(
        name="read_file",
        description="读取工作目录里一个文本文件的全部内容。",
        parameters={"type": "object",
                    "properties": {"path": {"type": "string", "description": "相对路径"}},
                    "required": ["path"]},
        fn=read_file,
    ))
    registry.register(Tool(
        name="list_dir",
        description="列出工作目录里某个文件夹下的文件和子文件夹。",
        parameters={"type": "object",
                    "properties": {"path": {"type": "string", "description": "相对路径，默认是当前目录"}}},
        fn=list_dir,
    ))
    return registry
