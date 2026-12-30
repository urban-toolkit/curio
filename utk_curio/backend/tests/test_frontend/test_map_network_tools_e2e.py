"""Playwright E2E: the Map Editor node's tools for a network of lines, on an
Autark map (``curio.builtin/autk-grammar``), with the real mouse.

A loader hands on eleven lines of a sidewalk network in Chicago, each named
by its ``segment_id``: line 101 across the south with a corner in its middle,
lines 102, 103 and 104 meeting at one corner to the north, five footways in
the block between them, a crosswalk on its east side and a second line further
south. The loader feeds a Map Editor node, which feeds an Autark map, and an
interaction edge links the two.

1. Split, a shape mode of a line picked in Edit: with the pointer near the
   line, the map shows the line, its ends and the point a click splits it at.
   The click writes line 101 redrawn up to that point and the rest as line
   112, the layer's next ``segment_id``, with line 101's values, both labelled
   "Split 101". Commit edits hands on both parts, meeting at that point.
2. Snap ends to corners, on in Add lines from the start: a line drawn with each
   end a few pixels off a corner ends on the two corners, as the map shows
   while it is drawn. The node counts its points, and its Finish ends it.
3. Remove's At a point: the corner under the pointer and the three lines that
   meet there show on the map, and a click picks the three for one removal.
4. Remove's In a box: a drag with Shift held draws a box, the lines with a
   corner in it lit while it is dragged, and letting go picks them, the one
   partly outside it whole, for one removal.
5. The same network held in metres, in a UTM zone: a line added where the map
   draws a corner and a place between the lines is handed on there, and At a
   point picks the lines that meet where the map draws their corner.
6. The same network as one item of a dict, beside a raster the map draws under
   it: a line clicked is removed, and the raster stays. Commit edits hands the
   dict on, and a Python node below reads both items by their names.

In the node, Click ends each way of picking and Pan ends Split; nothing lies
over the map while a tool is used. Which lines the map lights before a pick is
read off its own pixels: its drawing tools light them, not the lines' layer.

Interaction frames take both nodes before and after each tool's gesture: the
map with what the tool shows, then with what it did. The network in UTM and
the one beside a raster take none: the map draws them as it draws the one in
degrees. They run an Autark map, which needs WebGPU: without an adapter they
fail.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_map_network_tools_e2e.py -v
"""

from __future__ import annotations

import json
import math
from typing import TYPE_CHECKING

from playwright.sync_api import expect

import pytest

from .test_map_edits_e2e import (
    _MAP_STATE_JS,
    _SHOWN_JS,
    EDIT_TYPE,
    MAP_HIGHLIGHT,
    MAP_TYPE,
    NO_EDITS,
    RUN_MS,
    _assert_framed,
    _assert_linked,
    _assert_same_shape,
    _back_to_layers,
    _commit,
    _done,
    _drawn,
    _edited_map,
    _edits_of,
    _enter,
    _frame,
    _handed_layers,
    _map,
    _map_pixels,
    _open,
    _wait_for_count_of_edits,
    _wait_for_edits,
    _wait_for_lit,
    _wait_for_redraw,
    _wait_for_selection,
)
from .test_widget_tags_e2e import _open_tab
from .utils import (
    _OUTPUT_ARTIFACT_JS,
    INTERACTION_MIN_CHANGED_PIXELS,
    INTERACTION_SHOWN_TIMEOUT_MS,
    assert_in_view,
    assert_nothing_over_autark_map,
    canvas_painted_at_shown_zoom,
    changed_pixels,
    dismiss_toasts,
    frame_nodes,
    keep_drawing,
    load_artifact_as_dict,
    node_locator,
    run_all_and_wait,
    wait_for_node_capture,
    wait_for_node_still,
    wait_for_run_guard_released,
)
from .utils.node_drawings import _MAP_DRAWING_JS

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

LOAD, EDIT, MAP, READ = "net-load", "net-edit", "net-map", "net-read"
#: The dataflow's name, and what its map is called on the canvas.
NAME = "Sidewalk network"
MAP_TITLE = "Sidewalk map"
#: The layer of the node's one input, and the column that names its lines.
LAYER = "input_0"
KEY = "segment_id"
#: The stem of the frames, which no file holds.
STEM = "map-network-tools"

# The lines on a grid: a step east is 0.0005 degrees of longitude, about 41 m
# here, and a step north 0.0004 degrees of latitude, about 44 m.
X0, DX = -87.65, 0.0005
Y0, DY = 41.878, 0.0004


def _at(gx: float, gy: float) -> tuple[float, float]:
    """The point *gx* steps east and *gy* steps north of the grid's origin, in degrees."""
    return (round(X0 + gx * DX, 7), round(Y0 + gy * DY, 7))


