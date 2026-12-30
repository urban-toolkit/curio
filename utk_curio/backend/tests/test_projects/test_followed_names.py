"""The names a dataflow's texts call tables by follow a connection that an agent
or a program takes out (``projects/followed_names.py``), by the canvas's own
code, which Node runs: a chart's and a map's document, a Map Editor's edits and
a Data Export's part.

The cases are ``utils/references/followedNames.cases.json``, whose other half,
``dataPoolByTabs.test.tsx``, follows the same on the canvas and reads what the
page calls each table before and after. Here only the types of the outputs are
known, so where one may hold several tables a name after it can say no more than
that (``untold``). ``test_collaboration/test_program_changes.py`` makes a
program's change, and ``test_agents/test_followed_names.py`` an agent's.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from utk_curio.backend.app.projects import followed_names
from utk_curio.backend.app.projects.template_grammars import TemplateGrammars
from utk_curio.common import autk_data_compiler

REPO_ROOT = Path(__file__).resolve().parents[4]
CASES = json.loads((
    REPO_ROOT / "utk_curio/frontend/urban-workflows/src/utils/references/followedNames.cases.json"
).read_text(encoding="utf-8"))["cases"]
PACKAGES = TemplateGrammars(None, roots=[REPO_ROOT / "packages"])

PYTHON, POOL, VIEW = "curio.builtin/python-computation@1", "curio.builtin/data-pool@1", "curio.builtin/vis-simple@1"
MAP, CHART = "curio.builtin/autk-grammar@1", "curio.builtin/vis-vega@1"
MAP_EDITOR, DATA_EXPORT = "curio.builtin/edit-features@1", "curio.builtin/data-export@1"
GONE = "[!! input_? !!]"


def _map(*names: str) -> str:
    return json.dumps({"map": {"layerRefs": [{"dataRef": name} for name in names]}})


def _chart(name: str) -> str:
    return json.dumps({"data": {"name": name}, "mark": "bar"})


def _edits(*layers: str) -> str:
    lines = [f'    {{"op": "remove", "layer": "{layer}", "ids": ["x"]}},' for layer in layers]
    return "\n".join(["return curio_edit_features(input_0, [", *lines, '], key="name")', ""])


def _named(code: str) -> list:
    """What *code*, a map's document or a Map Editor's call, calls its tables, None for one that is gone."""
    names = re.findall(r'"(?:dataRef|layer)": "([^"]*)"', code)
    return [None if name in (GONE, "input_?") else name for name in names]


def _flow(below: dict, readers: dict) -> tuple[dict, dict]:
    """The dataflow of *below*, a case's pool or view, feeding *readers*, the
    fields of each by its id, and the data type of each output in it."""
    nodes, edges, kinds = [], [], {}

    def add(one: dict) -> str:
        node_id, fed = f"node-{len(nodes)}", one.get("pool") or one.get("view") or []
        nodes.append({"id": node_id, "type": POOL if "pool" in one else VIEW if "view" in one else PYTHON, "content": ""})
        if not fed:
            kinds[node_id] = one["dataType"]
        for at, each in enumerate(fed):
            edges.append({"id": f"{node_id}-{at}", "source": add(each), "target": node_id, "targetHandle": f"in_{at}" if at else "in"})
        return node_id

    top = add(below)
    nodes += [{"id": node_id, **fields} for node_id, fields in readers.items()]
    edges += [{"id": f"to-{node_id}", "source": top, "target": node_id, "targetHandle": "in"} for node_id in readers]
    return {"nodes": nodes, "edges": edges}, kinds


def _without(flow: dict, *edge_ids: str) -> dict:
    return {**copy.deepcopy(flow), "edges": [edge for edge in flow["edges"] if edge["id"] not in edge_ids]}


def _followed(was: dict, now: dict, kinds: dict) -> dict:
    """*now*'s nodes by their ids once the names in them followed."""
    followed_names.follow(was, now, lambda: kinds, packages=PACKAGES)
    return {node["id"]: node for node in now["nodes"]}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_each_text_follows_its_table_or_says_it_is_gone(case):
    untold = case.get("untold", {})
    names, parts = untold.get("names", case["names"]), {**case["parts"], **untold.get("parts", {})}
    edits = untold.get("edits", {**names, **case.get("edits", {})})
    flow, kinds = _flow(case["below"], {
        "map": {"type": MAP, "content": _map(*names)},
        "editor": {"type": MAP_EDITOR, "content": _edits(*edits)},
        **{f"part {at}": {"type": DATA_EXPORT, "content": "return curio_export(input_0)",
                          "metadata": {"widgets": [{"name": "part", "type": "text", "value": value}]}}
           for at, value in enumerate(parts)},
    })
    gone = "node-0"
    for at in case["goes"][:-1]:
        gone = next(edge["source"] for edge in flow["edges"] if edge["id"] == f"{gone}-{at}")

    nodes = _followed(flow, _without(flow, f"{gone}-{case['goes'][-1]}"), kinds)

    assert dict(zip(names, _named(nodes["map"]["content"]))) == names
    assert dict(zip(edits, _named(nodes["editor"]["content"]))) == edits
    assert {value: nodes[f"part {at}"]["metadata"]["widgets"][0]["value"] for at, value in enumerate(parts)} == parts


