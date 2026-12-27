"""An Autark compute step whose pass reads tables in two coordinate systems.

A compute step with no database computes over the coordinates of its tables as
they come. A Python node hands one two walls 150 m tall in UTM zone 18, with a
street 100 m wide between them, and a camera on the ground midway, in World
Mercator, whose numbers put it far from the walls. A render pass that looks
straight up from the camera would count nothing but sky, where the walls hide
two thirds of it. The node ends in an error that names each table with its
system and says what to do.

The pass needs WebGPU, so this test runs on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_compute_systems_e2e.py -v
"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from .utils import (
    node_locator,
    play_node,
    read_node_error_text,
    require_owner_view,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

AUTK = "curio.builtin/autk-grammar"
SCENE, STEP = "cs-scene", "cs-step"

SCENE_CODE = """import geopandas as gpd
from shapely.geometry import Point, box

x, y = 583330, 4507340
walls = gpd.GeoDataFrame(
    {"height": [150.0, 150.0]},
    geometry=[box(x - 90, y - 250, x - 50, y + 250), box(x + 50, y - 250, x + 90, y + 250)], crs=32618,
)
walls.metadata = {"layerType": "buildings"}
cameras = gpd.GeoDataFrame({"camera": [1]}, geometry=[Point(x, y)], crs=32618).to_crs(3395)
return {"walls": walls, "cameras": cameras}
"""

#: The share of sky straight up from each camera, between the walls.
SKY_PASS = {
    "type": "render", "outputTableName": "sky",
    "layers": [{"id": "walls", "dataRef": "walls", "type": "buildings"}],
    "viewpoints": {"dataRef": "cameras", "sampling": {"directions": 1, "pitchDeg": 90}},
    "aggregation": {"type": "classes", "includeBackground": True, "backgroundLayerType": "sky"},
    "tileSize": 64,
}

SAID = (
    "Compute failed: sky: this pass reads tables in different coordinate systems: cameras in EPSG:3395, "
    "walls in EPSG:32618. Bring them into one, in metres, with to_crs in the Python node that makes a table, "
    "or with workspaces in the Autark node that loads it."
)


def _node(node_id: str, node_type: str, x: int, content: str) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": 160, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


FLOW = {"dataflow": {
    "name": "Autark compute systems",
    "task": "",
    "nodes": [
        _node(SCENE, "curio.builtin/data-loading", 80, SCENE_CODE),
        _node(STEP, AUTK, 760, json.dumps({"compute": [SKY_PASS]}, indent=2)),
    ],
    "edges": [{"id": f"reactflow__edge-{SCENE}out-{STEP}in", "source": SCENE, "target": STEP,
               "sourceHandle": "out", "targetHandle": "in"}],
}}


def test_a_pass_over_tables_in_two_systems_names_each_in_the_nodes_error(
    app_frontend: "FrontendPage", current_server: str, page,
):
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Autark compute systems",
        username="autark_compute_systems",
        project_name=FLOW["dataflow"]["name"],
        project_spec=FLOW,
    )
    require_owner_view(page)

    # Playing the step runs the node above it too.
    play_node(page, STEP)
    status = wait_for_node_settled(page, STEP, node_type=AUTK)
    said = read_node_error_text(node_locator(page, STEP))
    assert (status, said) == ("error", SAID), f"the step ended {status!r}, saying {said!r}"
