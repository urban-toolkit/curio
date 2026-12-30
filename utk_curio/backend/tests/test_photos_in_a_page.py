"""The e2e helper that answers an aerial photo's service inside a page, with no
page (``test_frontend/utils/photos.py``).

A mistake in it would show in a browser as a map with a gap, as one that draws
other ground, or as nothing at all: a check that passes whatever the map shows.
So what it does is held here:

- which tile a request asks for: one named by its four edges, written as Autark
  writes them, or by its zoom, column and row, and an address that names none;
- what it answers: the recorded tile as the service sent it, and nothing for one
  that was not recorded, for another host or while the service is down, with
  what no recorded tile answers named as the block ends;
- the picture of a tile finer than those recorded, cut from the recorded tile two
  zooms out;
- that a page with no photo may ask the stack's host alone;
- what a map should show, and that a canvas that shows something else is told;
- that a map over a photo opens framed on the tiles its dataflow reads.
"""

from __future__ import annotations

import json
import math
import re
import zipfile
from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from utk_curio.backend.tests._support.tile_sources import TAKEN, autark_asks
from utk_curio.backend.tests.test_frontend.utils import (
    AUTK_MAP_MIN_FRAMED_SPAN,
    MapView,
    no_host_but_the_stacks,
    photo_service,
    photos,
    unlike_the_photo,
)
from utk_curio.backend.tests.test_frontend.utils.node_drawings import _tiles_framing, zoom_distance
from utk_curio.backend.tests.test_frontend.utils.photos import CORPUS, PhotoService, _outside_the_stack
from utk_curio.common.tile_grid import Tile, TileError, tile_at, tile_of_file, tile_of_id, tiles_of_ids

COOK_COUNTY, USGS = "source.cookcounty.aerial-imagery-2025@1", "source.usgs.imagery@1"
#: Every shipped photo but the USGS's is asked for by a tile's edges.
BY_EDGES = (
    COOK_COUNTY, "source.riodejaneiro.aerial-imagery-2024@1", "source.newyorkstate.aerial-imagery@1",
    "source.netherlands.aerial-imagery-2026@1", "source.france.aerial-imagery@1",
)
#: A tile of downtown Chicago the corpus holds, and one that it does not.
RECORDED, NOT_RECORDED = "19/134528/194864", "19/134536/194864"


def recorded(source: str) -> dict[str, tuple[str, bytes]]:
    """Every tile the corpus holds of *source*'s photo, by its id: the address it
    is kept under, and its bytes."""
    base = PhotoService(source).base
    held = {}
    for address, entry in json.loads((CORPUS / "index.json").read_text(encoding="utf-8")).items():
        if address.startswith(base):
            with zipfile.ZipFile(CORPUS / entry["file"]) as kept:
                held[tile_of_file(entry["member"].partition(".")[0]).tile_id] = address, kept.read(entry["member"])
    assert held, f"the corpus holds no tile of {source}"
    return held


# ---------------------------------------------------------------------------
# Which tile a request asks for
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("source", BY_EDGES)
def test_a_tile_asked_for_by_its_edges_is_read_from_the_numbers(source):
    """The edges a map writes have more decimals than the recorded address of
    the tile, so the two are never the same text."""
    service = PhotoService(source)
    for tile_id, (address, _picture) in recorded(source).items():
        asked = autark_asks(service.address, tile_id)
        assert asked != address
        assert service.tile_asked(asked).tile_id == tile_id


def test_a_tile_asked_for_by_its_zoom_column_and_row_names_itself():
    service = PhotoService(USGS)
    assert service.tile_asked(f"{service.base}/tile/16/25072/18746").tile_id == "16/18746/25072"
    assert {service.tile_asked(autark_asks(service.address, tile_id)).tile_id for tile_id in recorded(USGS)} == set(
        recorded(USGS))


