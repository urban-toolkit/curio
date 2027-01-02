"""Solve loads an Autark document's own data in the sandbox, as its page has it loaded.

``test_agents/test_solve_loads_autark_data.py`` holds Solve to what a load
answers, with a stand-in for the sandbox. Here the sandbox loads the extract of
Lower Manhattan that comes with the examples:

- a plan's Solve loads a box of it, and runs the Python step below on the
  tables that load gave, whose names the step's builder is told;
- Solve this node is told in autk-db's own words that the extract has no
  boundary of the area a first document names, and keeps the second, whose box
  loads;
- a plan's Solve runs a Python step that returns nine tables, and tells the
  builder of the map below it their names before its first document, and again
  when that draws none of them
  (``test_agents/test_solve_names_the_tables_there.py``). Solve this node then
  holds that map to what the Solve's run of the step left.

No browser and no model: the plan and both Solves are asked over the API, and
the scripted provider answers every call.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_solve_loads_autark_e2e.py -v
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support.plan_answers import PLAN_LANDED

from .utils import api_json, captured_agent_prompts, script_agent_replies, stub_db_user, use_scripted_llm

pytestmark = pytest.mark.accounts

DFB_COORD = "agent.curio.dataflow-builder@1"
NB_COORD = "agent.curio.node-builder@1"
AUTARK = "curio.builtin/autk-grammar"
EXTRACT = "docs/examples/data/lower_mnt.osm.pbf"
GOAL = f"load the streets and buildings of a few blocks of {EXTRACT}"

PLAN = {
    "goal": "count the streets and the buildings of a few blocks",
    "nodes": [
        {"ref": "blocks", "nodeType": AUTARK, "title": "Blocks", "intent": GOAL},
        {"ref": "count", "nodeType": "curio.builtin/python-computation", "title": "Count",
         "intent": "count the features of each layer"},
    ],
    "edges": [{"from": "blocks", "to": "count"}],
}


def _load(area: dict) -> str:
    return json.dumps({"data": [{
        "type": "osm", "outputTableName": "table_osm", "pbfFileUrl": EXTRACT, "queryArea": area,
        "autoLoadLayers": {"layers": ["roads", "buildings"]},
    }]})


BOX = _load({"bbox": [-74.0125, 40.7032, -74.005, 40.7085]})
NAMED = _load({"geocodeArea": "Lower Manhattan, New York", "areas": ["Lower Manhattan"]})
NO_AREA = "No area boundary found in PBF"
#: The step fails, naming what it was handed, when a table is missing or empty.
COUNT = """import pandas as pd

counts = {layer["name"]: len(layer["geojson"]["features"]) for layer in input_0}
if not (counts.get("table_osm_roads") and counts.get("table_osm_buildings")):
    raise ValueError(f"the step was handed {counts}")
return pd.DataFrame({"layer": list(counts), "features": list(counts.values())})
"""

#: A step that returns nine tables, and a map of them.
ZIPS = "docs/examples/data/nyc_zip.geojson"
OUTLINES = {
    "goal": "compare three coordinate systems",
    "nodes": [
        {"ref": "areas", "nodeType": "curio.builtin/python-computation", "title": "Areas",
         "intent": f"read the ZIP areas of {ZIPS} and return them in three coordinate systems"},
        {"ref": "map", "nodeType": AUTARK, "title": "Map", "intent": "draw the outlines in each of them"},
    ],
    "edges": [{"from": "areas", "to": "map"}],
}
AREAS = f"""import geopandas as gpd

areas = gpd.read_file("{ZIPS}")
made = {{}}
for system in (4326, 3857, 2263):
    drawn = areas.to_crs(system)
    made[f"polygons_{{system}}"] = drawn
    made[f"centroids_{{system}}"] = drawn.set_geometry(drawn.centroid)
    made[f"boundaries_{{system}}"] = drawn.set_geometry(drawn.boundary)
