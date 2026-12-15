"""Offline tests for run_command, grep and glob.

The commands here run the Python that runs the tests, so they behave the same
on every system.
"""

from __future__ import annotations

import sys
import time

from nono.command import clip, decode, run_command
from nono.permissions import Permissions
from nono.tools import default_tools


def python(code: str) -> str:
    """A command line that runs a piece of Python."""
    return f'"{sys.executable}" -c "{code}"'


def test_a_command_reports_its_exit_code_and_output(tmp_path):
    assert run_command(python("print('hello')"), tmp_path) == "exit code: 0\nhello"


def test_a_failing_command_reports_a_nonzero_exit_code(tmp_path):
    output = run_command(python("import sys; print('bad', file=sys.stderr); sys.exit(3)"), tmp_path)
    assert output == "exit code: 3\nbad"     # stderr is part of the output


def test_a_silent_command_says_so(tmp_path):
    assert run_command(python("pass"), tmp_path) == "exit code: 0\n(no output)"


def test_a_command_runs_in_the_working_directory(tmp_path):
    (tmp_path / "here.txt").write_text("x", encoding="utf-8")
    output = run_command(python("import os; print(os.listdir('.'))"), tmp_path)
    assert "here.txt" in output


def test_a_command_that_never_ends_is_stopped_at_the_timeout(tmp_path):
    started = time.monotonic()
    output = run_command(python("import time; print('start', flush=True); time.sleep(60)"),
                         tmp_path, timeout=1)
    assert time.monotonic() - started < 20
    assert output.startswith("Timed out after 1 seconds")
    assert "start" in output                 # what it printed before the stop is kept


def test_a_command_waiting_for_input_gets_end_of_input(tmp_path):
    output = run_command(python("import sys; print(repr(sys.stdin.read()))"), tmp_path)
    assert output == "exit code: 0\n''"


def test_long_output_keeps_the_start_and_the_end():
    text = "A" * 100 + "m" * 1000 + "Z" * 100
    clipped = clip(text, limit=200)
    assert clipped.startswith("A" * 100) and clipped.endswith("Z" * 100)
    assert "[... 1000 characters left out ...]" in clipped
    assert clip("short", limit=200) == "short"


def test_output_that_is_not_utf8_does_not_crash():
    assert isinstance(decode(b"\xff\xfe broken"), str)


def test_run_command_asks_first(tmp_path):
    asked = []
    tools = default_tools(tmp_path, Permissions(ask=lambda tool, args: asked.append(args) or "no"))
    command = python("open('made.txt', 'w').close()")
    assert tools.execute("run_command", {"command": command}).startswith("Denied")
    assert asked == [{"command": command}]
    assert not (tmp_path / "made.txt").exists()


def project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    (tmp_path / "src" / "notes.txt").write_text("main idea\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config.py").write_text("def main(): pass\n", encoding="utf-8")
    (tmp_path / "image.bin").write_bytes(b"\xff\xfe\x00main")
    return default_tools(tmp_path)


def test_grep_returns_path_line_and_text(tmp_path):
    tools = project(tmp_path)
    assert tools.execute("grep", {"pattern": r"def \w+"}) == "src/app.py:1: def main():"


def test_grep_skips_git_and_files_that_are_not_text(tmp_path):
    tools = project(tmp_path)
    output = tools.execute("grep", {"pattern": "main"})
    assert output == "src/app.py:1: def main():\nsrc/notes.txt:1: main idea"


def test_grep_can_be_narrowed_by_path_and_file_name(tmp_path):
    tools = project(tmp_path)
    assert tools.execute("grep", {"pattern": "main", "include": "*.txt"}) == "src/notes.txt:1: main idea"
    assert tools.execute("grep", {"pattern": "main", "path": "src/app.py"}) == "src/app.py:1: def main():"
    assert tools.execute("grep", {"pattern": "nothing"}) == "No matches."


def test_grep_stops_at_the_match_limit(tmp_path):
    (tmp_path / "big.txt").write_text("hit\n" * 500, encoding="utf-8")
    lines = default_tools(tmp_path).execute("grep", {"pattern": "hit"}).splitlines()
    assert len(lines) == 101 and lines[-1].startswith("[Stopped after 100 matches")


def test_grep_explains_a_bad_pattern(tmp_path):
    assert "not a valid regular expression" in project(tmp_path).execute("grep", {"pattern": "("})


def test_glob_finds_files_by_pattern(tmp_path):
    tools = project(tmp_path)
    assert tools.execute("glob", {"pattern": "**/*.py"}) == "src/app.py"
    assert tools.execute("glob", {"pattern": "*"}) == "image.bin\nsrc/"
    assert tools.execute("glob", {"pattern": "*.md"}) == "No paths match."


def test_search_tools_stay_inside_the_workdir(tmp_path):
    inner = tmp_path / "inner"
    inner.mkdir()
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    tools = default_tools(inner)
    assert "outside the working directory" in tools.execute("grep", {"pattern": "s", "path": ".."})
    assert tools.execute("glob", {"pattern": "../*.txt"}) == "No paths match."