@pytest.mark.parametrize("form", TAKEN)
def test_a_tile_is_read_from_every_form_of_request_a_source_may_have(form, tmp_path, monkeypatch):
    """Its edges in the path or in a longer value, rows counted from the south,
    text an address must encode: the blanks say where the numbers are, and no
    name of a parameter does."""
    source = tmp_path / "discovery" / "source.example.wms@1"
    source.mkdir(parents=True)
    (source / "manifest.json").write_text(json.dumps(TAKEN[form]), encoding="utf-8")
    monkeypatch.setattr(photos, "REPO_ROOT", str(tmp_path))
    service = PhotoService("source.example.wms@1")
    west, south, east, north = service.bounds
    zoom = int(TAKEN[form]["resources"][0]["request"]["tile"]["zoom"])
    tile = tile_at((west + east) / 2, (south + north) / 2, zoom)
    assert service.tile_asked(autark_asks(service.address, tile.tile_id)) == tile


def _with_edges(service: PhotoService, edges) -> str:
    return service.address.replace("{bbox-epsg-3857}", ",".join(map(repr, edges)))


@pytest.mark.parametrize("moved", [
    (1, 0, 1, 0), (0, 0.01, 0, 0.01), (0, 0, 10, 0), (0, -38, 38, 0), (80, 0, 0, 0),
], ids=["a metre east", "a centimetre north", "wider than high", "between two zooms", "no width"])
def test_edges_that_are_no_tiles_are_refused(moved):
    service = PhotoService(COOK_COUNTY)
    edges = tile_of_id(RECORDED).metres
    assert service.tile_asked(_with_edges(service, edges)).tile_id == RECORDED
    with pytest.raises(TileError, match="are the edges of no map tile"):
        service.tile_asked(_with_edges(service, [edge + by for edge, by in zip(edges, moved)]))


@pytest.mark.parametrize("tile_id", ["7/32/47", "21/538112/779456"])
def test_a_tile_of_a_zoom_the_photo_does_not_have_is_refused(tile_id):
    """The county's has zooms 8 to 20."""
    service = PhotoService(COOK_COUNTY)
    with pytest.raises(TileError, match=f"it asks for the tile {tile_id}, and the photo's zooms are 8 to 20"):
        service.tile_asked(autark_asks(service.address, tile_id))


@pytest.mark.parametrize("change", [
    ("size=256%2C256", "size=512%2C512"), ("bandIds=0%2C1%2C2", "bandIds=3%2C1%2C2"), ("&f=image", ""),
    ("CookOrtho2025", "CookOrtho2024"), ("gis.cookcountyil.gov", "gis.example.test"),
])
def test_an_address_that_asks_for_anything_else_is_refused(change):
    """Another size, other bands, another photo or another host's tile is not
    answered with this one."""
    service = PhotoService(COOK_COUNTY)
    asked = autark_asks(service.address, RECORDED)
    assert asked.count(change[0]) == 1
    with pytest.raises(TileError, match="it is no address of"):
        service.tile_asked(asked.replace(*change))


# ---------------------------------------------------------------------------
# What it answers
# ---------------------------------------------------------------------------

class Request:
    """A request of a page, as Playwright hands one to a route's handler, and how
    it was answered: a status, or ``"failed"`` when it got no answer."""

    def __init__(self, url: str):
        self.request = SimpleNamespace(url=url)
        self.status: int | str | None = None
        self.kind, self.headers, self.body = "", {}, b""

    def fulfill(self, *, status, content_type, headers, body):
        assert self.status is None, "a request is answered once"
        self.status, self.kind, self.headers, self.body = status, content_type, headers, body

    def abort(self):
        assert self.status is None, "a request is answered once"
        self.status = "failed"


class Page:
    """A page that hands each request its one route takes to the route's handler."""

    def route(self, matcher: re.Pattern, handler) -> None:
        self._matcher, self._handler = matcher, handler

    def ask(self, url: str) -> Request:
        assert self._matcher.search(url), f"the page asks {url} past the helper"
        request = Request(url)
        self._handler(request)
        return request


