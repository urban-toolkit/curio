"""A package defines tools for Curio's agents: the manifest's block, the files behind it, and each door that checks both.

A package's manifest lists its ``tools`` (``packages/domain/tools.py``), its
``tools.md`` tells an agent of each, and a function of its modules answers each
(``packages/repositories/tools.py``). The manifest's rules are the schema's
too (``docs/schemas/node-package.v4.json``), so every case of a rule JSON
Schema can say runs through both. An install, a publish, an agent's build and a
draft's build refuse a package whose files do not hold its tools, naming what
is wrong, and an export, another install and a node saved into the package keep
the tools and their page. The test package is ``test.line-tools@1``
(``_support/tools_test_package.py``).
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from utk_curio.backend.app.agents.domain import tool_names, tool_pages
from utk_curio.backend.app.packages.domain import tools as package_tools
from utk_curio.backend.app.packages.domain.manifest import ManifestError
from utk_curio.backend.app.packages.repositories.archive import InstallerError, zip_package_tree
from utk_curio.backend.app.packages.repositories.manifests import load_package_manifest
from utk_curio.backend.app.packages.repositories.tools import refusal
from utk_curio.backend.tests._support import tools_test_package as line_tools

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA = json.loads((REPO_ROOT / "docs" / "schemas" / "node-package.v4.json").read_text(encoding="utf-8"))

#: A read on lines with every field a read may have.
READ = {
    "id": "check", "label": "Check a network of lines",
    "description": "Finds the places where the lines a map draws do not join, by kind",
    "effect": "read", "takes": "lines", "function": "line_tools:short_lines",
    "parameters": {"under": {"type": "number", "minimum": 0.5, "maximum": 10}},
    "rows": {"name": "problems", "kinds": ["end", "crossing"]},
}
#: A change on lines with every field a change may have.
CHANGE = {
    "id": "mend", "label": "Mend it", "description": "Mends it", "effect": "change", "takes": "lines",
    "function": "line_tools.short:drop_short", "parameters": {"under": {"type": "integer"}}, "required": ["under"],
    "saves": True,
}
#: The shapes of one fix, as a tool that takes several kinds of fix declares them.
FIXES = {"type": "array", "minItems": 1, "maxItems": 50, "items": {"oneOf": [
    {"type": "object", "required": ["fix", "line", "to"], "properties": {
        "fix": {"type": "string", "enum": ["snap", "join"]}, "line": {"type": "string"}, "to": {"type": "string"}}},
    {"type": "object", "required": ["fix", "line"], "properties": {
        "fix": {"type": "string", "enum": ["remove"]}, "line": {"type": "string"},
        "shorterThan": {"type": "number", "exclusiveMinimum": 0, "maximum": 200}}},
]}}


def _schema_errors(tools: list) -> list[str]:
    """What the published schema says of a package whose ``tools`` are *tools*."""
    from jsonschema import Draft202012Validator

    raw = {**line_tools.manifest(), "tools": tools}
    return [error.message for error in Draft202012Validator(SCHEMA).iter_errors(raw)]


def _with_tools(folder: Path, tools: list) -> Path:
    return line_tools.copied(folder, change=lambda raw: raw.update(tools=tools))


# --- The manifest's block ----------------------------------------------------------------


@pytest.mark.parametrize("tools", [
    [], [READ], [CHANGE], [READ, CHANGE],
    [{**READ, "takes": "output"}],
    [{key: value for key, value in READ.items() if key not in ("parameters", "rows")}],
    [{**READ, "rows": {"name": "found"}}],
    [{**CHANGE, "takes": "output", "saves": False}],
    [{**CHANGE, "parameters": {"kinds": {"type": "string"}, "tool": {"type": "string"}}, "required": []}],
    [{**READ, "function": "line_tools.short:short_lines", "label": "A" * 60, "description": "é" * 160}],
    [{**READ, "parameters": {"fixes": FIXES, "deep_down": {"type": "object", "properties": {
        "names": {"type": "array", "uniqueItems": True, "items": {"type": "string", "minLength": 1, "maxLength": 9}},
        "on": {"type": "boolean"}, "sizes": {"type": "array", "items": {"type": "integer", "enum": [1, 2]}}}}}}],
    [{**READ, "id": f"tool-{n}"} for n in range(8)],
], ids=["none", "a-read", "a-change", "both", "on-an-output", "the-least", "rows-with-no-kind", "a-change-of-an-output",
        "kinds-of-a-change", "the-longest", "every-keyword", "eight"])
def test_a_manifest_that_keeps_the_rules_is_read_and_passes_the_schema(tmp_path, tools):
    manifest = load_package_manifest(_with_tools(tmp_path, tools))
    assert [tool.tool_id for tool in manifest.tools] == [tool["id"] for tool in tools]
    for read, written in zip(manifest.tools, tools):
        assert (read.label, read.description, read.effect, read.takes) == (
            written["label"], written["description"], written["effect"], written["takes"])
        assert f"{read.module}:{read.function}" == written["function"]
        assert (dict(read.parameters), list(read.required)) == (written.get("parameters", {}), written.get("required", []))
        rows = written.get("rows")
        assert read.rows == (package_tools.ToolRows(rows["name"], tuple(rows.get("kinds", ()))) if rows else None)
        assert read.saves is written.get("saves", False)
    assert _schema_errors(tools) == []


#: Each way a tool breaks the manifest's rules, what the refusal names, and
#: whether JSON Schema can say the rule too.
BROKEN = {
    "an-id-with-capitals": ({**READ, "id": "Check"}, "tools[0].id must match", True),
    "an-id-with-an-underscore": ({**READ, "id": "check_all"}, "tools[0].id must match", True),
    "no-id": ({key: value for key, value in READ.items() if key != "id"}, "tools[0].id must match", True),
    "a-label-too-long": ({**READ, "label": "A" * 61}, "tools[0].label must be one line of plain text", True),
    "no-label": ({**READ, "label": "  "}, "tools[0].label must be one line of plain text", True),
    "a-label-of-two-lines": ({**READ, "label": "Check\nit"}, "tools[0].label must be one line of plain text", False),
    "a-description-too-long": ({**READ, "description": "A" * 161}, "at most 160 characters", True),
    "another-effect": ({**READ, "effect": "write"}, "tools[0].effect must be one of read, change", True),
    "another-taking": ({**READ, "takes": "areas"}, "tools[0].takes must be one of lines, output", True),
    "a-function-with-no-module": ({**READ, "function": "check"}, "tools[0].function must be '<module>:<name>'", True),
    "a-path-for-a-module": ({**READ, "function": "sources/a.py:check"}, "tools[0].function must be", True),
    "a-field-of-another-name": ({**READ, "doing": "Checking"}, "tools[0] holds doing", True),
    "rows-of-a-change": ({**CHANGE, "rows": {"name": "problems"}}, "tools[0].rows: only a tool that reads", True),
    "rows-with-no-name": ({**READ, "rows": {"kinds": ["end"]}}, "tools[0].rows.name must match", True),
    "no-kinds-of-row": ({**READ, "rows": {"name": "problems", "kinds": []}}, "tools[0].rows.kinds must list", True),
    "a-kind-twice": ({**READ, "rows": {"name": "a", "kinds": ["end", "end"]}}, "tools[0].rows.kinds must list", True),
    "a-read-that-saves": ({**READ, "saves": True}, "tools[0].saves: only a tool that changes lines", True),
    "a-save-of-an-output": ({**CHANGE, "takes": "output"}, "tools[0].saves: only a tool that changes lines", True),
    "a-parameter-required-that-is-none": ({**READ, "required": ["over"]}, "tools[0].required must list", False),
    "a-parameter-that-is-no-name": ({**READ, "parameters": {"how-far": {"type": "number"}}}, "no name of a Python", True),
    "a-parameter-that-is-a-keyword": ({**READ, "parameters": {"class": {"type": "number"}}}, "no name of a Python", False),
    "two-types": ({**READ, "parameters": {"a": {"type": ["number", "null"]}}}, "parameters.a.type must be one of", True),
    "a-keyword-of-another-type": ({**READ, "parameters": {"a": {"type": "string", "minimum": 1}}}, "a holds minimum", True),
    "a-pattern": ({**READ, "parameters": {"a": {"type": "string", "pattern": "x"}}}, "parameters.a holds pattern", True),
    "a-text-of-a-parameter": ({**READ, "parameters": {"a": {"type": "string", "description": "x"}}}, "tools.md", True),
    "a-value-of-another-type": ({**READ, "parameters": {"a": {"type": "integer", "enum": [1, "2"]}}}, "a.enum must", True),
    "bounds-the-wrong-way": ({**READ, "parameters": {"a": {"type": "number", "minimum": 2, "maximum": 1}}},
                             "its minimum is above its maximum", False),
    "a-bound-that-no-number-holds": ({**READ, "parameters": {"a": {"type": "number", "maximum": 10 ** 400}}},
                                     "a.maximum must be a number", False),
    "a-value-that-no-number-holds": ({**READ, "parameters": {"a": {"type": "integer", "enum": [10 ** 400]}}}, "a.enum must", False),
    "a-parameter-a-selection-of-its-rows-takes": ({**READ, "parameters": {"kinds": {"type": "string"}}},
                                                  "tools[0].parameters declares kinds", True),
    "another-a-selection-of-its-rows-takes": ({**READ, "parameters": {"tool": {"type": "string"}}},
                                              "tools[0].parameters declares tool", True),
    "a-list-of-anything": ({**READ, "parameters": {"a": {"type": "array"}}}, "parameters.a.items must be an object", True),
    "an-object-of-anything": ({**READ, "parameters": {"a": {"type": "object"}}}, "a.properties must be an object", True),
    "one-shape": ({**READ, "parameters": {"a": {"oneOf": [FIXES["items"]["oneOf"][0]]}}}, "a.oneOf must list two", True),
    "shapes-that-are-no-objects": ({**READ, "parameters": {"a": {"oneOf": [{"type": "string"}, {"type": "number"}]}}},
                                   "a.oneOf[0] must be an object", True),
    "shapes-that-disagree": ({**READ, "parameters": {"a": {"oneOf": [
        {"type": "object", "properties": {"to": {"type": "string"}}},
        {"type": "object", "properties": {"to": {"type": "number"}}}]}}}, "gives to two types, string and number", False),
}


@pytest.mark.parametrize("name", BROKEN)
def test_a_manifest_that_breaks_a_rule_is_refused_and_fails_the_schema(tmp_path, name):
    tool, said, schema_says_so = BROKEN[name]
    with pytest.raises(ManifestError) as refused:
        load_package_manifest(_with_tools(tmp_path, [tool]))
    assert said in str(refused.value), str(refused.value)
    assert bool(_schema_errors([tool])) is schema_says_so


@pytest.mark.parametrize("name", package_tools.CURIO_PARAMETERS)
def test_a_tool_declares_no_parameter_curio_adds(tmp_path, name):
    tool = {**READ, "parameters": {name: {"type": "string"}}}
    with pytest.raises(ManifestError, match=f"declares {name}, which Curio adds itself"):
        load_package_manifest(_with_tools(tmp_path, [tool]))
    assert _schema_errors([tool])


@pytest.mark.parametrize("name", package_tools.ANSWER_FIELDS)
def test_a_tool_calls_its_rows_by_no_name_of_another_part_of_the_answer(tmp_path, name):
    tool = {**READ, "rows": {"name": name}}
    with pytest.raises(ManifestError, match=f"rows.name {name} is what Curio calls another part of an answer"):
        load_package_manifest(_with_tools(tmp_path, [tool]))
    assert _schema_errors([tool])


@pytest.mark.parametrize("tools, said", [
    ([{**READ, "id": f"tool-{n}"} for n in range(9)], "tools lists 9 tools: a package defines at most 8"),
    ([READ, {**CHANGE, "id": READ["id"]}], "tools[1].id 'check' is another tool's"),
    ([{**READ, "id": "row-count"}], "tools[0].id 'row-count' is a template's id"),
    ({"check": READ}, "tools must be a list of tools"),
    (["check"], "tools[0] must be an object"),
])
def test_the_tools_of_a_package_are_few_and_each_has_an_id_of_its_own(tmp_path, tools, said):
    with pytest.raises(ManifestError) as refused:
        load_package_manifest(_with_tools(tmp_path, tools))
    assert said in str(refused.value), str(refused.value)


def _nested(levels: int) -> dict:
    """A list of lists, *levels* deep."""
    schema: dict = {"type": "string"}
    for _ in range(levels - 1):
        schema = {"type": "array", "items": schema}
    return schema


def test_a_parameter_nests_and_the_parameters_grow_only_so_far(tmp_path):
    deepest = {**READ, "parameters": {"a": _nested(package_tools.MAX_DEPTH)}}
    assert load_package_manifest(_with_tools(tmp_path / "deepest", [deepest])).tools
    for name, parameters, said in (
        ("deeper", {"a": _nested(package_tools.MAX_DEPTH + 1)}, "is nested more than 5 deep"),
        ("larger", {f"a{n}": {"type": "string", "enum": ["x" * 90]} for n in range(80)}, "characters: at most 8,000"),
    ):
        with pytest.raises(ManifestError, match=said):
            load_package_manifest(_with_tools(tmp_path / name, [{**READ, "parameters": parameters}]))


def test_the_name_an_agent_calls_a_tool_by_takes_at_most_64_characters(tmp_path):
    """The whole name counts: the package's id, each dot of it two characters,
    three between the two ids, and the tool's."""
    package_id = "test.a-package-with-quite-a-long-name-of-its-own"
    room = tool_names.WIRE_NAME_MAX - len(tool_names.wire_name(f"{package_id}/"))

    def written(length: int) -> Path:
        return line_tools.copied(tmp_path / str(length), package_id=package_id,
                                 change=lambda raw: raw.update(tools=[{**READ, "id": "a" * length}]))

    (tool,) = load_package_manifest(written(room)).tools
    assert len(tool_names.wire_name(f"{package_id}/{tool.tool_id}")) == 64
    with pytest.raises(ManifestError, match="65 characters, and a name takes at most 64"):
        load_package_manifest(written(room + 1))


