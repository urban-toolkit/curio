"""An aerial photo of map tiles in a page: its service answered there, and what a
map of it shows.

An Autark map asks the service of the photo it draws for each map tile itself,
from the browser. No test reaches that service: :func:`photo_service` answers it
in the page, with the tiles recorded of it
(``scripts/record_discovery_fixtures.py``, ``TILE_PLAN``), and keeps which tiles
the page asked for and of whom.

A map writes a tile's four edges with more decimals than the recorded addresses
have, so no request is looked up as it is written: :meth:`PhotoService.tile_asked`
reads the numbers a map filled in and finds the tile whose edges they are.

:meth:`PhotoService.seen` sets the recorded tiles out as a map that looks
straight down (:class:`MapView`) shows them, and :func:`unlike_the_photo` says
where a map's canvas shows something else.

A node's run reads tiles of its own, never from the page:
:meth:`PhotoService.of_a_run` is the picture it gets of each.

A map of an image that Curio's own server gives the tiles of asks no service:
:func:`no_host_but_the_stacks` holds a page to that.

All of it but the page is tested in ``tests/test_photos_in_a_page.py``.
"""

from __future__ import annotations

import contextlib
import math
import os
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cached_property, lru_cache
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

from utk_curio.common.tile_grid import HALF_WORLD, Tile, TileError

from .db_stubs import _get_json
from .environment import REPO_ROOT

if TYPE_CHECKING:
    import numpy as np

# ---------------------------------------------------------------------------
# The service
# ---------------------------------------------------------------------------

#: Where the recorded tiles are.
CORPUS = Path(REPO_ROOT) / "utk_curio" / "backend" / "tests" / "test_discovery" / "fixtures"

#: A number as a page's JavaScript writes one.
_NUMBER = r"-?\d+(?:\.\d+)?(?:e[+-]?\d+)?"
#: What a map writes for each blank of its address of a tile: the tile's west,
#: south, east and north in Web Mercator metres, or its zoom, its column and its
#: row, counted from the north or from the south.
_WRITTEN = {
    "bbox-epsg-3857": rf"(?P<edges>{_NUMBER}(?:,{_NUMBER}){{3}})",
    "z": r"(?P<z>\d+)", "x": r"(?P<x>\d+)", "y": r"(?P<y>\d+)", "reverseY": r"(?P<reverseY>\d+)",
}
#: How far, in metres, an edge may be from a tile's and still be that tile's: a
#: map works each out in other steps, and none of them moves it that far.
_SAME_EDGE_M = 1e-5
#: More bytes than any tile has.
_MOST_BYTES = 1024 * 1024
#: Lets a page of any host read an answer, as the services of photos do.
_FOR_ANY_PAGE = {"access-control-allow-origin": "*"}


def _outside_the_stack() -> re.Pattern:
    """Every web address but those of the test stack's own host, which serves
    the page and the backend."""
    own = {"localhost", "127.0.0.1", "[::1]", os.environ.get("CURIO_E2E_HOST") or "localhost"}
    return re.compile(rf"^https?://(?!(?:{'|'.join(map(re.escape, sorted(own)))})(?::\d+)?(?:[/?#]|$))")


def _filled_in(address: str) -> re.Pattern:
    """What matches *address*, a map's address of any tile, once a map filled
    its blanks. Both are read decoded: a comma is one, encoded or not."""
    texts = re.split(r"\{([^{}]*)\}", unquote(address))
    return re.compile("".join(_WRITTEN[text] if at % 2 else re.escape(text) for at, text in enumerate(texts)))


def _tile_of_edges(written: str) -> Tile:
    """The tile whose west, south, east and north are *written*, in Web Mercator
    metres. A :class:`TileError` when they are no tile's."""
    edges = [float(edge) for edge in written.split(",")]
    west, _south, east, north = edges
    if east > west:
        zoom = round(math.log2(2 * HALF_WORLD / (east - west)))
        side = 2 * HALF_WORLD / 2 ** zoom
        tile = Tile(zoom, round((west + HALF_WORLD) / side), round((HALF_WORLD - north) / side))
        if all(abs(one - other) < _SAME_EDGE_M for one, other in zip(edges, tile.metres)):
            return tile
    raise TileError(f"{written} are the edges of no map tile")


