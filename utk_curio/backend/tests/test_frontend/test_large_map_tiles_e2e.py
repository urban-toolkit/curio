"""A raster with more cells than a map loads as a layer, drawn as map tiles
under isolation: asked for over HTTP, as a map asks for them, with no map
drawn (``backend/app/projects/map_tiles.py``, ``sandbox/app/map_tiles.py``).

A Python node writes an image of 15,000 by 4,100 cells of 0.3 m, as large as
one request of a county's aerial photo gives. A map refuses it as a layer. As
map tiles, its levels, the smaller copies the tiles of a low zoom are read
from, are made first, in the background: its link is answered as being
prepared, a 202, until they are there.

test-isolated's stack has no accounts, and each node and each read of a raster
runs in a process of its own there. Who may draw a raster is
``test_map_tile_links_e2e.py``'s, on a stack with accounts.
"""

from __future__ import annotations

import math
import time
from urllib.parse import urlencode

import pytest

from .test_map_tile_links_e2e import (
    BRICK,
    LEAF,
    WATER,
    _ask,
    _asked_for,
    _canvas,
    _dataflow,
    _draws,
    _play,
    _refused,
)
from .utils import api_json

pytestmark = pytest.mark.no_accounts

WIDTH, HEIGHT = 15_000, 4_100
#: The raster's areas, three across and two down, each of one color: no two
#: are alike, so a tile from another place, or turned over, shows.
SAND, PLUM, SLATE = (230, 200, 60), (120, 60, 150), (90, 90, 90)
AREAS = ((BRICK, LEAF, WATER), (SAND, PLUM, SLATE))
#: A square of a few cells of its own color, a quarter of the way across and
#: down, in the first area: where it is drawn says to a few cells where the
#: tiles place the raster.
MARK, ITS_SIDE, ITS_PLACE = (245, 245, 245), 24, (0.25, 0.25)

#: What a map loads as a layer: this many cells, and this many on a side
#: (``utils/raster/rasterLoad.ts``).
MOST_CELLS, LONGEST_SIDE = 4096 * 4096, 8192

#: The zoom whose pixels are as large as the raster's cells of 0.3 m. The
#: deepest one its tiles are made at is one past it.
CELLS_ARE_PIXELS = 19

#: How long the levels of a source, and the node that writes one, may take.
LONGEST_S = 300.0


def _writes_the_areas() -> str:
    """The code of a node that writes AREAS as a GeoTIFF of WIDTH by HEIGHT
    cells, 512 rows at a time, and returns it. Areas of one color take little
    room compressed."""
    return f"""import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.windows import Window

width, height, side = {WIDTH}, {HEIGHT}, {ITS_SIDE}
areas = np.array({AREAS}, dtype="uint8")
column = np.arange(width) * areas.shape[1] // width
left, top = int(width * {ITS_PLACE[0]}) - side // 2, int(height * {ITS_PLACE[1]}) - side // 2
path = curio_output_file("large-image.tif")
with rasterio.open(path, "w", driver="GTiff", width=width, height=height, count=3, dtype="uint8",
                   crs="EPSG:3857", transform=from_origin(-9754000, 5147000, 0.3, 0.3), photometric="RGB",
                   compress="DEFLATE", tiled=True, blockxsize=512, blockysize=512) as made:
    for start in range(0, height, 512):
        row = np.arange(start, min(start + 512, height))
        cells = areas[(row * areas.shape[0] // height)[:, None], column]
        marked = (row >= top) & (row < top + side)
        cells[marked, left:left + side] = {MARK}
        made.write(cells.transpose(2, 0, 1), window=Window(0, start, width, len(row)))
return rasterio.open(path)"""


def _prepared(backend: str, dataflow: str, output: dict, token: str) -> dict:
    """The link to *output* on the canvas of *dataflow*, which is answered as
    being prepared first, then asked for until it is given, as a page asks,
    for LONGEST_S at most."""
    first = _asked_for(backend, _canvas(dataflow), output, token=token)
    assert (first.status, first.said()) == (202, {"state": "preparing"}), (
        f"the first ask answered {first.status}: {first.text()[:500]}")
    deadline = time.monotonic() + LONGEST_S
    while True:
        answer = _asked_for(backend, _canvas(dataflow), output, token=token)
        if answer.status == 200:
            return answer.said()
        said = f"answered {answer.status}: {answer.text()[:500]}"
        assert (answer.status, answer.said()) == (202, {"state": "preparing"}), said
        assert time.monotonic() < deadline, f"after {LONGEST_S:g} s it still {said}"
        time.sleep(1)


def test_a_raster_too_large_for_a_layer_is_prepared_then_drawn_in_its_colors(current_server):
    """The node's raster has more cells than a map loads as a layer, and is
    refused as one. Its link is answered as being prepared, then given, and
    its tiles hold the colors the node wrote: each area's at the deepest zoom,
    read from the raster's own cells, and at the zoom where the whole raster
    is about one tile, read from its levels; and the mark's at its place, with
    its area's color beside it."""
    backend = current_server
    token = api_json(f"{backend}/api/auth/signin/auto-guest", "", method="POST", payload={})["token"]
    dataflow = _dataflow(backend, token)
    try:
        made = _play(backend, token, dataflow, _writes_the_areas(), timeout=LONGEST_S)
        limits = urlencode({"fileName": made["path"], "maxCells": MOST_CELLS, "maxSide": LONGEST_SIDE})
        as_a_layer = _ask(f"{backend}/api/projects/{dataflow}/outputs/raster?{limits}", token=token)
        _refused(as_a_layer, 413, "too-large")

        link = _prepared(backend, dataflow, made, token)
        assert (link["maxZoom"], link["tileSize"]) == (CELLS_ARE_PIXELS + 1, 256), link
        about_one_tile = CELLS_ARE_PIXELS - math.ceil(math.log2(WIDTH / link["tileSize"]))
        for zoom in (link["maxZoom"], about_one_tile):
            for down, colors in enumerate(AREAS):
                for across, color in enumerate(colors):
                    middle = ((across + 0.5) / len(colors), (down + 0.5) / len(AREAS))
                    _draws(backend, link, color, at=middle, zoom=zoom)

        across, down = ITS_PLACE
        _draws(backend, link, MARK, at=ITS_PLACE)
        for beside in (-ITS_SIDE, ITS_SIDE):
            _draws(backend, link, BRICK, at=(across + beside / WIDTH, down))
            _draws(backend, link, BRICK, at=(across, down + beside / HEIGHT))
    finally:
        # Its raster goes with it: nobody saved it.
        api_json(f"{backend}/api/projects/{dataflow}", token, method="DELETE")