def test_every_recorded_tile_comes_back_as_its_service_sent_it():
    page = Page()
    with photo_service(page, COOK_COUNTY) as photo:
        for tile_id, (_address, sent) in recorded(COOK_COUNTY).items():
            answer = page.ask(autark_asks(photo.address, tile_id))
            kind = "image/png" if sent.startswith(b"\x89PNG") else "image/jpeg"
            assert (answer.status, answer.kind, answer.body) == (200, kind, sent), tile_id
            assert answer.headers == {"access-control-allow-origin": "*"}, "the page may not read the answer"
        assert photo.tiles == list(recorded(COOK_COUNTY)) and photo.hosts == {"gis.cookcountyil.gov"}


def test_a_finer_tile_is_cut_from_the_one_recorded_two_zooms_out():
    """The sixteen tiles of zoom 19 on one of zoom 17, each shrunk into its
    place, make that one again. The finer tiles recorded of the same ground,
    whose colors differ, are not read."""
    service, window = PhotoService(COOK_COUNTY), "17/33632/48716"
    assert {window, "18/67264/97432", RECORDED} <= set(recorded(COOK_COUNTY))
    again = Image.new("RGB", (256, 256))
    for tile in tiles_of_ids([window], 19).listed(16):
        piece = Image.open(BytesIO(service.enlarged(tile)))
        assert (piece.format, piece.size) == ("JPEG", (256, 256))
        again.paste(piece.resize((64, 64), Image.BOX), (tile.x % 4 * 64, tile.y % 4 * 64))
    sent = Image.open(BytesIO(service.picture(tile_of_id(window))[0])).convert("RGB")
    assert np.abs(np.asarray(again, float) - np.asarray(sent, float)).mean() < 3

    with pytest.raises(LookupError, match=f"the tile 17/33634/48716 of {COOK_COUNTY} was not recorded"):
        service.enlarged(tile_of_id(NOT_RECORDED))


def test_a_run_reads_a_tile_that_comes_with_curio_as_it_is_and_any_other_enlarged():
    service, ships, another = PhotoService(COOK_COUNTY), tile_of_id(RECORDED), tile_of_id("19/134528/194860")
    assert service.of_a_run(ships) == (service.picture(ships)[0], "jpg")
    assert service.of_a_run(another) == (service.enlarged(another), "jpg")
    assert PhotoService(USGS).shipped == {}


def test_a_tile_that_was_not_recorded_is_answered_for_good_and_named_as_the_block_ends():
    """A map takes a 404 as the last word, and asks a service that gives no
    answer again and again."""
    page = Page()
    with pytest.raises(AssertionError, match=f"the tile {NOT_RECORDED} of {COOK_COUNTY} was not recorded"):
        with photo_service(page, COOK_COUNTY) as photo:
            answer = page.ask(autark_asks(photo.address, NOT_RECORDED))
            assert (answer.status, answer.headers) == (404, {"access-control-allow-origin": "*"})
            assert photo.tiles == [NOT_RECORDED]


def test_a_miss_is_named_when_the_test_failed_for_it_too():
    """A map with a gap fails the test's own check first: the end names the tile
    all the same, and keeps the check's own words."""
    page = Page()
    with pytest.raises(AssertionError, match=f"the tile {NOT_RECORDED}") as failed:
        with photo_service(page, COOK_COUNTY) as photo:
            page.ask(autark_asks(photo.address, NOT_RECORDED))
            raise AssertionError("the map has a gap")
    assert str(failed.value.__context__) == "the map has a gap"


def test_a_test_that_fails_for_something_else_fails_with_its_own_words():
    page = Page()
    with pytest.raises(AssertionError, match="^the map credits no one$"):
        with photo_service(page, COOK_COUNTY) as photo:
            page.ask(autark_asks(photo.address, RECORDED))
            raise AssertionError("the map credits no one")


def test_no_other_host_is_reached_and_a_page_that_asks_one_fails_the_test():
    page, elsewhere = Page(), "https://tile.example.test/19/134528/194864.png"
    with pytest.raises(AssertionError, match=re.escape(elsewhere)):
        with photo_service(page, COOK_COUNTY) as photo:
            assert page.ask(elsewhere).status == 404
            assert photo.hosts == {"tile.example.test"} and photo.tiles == []


