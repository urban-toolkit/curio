"""Solve loads an Autark document's own data in the sandbox, as its page has it loaded.

``test_agents/test_solve_loads_autark_data.py`` holds Solve to what a load
answers, with a stand-in for the sandbox. Here the sandbox loads the extract of
Lower Manhattan that comes with the examples, in one Solve of a plan:

- a box the extract holds is loaded, and the Python step below it runs on the
  tables that load gave;
- an area the extract has no boundary of fails its node, with autk-db's own
  words in the try and in the request that asks for a correction, and nothing
  is written.

No browser and no model: the plan and its Solve are asked over the API, and the
scripted provider answers every call.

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
AUTARK = "curio.builtin/autk-grammar"
EXTRACT = "docs/examples/data/lower_mnt.osm.pbf"

PLAN = {
    "goal": "count the streets and the buildings of a few blocks",
    "nodes": [
        {"ref": "box", "nodeType": AUTARK, "title": "Box",
         "intent": f"load the streets and buildings in a box of {EXTRACT}"},
        {"ref": "area", "nodeType": AUTARK, "title": "Area",
         "intent": f"load the streets and buildings of a named area of {EXTRACT}"},
        {"ref": "count", "nodeType": "curio.builtin/python-computation", "title": "Count",
         "intent": "count the features of each layer"},
    ],
    "edges": [{"from": "box", "to": "count"}],
}


def _load(area: dict) -> str:
    return json.dumps({"data": [{
        "type": "osm", "outputTableName": "table_osm", "pbfFileUrl": EXTRACT, "queryArea": area,
        "autoLoadLayers": {"layers": ["roads", "buildings"]},
    }]})


#: The step fails, naming what it was handed, when a table is missing or empty.
COUNT = """import pandas as pd

counts = {layer["name"]: len(layer["geojson"]["features"]) for layer in input_0}
if not (counts.get("table_osm_roads") and counts.get("table_osm_buildings")):
    raise ValueError(f"the step was handed {counts}")
return pd.DataFrame({"layer": list(counts), "features": list(counts.values())})
"""
#: What the builder writes for each node, by a part of the node's intent.
WRITTEN = {
    "in a box": _load({"bbox": [-74.0125, 40.7032, -74.005, 40.7085]}),
    "of a named area": _load({"geocodeArea": "Lower Manhattan, New York", "areas": ["Lower Manhattan"]}),
    "features of each layer": COUNT,
}
NO_AREA = "No area boundary found in PBF"

#: How long the agent's turn, and the whole Solve, may take.
TURN_S = 180.0
SOLVE_S = 420.0


def test_a_solve_loads_what_the_extract_holds_and_says_why_another_load_failed(current_server: str):
    login = stub_db_user(
        current_server, username="solve_loads_autark", name="Solve loads Autark", project_name="Blocks",
        project_spec={"dataflow": {"name": "Blocks", "task": "", "nodes": [], "edges": [], "packages": []}},
    )
    token, project_id = login["token"], login["project"]["id"]
    base = f"{current_server}/api/agents/projects/{project_id}"
    use_scripted_llm(current_server, token)
    api_json(f"{base}/install", token, method="POST", payload={"coord": DFB_COORD})
    builder = api_json(f"{base}/attachments", token, method="POST",
                       payload={"coord": DFB_COORD, "target": {"kind": "canvas"}})["attachmentId"]
    plan = "Two loads and a count.\n```curio.v1\n" + json.dumps({"dataflowPlan": PLAN}) + "\n```"
    # The plan, the Builder's answer once the plan's result came back, then
    # the conversation's title.
    script_agent_replies(current_server, plan, PLAN_LANDED, "The blocks, counted", by_intent=WRITTEN,
                         dataflow=project_id)
    api_json(f"{base}/attachments/{builder}/run", token, method="POST", timeout=TURN_S,
             payload={"message": f"Count the streets and buildings of a few blocks of {EXTRACT}."})

    solved = api_json(f"{base}/attachments/{builder}/solve", token, method="POST", payload={}, timeout=SOLVE_S)
    nodes = {node["title"]: node for node in
             api_json(f"{current_server}/api/projects/{project_id}", token)["spec"]["dataflow"]["nodes"]}
    of = {title: solved["results"][node["id"]] for title, node in nodes.items()}

    assert {title: one["status"] for title, one in of.items()} == {
        "Box": "solved", "Area": "failed", "Count": "solved"}, of
    # The load ran, and the step below it ran on its tables, or it would have failed.
    assert [(a["verdict"], a["outputDataType"]) for a in of["Box"]["attempts"]] == [("pass", "list")], of["Box"]
    assert [(a["verdict"], a["outputDataType"]) for a in of["Count"]["attempts"]] == [("pass", "dataframe")], of["Count"]
    assert json.loads(nodes["Box"]["content"]) == json.loads(WRITTEN["in a box"])
    # The other's first try holds why it failed, and so does the request for the next one.
    first = of["Area"]["attempts"][0]
    assert first["kind"] == "execution-error" and NO_AREA in first["stderrTail"], of["Area"]
    asked = [json.dumps(messages) for messages in captured_agent_prompts(current_server, dataflow=project_id)]
    assert any(NO_AREA in text and "of a named area" in text for text in asked), "no correction was asked with the reason"
    assert not nodes["Area"]["content"], nodes["Area"]["content"]