def test_curio_adds_the_parameters_that_say_where_a_call_works_and_which_rows_it_lists(tmp_path):
    def added(tool: dict) -> tuple[str, ...]:
        return package_tools.parse_tools([tool])[0].added

    assert added(READ) == ("nodeId", "view", "layer", "key", "kind", "from")
    assert added({**READ, "rows": {"name": "found"}}) == ("nodeId", "view", "layer", "key", "from")
    assert added({**READ, "takes": "output", "rows": {"name": "found"}}) == ("nodeId", "from")
    assert added(CHANGE) == ("nodeId", "view", "layer", "key", "save")
    assert added({**CHANGE, "saves": False}) == ("nodeId", "view", "layer", "key")
    assert added({**CHANGE, "takes": "output", "saves": False}) == ("nodeId", "view", "layer")


def test_the_parameters_curio_adds_have_schemas_of_their_own():
    (read, change) = package_tools.parse_tools([READ, CHANGE])
    text = {"type": "string", "minLength": 1}
    assert read.curios == {
        "nodeId": text, "view": text, "layer": text, "key": text,
        "kind": {"type": "string", "enum": ["end", "crossing"]}, "from": {"type": "integer", "minimum": 1}}
    assert read.offered_curios == {
        **{name: {"type": "string"} for name in ("nodeId", "view", "layer", "key")},
        "kind": {"type": "string", "enum": ["end", "crossing"]}, "from": {"type": "integer"}}
    assert change.curios["save"] == change.offered_curios["save"] == {"type": "boolean"}
    assert read.said_by_curio == (*package_tools.ANSWER_FIELDS, "problems")
    assert change.said_by_curio == package_tools.ANSWER_FIELDS


