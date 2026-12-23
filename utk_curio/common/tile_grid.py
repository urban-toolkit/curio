"""Web Mercator map tiles as arithmetic: a tile's two ids, its box, and how many
tiles a box or a list of ids stands for.

A tile is a zoom, a column counted from the west and a row counted from the
north. People and node code name it by its ``tile_id``, ``19/134528/194864``.
Its file is named by its ``file_id``, 16 hex digits.

A photo of a county holds millions of tiles, so what a box or a list of ids
stands for is kept as blocks, each by its corners (:class:`Tiles`), and counted
in whole numbers. Only :meth:`Tiles.listed`, which is told the most tiles it
may list, makes them one by one.

Nothing here but the standard library: the backend and the sandbox both read
this module, and :func:`call_key` must give the two of them the same answer.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import reprlib
from dataclasses import dataclass
from typing import Any

#: The finest zoom a tile may have.
MAX_ZOOM = 24

#: Half the side of Web Mercator's square, in metres: pi times the radius of
#: EPSG:3857's sphere, 6378137.
HALF_WORLD = 20037508.342789244

#: The latitude where that square ends, north and south.
MAX_LATITUDE = 85.0511287798066

#: How close to a tile's edge, in tiles, a place counts as on it. The corners
#: of a tile, written in degrees and read back, land closer than this.
ON_AN_EDGE = 1e-6

#: The id and the box a refusal shows as right ones, for a caller that has none
#: of its photo's own.
AN_ID = "19/134528/194864"
A_BOX = (-87.64, 41.87, -87.62, 41.88)

_TILE_ID_RE = re.compile(
    r"(0|[1-9][0-9]?)/(0|[1-9][0-9]{0,7})/(0|[1-9][0-9]{0,7})"
)
_FILE_ID_RE = re.compile(r"([0-9a-f]{2})([0-9a-f]{7})([0-9a-f]{7})")


class TileError(ValueError):
    """What was given names no tile. The words show what does."""


@dataclass(frozen=True)
class Tile:
    """One map tile: its zoom ``z``, its column ``x`` from the west and its row
    ``y`` from the north, both inside the zoom's grid."""

    z: int
    x: int
    y: int

    def __post_init__(self) -> None:
        if not _is_whole(self.z, MAX_ZOOM):
            raise TileError(f"a zoom is a whole number from 0 to {MAX_ZOOM}, not {_shown(self.z)}")
        last = 2 ** self.z - 1
        for name, value in (("column", self.x), ("row", self.y)):
            if not _is_whole(value, last):
                raise TileError(
                    f"a {name} of zoom {self.z} is a whole number from 0 to {last}, "
                    f"not {_shown(value)}"
                )

    @property
    def tile_id(self) -> str:
        """``19/134528/194864``: the zoom, the column and the row."""
        return f"{self.z}/{self.x}/{self.y}"

    @property
    def file_id(self) -> str:
        """``130020d80002f930``: the same three numbers as 16 hex digits, two
        for the zoom, seven for the column and seven for the row."""
        return f"{self.z:02x}{self.x:07x}{self.y:07x}"

    @property
    def tmsy(self) -> int:
        """The row counted from the south, as some tile services count it."""
        return 2 ** self.z - 1 - self.y

    @property
    def metres(self) -> tuple[float, float, float, float]:
        """Its west, south, east and north in Web Mercator metres
        (EPSG:3857). Two neighbors have the very same number for the edge they
        share."""
        side = 2 * HALF_WORLD / 2 ** self.z
        return (
            self.x * side - HALF_WORLD,
            HALF_WORLD - (self.y + 1) * side,
            (self.x + 1) * side - HALF_WORLD,
            HALF_WORLD - self.y * side,
        )

    @property
    def degrees(self) -> tuple[float, float, float, float]:
        """Its west, south, east and north in longitude and latitude."""
        return (
            _longitude(self.x, self.z),
            _latitude(self.y + 1, self.z),
            _longitude(self.x + 1, self.z),
            _latitude(self.y, self.z),
        )

    def meets(self, box: Any) -> bool:
        """Whether it is one of the tiles of its zoom that the *box* in
        degrees touches (:func:`tiles_of_box`)."""
        block = tiles_of_box(box, self.z).blocks[0]
        return (
            block.first_x <= self.x <= block.last_x
            and block.first_y <= self.y <= block.last_y
        )


