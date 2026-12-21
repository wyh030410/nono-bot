"""Offline tests for the tool registry and the built-in file tools."""

from __future__ import annotations

from nono.model import parse_completion
from nono.permissions import Permissions
from nono.tools import Tool, ToolRegistry, default_tools


def counting_registry() -> tuple[ToolRegistry, list, list]:
    """A registry with one tool that changes things. Returns the registry,
    the calls that reached the tool, and the calls the person was asked about."""
    ran: list = []
    asked: list = []

    def ask(tool, args):
        asked.append(args)
        return "yes"

    registry = ToolRegistry(Permissions(ask=ask))
    registry.register(Tool(
        name="save", description="",
        parameters={"type": "object",
                    "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
                    "required": ["path"]},
        fn=lambda path, text="": ran.append((path, text)) or "saved",
        changes=True))
    return registry, ran, asked


def args_from(raw: str) -> dict:
    """The arguments the loop would get for a tool call the model wrote as `raw`."""
    payload = {"choices": [{"message": {"tool_calls": [
        {"id": "c1", "function": {"name": "save", "arguments": raw}}]}}]}
    return parse_completion(payload).tool_calls[0].args


def test_arguments_that_are_not_json_are_reported_plainly():
    registry, ran, asked = counting_registry()
    output = registry.execute("save", args_from('{"path": "a.txt",'))
    assert output.startswith("Error: the arguments for save were not valid JSON")
    assert '{"path": "a.txt",' in output
    assert ran == [] and asked == []


def test_arguments_that_are_not_an_object_never_reach_the_person():
    registry, ran, asked = counting_registry()
    output = registry.execute("save", args_from('["a.txt"]'))
    assert output == "Error: the arguments for save must be a JSON object with named values, not list"
    assert ran == [] and asked == []


def test_a_missing_required_argument_is_named():
    registry, ran, asked = counting_registry()
    assert registry.execute("save", {"text": "hi"}) == "Error: save needs path; the call did not run"
    assert ran == [] and asked == []


def test_an_unknown_argument_is_named_with_the_ones_that_exist():
    registry, ran, asked = counting_registry()
    output = registry.execute("save", {"path": "a.txt", "content": "hi"})
    assert output == "Error: save has no argument named content; its arguments are: path, text"
    assert ran == [] and asked == []


def test_good_arguments_are_asked_about_and_run():
    registry, ran, asked = counting_registry()
    assert registry.execute("save", {"path": "a.txt", "text": "hi"}) == "saved"
    assert asked == [{"path": "a.txt", "text": "hi"}]
    assert ran == [("a.txt", "hi")]


def test_a_schema_without_properties_accepts_any_names():
    registry = ToolRegistry()
    registry.register(Tool(name="any", description="", parameters={"type": "object"},
                           fn=lambda **kwargs: ",".join(sorted(kwargs))))
    assert registry.execute("any", {"b": 1, "a": 2}) == "a,b"


def test_read_file_reads_a_whole_small_file(tmp_path):
    (tmp_path / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
    assert default_tools(tmp_path).execute("read_file", {"path": "a.txt"}) == "one\ntwo\n"
