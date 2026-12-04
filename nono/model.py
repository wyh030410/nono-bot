"""模型接口：harness 和大模型之间唯一的一道门。

循环只认识下面这三样东西：

    ToolCall    模型说"我要调用某个工具"
    Completion  模型一次回复的全部内容：一段文字，加上零个或多个 ToolCall
    Model       任何有 complete(messages, tools) 方法的对象

只要满足 Model 这个形状，循环就不关心背后是哪家模型。所以测试里可以放一个
按脚本回放的假模型（见 tests/test_loop.py），一分钱都不用花。

messages 用的是 OpenAI Chat Completions 的格式，因为中转站说的就是这种格式：

    {"role": "system",    "content": "..."}
    {"role": "user",      "content": "..."}
    {"role": "assistant", "content": "...", "tool_calls": [...]}
    {"role": "tool",      "tool_call_id": "...", "content": "..."}
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolCall:
    id: str                 # 模型给这次调用起的编号，回传结果时要带上
    name: str               # 要调用的工具名
    args: dict[str, Any]    # 工具参数


@dataclass
class Completion:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class Model(Protocol):
    def complete(self, messages: list[dict], tools: list[dict]) -> Completion: ...


class ModelError(RuntimeError):
    """模型服务拒绝了请求，或者根本没连上。"""


class OpenAICompatModel:
    """任何 OpenAI 兼容接口（包括自己的中转站）。只用标准库，不装任何依赖。"""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 120.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> OpenAICompatModel:
        """从环境变量读配置。密钥只从环境里来，永远不写进代码或仓库。"""
        missing = [name for name in ("NONO_API_BASE", "NONO_API_KEY", "NONO_MODEL")
                   if not os.getenv(name)]
        if missing:
            raise ModelError("缺少环境变量：" + "、".join(missing))
        return cls(os.environ["NONO_API_BASE"], os.environ["NONO_API_KEY"],
                   os.environ["NONO_MODEL"])

    def complete(self, messages: list[dict], tools: list[dict]) -> Completion:
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if tools:
            body["tools"] = tools
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise ModelError(f"模型服务返回 HTTP {exc.code}：{detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ModelError(f"连不上模型服务：{exc}") from exc
        return parse_completion(payload)


def parse_completion(payload: dict) -> Completion:
    """把 OpenAI 格式的响应翻译成 harness 自己的 Completion。"""
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ModelError(f"看不懂模型的响应：{str(payload)[:300]}") from exc
    calls = []
    for raw in message.get("tool_calls") or []:
        function = raw.get("function", {})
        try:
            args = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            # 模型偶尔会写出不合法的 JSON。不在这里崩掉，而是把原文交给
            # 工具层，让模型在工具结果里看到错误，自己改正。
            args = {"_raw_arguments": function.get("arguments")}
        calls.append(ToolCall(id=raw.get("id", ""), name=function.get("name", ""), args=args))
    return Completion(text=message.get("content") or "", tool_calls=calls)
