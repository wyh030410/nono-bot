"""Running a command: a subprocess with three safety limits.

A command is another program. Nono starts it, waits, and reports back. Three
things can go wrong, and each has its own limit:

    it never ends        a timeout, after which the whole process tree is stopped
    it prints too much   an output limit that keeps the start and the end
    it fails             the exit code is reported, so the model knows

The exit code is how a program says whether it worked: 0 means success, and
anything else means failure. The model needs it, because many programs print
nothing at all when they succeed.
"""

from __future__ import annotations

import locale
import os
import signal
import subprocess
from pathlib import Path

DEFAULT_TIMEOUT = 30     # seconds
MAX_TIMEOUT = 600
OUTPUT_LIMIT = 12_000    # characters handed to the model


def clip(text: str, limit: int = OUTPUT_LIMIT) -> str:
    """Keep the start and the end of a long output and say what was dropped.
    The start shows what the command began to do; the end usually holds the
    error or the summary. The middle is the part least missed."""
    if len(text) <= limit:
        return text
    half = limit // 2
    dropped = len(text) - 2 * half
    return f"{text[:half]}\n\n[... {dropped} characters left out ...]\n\n{text[-half:]}"


def decode(raw: bytes) -> str:
    """Bytes to text. Most programs print UTF-8; older Windows programs use
    the system's own encoding, so that is tried second. Never fails."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(locale.getpreferredencoding(False), errors="replace")


def stop_tree(process: subprocess.Popen) -> None:
    """Stop a process and everything it started. Killing only the shell would
    leave the real program running behind it."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                       capture_output=True, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass   # it ended on its own in the meantime


def run_command(command: str, cwd: str | Path, timeout: float = DEFAULT_TIMEOUT) -> str:
    """Run one shell command and return its exit code and output as text."""
    timeout = max(1.0, min(float(timeout), MAX_TIMEOUT))
    # The command gets its own process group, so the whole tree can be
    # stopped at once without touching Nono itself.
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    process = subprocess.Popen(
        command, shell=True, cwd=str(cwd),
        stdin=subprocess.DEVNULL,      # a command that waits for typing gets "end of input"
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,      # errors and output in one stream, in the order printed
        **group,
    )
    timed_out = False
    try:
        raw, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        stop_tree(process)
        try:
            raw, _ = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            raw = b""
    except BaseException:
        # Ctrl-C, or anything else unexpected: do not leave the command running.
        stop_tree(process)
        raise
    output = clip(decode(raw).replace("\r\n", "\n").strip()) or "(no output)"
    if timed_out:
        return f"Timed out after {timeout:g} seconds and was stopped.\n{output}"
    return f"exit code: {process.returncode}\n{output}"