def test_a_service_that_is_down_answers_no_tile_of_the_photo_recorded_or_not():
    page = Page()
    with photo_service(page, COOK_COUNTY, answers=False) as photo:
        for tile_id in (RECORDED, NOT_RECORDED, RECORDED):
            assert page.ask(autark_asks(photo.address, tile_id)).status == "failed"
        assert photo.tiles == [RECORDED, NOT_RECORDED, RECORDED]


def test_a_service_that_is_down_is_asked_for_tiles_of_its_photo_alone():
    page = Page()
    with pytest.raises(AssertionError, match="7/32/47"):
        with photo_service(page, COOK_COUNTY, answers=False) as photo:
            page.ask(autark_asks(photo.address, "7/32/47"))


def test_a_map_still_on_the_page_after_the_block_reaches_no_service():
    page = Page()
    with photo_service(page, COOK_COUNTY) as photo:
        page.ask(autark_asks(photo.address, RECORDED))
    assert page.ask(autark_asks(photo.address, RECORDED)).status == "failed"
    assert page.ask("https://tile.example.test/1/1/1.png").status == "failed"
    assert (photo.tiles, photo.hosts, photo.problems) == ([RECORDED], {"gis.cookcountyil.gov"}, [])


#: A tile of a web map no test may ask for.
ELSEWHERE = "https://tile.example.test/19/134528/194864.png"


def test_a_page_with_no_photo_may_ask_the_stacks_host_alone_and_each_other_request_is_named():
    page = Page()
    with pytest.raises(AssertionError, match="hosts outside the test stack") as failed:
        with no_host_but_the_stacks(page):
            assert [page.ask(url).status for url in (ELSEWHERE, "https://fonts.example.test/one.woff2", ELSEWHERE)] == [
                "failed"] * 3
    assert str(failed.value).splitlines()[1:] == [ELSEWHERE, "https://fonts.example.test/one.woff2"], (
        "each address is named once, in the order it was asked for")


def test_a_page_with_no_photo_that_asks_no_other_host_passes_and_is_held_to_it_after_the_block():
    page = Page()
    with no_host_but_the_stacks(page):
        pass
    assert page.ask(ELSEWHERE).status == "failed", "a map still on the page reaches the network"


def test_a_page_with_no_photo_that_fails_a_check_too_keeps_the_checks_words():
    page = Page()
    with pytest.raises(AssertionError, match=re.escape(ELSEWHERE)) as failed:
        with no_host_but_the_stacks(page):
            page.ask(ELSEWHERE)
            raise AssertionError("the map draws nothing")
    assert str(failed.value.__context__) == "the map draws nothing"
    with pytest.raises(AssertionError, match="^the map draws nothing$"):
        with no_host_but_the_stacks(Page()):
            raise AssertionError("the map draws nothing")


@pytest.mark.parametrize("url, outside", [
    ("https://gis.cookcountyil.gov/imagery", True), ("http://localhost.example.test/", True),
    ("https://127.0.0.1.example.test/", True), ("http://example.test/?of=http://localhost:8080/", True),
    ("https://stack.example.test/", True), ("http://localhost:8080/dataflow/1", False), ("http://localhost", False),
    ("http://127.0.0.1:5002/api/projects", False), ("http://[::1]:5002/live", False),
])
def test_the_stacks_own_host_is_left_alone_and_every_other_is_not(url, outside, monkeypatch):
    monkeypatch.delenv("CURIO_E2E_HOST", raising=False)
    assert bool(_outside_the_stack().search(url)) is outside


def test_a_stack_on_a_host_of_its_own_is_left_alone_too(monkeypatch):
    monkeypatch.setenv("CURIO_E2E_HOST", "stack.example.test")
    assert not _outside_the_stack().search("http://stack.example.test:8080/dataflow/1")
    assert _outside_the_stack().search("https://gis.cookcountyil.gov/imagery")


