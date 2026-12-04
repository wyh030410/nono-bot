"""Offline tests for the terminal entry point."""

from __future__ import annotations

from nono import __version__
from nono.__main__ import main


def test_version_flag_prints_version_and_exits(capsys):
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"nono {__version__}"
