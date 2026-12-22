"""Playwright E2E: a GeoTIFF's three bands drawn in true color (``rgbBands``),
and an image of class colors drawn as its classes, by Autark nodes.

An Autark data node loads two GeoTIFFs of the repository, each of the form a
source of orthophotos hands on: three bands of bytes read as red, green and
blue, LZW, no nodata value and no alpha band, in UTM zone 16N, 52 by 36 pixels
of 10 m (``scripts/generate_true_color_fixture.py``). Each is loaded under
``maxRasterCells`` 800, so autk-db resamples it to 33 by 23 cells, about 1.58
pixels a cell across and 1.57 down:

- ``photo``, four colors, one to each quarter, resampled ``bilinear``: the
  one column and the one row of cells that straddle the middle of the image
  blend the colors on both sides, and every other cell keeps its quarter's
  color as it is;
- ``classes``, the class colors of water, park and road, resampled
  ``nearest``: every cell keeps one of them.

It hands both on to two map nodes, each read back from autk-map's own objects
(``window.__curio_mapDrawing``) and from its canvas:

- a map draws ``photo`` in true color (``rgbBands``): autk-map draws its
  cells as an image of three bands, each cell in its own red, green and blue,
  opaque, with no color scale, and its canvas shows each quarter's color in
  that quarter;
- a map decodes ``classes`` into the classes its ``colorMapDomain`` names by
  their ``colorMapCategoryColors``: every cell is drawn in its class's color,
  the corners in the classes of the image's corners, and the legend lists the
  classes.

Each map is then compared with its baseline, a close-up of its node.

The maps need WebGPU, so this test runs on CI's GPU job.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_frontend/test_autark_true_color_e2e.py -v
"""
from __future__ import annotations

import base64
import json
import time
from typing import TYPE_CHECKING

import pytest

from .utils import (
    assert_autark_map_drawn,
    play_node,
    require_owner_view,
    save_node_closeup,
    stub_login_and_enter_workflow,
    wait_for_node_done,
)
from .utils.node_drawings import _AUTK_MAP_PIXELS_IN_FRAME_JS, _raster_cell_colours

if TYPE_CHECKING:
    from .utils import FrontendPage

pytestmark = pytest.mark.accounts

AUTARK_TYPE = "curio.builtin/autk-grammar"
CLOSEUP_STEM = "autark-true-color"
FIXTURES = "utk_curio/backend/tests/test_frontend/data"
#: The cells autk-db keeps of each GeoTIFF, across and down.
CELLS = (33, 23)
#: The column and the row of cells, west and north first, that straddle the
#: middle of the image: pixels 25 and 26 across, 17 and 18 down.
STRADDLING_COLUMN, STRADDLING_ROW = 16, 11
#: Each quarter's color in photo, by its row and its column of quarters.
QUARTERS = {
    ("north", "west"): (200, 40, 40), ("north", "east"): (40, 160, 70),
    ("south", "west"): (40, 70, 200), ("south", "east"): (230, 160, 30),
}
#: The classes, in colorMapDomain's order, with their colors, and the class of each corner of classes.
CLASSES = {"water": "#1f78b4", "park": "#33a02c", "road": "#e31a1c"}
CORNERS = {("north", "west"): "water", ("north", "east"): "park", ("south", "west"): "road", ("south", "east"): "park"}
#: A color the canvas shows matches a cell's when each channel is this close.
CLOSE = 16
RGB = ["band_1", "band_2", "band_3"]

LOAD = {"data": [
    {"type": "geotiff", "outputTableName": "photo", "geotiffFileUrl": f"{FIXTURES}/autark_true_color_utm16n.tif",
     "coordinateFormat": "EPSG:32616", "maxRasterCells": 800, "resampleMethod": "bilinear"},
    {"type": "geotiff", "outputTableName": "classes", "geotiffFileUrl": f"{FIXTURES}/autark_class_colors_utm16n.tif",
     "coordinateFormat": "EPSG:32616", "maxRasterCells": 800, "resampleMethod": "nearest"},
]}
TRUE_COLOR = {"map": {"layerRefs": [{"dataRef": "photo", "title": "Photo", "rgbBands": RGB}]}}
CLASS_COLORS = {"map": {"layerRefs": [{
    "dataRef": "classes", "title": "Classes", "rgbBands": RGB, "legend": True,
    "colorMapDomain": list(CLASSES), "colorMapCategoryColors": list(CLASSES.values()),
}]}}

_DRAWING_JS = "(id) => typeof window.__curio_mapDrawing === 'function' ? window.__curio_mapDrawing(id) : null"