@pytest.mark.parametrize("name, fits, does_not", [
    ("under", [0.5, 10, 3], [0.4, 10.5, "3", True, float("nan"), float("inf")]),
    ("fixes", [[{"fix": "snap", "line": "a", "to": "b"}], [{"fix": "remove", "line": "a", "shorterThan": 9.5}]],
     [[], {"fix": "remove", "line": "a"}, [{"fix": "snap", "line": "a"}], [{"fix": "remove", "line": "a", "to": "b"}],
      [{"fix": "remove", "line": "a", "why": "short"}], [{"fix": "remove", "line": "a", "shorterThan": 0}]]),
    ("kind", ["end"], ["part", "", 1]),
    ("from", [1, 101], [0, 1.5, "1", True]),
    ("layer", ["input_0"], ["", 0, ["input_0"]]),
])
def test_a_calls_parameters_are_checked_by_the_shapes_the_manifest_gives(name, fits, does_not):
    """Its own and those Curio adds. An object holds what one of its shapes
    names and nothing else, and what does not fit is answered with the schema
    as the manifest writes it."""
    (tool,) = package_tools.parse_tools([{**READ, "parameters": {**READ["parameters"], "fixes": FIXES}}])
    schema = {**tool.curios, **tool.parameters}[name]

    assert [tool.problem_in(name, value) for value in fits] == [None] * len(fits)
    assert [tool.problem_in(name, value) for value in does_not] == [schema] * len(does_not)
    assert tool.parameters == {**READ["parameters"], "fixes": FIXES}, "a check changes no schema"


