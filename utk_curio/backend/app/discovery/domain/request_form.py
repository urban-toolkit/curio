"""The request form: a photo a service gives as Web Mercator map tiles.

A ``request`` source's resource describes, in its manifest, the request that
asks the service for one tile: the source's ``baseUrl`` joined with ``path``,
and a query whose names the manifest lists, or none. Both may hold
placeholders, which each tile fills with its own numbers
(``utk_curio/common/tile_grid.py``):

- ``{tile.west},{tile.south},{tile.east},{tile.north}``: the sides of its box,
  in Web Mercator metres (EPSG:3857), which stand together, in this order and
  in one place;
- ``{tile.size}``: how many pixels wide and tall it is;
- ``{tile.z}``, ``{tile.x}`` and ``{tile.y}``: its zoom, its column counted
  from the west and its row counted from the north;
- ``{tile.tmsy}``: its row counted from the south, for a service that counts so.

So a service that cuts any box out of its photo and one that has ready tiles
are two requests of one form, and neither needs code. The manifest's check, as
it loads, refuses a request that does not say which tile it asks for.

A request is asked at two addresses, made by one rule: one tile's
(:func:`tile_address`), and the one a map asks for any tile at
(:func:`map_address`), whose placeholders the map fills itself.

``returns`` is ``tiles``, and ``tile`` (:class:`TileSpec`) says how large a tile
is, at which zooms the service gives them and where the photo lies.
"""

from __future__ import annotations

import hashlib
import json
import re
import reprlib
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from utk_curio.common.tile_grid import MAX_ZOOM, Tile, tile_at

#: What a request asks for.
RETURNS = "tiles"

#: How many pixels wide and tall a tile may be.
TILE_SIZES = (256, 512)

#: How far north and south a photo's ``bounds`` may reach, in degrees: the area
#: EPSG:3857 is defined for. Its square of tiles ends just inside it.
MAX_LATITUDE = 85.06

#: The zoom of the tile a photo is shown by: about 5 km a side at the equator,
#: so a town, a river or fields show on it, where a finer one may hold one roof.
PICTURE_ZOOM = 13

#: The sides of a tile's box, in a box's order.
SIDES = ("west", "south", "east", "north")

#: That box as a request holds it: this one text, never a side apart from the
#: others, so that whoever asks by a box has one text to fill in.
BOX = ",".join(f"{{tile.{side}}}" for side in SIDES)

#: What else of a tile a placeholder may name: ``{tile.<name>}``.
TILE_NAMES = ("size", "z", "x", "y", "tmsy")

_PLACEHOLDER = rf"\{{tile\.(?:{'|'.join(TILE_NAMES)})\}}|{re.escape(BOX)}"
_PATH_NAME = rf"(?:[A-Za-z0-9_~-]|{_PLACEHOLDER})(?:[A-Za-z0-9._~-]|{_PLACEHOLDER})*"

#: A path under the base: names of letters, digits, placeholders and ``._~-``
#: joined by ``/``, none starting with a dot, so none is ``.`` or ``..``.
PATH_RE = re.compile(rf"^{_PATH_NAME}(/{_PATH_NAME})*$")

#: The name of a query parameter.
QUERY_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,63}$")

#: The value of one: any text whose braces are those of placeholders.
VALUE_RE = re.compile(rf"^(?:[^{{}}]|{_PLACEHOLDER})*$")

#: One placeholder of a path or a value those have passed.
PLACEHOLDER_RE = re.compile(r"\{tile\.([a-z]+)\}")

#: The placeholders of a map, by those of a request they stand for: what
#: Autark, which draws Curio's maps, fills in itself for each tile it asks for.
MAP_PLACEHOLDERS = {
    BOX: "{bbox-epsg-3857}",
    "{tile.z}": "{z}", "{tile.x}": "{x}", "{tile.y}": "{y}", "{tile.tmsy}": "{reverseY}",
}

MAX_QUERY = 32
MAX_VALUE_CHARS = 2000

#: The fields of a request, and those of its ``tile``.
_FIELDS = ("path", "query", "returns", "tile")
_TILE_FIELDS = ("size", "zoom", "minZoom", "maxZoom", "bounds")

#: The placeholders of the form a request had before: one GeoTIFF of a box a
#: person drew.
_OLD_PLACEHOLDER_RE = re.compile(r"\{(?:area\.[A-Za-z]*|width|height)\}")