@pytest.mark.parametrize("goes, left", [
    (2, ["input_0", "input_1", "input_2"]), (1, ["input_0", None, None]), (0, [None, None, None]),
])
def test_of_inputs_that_never_ran_a_name_stops_only_where_its_table_may_have_moved(goes, left):
    """Each makes a tab of the pool, and may make several."""
    names = ["input_0", "input_1", "input_2"]
    flow, _kinds = _flow({"pool": [{"dataType": ""}] * 3}, {
        "map": {"type": MAP, "content": _map(*names)}, "editor": {"type": MAP_EDITOR, "content": _edits(*names)},
    })

    nodes = _followed(flow, _without(flow, f"node-0-{goes}"), {})

    assert [_named(nodes[reader]["content"]) for reader in ("map", "editor")] == [left, left]


def test_a_name_that_may_be_of_two_tables_stops_once_they_no_longer_have_one_number():
    """A map of a view and a table calls all the view brings by the view's one number, and by the view's own inputs
    once the table goes. How many tables the dict there holds, or whether each has a name, its type does not say."""
    names = ["input_0", "input_0_1", "input_1"]
    flow, kinds = _flow({"view": [{"dataType": "dict"}, {"dataType": "geodataframe"}]}, {"map": {"type": MAP, "content": _map(*names)}})
    flow["nodes"].append({"id": "table", "type": PYTHON, "content": ""})
    flow["edges"].append({"id": "alone", "source": "table", "target": "map", "targetHandle": "in_1"})

    nodes = _followed(flow, _without(flow, "alone"), {**kinds, "table": "dataframe"})

    assert _named(nodes["map"]["content"]) == [None, None, None]


#: A chart and a map with inputs of their own, by the circle each feeds.
def _on_its_own_circles(node_type: str, content: str, *slots: int) -> dict:
    return {
        "nodes": [*({"id": f"source-{slot}", "type": PYTHON, "content": "return 1"} for slot in slots),
                  {"id": "reader", "type": node_type, "content": content}],
        "edges": [{"id": f"e{slot}", "source": f"source-{slot}", "target": "reader", "targetHandle": f"in_{slot}" if slot else "in"}
                  for slot in slots],
    }


@pytest.mark.parametrize("node_type, write", [(CHART, _chart), (MAP, _map)])
def test_the_names_a_document_types_follow_its_own_inputs_as_they_do_on_the_canvas(node_type, write):
    """They count the inputs there are, and the connections keep their circles,
    so a chip, which names a circle, stays as it is."""
    for name, wanted in (("input_0", GONE), ("input_1", "input_0"), ("input_2", "input_1"), ("[!! input_2 !!]", "[!! input_2 !!]")):
        was = _on_its_own_circles(node_type, write(name), 0, 1, 2)

        assert _followed(was, _without(was, "e0"), {})["reader"]["content"] == write(wanted)
        # The last one moves none, and the next connection there is read by its name.
        assert _followed(was, _without(was, "e2"), {})["reader"]["content"] == write(name)


def test_a_connection_drawn_on_the_circle_of_one_that_went_takes_its_name():
    """A change that puts a node between two, or another in one's place, moves nothing."""
    was = _on_its_own_circles(MAP, _map("input_0", "input_1"), 0, 1)
    now = _without(was, "e0")
    now["nodes"].append({"id": "filter", "type": PYTHON, "content": "return input_0"})
    now["edges"].append({"id": "new", "source": "filter", "target": "reader", "targetHandle": "in"})

    assert _named(_followed(was, now, {})["reader"]["content"]) == ["input_0", "input_1"]


