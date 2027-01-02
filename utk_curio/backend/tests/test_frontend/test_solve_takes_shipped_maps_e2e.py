"""Solve takes each map and plot of Curio's dataflows whose tables a step's code makes.

Solve refuses an Autark document that draws none of the tables that reach its
node (``agents/application/solve/fed_tables.py``). Below a step that runs code
only the step's output says them, and the page's code names them. Every document
Curio ships is right, so once its steps ran, Solve this node takes it at its
first try, and its record says whether the tables were known. It asks no model:
its first try is the document the node holds.

``test_workflows.py`` asks it in each dataflow it opens, whose steps it played.
The five it does not open run here on the server, with no page. A browser makes
the tables of an Autark node that computes, as the Shade package's nodes do: a
map below one is taken with its tables not known.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_solve_takes_shipped_maps_e2e.py -v
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from .utils import (
    REPO_ROOT,
    api_json,
    own_copy_of_a_shipped_dataflow,
    script_agent_replies,
    stub_db_user,
    use_scripted_llm,
)
from .workflow_spec import parse_workflow_dict

pytestmark = pytest.mark.accounts

NB_COORD = "agent.curio.node-builder@1"
#: It runs the code its edits are written in, as ``test_workflows.py`` has it.
MAP_EDITOR = "curio.builtin/edit-features"
EXAMPLES = Path(REPO_ROOT) / "docs" / "examples"

#: The dataflows Curio ships with such a map that test_workflows.py does not
#: open, each with how many of its maps a run on the server makes the tables of:
#: none of Crown Heights', whose shade a browser measures.
ON_THE_SERVER = {
    "chicago-loop-shadow-towers.json": 4,
    "chicago-rain-wind-routing.json": 1,
    "crown-heights-1550-bedford-shadow.json": 0,
    "lower-manhattan-park-shade.json": 10,
    "quad-cities-flood-vulnerability.json": 7,
}

#: How long a run of one of them, and a Solve of one map, may take.
RUN_S = 900.0
SOLVE_S = 300.0


def maps_below_a_step(spec: dict) -> dict[str, bool]:
    """The Autark nodes of the dataflow *spec* that draw a table no document
    says, as below a step that runs code, and whether the server can know it:
    not below an Autark node that computes on such a table."""
    from utk_curio.backend.app.execution import autk_spec_kind
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders

    graph = parse_workflow_dict(spec, templates={MAP_EDITOR: {"executable": True}})
    nodes = {node.id: node for node in graph.nodes}

    def is_autark(node) -> bool:
        return node.type == "AUTK_GRAMMAR"

    def document(node) -> dict:
        written = is_autark(node) and not autk_spec_kind.is_unwritten(node.content)
        return json.loads(with_chip_placeholders(node.content)) if written else {}

    def not_said(node_id: str) -> bool:
        return bool(graph.upstream_nodes(node_id)) and autk_spec_kind.tables_arriving(graph, node_id, is_autark) is None

    def from_a_browser(node_id: str) -> bool:
        for source in graph.upstream_nodes(node_id):
            above = document(nodes[source])
            if above.get("compute") and not_said(source):
                return True
            # What only draws hands on what it is given, as a pool or a chart does.
            hands_on = bool(above) and "data" not in above or (not above and nodes[source].category != "code")
            if hands_on and from_a_browser(source):
                return True
        return False

    return {node.id: not from_a_browser(node.id) for node in graph.nodes
            if autk_spec_kind.tables_drawn(document(node)) and not_said(node.id)}


def assert_solve_takes_them(backend: str, token: str, project_id: str, maps) -> set[str]:
    """Solve this node takes each of *maps*, nodes of the dataflow
    *project_id*, as it is, at its first try: the ones whose tables it knew."""
    use_scripted_llm(backend, token)
    script_agent_replies(backend, dataflow=project_id)
    base = f"{backend}/api/agents/projects/{project_id}"
    api_json(f"{base}/install", token, method="POST", payload={"coord": NB_COORD})
    done = {}
    for node_id in maps:
        builder = api_json(f"{base}/attachments", token, method="POST", payload={
            "coord": NB_COORD, "target": {"kind": "node", "targetId": node_id}})["attachmentId"]
        said = api_json(f"{base}/attachments/{builder}/solve-node", token, method="POST",
                        payload={"nodeId": node_id}, timeout=SOLVE_S, raw=True).decode("utf-8")
        event, data = said.strip().split("\n\n")[-1].split("\ndata: ", 1)
        assert event == "event: done", said[-2000:]
        done[node_id] = json.loads(data)
    refused = {node_id: one["attempts"] for node_id, one in done.items()
               if (one["verdict"], one["rounds"]) != ("not-executable", 1)}
    assert not refused, f"Solve refused documents that draw what Curio ships them to: {refused}"
    return {node_id for node_id, one in done.items() if one["evidence"].get("tablesKnown")}


def _ran_on_the_server(backend: str, token: str, project_id: str) -> None:
    """Run the dataflow to the end of its part on the server, where no step fails."""
    run = api_json(f"{backend}/api/projects/{project_id}/runs", token, method="POST", payload={})
    deadline = time.monotonic() + RUN_S
    while run["status"] in ("queued", "running"):
        assert time.monotonic() < deadline, f"the run did not end within {RUN_S} s: {run['status']}"
        time.sleep(1)
        run = api_json(f"{backend}/api/runs/{run['id']}", token, dataflow=project_id)
    failed = {step["nodeId"]: step["stderrTail"] for step in run["steps"] if step["status"] == "error"}
    assert not failed, f"steps of the run failed: {failed}"


@pytest.mark.parametrize("name", list(ON_THE_SERVER))
def test_solve_takes_each_map_once_its_steps_ran_on_the_server(current_server: str, name: str):
    shipped = json.loads((EXAMPLES / "dataflows" / name).read_text(encoding="utf-8"))
    token = stub_db_user(current_server, username="solve_takes_shipped_maps", name="Shipped Maps")["token"]
    project_id = own_copy_of_a_shipped_dataflow(current_server, token, shipped["dataflow"]["name"])
    maps = maps_below_a_step(api_json(f"{current_server}/api/projects/{project_id}", token)["spec"])
    assert len(maps) >= max(ON_THE_SERVER[name], 1), maps
    _ran_on_the_server(current_server, token, project_id)

    known = assert_solve_takes_them(current_server, token, project_id, maps)

    assert len(known) == ON_THE_SERVER[name], f"of {maps}, the tables of {known} were known"


def test_each_shipped_dataflow_with_such_a_map_is_asked():
    from .conftest import WORKFLOW_FILES

    shipped = set()
    for path in sorted(EXAMPLES.rglob("*.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(spec, dict) and isinstance(spec.get("dataflow"), dict) and maps_below_a_step(spec):
            shipped.add(path.name)
    opened = {Path(path).name for path in WORKFLOW_FILES}
    assert shipped - opened == set(ON_THE_SERVER)
    assert len(shipped & opened) > 20, shipped & opened