def _node(node_id: str, x: int, y: int, document: dict) -> dict:
    return {
        "id": node_id, "type": AUTARK_TYPE, "x": x, "y": y, "content": json.dumps(document, indent=2),
        "in": "DEFAULT", "out": "DEFAULT", "goal": "", "metadata": {"keywords": []},
    }


def _edge(source: str, target: str) -> dict:
    return {
        "id": f"reactflow__edge-{source}out-{target}in",
        "source": source, "target": target, "sourceHandle": "out", "targetHandle": "in",
    }


def _hex(color: str) -> tuple[int, ...]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _raster(page, node_id: str, title: str, *, timeout: float = 60000) -> tuple[dict, dict]:
    """The raster layer *title* of *node_id*'s map draws, once it holds its
    cells, and the map's drawing; fails naming what the map draws otherwise."""
    deadline = time.monotonic() + timeout / 1000
    while True:
        drawn = page.evaluate(_DRAWING_JS, node_id)
        layer = next((layer for layer in (drawn or {}).get("layers", []) if layer["id"] == title), None)
        if layer and layer.get("raster") and layer["raster"].get("rgba"):
            return layer["raster"], drawn
        assert time.monotonic() < deadline, (
            f"Autark node {node_id}'s map draws no raster {title} with its cells: {json.dumps(drawn)[:2000]}"
        )
        page.wait_for_timeout(500)


def _cells(raster: dict) -> list[list[tuple[int, ...]]]:
    """Each cell's red, green, blue and alpha, north row first: autk-map keeps
    a raster's cells from its south row up, as autk-db stores a north-up
    GeoTIFF's."""
    width, height, rgba = raster["width"], raster["height"], raster["rgba"]
    rows = [
        [tuple(rgba[(row * width + column) * 4:(row * width + column) * 4 + 4]) for column in range(width)]
        for row in range(height)
    ]
    return rows[::-1]


def _sides(index: int, straddling: int, low: str, high: str) -> tuple[str, ...]:
    """The halves a row or column of cells at *index* lies in: both for the one that straddles the middle."""
    if index == straddling:
        return (low, high)
    return (low,) if index < straddling else (high,)


def _canvas_quarters(page, node_id: str, expected: dict, what: str, *, timeout: float = 30000) -> None:
    """Assert *node_id*'s map canvas shows *expected*'s color, by row and
    column of quarters, at the middle of each quarter of its drawing."""
    deadline = time.monotonic() + timeout / 1000
    while True:
        url = page.evaluate(_AUTK_MAP_PIXELS_IN_FRAME_JS, node_id)
        colours, box = _raster_cell_colours(base64.b64decode(url.split(",", 1)[1]), 2, 2) if url else (None, "no canvas")
        shown = {}
        if colours is not None:
            shown = {(ns, we): colours[r][c] for r, ns in enumerate(("north", "south")) for c, we in enumerate(("west", "east"))}
            off = {place: (shown[place], color) for place, color in expected.items()
                   if any(abs(a - b) > CLOSE for a, b in zip(shown[place], color))}
            if not off:
                return
        assert time.monotonic() < deadline, (
            f"{what}: Autark node {node_id}'s canvas shows {shown or box} at the middle of its drawing's quarters, "
            f"not {expected}"
        )
        page.wait_for_timeout(500)


