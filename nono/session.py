"""Sessions: the conversation, saved to disk as it happens.

A session is one file. Each message is written to it as one line of JSON the
moment the message exists. The format is called JSON Lines (JSONL):

    {"time": "2026-12-05T09:00:00-05:00", "message": {"role": "user", "content": "hi"}}
    {"time": "2026-12-05T09:00:02-05:00", "message": {"role": "assistant", "content": "hello"}}

The file is only ever appended to, never rewritten. That is what makes it
safe: a crash can at worst damage the one line that was being written.

The file is the source of truth. The `messages` list in memory is only what
was read back from it, which is why a session can be picked up again later:

    python -m nono --continue

When the conversation is compacted (nono/context.py), nothing is rewritten.
One more line is appended:

    {"time": "...", "compaction": {"message": {...the summary...}, "keep": 6}}

It means: from here on, the conversation is the summary followed by the last
6 messages before this line. Everything earlier is still in the file, for a
person to read, but is no longer sent to the model.

The system prompt is not saved. It is rebuilt at every start, so a change to
the prompt reaches old sessions too.
"""

from __future__ import annotations

import json
import os
import secrets
from datetime import datetime
from pathlib import Path

# Sessions live next to the project they are about. `.nono/` is in
# .gitignore: a session can hold file contents and must never be committed.
SESSIONS_DIR = Path(".nono") / "sessions"

INTERRUPTED = "Interrupted: this tool call did not finish, so it has no result."


class Session:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @classmethod
    def create(cls, directory: str | Path = SESSIONS_DIR, now: datetime | None = None) -> Session:
        """Choose the file for a new session. Nothing is written yet: the
        file appears with the first message, so a session that was opened and
        closed without a word leaves no empty file behind."""
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
        # The random suffix keeps two sessions started in the same second apart.
        return cls(Path(directory) / f"{stamp}-{secrets.token_hex(2)}.jsonl")

    @classmethod
    def latest(cls, directory: str | Path = SESSIONS_DIR) -> Session | None:
        """The most recently used session, or None when there is none."""
        files = list(Path(directory).glob("*.jsonl"))
        if not files:
            return None
        return cls(max(files, key=lambda path: (path.stat().st_mtime, path.name)))

    def append(self, message: dict) -> None:
        """Save one message as one line at the end of the file."""
        self._write({"message": message})

    def record_compaction(self, summary: dict, keep: int) -> None:
        """Save the fact that the conversation was compacted: from here on it
        is `summary` followed by the last `keep` messages before this line."""
        self._write({"compaction": {"message": summary, "keep": keep}})

    def _write(self, content: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), **content}
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        if self._ends_mid_line():
            # The last write was cut short by a crash. Start a fresh line, or
            # this message would be glued onto the broken one and lost with it.
            line = "\n" + line
        with self.path.open("a", encoding="utf-8") as file:
            file.write(line)

    def _ends_mid_line(self) -> bool:
        """True when the file's last character is not a line break."""
        try:
            with self.path.open("rb") as file:
                file.seek(-1, os.SEEK_END)
                return file.read(1) != b"\n"
        except OSError:
            return False   # no file yet, or an empty one

    def load(self) -> list[dict]:
        """Read every saved message back, in order."""
        if not self.path.exists():
            return []
        messages = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                # A line cut short by a crash. Skip it and keep the rest.
                continue
            if not isinstance(entry, dict):
                continue
            if isinstance(entry.get("message"), dict):
                messages.append(entry["message"])
            elif isinstance(entry.get("compaction"), dict):
                messages = apply_compaction(messages, entry["compaction"])
        return repair(messages)


def apply_compaction(messages: list[dict], compaction: dict) -> list[dict]:
    """Replay one compaction line: keep the last `keep` messages and put the
    summary in front of them. The messages are repaired first, so the count
    means the same thing it meant when the line was written."""
    summary, keep = compaction.get("message"), compaction.get("keep")
    if not isinstance(summary, dict) or not isinstance(keep, int) or keep < 0:
        return messages   # an unreadable line changes nothing
    messages = repair(messages)
    return [summary, *(messages[-keep:] if keep else [])]


def repair(messages: list[dict]) -> list[dict]:
    """Make a conversation valid to send again.

    The API requires every tool call to be followed by its result. If Nono
    stopped in the middle of a turn (a crash, or Ctrl-C), the last assistant
    message can ask for tools that never got to answer, and the next request
    would be refused. This returns a copy in which each unanswered call has a
    placeholder result, placed where the real one would have been.

    The saved file is not changed. Because the placeholders always go in the
    same place, loading the same file always gives the same conversation.
    """
    fixed: list[dict] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        index += 1
        if message.get("role") == "tool":
            continue   # a result whose call is missing; the API would refuse it too
        fixed.append(message)
        calls = message.get("tool_calls") if message.get("role") == "assistant" else None
        if not calls:
            continue
        # Collect the results that directly follow this batch of calls.
        answered = set()
        while index < len(messages) and messages[index].get("role") == "tool":
            answered.add(messages[index].get("tool_call_id"))
            fixed.append(messages[index])
            index += 1
        for call in calls:
            if call.get("id") not in answered:
                fixed.append({"role": "tool", "tool_call_id": call.get("id"),
                              "content": INTERRUPTED})
    return fixed