def test_the_entries_of_a_list_that_do_not_fit_are_told_by_their_numbers():
    """Each held to the schema of one. A list that does not fit by itself, and
    a value that is no list, have none."""
    few = {"type": "array", "maxItems": 2, "items": {"type": "integer", "minimum": 1}}
    (tool,) = package_tools.parse_tools([{**READ, "parameters": {"fixes": FIXES, "few": few}}])
    fits = {"fix": "snap", "line": "a", "to": "b"}

    assert tool.entries_that_do_not_fit("fixes", [fits, "snap a onto b", fits, {**fits, "why": "short"}]) == (
        [2, 4], FIXES["items"])
    assert tool.entries_that_do_not_fit("few", [1, 0]) == ([2], few["items"])
    assert [tool.entries_that_do_not_fit(name, value)[0] for name, value in (
        ("few", [1, 0, 2]), ("few", 3), ("few", [1, 2]), ("layer", ""))] == [[]] * 4


def test_the_shapes_of_a_oneof_are_offered_as_one_object():
    (tool,) = package_tools.parse_tools([{**READ, "parameters": {"fixes": FIXES}}])
    assert tool.offered == {"fixes": {"type": "array", "items": {
        "type": "object", "required": ["fix", "line"], "properties": {
            "fix": {"type": "string", "enum": ["snap", "join", "remove"]},
            "line": {"type": "string"},
            "to": {"type": "string"},
            "shorterThan": {"type": "number"},
        }}}}
    assert tool.parameters["fixes"] == FIXES, "a call is checked by the shapes the manifest gives"
    assert tool_pages.paths_of(tool.offered) == {
        "fixes", "fixes[]", "fixes.fix", "fixes.line", "fixes.to", "fixes.shorterThan"}


