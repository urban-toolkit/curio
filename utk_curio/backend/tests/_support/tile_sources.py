"""Manifests of ``request`` sources, each a photo its service gives as Web
Mercator map tiles, for the tests that read, refuse, ask and add them.

:data:`TAKEN` and :data:`REFUSED` are what the manifest's check takes and
refuses: ``test_request_sources.py`` reads each with the check, and
``test_schema_matches_validator.py`` with the check and the schema.

:func:`autark_asks` is what a map asks a service for a tile, and
:func:`asks_alike` whether two addresses ask one for the same picture.
"""

from __future__ import annotations

import math
import re

#: The photo's tiles: how large they are, their zooms and where they lie.
TILE = {"size": 256, "zoom": 18, "minZoom": 10, "maxZoom": 19, "bounds": [-87.94, 41.64, -87.52, 42.03]}

#: A WMS 1.3.0 GetMap of one tile, as a real one asks.
GET_MAP = {
    "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": "ortho:2025", "STYLES": "",
    "CRS": "EPSG:3857", "BBOX": "{tile.west},{tile.south},{tile.east},{tile.north}",
    "WIDTH": "{tile.size}", "HEIGHT": "{tile.size}", "FORMAT": "image/png",
}

#: The form a request had before: one GeoTIFF of a box a person drew, at the
#: pixel size the person chose.
OLD_REQUEST = {
    "path": "exportImage",
    "query": {
        "bbox": "{area.west},{area.south},{area.east},{area.north}", "bboxSR": "4326", "imageSR": "32616",
        "size": "{width},{height}", "format": "tiff", "f": "image",
    },
    "returns": "geotiff",
    "largestImage": [15000, 4100],
}
AREA = {"id": "area", "type": "area", "label": "Area", "required": True, "accepts": ["box"]}
PIXEL_SIZE = {"id": "pixelSize", "type": "number", "label": "Pixel size", "unit": "m", "default": 0.3, "min": 0.15}


def changed(fields: dict, **changes) -> dict:
    """*fields* with *changes*; a field changed to None is left out."""
    return {name: value for name, value in {**fields, **changes}.items() if value is not None}


def a_request(**changes) -> dict:
    """The request for one tile of the WMS, with *changes* (:func:`changed`)."""
    return changed({"path": "wms", "query": dict(GET_MAP), "returns": "tiles", "tile": dict(TILE)}, **changes)


def a_tile(**changes) -> dict:
    """:data:`TILE`, with *changes* (:func:`changed`)."""
    return changed(TILE, **changes)


def photo_source(request: dict | None = None, *, resource: dict | None = None, **changes) -> dict:
    """The manifest of a ``request`` source of one photo, asked for with
    *request*, a WMS's GetMap when it is None: with the changes *resource* to
    its resource, and *changes* to the source."""
    photo = {
        "id": "photo", "name": "City photo 2025", "kind": "rasters", "description": "The whole city.",
        "request": a_request() if request is None else request,
    }
    source = {
        "id": "source.example.wms", "name": "Example WMS", "version": "1.0.0", "compatibility": {"major": 1},
        "description": "An example.", "publisher": "Example", "tags": ["example"], "license": "Free to use.",
        "provider": {"type": "request", "baseUrl": "https://maps.example.org/geoserver"},
        "auth": {"mode": "public"}, "limits": {"requestsPerMinute": 10},
        "resources": [changed(photo, **(resource or {}))],
    }
    return changed(source, **changes)


#: Two sources for the tests of what a run brings. This one has the numbers of a
#: photo Curio ships, which the messages people agreed on show.
COUNTY = photo_source(
    a_request(tile=a_tile(zoom=19, minZoom=8, maxZoom=20, bounds=[-88.2942, 41.4410, -87.4912, 42.1782])),
    id="source.example.county", name="Cook County Aerial Imagery 2025", limits=None,
)

#: This one shares no number with it: another place, south and east, zooms that
#: stop at 16, tiles of 512 pixels, lower limits and a service of its own.
HARBOR = photo_source(
    a_request(
        path="{tile.z}/{tile.x}/{tile.y}", query=None,
        tile=a_tile(size=512, zoom=15, minZoom=5, maxZoom=16, bounds=[151.1, -33.95, 151.34, -33.78]),
    ),
    id="source.example.harbor", name="Harbor Photos 1998",
    provider={"type": "request", "baseUrl": "https://harbor.example.org/tiles"},
    limits={"tilesAtOnce": 2, "tilesPerMinute": 60, "tilesPerRun": 40, "tilesPerDay": 100},
)


