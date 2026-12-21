"""Offline tests for skills: the index in the prompt, the text on demand."""

from __future__ import annotations

from datetime import date

from nono.__main__ import chat
from nono.loop import run_loop
from nono.model import Completion, ToolCall
from nono.prompt import build_system_prompt
from nono.session import Session
from nono.skills import find_skills, parse_front_matter, skill_tool, skills_index
from nono.tools import ToolRegistry


def add_skill(root, name: str, text: str) -> None:
    folder = root / ".nono" / "skills" / name
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")


RELEASE = "---\ndescription: How to cut a release.\n---\n1. Run the tests.\n2. Tag the commit.\n"


def test_front_matter_is_split_from_the_body():
    fields, body = parse_front_matter(RELEASE)
    assert fields == {"description": "How to cut a release."}
    assert body == "1. Run the tests.\n2. Tag the commit."


def test_a_file_without_front_matter_is_all_body():
    assert parse_front_matter("just text") == ({}, "just text")
    assert parse_front_matter("---\ndescription: never closed\n") == ({}, "---\ndescription: never closed\n")


def test_a_value_may_hold_a_colon_and_quotes_are_removed():
    fields, _ = parse_front_matter('---\ndescription: "Use when: releasing"\n---\n')
    assert fields["description"] == "Use when: releasing"


def test_skills_are_found_in_name_order(tmp_path):
    add_skill(tmp_path, "release", RELEASE)
    add_skill(tmp_path, "deploy", "---\ndescription: How to deploy.\n---\nsteps")
    skills = find_skills(tmp_path)
    assert [skill.name for skill in skills] == ["deploy", "release"]
    assert skills[1].description == "How to cut a release."


def test_a_skill_without_a_description_is_skipped(tmp_path):
    add_skill(tmp_path, "mystery", "No front matter here.")
    assert find_skills(tmp_path) == []


def test_a_project_without_skills_has_none(tmp_path):
    assert find_skills(tmp_path) == []


def test_the_index_has_one_line_per_skill_and_not_the_full_text(tmp_path):
    add_skill(tmp_path, "release", RELEASE)
    index = skills_index(find_skills(tmp_path))
    assert index == "- release: How to cut a release."
    prompt = build_system_prompt(tmp_path, today=date(2026, 12, 24), skills=index)
    assert "- release: How to cut a release." in prompt
    assert "Tag the commit" not in prompt          # the body is not in the prompt


def test_the_skills_layer_comes_before_the_environment(tmp_path):
    prompt = build_system_prompt(tmp_path, today=date(2026, 12, 24), skills="- a: b")
    assert prompt.index("# Skills") < prompt.index("# Environment")
    assert "# Skills" not in build_system_prompt(tmp_path, today=date(2026, 12, 24))


def test_read_skill_returns_the_body_without_the_front_matter(tmp_path):
    add_skill(tmp_path, "release", RELEASE)
    tools = ToolRegistry()
    tools.register(skill_tool(find_skills(tmp_path)))
    output = tools.execute("read_skill", {"name": "release"})
    assert output.startswith("1. Run the tests.\n2. Tag the commit.")
    assert "description:" not in output
    assert ".nono/skills/release/" in output


def test_read_skill_names_the_skills_when_the_name_is_wrong(tmp_path):
    add_skill(tmp_path, "release", RELEASE)
    tools = ToolRegistry()
    tools.register(skill_tool(find_skills(tmp_path)))
    assert "the skills are: release" in tools.execute("read_skill", {"name": "relase"})


class ScriptedModel:
    def __init__(self, script: list[Completion]):
        self.script = list(script)
        self.calls: list[list[dict]] = []

    def complete(self, messages, tools, on_text=None):
        self.calls.append(list(messages))
        return self.script.pop(0)


def test_the_full_text_enters_the_conversation_only_when_the_model_asks(tmp_path):
    add_skill(tmp_path, "release", RELEASE)
    skills = find_skills(tmp_path)
    tools = ToolRegistry()
    tools.register(skill_tool(skills))
    model = ScriptedModel([
        Completion(tool_calls=[ToolCall("c1", "read_skill", {"name": "release"})]),
        Completion(text="I will run the tests, then tag."),
    ])
    system = build_system_prompt(tmp_path, skills=skills_index(skills))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": "release it"}]
    run_loop(model, messages, tools)
    assert not any("Tag the commit" in str(m) for m in model.calls[0])   # first call: index only
    assert "Tag the commit" in model.calls[1][-1]["content"]             # second: the tool result


def test_the_skills_command_lists_them(tmp_path):
    add_skill(tmp_path, "release", RELEASE)
    shown: list[str] = []
    typed = ["/skills"]

    def read(prompt: str) -> str:
        if not typed:
            raise EOFError
        return typed.pop(0)

    chat(ScriptedModel([]), ToolRegistry(), Session(tmp_path / "s.jsonl"), [], read=read,
         write=shown.append, skills=find_skills(tmp_path))
    assert "  release: How to cut a release." in shown


def test_the_skill_shipped_with_this_repository_is_valid():
    names = [skill.name for skill in find_skills(".")]
    assert "lesson-note" in names