def test_a_parameter_is_offered_in_the_keywords_curios_own_tools_use():
    """Whatever a manifest may say of a parameter, a model is offered the
    keywords it is offered of Curio's own tools, and the manifest keeps the
    others, which a call is checked by."""
    from utk_curio.backend.app.agents.application.tools import REGISTRY

    def keywords(schemas) -> set:
        """The keywords *schemas* use, of their parts too, and of what they
        list the values."""
        found: set = set()
        for schema in schemas:
            found |= {(key, schema["type"]) if key == "enum" else key for key in schema}
            found |= keywords([schema["items"]] if "items" in schema else [])
            found |= keywords(schema.get("properties", {}).values())
        return found

    every = {
        "fixes": FIXES, "name": {"type": "string", "minLength": 1, "maxLength": 9, "enum": ["a", "b"]},
        "size": {"type": "integer", "enum": [1, 2], "exclusiveMaximum": 9}, "on": {"type": "boolean", "enum": [True]},
        "far": {"type": "number", "minimum": 0.5, "maximum": 10},
        "where": {"type": "object", "required": ["at"], "properties": {"at": {
            "type": "array", "uniqueItems": True, "minItems": 2, "maxItems": 2, "items": {"type": "number"}}}},
    }
    (tool,) = package_tools.parse_tools([{**READ, "parameters": every}])
    assert keywords(tool.offered.values()) <= keywords(contract.parameters for contract in REGISTRY.values())
    assert tool.offered["name"] == {"type": "string", "enum": ["a", "b"]}
    assert tool.offered["where"] == {"type": "object", "required": ["at"], "properties": {
        "at": {"type": "array", "items": {"type": "number"}}}}
    assert dict(tool.parameters) == every


# --- The files behind the tools -----------------------------------------------------------


def _package(folder: Path, *, files: dict[str, str | None] | None = None, change=None) -> Path:
    """The test package in *folder*, with *files* written over its own, or
    taken out when None."""
    root = line_tools.copied(folder, change=change)
    for name, body in (files or {}).items():
        path = root / name
        if body is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    return root


def _page(old: str, new: str) -> dict[str, str]:
    """The test package's page with *old* as *new*."""
    text = (line_tools.LINE_TOOLS_DIR / "tools.md").read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    return {"tools.md": text.replace(old, new)}


def _module(old: str, new: str) -> dict[str, str]:
    """The test package's module of the short lines with *old* as *new*."""
    name = "sources/line_tools/short.py"
    text = (line_tools.LINE_TOOLS_DIR / name).read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    return {name: text.replace(old, new)}


def _tool(index: int, **fields):
    """A change of the manifest's tool at *index*."""
    return lambda raw: raw["tools"][index].update(fields)


