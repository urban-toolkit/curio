"""A tool's id on the wire and back, and the one form of a page of tools.

Curio's own tools and those of node packages have ids of two forms
(``agents/domain/tool_names.py``), and are told of in pages of one form, which
one parser reads (``agents/domain/tool_pages.py``): the base entry's
``tools.md`` and each package's.
"""

from __future__ import annotations

import re

import pytest

from utk_curio.backend.app.agents.domain import agent_text, content, tool_names, tool_pages

PAGE = """# Tools

For whoever edits the page.

## count

Count the rows.

Of what a node gave.

### Native

Count them.

### Parameters

- how_many: The most rows to count.
- shapes: The shapes to count.
- shapes[]: One shape.
- shapes.name: Its name.

### Messages

- tool-round.not-run: Count again.

## tell

Tell of the rows.

## parameters

- nodeId: The node.
"""


# --- A tool's id ------------------------------------------------------------------------


@pytest.mark.parametrize("tool_id, name", [
    ("node.output.read", "node__output__read"),
    ("city.trees/count", "city__trees___count"),
    ("ai.utk.street-trees/count-by-block", "ai__utk__street-trees___count-by-block"),
])
def test_a_tools_id_reads_back_from_its_name_on_the_wire(tool_id, name):
    assert tool_names.wire_name(tool_id) == name and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name)
    assert tool_names.tool_id_of(name) == tool_id


@pytest.mark.parametrize("name", [
    None, 7, "", "delegate", "node_read", "city__trees____count", "city__trees_count", "trees___count",
    "city__trees___count___all", "city__street-trees", "City__trees___count",
])
def test_a_name_no_tool_has_reads_as_none(name):
    assert tool_names.tool_id_of(name) is None


def test_a_packages_tool_and_skill_are_named_by_the_package_and_their_own_name():
    assert tool_names.of_package("city.trees/count") == ("city.trees", "count")
    for named in ("node.read", "widgets", "trees/count", "city.trees/", "City.trees/count", "city.trees@1/count"):
        assert tool_names.of_package(named) is None, named


def test_the_ids_of_a_package_and_of_its_tools_have_the_forms_the_packages_give_them():
    """The agents' grammar of a package's id and of its tool's is the
    packages' own, of a package's folder and a template's id."""
    from utk_curio.backend.app.packages.domain import package_id

    assert tool_names.PACKAGE_ID_RE.pattern.removesuffix("$") + "@(?:0|[1-9][0-9]{0,3})$" == \
        package_id.PACKAGE_DIR_RE.pattern
    assert tool_names.TOOL_ID_RE.pattern.endswith("/" + package_id.TEMPLATE_ID_RE.pattern.strip("^$") + ")$")


def test_a_request_takes_both_forms_and_a_delegation_a_capability_alone():
    for tool in ("node.read", "city.trees/count"):
        request, errors = content.parse_tool_request_verbose({"tool": tool, "params": {"nodeId": "n"}})
        assert (request, errors) == ({"type": "toolRequest", "tool": tool, "params": {"nodeId": "n"}}, [])
    for tool in ("trees/count", "city.trees/count/all", "city.trees"):
        request, errors = content.parse_tool_request_verbose({"tool": tool, "params": {}})
        if tool == "city.trees":  # the form of a tool of Curio's
            assert request is not None
            continue
        assert request is None and "tool id" in errors[0]
    delegation, errors = content.parse_delegate_request_verbose({"capability": "city.trees/count", "inputs": {}})
    assert delegation is None and "capability" in errors[0]


# --- A page of tools --------------------------------------------------------------------


def test_a_page_gives_each_tool_its_texts():
    texts = tool_pages.read(PAGE, "tools.md")
    assert list(texts) == ["count", "tell", tool_pages.SHARED_PARAMETERS]
    count, tell, shared = texts.values()
    assert count.description == "Count the rows.\n\nOf what a node gave." and count.native_description == "Count them."
    assert dict(count.parameters) == {
        "how_many": "The most rows to count.", "shapes": "The shapes to count.", "shapes[]": "One shape.",
        "shapes.name": "Its name.",
    }
    assert dict(count.messages) == {"tool-round.not-run": "Count again."}
    assert (tell.description, tell.native_description, dict(tell.parameters), dict(tell.messages)) == (
        "Tell of the rows.", None, {}, {})
    assert (shared.description, dict(shared.parameters)) == ("", {"nodeId": "The node."})


@pytest.mark.parametrize("old, new, said", [
    ("- how_many: The most", "- how_many The most", "section count: '- how_many The most rows to count.' is no"),
    ("- shapes[]: One", "- shapes: One", "section count gives the parameter 'shapes' twice"),
    ("### Native", "### Parameters", "each at most once"),
    ("### Native", "### Words", "a tool's subsections are Native, Parameters and Messages"),
    ("- tool-round.not-run: Count", "- Not run: Count", "is no '- <message>: <text>' line"),
    ("## tell", "## count", "tools.md has two sections named 'count'"),
])
def test_a_page_of_another_form_is_refused_naming_the_place(old, new, said):
    assert PAGE.count(old) == 1
    with pytest.raises(agent_text.AgentTextError, match=re.escape(said)):
        tool_pages.read(PAGE.replace(old, new), "tools.md")


def test_the_base_entrys_page_and_a_packages_are_read_by_one_parser(monkeypatch):
    from utk_curio.backend.app.agents.application import tools
    from utk_curio.backend.app.packages.repositories.tools import page_texts
    from utk_curio.backend.tests._support import tools_test_package as line_tools

    asked = []
    real = tool_pages.read
    monkeypatch.setattr(tool_pages, "read", lambda text, where: asked.append(where) or real(text, where))
    tools.tool_texts()
    page_texts(line_tools.LINE_TOOLS_DIR)
    assert asked == ["curio:tools.md", "tools.md"]


def test_a_parameter_gets_the_text_of_its_path_wherever_it_is():
    shapes = {"type": "array", "items": {"type": "object", "properties": {
        "name": {"type": "string"}, "sizes": {"type": "array", "items": {"type": "number"}}}}}
    assert tool_pages.paths_of({"shapes": shapes}) == {
        "shapes", "shapes[]", "shapes.name", "shapes.sizes", "shapes.sizes[]"}
    texts = {"shapes": "All.", "shapes[]": "One.", "shapes.name": "Its name.", "shapes.sizes[]": "One size."}
    told = tool_pages.described(shapes, "shapes", texts)
    assert told == {"type": "array", "description": "All.", "items": {
        "type": "object", "description": "One.", "properties": {
            "name": {"type": "string", "description": "Its name."},
            "sizes": {"type": "array", "items": {"type": "number", "description": "One size."}},
        }}}
    assert "description" not in shapes and "description" not in shapes["items"], "the schema is left as it was"