@dataclass(frozen=True)
class Block:
    """A rectangle of tiles of one zoom by its corners: its first and last
    column and its first and last row, all four taken."""

    first_x: int
    first_y: int
    last_x: int
    last_y: int

    @property
    def count(self) -> int:
        return (self.last_x - self.first_x + 1) * (self.last_y - self.first_y + 1)


@dataclass(frozen=True)
class Tiles:
    """Tiles of one zoom, as blocks no two of which share a tile. They are
    counted, and those off a photo left out, with none of them listed."""

    zoom: int
    blocks: tuple[Block, ...]

    @property
    def count(self) -> int:
        """How many tiles there are."""
        return sum(block.count for block in self.blocks)

    def on(self, bounds: Any) -> Tiles:
        """Those that meet a photo's *bounds*: its west, south, east and north
        in degrees."""
        photo = tiles_of_box(bounds, self.zoom).blocks[0]
        shared = []
        for block in self.blocks:
            first_x, last_x = max(block.first_x, photo.first_x), min(block.last_x, photo.last_x)
            first_y, last_y = max(block.first_y, photo.first_y), min(block.last_y, photo.last_y)
            if first_x <= last_x and first_y <= last_y:
                shared.append(Block(first_x, first_y, last_x, last_y))
        return Tiles(self.zoom, tuple(shared))

    def listed(self, most: int) -> list[Tile]:
        """The tiles one by one: row by row from the north, each row from the
        west. More than *most* of them are refused before the first is made."""
        if self.count > most:
            raise TileError(f"{self.count:,} tiles are more than the {most:,} that may be listed")
        return sorted(
            (
                Tile(self.zoom, x, y)
                for block in self.blocks
                for y in range(block.first_y, block.last_y + 1)
                for x in range(block.first_x, block.last_x + 1)
            ),
            key=lambda tile: (tile.y, tile.x),
        )


def tile_of_id(text: Any, such_as: str = AN_ID) -> Tile:
    """The tile a ``tile_id`` names. Anything else is refused, a leading zero
    or a space too: a tile has one id, so that tables join on it. The refusal
    shows the id *such_as*."""
    return _read(
        text, _TILE_ID_RE, 10,
        f"a map tile's id, which is its zoom/column/row, such as {such_as}",
    )


def tile_of_file(text: Any) -> Tile:
    """The tile a ``file_id`` names. Anything else is refused."""
    return _read(
        text, _FILE_ID_RE, 16,
        "a map tile's file id, which is 16 hex digits, such as 130020d80002f930",
    )


def tile_at(longitude: float, latitude: float, zoom: int) -> Tile:
    """The tile of *zoom* under a place: on an edge two tiles share, the one
    to the east or to the south."""
    tiles = tiles_of_box((longitude, latitude, longitude, latitude), zoom)
    return Tile(tiles.zoom, tiles.blocks[0].first_x, tiles.blocks[0].first_y)


def tiles_of_box(box: Any, zoom: int, such_as: tuple[float, ...] = A_BOX) -> Tiles:
    """The tiles of *zoom* a *box* touches, given as its west, south, east and
    north in degrees: one block. A tile it only shares an edge with is not
    taken, and a box as small as one place takes one. What lies past the
    latitude where Web Mercator ends counts as at that end. The refusal of what
    is no box shows the box *such_as*."""
    zoom = _zoom(zoom)
    west, south, east, north = _box(box, such_as)
    first_x, last_x = _span(_column(west, zoom), _column(east, zoom), zoom)
    first_y, last_y = _span(_row(north, zoom), _row(south, zoom), zoom)
    return Tiles(zoom, (Block(first_x, first_y, last_x, last_y),))


def tiles_of_ids(ids: list[str] | tuple[str, ...], zoom: int, such_as: str = AN_ID) -> Tiles:
    """The tiles of *zoom* a list of ``tile_id`` stands for: all those a
    coarser id holds, and for a finer id the one that holds it. An id inside
    another, or named twice, counts once. The refusal of what is no id shows
    the id *such_as*."""
    zoom = _zoom(zoom)
    if not isinstance(ids, (list, tuple)):
        raise TileError(f'tiles are a list of ids, such as ["{such_as}"], not {_shown(ids)}')
    named = set()
    for each in ids:
        tile = tile_of_id(each, such_as)
        finer = max(0, tile.z - zoom)
        named.add((tile.z - finer, tile.x >> finer, tile.y >> finer))
    blocks = []
    for z, x, y in sorted(named):
        # Two of them share no tile of this zoom unless one holds the other.
        if any((z - up, x >> up, y >> up) in named for up in range(1, z + 1)):
            continue
        side = 2 ** (zoom - z)
        blocks.append(Block(x * side, y * side, (x + 1) * side - 1, (y + 1) * side - 1))
    return Tiles(zoom, tuple(blocks))