#: Each line: its segment_id, f_type, length_m and corners on the grid.
NETWORK = (
    (101, "sidewalk", 497.0, ((0, 2), (6, 2), (12, 2))),
    (102, "sidewalk", 248.0, ((0, 6), (6, 6))),
    (103, "sidewalk", 248.0, ((6, 6), (12, 6))),
    (104, "sidewalk", 222.0, ((6, 6), (6, 11))),
    (105, "footway", 67.0, ((8, 2.8), (8, 4.3))),
    (106, "footway", 67.0, ((8.5, 2.8), (8.5, 4.3))),
    (107, "footway", 67.0, ((9, 2.8), (9, 4.3))),
    (108, "footway", 67.0, ((9.5, 2.8), (9.5, 4.3))),
    (109, "footway", 124.0, ((10, 2.8), (11.5, 5.2))),
    (110, "crosswalk", 178.0, ((12, 2), (12, 6))),
    (111, "sidewalk", 497.0, ((0, 0), (12, 0))),
)
LINES = {segment: [_at(*corner) for corner in corners] for segment, _kind, _length, corners in NETWORK}
#: The id the layer's next line takes.
NEXT_ID = max(LINES) + 1
#: Line 101's middle corner, and the corner where lines 102, 103 and 104 meet.
MIDDLE_101 = _at(6, 2)
MEETING = _at(6, 6)
#: Where a click splits line 101: halfway between its west end and its middle corner.
SPLIT_AT = _at(3, 2)
#: Two opposite corners of the box dragged over the footways 105 to 109; line
#: 109's north end is outside it.
BOX_FROM, BOX_TO = _at(7.6, 4.7), _at(10.4, 2.5)
IN_THE_BOX = [105, 106, 107, 108, 109]
#: Where the map's color of each line is read: the middle of its first
#: stretch. Line 109's is outside the box, past its fill and its outline.
MIDDLES = {segment: _at((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for segment, _kind, _length, (a, b, *_more) in NETWORK}
#: How far each channel of a pixel may be from the map's highlight to be it,
#: as for the corners of test_map_edits_e2e: the lines themselves are gray.
HIGHLIGHT_NEAR = 16
#: How near two points are to be one, in degrees: a pixel of this map is
#: about 0.00002 of them, so an end left where it was clicked, 5 px off a
#: corner, is far from it.
NEAR = 1e-7

LOAD_CODE = (
    "import geopandas as gpd\n"
    "from shapely.geometry import LineString\n"
    "# Each line: its segment_id, f_type, length_m and corners.\n"
    "lines = [\n"
    + "".join(f"    {(segment, kind, length, LINES[segment])!r},\n" for segment, kind, length, _corners in NETWORK)
    + "]\n"
    "return gpd.GeoDataFrame(\n"
    '    {"segment_id": [line[0] for line in lines], "f_type": [line[1] for line in lines],\n'
    '     "length_m": [line[2] for line in lines]},\n'
    "    geometry=[LineString(line[3]) for line in lines],\n"
    "    crs=4326,\n"
    ")\n"
)
#: The same lines in metres, in NAD83 / UTM zone 16N, a system the page asks
#: the server about before the node's tools work on the layer.
UTM_LOAD_CODE = LOAD_CODE.rstrip() + ".to_crs(26916)\n"
#: How many steps of the grid the lines span, east and north of its origin.
SPAN = tuple(max(corner[axis] for *_line, corners in NETWORK for corner in corners) for axis in (0, 1))
#: How wide the map draws a line, in metres on the ground: a point drawn this
#: near a place is on it, as the map shows it.
LINE_WIDTH = 9.0
#: The map's document: the lines, picked by segment_id.
MAP_SPEC = json.dumps(
    {"map": {"layerRefs": [{"dataRef": "input_0", "isPick": True, "selectFields": [KEY]}]}}, indent=2,
)

#: The names of the lines and of the raster in the dict that holds both.
ROADS, DEM = "roads", "dem"
#: The raster's cells, across and down: 20 m each, from about 25 m past the lines on every side.
CELLS = (28, 27)
#: The same lines and that raster, each cell its own value, by those names.
DICT_LOAD_CODE = LOAD_CODE.replace("return gpd", "roads = gpd") + (
    "import numpy as np\n"
    "import rasterio\n"
    "from rasterio.transform import from_origin\n"
    f"across, down = {CELLS}\n"
    'path = curio_output_file("dem.tif")\n'
    'with rasterio.open(path, "w", driver="GTiff", width=across, height=down, count=1, dtype="float32",\n'
    '                   crs="EPSG:32616", transform=from_origin(446040, 4636950, 20, 20)) as dem:\n'
    '    dem.write(np.arange(across * down, dtype="float32").reshape(1, down, across))\n'
    f'return {{"{ROADS}": roads, "{DEM}": rasterio.open(path)}}\n'
)
#: The document of the map of both: the raster, and the lines over it.
DICT_MAP_SPEC = json.dumps(
    {"map": {"layerRefs": [
        {"dataRef": DEM, "getFnv": "band_1"}, {"dataRef": ROADS, "isPick": True, "selectFields": [KEY]},
    ]}},
    indent=2,
)
#: What the Python node below reads of both: the raster's size as rasterio gives it, and the lines' ids.
READ_CODE = (
    f'dem, roads = input_0["{DEM}"], input_0["{ROADS}"]\n'
    f'return f"{{type(dem).__name__}} {{dem.width}}x{{dem.height}}, lines {{roads.{KEY}.tolist()}}"\n'
)


def _spec(load_code: str = LOAD_CODE, map_spec: str = MAP_SPEC, read_code: str = "") -> dict:
    """The loader, running *load_code*, feeding the Map Editor node, which
    feeds the map, the two linked, and with *read_code* a Python node too."""
    def node(node_id, node_type, x, content, title):
        return {
            "id": node_id, "type": node_type, "x": x, "y": 0, "content": content, "title": title,
            "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
        }

    def edge(source, target):
        return {"id": f"e-{source}-{target}", "source": source, "target": target, "sourceHandle": "out", "targetHandle": "in"}

    return {
        "dataflow": {
            "name": NAME,
            "task": "",
            "timestamp": 1789193389280,
            "provenance_id": NAME,
            "nodes": [
                node(LOAD, "curio.builtin/data-loading", 0, load_code, "Sidewalks"),
                node(EDIT, EDIT_TYPE, 700, NO_EDITS, "Map Editor"),
                node(MAP, MAP_TYPE, 1400, map_spec, MAP_TITLE),
                *([node(READ, "curio.builtin/python-computation", 2100, read_code, "Read both")] if read_code else []),
            ],
            "edges": [
                edge(LOAD, EDIT), edge(EDIT, MAP),
                {"id": f"i-{EDIT}-{MAP}", "source": EDIT, "target": MAP,
                 "sourceHandle": "in/out", "targetHandle": "in/out", "type": "Interaction"},
                *([edge(EDIT, READ)] if read_code else []),
            ],
        }
    }


def _enter_network(
    page, app_frontend, current_server, username: str, load_code: str = LOAD_CODE, *,
    spec: dict | None = None, layer: str = LAYER,
) -> None:
    """Sign in, open the network, which *load_code* loads, or *spec*, as one's
    own dataflow and run it: the Map Editor node lists the lines, as *layer*,
    by their segment_id, and edits on the map it is linked to."""
    _enter(page, app_frontend, current_server, spec or _spec(load_code), username, name=NAME)
    run_all_and_wait(page, timeout_ms=RUN_MS)
    for node_id, node_type in ((LOAD, ""), (EDIT, EDIT_TYPE), (MAP, MAP_TYPE)):
        _done(page, node_id, node_type)
    wait_for_run_guard_released(page, timeout_ms=RUN_MS)
    frame_nodes(page, [EDIT, MAP])
    _open_tab(page, EDIT, "output")
    _assert_linked(page, EDIT, MAP, MAP_TITLE)
    card = node_locator(page, EDIT).get_by_test_id(f"interaction-layer-{layer}")
    expect(card).to_contain_text(f"{len(NETWORK)} lines")
    expect(card).to_contain_text("properties: f_type, length_m")
    expect(card).not_to_contain_text("no id column")
    _assert_framed(page, MAP)


# Where the map *id* shows the point *xy* of the layer a Map Editor node works
# on, moved *by* the map's own pixels, in page coordinates: the map's own
# pixels (window.__curio_mapEditScreen, MapEditPointer), which the box of the
# element the map is drawn in scales to the page.
_SCREEN_AT_JS = """({ id, xy, by }) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const edited = node && node.querySelector('[data-edit-mode]');
    const at = window.__curio_mapEditScreen ? window.__curio_mapEditScreen(id, xy) : null;
    if (!edited || !at || !edited.getAttribute('data-map-width')) return null;
    const box = edited.getBoundingClientRect();
    return {
        x: box.left + (at[0] + by[0]) * box.width / Number(edited.getAttribute('data-map-width')),
        y: box.top + (at[1] + by[1]) * box.height / Number(edited.getAttribute('data-map-height')),
    };
}"""


def _shown_at(page, xy, what: str, by: tuple[float, float] = (0, 0)) -> tuple[float, float]:
    """Where the map shows the point *xy*, moved *by* the map's own pixels, in
    the page: in view, and on the map with nothing over it."""
    point = page.evaluate(_SCREEN_AT_JS, {"id": MAP, "xy": list(xy), "by": list(by)})
    assert point, f"the map places no {what}: no Map Editor action is open on it"
    x, y = assert_in_view(page, point["x"], point["y"], what)
    assert page.evaluate(_SHOWN_JS, [_map(MAP), x, y]), f"something lies over {what} on the map"
    return x, y


def _drawn_at(page, gx: float, gy: float, what: str) -> tuple[float, float]:
    """Where the map draws the point *gx* steps east and *gy* steps north of
    the grid's origin, in the page: in view, and on the map with nothing over
    it. It is read off the map's own pixels, whose drawing spans the grid,
    and not asked of the node's tools, which have to work there."""
    drawn = _drawn(_map_pixels(page, MAP))
    rows, columns = (drawn.any(axis=axis).nonzero()[0] for axis in (1, 0))
    assert len(rows) and len(columns), "the map draws none of the lines"
    (left, right), (top, bottom) = ((float(shown[0]), float(shown[-1] + 1)) for shown in (columns, rows))
    height, width = drawn.shape
    box = page.locator(_map(MAP)).bounding_box()
    assert box, "the map has no layout box"
    x, y = assert_in_view(
        page,
        box["x"] + (left + gx / SPAN[0] * (right - left)) / width * box["width"],
        box["y"] + (bottom - gy / SPAN[1] * (bottom - top)) / height * box["height"],
        what,
    )
    assert page.evaluate(_SHOWN_JS, [_map(MAP), x, y]), f"something lies over {what} on the map"
    return x, y


def _shows_change(page, before, what: str) -> None:
    """Wait until the map shows something new against *before*, then holds still."""
    _, shown = wait_for_node_capture(
        page, MAP, lambda capture: changed_pixels(before, capture) > INTERACTION_MIN_CHANGED_PIXELS,
        timeout_ms=INTERACTION_SHOWN_TIMEOUT_MS,
    )
    assert shown, f"the map did not show {what}"
    wait_for_node_still(page, MAP)


# Where the map *id* shows each of *points* of the layer a Map Editor node
# works on, as fractions of the map's width and height.
_PLACES_JS = """({ id, points }) => {
    const node = document.querySelector(`.react-flow__node[data-id="${id}"]`);
    const edited = node && node.querySelector('[data-edit-mode]');
    const width = edited && Number(edited.getAttribute('data-map-width'));
    const height = edited && Number(edited.getAttribute('data-map-height'));
    if (!width || !height || !window.__curio_mapEditScreen) return null;
    return points.map((xy) => {
        const at = window.__curio_mapEditScreen(id, xy);
        return at && [at[0] / width, at[1] / height];
    });
}"""


def _lines_drawn_lit(page) -> list[int]:
    """The lines the map draws in its highlight now, by segment_id: those with
    a pixel of it at their middle, or beside it, in the map's own canvas. A
    line under the box's fill alone takes a part of the highlight, not it."""
    places = page.evaluate(_PLACES_JS, {"id": MAP, "points": [list(middle) for middle in MIDDLES.values()]})
    assert places and all(places), f"the map places no line: no Map Editor action is open on it ({places})"
    image = _map_pixels(page, MAP)

    def is_lit(place) -> bool:
        x, y = int(place[0] * image.width), int(place[1] * image.height)
        around = [image.getpixel((x + dx, y + dy)) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
        return any(max(abs(got - lit) for got, lit in zip(pixel, MAP_HIGHLIGHT)) <= HIGHLIGHT_NEAR for pixel in around)

    return sorted(segment for segment, place in zip(MIDDLES, places) if is_lit(place))


def _pick_by(edit, name: str):
    """A way of picking the lines to remove, by its *name* in the node."""
    return edit.get_by_role("radio", name=name, exact=True)


def _back_to_picking_by_a_click(page, edit) -> None:
    """Click, in the node, goes back to picking a line by a click on the map."""
    _pick_by(edit, "Click").click()
    expect(_edited_map(page, MAP)).to_have_attribute("data-edit-mode", "select")
    expect(_pick_by(edit, "Click")).to_have_attribute("aria-checked", "true")
    assert_nothing_over_autark_map(page, MAP)


def _same_point(got, expected, what: str) -> None:
    assert len(got) == 2 and all(math.isclose(a, b, rel_tol=0, abs_tol=NEAR) for a, b in zip(got, expected)), (
        f"{what} is at {got}, not at {list(expected)}"
    )


def _handed_lines(page, node_id: str = EDIT) -> dict:
    """The lines *node_id*'s last run handed on, the Map Editor node's when it
    is left out, by segment_id."""
    stored = load_artifact_as_dict(page.evaluate(_OUTPUT_ARTIFACT_JS, node_id))
    data = stored.get("data") if stored.get("dataType") == "geodataframe" else _handed_layers(stored).get(LAYER)
    if isinstance(data, str):
        data = json.loads(data)
    assert isinstance(data, dict) and isinstance(data.get("features"), list), f"not a layer of lines: {str(stored)[:300]}"
    return {feature["properties"][KEY]: feature for feature in data["features"]}


def test_split_cuts_the_picked_line_where_it_is_clicked_and_both_parts_keep_its_values(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Edit on the network: line 101 picked with a click, then Split. With the
    pointer a few pixels off the line, the map shows the line, its ends and
    the point a click splits it at. The click writes line 101 redrawn up to
    that point and the rest, its middle corner and east end with it, as line
    112 with line 101's values, both labelled "Split 101", and the head of
    the list counts them. Commit edits hands on both parts, meeting at that
    point."""
    _enter_network(page, app_frontend, current_server, "map_network_split_e2e")
    edit = node_locator(page, EDIT)
    edited = _edited_map(page, MAP)
    _open(page, EDIT, "edit")
    expect(edited).to_have_attribute("data-edit-mode", "select")
    frame_nodes(page, [EDIT, MAP])
    dismiss_toasts(page)
    wait_for_node_still(page, MAP)
    page.mouse.click(*_shown_at(page, SPLIT_AT, "line 101"))
    edit.get_by_test_id("interaction-selection").wait_for(state="visible", timeout=10000)
    _wait_for_selection(page, MAP, EDIT, {101}, "a click on line 101", key=KEY)
    _wait_for_lit(page, MAP, [101], "line 101 picked", key=KEY)

    split = edit.get_by_test_id("interaction-split")
    expect(split).to_have_attribute("data-tooltip", "Split the line where you click")
    split.click()
    expect(split).to_have_attribute("aria-checked", "true")
    expect(edited).to_have_attribute("data-edit-mode", "split")
    expect(edit.get_by_text(
        "Click the line on the map where it should split. Both parts keep its values; "
        "the part after the click gets the next segment_id.",
        exact=True,
    )).to_be_visible()

    with canvas_painted_at_shown_zoom(page):
        frame_nodes(page, [EDIT, MAP])
        dismiss_toasts(page)
        before = wait_for_node_still(page, MAP)
        aim = _shown_at(page, SPLIT_AT, "a point 3 px off line 101", by=(0, 3))
        page.mouse.move(*aim)
        _shows_change(page, before, "where a click splits line 101")
        assert_nothing_over_autark_map(page, MAP)
        _frame(page, "split", "click", "before", MAP, EDIT, stem=STEM)
        keep_drawing(page, _map(MAP))
        page.mouse.click(*aim)
        code, keywords = _wait_for_count_of_edits(page, EDIT, 2, "the split of line 101")
        _wait_for_redraw(page, MAP, "the split of line 101")
        wait_for_node_still(page, EDIT)
        wait_for_node_still(page, MAP)
        _frame(page, "split", "click", "after", MAP, EDIT, stem=STEM)

    redraw, rest = _edits_of(code)[0]
    assert (keywords.get("key"), keywords.get("layer")) == (KEY, LAYER), keywords
    assert (redraw["op"], redraw.get("ids"), redraw.get("label")) == ("geometry", [101], "Split 101"), redraw
    assert (rest["op"], rest.get("id"), rest.get("label")) == ("add", NEXT_ID, "Split 101"), rest
    assert rest.get("values") == {"f_type": "sidewalk", "length_m": 497.0}, rest
    head, tail = redraw["geometry"]["coordinates"], rest["geometry"]["coordinates"]
    assert len(head) == 2 and len(tail) == 3, (head, tail)
    point = head[1]
    _same_point(head[0], LINES[101][0], "line 101's west end")
    assert tail[0] == point, f"the two parts do not meet: {head} and {tail}"
    for got, corner in zip(tail[1:], LINES[101][1:]):
        _same_point(got, corner, f"a corner of line {NEXT_ID}")
    assert LINES[101][0][0] < point[0] < MIDDLE_101[0], f"line 101 split at {point}, not between its west end and its middle"
    assert math.isclose(point[1], MIDDLE_101[1], rel_tol=0, abs_tol=NEAR), f"the split point {point} is off line 101"
    expect(edit.locator('[data-edit-op="geometry"]')).to_contain_text("Split 101: Redraw segment_id 101")
    expect(edit.locator('[data-edit-op="add"]')).to_contain_text(f"Split 101: Add a line ({NEXT_ID})")
    expect(edit.get_by_test_id("interaction-counts")).to_have_text("0 removed, 0 changed, 1 redrawn, 1 added")

    # Pan: a click picks again. Commit edits hands on both parts.
    pan = edit.get_by_test_id("interaction-pan")
    pan.click()
    expect(pan).to_have_attribute("aria-checked", "true")
    expect(edited).to_have_attribute("data-edit-mode", "select")
    _commit(page, EDIT, [EDIT], [MAP], below=1)
    handed = _handed_lines(page)
    assert sorted(handed) == sorted([*LINES, NEXT_ID]), sorted(handed)
    _assert_same_shape(handed[101]["geometry"], redraw["geometry"], "line 101")
    _assert_same_shape(handed[NEXT_ID]["geometry"], rest["geometry"], f"line {NEXT_ID}")
    properties = handed[NEXT_ID]["properties"]
    assert (properties.get("f_type"), properties.get("length_m")) == ("sidewalk", 497.0), properties


def test_a_line_added_with_snap_ends_to_corners_ends_on_the_corners_near_its_ends(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Add lines on the network, Snap ends to corners on from the start. A
    click 5 px off line 101's middle corner, then the pointer 5 px off the
    corner where three lines meet: the map draws the line so far between the
    two corners, and the node says it has one point, too few for its Finish.
    A click there, then Finish, a crosswalk's properties, and the line added
    ends on the two corners."""
    _enter_network(page, app_frontend, current_server, "map_network_snap_e2e")
    edit = node_locator(page, EDIT)
    _open(page, EDIT, "add")
    snap = edit.get_by_test_id("interaction-snap")
    expect(snap).to_be_checked()
    expect(edit.locator('[data-tooltip="An end within 10 px of a corner joins it"]')).to_contain_text("Snap ends to corners")
    expect(_edited_map(page, MAP)).to_have_attribute("data-edit-mode", "draw")
    for words in (
        "Click on the map to add points along the line, then double-click or press Enter to finish.",
        "Its properties are asked for next. Drag to move the map, or press Esc to give up.",
    ):
        expect(edit.get_by_text(words, exact=True)).to_be_visible()

    drawn = edit.get_by_test_id("interaction-drawn")
    finish = edit.get_by_test_id("interaction-finish")
    expect(drawn).to_have_count(0)
    form = edit.get_by_test_id("interaction-property-form")
    with canvas_painted_at_shown_zoom(page):
        frame_nodes(page, [EDIT, MAP])
        dismiss_toasts(page)
        wait_for_node_still(page, MAP)
        first = _shown_at(page, MIDDLE_101, "a point 5 px off line 101's middle corner", by=(4, -3))
        last = _shown_at(page, MEETING, "a point 5 px off the corner where three lines meet", by=(4, 3))
        page.mouse.click(*first)
        expect(drawn).to_have_text("New line · 1 point")
        expect(finish).to_be_disabled()
        before = wait_for_node_still(page, MAP)
        page.mouse.move(*last)
        _shows_change(page, before, "the line being drawn")
        assert_nothing_over_autark_map(page, MAP)
        _frame(page, "snap", "draw", "before", MAP, EDIT, stem=STEM)
        page.mouse.click(*last)
        expect(drawn).to_have_text("New line · 2 points")
        finish.click()
        # Back over the map, off the form that opens where Finish was.
        page.mouse.move(*last)
        form.wait_for(state="visible", timeout=10000)
        expect(drawn).to_have_count(0)
        wait_for_node_still(page, EDIT)
        wait_for_node_still(page, MAP)
        _frame(page, "snap", "draw", "after", MAP, EDIT, stem=STEM)

    expect(form).to_contain_text("New line: its properties")
    form.get_by_test_id("interaction-field-f_type").locator('input[type="radio"][value="crosswalk"]').check()
    form.get_by_test_id("interaction-field-length_m").fill("178")
    submit = form.get_by_test_id("interaction-form-submit")
    expect(submit).to_have_text("Add line")
    expect(submit).to_be_enabled()
    keep_drawing(page, _map(MAP))
    submit.click()
    code, keywords = _wait_for_count_of_edits(page, EDIT, 1, "the crosswalk's add")
    (added,) = _edits_of(code)[0]
    assert (added["op"], added.get("id")) == ("add", NEXT_ID), added
    assert added.get("values") == {"f_type": "crosswalk", "length_m": 178}, added
    assert (keywords.get("key"), keywords.get("layer")) == (KEY, LAYER), keywords
    ends = added["geometry"]["coordinates"]
    assert added["geometry"]["type"] == "LineString" and len(ends) == 2, added["geometry"]
    _same_point(ends[0], MIDDLE_101, "the line's first end, clicked 5 px off line 101's middle corner,")
    _same_point(ends[1], MEETING, "the line's last end, clicked 5 px off the corner where three lines meet,")
    expect(edit.locator('[data-edit-op="add"]')).to_contain_text(f"Add a line ({NEXT_ID})")
    expect(edit.get_by_test_id("interaction-counts")).to_have_text("0 removed, 0 changed, 1 added")
    _wait_for_redraw(page, MAP, "the crosswalk's add")


def test_remove_at_a_point_picks_every_line_that_meets_at_the_corner_clicked(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Remove on the network, picked At a point. With the pointer 5 px off the
    corner where lines 102, 103 and 104 meet, the map shows that corner and
    the three lines alone; a click there picks all three, which the map lights,
    and Remove 3 lines removes them in one edit. Click, in the node, picks by
    a click again."""
    _enter_network(page, app_frontend, current_server, "map_network_point_e2e")
    edit = node_locator(page, EDIT)
    _open(page, EDIT, "remove")
    at_a_point = edit.get_by_test_id("interaction-remove-at-a-point")
    expect(at_a_point).to_have_attribute("data-tooltip", "Pick every line that meets at a corner")
    at_a_point.click()
    expect(at_a_point).to_have_attribute("aria-checked", "true")
    expect(_edited_map(page, MAP)).to_have_attribute("data-edit-mode", "corner")
    expect(edit.get_by_text(
        "Click a corner on the map to pick every line that meets there. Shift-click adds another.", exact=True,
    )).to_be_visible()
    expect(_pick_by(edit, "Click")).to_be_visible()
    expect(_pick_by(edit, "Click")).to_have_attribute("aria-checked", "false")

    meeting = [102, 103, 104]
    with canvas_painted_at_shown_zoom(page):
        frame_nodes(page, [EDIT, MAP])
        dismiss_toasts(page)
        before = wait_for_node_still(page, MAP)
        aim = _shown_at(page, MEETING, "a point 5 px off the corner where three lines meet", by=(4, -3))
        page.mouse.move(*aim)
        _shows_change(page, before, "the corner under the pointer and the lines that meet there")
        lit = _lines_drawn_lit(page)
        assert lit == meeting, f"with the pointer at the corner where lines {meeting} meet, the map lights lines {lit}"
        assert_nothing_over_autark_map(page, MAP)
        _frame(page, "at-a-point", "click", "before", MAP, EDIT, stem=STEM)
        page.mouse.click(*aim)
        expect(edit).to_contain_text("3 lines picked.")
        _wait_for_selection(page, MAP, EDIT, set(meeting), "a click at the corner where three lines meet", key=KEY)
        _wait_for_lit(page, MAP, meeting, "the three lines picked at a point", key=KEY)
        wait_for_node_still(page, EDIT)
        wait_for_node_still(page, MAP)
        _frame(page, "at-a-point", "click", "after", MAP, EDIT, stem=STEM)

    remove = edit.get_by_test_id("interaction-remove-picked")
    expect(remove).to_have_text("Remove 3 lines")
    keep_drawing(page, _map(MAP))
    remove.click()
    _wait_for_edits(page, EDIT, [{"op": "remove", "ids": meeting}], "Remove 3 lines")
    expect(edit.locator('[data-edit-op="remove"]')).to_contain_text("Remove segment_id 102, 103, 104")
    expect(edit.get_by_test_id("interaction-counts")).to_have_text("3 removed, 0 changed")
    _wait_for_redraw(page, MAP, "Remove 3 lines")
    _back_to_picking_by_a_click(page, edit)


def test_remove_in_a_box_picks_every_line_with_a_corner_in_a_box_dragged_with_shift_held(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """Remove on the network, picked In a box. A drag with Shift held over the
    five footways draws the box on the map while it lasts, and the map lights
    every line with a corner in it, and no other: line 109 whole, though its
    north end is outside the box. Letting go picks those lines, which the map
    lights, and Remove 5 lines removes them in one edit. Click, in the node,
    picks by a click again."""
    _enter_network(page, app_frontend, current_server, "map_network_box_e2e")
    edit = node_locator(page, EDIT)
    _open(page, EDIT, "remove")
    in_a_box = edit.get_by_test_id("interaction-remove-in-a-box")
    expect(in_a_box).to_have_attribute("data-tooltip", "Pick the lines in a box you drag with Shift held")
    in_a_box.click()
    expect(in_a_box).to_have_attribute("aria-checked", "true")
    expect(_edited_map(page, MAP)).to_have_attribute("data-edit-mode", "box")
    expect(edit.get_by_text(
        "Hold Shift and drag a box on the map. Every line with a corner in it is picked.", exact=True,
    )).to_be_visible()
    expect(_pick_by(edit, "Click")).to_be_visible()
    expect(_pick_by(edit, "Click")).to_have_attribute("aria-checked", "false")

    with canvas_painted_at_shown_zoom(page):
        frame_nodes(page, [EDIT, MAP])
        dismiss_toasts(page)
        before = wait_for_node_still(page, MAP)
        lit = _lines_drawn_lit(page)
        assert lit == [], f"before a box is dragged, the map lights lines {lit}"
        start = _shown_at(page, BOX_FROM, "the box's north west corner")
        end = _shown_at(page, BOX_TO, "the box's south east corner")
        page.mouse.move(*start)
        page.keyboard.down("Shift")
        page.mouse.down()
        page.mouse.move(*end, steps=8)
        _shows_change(page, before, "the box being dragged")
        lit = _lines_drawn_lit(page)
        assert lit == IN_THE_BOX, f"while the box is dragged over lines {IN_THE_BOX}, the map lights lines {lit}"
        assert_nothing_over_autark_map(page, MAP)
        _frame(page, "in-a-box", "drag", "before", MAP, EDIT, stem=STEM)
        page.mouse.up()
        page.keyboard.up("Shift")
        expect(edit).to_contain_text(f"{len(IN_THE_BOX)} lines in the box.")
        _wait_for_selection(page, MAP, EDIT, set(IN_THE_BOX), "a box dragged over the footways", key=KEY)
        _wait_for_lit(page, MAP, IN_THE_BOX, "the footways picked in a box", key=KEY)
        wait_for_node_still(page, EDIT)
        wait_for_node_still(page, MAP)
        _frame(page, "in-a-box", "drag", "after", MAP, EDIT, stem=STEM)

    remove = edit.get_by_test_id("interaction-remove-picked")
    expect(remove).to_have_text(f"Remove {len(IN_THE_BOX)} lines")
    keep_drawing(page, _map(MAP))
    remove.click()
    _wait_for_edits(page, EDIT, [{"op": "remove", "ids": IN_THE_BOX}], f"Remove {len(IN_THE_BOX)} lines")
    expect(edit.locator('[data-edit-op="remove"]')).to_contain_text("Remove segment_id 105, 106, 107, 108, 109")
    expect(edit.get_by_test_id("interaction-counts")).to_have_text(f"{len(IN_THE_BOX)} removed, 0 changed")
    _wait_for_redraw(page, MAP, f"Remove {len(IN_THE_BOX)} lines")
    _back_to_picking_by_a_click(page, edit)


def test_on_a_network_in_utm_a_line_is_added_and_lines_are_picked_where_the_map_draws_them(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The same network in metres, in NAD83 / UTM zone 16N. Each click goes
    where the map draws a place, as a person's does. A line added from line
    101's middle corner to a place between the lines starts on that corner, at
    the numbers line 101 holds there, and ends at the place clicked. Remove's
    At a point picks the three lines that meet at the corner clicked. Commit
    edits hands the added line on and drops the three, and every other line
    keeps the numbers it came with."""
    _enter_network(page, app_frontend, current_server, "map_network_utm_e2e", UTM_LOAD_CODE)
    held = {segment: line["geometry"]["coordinates"] for segment, line in _handed_lines(page, LOAD).items()}
    corner = held[101][1]
    # The place is halfway between line 101's west end and the corner where
    # lines 102, 103 and 104 meet: on the grid, and to 2 mm in UTM.
    place = [(a + b) / 2 for a, b in zip(held[101][0], held[102][1])]
    edit = node_locator(page, EDIT)
    edited = _edited_map(page, MAP)

    _open(page, EDIT, "add")
    # The tools wait until the server has said how UTM goes onto the map.
    expect(edited).to_have_attribute("data-edit-mode", "draw", timeout=30000)
    frame_nodes(page, [EDIT, MAP])
    dismiss_toasts(page)
    wait_for_node_still(page, MAP)
    first = _drawn_at(page, 6, 2, "line 101's middle corner")
    last = _drawn_at(page, 3, 4, "a place between the lines")
    page.mouse.click(*first)
    page.mouse.click(*last)
    page.keyboard.press("Enter")
    form = edit.get_by_test_id("interaction-property-form")
    form.wait_for(state="visible", timeout=10000)
    form.get_by_test_id("interaction-field-f_type").locator('input[type="radio"][value="footway"]').check()
    form.get_by_test_id("interaction-field-length_m").fill("153")
    keep_drawing(page, _map(MAP))
    form.get_by_test_id("interaction-form-submit").click()
    code, _keywords = _wait_for_count_of_edits(page, EDIT, 1, "the footway's add")
    (added,) = _edits_of(code)[0]
    assert (added["op"], added.get("id"), added["geometry"]["type"]) == ("add", NEXT_ID, "LineString"), added
    start, end = added["geometry"]["coordinates"]
    assert start == corner, f"the line clicked on line 101's middle corner starts at {start}, not on it, at {corner}"
    assert math.dist(end, place) < LINE_WIDTH, f"the line clicked at {place} ends at {end}"
    expect(edit.locator('[data-edit-op="add"]')).to_contain_text(f"Add a line ({NEXT_ID})")
    _wait_for_redraw(page, MAP, "the footway's add")

    meeting = [102, 103, 104]
    _back_to_layers(page, EDIT)
    _open(page, EDIT, "remove")
    edit.get_by_test_id("interaction-remove-at-a-point").click()
    expect(edited).to_have_attribute("data-edit-mode", "corner")
    frame_nodes(page, [EDIT, MAP])
    dismiss_toasts(page)
    wait_for_node_still(page, MAP)
    page.mouse.click(*_drawn_at(page, 6, 6, "the corner where three lines meet"))
    expect(edit).to_contain_text("3 lines picked.")
    _wait_for_selection(page, MAP, EDIT, set(meeting), "a click at the corner where three lines meet", key=KEY)
    keep_drawing(page, _map(MAP))
    edit.get_by_test_id("interaction-remove-picked").click()
    _wait_for_edits(page, EDIT, [added, {"op": "remove", "ids": meeting}], "Remove 3 lines")
    expect(edit.locator('[data-edit-op="remove"]')).to_contain_text("Remove segment_id 102, 103, 104")
    expect(edit.get_by_test_id("interaction-counts")).to_have_text("3 removed, 0 changed, 1 added")
    _wait_for_redraw(page, MAP, "Remove 3 lines")
    _back_to_picking_by_a_click(page, edit)

    _commit(page, EDIT, [EDIT], [MAP], below=1)
    handed = {segment: line["geometry"]["coordinates"] for segment, line in _handed_lines(page).items()}
    kept = {segment: corners for segment, corners in held.items() if segment not in meeting}
    assert handed == {**kept, NEXT_ID: [start, end]}, f"Commit edits handed on the lines {handed}"


def _shows_both(page, lines: int, when: str) -> None:
    """The map draws *lines* lines, and under them the raster with every cell's value."""
    layers = (page.evaluate(_MAP_DRAWING_JS, MAP) or {}).get("layers", [])
    raster = next((layer["raster"] for layer in layers if layer["id"] == DEM), None)
    assert raster, f"{when}, the map draws no raster {DEM}, only {[layer['id'] for layer in layers]}"
    assert (raster["width"], raster["height"]) == CELLS, f"{when}, the map draws the raster as {raster}"
    assert sorted(raster["values"] or []) == list(range(CELLS[0] * CELLS[1])), f"{when}, the map draws the raster as {raster}"
    drawn = (page.evaluate(_MAP_STATE_JS, MAP) or {}).get(ROADS, {}).get("drawn")
    assert drawn == lines, f"{when}, the map draws {drawn} lines, not {lines}"


def _reads(page) -> str:
    """What the Python node below the Map Editor node read in its last run."""
    return load_artifact_as_dict(page.evaluate(_OUTPUT_ARTIFACT_JS, READ))["data"]


def test_a_line_removed_from_a_dict_that_holds_a_raster_leaves_the_raster_on_the_map_and_below(
    app_frontend: "FrontendPage", current_server: str, page,
):
    """The network and a raster in one dict, both on the map. Line 102,
    clicked and removed, goes from the map at once, and the raster stays.
    Commit edits hands the dict on: the Python node below reads the raster
    with rasterio and the lines without line 102, each by its name."""
    spec = _spec(DICT_LOAD_CODE, DICT_MAP_SPEC, READ_CODE)
    _enter_network(page, app_frontend, current_server, "map_network_raster_e2e", spec=spec, layer=ROADS)
    _done(page, READ)
    size = f"DatasetReader {CELLS[0]}x{CELLS[1]}"
    assert _reads(page) == f"{size}, lines {list(LINES)}"
    _shows_both(page, len(LINES), "before any edit")

    edit = node_locator(page, EDIT)
    _open(page, EDIT, "remove", ROADS)
    # The map opens in the raster's own zone of UTM, and the tools wait until the server has said how that goes onto it.
    assert page.evaluate("(id) => window.__curio_mapViews(id)[0].crs", MAP) == "EPSG:32616"
    expect(_edited_map(page, MAP)).to_have_attribute("data-edit-mode", "select", timeout=30000)
    frame_nodes(page, [EDIT, MAP])
    dismiss_toasts(page)
    wait_for_node_still(page, MAP)
    page.mouse.click(*_shown_at(page, MIDDLES[102], "line 102"))
    expect(edit).to_contain_text("1 line picked.")
    remove = edit.get_by_test_id("interaction-remove-picked")
    expect(remove).to_have_text("Remove 1 line")
    keep_drawing(page, _map(MAP))
    remove.click()
    _code, keywords = _wait_for_edits(page, EDIT, [{"op": "remove", "ids": [102]}], "Remove 1 line")
    assert (keywords.get("key"), keywords.get("layer")) == (KEY, ROADS), keywords
    _wait_for_redraw(page, MAP, "Remove 1 line")
    _shows_both(page, len(LINES) - 1, "after Remove 1 line")

    _commit(page, EDIT, [EDIT, READ], [MAP], below=2)
    _shows_both(page, len(LINES) - 1, "after Commit edits")
    assert _reads(page) == f"{size}, lines {[segment for segment in LINES if segment != 102]}"
