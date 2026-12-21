"""Offline tests for the system prompt and its layers."""

from __future__ import annotations

from datetime import date

from nono.prompt import IDENTITY, MAX_INSTRUCTIONS_CHARS, build_system_prompt, load_instructions

DAY = date(2026, 12, 15)


def test_without_project_instructions_there_are_two_layers(tmp_path):
    prompt = build_system_prompt(tmp_path, today=DAY)
    assert prompt.startswith(IDENTITY)
    assert "# Project instructions" not in prompt
    assert "# Environment" in prompt


def test_project_instructions_are_read_from_nono_md(tmp_path):
    (tmp_path / "NONO.md").write_text("Always use tabs.\n", encoding="utf-8")
    prompt = build_system_prompt(tmp_path, today=DAY)
    assert "Always use tabs." in prompt


def test_the_layers_go_from_most_stable_to_least_stable(tmp_path):
    (tmp_path / "NONO.md").write_text("Always use tabs.", encoding="utf-8")
    prompt = build_system_prompt(tmp_path, today=DAY)
    positions = [prompt.index(IDENTITY), prompt.index("# Project instructions"),
                 prompt.index("# Environment")]
    assert positions == sorted(positions)


def test_a_new_day_changes_only_the_end_of_the_prompt(tmp_path):
    (tmp_path / "NONO.md").write_text("Always use tabs.", encoding="utf-8")
    monday = build_system_prompt(tmp_path, today=date(2026, 12, 14))
    tuesday = build_system_prompt(tmp_path, today=date(2026, 12, 15))
    assert monday != tuesday
    # Everything before the date is identical, so it can be reused.
    shared = monday[:monday.index("Date:")]
    assert tuesday.startswith(shared)
    assert "Always use tabs." in shared


def test_the_prompt_is_the_same_when_nothing_changed(tmp_path):
    assert build_system_prompt(tmp_path, today=DAY) == build_system_prompt(tmp_path, today=DAY)


def test_the_environment_names_the_working_directory(tmp_path):
    prompt = build_system_prompt(tmp_path, today=DAY)
    assert f"Working directory: {tmp_path.resolve()}" in prompt
    assert "Date: 2026-12-15" in prompt


def test_an_empty_instructions_file_adds_no_layer(tmp_path):
    (tmp_path / "NONO.md").write_text("   \n", encoding="utf-8")
    assert load_instructions(tmp_path) == ""
    assert "# Project instructions" not in build_system_prompt(tmp_path, today=DAY)


def test_very_long_instructions_are_cut_and_the_cut_is_stated(tmp_path):
    (tmp_path / "NONO.md").write_text("x" * (MAX_INSTRUCTIONS_CHARS + 50), encoding="utf-8")
    text = load_instructions(tmp_path)
    assert text.startswith("x" * MAX_INSTRUCTIONS_CHARS + "\n")
    assert "only the first" in text