def _asked(**query) -> dict:
    """The source whose GetMap has *query* too; a parameter given None is left out."""
    return photo_source(a_request(query=changed(GET_MAP, **query)))


def _tiled(**changes) -> dict:
    """The source whose photo has the tiles :func:`a_tile` gives."""
    return photo_source(a_request(tile=a_tile(**changes)))


#: Manifests both the check and the schema take.
TAKEN = {
    "a WMS": photo_source(),
    "a ready tile service": photo_source(a_request(path="tile/{tile.z}/{tile.y}/{tile.x}", query=None)),
    "rows counted from the south": photo_source(a_request(path="{tile.z}/{tile.x}/{tile.tmsy}", query=None)),
    "a name with an extension": photo_source(a_request(path="{tile.z}/{tile.x}/{tile.y}.png", query=None)),
    "a tile's numbers in the query": photo_source(a_request(
        path="tiles", query={"z": "{tile.z}", "col": "{tile.x}", "row": "{tile.y}"},
    )),
    "a tile's numbers in the path and the query": photo_source(a_request(
        path="{tile.z}/{tile.x}", query={"row": "{tile.tmsy}"},
    )),
    "a box in the path": photo_source(a_request(
        path="export/{tile.west},{tile.south},{tile.east},{tile.north}", query=None,
    )),
    "a box with more after it": _asked(BBOX="{tile.west},{tile.south},{tile.east},{tile.north},EPSG:3857"),
    "a box inside a longer text": _asked(BBOX="box({tile.west},{tile.south},{tile.east},{tile.north}) & more, 100%"),
    "a box and the tile's numbers": _asked(TILE="{tile.z}/{tile.x}/{tile.y}"),
    "no path": photo_source(a_request(path=None)),
    "an empty parameter": _asked(STYLES=""),
    "text an address must encode": _asked(
        LAYERS="Orto 2025/ç&x=1+2%#?", STYLES="{tile.z} of {tile.size}", **{"dim:time": "2025-06"},
    ),
    "tiles of 512 pixels": _tiled(size=512),
    "whole numbers written 256.0 and 18.0": _tiled(size=256.0, zoom=18.0),
    "one zoom": _tiled(zoom=0, minZoom=0, maxZoom=0),
    "the finest zoom": _tiled(maxZoom=24),
    "a photo of the whole world": _tiled(bounds=[-180, -85.06, 180, 85.06]),
    "no way to sign in": photo_source(auth=None),
    "no limits": photo_source(limits=None),
    "lower limits": photo_source(
        limits={"tilesAtOnce": 1, "tilesPerMinute": 60, "tilesPerRun": 100, "tilesPerDay": 1000},
    ),
    "the limits it has when it names none": photo_source(
        limits={"tilesAtOnce": 4, "tilesPerMinute": 600, "tilesPerRun": 2000, "tilesPerDay": 20000},
    ),
    "empty lists of parameters": photo_source(resource={"parameters": []}, parameters=[]),
    "its map tiles left out of the pip package": photo_source(downloadOnFirstUse=["tiles"]),
    "one zip of them left out": photo_source(downloadOnFirstUse=[f"tiles/{'a' * 64}.zip"]),
}

_NO_TILE = "does not say which tile it asks for"
_BOX = (
    "must hold a tile's box as {tile.west},{tile.south},{tile.east},{tile.north}, its four sides in this order "
    "with nothing between them but a comma"
)
_TWO_ROWS = "holds both {tile.y} and {tile.tmsy}"
_STRAY = "holds a brace that is no placeholder"
_PATH = "path must stay under provider.baseUrl"
_SIZE = "tile.size must be 256 or 512"
_ZOOMS = "tile must have whole zooms with 0 <= minZoom <= zoom <= maxZoom <= 24"
_BOUNDS = "tile.bounds must say where the photo lies"
_PUBLIC = "auth.mode must be public for a request source"
_NO_PARAMETER = "a request source reads no parameter named"
_ONLY_TILES = "a source names only what is in tiles, the map tiles of its photos"
_TOKEN = {"secretId": "example.key", "headerName": "X-Key"}