def call_key(tiles: Any = None, bounds: Any = None, zoom: Any = None, most: Any = None) -> str:
    """One digest of a call's four arguments: the same from the values read in
    the code as from the values the call was made with.

    A list and a tuple are the same there, and so are ``19`` and ``19.0``.
    None stays None, which is no empty list. A value of any other kind, such
    as an array, gets a digest that no list, number or text has."""
    said = json.dumps(
        [_plain(value) for value in (tiles, bounds, zoom, most)], separators=(",", ":")
    )
    return hashlib.sha256(said.encode("ascii")).hexdigest()


def _plain(value: Any) -> Any:
    """*value* in the one form :func:`call_key` writes it in."""
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    # No list, number or text is written as a dict is, so one stands for a
    # value of another kind.
    return {"kind": type(value).__name__}


def _read(text: Any, form: re.Pattern, base: int, an_id: str) -> Tile:
    """The tile that the three numbers of *text* name, or a refusal that shows
    a right id."""
    found = form.fullmatch(text) if isinstance(text, str) else None
    if found is None:
        raise TileError(f"{_shown(text)} is not {an_id}")
    try:
        return Tile(*(int(part, base) for part in found.groups()))
    except TileError as exc:
        raise TileError(f"{_shown(text)} is not {an_id}: {exc}") from None


def _is_whole(value: Any, most: int) -> bool:
    """Whether *value* is a whole number from 0 to *most*."""
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= most


def _zoom(value: Any) -> int:
    """*value* as a zoom. ``19.0`` is the whole number 19 too."""
    whole = int(value) if isinstance(value, float) and value.is_integer() else value
    if not _is_whole(whole, MAX_ZOOM):
        raise TileError(f"a zoom is a whole number from 0 to {MAX_ZOOM}, not {_shown(value)}")
    return whole


def _box(box: Any, such_as: tuple[float, ...]) -> tuple[float, float, float, float]:
    """*box* as its four numbers, or a refusal that shows the box *such_as*."""
    numbers = tuple(box) if isinstance(box, (list, tuple)) else ()
    if len(numbers) == 4 and all(
        isinstance(number, (int, float)) and not isinstance(number, bool) for number in numbers
    ):
        west, south, east, north = numbers
        # A NaN fails every comparison, so it is refused here too.
        if -180 <= west <= east <= 180 and -90 <= south <= north <= 90:
            return west, south, east, north
    raise TileError(f"a box is its west, south, east and north in degrees, such as {such_as}, not {_shown(box)}")


def _span(start: float, end: float, zoom: int) -> tuple[int, int]:
    """The first and the last column, or row, between two places counted in
    tiles from the edge of the world."""
    last = 2 ** zoom - 1
    first = math.floor(_on_edge(start))
    beyond = math.ceil(_on_edge(end))
    return min(max(first, 0), last), min(max(first, beyond - 1, 0), last)


def _on_edge(place: float) -> float:
    """*place*, or the tile's edge it lies on (:data:`ON_AN_EDGE`)."""
    edge = round(place)
    return edge if abs(place - edge) < ON_AN_EDGE else place


def _column(longitude: float, zoom: int) -> float:
    """How many tiles lie between the west edge of the world and a longitude."""
    return (longitude + 180) / 360 * 2 ** zoom


def _row(latitude: float, zoom: int) -> float:
    """How many tiles lie between the north edge of the world and a latitude."""
    inside = math.radians(min(max(latitude, -MAX_LATITUDE), MAX_LATITUDE))
    return (1 - math.asinh(math.tan(inside)) / math.pi) / 2 * 2 ** zoom


def _longitude(column: int, zoom: int) -> float:
    """The longitude of a column's west edge."""
    return column / 2 ** zoom * 360 - 180


def _latitude(row: int, zoom: int) -> float:
    """The latitude of a row's north edge."""
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * row / 2 ** zoom))))


def _shown(value: Any) -> str:
    """*value* as a refusal quotes it, cut when it is long."""
    return reprlib.repr(value)
