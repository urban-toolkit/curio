"""Playwright E2E: an Autark map draws a whole city's network of streets.

A node makes the streets in Python, a grid over Chicago with the columns a
street table has, 300,000 of them and then 900,000. A map that only draws its
input goes without the database in the browser (``adapters/node/autkDrawnDirectly.ts``),
which takes 100 MB of GeoJSON a layer: a map of 300,000 such streets ended in
``Current transaction is aborted (please ROLLBACK)``.

1. The map ends in Done, and it draws every street.
2. A double-click on the middle of the map, where the document's camera looks
   at the middle of one street, picks that street: the node lights its row.
3. The wheel takes the map out until it shows the whole city, then a drag and
   the wheel move it for some seconds. When the map was ready, and the time
   between two frames of the page while it moved, are printed and recorded for
   the CI report.

It runs an Autark map, which needs WebGPU: without an adapter it fails.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_large_network_map_e2e.py -v -s
"""
from __future__ import annotations

import json
import math
import time
import uuid
from typing import TYPE_CHECKING

import pytest

from .test_autark_map_zoom_pick_e2e import _wait_for
from .utils import (
    dismiss_toasts,
    frame_nodes,
    node_locator,
    read_node_error_text,
    require_owner_view,
    require_webgpu,
    run_all_and_wait,
    stub_login_and_enter_workflow,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

STREETS = "network-streets"
MAP = "network-map"
#: How long the run of the largest network may take.
RUN_MS = 300000
#: Where the grid starts, in degrees, and how far it goes each way: about 31 by 42 km.
WEST, SOUTH, ACROSS = -87.85, 41.65, 0.38
#: How long the drag and the wheel each move the map, in seconds.
MOVES_S = 4

#: ``COUNT`` streets of three corners each, every second one going north. The
#: last two columns name the avenues a street goes from and to.
STREETS_CODE = f"""import geopandas as gpd
import numpy as np
import shapely

count = COUNT
blocks = int(np.ceil(np.sqrt(count / 2)))
street = np.arange(count)
east, north, upright = street // 2 % blocks, street // 2 // blocks, street % 2
step = {ACROSS} / blocks
start = np.column_stack([{WEST} + east * step, {SOUTH} + north * step])
side = np.column_stack([(1 - upright) * step, upright * step])
corners = np.stack([start, start + side / 2, start + side], axis=1)
return gpd.GeoDataFrame(
    {{
        "street": street,
        "name": [f"West {{at}} Street" for at in north],
        "kind": np.array(["residential", "tertiary", "secondary", "primary"])[street % 4],
        "surface": "asphalt",
        "lanes": 1 + street % 4,
        "speed": 20 + street % 4 * 5,
        "traffic": street * 7 % 101,
        "from": [f"North {{at}} Avenue, City of Chicago" for at in east],
        "to": [f"North {{at + 1}} Avenue, City of Chicago" for at in east],
    }},
    geometry=shapely.linestrings(corners),
    crs="EPSG:4326",
)
"""

# When the map node's status changes, by the page's clock, from now on.
_WATCH_STATUS_JS = """(id) => {
    const read = () => document.querySelector(`.react-flow__node[data-id="${id}"] [data-curio-node-status]`)
        ?.getAttribute('data-curio-node-status') ?? null;
    const seen = window.__curioTestStatuses = [];
    let last = read();
    new MutationObserver(() => {
        const now = read();
        if (now !== last) seen.push([now, performance.now()]);
        last = now;
    }).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-curio-node-status'] });
}"""

# The time of each frame of the page, and of each piece of work the page hands
# the graphics card, until __curioTestFrames() ends the watch and returns them.
_WATCH_FRAMES_JS = """() => {
    const [frames, submits] = [[], []];
    const queue = GPUQueue.prototype;
    const { submit } = queue;
    queue.submit = function (...work) {
        submits.push(performance.now());
        return submit.apply(this, work);
    };
    let on = true;
    const tick = () => {
        if (!on) return;
        frames.push(performance.now());
        requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    window.__curioTestFrames = () => {
        on = false;
        queue.submit = submit;
        return { frames, submits };
    };
}"""

_STATE_JS = "(id) => window.__curio_mapState(id)"
_EYE_JS = "(id) => window.__curio_mapViews(id)[0].eye"


def _spec(count: int, middle: tuple[float, float]) -> dict:
    """The streets, and a map of them that looks at *middle*."""
    document = {"map": {
        "camera": {"center": list(middle), "zoom": 15},
        "layerRefs": [{"dataRef": "input_0", "isPick": True, "getFnv": "traffic", "getFnvType": "quantitative", "width": 8}],
    }}

    def node(node_id: str, node_type: str, x: int, content: str) -> dict:
        return {"id": node_id, "type": node_type, "x": x, "y": 120, "content": content,
                "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []}}

    nodes = [
        node(STREETS, "curio.builtin/data-loading", 0, STREETS_CODE.replace("COUNT", str(count))),
        {**node(MAP, "curio.builtin/autk-grammar", 700, json.dumps(document, indent=2)), "width": 900, "height": 520},
    ]
    edges = [{"id": f"reactflow__edge-{STREETS}out-{MAP}in", "source": STREETS, "target": MAP,
              "sourceHandle": "out", "targetHandle": "in"}]
    return {"dataflow": {"name": f"Network of {count}", "task": "", "nodes": nodes, "edges": edges}}


def _lit(page) -> list:
    """The streets the map lights, by their number."""
    return [row["street"] for row in page.evaluate(_STATE_JS, MAP)["input_0"]["lit"]]


def _move_the_map(page, middle: tuple[float, float], reach: float) -> float:
    """Out to the whole city, round it by a drag, then in and out by the wheel,
    each for MOVES_S. Returns how high the camera stood once it was out."""
    x, y = middle
    page.mouse.move(x, y)
    for _ in range(10):
        page.mouse.wheel(0, 200)
        page.wait_for_timeout(50)
    out = page.evaluate(_EYE_JS, MAP)[2]
    page.mouse.down()
    began = time.monotonic()
    while (since := time.monotonic() - began) < MOVES_S:
        turn = 2 * math.pi * since / 2
        page.mouse.move(x + reach * math.sin(turn), y + reach * (1 - math.cos(turn)) / 2)
    page.mouse.move(x, y)
    page.mouse.up()
    began, turns = time.monotonic(), 0
    while time.monotonic() - began < MOVES_S:
        page.mouse.wheel(0, 40 if turns // 20 % 2 else -40)
        turns += 1
        page.wait_for_timeout(16)
    return out


@pytest.mark.parametrize("count", [300_000, 900_000])
def test_a_map_draws_a_citys_network_and_a_click_picks_a_street(
    app_frontend: "FrontendPage", current_server: str, page, record_property, count: int,
):
    # A street going east near the middle of the grid, and the corner in its middle.
    blocks = math.ceil(math.sqrt(count / 2))
    east, north = blocks // 3, blocks // 2
    street, step = 2 * (north * blocks + east), ACROSS / blocks
    spec = _spec(count, (WEST + (east + 0.5) * step, SOUTH + north * step))
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Autark Network",
        username=f"autk_network_{uuid.uuid4().hex[:8]}",
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    require_webgpu(page)
    page.evaluate(_WATCH_STATUS_JS, MAP)
    clicked = page.evaluate("() => performance.now()")
    run_all_and_wait(page, timeout_ms=RUN_MS)

    # 1. Every street is on the map.
    ended = wait_for_node_settled(page, MAP, node_type="autk-grammar", timeout_ms=RUN_MS)
    assert ended == "done", f"the map of {count:,} streets did not draw: {read_node_error_text(node_locator(page, MAP))}"
    drawn = page.evaluate(_STATE_JS, MAP)["input_0"]["drawn"]
    assert drawn == count, f"the map draws {drawn:,} of {count:,} streets"
    states = [[state, round((at - clicked) / 1000, 1)] for state, at in page.evaluate("() => window.__curioTestStatuses")]
    measured = {"s from Run All to each state of the map": states}

    # 2. A double-click on the middle picks the street the camera looks at.
    dismiss_toasts(page)
    frame_nodes(page, [MAP])
    box = page.locator(f"#autk-grammar-map-{MAP}").bounding_box()
    assert box, "the map has no canvas on the page"
    middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.dblclick(*middle)
    lit = _wait_for(lambda: _lit(page), [street])
    assert lit == [street], f"a double-click on street {street} lit {lit}"

    # 3. How evenly the map moves.
    high = page.evaluate(_EYE_JS, MAP)[2]
    page.evaluate(_WATCH_FRAMES_JS)
    out = _move_the_map(page, middle, 0.2 * min(box["width"], box["height"]))
    seen = page.evaluate("() => window.__curioTestFrames()")
    assert out > 10 * high, f"the wheel took the camera from {high:.0f} m to {out:.0f} m, not out over the city"
    gaps = sorted(after - before for before, after in zip(seen["frames"], seen["frames"][1:]))
    assert gaps and seen["submits"], f"the map drew nothing as it moved: {len(gaps)} frames, {len(seen['submits'])} drawings"
    measured |= {
        "frames": len(gaps),
        "ms between frames, half within": round(gaps[len(gaps) // 2], 1),
        "19 of 20 within": round(gaps[len(gaps) * 19 // 20], 1),
        "at most": round(gaps[-1], 1),
        "drawings": len(seen["submits"]),
    }
    print(f"\n{count:,} streets: {json.dumps(measured)}")
    record_property(f"a map of {count:,} streets", json.dumps(measured))
