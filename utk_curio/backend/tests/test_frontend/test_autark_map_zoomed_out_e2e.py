"""Playwright E2E: zoomed out, an Autark map stays in sight and in use, with nothing over it.

A node gives way to its summary under 50% zoom, but a map keeps its output, with
its name over its card (``test_canvas_levels_e2e.py`` has the other nodes). At 35%:

- the map is the one drawn before, on the same canvas element at the same size,
  and a double-click on it picks the square under the pointer;
- nothing of Curio's lies over it, though a second map stands so close under it
  that the second one's name falls on the first one's card: the names are drawn
  under every node.

It runs an Autark map, which needs WebGPU: without an adapter it fails.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_map_zoomed_out_e2e.py -v
"""
from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_autark_map_zoom_pick_e2e import DATA, MAP, RUN_MS, _lit_names, _spec, _wait_for
from .utils import (
    assert_autark_map_drawn,
    assert_nothing_over_autark_map,
    dismiss_toasts,
    park_pointer,
    require_owner_view,
    require_webgpu,
    run_all_and_wait,
    settled_viewport,
    stub_login_and_enter_workflow,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

SECOND = "zoomed-out-second-map"
FAR = 0.35

_AT_ZOOM_JS = """([id, zoom]) => {
    const flow = window.__curio_reactFlow;
    const node = flow.getNodes().find((n) => n.id === id);
    flow.setCenter(node.position.x + node.width / 2, node.position.y + node.height / 2, {zoom, duration: 0});
}"""

# Marks a map's canvas, and says whether it was marked before, its size, and its box on screen.
_CANVAS_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    const was = !!canvas.__zoomedOutTest;
    canvas.__zoomedOutTest = true;
    const box = canvas.getBoundingClientRect();
    return {was, size: [canvas.offsetWidth, canvas.offsetHeight], box: [box.left, box.top, box.right, box.bottom]};
}"""

_CAPTION_JS = """(id) => {
    const b = document.querySelector(`[data-curio-caption-of="${id}"]`).getBoundingClientRect();
    return [b.left, b.top, b.right, b.bottom];
}"""


def _two_maps() -> dict:
    spec = _spec()
    nodes, edges = spec["dataflow"]["nodes"], spec["dataflow"]["edges"]
    first = nodes[1]
    first["title"] = "Squares"
    # 12 px under it, so its name, about 26 px on screen, falls on the first one's card.
    nodes.append({**first, "id": SECOND, "title": "The same squares", "y": first["y"] + first["height"] + 12})
    edges.append({**edges[0], "id": f"reactflow__edge-{DATA}out-{SECOND}in", "target": SECOND})
    return spec


def test_zoomed_out_a_map_is_still_drawn_and_picked_with_nothing_over_it(
    app_frontend: "FrontendPage", current_server: str, page,
):
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Zoomed Out Map",
        username=f"zoomed_out_map_{uuid.uuid4().hex[:8]}",
        project_name="Zoomed out maps",
        project_spec=_two_maps(),
    )
    require_owner_view(page)
    page.wait_for_selector(".react-flow__node", timeout=45000)
    require_webgpu(page)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    dismiss_toasts(page)
    park_pointer(page, bare=True)
    page.evaluate(_AT_ZOOM_JS, [MAP, 0.9])
    settled_viewport(page)
    assert_autark_map_drawn(page, MAP, timeout=60000)
    before = page.evaluate(_CANVAS_JS, MAP)

    page.evaluate(_AT_ZOOM_JS, [MAP, FAR])
    assert abs(settled_viewport(page)["zoom"] - FAR) < 0.001
    for node_id, name in ((MAP, "Squares"), (SECOND, "The same squares")):
        expect(page.locator(f'[data-curio-caption-of="{node_id}"] [data-curio-summary-name]')).to_have_text(name)
        assert_autark_map_drawn(page, node_id, timeout=60000)
        assert_nothing_over_autark_map(page, node_id)
    now = page.evaluate(_CANVAS_JS, MAP)
    assert now["was"] and now["size"] == before["size"], f"the map was made again: {before} then {now}"

    # The second one's name does reach the first one's canvas, which is what shows there.
    left, top, right, bottom = now["box"]
    name_left, name_top, _name_right, _name_bottom = page.evaluate(_CAPTION_JS, SECOND)
    at = [name_left + 30, (name_top + bottom) / 2]
    assert name_top < bottom - 2 and left < at[0] < right, (now, name_left, name_top)
    assert page.evaluate(
        "([id, x, y]) => document.elementFromPoint(x, y) === document.getElementById('autk-grammar-map-' + id)", [MAP, *at]
    ), "the second map's name lies over the first map"

    page.mouse.dblclick((left + right) / 2, (top + bottom) / 2)
    lit = _wait_for(lambda: _lit_names(page), ["middle"])
    assert lit == ["middle"], f"a double-click on the middle of the map lit {lit}"
    assert abs(settled_viewport(page)["zoom"] - FAR) < 0.001, "a double-click on the map zoomed the canvas"
