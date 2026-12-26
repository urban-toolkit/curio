"""A file a node of the dataflow already reads is a source an agent may read.

The source check (``source_grounding.py``) refused a local path the user had
not typed, so an agent asked to move a map's data section into a node of its
own, as the dashboards skill says to, was refused the very file the map reads
(the skill evaluation of 12-26). Each node's content is read as the check
reads new content, code and documents alike. An agent's own writes pass the
same check, so no path enters that way, and a path that only looks like one the
dataflow reads is refused as before.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests.test_agents import test_source_grounding_routes as grounding_routes
from utk_curio.backend.tests.test_agents.test_agent_changes import _by_id, _saved
from utk_curio.backend.tests.test_agents.test_map_edits_grounding import _project

NB = "agent.curio.node-builder@1"
CA = "curio.builtin/python-computation"
JS = "curio.builtin/js-computation"
DL = "curio.builtin/data-loading"
AUTARK = "curio.builtin/autk-grammar"

#: The file the map reads, in its document, and those the code of two nodes read.
LOOP = "docs/examples/data/chicago_loop.osm.pbf"
TREES = "data/street_trees.csv"
STOPS = "data/transit/stops.json"
#: The map's data section.
DATA = [{"type": "osm", "pbfFileUrl": LOOP, "queryArea": {"geocodeArea": "Chicago", "areas": ["Loop"]},
         "outputTableName": "table_osm", "autoLoadLayers": {"layers": ["buildings"]}}]
MAP = {"data": DATA, "map": {"layerRefs": [{"dataRef": "table_osm_buildings"}]}}


def _node(node_id: str, node_type: str, content: str, goal: str) -> dict:
    return {"id": node_id, "type": node_type, "content": content, "goal": goal, "x": 0, "y": 0}


@pytest.fixture()
def loop(client, user_and_token, tmp_curio):
    """A dataflow whose map, Python node and JavaScript node each read a file."""
    user, token = user_and_token
    project = _project(client, user, token, [
        _node("map", AUTARK, json.dumps(MAP, indent=2), "draw the Loop's buildings"),
        _node("trees", CA, f'import pandas as pd\nreturn pd.read_csv("{TREES}")', "read the street trees"),
        _node("stops", JS, f'return JSON.parse(require("fs").readFileSync("{STOPS}", "utf8"));', "read the stops"),
        _node("count", CA, "return input_0", "count the rows"),
        _node("roofs", DL, "", "load the rows the count reads"),
    ])
    grounding_routes._install(client, token, project, NB)
    return token, project


def _asked(client, loop, monkeypatch, replies, target=None) -> tuple[dict, list]:
    """The Node Builder's turn, which types no path, and its model's calls."""
    token, project = loop
    att = grounding_routes._attach(client, token, project, NB,
                                   target={"kind": "node", "targetId": target} if target else None)
    calls = grounding_routes._script(monkeypatch, replies)
    return grounding_routes._run(client, token, project, att, "do it"), calls


def _write_tail(content: str) -> str:
    return "```curio.v1\n" + json.dumps({"toolRequest": {
        "tool": "node.content.write", "params": {"nodeId": "count", "content": content}}}) + "\n```"


def test_a_maps_data_section_moves_into_a_node_of_its_own(client, loop, monkeypatch):
    content = json.dumps({"data": DATA}, indent=2)

    body, calls = _asked(client, loop, monkeypatch, [
        grounding_routes._create_tail(content, node_type=AUTARK, title="Loop buildings data"), "Added it."])

    [card] = grounding_routes._changes(body) or [calls[-1][-1]["content"]]
    assert isinstance(card, dict), card
    assert card["source"]["refs"] == [{"kind": "dataflow-path", "value": LOOP}], card["source"]
    token, project = loop
    [added] = [node for node in _saved(client, token, project)["nodes"] if node.get("title") == "Loop buildings data"]
    assert json.loads(added["content"]) == {"data": DATA}


@pytest.mark.parametrize("path", [LOOP, TREES, STOPS, f"./{TREES}"], ids=["a-maps", "python-s", "javascript-s", "dotted"])
def test_a_nodes_code_may_read_a_file_another_node_reads(client, loop, monkeypatch, path):
    code = f'with open("{path}", "rb") as file:\n    return len(file.read())'

    body, calls = _asked(client, loop, monkeypatch, [_write_tail(code), "Changed it."])

    assert [change["tool"] for change in grounding_routes._changes(body)] == ["node.content.write"], (
        calls[-1][-1]["content"])
    token, project = loop
    assert _by_id(_saved(client, token, project))["count"]["content"] == code


@pytest.mark.parametrize("path", [
    "docs/examples/data/chicago_loop.pbf", "chicago_loop.osm.pbf", f"/{LOOP}", "data/street_trees.geojson",
    "data/Street_Trees.csv",
])
def test_a_path_that_only_looks_like_one_of_them_is_refused(client, loop, monkeypatch, path):
    body, calls = _asked(client, loop, monkeypatch, [
        _write_tail(f'import pandas as pd\nreturn pd.read_csv("{path}")'), "I could not."])

    assert grounding_routes._changes(body) == []
    [refused] = grounding_routes._tool_results(calls[-1], "node.content.write")
    assert f"{path!r} (line 2): a local file Curio cannot see" in refused, refused
    assert "no node of the dataflow reads it" in refused, refused


def test_a_content_run_is_handed_the_files_the_dataflow_reads_and_may_read_one(client, loop, monkeypatch):
    code = f'import pandas as pd\nreturn pd.read_csv("{TREES}")'

    body, calls = _asked(client, loop, monkeypatch, [
        grounding_routes._delegate_tail("node.content.generate", {"nodeId": "roofs", "intent": "load the street trees"}),
        code, "Done.",
    ])

    token, project = loop
    assert _by_id(_saved(client, token, project))["roofs"]["content"] == code, calls[-1][-1]["content"]
    frame = calls[1][-1]["content"]
    handed, _end = json.JSONDecoder().raw_decode(frame[frame.index("\n{") + 1:])
    assert handed["sourceGrounding"]["dataflowPaths"] == sorted([LOOP, TREES, STOPS])
    assert handed["sourceGrounding"]["userPaths"] == []


class _TreeCount(grounding_routes.TestSolveSourceGrounding):
    """A plan of one Python node, which its Solve writes."""

    def _plan_tail(self):
        plan = {"goal": "count the street trees", "edges": [], "nodes": [
            {"ref": "count", "nodeType": CA, "title": "Tree count", "intent": "count the street trees by species"}]}
        return "Plan.\n```curio.v1\n" + json.dumps({"dataflowPlan": plan}) + "\n```"


def test_a_planned_nodes_solve_may_read_a_file_the_dataflow_reads(client, user_and_token, loop, monkeypatch):
    user, _token = user_and_token
    token, project = loop
    code = f'import pandas as pd\nreturn pd.read_csv("{TREES}").groupby("species").size()'
    monkeypatch.setattr("utk_curio.backend.app.execution.runner._http_exec", lambda endpoint, payload: {
        "stdout": [], "stderr": "", "output": {"path": "art-1", "dataType": "dataframe"}})

    att, landed, _calls = _TreeCount()._applied_plan(client, user, token, project, monkeypatch, lambda frame: code)
    solved = _TreeCount()._solve(client, token, project, att)

    [count] = landed["appliedGraph"]["nodes"]
    assert solved["results"][count["id"]]["verdict"] == "pass", solved["results"]
    assert _by_id(_saved(client, token, project))[count["id"]]["content"] == code


def test_the_file_a_loaders_own_code_reads_does_not_ground_the_loader(tmp_curio):
    """A loader that waits for a source is not given one by the code it holds:
    only what the user gave it is (``grounding._node_own_source``)."""
    from utk_curio.backend.app.agents.application import source_grounding
    from utk_curio.backend.app.agents.application.turns import grounding

    ctx = source_grounding.GroundingContext(is_data_loading=True, code_engine="python")
    ctx.dataflow_paths = lambda: frozenset({TREES})
    loader = {"id": "roofs", "type": DL, "content": f'import pandas as pd\nreturn pd.read_csv("{TREES}")'}
    assert grounding._node_own_source(loader, ctx) is None
    ctx.user_paths = {TREES}
    assert grounding._node_own_source(loader, ctx) is not None