class RequestFormError(ValueError):
    """A manifest describes its request badly. Raised while reading it."""


@dataclass(frozen=True)
class TileSpec:
    """The tiles a photo is asked for in."""

    #: How many pixels wide and tall each one is: 256 or 512.
    size: int
    #: The zoom a node reads the photo at when its code names none.
    zoom: int
    #: The coarsest and the finest zoom the service is asked for.
    min_zoom: int
    max_zoom: int
    #: Where the photo lies: west, south, east and north, in degrees.
    bounds: tuple[float, float, float, float]


@dataclass(frozen=True)
class RequestSpec:
    """The request that asks for one tile: ``<baseUrl>/<path>?<query>``."""

    #: Under the source's ``baseUrl``, with its placeholders; empty for the
    #: base itself.
    path: str
    #: ``(name, value)`` in the manifest's order, each value with its
    #: placeholders; empty when the path says which tile.
    query: tuple[tuple[str, str], ...]
    returns: str
    tile: TileSpec


# ── reading a manifest ────────────────────────────────────────────────────


def parse_request(raw: object, *, where: str) -> RequestSpec:
    """A resource's ``request``, or a refusal that says how to put it right."""
    if not isinstance(raw, dict):
        raise RequestFormError(
            f"{where} must be an object: the request that asks for one tile, with {', '.join(_FIELDS)}"
        )
    _refuse_the_old_form(raw, where)
    unknown = sorted(set(raw) - set(_FIELDS))
    if unknown:
        raise RequestFormError(f"{where} has no field {', '.join(unknown)}; it takes {', '.join(_FIELDS)}")
    if raw.get("returns") != RETURNS:
        raise RequestFormError(
            f'{where}.returns must be "{RETURNS}", since a request asks for map tiles; '
            f"got {_shown(raw.get('returns'))}"
        )
    path = _parse_path(raw["path"], f"{where}.path") if "path" in raw else ""
    query = _parse_query(raw["query"], f"{where}.query") if "query" in raw else ()
    texts = (path, *(value for _name, value in query))
    boxes = sum(text.count(BOX) for text in texts)
    if boxes > 1:
        raise RequestFormError(
            f"{where} holds a tile's box {boxes} times: it goes in one place, the path or one value of the query"
        )
    named = {name for text in texts for name in PLACEHOLDER_RE.findall(text)}
    if not (boxes or (named >= {"z", "x"} and named & {"y", "tmsy"})):
        raise RequestFormError(
            f"{where} does not say which tile it asks for: its path and query must hold {BOX}, "
            "or {tile.z}, {tile.x} and one of {tile.y} and {tile.tmsy}"
        )
    if named >= {"y", "tmsy"}:
        raise RequestFormError(
            f"{where} holds both {{tile.y}} and {{tile.tmsy}}: write the first when the service counts a tile's row "
            "from the north, the second when it counts from the south"
        )
    return RequestSpec(path=path, query=query, returns=RETURNS, tile=_parse_tile(raw.get("tile"), f"{where}.tile"))


def _refuse_the_old_form(raw: dict, where: str) -> None:
    """Refuse a request written in the form it had before, one GeoTIFF of a box
    a person drew, in words that say what takes its place."""
    query = raw.get("query")
    texts = [raw.get("path"), *(query.values() if isinstance(query, dict) else ())]
    old = ["largestImage"] if "largestImage" in raw else []
    old += dict.fromkeys(
        found for text in texts if isinstance(text, str) for found in _OLD_PLACEHOLDER_RE.findall(text)
    )
    if raw.get("returns") == "geotiff":
        old.append("returns geotiff")
    if old:
        raise RequestFormError(
            f"{where} holds {', '.join(old)}: the form of a request changed, and it asks for one map tile now, "
            'not for one image of an area. Write "returns": "tiles", a tile with its size, zoom, minZoom, '
            f"maxZoom and bounds, and {BOX}, or "
            "{tile.z}, {tile.x} and {tile.y}, where the area was. docs/DISCOVERY-CATALOG.md shows one"
        )