return made
"""


def _map(*parts: str) -> str:
    return json.dumps({"map": {"layerRefs": [
        {"dataRef": f"{part}_{system}"} for system in (4326, 3857, 2263) for part in parts]}})


#: How long an agent's turn, and a Solve of two loads, may take.
TURN_S = 180.0
SOLVE_S = 300.0


def _dataflow(backend: str, username: str, nodes: list) -> tuple[str, str]:
    """A dataflow of *nodes* whose agents answer as scripted: its owner's
    token, and its id."""
    login = stub_db_user(
        backend, username=username, name="Solve loads Autark", project_name="Blocks",
        project_spec={"dataflow": {"name": "Blocks", "task": "", "nodes": nodes, "edges": [], "packages": []}},
    )
    use_scripted_llm(backend, login["token"])
    return login["token"], login["project"]["id"]


def _attached(base: str, token: str, coord: str, target: dict) -> str:
    api_json(f"{base}/install", token, method="POST", payload={"coord": coord})
    return api_json(f"{base}/attachments", token, method="POST",
                    payload={"coord": coord, "target": target})["attachmentId"]


def _solve_this_node(base: str, token: str, builder: str, node_id: str) -> dict:
    """What Solve this node, asked of the attachment *builder*, ends with."""
    said = api_json(f"{base}/attachments/{builder}/solve-node", token, method="POST",
                    payload={"nodeId": node_id}, timeout=SOLVE_S, raw=True).decode("utf-8")
    event, data = said.strip().split("\n\n")[-1].split("\ndata: ", 1)
    assert event == "event: done", said[-2000:]
    return json.loads(data)


def _nodes(backend: str, token: str, project_id: str) -> list[dict]:
    return api_json(f"{backend}/api/projects/{project_id}", token)["spec"]["dataflow"]["nodes"]


def test_a_plans_solve_loads_the_extract_and_runs_the_step_below_on_it(current_server: str):
    token, project_id = _dataflow(current_server, "solve_loads_autark_plan", [])
    base = f"{current_server}/api/agents/projects/{project_id}"
    builder = _attached(base, token, DFB_COORD, {"kind": "canvas"})
    plan = "A load and a count.\n```curio.v1\n" + json.dumps({"dataflowPlan": PLAN}) + "\n```"
    # The plan, the Builder's answer once the plan's result came back, then
    # the conversation's title.
    script_agent_replies(current_server, plan, PLAN_LANDED, "The blocks, counted", dataflow=project_id,
                         by_intent={"a few blocks": BOX, "features of each layer": COUNT})
    api_json(f"{base}/attachments/{builder}/run", token, method="POST", timeout=TURN_S,
             payload={"message": f"Count the streets and buildings of a few blocks of {EXTRACT}."})

    solved = api_json(f"{base}/attachments/{builder}/solve", token, method="POST", payload={}, timeout=SOLVE_S)
    nodes = {node["title"]: node for node in _nodes(current_server, token, project_id)}
    of = {title: solved["results"][node["id"]] for title, node in nodes.items()}
    assert {title: one["status"] for title, one in of.items()} == {"Blocks": "solved", "Count": "solved"}, of
    # One try each: the load ran, and the step ran on the tables it gave.
    tries = {title: [(a["verdict"], a["outputDataType"]) for a in one["attempts"]] for title, one in of.items()}
    assert tries == {"Blocks": [("pass", "list")], "Count": [("pass", "dataframe")]}, of
    assert json.loads(nodes["Blocks"]["content"]) == json.loads(BOX)
    frames = [str(messages[-1]["content"]) for messages in captured_agent_prompts(current_server, dataflow=project_id)]
    [asked] = [frame for frame in frames if "[delegated task" in frame and '"intent": "Count: ' in frame]
    assert '"layers": [\n      "table_osm_buildings",\n      "table_osm_roads"\n    ]' in asked, asked


def test_solve_this_node_is_told_why_a_load_failed_and_keeps_the_one_that_loads(current_server: str):
    token, project_id = _dataflow(current_server, "solve_loads_autark_node", [{
        "id": "blocks", "type": AUTARK, "x": 120, "y": 120, "content": "", "in": "DEFAULT", "out": "DEFAULT",
        "goal": f"Blocks: {GOAL}", "metadata": {"keywords": []},
    }])
    base = f"{current_server}/api/agents/projects/{project_id}"
    builder = _attached(base, token, NB_COORD, {"kind": "node", "targetId": "blocks"})
    script_agent_replies(current_server, NAMED, BOX, dataflow=project_id)

    done = _solve_this_node(base, token, builder, "blocks")
    assert (done["verdict"], done["rounds"]) == ("pass", 2), done
    first, second = done["attempts"]
    assert first["kind"] == "execution-error" and NO_AREA in first["stderrTail"], first
    assert (second["verdict"], second["outputDataType"]) == ("pass", "list"), second
    # The request for the second document says why the first failed.
    asked = [text for text in map(json.dumps, captured_agent_prompts(current_server, dataflow=project_id))
             if "[delegated task" in text]
    assert [NO_AREA in text for text in asked] == [False, True], len(asked)
    (node,) = _nodes(current_server, token, project_id)
    assert json.loads(node["content"]) == json.loads(BOX)


def test_a_plans_solve_tells_a_map_the_names_of_the_tables_its_step_returned(current_server: str):
    token, project_id = _dataflow(current_server, "solve_names_the_tables", [])
    base = f"{current_server}/api/agents/projects/{project_id}"
    builder = _attached(base, token, DFB_COORD, {"kind": "canvas"})
    plan = "The areas and a map.\n```curio.v1\n" + json.dumps({"dataflowPlan": OUTLINES}) + "\n```"
    right = _map("polygons", "centroids", "boundaries")
    # After the plan's turn, the map's two documents, in the order its tries ask.
    script_agent_replies(current_server, plan, PLAN_LANDED, "Three systems", _map("poly", "centroid", "boundary"), right,
                         dataflow=project_id, by_intent={"return them in three": AREAS})
    api_json(f"{base}/attachments/{builder}/run", token, method="POST", timeout=TURN_S,
             payload={"message": f"Draw the ZIP areas of {ZIPS} in three coordinate systems."})

    solved = api_json(f"{base}/attachments/{builder}/solve", token, method="POST", payload={}, timeout=SOLVE_S)
    nodes = {node["title"]: node for node in _nodes(current_server, token, project_id)}
    of = {title: solved["results"][node["id"]] for title, node in nodes.items()}
    assert {title: one["status"] for title, one in of.items()} == {"Areas": "solved", "Map": "solved"}, of
    assert [a["verdict"] for a in of["Map"]["attempts"]] == ["fail", "not-executable"], of["Map"]
    assert of["Map"]["attempts"][0]["kind"] == "document-invalid", of["Map"]
    asked = [text for text in map(json.dumps, captured_agent_prompts(current_server, dataflow=project_id))
             if "draw the outlines in each of them" in text and "[delegated task" in text]
    there = ", ".join(f"{part}_{system}" for system in (4326, 3857, 2263) for part in ("polygons", "centroids", "boundaries"))
    assert [f"that are there (in the default workspace: {there})" in text for text in asked[-2:]] == [False, True], len(asked)
    assert [f'"tables\\": \\"in the default workspace: {there}\\"' in text for text in asked[-2:]] == [True, True], asked[-2]
    assert json.loads(nodes["Map"]["content"]) == json.loads(right)

    own = _attached(base, token, NB_COORD, {"kind": "node", "targetId": nodes["Map"]["id"]})
    done = _solve_this_node(base, token, own, nodes["Map"]["id"])
    assert (done["verdict"], done["rounds"], done["evidence"].get("tablesKnown")) == ("not-executable", 1, True), done