class PhotoService:
    """The service of one photo, in place of the real one: which tile a request
    asks for, the picture recorded of it, and what a page asked."""

    def __init__(self, source: str, resource: str = "photo", *, answers: bool = True):
        from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
        from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport
        from utk_curio.backend.app.discovery.providers import build_service

        manifest = load_source_manifest(Path(REPO_ROOT) / "discovery" / source)
        self.source, self.answers = source, answers
        self._corpus = FixtureDiscoveryTransport(CORPUS)
        self._service = build_service(manifest, self._corpus)
        self._photo = manifest.resource(resource)
        #: Where the service is: every address of it starts so.
        self.base: str = manifest.provider.base_url
        self.host: str = urlsplit(self.base).hostname
        #: What a map is given to ask for any tile at, its blanks in braces.
        self.address: str = self._service.map_address(self._photo)
        self._any_tile = _filled_in(self.address)
        #: Where the photo lies: its west, south, east and north, in degrees.
        self.bounds: tuple[float, float, float, float] = self._photo.request.tile.bounds
        #: The id of each tile the page asked for, in order, as often as it did.
        self.tiles: list[str] = []
        #: Each host outside the stack the page asked for anything.
        self.hosts: set[str] = set()
        #: What the page asked for that no recorded tile answers.
        self.problems: list[str] = []
        self._over = False

    def tile_asked(self, address: str) -> Tile:
        """The tile a map asks for at *address*, read from the numbers it wrote
        there. A :class:`TileError` says why, when that is no tile of the photo."""
        asked = self._any_tile.fullmatch(unquote(address))
        if asked is None:
            raise TileError(f"it is no address of {self.source}'s photo, {self.address}")
        numbers = asked.groupdict()
        if "edges" in numbers:
            tile = _tile_of_edges(numbers["edges"])
        else:
            zoom, column = int(numbers["z"]), int(numbers["x"])
            row = int(numbers["y"]) if "y" in numbers else 2 ** zoom - 1 - int(numbers["reverseY"])
            tile = Tile(zoom, column, row)
        zooms = self._photo.request.tile
        if not zooms.min_zoom <= tile.z <= zooms.max_zoom:
            raise TileError(f"it asks for the tile {tile.tile_id}, and the photo's zooms are "
                            f"{zooms.min_zoom} to {zooms.max_zoom}")
        return tile

    def picture(self, tile: Tile) -> tuple[bytes, str]:
        """The picture recorded of *tile* and its type, as the service sent
        them. A :class:`LookupError` names a tile that was not recorded."""
        from utk_curio.backend.app.discovery.infrastructure.transport import FixtureMissing

        taken = bytearray()
        try:
            sent = self._corpus.download(self._service.tile_address(self._photo, tile), taken.extend,
                                         max_bytes=_MOST_BYTES)
        except FixtureMissing as exc:
            raise LookupError(f"the tile {tile.tile_id} of {self.source} was not recorded: add it to a set of the "
                              "photo's tiles (TILE_PLAN in scripts/record_discovery_fixtures.py) and record it") from exc
        return bytes(taken), sent.content_type

    def enlarged(self, tile: Tile) -> bytes:
        """A picture of *tile*, as a JPEG, for a run that reads tiles finer than
        those recorded: its piece of the recorded tile two zooms out, which
        covers 4 by 4 such tiles, enlarged to a tile's size. A
        :class:`LookupError` names that one when it was not recorded."""
        from PIL import Image

        picture, _kind = self.picture(Tile(tile.z - 2, tile.x // 4, tile.y // 4))
        whole = Image.open(BytesIO(picture)).convert("RGB")
        side = whole.width // 4
        left, top = tile.x % 4 * side, tile.y % 4 * side
        piece = whole.crop((left, top, left + side, top + side)).resize(whole.size, Image.BICUBIC)
        piece.save(held := BytesIO(), "JPEG", quality=85)
        return held.getvalue()

    @cached_property
    def shipped(self) -> dict[str, tuple[bytes, str]]:
        """The tiles of the photo that come with Curio, by their files' ids:
        each picture and its file's ending."""
        from utk_curio.backend.app.discovery.domain.request_form import request_digest
        from utk_curio.backend.app.discovery.infrastructure.tile_store import shipped_zip

        path = shipped_zip(Path(REPO_ROOT) / "discovery" / self.source, request_digest(self.base, self._photo.request))
        if not path.is_file():
            return {}
        with zipfile.ZipFile(path) as kept:
            return {name.partition(".")[0]: (kept.read(name), name.partition(".")[2]) for name in kept.namelist()}

    def of_a_run(self, tile: Tile) -> tuple[bytes, str]:
        """The picture a node's run reads of *tile* here, and its file's ending:
        the one that comes with Curio, else the one the stand-ins plant
        (:meth:`enlarged`)."""
        return self.shipped.get(tile.file_id) or (self.enlarged(tile), "jpg")

    def answer(self, route) -> None:
        """Answer *route*, a request of the page to a host outside the stack.

        What no recorded tile answers is kept in :attr:`problems`, since an
        error raised here comes up at whatever this worker calls next. It is
        answered with a 404, which a map takes as final; no answer at all makes
        it ask again and again, as it does a service that is down.
        """
        if self._over:
            route.abort()
            return
        address = route.request.url
        self.hosts.add(urlsplit(address).hostname)
        try:
            tile = self.tile_asked(address)
            self.tiles.append(tile.tile_id)
            picture, kind = self.picture(tile) if self.answers else (b"", "")
        except Exception as exc:  # noqa: BLE001 - whatever it is, end() names it
            self.problems.append(f"{address}: {exc}")
            route.fulfill(status=404, content_type="text/plain", headers=_FOR_ANY_PAGE, body="not recorded")
            return
        if self.answers:
            route.fulfill(status=200, content_type=kind, headers=_FOR_ANY_PAGE, body=picture)
        else:
            route.abort()

    def asked_by_the_backend(self, backend: str) -> list[str]:
        """Every address of this service that the backend at *backend* asked for
        itself since it started, in any of its processes."""
        asked = _get_json(f"{backend}/api/testing/discovery-requests")["requests"]
        return [address for address in asked if address.startswith(self.base)]

    def end(self) -> None:
        """Answer nothing more, and fail when the page asked for what no
        recorded tile answers, naming each such request."""
        self._over = True
        assert not self.problems, (
            f"no recorded tile of {self.source} answers what the page asked for:\n"
            + "\n".join(dict.fromkeys(self.problems)))

    def seen(self, view: MapView, zoom: int) -> np.ndarray:
        """What *view* shows of the photo in its tiles of *zoom*, which were all
        recorded: each pixel's red, green, blue and alpha, by row and column."""
        import numpy as np
        from PIL import Image

        columns, rows = view.tiles(zoom)
        shown = np.zeros((view.height, view.width, 4), "uint8")
        for x in np.unique(columns.astype(int)):
            for y in np.unique(rows.astype(int)):
                across, down = np.flatnonzero(columns.astype(int) == x), np.flatnonzero(rows.astype(int) == y)
                picture, _kind = self.picture(Tile(zoom, int(x), int(y)))
                tile = np.asarray(Image.open(BytesIO(picture)).convert("RGBA"))
                size = len(tile)
                shown[np.ix_(down, across)] = tile[np.ix_(((rows[down] - y) * size).astype(int),
                                                          ((columns[across] - x) * size).astype(int))]
        return shown


@contextlib.contextmanager
def photo_service(
    page, source: str, *, resource: str = "photo", answers: bool = True,
) -> Iterator[PhotoService]:
    """Answer the service of a photo inside *page*, with its recorded tiles.

    *source* is the photo's source, by its folder name in ``discovery/``. Yields
    the :class:`PhotoService`, which holds what the page asked: ``tiles`` and
    ``hosts``. Enter it before the page opens the map. With *answers* false the
    service is down, and every request for one of its tiles fails.

    No request of the page leaves the stack's host. One for a tile that was not
    recorded, for none of the photo's, or to another host fails the test as the
    block ends, by name; a test that answers another host too puts its route on
    inside the block. The route stays on after it, answering nothing, for a map
    still on the page asks on, so take the test's frames inside.
    """
    service = PhotoService(source, resource, answers=answers)
    page.route(_outside_the_stack(), service.answer)
    try:
        yield service
    finally:
        service.end()


@contextlib.contextmanager
def no_host_but_the_stacks(page) -> Iterator[None]:
    """Refuse every request of *page* to a host outside the test stack, and fail
    as the block ends when there was one, naming each: a map drawn inside needs
    no network. Enter it before the page opens. A map still on the page after
    the block is refused too."""
    asked: list[str] = []

    def refuse(route) -> None:
        asked.append(route.request.url)
        route.abort()

    page.route(_outside_the_stack(), refuse)
    try:
        yield
    finally:
        assert not asked, "the page asked hosts outside the test stack:\n" + "\n".join(dict.fromkeys(asked))


# ---------------------------------------------------------------------------
# What a map shows
# ---------------------------------------------------------------------------

#: The equator's radius, in metres.
_RADIUS = 6378137.0
#: How much wider than what it opens on a map's view is, as autk-map fits it.
_TO_SPARE = 1.08
#: How much a map's camera sees from the bottom of its canvas to the top.
_FIELD_OF_VIEW = math.radians(45)
#: How far a channel of a cell's mean color may be from the photo's: a map that
#: is two pixels off its place still passes, one that is a tile off does not.
NEAR = 14


@lru_cache(maxsize=None)
def _from_to(from_crs: str, to_crs: str):
    from pyproj import Transformer

    return Transformer.from_crs(from_crs, to_crs, always_xy=True)


@dataclass(frozen=True)
class MapView:
    """What a map that looks straight down shows: the point in the middle of its
    canvas, in the metres of EPSG:3395, which the maps of Autark nodes draw in,
    how many of them a pixel spans, and the canvas's size in pixels."""

    x: float
    y: float
    metres: float
    width: int
    height: int

    @classmethod
    def framed(cls, box, width: int, height: int) -> MapView:
        """The view a map opens at on a *box*, its west, south, east and north
        in degrees: all of it, with 8% to spare."""
        (west, east), (south, north) = _from_to("EPSG:4326", "EPSG:3395").transform(
            [box[0], box[2]], [box[1], box[3]])
        metres = max((east - west) / width, (north - south) / height) * _TO_SPARE
        return cls((west + east) / 2, (south + north) / 2, metres, width, height)

    @classmethod
    def zoomed(cls, center, zoom: float, width: int, height: int) -> MapView:
        """The view of a document's ``camera``, by its *center*, a longitude and
        a latitude, and its *zoom*."""
        x, y = _from_to("EPSG:4326", "EPSG:3395").transform(*center)
        return cls(x, y, 2 * math.pi * _RADIUS / (256 * 2 ** zoom), width, height)

    @classmethod
    def standing(cls, view: dict, width: int, height: int) -> MapView:
        """The view a map has now, wherever a person took it: *view* is what
        the page tells of its camera (``window.__curio_mapViews``), whose places
        are counted from the map's origin. The camera must look straight down."""
        eye, look, origin = view["eye"], view["lookAt"], view["origin"]
        assert math.dist(eye[:2], look[:2]) < eye[2] * 1e-4, (
            f"the map does not look straight down: from {eye} it looks at {look}")
        return cls(eye[0] + origin[0], eye[1] + origin[1], 2 * math.tan(_FIELD_OF_VIEW / 2) * eye[2] / height,
                   width, height)

    def tiles(self, zoom: int) -> tuple[np.ndarray, np.ndarray]:
        """The tile of *zoom* in the middle of each column of pixels, and of each
        row: how many lie west of it, and north of it, with its decimals."""
        import numpy as np

        side = 2 * HALF_WORLD / 2 ** zoom
        xs = self.x + (np.arange(self.width) + 0.5 - self.width / 2) * self.metres
        ys = self.y - (np.arange(self.height) + 0.5 - self.height / 2) * self.metres
        east, north = _from_to("EPSG:3395", "EPSG:3857").transform(np.concatenate([xs, 0 * ys]),
                                                                   np.concatenate([0 * xs, ys]))
        return (east[:self.width] + HALF_WORLD) / side, (HALF_WORLD - north[self.width:]) / side

    def pixel(self, east: float, north: float) -> tuple[float, float]:
        """How far from the canvas's left and from its top a point lies, given in
        Web Mercator metres."""
        x, y = _from_to("EPSG:3857", "EPSG:3395").transform(east, north)
        return (x - self.x) / self.metres + self.width / 2, (self.y - y) / self.metres + self.height / 2


def unlike_the_photo(
    canvas: np.ndarray, photo: np.ndarray, background, *, covered: np.ndarray | None = None,
) -> list[str]:
    """Where a map's *canvas* does not show the *photo*
    (:meth:`PhotoService.seen`) over the map's *background*: each cell, of 12
    across and 9 down, whose mean color is further from it than :data:`NEAR`.
    The pixels *covered* is true of, on which the map draws something else, are
    left out, and so is a cell they cover most of."""
    import numpy as np

    assert canvas.shape[:2] == photo.shape[:2], f"a canvas of {canvas.shape[:2]} and a photo of {photo.shape[:2]}"
    alpha = photo[..., 3:] / 255
    wanted = photo[..., :3] * alpha + np.asarray(background, float) * (1 - alpha)
    bare = np.ones(canvas.shape[:2], bool) if covered is None else ~covered
    (height, width), (down, across) = canvas.shape[:2], (9, 12)
    told = []
    for row in range(down):
        for column in range(across):
            cell = np.s_[row * height // down:(row + 1) * height // down,
                         column * width // across:(column + 1) * width // across]
            if bare[cell].mean() < 0.5:
                continue
            here, there = canvas[cell][bare[cell]].mean(axis=0), wanted[cell][bare[cell]].mean(axis=0)
            if np.abs(here - there).max() > NEAR:
                told.append(f"cell {column + 1} across, {row + 1} down: {tuple(here.round().astype(int).tolist())}, "
                            f"not {tuple(there.round().astype(int).tolist())}")
    return told