def _parse_path(raw: object, where: str) -> str:
    if isinstance(raw, str):
        _refuse_a_stray_brace(raw, where)
        if PATH_RE.fullmatch(raw):
            return raw
    raise RequestFormError(
        f"{where} must stay under provider.baseUrl: names of letters, digits, placeholders and ._~- "
        f"joined by /, none starting with a dot; got {_shown(raw)}. Leave it out to ask the base itself"
    )


def _parse_query(raw: object, where: str) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, dict) or not raw or len(raw) > MAX_QUERY:
        raise RequestFormError(
            f"{where} must name 1 to {MAX_QUERY} query parameters; leave it out when the path says which tile"
        )
    for name, value in raw.items():
        if not QUERY_NAME_RE.fullmatch(name):
            raise RequestFormError(f"{where}: {_shown(name)} is not a query parameter's name")
        if not isinstance(value, str) or len(value) > MAX_VALUE_CHARS:
            raise RequestFormError(f"{where}.{name} must be text of at most {MAX_VALUE_CHARS} characters")
        _refuse_a_stray_brace(value, f"{where}.{name}")
    return tuple(raw.items())


def _refuse_a_stray_brace(text: str, where: str) -> None:
    """Refuse a brace that is part of no placeholder of a tile, and a side of
    its box that stands apart from the others."""
    if VALUE_RE.fullmatch(text):
        return
    others = text.replace(BOX, "")
    if any(f"{{tile.{side}}}" in others for side in SIDES):
        raise RequestFormError(
            f"{where} must hold a tile's box as {BOX}, its four sides in this order with nothing between them "
            f"but a comma; got {_shown(text)}"
        )
    placeholders = ", ".join([BOX, *(f"{{tile.{name}}}" for name in TILE_NAMES)])
    raise RequestFormError(
        f"{where} holds a brace that is no placeholder: {_shown(text)}. The placeholders are {placeholders}"
    )


def _parse_tile(raw: object, where: str) -> TileSpec:
    fields = ", ".join(_TILE_FIELDS)
    if not isinstance(raw, dict):
        raise RequestFormError(f"{where} must be an object that gives the {fields} of the photo's tiles")
    unknown = sorted(set(raw) - set(_TILE_FIELDS))
    if unknown:
        raise RequestFormError(f"{where} has no field {', '.join(unknown)}; it takes {fields}")
    missing = [name for name in _TILE_FIELDS if name not in raw]
    if missing:
        raise RequestFormError(f"{where} must give {', '.join(missing)} too; it takes {fields}")
    size = whole_number(raw["size"])
    if size not in TILE_SIZES:
        raise RequestFormError(
            f"{where}.size must be {' or '.join(map(str, TILE_SIZES))}, the pixels of a tile's side; "
            f"got {_shown(raw['size'])}"
        )
    low, zoom, high = (whole_number(raw[name]) for name in ("minZoom", "zoom", "maxZoom"))
    if None in (low, zoom, high) or not 0 <= low <= zoom <= high <= MAX_ZOOM:
        raise RequestFormError(
            f"{where} must have whole zooms with 0 <= minZoom <= zoom <= maxZoom <= {MAX_ZOOM}; got minZoom "
            f"{_shown(raw['minZoom'])}, zoom {_shown(raw['zoom'])}, maxZoom {_shown(raw['maxZoom'])}"
        )
    return TileSpec(
        size=size, zoom=zoom, min_zoom=low, max_zoom=high, bounds=_parse_bounds(raw["bounds"], f"{where}.bounds"),
    )


def _parse_bounds(raw: object, where: str) -> tuple[float, float, float, float]:
    if isinstance(raw, list) and len(raw) == 4 and all(
        isinstance(number, (int, float)) and not isinstance(number, bool) for number in raw
    ):
        west, south, east, north = raw
        # A NaN, which Python's JSON reads, fails every comparison.
        if -180 <= west < east <= 180 and -MAX_LATITUDE <= south < north <= MAX_LATITUDE:
            return west, south, east, north
    raise RequestFormError(
        f"{where} must say where the photo lies, [west, south, east, north] in degrees: west before east, from "
        f"-180 to 180, and south before north, from -{MAX_LATITUDE} to {MAX_LATITUDE}, where Web Mercator ends; "
        f"got {_shown(raw)}"
    )