def test_what_the_backend_asked_of_this_service_is_told_from_what_it_asked_of_others(monkeypatch):
    service = PhotoService(COOK_COUNTY)
    own = [f"{service.base}/exportImage?bbox=1", f"{service.base}?f=json"]
    asked = {"requests": ["https://data.example.test/api", own[0], PhotoService(USGS).base, own[1]]}
    monkeypatch.setattr(photos, "_get_json", lambda url: asked if url == (
        "http://localhost:5002/api/testing/discovery-requests") else {})
    assert service.asked_by_the_backend("http://localhost:5002") == own


# ---------------------------------------------------------------------------
# What a map shows
# ---------------------------------------------------------------------------

#: The size of the canvas of a map in a node of 600 by 480 pixels.
WIDE, HIGH = 555, 432
#: Where the middle four of the 16 recorded tiles of zoom 19 meet, by their
#: columns and rows, and in degrees.
CORNER = Tile(19, 134530, 194866)
#: The background of a map whose document sets no style, which shows where the
#: photo is clear.
BACKGROUND = (232, 239, 242)


def _corner() -> tuple[float, float]:
    west, _south, _east, north = CORNER.degrees
    return west, north


def _set_out(photo: PhotoService, zoom: int, columns: range, rows: range) -> Image.Image:
    """The recorded tiles of *columns* and *rows* side by side."""
    whole = Image.new("RGBA", (256 * len(columns), 256 * len(rows)))
    for x in columns:
        for y in rows:
            picture, _kind = photo.picture(Tile(zoom, x, y))
            whole.paste(Image.open(BytesIO(picture)).convert("RGBA"), (256 * (x - columns[0]), 256 * (y - rows[0])))
    return whole


@pytest.fixture(scope="module")
def county() -> PhotoService:
    return PhotoService(COOK_COUNTY)


@pytest.fixture(scope="module")
def block(county) -> np.ndarray:
    """What a camera on the middle of the 16 tiles shows at their zoom: a cut out
    of them side by side, a pixel of the photo to one of the canvas."""
    left, top = 512 - WIDE // 2, 512 - HIGH // 2
    whole = _set_out(county, 19, range(134528, 134532), range(194864, 194868)).convert("RGB")
    return np.asarray(whole.crop((left, top, left + WIDE, top + HIGH)), "int16")


@pytest.fixture(scope="module")
def whole_county(county) -> np.ndarray:
    """What a map of the whole photo shows, drawn by other means than the
    helper's: the 12 tiles of zoom 9 cut and scaled to the view, over the
    background."""
    columns, rows = MapView.framed(county.bounds, WIDE, HIGH).tiles(9)
    whole = Image.new("RGBA", (1024, 768), (*BACKGROUND, 255))
    whole.alpha_composite(_set_out(county, 9, range(129, 133), range(189, 192)))
    cut = ((columns[0] - 129) * 256, (rows[0] - 189) * 256, (columns[-1] - 129) * 256, (rows[-1] - 189) * 256)
    return np.asarray(whole.convert("RGB").resize((WIDE, HIGH), Image.Resampling.BILINEAR, box=cut), "int16")


def test_the_view_of_a_box_shows_all_of_it_with_8_percent_to_spare(county):
    view = MapView.framed(county.bounds, WIDE, HIGH)
    west, south, east, north = county.bounds
    corners = [tile_at(west, north, 24).metres, tile_at(east, south, 24).metres]
    (left, top), (right, bottom) = [view.pixel(corner[0], corner[3]) for corner in corners]
    # The county is higher than the canvas is, for its width: its height decides.
    assert bottom - top == pytest.approx(HIGH / 1.08, abs=0.1)
    assert (left + right, top + bottom) == (pytest.approx(WIDE, abs=0.1), pytest.approx(HIGH, abs=0.1))
    # On a canvas as high as this one is wide, its width does.
    narrow = MapView.framed(county.bounds, 100, HIGH)
    (left, _top), (right, _bottom) = [narrow.pixel(corner[0], corner[3]) for corner in corners]
    assert right - left == pytest.approx(100 / 1.08, abs=0.1)


