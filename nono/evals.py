"""Evals: measuring whether the agent really finished the task.

An agent ends every turn by saying it is done. That sentence is not
evidence. An eval ignores what the agent says about its work and looks at
the world instead: is the file there, does it hold the right text, does the
test pass?

An eval case is a small, repeatable task:

    {
      "name": "fix-add",
      "files": {"calc.py": "def add(a, b):\\n    return a - b\\n"},
      "prompt": "add() in calc.py returns the wrong result. Fix it.",
      "checks": [
        {"type": "command_succeeds",
         "command": "{python} -c \\"import calc; assert calc.add(2, 3) == 5\\""}
      ]
    }

To run it, Nono makes an empty temporary folder, writes `files` into it,
gives the agent `prompt` with that folder as its working directory, and then
runs every check. A case passes only when all its checks pass.

One case says little. A set of cases, run after every change to the harness
or the prompt, gives a number: 7 of 10 passed. That number is how you know
whether a change made Nono better or worse, instead of feeling it.

    python -m nono.evals evals          run every case in the evals/ folder

Nobody is there to approve tool calls during an eval, so the rules are fixed:
the file tools are allowed inside the temporary folder, and run_command is
denied. A `command_succeeds` check does run a command, and it may run code
the model wrote; only use it in cases you wrote yourself.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nono.command import run_command
from nono.loop import Observer, run_loop
from nono.model import Model, ModelError, OpenAICompatModel
from nono.permissions import ALLOW, DENY, Permissions
from nono.prompt import build_system_prompt
from nono.tools import _inside, default_tools
from nono.trace import Tracer

EVAL_RULES = {"write_file": ALLOW, "edit_file": ALLOW, "run_command": DENY}


@dataclass
class Case:
    name: str
    prompt: str
    files: dict[str, str] = field(default_factory=dict)
    checks: list[dict[str, Any]] = field(default_factory=list)
    max_steps: int = 10


@dataclass
class CaseResult:
    name: str
    failures: list[str]             # one line per failed check; empty means passed
    steps: int = 0
    tool_calls: int = 0
    reply: str = ""

    @property
    def passed(self) -> bool:
        return not self.failures


def load_case(path: str | Path) -> Case:
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not data.get("prompt") or not data.get("checks"):
        raise ValueError(f"{path.name} needs a prompt and at least one check")
    return Case(name=data.get("name") or path.stem, prompt=data["prompt"],
                files=dict(data.get("files") or {}), checks=list(data["checks"]),
                max_steps=int(data.get("max_steps", 10)))


def load_cases(directory: str | Path) -> list[Case]:
    return [load_case(path) for path in sorted(Path(directory).glob("*.json"))]


def check(spec: dict[str, Any], workdir: Path, reply: str) -> str | None:
    """Run one check against the world the agent left behind. Returns None
    when it passes, or one line that says what is wrong."""
    kind = spec.get("type")
    text = str(spec.get("text", ""))
    if kind == "reply_contains":
        return None if text.lower() in reply.lower() else f"the reply does not contain {text!r}"
    if kind == "command_succeeds":
        command = str(spec.get("command", "")).replace("{python}", f'"{sys.executable}"')
        output = run_command(command, workdir, timeout=float(spec.get("timeout", 60)))
        if output.startswith("exit code: 0"):
            return None
        return f"the command {spec.get('command')!r} did not succeed: {output[:300]}"
    if kind in ("file_exists", "file_contains", "file_lacks", "file_equals"):
        name = str(spec.get("path", ""))
        try:
            target = _inside(workdir, name)
        except ValueError as exc:
            return str(exc)
        if not target.is_file():
            return f"{name} does not exist"
        if kind == "file_exists":
            return None
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return f"{name} cannot be read: {exc}"
        if kind == "file_contains":
            return None if text in content else f"{name} does not contain {text!r}"
        if kind == "file_lacks":
            return None if text not in content else f"{name} still contains {text!r}"
        # file_equals: the end of the file may differ by blank space only.
        return None if content.rstrip() == text.rstrip() else f"{name} is not exactly {text!r}"
    return f"unknown check type {kind!r}"


def run_case(case: Case, model: Model, observer: Observer | None = None) -> CaseResult:
    """Run one case in a fresh temporary folder and check the result."""
    with tempfile.TemporaryDirectory(prefix="nono-eval-") as folder:
        workdir = Path(folder).resolve()
        for name, content in case.files.items():
            target = _inside(workdir, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content.encode("utf-8"))
        tools = default_tools(workdir, Permissions(rules=EVAL_RULES))
        messages = [{"role": "system", "content": build_system_prompt(workdir)},
                    {"role": "user", "content": case.prompt}]
        if observer is not None:
            observer("user", {"text": case.prompt})
        try:
            result = run_loop(model, messages, tools, max_steps=case.max_steps, observer=observer)
        except ModelError as exc:
            return CaseResult(case.name, [f"the model call failed: {exc}"])
        failures = [problem for spec in case.checks
                    if (problem := check(spec, workdir, result.reply)) is not None]
        return CaseResult(case.name, failures, steps=result.steps,
                          tool_calls=len(result.tool_calls), reply=result.reply)


def report(results: list[CaseResult]) -> str:
    width = max((len(result.name) for result in results), default=0)
    lines = []
    for result in results:
        lines.append(f"{'PASS' if result.passed else 'FAIL'}  {result.name:<{width}}  "
                     f"{result.steps} steps, {result.tool_calls} tool calls")
        lines += [f"      - {failure}" for failure in result.failures]
    passed = sum(result.passed for result in results)
    percent = round(100 * passed / len(results)) if results else 0
    lines.append(f"\n{passed} of {len(results)} passed ({percent}%)")
    return "\n".join(lines)


def run_suite(cases: list[Case], model: Model, traces: str | Path | None = None,
              progress: Callable[[str], None] | None = None) -> list[CaseResult]:
    """Run every case. With `traces`, each case writes a trace file there, so
    a failure can be looked into afterwards (nono/trace.py)."""
    results = []
    for case in cases:
        if progress is not None:
            progress(f"running {case.name} ...")
        observer = None
        if traces is not None:
            path = Path(traces) / f"{case.name}.jsonl"
            path.unlink(missing_ok=True)      # a trace describes one run, not all of them
            observer = Tracer(path)
        results.append(run_case(case, model, observer))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nono.evals", description="Run Nono's eval cases.")
    parser.add_argument("directory", nargs="?", default="evals",
                        help="the folder that holds the case files (default: evals)")
    parser.add_argument("--traces", metavar="DIR",
                        help="write one trace file per case into this folder")
    args = parser.parse_args(argv)
    try:
        cases = load_cases(args.directory)
    except (OSError, ValueError) as exc:
        print(f"Cannot load the cases: {exc}")
        return 2
    if not cases:
        print(f"No case files (*.json) in {args.directory}")
        return 2
    try:
        model = OpenAICompatModel.from_env()
    except ModelError as exc:
        print(exc)
        return 2
    results = run_suite(cases, model, traces=args.traces, progress=print)
    print()
    print(report(results))
    return 0 if all(result.passed for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