def test_a_connection_drawn_on_a_circle_left_empty_moves_the_names_after_it_back():
    was = _on_its_own_circles(MAP, _map("input_0", "input_1"), 1, 2)
    now = copy.deepcopy(was)
    now["edges"].append({"id": "new", "source": "source-2", "target": "reader", "targetHandle": "in"})

    assert _named(_followed(was, now, {})["reader"]["content"]) == ["input_1", "input_2"]


def test_a_text_the_change_wrote_itself_is_left_as_it_wrote_it():
    was = _on_its_own_circles(CHART, _chart("input_1"), 0, 1)
    now = _without(was, "e0")
    now["nodes"][-1]["content"] = _chart("input_0")

    assert _followed(was, now, {})["reader"]["content"] == _chart("input_0")


def test_nothing_is_asked_of_node_when_no_name_can_move(monkeypatch):
    """No connection that moves a number, or no text that holds one."""
    monkeypatch.setattr(autk_data_compiler, "follow_names", lambda *_args: pytest.fail("Node was asked"))

    numbered = _on_its_own_circles(CHART, _chart("input_1"), 0, 1)
    moved = copy.deepcopy(numbered)
    moved["nodes"][0]["content"] = "return 2"
    moved["edges"].append({"id": "e2", "source": "source-0", "target": "reader", "targetHandle": "in_2"})
    assert followed_names.follow(numbered, moved, lambda: pytest.fail("the outputs were asked"), packages=PACKAGES) == []

    plain = _on_its_own_circles(CHART, '{"mark": "bar"}', 0, 1)
    assert followed_names.follow(plain, _without(plain, "e0"), lambda: pytest.fail("the outputs were asked"), packages=PACKAGES) == []
    # Python code reads its inputs by their circles, which stay.
    code = _on_its_own_circles(PYTHON, "return input_1", 0, 1)
    assert followed_names.follow(code, _without(code, "e0"), lambda: pytest.fail("the outputs were asked"), packages=PACKAGES) == []
    # What names a number elsewhere is below no connection that went.
    export = {"type": DATA_EXPORT, "content": "return curio_export(input_0)", "metadata": {"widgets": [{"name": "part", "value": "1"}]}}
    for at, reader in enumerate(({"type": MAP, "content": _map("input_1")}, {"type": MAP_EDITOR, "content": _edits("input_1")}, export)):
        code["nodes"].append({"id": f"elsewhere-{at}", **reader})
        code["edges"].append({"id": f"to-elsewhere-{at}", "source": "source-0", "target": f"elsewhere-{at}", "targetHandle": "in"})
    assert followed_names.follow(code, _without(code, "e0"), lambda: pytest.fail("the outputs were asked"), packages=PACKAGES) == []
    # Below it, a chip names a circle, and a call with no edit and an export of it all name no table.
    silent, _kinds = _flow({"pool": [{"dataType": "geodataframe"}] * 2}, {
        "map": {"type": MAP, "content": _map("[!! input_0:roads !!]", "roads")},
        "editor": {"type": MAP_EDITOR, "content": _edits()},
        "export": {**export, "metadata": {"widgets": [{"name": "part", "value": ""}]}},
    })
    assert followed_names.follow(silent, _without(silent, "node-0-0"), lambda: pytest.fail("the outputs were asked"), packages=PACKAGES) == []


def test_what_node_cannot_do_is_said_and_nothing_changes(monkeypatch, tmp_path):
    monkeypatch.setattr(autk_data_compiler, "compiler_path", lambda root=None: tmp_path / "none.cjs")
    was = _on_its_own_circles(CHART, _chart("input_1"), 0, 1)
    now = _without(was, "e0")

    with pytest.raises(autk_data_compiler.AutkCompileError, match="missing from the built frontend"):
        followed_names.follow(was, now, dict, packages=PACKAGES)
    # A frontend built before the bundle knew names compiles whatever it is asked.
    (tmp_path / "none.cjs").write_text('process.stdout.write("const __sources = [];\\n");\n', encoding="utf-8")
    with pytest.raises(autk_data_compiler.AutkCompileError, match="--force-rebuild"):
        followed_names.follow(was, now, dict, packages=PACKAGES)
    assert now["nodes"][-1]["content"] == _chart("input_1")
