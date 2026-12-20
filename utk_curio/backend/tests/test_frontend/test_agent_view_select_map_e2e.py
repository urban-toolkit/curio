"""Playwright E2E: the View Analyst selects buildings on an Autark map.

Ana's dataflow draws sixteen buildings on an Autark map that picks them by
``building_id``, joined by an interaction edge to a Vega-Lite chart over the
same rows. Ana asks the View Analyst; on Curio's scripted model it calls
``view.select`` with ``where`` on the map. The map takes the selection as its
own pick, and sends it along its edge: the chart lights the 12 buildings of
80 m and up. Its badge says so; Undo takes it off the map and the chart.

It fails without a WebGPU adapter, so it runs on test-gpu (runner_split.py).
"""

from __future__ import annotations

import json
import re

import pytest
from playwright.sync_api import expect

from .test_agent_view_select_e2e import (
    AGENT_NAME,
    BADGE,
    FRAMES,
    OWNER_NAME,
    Dataflow,
    badge_of,
    frame_badge,
    open_chat,
    select_tail,
    wait_for_lit,
)
from .utils import (
    assert_autark_map_drawn,
    require_webgpu,
    run_all_and_wait,
    save_workflow_test_screenshot,
)

pytestmark = pytest.mark.accounts

UNITS, MAP, BARS = "vsm-units", "vsm-map", "vsm-bars"
#: Sixteen buildings, each a height of its own from 40 m to 190 m.
HEIGHTS = {2001 + i: 40 + 10 * ((i * 5) % 16) for i in range(16)}
#: What the agent selects: the buildings of 80 m and up.
TALL = sorted(b for b, h in HEIGHTS.items() if h >= 80)

UNITS_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "\n"
    "ids = list(range(2001, 2017))\n"
    "heights = [40 + 10 * ((i * 5) % 16) for i in range(16)]\n"
    "size = 0.002\n"
    "\n"
    "def square(i):\n"
    "    cx, cy = -87.63 + (i % 4) * size, 41.88 + (i // 4) * size\n"
    "    return box(cx - 0.4 * size, cy - 0.4 * size, cx + 0.4 * size, cy + 0.4 * size)\n"
    "\n"
    "return gpd.GeoDataFrame(\n"
    '    {"building_id": ids, "label": [str(b) for b in ids], "height_m": heights},\n'
    "    geometry=[square(i) for i in range(16)],\n"
    '    crs="EPSG:4326",\n'
    ")\n"
)
#: The buildings' squares, picked by their building_id.
MAP_SPEC = json.dumps({"map": {"layerRefs": [{
    "dataRef": "input_0", "getFnv": "height_m", "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateViridis", "isPick": True, "selectFields": ["building_id"],
}]}}, indent=2)
#: A bar per building, red where a selection along its edge marks it.
BARS_SPEC = json.dumps({
    "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
    "width": 320, "height": 140,
    "mark": {"type": "bar"},
    "encoding": {
        "x": {"field": "building_id", "type": "ordinal"},
        "y": {"field": "height_m", "type": "quantitative"},
        "color": {"condition": {"test": "datum.interacted === '1'", "value": "red"}, "value": "blue"},
    },
}, indent=2)


def _node(node_id: str, node_type: str, x: int, y: int, content: str) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "in": "DEFAULT", "out": "DEFAULT",
        "goal": "", "metadata": {"keywords": []}, "content": content,
    }


def _spec() -> dict:
    return {"dataflow": {
        "name": "The View Analyst selects on a map", "task": "", "description": "", "packages": [], "datasets": [],
        "nodes": [
            _node(UNITS, "curio.builtin/data-loading", 0, 0, UNITS_CODE),
            _node(MAP, "curio.builtin/autk-grammar", 700, 0, MAP_SPEC),
            _node(BARS, "curio.builtin/vis-vega", 700, 600, BARS_SPEC),
        ],
        "edges": [
            {"id": f"reactflow__edge-{UNITS}out-{MAP}in", "source": UNITS, "target": MAP},
            {"id": f"reactflow__edge-{UNITS}out-{BARS}in", "source": UNITS, "target": BARS},
            {"id": f"reactflow__edge-{MAP}in/out-{BARS}in/out", "type": "Interaction", "source": MAP,
             "target": BARS, "sourceHandle": "in/out", "targetHandle": "in/out"},
        ],
    }}


@pytest.fixture()
def dataflow(app_frontend, current_server: str, browser):
    opened = Dataflow(app_frontend.base_url, current_server, browser, "view_select_map")
    try:
        yield opened
    finally:
        opened.close()


def test_the_view_analyst_selects_on_an_autark_map_which_lights_its_linked_chart(dataflow):
    assert len(TALL) == 12, "the buildings no longer make 12 of 80 m and up"
    every = list(HEIGHTS)
    ana = dataflow.person(dataflow.owner, OWNER_NAME, spec=_spec())
    dataflow.attach_agent()
    dataflow.open(ana, "owner", (UNITS, MAP, BARS))
    require_webgpu(ana)
    run_all_and_wait(ana, timeout_ms=180000)
    assert_autark_map_drawn(ana, MAP, timeout=60000)
    wait_for_lit(ana, BARS, every, [], "Before anything was selected")

    where = {"nodeId": MAP, "where": {"column": "height_m", "op": ">=", "value": 80}}
    panel = dataflow.ask(ana, "Select the buildings of 80 m and up on the map.", select_tail(where),
                         "I selected the 12 buildings of 80 m and up on the map.")
    card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    expect(card).to_be_visible(timeout=60000)
    expect(card.get_by_text(re.compile(r"^Selected 12 buildings in "))).to_be_visible(timeout=10000)

    # The map takes it as its own pick and sends it along its edge.
    wait_for_lit(ana, BARS, every, TALL, "The chart linked to the map, after the agent's selection")
    expect(badge_of(ana, MAP)).to_have_text(re.compile(rf"^{AGENT_NAME}, asked by Ana: 12 buildings\s*Clear$"))
    assert_autark_map_drawn(ana, MAP, timeout=60000)
    # The chat closed, so nothing of it is over the badge.
    panel.get_by_role("button", name="Close chat").click()
    expect(panel).to_be_hidden(timeout=10000)
    frame_badge(ana, MAP)
    save_workflow_test_screenshot(ana, FRAMES, test_name="map-badge",
                                  clip_selector=f'.react-flow__node[data-id="{MAP}"] [aria-label="{BADGE}"]',
                                  fit_reactflow=False)

    # Undo takes it off the map, and so off the chart.
    panel = open_chat(ana)
    card = panel.get_by_role("group", name=re.compile(r"^Change: ")).first
    card.get_by_role("button", name="Undo").click()
    expect(card.get_by_text("Undone")).to_be_visible(timeout=30000)
    wait_for_lit(ana, BARS, every, [], "The chart linked to the map, after the Undo")
    expect(badge_of(ana, MAP)).to_have_count(0, timeout=15000)
