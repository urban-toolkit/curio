"""Playwright E2E: a node is given the several inputs a Data Pool or a Simple
View hands on as the list of them, each whole, however it runs.

Two Python nodes each return a run of a model: a dict of two rasters, and a
dict of a raster and a table. A Simple View of both feeds the first circle of
``both``, whose second a node that returns a table feeds, and a Data Pool of
both feeds ``below``. ``both`` and ``below`` print what each of their circles
gives them.

The owner's Run All and their Run this node run on the server, the second on
the results the page holds of the nodes above, and a hosted guest's Run All
runs in the guest's browser. Each must give the two nodes the same: the list of
the two runs, in circle order, and to ``both`` the table beside it.
"""
from __future__ import annotations

import json
import re
import uuid

import pytest

from .utils import (
    allow_guest_login_env,
    api_json,
    dismiss_toasts,
    node_locator,
    play_node_and_wait_for_its_run,
    read_node_output_text,
    require_owner_view,
    run_all_and_wait,
    set_node_code,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
)

pytestmark = pytest.mark.accounts

NAME = "Runs of a model"
PYTHON = "curio.builtin/python-computation"
POOL, VIEW = "curio.builtin/data-pool", "curio.builtin/vis-simple"

#: A run of the model: each raster is 3 cells by 2, holding one value.
RUN = '''import numpy as np
import pandas as pd
import rasterio
from rasterio.transform import from_origin


def raster(name, value):
    path = curio_output_file(f"{name}.tif")
    with rasterio.open(path, "w", driver="GTiff", width=3, height=2, count=1, dtype="int16", crs="EPSG:3857",
                       transform=from_origin(0, 2000, 1000, 1000)) as made:
        made.write(np.full((1, 2, 3), value, "int16"))
    return rasterio.open(path)


return RETURNS
'''
#: What a node prints of each of its circles: a raster as its size and value, a table as its columns.
SAYS = '''import json


def said(value):
    if isinstance(value, dict):
        return {key: said(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [said(item) for item in value]
    if hasattr(value, "width"):
        return [value.width, value.height, int(value.read(1)[0, 0])]
    if hasattr(value, "to_dict"):
        return value.to_dict("list")
    return value


print("GIVEN " + json.dumps(said([CIRCLES])) + " GIVEN")
return "TURN"
'''
#: The circles each of the two nodes reads.
CIRCLES = {"both": "input_0, input_1", "below": "input_0"}

RUNS = [
    {"rain": [3, 2, 1], "wind": [3, 2, 2]},
    {"rain": [3, 2, 3], "stations": {"station": ["Howard"]}},
]
#: What each of the two nodes is given.
WANTED = {"both": [RUNS, {"station": ["Loyola", "Pullman"]}], "below": [RUNS]}


def _says(node_id: str, turn: str) -> str:
    """The code of ``both`` or of ``below``, another one at each *turn*."""
    return SAYS.replace("CIRCLES", CIRCLES[node_id]).replace("TURN", turn)


def _spec() -> dict:
    def node(node_id: str, node_type: str, x: int, y: int, content: str = "") -> dict:
        return {"id": node_id, "type": node_type, "x": x, "y": y, "in": "DEFAULT", "out": "DEFAULT", "goal": "",
                "metadata": {"keywords": []}, "content": content}

    def edge(source: str, target: str, circle: str = "in") -> dict:
        return {"id": f"reactflow__edge-{source}out-{target}{circle}", "source": source, "target": target,
                "sourceHandle": "out", "targetHandle": circle}

    dry = '{"rain": raster("dry-rain", 1), "wind": raster("dry-wind", 2)}'
    wet = '{"rain": raster("wet-rain", 3), "stations": pd.DataFrame({"station": ["Howard"]})}'
    nodes = [
        node("dry", PYTHON, 0, 0, RUN.replace("RETURNS", dry)),
        node("wet", PYTHON, 0, 700, RUN.replace("RETURNS", wet)),
        node("stations", PYTHON, 0, 1400, 'import pandas as pd\n\nreturn pd.DataFrame({"station": ["Loyola", "Pullman"]})'),
        node("view", VIEW, 800, 0),
        node("pool", POOL, 800, 700),
        node("both", PYTHON, 1600, 0, _says("both", "first")),
        node("below", PYTHON, 1600, 700, _says("below", "first")),
    ]
    edges = [
        edge("dry", "view"), edge("wet", "view", "in_1"), edge("dry", "pool"), edge("wet", "pool", "in_1"),
        edge("view", "both"), edge("stations", "both", "in_1"), edge("pool", "below"),
    ]
    return {"dataflow": {"name": NAME, "task": "", "description": "", "packages": [], "datasets": [],
                         "nodes": nodes, "edges": edges}}


def _given(page, node_id: str):
    """What *node_id* prints it was given, once its run is over, or what it
    shows instead."""
    status = wait_for_node_settled(page, node_id, node_type="PYTHON", timeout_ms=240000)
    text = read_node_output_text(page, node_id)
    printed = re.search(r"GIVEN (.*?) GIVEN", text, re.S)
    return json.loads(printed.group(1)) if printed else f"{status}: {text[-600:]}"


def _of_a_run_all(page) -> dict:
    """What a Run All gives each of the two nodes."""
    run_all_and_wait(page, timeout_ms=600000)
    return {node_id: _given(page, node_id) for node_id in WANTED}


def _played(page, node_id: str):
    """What Run this node gives *node_id*, its code changed, so that it runs,
    and the nodes above it do not."""
    set_node_code(page, node_id, _says(node_id, "alone"))
    play_node_and_wait_for_its_run(page, node_id, node_type="PYTHON", timeout_ms=240000)
    return _given(page, node_id)


def test_a_node_is_given_the_inputs_a_pool_or_a_view_gathers_as_their_list_however_it_runs(
    app_frontend, current_server, page, browser,
):
    base, backend = app_frontend.base_url, current_server
    stub_login_and_enter_workflow(
        page, frontend_url=base, backend_url=backend, name="Several inputs",
        username=f"several_{uuid.uuid4().hex[:8]}", project_name=NAME, project_spec=_spec(),
    )
    require_owner_view(page)
    node_locator(page, "below").wait_for(state="visible", timeout=45000)
    dismiss_toasts(page)
    given = {
        "the owner's Run All": _of_a_run_all(page),
        "the owner's Run this node": {node_id: _played(page, node_id) for node_id in WANTED},
    }

    assert allow_guest_login_env(), "this stack turns guest login off, so it has no hosted guest"
    guest = api_json(f"{backend}/api/auth/signin/guest", "", method="POST", payload={})
    shared = api_json(
        f"{backend}/api/testing/stub-project", "", method="POST",
        payload={"username": guest["user"]["username"], "name": f"{NAME} {uuid.uuid4().hex[:6]}", "spec": _spec()},
    )["id"]
    context = browser.new_context(viewport={"width": 1280, "height": 768})
    try:
        opened = context.new_page()
        opened.goto(f"{base}/dataflow/{shared}", timeout=120000)
        node_locator(opened, "below").wait_for(timeout=60000)
        # A hosted guest owns the copy the page works on, bound to its doc.
        opened.locator('[data-curio-room-role="owner"]').wait_for(state="attached", timeout=30000)
        opened.wait_for_function("() => !!window.__curio_awareness", timeout=30000)
        given["a hosted guest's Run All"] = _of_a_run_all(opened)
    finally:
        context.close()

    assert given == dict.fromkeys(given, WANTED)
