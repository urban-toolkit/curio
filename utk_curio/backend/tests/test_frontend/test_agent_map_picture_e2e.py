"""Playwright E2E: an agent sees an Autark map as the asker's tab draws it (view.picture).

Ana owns a dataflow whose loader feeds an Autark map, "Population map", a grid
of cells coloured by their population, and the agent she imported is
attached to it (``test_agent_view_pictures_e2e.py`` has
the chart's case, with an editor in the room). Her tab draws the map. She
asks what it shows; the scripted model calls view.picture on the map, and
her tab reads the map in the frame that renders it, as the captures read a
map, and sends that picture, once. The model's next request holds it: as
large as the map's canvas, and a drawn map, mostly opaque and of many
colours, as ``assert_autark_map_drawn`` judges one. Her chat's card shows the
same picture, which the server keeps for her, and the chat it keeps holds
the picture's id, never its bytes.

The map needs WebGPU, so this runs on a GPU runner (``runner_split.py``).
"""

from __future__ import annotations

import json
from io import BytesIO
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import expect

from .test_agent_view_pictures_e2e import (
    PictureRequests,
    Room,
    _node,
    askers_card,
    chat_holds_only_its_id,
    dataflow,
    kept_for_the_asker,
    look,
    open_chat,
    pixels,
    send,
    the_picture_sent,
)
from .utils import (
    assert_autark_map_drawn,
    assert_map_legend,
    node_locator,
    read_node_error_text,
    require_webgpu,
    run_all_and_wait,
    script_agent_replies,
    wait_for_node_settled,
)

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

OWNER, OWNER_NAME = "map_picture_owner_e2e", "Map Picture Owner"
PROJECT = "Agent map picture"
LOADER, MAP = "map-picture-cells", "map-picture-map"
TITLE = "Population map"
# A 10 x 10 grid of cells over Chicago, each with its own value, so the map
# draws many colours (``assert_autark_map_drawn`` wants more than 8), as the
# other Autark map tests draw one (``test_hidden_maps_e2e.py``).
LOADER_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import box\n"
    "\n"
    "cells, pop = [], []\n"
    "for i in range(10):\n"
    "    for j in range(10):\n"
    "        x, y = -87.70 + 0.006 * i, 41.86 + 0.006 * j\n"
    "        cells.append(box(x, y, x + 0.005, y + 0.005))\n"
    "        pop.append(i * 10 + j)\n"
    'return gpd.GeoDataFrame({"pop": pop}, geometry=cells, crs="EPSG:4326")\n'
)
#: The title of the layer's legend, which autk-map shows over the map.
LEGEND = "People per cell"
MAP_ON_INPUT = json.dumps({"map": {"layerRefs": [{
    "dataRef": "input_0",
    "title": LEGEND,
    "getFnv": "pop",
    "getFnvType": "quantitative",
    "colorMapInterpolator": "interpolateViridis",
}]}}, indent=2)
ASKED = "What does the map show?"
REPLY = "A grid of cells, more people to the north east."