#: Each way the files of a package do not hold its tools: what changes in the
#: test package, and what the refusal says.
FILES = {
    "no-page": ({"files": {"tools.md": None}}, "tools.md is missing"),
    "a-page-and-no-tools": ({"change": lambda raw: raw.pop("tools")},
                            "tools.md tells agents of tools, and manifest.json defines none"),
    "a-tool-with-no-section": ({"files": _page("## count\n", "## rows\n")}, "tools.md has no section count"),
    "a-section-of-no-tool": ({"files": _page("## count\n", "## rows\n")},
                             "tools.md has a section rows, which is no tool of manifest.json"),
    "a-section-that-says-nothing": (
        {"files": _page("Count the rows of what a node gave. Params: {\"nodeId\": \"...\"}, the node, which defaults to "
                        "the one this agent is attached to. Returns summary, a sentence for the user. It changes "
                        "nothing.\n", "")},
        "tools.md, section count says nothing of what the tool does"),
    "a-description-too-long-for-native-tools": (
        {"files": _page("Count the rows of what a node gave.", "Count the rows of what a node gave. " + "a " * 600)},
        "a shorter one goes under ### Native"),
    "a-parameter-with-no-text": ({"files": _page("- keep: Lines to leave as they are, by their ids, up to 20.\n", "")},
                                 "tools.md, section drop-short tells nothing of the parameter keep"),
    "a-text-of-no-parameter": ({"files": _page("- keep: Lines", "- keeping: Lines")},
                               "tells of the parameter keeping, which the tool does not take"),
    "a-shared-text-of-no-parameter": (
        {"files": _page("- under: The length in metres, from 0.5 to 100.\n", "- over: The length.\n")},
        "section parameters tells of the parameter over, which no tool takes"),
    "a-line-of-another-form": ({"files": _page("- keep: Lines", "keep: Lines")}, "is no '- <parameter>: <text>' line"),
    "a-subsection-of-another-name": ({"files": _page("### Native\n\nTake", "### Natively\n\nTake")},
                                     "a tool's subsections are Native, Parameters and Messages"),
    "words-for-a-message-curio-has-not": (
        {"files": _page("- keep: Lines to leave as they are, by their ids, up to 20.\n",
                        "- keep: Lines to leave.\n\n### Messages\n\n- lines.none-here: No lines.\n")},
        "tools.md, section drop-short: Curio has no message lines.none-here"),
    "words-with-a-place-curio-does-not-fill": (
        {"files": _page("- keep: Lines to leave as they are, by their ids, up to 20.\n",
                        "- keep: Lines to leave.\n\n### Messages\n\n- tool-round.not-available: No {layer}.\n")},
        "the message tool-round.not-available has no value for {layer}"),
    "a-tool-called-parameters": ({"change": _tool(0, id="parameters")}, "no tool can be called parameters"),
    "a-module-it-does-not-ship": ({"change": _tool(0, function="line_toolbox:count_rows")},
                                  "the package ships no module line_toolbox in sources/"),
    "a-module-of-pythons": ({"change": _tool(0, function="os:getcwd")}, "the package ships no module os"),
    "a-name-its-all-lacks": ({"change": _tool(1, function="line_tools.short:_short")},
                             "line_tools.short:_short, which the module's __all__ does not list"),
    "a-module-with-no-all": ({"files": _module('__all__ = ["drop_short", "pick_short", "short_lines"]\n', ""),
                              "change": _tool(1, function="line_tools.short:short_lines")},
                             "which the module's __all__ does not list"),
    "a-name-that-is-no-function": (
        {"files": _module('__all__ = ["drop_short", "pick_short", "short_lines"]\n', '__all__ = ["LIMIT"]\n\nLIMIT = 5\n'),
         "change": _tool(1, function="line_tools.short:LIMIT")},
        "line_tools.short defines no public function named 'LIMIT'"),
    "a-module-that-does-not-parse": ({"files": _module("def short_lines(lines, *, under=5.0):", "def short_lines(lines"),
                                      "change": _tool(1, function="line_tools.short:short_lines")},
                                     "line_tools.short does not parse"),
    "a-function-of-any-number-of-values": ({"files": _module("under=5.0", "under=5.0, **more")}, "takes **more"),
    "a-function-with-no-place-for-the-lines": (
        {"files": _module("def short_lines(lines, *, under=5.0):", "def short_lines(*, under=5.0):")},
        "which has no first parameter for the lines the tool takes"),
    "a-function-without-the-parameter": ({"files": _module("under=5.0", "over=5.0")},
                                         "which takes no parameter under by its name"),
    "a-parameter-nothing-requires": ({"change": _tool(2, required=[])},
                                     "which cannot be called without under, and the tool's required does not list it"),
}


def test_the_test_package_holds_what_its_manifest_says(tmp_path):
    root = line_tools.LINE_TOOLS_DIR
    manifest = load_package_manifest(root)
    assert refusal(root, manifest) is None
    assert [f"{manifest.package_id}/{tool.tool_id}" for tool in manifest.tools] == [
        *line_tools.READS, *line_tools.CHANGES]
    assert (manifest.dir_name, manifest.name) == (line_tools.LINE_TOOLS, line_tools.LINE_TOOLS_NAME)


