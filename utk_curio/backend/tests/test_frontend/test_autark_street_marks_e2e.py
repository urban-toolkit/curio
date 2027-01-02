"""Marks along the streets of a made-up town, from its lines to a click.

Two streets of 400 by 400 meters cross, with four places of calls beside them.
One Autark node cuts the streets where they meet (``streets``), the next adds up
the calls near each piece and averages their level (``nearby``), and one more
finds the corners (``corners``). Then three maps draw them, over map tiles this
test answers itself:

- one draws a bristle at the left of each piece that has a level and a bar at
  its right for its calls (``mark``): three bristles and two bars, in the color
  of their layer, each where it stands on the ground;
- one draws the same beside a city that covers the crossing alone, and names its
  layers by their kind (``[!! input_1:*surface !!]``). autk-db would cut the
  streets to that city: no piece is cut or lost;
- one draws a ring at each corner, with a part for each column above 0.

A click on a bar of the first map reaches the second, which is linked to it: the
bar and the bristle of that piece of street light there, in both of its layers,
and no other.

What a map shows comes from autk-map's own layers (``window.__curio_mapState``)
and from its canvas. The maps need WebGPU, so this test runs on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_street_marks_e2e.py -v
"""
from __future__ import annotations

import base64
import json
import math
import time
from io import BytesIO

import pytest

from .test_autark_map_keys_e2e import LOOP, _edge, _feature, _node, _open, _source
from .utils import (
    assert_autark_map_drawn, assert_in_view, at_fraction, autark_view_element, dismiss_toasts, frame_nodes, require_webgpu,
    run_all_and_wait,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS
from .utils.street_tiles import street_tiles

pytestmark = pytest.mark.accounts

STREETS, CALLS, CITY = "marks-streets", "marks-calls", "marks-city"
CUT, ADD, CORNERS = "marks-cut", "marks-add", "marks-corners"
ALONE, BESIDE, RINGS = "marks-alone", "marks-beside-a-city", "marks-rings"
RED, BLUE = (200, 0, 0), (0, 0, 200)
RUN_MS = 300000


def _line(*places: tuple[float, float], **properties) -> dict:
    return _feature({"type": "LineString", "coordinates": [[LOOP[0] + x, LOOP[1] + y] for x, y in places]}, **properties)


def _call(x: float, y: float, calls: int, level: int) -> dict:
    return _feature({"type": "Point", "coordinates": [LOOP[0] + x, LOOP[1] + y]}, calls=calls, level=level)


#: Ash runs east and Cedar north, and they cross 200 along each. Places are in the map's units, of which a meter on the ground here is 1.34.
WAYS = [_line((0, 0), (200, 0), (400, 0), name="Ash"), _line((200, -200), (200, 0), (200, 200), name="Cedar")]
#: Beside the west of Ash 5 calls of level 3, beside its east 2 of level 1, and beside the south of Cedar none, of level 4.
PLACES = [_call(100, 5, 4, 2), _call(100, -5, 1, 4), _call(300, 5, 2, 1), _call(205, -100, 0, 4)]
SQUARE = _feature({"type": "Polygon", "coordinates": [[
    [LOOP[0] + x, LOOP[1] + y] for x, y in ((150, -50), (250, -50), (250, 50), (150, 50), (150, -50))]]})

BRISTLES = {
    "dataRef": "[!! input_0 !!]", "title": "Bristles", "color": "#0000c8", "isPick": True,
    "mark": {"orientation": "perpendicular", "alignment": "left", "width": 6, "height": {"column": "level", "domain": [0, 4], "range": [0, 40]}},
}
BARS = {
    "dataRef": "[!! input_0 !!]", "title": "Bars", "color": "#c80000", "isPick": True, "selectFields": ["piece_id"],
    "mark": {"method": "rect", "orientation": "perpendicular", "alignment": "right", "height": {"column": "calls", "domain": [0, 5], "range": [0, 40]}},
}
#: The middle of the bar and of the bristle of Ash's west, 40 and 30 meters long, which start 10 and 8 meters from the street.
BAR, BRISTLE = (100, -40), (100, 31)


def _map(*layers: dict) -> dict:
    return {"map": {"basemap": {"source": "osmLight"}, "showUi": False, "layerRefs": list(layers)}}


def _dataflow() -> tuple[list, list]:
    city = [_source("town_surface", [SQUARE], layerType="surface"), _source("town_roads", [_line((150, 0), (250, 0))], layerType="roads")]
    nodes = [
        _node(STREETS, 0, 0, {"data": [_source("ways", WAYS)]}),
        _node(CALLS, 0, 420, {"data": [_source("calls", PLACES)]}),
        _node(CITY, 0, 840, {"data": city}),
        _node(CUT, 620, 0, {"data": [{"type": "streets", "dataRef": "[!! input_0 !!]", "outputTableName": "pieces"}]}),
        _node(ADD, 1240, 0, {"data": [{
            "type": "nearby", "dataRef": "[!! input_0 !!]", "joinDataRef": "[!! input_1 !!]", "distance": 30, "around": "street",
            "sum": ["calls"], "mean": ["level"],
        }]}),
        _node(CORNERS, 1240, 420, {"data": [{
            "type": "corners", "dataRef": "[!! input_0 !!]", "outputTableName": "corners", "mean": ["calls", "level"],
        }]}),
        {**_node(ALONE, 1860, 0, _map(BRISTLES, BARS)), "width": 720, "height": 500},
        {**_node(BESIDE, 1860, 560, _map({"dataRef": "[!! input_1:*surface !!]"}, {"dataRef": "[!! input_1:*roads !!]"}, BRISTLES, BARS)),
         "width": 720, "height": 500},
        {**_node(RINGS, 1860, 1120, _map({
            "dataRef": "[!! input_0 !!]", "title": "Rings", "getFnv": "column", "colorMapCategoryColors": ["#c80000", "#0000c8"],
            "mark": {"chart": {"type": "ring", "columns": ["calls", "level"], "inner": 8, "outer": 20}},
        })), "width": 720, "height": 500},
    ]
    second = lambda source, target: {  # noqa: E731
        **_edge(source, target), "id": f"reactflow__edge-{source}out-{target}in_1", "targetHandle": "in_1"}
    edges = [
        _edge(STREETS, CUT), _edge(CUT, ADD), second(CALLS, ADD), _edge(ADD, CORNERS), _edge(ADD, ALONE),
        _edge(ADD, BESIDE), second(CITY, BESIDE), _edge(CORNERS, RINGS),
        {"id": f"reactflow__edge-{ALONE}in/out-{BESIDE}in/out", "type": "Interaction", "source": ALONE, "target": BESIDE,
         "sourceHandle": "in/out", "targetHandle": "in/out"},
    ]
    return nodes, edges


def _shown(page, node_id: str) -> dict:
    """What the map of *node_id* holds of each of its layers, by its title, else its table."""
    return page.evaluate("(id) => window.__curio_mapState(id)", node_id) or {}


def _drawn(page, node_id: str) -> dict:
    return {title: layer["drawn"] for title, layer in _shown(page, node_id).items()}


def _lit(page, node_id: str) -> dict:
    """The pieces of street each layer of marks lights, by their street and their calls."""
    return {title: [(piece["name"], piece["calls"]) for piece in layer["lit"]]
            for title, layer in _shown(page, node_id).items() if title in ("Bristles", "Bars")}


def _wait_for(page, read, wanted, what: str, *, timeout_s: float = 30.0) -> None:
    deadline = time.monotonic() + timeout_s
    while (got := read()) != wanted:
        assert time.monotonic() < deadline, f"{what}: {json.dumps(got)}, not {json.dumps(wanted)}"
        page.wait_for_timeout(250)


def _on_canvas(page, node_id: str, x: float, y: float) -> tuple[float, float]:
    """Where a place of the town is on the canvas of *node_id*'s map, in fractions of it. The map looks straight down, and autk-map's
    lens is 45 degrees from top to bottom."""
    view = page.evaluate("(id) => window.__curio_mapViews(id)[0]", node_id)
    box = page.locator(f"#autk-grammar-map-{node_id}").bounding_box()
    reach = view["eye"][2] * math.tan(math.radians(22.5))
    east, north = (LOOP[axis] + at - view["origin"][axis] - view["eye"][axis] for axis, at in enumerate((x, y)))
    return 0.5 + east / reach * box["height"] / box["width"] / 2, 0.5 - north / reach / 2


def _color_at(page, node_id: str, place: tuple[float, float]) -> tuple[int, int, int]:
    from PIL import Image

    url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, autark_view_element(node_id, 0))
    assert url, f"the map of {node_id} has no canvas"
    picture = Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")
    fx, fy = _on_canvas(page, node_id, *place)
    return picture.getpixel((int(fx * picture.width), int(fy * picture.height)))


