"""A lens people drag over the maps of an Autark node (``lens``, ``isLens``).

A node's data section loads a gray ``ground`` of the Chicago Loop, 2,000 by
1,200 metres, and a red sheet ``wet`` over all of it, and another's a ``region``
in its south-west, which reaches 100 metres past it. They hand them on to a node
of two maps side by side, which draw the ground and, in their lens alone, the
sheet. The first map's lens starts at the region, and the second shares it.

The region is on the node's first circle. autk-db cuts every table to the first
it loads, and a table that says only where a lens starts goes last: the ground
is drawn whole. And it cuts the region to the ground, and the lens starts at the
whole of it all the same. Here a person:

- drags the lens on the second map, by its inside, then on the first by a
  corner: both maps show the sheet where the lens is now and nowhere else, and
  neither the maps' view nor the node moves;
- runs the node again: the lens is where they left it. So it is once they hid it
  (``isSkip``) and showed it again;
- starts it at a box in degrees instead (``bbox``): the lens goes there.

Where the lens is comes from autk-map's own objects
(``window.__curio_mapDrawing``), and what the maps show from their canvases, read
at places of the ground a hundred metres apart.

The maps need WebGPU, so this test runs on CI's GPU job.
"""
from __future__ import annotations

import base64
import json
import time
from io import BytesIO

import pytest

from .test_autark_map_keys_e2e import AUTARK_TYPE, LOOP, _edge, _feature, _node, _open, _source, _world_mercator
from .test_widget_tags_e2e import _open_tab
from .utils import (
    assert_in_view, assert_nothing_over_autark_map, at_fraction, autark_map_framing, autark_view_element, dismiss_toasts, frame_nodes,
    node_locator, play_node, play_node_and_wait_for_its_run, set_node_code, wait_for_node_done,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS

pytestmark = pytest.mark.accounts

PLACES, LOADER, MAPS = "lens-region", "lens-tables", "lens-maps"
GRAY, RED = (128, 128, 128), (200, 0, 0)
#: The ground's width and height, and the region and the box in degrees the lens starts at, in metres from its south-west corner.
WIDE, HIGH = 2000, 1200
REGION, IN_DEGREES = (200, -100, 700, 300), (1250, 250, 1750, 950)
BBOX = [-87.619427, 41.824666, -87.614935, 41.829370]
#: How far, in metres, the lens may be from where the pointer dropped it: a map draws the ground at about 5 metres a pixel.
NEAR = 25


def _block(west: float, south: float, east: float, north: float) -> dict:
    corners = [(west, south), (east, south), (east, north), (west, north), (west, south)]
    return _feature({"type": "Polygon", "coordinates": [[[LOOP[0] + x, LOOP[1] + y] for x, y in corners]]})


DATA = [_source("ground", [_block(0, 0, WIDE, HIGH)]), _source("wet", [_block(0, 0, WIDE, HIGH)])]


def _maps(lens: dict) -> str:
    """The document of the two maps, the first with *lens*, which the second shares."""
    layers = [{"dataRef": "ground", "color": "#808080", "stroke": False}, {"dataRef": "wet", "color": "#c80000", "stroke": False, "isLens": True}]
    maps = [{"id": "one", "lens": lens, "showUi": False, "layerRefs": layers}, {"lens": "one", "showUi": False, "layerRefs": layers}]
    return json.dumps({"layout": {"type": "horizontal", "gap": 8}, "map": maps}, indent=2)


def _lens_at(page, expected: tuple | None, what: str) -> dict | None:
    """The lens of both maps, its bounds in metres from the ground's south-west corner, once it is near *expected* on both, the one as
    the other; with None, once neither map has one."""
    deadline = time.monotonic() + 30
    while True:
        lenses = [page.evaluate("([id, view]) => window.__curio_mapDrawing(id, view)?.lens ?? null", [MAPS, view]) for view in ("one", 1)]
        bounds = [lens and [edge - LOOP[side % 2] for side, edge in enumerate(lens["bounds"])] for lens in lenses]
        if expected is None and bounds == [None, None]:
            return None
        if expected and bounds[0] and bounds[0] == bounds[1] and all(abs(edge - wanted) < NEAR for edge, wanted in zip(bounds[0], expected)):
            return {**lenses[0], "bounds": bounds[0]}
        assert time.monotonic() < deadline, f"{what}: the lens is at {bounds}, not at {expected}"
        page.wait_for_timeout(250)


def _on_canvas(lens: dict, x: float, y: float) -> tuple[float, float]:
    """Where a place of the ground is on a canvas, in fractions of it, by where the *lens* on it is: the maps look straight down."""
    (west, south, east, north), ((left, bottom), (right, top)) = lens["bounds"], lens["corners"]
    return left + (x - west) / (east - west) * (right - left), bottom + (y - south) / (north - south) * (top - bottom)


def _assert_red_in_the_lens_alone(page, lens: dict, what: str, *, shown: bool = True) -> None:
    """Each map is red where the *lens* is, when it is *shown*, and gray around it. Places near its outline are left out."""
    from PIL import Image

    west, south, east, north = lens["bounds"]
    for view in range(2):
        url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, autark_view_element(MAPS, view))
        assert url, f"map {view} has no canvas"
        picture = Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGB")
        seen = {"inside": 0, "around": 0}
        for x in range(50, WIDE, 100):
            for y in range(50, HIGH, 100):
                if min(abs(x - west), abs(x - east), abs(y - south), abs(y - north)) < 60:
                    continue
                inside = west < x < east and south < y < north
                fx, fy = _on_canvas(lens, x, y)
                color = picture.getpixel((int(fx * picture.width), int(fy * picture.height)))
                wanted = RED if inside and shown else GRAY
                assert max(abs(a - b) for a, b in zip(color, wanted)) < 12, f"{what}: map {view} is {color} at {(x, y)} m, not {wanted}, with its lens at {lens['bounds']}"
                seen["inside" if inside else "around"] += 1
        assert seen["inside"] >= 6 and seen["around"] >= 90, f"{what}: only {seen} places were looked at"


