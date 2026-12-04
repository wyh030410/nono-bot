"""循环 —— 整个 harness 的心脏。

所有 agent 框架归根结底都是这个 while 循环：

    重复：
        回复 = 模型(对话记录, 工具列表)        # 想
        如果 回复 里要调用工具：
            结果 = 执行(工具调用)              # 做
            把结果追加进对话记录               # 看
        否则：
            结束，把回复交给人

两个出口：
    1. 模型不再要求调用工具 → 自然结束
    2. 到达步数上限 → 不带工具再问一次，让模型用已经拿到的信息作答，
       而不是把这一轮收集的东西全扔掉
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from nono.model import Model
from nono.tools import ToolRegistry

# 观察者：循环每发生一件事就通知它一次。终端显示、日志、以后的 trace 都从
# 这里接进来，循环本身不需要知道是谁在看。
Observer = Callable[[str, dict[str, Any]], None]

LIMIT_NOTE = ("你已经到达这一轮的步数上限，不能再调用工具了。"
              "请根据已经得到的信息直接回答，并说明还缺什么。")


@dataclass
class LoopResult:
    reply: str
    steps: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    limit_reached: bool = False


def run_loop(model: Model, messages: list[dict], tools: ToolRegistry,
             max_steps: int = 10, observer: Observer | None = None) -> LoopResult:
    """跑完一轮对话。messages 会被原地追加：结束后它就是这一轮完整的记录。"""
    notify = observer or (lambda kind, event: None)
    result = LoopResult(reply="")

    for step in range(1, max_steps + 1):
        result.steps = step

        # ---- 想：带着目前为止的全部对话问一次模型
        completion = model.complete(messages, tools.schemas())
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
        messages.append(assistant)

        # ---- 出口 1：没有工具调用，说明模型是在对人说话
        if not completion.tool_calls:
            result.reply = completion.text
            return result

        # ---- 做 + 看：逐个执行工具，把结果喂回去
        # 每个 tool_call 都必须有一条对应的 tool 消息，否则下一次请求会被接口拒绝。
        for call in completion.tool_calls:
            notify("tool_start", {"tool": call.name, "args": call.args})
            output = tools.execute(call.name, call.args)
            event = {"tool": call.name, "args": call.args, "output": output}
            result.tool_calls.append(event)
            notify("tool", event)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": output})

    # ---- 出口 2：步数用完了。不带工具再问一次。
    result.limit_reached = True
    messages.append({"role": "user", "content": LIMIT_NOTE})
    completion = model.complete(messages, [])
    notify("model", {"step": max_steps + 1, "text": completion.text, "tool_calls": 0, "final": True})
    messages.append({"role": "assistant", "content": completion.text})
    result.reply = completion.text
    return result