def whole_number(value: Any) -> int | None:
    """*value* as a whole number, ``4.0`` too, as JSON Schema has it. None for
    anything else, a yes or no among them."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value) if isinstance(value, int) or value.is_integer() else None


def as_dict(request: RequestSpec) -> dict[str, Any]:
    """The request as a manifest writes it."""
    out: dict[str, Any] = {}
    if request.path:
        out["path"] = request.path
    if request.query:
        out["query"] = dict(request.query)
    out["returns"] = request.returns
    out["tile"] = {
        "size": request.tile.size,
        "zoom": request.tile.zoom,
        "minZoom": request.tile.min_zoom,
        "maxZoom": request.tile.max_zoom,
        "bounds": list(request.tile.bounds),
    }
    return out


# ── asking for a tile ─────────────────────────────────────────────────────


def tile_address(base_url: str, request: RequestSpec, tile: Tile) -> str:
    """The address one *tile* is asked for at: each placeholder filled with the
    tile's number, and each value of the query percent-encoded. It is the same
    on every machine, since a recorded answer is found by it."""
    numbers = {
        **{side: _decimal(metres) for side, metres in zip(SIDES, tile.metres)},
        "size": str(request.tile.size),
        "z": str(tile.z), "x": str(tile.x), "y": str(tile.y), "tmsy": str(tile.tmsy),
    }
    return _address(base_url, request, {f"{{tile.{name}}}": number for name, number in numbers.items()})


def map_address(base_url: str, request: RequestSpec) -> str:
    """The one address a map asks for any tile at: :func:`tile_address`'s, with
    the map's own placeholders (:data:`MAP_PLACEHOLDERS`) where that one has a
    tile's numbers."""
    return _address(base_url, request, {**MAP_PLACEHOLDERS, "{tile.size}": str(request.tile.size)})


def _address(base_url: str, request: RequestSpec, filling: dict[str, str]) -> str:
    """The address of *request* with each of its placeholders replaced by its
    *filling*, as that is written: a map finds no placeholder whose braces are
    encoded. All the other text of a query's value is percent-encoded, whatever
    placeholder it stands beside."""

    def filled(text: str, encoded=str) -> str:
        text = encoded(text)
        for placeholder, written in filling.items():
            text = text.replace(encoded(placeholder), written)
        return text

    address = f"{base_url}/{filled(request.path)}" if request.path else base_url
    query = "&".join(f"{_encoded(name)}={filled(value, _encoded)}" for name, value in request.query)
    return f"{address}?{query}" if query else address


def _encoded(text: str) -> str:
    """*text* as an address's query holds it."""
    return quote(text, safe="")


def request_digest(base_url: str, request: RequestSpec) -> str:
    """A digest of all that decides which picture a tile's address answers with:
    the base, the path, the query and the tile's size. Two sources that ask
    alike have the same one, and a source whose request changes gets another."""
    said = json.dumps(
        [base_url, request.path, [list(pair) for pair in request.query], request.tile.size], separators=(",", ":")
    )
    return hashlib.sha256(said.encode("ascii")).hexdigest()


def picture_tile(tile: TileSpec) -> Tile:
    """The one tile that stands for the whole photo as its picture: the one
    under the middle of its bounds, at :data:`PICTURE_ZOOM` or the nearest zoom
    the photo has."""
    west, south, east, north = tile.bounds
    zoom = min(max(PICTURE_ZOOM, tile.min_zoom), tile.max_zoom)
    return tile_at((west + east) / 2, (south + north) / 2, zoom)


def _decimal(metres: float) -> str:
    """*metres* in plain decimals, to a millionth, with no exponent and no
    trailing zeros: ``-9754587.801641``, ``0``."""
    text = f"{metres:.6f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _shown(value: Any) -> str:
    """*value* as a refusal quotes it, cut when it is long."""
    return reprlib.Repr(maxstring=160).repr(value)


__all__ = [
    "BOX", "MAP_PLACEHOLDERS", "MAX_LATITUDE", "MAX_QUERY", "MAX_VALUE_CHARS", "PATH_RE", "PICTURE_ZOOM",
    "QUERY_NAME_RE", "RETURNS", "SIDES", "TILE_NAMES", "TILE_SIZES", "VALUE_RE", "RequestFormError", "RequestSpec",
    "TileSpec", "as_dict", "map_address", "parse_request", "picture_tile", "request_digest", "tile_address",
    "whole_number",
]