def test_a_geotiff_is_drawn_in_true_color_from_its_three_bands_and_an_image_of_class_colors_as_its_classes(
    app_frontend: "FrontendPage",
    current_server: str,
    page,
):
    loader, photo_map, class_map = "true-color-tiffs", "true-color-map", "class-color-map"
    spec = {"dataflow": {"name": "AutarkTrueColor", "task": "", "nodes": [
        _node(loader, 120, 160, LOAD),
        _node(photo_map, 820, 40, TRUE_COLOR),
        _node(class_map, 820, 620, CLASS_COLORS),
    ], "edges": [_edge(loader, photo_map), _edge(loader, class_map)]}}
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    stub_login_and_enter_workflow(
        page,
        frontend_url=app_frontend.base_url,
        backend_url=current_server,
        name="Autark True Color",
        username="autark_true_color",
        project_name=spec["dataflow"]["name"],
        project_spec=spec,
    )
    require_owner_view(page)

    # True color. Plays the data node first.
    play_node(page, photo_map)
    wait_for_node_done(page, photo_map, node_type=AUTARK_TYPE)
    assert_autark_map_drawn(page, photo_map, timeout=60000, attach_as="a GeoTIFF in true color (rgbBands)")
    photo, drawn = _raster(page, photo_map, "Photo")
    assert photo["mode"] == "rgb" and photo["categorical"] is False, (
        f"the photo is drawn as a {photo['mode']} raster (categorical: {photo['categorical']}), "
        "not as an image of three bands (rgbBands)"
    )
    assert (photo["width"], photo["height"]) == CELLS, (
        f"the photo holds {photo['width']} by {photo['height']} cells, not {CELLS}: maxRasterCells 800 "
        "resamples its 52 by 36 pixels to 33 by 23"
    )
    assert drawn["scale"] is None, f"a true color image has no color scale, and the map's legend reads {drawn['scale']}"
    kept, blended, wrong = 0, 0, []
    for row, line in enumerate(_cells(photo)):
        for column, cell in enumerate(line):
            around = {QUARTERS[(ns, we)]
                      for ns in _sides(row, STRADDLING_ROW, "north", "south")
                      for we in _sides(column, STRADDLING_COLUMN, "west", "east")}
            if cell[3] != 255:
                wrong.append(((row, column), cell, "not opaque"))
            elif len(around) == 1:
                kept += cell[:3] == next(iter(around))
                if cell[:3] != next(iter(around)):
                    wrong.append(((row, column), cell, f"not its quarter's {next(iter(around))}"))
            elif cell[:3] in QUARTERS.values() or not all(
                min(color[c] for color in around) <= cell[c] <= max(color[c] for color in around) for c in range(3)
            ):
                wrong.append(((row, column), cell, f"not a blend of {sorted(around)}"))
            else:
                blended += 1
    width, height = CELLS
    assert not wrong, f"these cells of the photo, north row first, are drawn wrong: {wrong[:12]}"
    assert kept == (width - 1) * (height - 1) and blended == width + height - 1, (
        f"{kept} cells keep their quarter's color and {blended} blend, not {(width - 1) * (height - 1)} and "
        f"{width + height - 1}: bilinear resampling blends the column and the row that straddle the middle"
    )
    _canvas_quarters(page, photo_map, QUARTERS, "the photo's quarters, in true color")

    # Class colors, decoded into the classes.
    play_node(page, class_map)
    wait_for_node_done(page, class_map, node_type=AUTARK_TYPE)
    assert_autark_map_drawn(page, class_map, timeout=60000, attach_as="an image of class colors (rgbBands)")
    classes, drawn = _raster(page, class_map, "Classes")
    assert classes["mode"] == "scalar" and classes["categorical"] is True, (
        f"the classes are drawn as a {classes['mode']} raster (categorical: {classes['categorical']}), "
        "not as the categories colorMapDomain names"
    )
    assert (classes["width"], classes["height"]) == CELLS, (
        f"the classes hold {classes['width']} by {classes['height']} cells, not {CELLS}"
    )
    palette = {_hex(color) + (255,): name for name, color in CLASSES.items()}
    cells = _cells(classes)
    stray = [((row, column), cell) for row, line in enumerate(cells) for column, cell in enumerate(line)
             if cell not in palette]
    assert not stray, f"these cells, north row first, are drawn in no class's color, opaque: {stray[:12]}"
    corners = {("north", "west"): cells[0][0], ("north", "east"): cells[0][-1],
               ("south", "west"): cells[-1][0], ("south", "east"): cells[-1][-1]}
    assert {place: palette[cell] for place, cell in corners.items()} == CORNERS, (
        f"the corners are drawn {corners}, not in the classes {CORNERS}"
    )
    values = classes["values"] or []
    assert len(values) == width * height and set(values) == {0, 1, 2}, (
        f"the cells hold the codes {sorted(set(values))}, not those of water, park and road, each in its place "
        "in colorMapDomain"
    )
    assert drawn["legend"] == "Classes" and sorted(drawn["scale"] or []) == sorted(CLASSES), (
        f"the legend shows {drawn['legend']!r} reading {drawn['scale']}, not the classes {list(CLASSES)}"
    )
    _canvas_quarters(page, class_map, {place: _hex(CLASSES[name]) for place, name in CORNERS.items()},
                     "the classes' quarters, in their classes' colors")
    assert not [e for e in errors if "[autk-grammar] node error" in e], errors
    save_node_closeup(page, CLOSEUP_STEM, photo_map, test_name="photo", sweep_toasts=True, still=True)
    save_node_closeup(page, CLOSEUP_STEM, class_map, test_name="classes", sweep_toasts=True, still=True)
