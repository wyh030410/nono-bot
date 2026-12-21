"""The model interface: the only door between the harness and an LLM.

The loop knows three things and nothing else:

    ToolCall    the model saying "I want to call this tool"
    Completion  everything in one model reply: some text, plus zero or more ToolCalls
    Model       any object with a complete(messages, tools) method

Anything shaped like Model works, so the loop never cares which provider is
behind it. Tests use a fake model that replays a script (tests/test_loop.py),
which costs nothing.

A reply can arrive in one piece or as a stream. In a stream the service
sends the reply in small parts while the model is still writing, in a format
called server-sent events (SSE): lines of text over one open connection.

    data: {"choices": [{"delta": {"content": "Hel"}}]}

    data: {"choices": [{"delta": {"content": "lo"}}]}

    data: [DONE]

Each "data:" line carries one part. Nono shows the text parts as they come
and joins everything into the same Completion the loop always gets, so the
loop does not know or care which way the reply arrived.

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
from collections.abc import Callable, Iterable, Iterator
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


# Called with each piece of reply text as it arrives.
TextHandler = Callable[[str], None]


class Model(Protocol):
    def complete(self, messages: list[dict], tools: list[dict],
                 on_text: TextHandler | None = None) -> Completion: ...


# The key under which a tool call's arguments are kept when they are not
# valid JSON. The tool layer sees it and tells the model (nono/tools.py).
RAW_ARGUMENTS = "_raw_arguments"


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

    def complete(self, messages: list[dict], tools: list[dict],
                 on_text: TextHandler | None = None) -> Completion:
        """One model call. With `on_text`, the reply is streamed and each
        piece of text is handed over as it arrives."""
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if tools:
            body["tools"] = tools
        if on_text is not None:
            body["stream"] = True
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                if on_text is not None:
                    # The response is read line by line while the connection
                    # stays open; each line is handled the moment it arrives.
                    return read_stream(response, on_text)
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise ModelError(f"The model service returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise ModelError(f"Could not reach the model service: {exc}") from exc
        return parse_completion(payload)


def iter_sse(lines: Iterable[bytes]) -> Iterator[dict]:
    """Turn the raw lines of an event stream into the JSON objects they carry.

    Only lines that begin with "data:" matter here. Blank lines separate
    events, lines that begin with ":" are comments some services send to keep
    the connection alive, and "data: [DONE]" marks the end."""
    for raw in lines:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith("data:"):
            continue
        data = line[len("data:"):].strip()
        if data == "[DONE]":
            return
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            continue   # one unreadable part is skipped; the rest still counts
        if isinstance(event, dict):
            yield event


def read_stream(lines: Iterable[bytes], on_text: TextHandler) -> Completion:
    """Join the parts of a streamed reply into one Completion.

    Text arrives in pieces that are simply concatenated. A tool call arrives
    in pieces too: its id and name come first, then its arguments as
    fragments of one JSON string. `index` says which call a fragment belongs
    to, because a reply can hold several calls."""
    text: list[str] = []
    calls: dict[int, dict[str, str]] = {}
    for event in iter_sse(lines):
        if event.get("error"):
            raise ModelError(f"The model service reported an error: {str(event['error'])[:300]}")
        choices = event.get("choices") or []
        delta = (choices[0].get("delta") if choices else None) or {}
        piece = delta.get("content")
        if piece:
            text.append(piece)
            on_text(piece)
        for part in delta.get("tool_calls") or []:
            call = calls.setdefault(part.get("index", 0), {"id": "", "name": "", "arguments": ""})
            function = part.get("function") or {}
            call["id"] = part.get("id") or call["id"]
            call["name"] += function.get("name") or ""
            call["arguments"] += function.get("arguments") or ""
    message = {"content": "".join(text),
               "tool_calls": [{"id": call["id"],
                               "function": {"name": call["name"], "arguments": call["arguments"]}}
                              for index, call in sorted(calls.items())]}
    # The joined message has the same shape as a reply that came in one piece.
    return parse_completion({"choices": [{"message": message}]})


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
            args = {RAW_ARGUMENTS: function.get("arguments")}
        calls.append(ToolCall(id=raw.get("id", ""), name=function.get("name", ""), args=args))
    return Completion(text=message.get("content") or "", tool_calls=calls)