# The map's canvas in the page, at its own pixels: autkGrammarBehavior draws
# the node's first map on 'autk-grammar-map-' + nodeId.
_MAP_SIZE_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    return canvas ? [canvas.width, canvas.height] : null;
}"""

# The legend autk-map shows over the map (its canvas's parent holds it): its
# box on the canvas, in the canvas's own pixels, as the tab lays it out.
_LEGEND_ON_THE_MAP_JS = """(id) => {
    const canvas = document.getElementById('autk-grammar-map-' + id);
    const legend = canvas && canvas.parentElement
        ? canvas.parentElement.querySelector(':scope > [id^="autkMapLegend-"]') : null;
    if (!legend || getComputedStyle(legend).visibility !== 'visible') return null;
    const map = canvas.getBoundingClientRect();
    const box = legend.getBoundingClientRect();
    const across = canvas.width / map.width;
    const down = canvas.height / map.height;
    return {left: (box.left - map.left) * across, top: (box.top - map.top) * down,
            width: box.width * across, height: box.height * down};
}"""


def legend_held(picture: bytes, legend: dict, shown: bytes) -> float:
    """How much of the legend as the tab shows it (*shown*, its pixels on the
    page) the picture holds where the tab shows it over the map (*legend*,
    its box in the canvas's pixels, which the picture keeps): the share of
    the legend's pixels whose every channel is within a few levels of the
    picture's there."""
    from PIL import Image

    drawn = Image.open(BytesIO(picture)).convert("RGB")
    tab = Image.open(BytesIO(shown)).convert("RGB")
    box = tuple(round(value) for value in (legend["left"], legend["top"], legend["left"] + legend["width"],
                                           legend["top"] + legend["height"]))
    there = drawn.crop(box).resize(tab.size)
    near = sum(1 for one, other in zip(there.get_flattened_data(), tab.get_flattened_data())
               if max(abs(a - b) for a, b in zip(one, other)) <= 24)
    return near / max(1, tab.size[0] * tab.size[1])


def _spec() -> dict:
    return dataflow(PROJECT, [
        _node(LOADER, "curio.builtin/data-loading", 0, LOADER_CODE),
        _node(MAP, "curio.builtin/autk-grammar", 645, MAP_ON_INPUT, title=TITLE),
    ], LOADER, MAP)


@pytest.fixture()
def room(app_frontend: "FrontendPage", current_server: str, browser):
    opened = Room(app_frontend.base_url, current_server, browser, _spec())
    try:
        yield opened
    finally:
        opened.close()


def test_the_askers_tab_reads_the_map_in_the_frame_that_renders_it_for_the_agent(room):
    owner = room.person(OWNER, OWNER_NAME, owns=True)
    room.attach(MAP)
    anas = PictureRequests(owner)

    # Ana's tab draws the map.
    room.open(owner, "owner")
    require_webgpu(owner)
    run_all_and_wait(owner, timeout_ms=180000)
    status = wait_for_node_settled(owner, MAP, node_type="autk-grammar", timeout_ms=120000)
    detail = read_node_error_text(node_locator(owner, MAP)) if status == "error" else ""
    assert status == "done", f"the map did not draw in Ana's tab: {detail}"
    assert_autark_map_drawn(owner, MAP)
    # Her tab shows the layer's legend over the map: where, and its pixels,
    # read before her chat opens beside the map.
    assert_map_legend(owner, MAP, LEGEND)
    legend = owner.evaluate(_LEGEND_ON_THE_MAP_JS, MAP)
    assert legend, "Ana's tab shows no legend over the map"
    shown = owner.locator(f"#autk-grammar-map-{MAP}").locator("xpath=..").locator(
        ':scope > [id^="autkMapLegend-"]').screenshot()
    ana = open_chat(owner, MAP)

    # Ana asks, and the model looks at the map. A tab that cannot render the
    # map within its draw time says so in the call's result, which the check
    # of the picture sent prints.
    script_agent_replies(room.backend, look(MAP), REPLY, dataflow=room.project_id,
                         native_tools=True, pictures=True)
    send(ana, ASKED)
    expect(ana.get_by_text(REPLY)).to_be_visible(timeout=90000)

    # The model's request after its call held the picture Ana's tab read, as
    # large as the map's canvas. A tab that drew none said which check
    # declined it, which the failure prints.
    picture = the_picture_sent(room, anas.said)
    canvas = owner.evaluate(_MAP_SIZE_JS, MAP)
    assert canvas and abs(canvas[0] - picture["width"]) <= 1 and abs(canvas[1] - picture["height"]) <= 1, (
        f"the picture is {picture['width']} x {picture['height']}, the map's canvas {canvas}"
    )
    assert len(anas.answers()) == 1, f"Ana's tab answered {len(anas.answers())} times: {anas.seen}"

    # Her chat shows that picture on its card, and the server keeps it for
    # her: a drawn map, not a canvas read back blank.
    picture_id = askers_card(ana, picture, TITLE)
    kept = kept_for_the_asker(room, picture_id, picture, others=())
    every = pixels(kept)
    solid = [pixel[:3] for pixel in every if pixel[3] >= 250]
    opaque, colours = len(solid) / max(1, len(every)), len(set(solid))
    assert colours > 8 and opaque > 0.5, (
        f"the picture of the map is {opaque:.0%} opaque with {colours} opaque colours: no map drawn"
    )
    # The picture holds the legend where her tab shows it over the map (the
    # Evaluator's dev check: the tab showed one, and the picture held none).
    held = legend_held(kept, legend, shown)
    assert held >= 0.8, (
        f"the picture holds {held:.0%} of the legend's pixels where Ana's tab shows it over the map, at {legend}"
    )
    chat_holds_only_its_id(room, picture_id, MAP, TITLE, picture, OWNER_NAME)
