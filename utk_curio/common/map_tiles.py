"""Map tiles, as the sandbox that makes them and the backend that serves them
both know them: a large raster, or the files of a raster collection side by
side, cut into small pictures on the grid web maps share.

At zoom ``z`` the grid divides the Web Mercator square (EPSG:3857) into
``2 ** z`` columns and as many rows, counted from its north-west corner, and a
tile is named by its place in it, ``{z}/{x}/{y}``. The sandbox reads and keeps
tiles a block at a time, :data:`BLOCK` by :data:`BLOCK` of one zoom
(:func:`block_of`).

``sandbox/tests/test_map_tiles.py`` holds the places of known tiles. Only the
standard library is imported here.
"""
from __future__ import annotations

import base64
import math

#: The headers a request of the sandbox for one tile names its source by, the
#: address that asks by (a digest of it), and a dashboard's page or a hosted
#: guest by (``1``). No answer carries them: the backend's relay passes every
#: ``X-Curio-*`` header of an answer on to the page.
KEY_HEADER = "X-Curio-Map-Tiles"
ADDRESS_HEADER = "X-Curio-Map-Tiles-Address"
VISITOR_HEADER = "X-Curio-Map-Tiles-Visitor"

#: A tile's side, in pixels, and its picture's format.
TILE_SIZE = 256
TILE_TYPE = "image/webp"

#: How many tiles on a side one read makes.
BLOCK = 4

#: The deepest zoom a source's tiles are made at. A map draws the tiles of the
#: deepest zoom larger past it.
MAX_ZOOM = 24

#: Half the side of the Web Mercator square, in its meters, and the latitude
#: its north and south edges lie at.
HALF_SIDE = 20037508.342789244
EDGE_LATITUDE = 85.0511287798066

#: The one tile with nothing in it: 256 by 256 transparent pixels, as WebP.
EMPTY_TILE = base64.b64decode("UklGRhoAAABXRUJQVlA4TA0AAAAv/8A/EAcQERGIiP4HAA==")


def pixel_side(z: int) -> float:
    """The side of one pixel of a tile of zoom *z*, in Web Mercator meters."""
    return 2 * HALF_SIDE / (TILE_SIZE * 2 ** z)


def on_the_grid(z, x, y) -> bool:
    """Whether the grid has a tile *z*/*x*/*y*, up to :data:`MAX_ZOOM`."""
    if not all(isinstance(value, int) and not isinstance(value, bool) for value in (z, x, y)):
        return False
    return 0 <= z <= MAX_ZOOM and 0 <= x < 2 ** z and 0 <= y < 2 ** z


def tile_box(z: int, x: int, y: int, columns: int = 1, rows: int = 1) -> tuple:
    """``(west, south, east, north)`` in EPSG:3857 of the tile *z*/*x*/*y*, or
    of the *columns* by *rows* tiles from it to the east and the south."""
    side = 2 * HALF_SIDE / 2 ** z
    west, north = x * side - HALF_SIDE, HALF_SIDE - y * side
    return west, north - rows * side, west + columns * side, north


def block_of(z: int, x: int, y: int) -> tuple:
    """``(x, y, columns, rows)``: the block the tile *z*/*x*/*y* is read in,
    by its north-west tile, a multiple of :data:`BLOCK` each way, and how many
    tiles it has on each side: fewer than :data:`BLOCK` at zooms 0 and 1,
    whose grids are smaller than a block."""
    x, y = x - x % BLOCK, y - y % BLOCK
    side = min(BLOCK, 2 ** z)
    return x, y, side, side


def meets(bounds, z: int, x: int, y: int) -> bool:
    """Whether the tile *z*/*x*/*y* shows anything of *bounds*, ``(west,
    south, east, north)`` in EPSG:3857."""
    west, south, east, north = tile_box(z, x, y)
    return west < bounds[2] and east > bounds[0] and south < bounds[3] and north > bounds[1]


def web_position(longitude: float, latitude: float) -> tuple:
    """*longitude* and *latitude*, in degrees, in EPSG:3857, each held within
    the square's edges."""
    longitude = min(max(longitude, -180.0), 180.0)
    latitude = min(max(latitude, -EDGE_LATITUDE), EDGE_LATITUDE)
    x = longitude / 180.0 * HALF_SIDE
    y = math.log(math.tan(math.pi / 4 + math.radians(latitude) / 2)) / math.pi * HALF_SIDE
    return min(max(x, -HALF_SIDE), HALF_SIDE), min(max(y, -HALF_SIDE), HALF_SIDE)


def web_box(west: float, south: float, east: float, north: float) -> tuple:
    """The box of *west*, *south*, *east* and *north*, in degrees, in
    EPSG:3857 (:func:`web_position`)."""
    left, bottom = web_position(west, south)
    right, top = web_position(east, north)
    return left, bottom, right, top


def deepest_zoom(cell: float) -> int:
    """The deepest zoom the tiles of a source are made at whose cells are
    *cell* Web Mercator meters on a side: one past the zoom at which a tile's
    pixel is about a cell, and at most :data:`MAX_ZOOM`."""
    alike = round(math.log2(2 * HALF_SIDE / TILE_SIZE / cell))
    return min(max(alike + 1, 0), MAX_ZOOM)
