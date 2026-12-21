"""Skills: instructions the model reads only when it needs them.

A skill is a folder with a SKILL.md file: how to do one kind of task in this
project (cut a release, write a lesson note, add a database migration).

    .nono/skills/
        release/
            SKILL.md

    ---
    description: How to cut a release. Use when asked to publish a version.
    ---
    1. Run the tests ...

Ten skills could be thousands of lines. Putting them all in the system
prompt would fill the context with text that most conversations never use.
So a skill is disclosed in two steps:

    1. the index       one line per skill (its name and description) goes in
                       the system prompt, always
    2. the full text   the model calls the read_skill tool when a task
                       matches a description, and only then pays for the text

The description is therefore the most important line of a skill: it is all
the model sees when it decides whether to read the rest.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from nono.tools import Tool

SKILLS_DIR = Path(".nono") / "skills"
SKILL_FILE = "SKILL.md"


@dataclass
class Skill:
    name: str            # the folder's name
    description: str     # from the front matter; when to use the skill
    path: Path           # the SKILL.md file


def parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Split a file into its front matter and its body.

    Front matter is a block of `key: value` lines between two `---` lines at
    the very top of the file. A file without one is all body."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    for end in range(1, len(lines)):
        if lines[end].strip() == "---":
            break
    else:
        return {}, text    # the block is never closed: treat it as body
    fields: dict[str, str] = {}
    for line in lines[1:end]:
        key, separator, value = line.partition(":")
        if separator:
            fields[key.strip().lower()] = value.strip().strip("\"'")
    return fields, "\n".join(lines[end + 1:]).strip()


def find_skills(root: str | Path = ".") -> list[Skill]:
    """Every usable skill of a project, in name order. A skill without a
    description is skipped: the model could never know when to use it."""
    skills = []
    folder = Path(root) / SKILLS_DIR
    if not folder.is_dir():
        return skills
    for path in sorted(folder.glob(f"*/{SKILL_FILE}")):
        try:
            fields, _ = parse_front_matter(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
        description = fields.get("description", "")
        if description:
            skills.append(Skill(name=path.parent.name, description=description, path=path))
    return skills


def skills_index(skills: list[Skill]) -> str:
    """The lines that go in the system prompt: one per skill."""
    return "\n".join(f"- {skill.name}: {skill.description}" for skill in skills)


def skill_tool(skills: list[Skill]) -> Tool:
    """The tool that hands the model the full text of one skill."""
    by_name = {skill.name: skill for skill in skills}

    def read_skill(name: str) -> str:
        skill = by_name.get(name)
        if skill is None:
            raise ValueError(f"there is no skill named {name}; the skills are: "
                             + ", ".join(by_name))
        _, body = parse_front_matter(skill.path.read_text(encoding="utf-8"))
        folder = (SKILLS_DIR / skill.name).as_posix()
        return (f"{body}\n\n[This skill's folder is {folder}/. "
                "Any other file it mentions can be read from there with read_file.]")

    return Tool(
        name="read_skill",
        description="Read the full instructions of one skill listed in the system prompt. "
                    "Do this before starting a task that a skill's description matches.",
        parameters={"type": "object",
                    "properties": {"name": {"type": "string", "description": "The skill's name"}},
                    "required": ["name"]},
        fn=read_skill,
    )
