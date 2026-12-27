"""The street map under a map in a page: OpenStreetMap's tile service, answered
there.

An Autark map whose ``basemap`` is one of the presets of OpenStreetMap
(``STREET_BASEMAPS``) asks that service for each map tile itself, from the browser. No
test reaches it: :func:`street_tiles` answers it in the page with one tile drawn
here, the same for every place, and keeps which tiles the page asked for.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterator
from functools import lru_cache
from io import BytesIO

#: The presets of a basemap that are OpenStreetMap's tiles, as they are or
#: muted by the map.
STREET_BASEMAPS = ("openStreetMap", "osmLight", "osmDark")
#: The address of a tile there: its zoom, its column and its row.
TILE = re.compile(r"^https://tile\.openstreetmap\.org/(?P<z>\d+)/(?P<x>\d+)/(?P<y>\d+)\.png$")
#: A tile's side, in pixels, and how many streets cross it each way.
_SIDE, _STREETS = 256, 4
#: The ground and the streets, 8 levels apart. The check that a map opens framed
#: on its layers (``autark_map_framing``) takes what is more than 8 off the
#: map's corner for drawn, so it sees the layers and no street.
_GROUND, _STREET = (242, 239, 233), (250, 247, 241)


@lru_cache(maxsize=None)
def drawn_tile() -> bytes:
    """A made-up tile, a PNG: light ground, and faint streets that go on into
    the tiles beside it."""
    from PIL import Image, ImageDraw

    tile = Image.new("RGB", (_SIDE, _SIDE), _GROUND)
    draw = ImageDraw.Draw(tile)
    for street in range(_STREETS):
        at = _SIDE * (street + 0.5) / _STREETS
        draw.line([(at, 0), (at, _SIDE)], fill=_STREET, width=6)
        draw.line([(0, at), (_SIDE, at)], fill=_STREET, width=6)
    held = BytesIO()
    tile.save(held, "PNG")
    return held.getvalue()


def draws_streets(spec: dict) -> bool:
    """Whether a map of *spec*'s dataflow is drawn over OpenStreetMap's tiles.
    A document whose value is a chip is no JSON before a run, so the chip holds
    its place."""
    from utk_curio.backend.app.execution.code_references import with_chip_placeholders
    from utk_curio.backend.app.packages.domain.package_id import BUILTIN_PACKAGE_ID

    for node in (spec.get("dataflow") or {}).get("nodes") or []:
        if node.get("type") != f"{BUILTIN_PACKAGE_ID}/autk-grammar":
            continue
        maps = json.loads(with_chip_placeholders(node.get("content") or "{}")).get("map") or []
        for view in maps if isinstance(maps, list) else [maps]:
            if (view.get("basemap") or {}).get("source") in STREET_BASEMAPS:
                return True
    return False


@contextlib.contextmanager
def street_tiles(page) -> Iterator[list[str]]:
    """Answer OpenStreetMap's tile service inside *page* with the tile drawn
    here. Yields the tiles the page asked for, each ``<zoom>/<column>/<row>``.
    Enter it before the page opens the map. The route stays on as the block
    ends, for a map still on the page goes on asking."""
    asked: list[str] = []

    def answer(route) -> None:
        tile = TILE.match(route.request.url)
        if tile is None:
            route.fulfill(status=404, content_type="text/plain", headers={"access-control-allow-origin": "*"}, body="no such tile")
            return
        asked.append("/".join(tile.group("z", "x", "y")))
        route.fulfill(status=200, content_type="image/png", headers={"access-control-allow-origin": "*"}, body=drawn_tile())

    page.route(re.compile(r"^https://tile\.openstreetmap\.org/"), answer)
    yield asked
