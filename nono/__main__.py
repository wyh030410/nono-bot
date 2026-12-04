"""终端入口：python -m nono"""

from __future__ import annotations

import sys

from nono.loop import run_loop
from nono.model import ModelError, OpenAICompatModel
from nono.tools import default_tools

SYSTEM = ("你是 Nono，一个运行在用户终端里的编程助手。"
          "需要了解项目时先用工具查看文件，不要凭空猜测。回答简洁。")


def show(kind: str, event: dict) -> None:
    """把循环里发生的事打印出来，这样能看见它在干什么。"""
    if kind == "tool_start":
        print(f"  · {event['tool']} {event['args']}")


def main() -> int:
    try:
        model = OpenAICompatModel.from_env()
    except ModelError as exc:
        print(exc)
        return 1
    tools = default_tools(".")
    messages = [{"role": "system", "content": SYSTEM}]
    print("Nono 已就绪。输入 exit 退出。")
    while True:
        try:
            text = input("\n你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not text:
            continue
        if text in ("exit", "quit"):
            return 0
        messages.append({"role": "user", "content": text})
        try:
            result = run_loop(model, messages, tools, observer=show)
        except ModelError as exc:
            print(f"出错了：{exc}")
            messages.pop()   # 这句话没有得到回答，别留在记录里
            continue
        print(f"\nNono> {result.reply}")


if __name__ == "__main__":
    sys.exit(main())
