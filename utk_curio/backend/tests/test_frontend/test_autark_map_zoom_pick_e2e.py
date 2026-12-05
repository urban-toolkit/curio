"""Playwright E2E: a pick on an Autark map lands on the feature under the pointer at any canvas zoom.

React Flow scales every node with the canvas zoom (a CSS transform), so a map
canvas shows on screen at its laid-out size times the zoom. autk-map 5 reads
the pointer in the canvas's own pixels, the scale undone
(``autk-map/src/events-mouse.ts`` ``_getPoint``), which Curio did itself
before autk-map 5.0.0-rc.2 (``autkMapZoom.ts``): with both, the scale was
undone twice, and a pick landed off the pointer by the zoom, away from the
canvas's top-left corner when zoomed out.

The map draws three squares side by side, west to east, each in the color of
its value, as a map draws a column (``test_autark_views_e2e.py``'s squares),
and frames them, so the middle of its canvas is the middle square's middle. At a canvas zoom of
0.6 the test double-clicks there, as autk-map picks, and the map lights the
middle square alone (``window.__curio_mapState``). With the scale undone
twice, the double-click lands at about 83% of the canvas's width and height,
on the east square or past it.

It runs an Autark map, which needs WebGPU: without an adapter it skips,
unless ``CURIO_REQUIRE_HARDWARE_WEBGPU=1`` (CI's GPU job), where it fails.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_map_zoom_pick_e2e.py -v
"""
from __future__ import annotations

import json
import time
import uuid
from typing import TYPE_CHECKING

from .utils import (
    assert_autark_map_drawn,
    dismiss_toasts,
    frame_nodes,
    require_owner_view,
    require_project_page,
    require_user_auth,
    require_webgpu,
    run_all_and_wait,
    stub_login_and_enter_workflow,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

AUTK = "curio.builtin/autk-grammar"
DATA = "zoom-pick-data"
MAP = "zoom-pick-map"
#: How long a draw of the small dataflow below may take.
RUN_MS = 240000
#: The canvas zoom the pick is made at: neither 1 nor a zoom that undoes itself.
ZOOM = 0.6

#: Three squares side by side in the Loop, west to east, each with its value.
ROWS = '''import geopandas as gpd
from shapely.geometry import box

squares = gpd.GeoDataFrame(
    {
        "name": ["west", "middle", "east"],
        "value": [1, 2, 3],
        "geometry": [
            box(-87.6360, 41.8800, -87.6340, 41.8820),
            box(-87.6340, 41.8800, -87.6320, 41.8820),
            box(-87.6320, 41.8800, -87.6300, 41.8820),
        ],
    },
    crs="EPSG:4326",
)
squares.metadata = {"layerType": "polygons"}
return squares
'''

#: The squares, pickable, each drawn in its value's color.
LAYER = {"dataRef": "input_0", "isPick": True, "getFnv": "value", "getFnvType": "quantitative"}

# What the node's map lights (window.__curio_mapState).
_STATE_JS = "(id) => (window.__curio_mapState ? window.__curio_mapState(id) : null)"
# The canvas shown at *zoom*, the node centered: React Flow's own fit, at that
# zoom alone. React Flow 11 moves the view through a d3 transition, a frame or
# two later (canvas_authoring.set_canvas_zoom), so the caller reads it back.
_ZOOM_TO_JS = """([id, zoom]) => {
    const flow = window.__curio_reactFlow;
    if (!flow) return false;
    flow.fitView({ nodes: [{ id }], minZoom: zoom, maxZoom: zoom, padding: 0.1 });
    return true;
}"""
_VIEWPORT_ZOOM_JS = "() => (window.__curio_reactFlow ? window.__curio_reactFlow.getViewport().zoom : null)"
# The map canvas's box on screen, and the size it is laid out at.
_CANVAS_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    if (!canvas) return null;
    const box = canvas.getBoundingClientRect();
    return { x: box.left, y: box.top, width: box.width, height: box.height,
             laidOut: [canvas.offsetWidth, canvas.offsetHeight] };
}"""


def _node(node_id: str, node_type: str, x: int, y: int, content: str) -> dict:
    return {
        "id": node_id, "type": node_type, "x": x, "y": y, "content": content,
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _spec() -> dict:
    nodes = [
        _node(DATA, "curio.builtin/data-loading", 0, 120, ROWS),
        _node(MAP, AUTK, 700, 120, json.dumps({"map": {"layerRefs": [LAYER]}}, indent=2)),
    ]
    nodes[1].update({"width": 900, "height": 420})
    edges = [{"id": f"reactflow__edge-{DATA}out-{MAP}in", "source": DATA, "target": MAP,
              "sourceHandle": "out", "targetHandle": "in"}]
    return {"dataflow": {"name": "AutarkZoomPick", "task": "", "nodes": nodes, "edges": edges}}


def _lit_names(page) -> list | None:
    """The squares the map lights, or None before it has a state."""
    layer = (page.evaluate(_STATE_JS, MAP) or {}).get("input_0")
    return None if layer is None else sorted(str(feature.get("name")) for feature in layer.get("lit") or [])


def _wait_for(read, wanted, *, timeout_s: float = 30.0):
    """*read()*, asked until it returns *wanted*; the last answer."""
    deadline = time.monotonic() + timeout_s
    got = read()
    while got != wanted and time.monotonic() < deadline:
        time.sleep(0.25)
        got = read()
    return got


def test_a_pick_at_a_canvas_zoom_other_than_one_lights_the_feature_under_the_pointer(
    app_frontend: "FrontendPage", current_server: str, page,
):
    require_project_page()
    require_user_auth()
    spec = _spec()
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Autark Zoom Pick",
        username=f"autk_zoom_pick_{uuid.uuid4().hex[:8]}",
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    dismiss_toasts(page)
    assert_autark_map_drawn(page, MAP, timeout=60000, attach_as="three squares, framed")
    frame_nodes(page, [MAP])
    assert _wait_for(lambda: _lit_names(page), []) == [], f"the map lights {_lit_names(page)} before any pick"

    assert page.evaluate(_ZOOM_TO_JS, [MAP, ZOOM]), "the page has no React Flow canvas to zoom"

    def zoomed():
        """The canvas's box once the view shows ZOOM, the canvas scaled by it: what autk-map undoes, once."""
        box = page.evaluate(_CANVAS_JS, MAP)
        zoom = page.evaluate(_VIEWPORT_ZOOM_JS)
        if not box or zoom is None or abs(zoom - ZOOM) > 1e-3:
            return None
        width, height = box["laidOut"]
        return box if abs(box["width"] - width * ZOOM) < 2 and abs(box["height"] - height * ZOOM) < 2 else None

    # Three reads in a row on the zoomed view, as set_canvas_zoom waits.
    box, held, deadline = None, 0, time.monotonic() + 15
    while held < 3 and time.monotonic() < deadline:
        now = zoomed()
        held = held + 1 if now is not None and now == box else (1 if now is not None else 0)
        box = now
        page.wait_for_timeout(250)
    assert box and held >= 3, (
        f"the canvas never held zoom {ZOOM}: the view reads {page.evaluate(_VIEWPORT_ZOOM_JS)} "
        f"and the map canvas {page.evaluate(_CANVAS_JS, MAP)}"
    )

    # The middle of the canvas is the middle square's middle.
    page.mouse.dblclick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    lit = _wait_for(lambda: _lit_names(page), ["middle"])
    assert lit == ["middle"], (
        f"a double-click on the middle of the map at canvas zoom {ZOOM} lit {lit}, not the middle square: "
        "the pick landed off the pointer"
    )