def _assert_color(page, node_id: str, place: tuple[float, float], wanted: tuple[int, int, int], what: str) -> None:
    color = _color_at(page, node_id, place)
    assert max(abs(a - b) for a, b in zip(color, wanted)) < 12, f"{what} is {color} on the map of {node_id}, not {wanted}"


def test_streets_are_cut_and_drawn_as_marks_whose_click_lights_them_beside_a_small_city(app_frontend, current_server, page):
    nodes, edges = _dataflow()
    with street_tiles(page) as tiles:
        errors = _open(page, app_frontend, current_server, "Autark Street Marks", nodes, edges)
        require_webgpu(page)
        run_all_and_wait(page, timeout_ms=RUN_MS)
        dismiss_toasts(page)
        for node_id in (ALONE, BESIDE, RINGS):
            assert_autark_map_drawn(page, node_id, timeout=60000)
        assert tiles, "no map asked for a tile of the street map under it"

        # Four pieces: the north of Cedar has neither a level nor calls near it, and its south no calls.
        assert _drawn(page, ALONE) == {"Bristles": 3, "Bars": 2}
        assert _drawn(page, BESIDE) == {"town_surface": 1, "town_roads": 1, "Bristles": 3, "Bars": 2}
        # Five corners: two parts at each of the three of Ash, one in the south of Cedar, and no ring in its north.
        assert _drawn(page, RINGS) == {"Rings": 7}

        frame_nodes(page, [ALONE, BESIDE])
        for node_id in (ALONE, BESIDE):
            _assert_color(page, node_id, BAR, RED, "the bar of Ash's west")
            _assert_color(page, node_id, BRISTLE, BLUE, "the bristle of Ash's west")
        assert _lit(page, BESIDE) == {"Bristles": [], "Bars": []}, "marks are lit before any click"

        canvas = page.locator(f"#autk-grammar-map-{ALONE}").bounding_box()
        page.mouse.dblclick(*assert_in_view(page, *at_fraction(canvas, _on_canvas(page, ALONE, *BAR)), "the bar of Ash's west"))
        west = {"Bristles": [["Ash", 5]], "Bars": [["Ash", 5]]}
        _wait_for(page, lambda: {title: [list(piece) for piece in lit] for title, lit in _lit(page, BESIDE).items()}, west,
                  "the click on a bar lights beside the city")
        assert _lit(page, ALONE)["Bars"] == [("Ash", 5)], "the bar clicked is not lit on its own map"
        assert not [error for error in errors if "[autk-grammar] node error" in error], errors