#: Manifests the check refuses, each with words of its refusal.
REFUSED = {
    # What the request asks for.
    "the form it had before": (
        photo_source(OLD_REQUEST, resource={"parameters": [AREA, PIXEL_SIZE]}), "request has no field largestImage",
    ),
    "another answer": (photo_source(a_request(returns="png")), "returns must be \"tiles\""),
    "no answer named": (photo_source(a_request(returns=None)), "returns must be \"tiles\""),
    "no request": (photo_source(resource={"request": None}), "request must be an object"),
    "a request that is text": (photo_source("exportImage"), "request must be an object"),
    "a field a request has not": (photo_source(a_request(method="POST")), "request has no field method"),
    # Which tile it asks for.
    **{
        f"a box with no {side}": (
            _asked(BBOX=",".join(f"{{tile.{other}}}" for other in ("west", "south", "east", "north") if other != side)),
            _BOX,
        )
        for side in ("west", "south", "east", "north")
    },
    # Its box, written any other way.
    "a box of latitudes first": (_asked(BBOX="{tile.south},{tile.west},{tile.north},{tile.east}"), _BOX),
    "a box with spaces": (_asked(BBOX="{tile.west}, {tile.south}, {tile.east}, {tile.north}"), _BOX),
    "a value for each side": (
        _asked(BBOX=None, MINX="{tile.west}", MINY="{tile.south}", MAXX="{tile.east}", MAXY="{tile.north}"), _BOX,
    ),
    "a name of the path for each side": (
        photo_source(a_request(path="{tile.west}/{tile.south}/{tile.east}/{tile.north}", query=None)), _BOX,
    ),
    "a box in the path and the query": (
        photo_source(a_request(path="{tile.west}/{tile.south}", query={"to": "{tile.east},{tile.north}"})), _BOX,
    ),
    "a box and one more side": (_asked(CORNER="{tile.west}"), _BOX),
    "a box and one more side in its value": (
        _asked(BBOX="{tile.west},{tile.south},{tile.east},{tile.north},{tile.west}"), _BOX,
    ),
    "a box twice": (
        _asked(EXTENT="{tile.west},{tile.south},{tile.east},{tile.north}"),
        "holds a tile's box 2 times: it goes in one place, the path or one value of the query",
    ),
    "a box twice in one value": (
        _asked(BBOX=";".join(["{tile.west},{tile.south},{tile.east},{tile.north}"] * 2)),
        "holds a tile's box 2 times",
    ),
    # Its numbers.
    "a column and a row with no zoom": (photo_source(a_request(path="{tile.x}/{tile.y}", query=None)), _NO_TILE),
    "a zoom and a row with no column": (photo_source(a_request(path="{tile.z}/{tile.y}", query=None)), _NO_TILE),
    "a zoom and a column with no row": (photo_source(a_request(path="{tile.z}/{tile.x}", query=None)), _NO_TILE),
    "a row counted from the north and from the south": (
        photo_source(a_request(path="{tile.z}/{tile.x}/{tile.y}", query={"row": "{tile.tmsy}"})), _TWO_ROWS,
    ),
    "a box and both rows": (_asked(ROWS="{tile.y}/{tile.tmsy}"), _TWO_ROWS),
    "no placeholder": (photo_source(a_request(query=None)), _NO_TILE),
    # Its placeholders.
    "a placeholder there is not": (_asked(LAYERS="{tile.left}"), _STRAY),
    "a placeholder of no tile": (_asked(LAYERS="{layer}"), _STRAY),
    "a whole tile": (_asked(LAYERS="{tile}"), _STRAY),
    "a closing brace alone": (_asked(LAYERS="ortho}"), _STRAY),
    "two pairs of braces": (_asked(LAYERS="{{tile.z}}"), _STRAY),
    "an open brace in the path": (photo_source(a_request(path="wms/{tile.z")), _STRAY),
    # Its path.
    **{
        f"the path {path!r}": (photo_source(a_request(path=path)), _PATH)
        for path in (
            "", "/wms", "../wms", "https://elsewhere.example/wms", "a//b", "a/./b", ".well-known/x", "wms/",
            "wms?x=1", "wms#x", "a b", "{tile.z}/../x",
        )
    },
    "a path that is a number": (photo_source(a_request(path=7)), _PATH),
    # Its query.
    "a query of nothing": (photo_source(a_request(query={})), "query must name 1 to 32 query parameters"),
    "a query that is text": (photo_source(a_request(query="f=image")), "query must name 1 to 32 query parameters"),
    "33 query parameters": (
        photo_source(a_request(query={**GET_MAP, **{f"p{index}": "x" for index in range(33 - len(GET_MAP))}})),
        "query must name 1 to 32 query parameters",
    ),
    "a parameter's name that starts with a digit": (_asked(**{"9bad": "x"}), "'9bad' is not a query parameter's name"),
    "a parameter's name with a space": (_asked(**{"a b": "x"}), "'a b' is not a query parameter's name"),
    "a number for a parameter": (_asked(WIDTH=256), "query.WIDTH must be text of at most 2000 characters"),
    "a parameter of 2001 characters": (_asked(LAYERS="x" * 2001), "query.LAYERS must be text of at most 2000 characters"),
    # Its tiles.
    "no tile": (photo_source(a_request(tile=None)), "tile must be an object that gives the size, zoom, minZoom"),
    "a tile that is a number": (photo_source(a_request(tile=256)), "tile must be an object that gives the size"),
    "a field a tile has not": (_tiled(credit="City of Example"), "tile has no field credit"),
    **{f"a tile with no {name}": (_tiled(**{name: None}), f"tile must give {name} too") for name in TILE},
    **{f"a size of {size!r}": (_tiled(size=size), _SIZE) for size in (0, 255, 1024, 256.5, "256", True)},
    **{f"a zoom of {zoom!r}": (_tiled(zoom=zoom), _ZOOMS) for zoom in (18.5, "18", True)},
    "a coarsest zoom under 0": (_tiled(minZoom=-1), _ZOOMS),
    "a finest zoom over 24": (_tiled(maxZoom=25), _ZOOMS),
    "a zoom over the finest": (_tiled(zoom=20), _ZOOMS),
    "a zoom under the coarsest": (_tiled(zoom=9), _ZOOMS),
    "a coarsest zoom over the finest": (_tiled(minZoom=19, zoom=18, maxZoom=18), _ZOOMS),
    # Where they lie.
    "bounds of three numbers": (_tiled(bounds=[-87.94, 41.64, -87.52]), _BOUNDS),
    "bounds of five numbers": (_tiled(bounds=[-87.94, 41.64, -87.52, 42.03, 0]), _BOUNDS),
    "bounds with a text": (_tiled(bounds=["-87.94", 41.64, -87.52, 42.03]), _BOUNDS),
    "bounds with a yes": (_tiled(bounds=[-87.94, 41.64, True, 42.03]), _BOUNDS),
    "bounds that are an object": (_tiled(bounds={"west": -87.94}), _BOUNDS),
    "bounds west of the world": (_tiled(bounds=[-180.1, 41.64, -87.52, 42.03]), _BOUNDS),
    "bounds east of the world": (_tiled(bounds=[-87.94, 41.64, 180.1, 42.03]), _BOUNDS),
    "bounds south of the map": (_tiled(bounds=[-87.94, -85.1, -87.52, 42.03]), _BOUNDS),
    "bounds north of the map": (_tiled(bounds=[-87.94, 41.64, -87.52, 85.1]), _BOUNDS),
    "bounds with east before west": (_tiled(bounds=[-87.52, 41.64, -87.94, 42.03]), _BOUNDS),
    "bounds with north before south": (_tiled(bounds=[-87.94, 42.03, -87.52, 41.64]), _BOUNDS),
    "bounds of no width": (_tiled(bounds=[-87.94, 41.64, -87.94, 42.03]), _BOUNDS),
    "bounds that are not a number": (_tiled(bounds=[float("nan"), 41.64, -87.52, 42.03]), _BOUNDS),
    # Nothing but its request, nothing to answer, and no key.
    "options": (photo_source(resource={"options": {"layer": "x"}}), "a request resource says what it asks for in request"),
    "a format": (photo_source(resource={"format": "geotiff"}), "format applies to a table"),
    "another kind": (photo_source(resource={"kind": "images"}), "kind must be one of ['rasters'] for request"),
    "a storage path": (photo_source(resource={"path": "photos/{tile}.tif"}), "path only applies to a storage resource"),
    "a parameter on the source": (photo_source(parameters=[AREA]), f"{_NO_PARAMETER} area; it takes none"),
    "a parameter on the resource": (
        photo_source(resource={"parameters": [PIXEL_SIZE]}), f"{_NO_PARAMETER} pixelSize; it takes none",
    ),
    "a key it may have": (photo_source(auth={"mode": "optional-token", **_TOKEN}), f"{_PUBLIC}: its service"),
    "a key it must have": (photo_source(auth={"mode": "required-token", **_TOKEN}), f"{_PUBLIC}: its service"),
    # How many tiles it is asked for.
    **{
        f"{name} of {number!r}": (
            photo_source(limits={name: number}), f"limits.{name} must be a whole number from 1 to {most}",
        )
        for name, most in (
            ("tilesAtOnce", 4), ("tilesPerMinute", 600), ("tilesPerRun", 2000), ("tilesPerDay", 20000),
        )
        for number in (most + 1, 0, -1, 1.5, str(most), True)
    },
    # What of its folder the pip package leaves out.
    "its icon left out": (photo_source(downloadOnFirstUse=["icon.png"]), f"names 'icon.png': {_ONLY_TILES}"),
    "another folder left out": (photo_source(downloadOnFirstUse=["tilesets"]), f"names 'tilesets': {_ONLY_TILES}"),
    "its manifest left out": (photo_source(downloadOnFirstUse=["manifest.json"]), "manifest.json always ships"),
    "a path out of the tiles left out": (
        photo_source(downloadOnFirstUse=["tiles/../icon.png"]), "'tiles/../icon.png' is not a path inside the folder",
    ),
    "a text for what is left out": (
        photo_source(downloadOnFirstUse="tiles"), "downloadOnFirstUse must be a list of paths in the folder",
    ),
    "its tiles left out twice": (photo_source(downloadOnFirstUse=["tiles", "tiles"]), "names tiles twice"),
}