@pytest.mark.parametrize("name", FILES)
def test_a_package_whose_files_do_not_hold_its_tools_is_refused_everywhere(tmp_curio, tmp_path, name):
    """An install and a publish name the problem and leave nothing behind, and
    an agent's build and a draft built from the package fail with it too."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
    from utk_curio.backend.app.packages.builder.factory import FactoryError, build_package_archive
    from utk_curio.backend.app.packages.builder.packager import PackagerError, validate_archive
    from utk_curio.backend.app.packages.repositories.catalog_dir import publish_package_archive_to_catalog_dir
    from utk_curio.backend.app.packages.repositories.store import package_dir

    broken, said = FILES[name]
    root = _package(tmp_path / "package", **broken)
    archive = zip_package_tree(root)
    catalog = tmp_path / "catalog"
    raw = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    for refused, call in (
        (InstallerError, lambda: install_package_from_archive("guest", archive)),
        (InstallerError, lambda: publish_package_archive_to_catalog_dir(archive, catalog)),
        (PackagerError, lambda: validate_archive(archive)),
        (FactoryError, lambda: build_package_archive({"manifest": raw, "sources": {}}, onto=root)),
    ):
        with pytest.raises(refused) as raised:
            call()
        assert said in str(raised.value), str(raised.value)
    assert not package_dir("guest", line_tools.LINE_TOOLS).exists()
    assert not (catalog / line_tools.LINE_TOOLS).exists()


def test_a_module_is_checked_by_its_text(tmp_path):
    mark = tmp_path / "ran"
    root = _package(tmp_path / "package", files=_module(
        '__all__ = ["drop_short", "pick_short", "short_lines"]\n',
        f'__all__ = ["drop_short", "pick_short", "short_lines"]\n\nopen({str(mark)!r}, "w").close()\nraise SystemExit("ran")\n'))
    assert refusal(root, load_package_manifest(root)) is None
    assert not mark.exists()


def test_a_page_too_large_or_not_utf8_is_refused(tmp_path):
    for name, body, said in (
        ("large", b"# Tools\n" + b"a" * (64 * 1024), "tools.md is larger than 64 KiB"),
        ("bytes", b"# Tools\n\xff\xfe", "tools.md is not UTF-8 text"),
    ):
        root = _package(tmp_path / name)
        (root / "tools.md").write_bytes(body)
        assert said in refusal(root, load_package_manifest(root))


# --- The tools travel with their package ---------------------------------------------------


def _held(root: Path) -> tuple[list, str]:
    """The tools a package's manifest lists and its page, as its folder holds them."""
    raw = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    return raw.get("tools"), (root / "tools.md").read_text(encoding="utf-8")


@pytest.fixture()
def installed(tmp_curio):
    """The test package installed for the guest, from its archive."""
    from utk_curio.backend.app.packages.application.store_install import install_package_from_archive
    from utk_curio.backend.app.packages.repositories.store import package_dir

    install_package_from_archive("guest", zip_package_tree(line_tools.LINE_TOOLS_DIR))
    return package_dir("guest", line_tools.LINE_TOOLS)


def test_an_install_an_export_and_another_install_keep_the_tools_and_their_page(installed):
    from utk_curio.backend.app.packages.application.store_install import (
        export_package_archive,
        install_package_from_archive,
    )
    from utk_curio.backend.app.packages.repositories.store import package_dir

    written = _held(line_tools.LINE_TOOLS_DIR)
    assert _held(installed) == written
    recorded = json.loads((installed / "integrity.json").read_text(encoding="utf-8"))["sha256"]
    assert "tools.md" in recorded and "sources/line_tools/short.py" in recorded
    archive = export_package_archive("guest", line_tools.LINE_TOOLS)
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        assert "tools.md" in zf.namelist()
    install_package_from_archive("7", archive)
    assert _held(package_dir("7", line_tools.LINE_TOOLS)) == written


def _draft(template: dict, code: str) -> dict:
    """What Save as package node sends for a node saved into the test package:
    its own templates and the node's, and no word of the package's tools."""
    raw = line_tools.manifest()
    del raw["tools"]
    raw["templates"] = [*(t for t in raw["templates"] if t["id"] != template["id"]), template]
    source = f"{template['id']}.py"
    template["source"] = f"sources/{source}"
    return {"manifest": raw, "saved": template["id"], "sources": {template["id"]: {"filename": source, "code": code}}}