def test_the_view_of_a_camera_has_its_center_in_the_middle_and_its_zooms_tiles_at_256_pixels():
    view = MapView.zoomed(_corner(), 19, WIDE, HIGH)
    west, south, east, north = CORNER.metres
    assert view.pixel(west, north) == (pytest.approx(WIDE / 2, abs=0.01), pytest.approx(HIGH / 2, abs=0.01))
    # A tile is a little less high, for a map's metres are not the tiles'.
    assert view.pixel(east, south) == (pytest.approx(WIDE / 2 + 256, abs=0.1), pytest.approx(HIGH / 2 + 255, abs=0.1))
    columns, rows = view.tiles(19)
    assert (len(columns), len(rows)) == (WIDE, HIGH)
    assert columns[WIDE // 2] == pytest.approx(134530, abs=0.01) and rows[HIGH // 2] == pytest.approx(194866, abs=0.01)
    assert np.all(np.diff(columns) > 0) and np.all(np.diff(rows) > 0)
    closer, _rows = MapView.zoomed(_corner(), 20, WIDE, HIGH).tiles(19)
    assert closer[-1] - closer[0] == pytest.approx((columns[-1] - columns[0]) / 2)


def test_the_view_a_map_has_now_is_read_from_where_its_camera_stands():
    """The page tells a camera's place from the map's origin, which can be
    anywhere: here the camera of a document, moved east and brought closer."""
    opened = MapView.zoomed(_corner(), 19, WIDE, HIGH)
    high = zoom_distance(19, {"crs": "EPSG:3395", "height": HIGH, "fovy": math.radians(45)})
    origin = [opened.x - 40, opened.y + 25]

    def standing(east: float, up: float) -> MapView:
        return MapView.standing({"eye": [40 + east, -25, up], "lookAt": [40 + east, -25, 0], "origin": origin}, WIDE, HIGH)

    now = standing(0, high)
    assert (now.x, now.y, now.metres) == pytest.approx((opened.x, opened.y, opened.metres))
    assert (now.width, now.height) == (WIDE, HIGH)
    west, north = CORNER.metres[0], CORNER.metres[3]
    x, y = standing(30, high / 2).pixel(west, north)
    assert (x, y) == (pytest.approx(WIDE / 2 - 30 / (opened.metres / 2), abs=0.01), pytest.approx(HIGH / 2, abs=0.01))


def test_a_zoom_puts_the_eye_over_as_much_ground_in_a_zone_of_utm():
    """A map draws in World Mercator, which stretches the ground at New York 1.32
    times, or in the zone of UTM of a raster in it, in meters. The same zoom
    shows the same ground, so in meters the eye stands that much nearer."""
    lens = {"height": HIGH, "fovy": math.radians(45)}
    in_meters = zoom_distance(15, {"crs": "EPSG:32618", **lens}, (586500, 4513500))
    assert zoom_distance(15, {"crs": "EPSG:3395", **lens}) / in_meters == pytest.approx(1 / math.cos(math.radians(40.77)), rel=2e-3)
    assert zoom_distance(15, {"crs": "EPSG:32618", **lens}) is None, "without the place looked at, the scale there is not known"


@pytest.mark.parametrize("zoom, north, why", [
    (17.5, 0, None),
    (16, 0, "a speck under 75% of it"),
    (19, 0, "cut by the canvas's edges on every side it fills"),
    (17.5, 40, "cut by the canvas's edges on every side it fills"),
], ids=["framed", "too far", "too close", "beside"])
def test_a_map_over_a_photo_is_framed_when_the_tiles_its_dataflow_reads_are(zoom, north, why):
    """The photo fills the canvas at any view, so the tiles' box tells: here the
    16 around the corner, under a camera *north* pixels north of it."""
    view = MapView.zoomed(_corner(), zoom, WIDE, HIGH)
    high = zoom_distance(zoom, {"crs": "EPSG:3395", "height": HIGH, "fovy": math.radians(45)})
    here = [0, north * view.metres]
    seen = {"eye": [*here, high], "lookAt": [*here, 0], "origin": [view.x, view.y]}
    tiles = [Tile(19, x, y) for x in range(134528, 134532) for y in range(194864, 194868)]
    told = _tiles_framing("the map", [seen], [WIDE, HIGH], tiles, min_span=AUTK_MAP_MIN_FRAMED_SPAN)
    assert told is None if why is None else why in (told or "")


def test_the_view_of_a_map_that_does_not_look_straight_down_is_refused():
    with pytest.raises(AssertionError, match="the map does not look straight down"):
        MapView.standing({"eye": [0, -100, 200], "lookAt": [0, 0, 0], "origin": [0, 0]}, WIDE, HIGH)


def test_a_canvas_that_shows_the_photo_is_alike(county, block, whole_county):
    """Both were drawn by other means than :meth:`PhotoService.seen`."""
    assert unlike_the_photo(block, county.seen(MapView.zoomed(_corner(), 19, WIDE, HIGH), 19), BACKGROUND) == []
    assert unlike_the_photo(whole_county, county.seen(MapView.framed(county.bounds, WIDE, HIGH), 9), BACKGROUND) == []


def _moved(canvas: np.ndarray, by: int, axis: int) -> np.ndarray:
    return np.roll(canvas, by, axis=axis)


@pytest.mark.parametrize("wrong", [
    lambda canvas: np.full_like(canvas, 1) * np.array(BACKGROUND, "int16"),
    lambda canvas: np.full_like(canvas, 1) * canvas.mean(axis=(0, 1)).astype("int16"),
    lambda canvas: _moved(canvas, 128, 1), lambda canvas: _moved(canvas, -128, 0),
    lambda canvas: canvas[::-1], lambda canvas: canvas[:, ::-1], lambda canvas: canvas[..., ::-1] // 2,
], ids=["nothing drawn", "one color", "half a tile east", "half a tile north", "upside down", "mirrored", "dark"])
@pytest.mark.parametrize("shown", ["block", "whole_county"])
def test_a_canvas_that_shows_anything_else_is_told(shown, wrong, county, request):
    canvas = request.getfixturevalue(shown)
    view, zoom = ((MapView.zoomed(_corner(), 19, WIDE, HIGH), 19) if shown == "block"
                  else (MapView.framed(county.bounds, WIDE, HIGH), 9))
    told = unlike_the_photo(wrong(canvas), county.seen(view, zoom), BACKGROUND)
    assert len(told) > 20, told
    assert re.fullmatch(r"cell \d+ across, \d+ down: \(\d+, \d+, \d+\), not \(\d+, \d+, \d+\)", told[0]), told[0]


def test_ground_the_photo_does_not_show_must_show_the_maps_background(county, whole_county):
    """A clear part of a tile that a map draws black is told, all around the
    county."""
    photo = county.seen(MapView.framed(county.bounds, WIDE, HIGH), 9)
    black = np.where(photo[..., 3:] == 0, 0, whole_county)
    assert len(unlike_the_photo(black, photo, BACKGROUND)) > 50


def test_what_a_layer_covers_is_left_out_and_nothing_else(county, block):
    photo = county.seen(MapView.zoomed(_corner(), 19, WIDE, HIGH), 19)
    canvas, covered = block.copy(), np.zeros((HIGH, WIDE), bool)
    covered[100:140, 200:260] = True
    canvas[covered] = (255, 0, 255)
    assert unlike_the_photo(canvas, photo, BACKGROUND)
    assert unlike_the_photo(canvas, photo, BACKGROUND, covered=covered) == []
    canvas[300:340, 200:260] = (255, 0, 255)
    assert unlike_the_photo(canvas, photo, BACKGROUND, covered=covered)


def test_a_canvas_of_another_size_than_the_view_is_refused(county, block):
    photo = county.seen(MapView.zoomed(_corner(), 19, WIDE, HIGH), 19)
    with pytest.raises(AssertionError, match="a canvas of"):
        unlike_the_photo(block[:-1], photo, BACKGROUND)
