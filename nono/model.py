"""The model interface: the only door between the harness and an LLM.

The loop knows three things and nothing else:

    ToolCall    the model saying "I want to call this tool"
    Completion  everything in one model reply: some text, plus zero or more ToolCalls
    Model       any object with a complete(messages, tools) method

Anything shaped like Model works, so the loop never cares which provider is
behind it. Tests use a fake model that replays a script (tests/test_loop.py),
which costs nothing.

Messages use the OpenAI Chat Completions format:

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
    id: str                 # the model's id for this call; the result must carry it back
    name: str               # which tool to call
    args: dict[str, Any]    # the tool's arguments


@dataclass
class Completion:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class Model(Protocol):
    def complete(self, messages: list[dict], tools: list[dict]) -> Completion: ...


class ModelError(RuntimeError):
    """The model service refused the request, or could not be reached."""


class OpenAICompatModel:
    """Any OpenAI-compatible endpoint. Standard library only, no dependencies."""

    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 120.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> OpenAICompatModel:
        """Read the configuration from environment variables. The key only ever
        comes from the environment, never from code or the repository."""
        missing = [name for name in ("NONO_API_BASE", "NONO_API_KEY", "NONO_MODEL")
                   if not os.getenv(name)]
        if missing:
            raise ModelError("Missing environment variables: " + ", ".join(missing))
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
            raise ModelError(f"The model service returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ModelError(f"Could not reach the model service: {exc}") from exc
        return parse_completion(payload)


def parse_completion(payload: dict) -> Completion:
    """Translate an OpenAI-format response into the harness's own Completion."""
    try:
        message = payload["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ModelError(f"Unreadable model response: {str(payload)[:300]}") from exc
    calls = []
    for raw in message.get("tool_calls") or []:
        function = raw.get("function", {})
        try:
            args = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            # A model sometimes writes invalid JSON. Do not crash here: hand the
            # raw text to the tool layer, so the model reads the error in the
            # tool result and corrects itself.
            args = {"_raw_arguments": function.get("arguments")}
        calls.append(ToolCall(id=raw.get("id", ""), name=function.get("name", ""), args=args))
    return Completion(text=message.get("content") or "", tool_calls=calls)