@pytest.mark.parametrize("template_id", ["row-count", "second-count"], ids=["in-place", "beside"])
def test_a_node_saved_into_the_package_keeps_its_tools_and_their_page(installed, template_id):
    from utk_curio.backend.app.packages.application.factory_install import install_draft

    before = _held(installed)
    node = {**line_tools.manifest()["templates"][0], "id": template_id, "label": "Count"}
    install_draft("guest", _draft(node, "return len(input_0)\n"), replace=True)
    assert _held(installed) == before
    manifest = load_package_manifest(installed)
    assert template_id in {template.template_id for template in manifest.templates}
    assert refusal(installed, manifest) is None


def test_a_node_saved_under_a_tools_id_is_refused_and_the_package_stays(installed):
    from utk_curio.backend.app.packages.application.factory_install import install_draft
    from utk_curio.backend.app.packages.builder.factory import FactoryError

    before = _held(installed)
    node = {**line_tools.manifest()["templates"][0], "id": "count", "label": "Count"}
    with pytest.raises(FactoryError, match="'count' is a template's id"):
        install_draft("guest", _draft(node, "return 1\n"), replace=True)
    assert _held(installed) == before


def test_an_agents_extension_that_drops_a_tool_is_refused(installed):
    from utk_curio.backend.app.packages.builder.extension import (
        ExtensionError,
        plan_extension,
        snapshot_installed_package,
    )
    from utk_curio.backend.app.packages.builder.models import parse_build_request

    snapshot = snapshot_installed_package("guest", line_tools.LINE_TOOLS)
    raw = json.loads((installed / "manifest.json").read_text(encoding="utf-8"))

    def plan(tools: list):
        return plan_extension(snapshot, parse_build_request({
            "mode": "extend", "target": line_tools.LINE_TOOLS, "baseDigest": snapshot.base_digest,
            "manifest": {**raw, "version": "1.1.0", "tools": tools}, "files": {},
        }))

    assert "tools.md" in plan(raw["tools"]).files_preserved
    dropped = sorted(tool["id"] for tool in raw["tools"][1:])
    assert len(dropped) > 1
    with pytest.raises(ExtensionError, match=re.escape(f"drops the installed tool(s) {dropped}")):
        plan(raw["tools"][:1])


# --- What a listing shows of them -----------------------------------------------------------


def test_a_listing_shows_a_packages_tools_and_skills_for_agents(installed, caplog):
    from utk_curio.backend.app.packages.application.catalog import installed_package_payloads

    def listed() -> dict:
        (payload,) = [row for row in installed_package_payloads("guest") if row["dirName"] == line_tools.LINE_TOOLS]
        return payload

    payload = listed()
    assert payload["tools"] == [
        {"id": "count", "label": "Count rows", "description": "Counts the rows of what a node gave", "effect": "read"},
        {"id": "short-lines", "label": "Find short lines", "effect": "read",
         "description": "Finds the lines of a layer a map draws that are shorter than a length"},
        {"id": "drop-short", "label": "Take out short lines", "effect": "change",
         "description": "Takes out the lines of a layer that are shorter than a length"},
        {"id": "set-to-count", "label": "Set a widget to the count", "effect": "change",
         "description": "Sets a widget of a node to how many rows the node gave"},
        {"id": "pick-short", "label": "Select short lines", "effect": "change",
         "description": "Selects the lines of a layer a map draws that are shorter than a length"},
    ]
    (skill,) = payload["skills"]
    assert skill["name"] == line_tools.SKILL and skill["description"].startswith("Use this skill when")
    # A skill that no longer reads leaves the package in its listing.
    (installed / "skills" / line_tools.SKILL / "SKILL.md").write_text("no frontmatter", encoding="utf-8")
    payload = listed()
    assert payload["skills"] == [] and len(payload["tools"]) == len(line_tools.manifest()["tools"])
    assert any("its package's listing leaves it out" in record.getMessage() for record in caplog.records)


def test_a_shipped_package_lists_its_skill_and_a_package_with_neither_lists_none():
    from utk_curio.backend.app.packages.application.catalog import _listing_payload

    def shown(dir_name: str) -> tuple[list, list]:
        folder = REPO_ROOT / "packages" / dir_name
        payload = _listing_payload(load_package_manifest(folder), folder)
        return payload["tools"], [skill["name"] for skill in payload["skills"]]

    assert shown("curio.rasterization@1") == ([], ["rasterization"])
    assert shown("curio.weather@1") == ([], [])