def _drag(page, view: int, lens: dict, start: tuple[float, float], end: tuple[float, float]) -> None:
    """Drags map *view* from one place of the ground to another."""
    canvas = page.locator(f"#autk-grammar-map-{autark_view_element(MAPS, view)}").bounding_box()
    points = [assert_in_view(page, *at_fraction(canvas, _on_canvas(lens, *place)), f"{place} m on map {view}") for place in (start, end)]
    page.mouse.move(*points[0])
    page.mouse.down()
    page.mouse.move(*points[1], steps=8)
    page.mouse.up()


def _assert_framed(page) -> None:
    """Both maps show the whole ground, with nothing of Curio's over them."""
    for view in range(2):
        assert (problem := autark_map_framing(page, MAPS, view=view, timeout=60000)) is None, problem
        assert_nothing_over_autark_map(page, MAPS, view=view)


def _run(page, lens: dict) -> None:
    """Writes the maps with *lens* in the node, and runs it."""
    _open_tab(page, MAPS, "grammar")
    set_node_code(page, MAPS, _maps(lens))
    assert play_node_and_wait_for_its_run(page, MAPS, node_type=AUTARK_TYPE) == "done"
    _open_tab(page, MAPS, "output")
    dismiss_toasts(page)
    _assert_framed(page)


def test_one_lens_moves_on_both_maps_and_stays_where_a_person_left_it(app_frontend, current_server, page):
    in_degrees = [*_world_mercator(*BBOX[:2]), *_world_mercator(*BBOX[2:])]
    assert in_degrees == pytest.approx([edge + LOOP[side % 2] for side, edge in enumerate(IN_DEGREES)], abs=1), "the box in degrees is another"
    maps = {**_node(MAPS, 820, 40, {}), "content": _maps({"dataRef": "region"}), "width": 1100, "height": 560}
    loaders = [_node(PLACES, 120, 40, {"data": [_source("region", [_block(*REGION)])]}), _node(LOADER, 120, 560, {"data": DATA})]
    edges = [_edge(PLACES, MAPS), {**_edge(LOADER, MAPS), "id": f"reactflow__edge-{LOADER}out-{MAPS}in_1", "targetHandle": "in_1"}]
    errors = _open(page, app_frontend, current_server, "Autark Lens", [*loaders, maps], edges)
    play_node(page, MAPS)
    wait_for_node_done(page, MAPS, node_type=AUTARK_TYPE)
    frame_nodes(page, [MAPS])
    dismiss_toasts(page)
    _assert_framed(page)

    lens = _lens_at(page, REGION, "the lens starts at the region")
    assert lens["layers"] == ["wet"], lens
    _assert_red_in_the_lens_alone(page, lens, "at the region")

    # By its inside, on the map that shares it, 900 m east and 600 m north. Then by its north-east corner, on the other.
    placed = lambda: (page.evaluate("(id) => window.__curio_mapViews(id)", MAPS), node_locator(page, MAPS).bounding_box())  # noqa: E731
    before = placed()
    _drag(page, 1, lens, (450, 100), (1350, 700))
    lens = _lens_at(page, (1100, 500, 1600, 900), "dragged on the second map")
    _assert_red_in_the_lens_alone(page, lens, "dragged")
    _drag(page, 0, lens, (1600, 900), (1800, 1100))
    left = (1100, 500, 1800, 1100)
    lens = _lens_at(page, left, "a corner dragged on the first map")
    _assert_red_in_the_lens_alone(page, lens, "resized")
    assert placed() == before, "dragging the lens moved a map's view, or the node"

    # Run again, hidden and shown again, it is where it was left.
    kept = lens["bounds"]
    assert play_node_and_wait_for_its_run(page, MAPS, node_type=AUTARK_TYPE) == "done"
    _assert_framed(page)
    lens = _lens_at(page, left, "run again")
    assert lens["bounds"] == kept, f"a run moved the lens from {kept} to {lens['bounds']}"
    _assert_red_in_the_lens_alone(page, lens, "run again")
    _run(page, {"dataRef": "region", "isSkip": True})
    _lens_at(page, None, "hidden")
    _assert_red_in_the_lens_alone(page, lens, "hidden", shown=False)
    _run(page, {"dataRef": "region"})
    assert _lens_at(page, left, "shown again")["bounds"] == kept

    # A document that starts it elsewhere takes it there.
    _run(page, {"bbox": BBOX})
    _assert_red_in_the_lens_alone(page, _lens_at(page, IN_DEGREES, "at a box in degrees"), "at a box in degrees")
    assert not [error for error in errors if "[autk-grammar] node error" in error], errors