#: Those of :data:`REFUSED` the schema takes: JSON Schema compares no two
#: values of a document and counts no text in them, and JSON has no NaN.
THE_SCHEMA_CANNOT_SAY = frozenset({
    "a box twice", "a box twice in one value",
    "a zoom over the finest", "a zoom under the coarsest", "a coarsest zoom over the finest",
    "bounds with east before west", "bounds with north before south", "bounds of no width",
    "bounds that are not a number",
})

#: A placeholder of a map's address, by its name.
_MAP_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")

#: A number as an address writes it, and a tile's sides as a map writes them.
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?(?:e[+-]?\d+)?")
_SIDES_RE = re.compile(rf"{_NUMBER_RE.pattern}(?:,{_NUMBER_RE.pattern}){{3}}")


def autark_asks(address: str, tile_id: str) -> str:
    """Where an Autark map asks for the tile *tile_id*, given the *address* of
    its service: filled as autk-map fills it (``resolveTileSource`` and
    ``expandTileUrl`` in its ``src/tile-source.ts``), which takes no
    placeholder but these, wants them to name a tile, by its sides or by its
    zoom, its column and one of its two rows, and works the sides out in this
    order of steps, to be written with every decimal they have."""
    z, x, y = map(int, tile_id.split("/"))
    extent = math.pi * 6378137
    side = 2 * extent / 2 ** z
    sides = (-extent + x * side, extent - (y + 1) * side, -extent + (x + 1) * side, extent - y * side)
    filling = {"z": z, "x": x, "y": y, "reverseY": 2 ** z - 1 - y, "bbox-epsg-3857": ",".join(map(repr, sides))}
    named = set(_MAP_PLACEHOLDER_RE.findall(address))
    assert named <= set(filling), f"Autark knows no placeholder {named - set(filling)}: {address}"
    rows = named & {"y", "reverseY"}
    assert "bbox-epsg-3857" in named or (named >= {"z", "x"} and rows), f"Autark finds no tile named in {address}"
    assert len(rows) < 2, f"Autark takes one row: {address}"
    return _MAP_PLACEHOLDER_RE.sub(lambda found: str(filling[found.group(1)]), address)


def asks_alike(by_a_map: str, by_a_node: str) -> bool:
    """Whether a map's address of a tile (:func:`autark_asks`) and a node's ask
    a service for the same picture: the same to the letter, but for the sides
    of a tile. A map encodes no comma between them, and writes more decimals
    of them, which moves none by a hundredth of a millimetre."""
    path, mark, query = by_a_map.partition("?")
    by_a_map = path + mark + _SIDES_RE.sub(lambda sides: sides.group().replace(",", "%2C"), query)
    return _NUMBER_RE.sub("#", by_a_map) == _NUMBER_RE.sub("#", by_a_node) and all(
        abs(float(one) - float(other)) < 1e-5
        for one, other in zip(_NUMBER_RE.findall(by_a_map), _NUMBER_RE.findall(by_a_node))
    )
