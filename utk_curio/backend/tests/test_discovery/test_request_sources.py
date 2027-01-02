"""Request sources: a photo its service gives as Web Mercator map tiles.

A ``request`` source's manifest describes the request that asks for one tile
(``domain/request_form.py``). The ``request`` provider says where a tile is
asked for and which answers are one (``providers/request.py``), and adding the
photo writes the one row of its dataset (``application/service_acquire.py``).
Cook County's photo stands for any of them where one is enough, and what a
manifest alone decides is checked for every photo of the catalog.
Nothing here reaches a socket: the providers are given nothing to ask with,
the photos are added while no service answers, and their own tiles are those
``scripts/record_discovery_fixtures.py`` kept.
"""

from __future__ import annotations

import dataclasses
import errno
import importlib.util
import io
import json
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl, quote, urlsplit

import pytest

from utk_curio.backend.app.common import text_match
from utk_curio.backend.app.common.user_storage import users_base
from utk_curio.backend.app.datasets.domain.manifest import is_photo_of_tiles
from utk_curio.backend.app.discovery.application import bucket_mount_sources, service_acquire, source_checks
from utk_curio.backend.app.discovery.application import jobs as job_store
from utk_curio.backend.app.discovery.application.exec_collections import resolve_exec_collections
from utk_curio.backend.app.discovery.domain import manifest as M
from utk_curio.backend.app.discovery.domain import request_form
from utk_curio.backend.app.discovery.domain.errors import ProviderError, ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import ManifestError, load_source_manifest
from utk_curio.backend.app.discovery.infrastructure import media_dirs, ratelimit, storage, tile_store
from utk_curio.backend.app.discovery.infrastructure import transport as T
from utk_curio.backend.app.discovery.providers import build_service
from utk_curio.backend.app.discovery.providers import request as R
from utk_curio.backend.app.discovery.service import DiscoveryService
from utk_curio.backend.app.users.models import User
from utk_curio.backend.tests._support import tile_sources as S
from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, SHIPPED_ROOT, write_source
from utk_curio.backend.tests.test_discovery.test_acquire import CHICAGO, acquire, catalog_items, wait_for
from utk_curio.backend.tests.test_frontend.utils import declared_photo, tiles_read
from utk_curio.common.tile_grid import tile_at, tile_of_id
from utk_curio.sandbox.util.collections import make_collection_helpers, photo_of_tiles

SOURCE = "source.cookcounty.aerial-imagery-2025@1"
#: A tile in downtown Chicago, whose box was worked out by hand, in exact
#: decimals: in metres, 2 * 20037508.342789244 / 2**19 a side.
TILE = "19/134528/194864"
BOX = "-9754587.801641,5142606.825998,-9754511.364613,5142683.263027"
#: What Cook County's manifest asks for it.
TILE_URL = (
    "https://gis.cookcountyil.gov/imagery/rest/services/CookOrtho2025/ImageServer/exportImage"
    "?bbox=-9754587.801641%2C5142606.825998%2C-9754511.364613%2C5142683.263027&bboxSR=3857&imageSR=3857"
    "&size=256%2C256&bandIds=0%2C1%2C2&format=jpgpng&f=image"
)
#: What stands for that request.
DIGEST = "c5b8e418a3e7db917ad624cb11cffa519df743fab7f8b7d50044ddd6149af772"
#: What the WMS of ``tile_sources.GET_MAP`` is asked for it.
WMS_URL = (
    "https://maps.example.org/geoserver/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=ortho%3A2025&STYLES="
    "&CRS=EPSG%3A3857&BBOX=-9754587.801641%2C5142606.825998%2C-9754511.364613%2C5142683.263027"
    "&WIDTH=256&HEIGHT=256&FORMAT=image%2Fpng"
)
#: Every shipped source whose photo its service gives as tiles.
PHOTOS = sorted(
    path.parent.name for path in SHIPPED_ROOT.glob("*/manifest.json")
    if json.loads(path.read_text(encoding="utf-8"))["provider"]["type"] == "request"
)
RIO = "source.riodejaneiro.aerial-imagery-2024@1"
NEW_YORK = "source.newyorkstate.aerial-imagery@1"
NETHERLANDS = "source.netherlands.aerial-imagery-2026@1"
FRANCE = "source.france.aerial-imagery@1"
USGS = "source.usgs.imagery@1"
#: A tile of each photo and what its manifest asks for it, by the tile's sides,
#: worked out by hand as Cook County's, or by its numbers.
ASKED_AT = {
    SOURCE: (TILE, TILE_URL),
    RIO: (
        "19/199266/296424",
        "https://pgeo3.rio.rj.gov.br/arcgis/rest/services/Imagens/Mosaico_2024/ImageServer/exportImage"
        "?bbox=-4806207.464515%2C-2620337.766644%2C-4806131.027487%2C-2620261.329616&bboxSR=3857&imageSR=3857"
        "&size=256%2C256&format=jpgpng&f=image",
    ),
    NEW_YORK: (
        "19/154390/197064",
        "https://orthos.its.ny.gov/arcgis/rest/services/wms/Latest/MapServer/export"
        "?bbox=-8236395.545841%2C4974445.363771%2C-8236319.108813%2C4974521.800799&bboxSR=3857&imageSR=3857"
        "&size=256%2C256&format=jpg&f=image",
    ),
    NETHERLANDS: (
        "19/269270/172292",
        "https://service.pdok.nl/hwh/luchtfotorgb/wms/v1_0?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap"
        "&LAYERS=2026_orthoHR&STYLES=&CRS=EPSG%3A3857"
        "&BBOX=544690.26356%2C6867943.428451%2C544766.700588%2C6868019.86548"
        "&WIDTH=256&HEIGHT=256&FORMAT=image%2Fjpeg",
    ),
    FRANCE: (
        "19/265566/180376",
        "https://data.geopf.fr/wms-r/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap"
        "&LAYERS=ORTHOIMAGERY.ORTHOPHOTOS&STYLES=&CRS=EPSG%3A3857"
        "&BBOX=261567.510792%2C6250026.491794%2C261643.94782%2C6250102.928822"
        "&WIDTH=256&HEIGHT=256&FORMAT=image%2Fjpeg",
    ),
    USGS: (
        "16/18746/25072",
        "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/16/25072/18746",
    ),
}
#: What the corpus holds of each: how many tiles, and the coarser one it holds
#: with every tile under it, of the zoom nodes read the photo at.
HELD = {
    SOURCE: (57, "17/33632/48716"),
    RIO: (7, "18/99633/148212"),
    NEW_YORK: (7, "18/77195/98532"),
    NETHERLANDS: (7, "18/134635/86146"),
    FRANCE: (7, "18/132783/90188"),
    USGS: (6, "15/9373/12536"),
}
#: The county's image service's answer to a request it takes for a wrong one,
#: sent with a 200 and a picture's Content-Type.
OVER_ITS_LIMIT = (
    b'{"error":{"code":400,"extendedCode":-2147024809,"message":"Invalid or missing input parameters.",'
    b'"details":["The requested image exceeds the size limit."]}}'
)
ERROR_PAGE = (
    b"<html><head><title>Error</title></head><body><h1>Service unavailable</h1>"
    b"<p>The server is busy &amp; cannot answer.</p></body></html>"
)
SERVICE_EXCEPTION = (
    b'<?xml version="1.0" encoding="UTF-8"?><ServiceExceptionReport version="1.3.0" '
    b'xmlns="http://www.opengis.net/ogc"><ServiceException code="InvalidDimensionValue">'
    b"Image size out of range</ServiceException></ServiceExceptionReport>"
)
#: When the photo is added in these tests.
ADDED = 1_766_397_600  # 2025-12-22T10:00:00Z


def shipped(source: str):
    return load_source_manifest(SHIPPED_ROOT / source)


def cook():
    return shipped(SOURCE)


def written(folder: Path, raw: dict) -> Path:
    return write_source(folder, f"{raw['id']}@1", raw)


def read(folder: Path, raw: dict):
    """*raw* as its manifest's check reads it."""
    return load_source_manifest(written(folder, raw))


def refused(folder: Path, raw: dict) -> str:
    """What the manifest's check says of *raw*, which it must refuse."""
    with pytest.raises(ManifestError) as caught:
        read(folder, raw)
    return str(caught.value)


def provider_of(manifest) -> R.RequestService:
    """The provider of *manifest*, with a transport that can ask nothing."""
    return build_service(manifest, object())


def address_of(manifest, tile_id: str) -> str:
    """Where *manifest*'s one photo is asked for the tile *tile_id*."""
    [photo] = manifest.resources
    return provider_of(manifest).tile_address(photo, tile_of_id(tile_id))


def map_address_of(manifest) -> str:
    """The address a map gets for *manifest*'s one photo."""
    [photo] = manifest.resources
    return provider_of(manifest).map_address(photo)


def picture(width: int = 256, height: int | None = None, *, form: str = "JPEG") -> bytes:
    """A picture of that many pixels, all of one color."""
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (width, height or width), (96, 120, 84)).save(out, format=form)
    return out.getvalue()


# ── where a tile is asked for ──────────────────────────────────────────────


class TestTheAddressOfATile:
    def test_a_tile_of_cook_countys_photo_is_asked_for_here(self):
        assert address_of(cook(), TILE) == TILE_URL
        assert parse_qsl(urlsplit(TILE_URL).query, keep_blank_values=True) == [
            ("bbox", BOX), ("bboxSR", "3857"), ("imageSR", "3857"), ("size", "256,256"), ("bandIds", "0,1,2"),
            ("format", "jpgpng"), ("f", "image"),
        ]

    @pytest.mark.parametrize("source", PHOTOS)
    def test_a_tile_of_every_photo_of_the_catalog_is_asked_for_here(self, source):
        tile_id, url = ASKED_AT[source]
        assert address_of(shipped(source), tile_id) == url

    @pytest.mark.parametrize("name, path", [
        ("a ready tile service", "tile/19/194864/134528"),
        # 2**19 rows, counted from the other side: 524288 - 1 - 194864.
        ("rows counted from the south", "19/134528/329423"),
        ("a name with an extension", "19/134528/194864.png"),
        ("a box in the path", f"export/{BOX}"),
    ])
    def test_a_service_whose_path_says_which_tile_is_asked_with_no_query(self, tmp_path, name, path):
        assert address_of(read(tmp_path, S.TAKEN[name]), TILE) == f"https://maps.example.org/geoserver/{path}"

    def test_a_wms_is_asked_this_getmap(self, tmp_path):
        assert address_of(read(tmp_path, S.TAKEN["a WMS"]), TILE) == WMS_URL

    def test_a_tile_of_512_pixels_is_asked_for_at_that_size(self, tmp_path):
        url = address_of(read(tmp_path, S.TAKEN["tiles of 512 pixels"]), TILE)
        assert url == WMS_URL.replace("WIDTH=256&HEIGHT=256", "WIDTH=512&HEIGHT=512") != WMS_URL

    def test_with_no_path_the_request_goes_to_the_base_itself(self, tmp_path):
        url = address_of(read(tmp_path, S.TAKEN["no path"]), TILE)
        assert url == WMS_URL.replace("/geoserver/wms?", "/geoserver?") != WMS_URL

    @pytest.mark.parametrize("tile_id, box", [
        # A side on the equator or the prime meridian is 0, never -0.
        ("1/1/0", "0,0,20037508.342789,20037508.342789"),
        ("1/0/1", "-20037508.342789,-20037508.342789,0,0"),
        # A side whose last decimals are zeros is written without them.
        ("17/33535/48749", "-9784245.368616,5132287.82718,-9783939.620503,5132593.575293"),
    ])
    def test_a_box_is_written_in_plain_decimals(self, tile_id, box):
        assert dict(parse_qsl(urlsplit(address_of(cook(), tile_id)).query))["bbox"] == box

    def test_the_manifests_own_text_is_percent_encoded(self, tmp_path):
        manifest = read(tmp_path, S.photo_source(S.a_request(query={**S.GET_MAP, "LAYERS": "Orto 2025/ç&x=1+2%"})))
        assert "&LAYERS=Orto%202025%2F%C3%A7%26x%3D1%2B2%25&STYLES=&" in address_of(manifest, TILE)


class TestTheAddressOfAMap:
    """A map is given one address, whose placeholders it fills itself for each
    tile. Filled as Autark fills them (``tile_sources.autark_asks``), it asks
    the service for the very tile a node's download asks for."""

    @pytest.mark.parametrize("source", PHOTOS)
    def test_every_photo_of_the_catalog_is_asked_for_the_tile_a_node_asks_for(self, source):
        self._asks_for_the_same_tiles(shipped(source))

    @pytest.mark.parametrize("name", list(S.TAKEN))
    def test_so_is_any_service_a_manifest_can_describe(self, tmp_path, name):
        self._asks_for_the_same_tiles(read(tmp_path, S.TAKEN[name]))

    @staticmethod
    def _asks_for_the_same_tiles(manifest) -> None:
        """For the tiles under the corners and the middle of each photo of
        *manifest*, at its coarsest and its finest zoom, the one halfway and
        the one nodes read it at."""
        provider = provider_of(manifest)
        for photo in manifest.resources:
            asked, tile = provider.map_address(photo), photo.request.tile
            west, south, east, north = tile.bounds
            places = [(west, south), (west, north), (east, south), (east, north), ((west + east) / 2, (south + north) / 2)]
            zooms = {tile.min_zoom, (tile.min_zoom + tile.max_zoom) // 2, tile.zoom, tile.max_zoom}
            for one in {tile_at(*place, zoom) for place in places for zoom in zooms}:
                by_a_map, by_a_node = S.autark_asks(asked, one.tile_id), provider.tile_address(photo, one)
                assert S.asks_alike(by_a_map, by_a_node), f"{one.tile_id}: {by_a_map} is not {by_a_node}"

    @pytest.mark.parametrize("name", ["a WMS", "a ready tile service", "rows counted from the south"])
    def test_a_neighbors_address_is_told_from_it(self, tmp_path, name):
        """The comparison the two tests above make can fail."""
        manifest = read(tmp_path, S.TAKEN[name])
        asked = map_address_of(manifest)
        assert S.asks_alike(S.autark_asks(asked, TILE), address_of(manifest, TILE))
        for neighbor in ("19/134529/194864", "19/134528/194865", "18/67264/97432"):
            assert not S.asks_alike(S.autark_asks(asked, neighbor), address_of(manifest, TILE))

    def test_cook_countys_is_this_one(self):
        assert map_address_of(cook()) == (
            "https://gis.cookcountyil.gov/imagery/rest/services/CookOrtho2025/ImageServer/exportImage"
            "?bbox={bbox-epsg-3857}&bboxSR=3857&imageSR=3857&size=256%2C256&bandIds=0%2C1%2C2&format=jpgpng&f=image"
        )

    @pytest.mark.parametrize("name, asked", [
        ("a ready tile service", "/tile/{z}/{y}/{x}"),
        ("rows counted from the south", "/{z}/{x}/{reverseY}"),
        ("a name with an extension", "/{z}/{x}/{y}.png"),
        ("a tile's numbers in the query", "/tiles?z={z}&col={x}&row={y}"),
        ("a tile's numbers in the path and the query", "/{z}/{x}?row={reverseY}"),
        ("a box in the path", "/export/{bbox-epsg-3857}"),
    ])
    def test_a_map_finds_its_own_placeholders_where_a_tiles_numbers_go(self, tmp_path, name, asked):
        assert map_address_of(read(tmp_path, S.TAKEN[name])) == f"https://maps.example.org/geoserver{asked}"

    @pytest.mark.parametrize("name, asked", [
        ("a WMS", "&BBOX={bbox-epsg-3857}&WIDTH=256&HEIGHT=256&FORMAT=image%2Fpng"),
        ("a box with more after it", "&BBOX={bbox-epsg-3857}%2CEPSG%3A3857&"),
        ("a box inside a longer text", "&BBOX=box%28{bbox-epsg-3857}%29%20%26%20more%2C%20100%25&"),
        ("a box and the tile's numbers", "&TILE={z}%2F{x}%2F{y}"),
        ("text an address must encode", "&LAYERS=Orto%202025%2F%C3%A7%26x%3D1%2B2%25%23%3F&STYLES={z}%20of%20256&"),
        ("text an address must encode", "&dim%3Atime=2025-06"),
        ("tiles of 512 pixels", "&WIDTH=512&HEIGHT=512&"),
    ])
    def test_all_other_text_of_a_value_is_encoded_and_a_size_is_its_number(self, tmp_path, name, asked):
        """Text beside a placeholder too. The placeholder is not: a map would
        not find it."""
        assert asked in map_address_of(read(tmp_path, S.TAKEN[name]))


class TestTheAddressStaysOnTheBase:
    """A path that leaves the base is refused as the manifest loads
    (``tile_sources.REFUSED`` holds those), and again as an address is made."""

    def test_a_path_that_leaves_the_base_is_refused_before_a_tile_is_asked_for(self):
        with pytest.raises(ResourceNotFound, match="a URL outside its own site"):
            provider_of(cook()).tile_address(self._away(), tile_of_id(TILE))

    def test_no_map_is_given_an_address_off_the_base(self):
        with pytest.raises(ResourceNotFound, match="a URL outside its own site"):
            provider_of(cook()).map_address(self._away())

    @staticmethod
    def _away():
        """Cook County's photo, asked for at a path that leaves its service."""
        photo = cook().resource("photo")
        return dataclasses.replace(photo, request=dataclasses.replace(photo.request, path="../../Other/ImageServer/x"))


class TestTheDigestOfARequest:
    """It names the folder a source's tiles are kept in: the same as long as
    the source asks for the same pictures, and another once it does not."""

    def test_cook_countys_is_this_one(self):
        """Another digest for this same request would have the county asked
        again for every tile that is here."""
        manifest = cook()
        assert request_form.request_digest(manifest.provider.base_url, manifest.resource("photo").request) == DIGEST

    @pytest.mark.parametrize("other", [
        S.photo_source(provider={"type": "request", "baseUrl": "https://maps.example.org/geoserver2"}),
        S.photo_source(S.a_request(path="wms2")),
        S.photo_source(S.a_request(query={**S.GET_MAP, "LAYERS": "ortho:2024"})),
        S.photo_source(S.a_request(query=dict(reversed(S.GET_MAP.items())))),
        S.photo_source(S.a_request(tile=S.a_tile(size=512))),
    ], ids=["the base", "the path", "a parameter", "the order of the parameters", "the size of a tile"])
    def test_another_request_has_another(self, tmp_path, other):
        assert self._digest(tmp_path / "other", other) != self._digest(tmp_path / "one", S.photo_source())

    def test_the_photos_zooms_and_bounds_change_nothing(self, tmp_path):
        other = S.photo_source(S.a_request(tile=S.a_tile(zoom=17, minZoom=9, maxZoom=20, bounds=[-88, 41, -87, 42])))
        assert self._digest(tmp_path / "other", other) == self._digest(tmp_path / "one", S.photo_source())

    @staticmethod
    def _digest(folder: Path, raw: dict) -> str:
        manifest = read(folder, raw)
        return request_form.request_digest(manifest.provider.base_url, manifest.resource("photo").request)


class TestThePictureOfThePhoto:
    @pytest.mark.parametrize("zooms, tile_id", [
        # The middle of the bounds is -87.73, 41.835.
        ({"zoom": 18, "minZoom": 10}, "13/2099/3046"),
        # Whatever zoom nodes read the photo at.
        ({"zoom": 11, "minZoom": 10}, "13/2099/3046"),
        # Never coarser than the coarsest there is, nor finer than the finest.
        ({"zoom": 18, "minZoom": 14}, "14/4199/6092"),
        ({"zoom": 18, "minZoom": 18}, "18/67188/97473"),
        ({"zoom": 10, "minZoom": 10, "maxZoom": 12}, "12/1049/1523"),
        ({"zoom": 0, "minZoom": 0, "maxZoom": 0}, "0/0/0"),
    ])
    def test_it_is_the_tile_under_the_middle_at_zoom_13_or_the_nearest_there_is(self, tmp_path, zooms, tile_id):
        manifest = read(tmp_path, S.photo_source(S.a_request(tile=S.a_tile(**zooms))))
        assert request_form.picture_tile(manifest.resource("photo").request.tile) == tile_of_id(tile_id)


# ── which answers are a tile ───────────────────────────────────────────────


class TestWhatATileIs:
    @pytest.mark.parametrize("size", [256, 512])
    @pytest.mark.parametrize("form, extension", [("JPEG", "jpg"), ("PNG", "png")])
    def test_a_jpeg_or_a_png_of_the_tiles_size_is_one(self, form, extension, size):
        assert R.check_tile(picture(size, form=form), size=size, source="Example") == extension

    @pytest.mark.parametrize("answer, words", [
        pytest.param(
            OVER_ITS_LIMIT, "Invalid or missing input parameters. The requested image exceeds the size limit.",
            id="a JSON error sent with a 200",
        ),
        pytest.param(
            ERROR_PAGE, "Error Service unavailable The server is busy & cannot answer.", id="an error page",
        ),
        pytest.param(SERVICE_EXCEPTION, "Image size out of range", id="a WMS's exception"),
        pytest.param(b"Too many requests", "Too many requests", id="plain text"),
        pytest.param(b"\x00\x01\x02\x03" * 64, "its answer is no JPEG or PNG", id="bytes that are no text"),
        pytest.param(b"", "its answer is empty", id="nothing"),
        pytest.param(picture(form="GIF"), "its answer is no JPEG or PNG", id="a GIF"),
        pytest.param(picture(form="TIFF"), "its answer is no JPEG or PNG", id="a TIFF"),
        pytest.param(picture(512), "its picture is 512 by 512 pixels, not 256 by 256", id="a larger JPEG"),
        pytest.param(
            picture(256, 255, form="PNG"), "its picture is 256 by 255 pixels, not 256 by 256", id="a PNG a row short",
        ),
        pytest.param(b"\xff\xd8\xff\xe0", "its picture's header gives no size", id="a JPEG cut before its size"),
        pytest.param(b"\x89PNG\r\n\x1a\n", "its picture's header gives no size", id="a PNG cut before its size"),
    ])
    def test_any_other_answer_is_refused_and_the_source_named(self, answer, words):
        with pytest.raises(ProviderError) as caught:
            R.check_tile(answer, size=256, source="Cook County Aerial Imagery 2025")
        assert str(caught.value) == f"Cook County Aerial Imagery 2025 did not send a map tile: {words}"

    @pytest.mark.parametrize("size, most", [(256, 262_144), (512, 1_048_576)])
    def test_it_takes_at_most_4_bytes_a_pixel(self, size, most):
        png = picture(size, form="PNG")
        assert R.check_tile(png.ljust(most, b"\0"), size=size, source="Example") == "png"
        with pytest.raises(ProviderError) as caught:
            R.check_tile(png.ljust(most + 1, b"\0"), size=size, source="Example")
        assert str(caught.value) == (
            f"Example did not send a map tile: its picture takes {most + 1:,} bytes, more than the {most:,} "
            "a tile may take"
        )

    def test_its_header_says_so_and_nothing_is_decoded(self):
        """A picture that no decoder reads past its header is taken."""
        from PIL import Image

        headed = picture(form="PNG")[:33] + b"and no pixels"  # its signature and its header chunk, whole
        with pytest.raises((OSError, SyntaxError)):
            Image.open(io.BytesIO(headed)).load()
        assert R.check_tile(headed, size=256, source="Example") == "png"

    def test_only_the_first_bytes_of_a_long_answer_are_read_for_its_words(self):
        with pytest.raises(ProviderError) as caught:
            R.check_tile(b" " * R.HEAD_BYTES + b"said too late", size=256, source="Example")
        assert str(caught.value) == "Example did not send a map tile: its answer is no JPEG or PNG"

    @pytest.mark.parametrize("head, words", [
        (OVER_ITS_LIMIT, "Invalid or missing input parameters. The requested image exceeds the size limit."),
        (b'{"error":{"code":499,"message":"Token Required","details":[]}}', "Token Required"),
        (b'{"error": "No such layer"}', "No such layer"),
        (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", ""),
        (b"x" * 1000, "x" * (R.WORDS_CHARS - 1) + "…"),
        (
            b'<!DOCTYPE html><html><head><title>503</title><style type="text/css">body { color: #333; }</style>'
            b"<SCRIPT>window.retry = function () { location.reload(); };</SCRIPT></head>"
            b"<body><h1>Service Unavailable</h1><p>Try again later.</p></body></html>",
            "503 Service Unavailable Try again later.",
        ),
        # The first bytes read stop inside a style sheet.
        (b"<html><head><title>Busy</title><style>" + b"p { margin: 0; } " * 100, "Busy"),
    ])
    def test_the_words_of_an_answer_that_is_no_tile(self, head, words):
        assert R.service_words(head) == words

    @pytest.mark.parametrize("opening", [b"<", b"<style"])
    def test_a_page_whose_tags_never_close_is_read_at_once(self, opening):
        """In a few milliseconds of this thread's own time, whatever else runs."""
        page = opening * (R.HEAD_BYTES // len(opening))
        started = time.thread_time()
        assert R.service_words(page) == page[:R.WORDS_CHARS - 1].decode() + "…"

        assert time.thread_time() - started < 0.1


@pytest.fixture()
def recorder():
    """``scripts/record_discovery_fixtures.py``, which kept the tiles of each
    photo that the corpus holds."""
    path = SHIPPED_ROOT.parent / "scripts" / "record_discovery_fixtures.py"
    spec = importlib.util.spec_from_file_location("_scripts_record_discovery_fixtures", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def recorded(tile_id: str, source: str = SOURCE) -> bytes:
    """What the service of *source*'s photo answered when it was asked for *tile_id*."""
    answer = []
    T.FixtureDiscoveryTransport(FIXTURES).download(
        address_of(shipped(source), tile_id), answer.append, max_bytes=R.MAX_BYTES_A_PIXEL * 256 * 256,
    )
    return b"".join(answer)


class TestTheRecordedTiles:
    def test_every_photo_of_the_catalog_has_some(self, recorder):
        assert sorted(HELD) == sorted(recorder.TILE_PLAN) == PHOTOS

    @pytest.mark.parametrize("source", HELD)
    def test_each_comes_back_by_its_address_and_is_a_tile(self, recorder, source):
        index = json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
        how_many, _whole = HELD[source]
        assert len(recorder.tile_urls(source, "tiles")) == how_many
        for url, tile in recorder.tile_urls(source).items():
            extension = R.check_tile(recorded(tile.tile_id, source), size=256, source="Example")
            assert index[url]["member"] == f"{tile.file_id}.{extension}"

    @pytest.mark.parametrize("source", HELD)
    def test_the_corpus_holds_those_and_no_other(self, recorder, source):
        """Each in the one set that names it, whose zip holds no other and has a
        limit of its own."""
        base, folder = shipped(source).provider.base_url, FIXTURES / recorder.TILE_PLAN[source]["slug"]
        index = json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
        its_own = {url: entry for url, entry in index.items() if url.startswith(base)}
        sets = {name: recorder.tile_urls(source, name) for name in recorder.tile_sets(source)}
        assert {name: len(urls) for name, urls in sets.items()} == {
            name: len(tiles) for name, tiles in recorder.tile_sets(source).items()}
        assert sum(map(len, sets.values())) == len(its_own), "a tile is in two sets, or in none"
        assert {url: entry["file"] for url, entry in its_own.items()} == {
            url: f"{folder.name}/{name}.zip" for name, urls in sets.items() for url in urls}
        assert sorted(path.stem for path in folder.glob("*.zip")) == sorted(sets)
        for name, urls in sets.items():
            with zipfile.ZipFile(folder / f"{name}.zip") as kept:
                assert sorted(kept.namelist()) == sorted(its_own[url]["member"] for url in urls)
            assert (folder / f"{name}.zip").stat().st_size < 1_000_000

    def test_one_that_was_not_recorded_is_a_loud_miss(self):
        with pytest.raises(T.FixtureMissing, match="no recorded response for"):
            recorded("19/134536/194864")

    @pytest.mark.parametrize("source", HELD)
    def test_they_lie_where_their_numbers_say(self, source):
        """The tiles under one coarser tile, 16 of Cook County's and 4 of each
        other photo's, set out by their columns to the east and their rows to
        the south and made as many times smaller, show what that one tile
        shows. Set out any other way they show something else."""
        import numpy as np
        from PIL import Image

        def shown(tile_id):
            return Image.open(io.BytesIO(recorded(tile_id, source))).convert("L")

        [photo] = shipped(source).resources
        zoom, whole = photo.request.tile.zoom, tile_of_id(HELD[source][1])
        side = 2 ** (zoom - whole.z)
        fine = {
            (column, row): shown(f"{zoom}/{side * whole.x + column}/{side * whole.y + row}")
            for column in range(side) for row in range(side)
        }
        coarse = np.asarray(shown(whole.tile_id), dtype=float).ravel()

        def alike(place) -> float:
            mosaic = Image.new("L", (256 * side, 256 * side))
            for (column, row), tile in fine.items():
                x, y = place(column, row)
                mosaic.paste(tile, (256 * x, 256 * y))
            small = np.asarray(mosaic.resize((256, 256), Image.Resampling.BOX), dtype=float)
            return np.corrcoef(small.ravel(), coarse)[0, 1]

        assert alike(lambda column, row: (column, row)) > 0.9
        assert alike(lambda column, row: (column, side - 1 - row)) < 0.5
        assert alike(lambda column, row: (side - 1 - column, row)) < 0.5
        # Rows taken for columns leave one diagonal's tiles in their place: 4 of 16, but 2 of 4.
        assert alike(lambda column, row: (row, column)) < (0.5 if side == 4 else 0.8)

    @pytest.mark.parametrize("source", PHOTOS)
    def test_the_picture_of_every_photo_shows_ground(self, source):
        """Where nothing was photographed it would be clear, or of one color."""
        from PIL import Image

        [photo] = shipped(source).resources
        picture = Image.open(io.BytesIO(recorded(request_form.picture_tile(photo.request.tile).tile_id, source)))
        assert picture.convert("RGBA").getchannel("A").getextrema() == (255, 255)
        darkest, lightest = picture.convert("L").getextrema()
        assert lightest - darkest > 100

    def test_off_the_county_its_service_sends_a_transparent_png(self):
        """Inside the photo's bounds, which are a box, there are tiles with
        nothing photographed. They are tiles too."""
        from PIL import Image

        blank = Image.open(io.BytesIO(recorded("19/133620/195659")))
        assert (blank.format, blank.mode, blank.size) == ("PNG", "RGBA", (256, 256))
        assert blank.getchannel("A").getextrema() == (0, 0)

    @pytest.mark.parametrize("source, tile_id, shade", [
        (RIO, "19/199229/296720", 255),
        (NEW_YORK, "19/150732/195600", 253),
        (NETHERLANDS, "19/268551/175288", 255),
        (FRANCE, "19/263600/195015", 255),
    ])
    def test_off_these_photos_their_services_send_a_jpeg_of_one_color(self, source, tile_id, shade):
        """Inside their bounds too, and tiles too."""
        from PIL import Image

        blank = Image.open(io.BytesIO(recorded(tile_id, source)))
        assert (blank.format, blank.mode, blank.size) == ("JPEG", "RGB", (256, 256))
        assert blank.getextrema() == ((shade, shade),) * 3


class TestTheTilesThatComeWithCurio:
    """The zips in the folders of the photos' sources, whose tiles no run
    downloads."""

    def test_each_photo_whose_plan_ships_some_has_one_zip_and_no_other_source_has_any(self, recorder):
        ships = sorted(source for source, plan in recorder.TILE_PLAN.items() if plan.get("ships"))
        assert ships and sorted(path.parts[-3] for path in SHIPPED_ROOT.glob("*/tiles/*")) == ships

    @pytest.mark.parametrize("path", sorted(SHIPPED_ROOT.glob("*/tiles/*")), ids=lambda path: path.parts[-3])
    def test_a_zip_holds_what_the_nodes_of_its_dataflows_read_of_the_photo_its_source_has_now(self, recorder, path):
        """Each a tile, under its name in the store, and the same one as the
        corpus's where that has it too."""
        source, index = path.parts[-3], json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
        manifest, plan = shipped(source), recorder.TILE_PLAN[source]
        photo = manifest.resource(plan["resource"])
        digest = request_form.request_digest(manifest.provider.base_url, photo.request)
        assert path == tile_store.shipped_zip(SHIPPED_ROOT / source, digest)

        read = set()
        for name in plan["ships"]:
            spec = json.loads((SHIPPED_ROOT.parent / "docs" / "examples" / name).read_text(encoding="utf-8"))
            _dataset, its_source, its_photo = declared_photo(spec)
            assert (its_source.dir_name, its_photo.id) == (source, photo.id)
            read |= set(tiles_read(spec))
        with zipfile.ZipFile(path) as kept:
            held = {name: kept.read(name) for name in kept.namelist()}
        size = photo.request.tile.size
        assert sorted(held) == sorted(
            f"{name.partition('.')[0]}.{R.check_tile(data, size=size, source=source)}" for name, data in held.items())
        assert {name.partition(".")[0] for name in held} == {tile.file_id for tile in read} and len(held) == len(read)
        in_both = [tile for url, tile in recorder.by_url(source, read).items() if url in index]
        assert in_both
        for tile in in_both:
            assert recorded(tile.tile_id, source) in (held.get(f"{tile.file_id}.jpg"), held.get(f"{tile.file_id}.png"))


class TestTheRecorder:
    """It asks a county's service for each planned tile once, and gently."""

    @pytest.fixture()
    def service(self, recorder, tmp_path, monkeypatch) -> SimpleNamespace:
        """A stand-in for the county's: what the recorder does, in order, each
        address it asks and each wait, and the asks answered with an error."""
        said = SimpleNamespace(done=[], errors=0)

        class Transport:
            def download(self, url, sink, *, max_bytes):
                said.done.append(url)
                sink(OVER_ITS_LIMIT if len(said.done) == said.errors else picture())

        monkeypatch.setattr(recorder, "FIXTURES", tmp_path)
        monkeypatch.setattr(recorder, "SHIPPED_TILES", tmp_path / "discovery")
        monkeypatch.setattr(recorder, "HttpDiscoveryTransport", Transport)
        monkeypatch.setattr(recorder, "time", SimpleNamespace(sleep=said.done.append))
        return said

    @staticmethod
    def shipped_alone(recorder) -> list[str]:
        """The addresses of the county's tiles that come with Curio and no set
        of the corpus holds."""
        planned = recorder.tile_urls(SOURCE)
        return [url for url in recorder.by_url(SOURCE, recorder.shipped_tiles(SOURCE)) if url not in planned]

    def test_it_asks_for_one_at_a_time_and_a_second_apart(self, recorder, service, tmp_path):
        index = {}
        recorder.record_tiles("cookcounty", index)
        planned, more = list(recorder.tile_urls(SOURCE)), self.shipped_alone(recorder)
        assert (len(planned), len(more)) == (57, 1196)
        assert (service.done[::2], list(index)) == (planned + more, planned)
        assert service.done[1::2] == [1] * 1252
        with zipfile.ZipFile(tmp_path / "cookcounty" / "tiles.zip") as kept:
            assert {kept.read(entry["member"]) for entry in index.values()} == {picture()}

    def test_it_stops_at_the_first_answer_that_is_no_tile_and_keeps_those_before_it(
        self, recorder, service, tmp_path, capsys,
    ):
        service.errors = 5  # the third ask, after two waits
        index = {}
        recorder.record_tiles("cookcounty", index)
        planned = list(recorder.tile_urls(SOURCE))
        assert (service.done, list(index)) == ([planned[0], 1, planned[1], 1, planned[2]], planned[:2])
        assert "no tile asked for after it" in capsys.readouterr().out
        assert not (tmp_path / "discovery").exists(), "it went on to the tiles that come with Curio"
        # A later run goes on from there, and one after it has nothing to ask.
        service.done.clear()
        service.errors = 0
        recorder.record_tiles("cookcounty", index)
        assert (service.done[::2], list(index)) == (planned[2:] + self.shipped_alone(recorder), planned)
        service.done.clear()
        recorder.record_tiles("cookcounty", index)
        assert service.done == []

    def test_a_set_that_a_file_lists_is_kept_in_a_zip_of_its_own(self, recorder, service, tmp_path):
        """After the others, at their pace, and not at all once one is refused."""
        folder = tmp_path / "cookcounty"
        folder.mkdir()
        (folder / "harbor.json").write_text('["15/8409/12178", "15/8409/12179"]', encoding="utf-8")
        first, harbor = (list(recorder.tile_urls(SOURCE, name)) for name in ("tiles", "harbor"))
        assert list(recorder.tile_urls(SOURCE)) == first + harbor
        service.errors = 2 * len(first) - 1  # the last ask of the first set
        recorder.record_tiles("cookcounty", {})
        assert service.done[-1] == first[-1]
        assert not (folder / "harbor.zip").exists()

        service.done.clear()
        service.errors = 0
        index = {}
        recorder.record_tiles("cookcounty", index)
        assert service.done[:5] == [first[-1], 1, harbor[0], 1, harbor[1]]
        assert service.done[6::2] == self.shipped_alone(recorder), "those that come with Curio are not last"
        assert [index[url]["file"] for url in harbor] == ["cookcounty/harbor.zip"] * 2
        with zipfile.ZipFile(folder / "harbor.zip") as kept:
            assert kept.namelist() == [index[url]["member"] for url in harbor]

    def test_it_never_asks_for_a_tile_the_corpus_holds(self, recorder, service, tmp_path):
        """By a run that records every source either: each photo's are kept, in
        every set of them, and so are those that come with Curio."""
        kept = {tmp_path / plan["slug"] / path.name: path.read_bytes() for plan in recorder.TILE_PLAN.values()
                for path in (FIXTURES / plan["slug"]).iterdir()}
        kept |= {tmp_path / "discovery" / path.relative_to(SHIPPED_ROOT): path.read_bytes()
                 for path in SHIPPED_ROOT.glob("*/tiles/*")}
        for path, data in kept.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        index = {}
        recorder.record_tiles(None, index)
        assert service.done == []
        for path, data in kept.items():
            assert path.read_bytes() == data
        assert set(tmp_path.rglob("*.zip")) == {path for path in kept if path.suffix == ".zip"}
        committed = json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
        assert index == {url: committed[url] for source in PHOTOS for url in recorder.tile_urls(source)}

    def test_a_tile_that_comes_with_curio_and_the_corpus_holds_is_the_corpuss_and_not_asked_for(
        self, recorder, service, tmp_path,
    ):
        """The others are asked for once and are in no index, since none is an
        answer of the corpus. The zip has them in the order they are read."""
        folder, index = tmp_path / "cookcounty", {}
        folder.mkdir()
        (folder / "tiles.zip").write_bytes((FIXTURES / "cookcounty" / "tiles.zip").read_bytes())
        recorder.record_tiles("cookcounty", index)
        assert service.done[::2] == self.shipped_alone(recorder)
        assert list(index) == list(recorder.tile_urls(SOURCE))

        [path] = (tmp_path / "discovery").rglob("*.zip")
        assert path.relative_to(tmp_path / "discovery") == Path(SOURCE, "tiles", f"{DIGEST}.zip")
        corpus = {entry["member"] for entry in index.values()}
        with zipfile.ZipFile(path) as kept, zipfile.ZipFile(folder / "tiles.zip") as had:
            names = kept.namelist()
            assert names == [f"{tile.file_id}.jpg" for tile in recorder.shipped_tiles(SOURCE)]
            assert len(corpus & set(names)) == 20
            for name in names:
                assert kept.read(name) == (had.read(name) if name in corpus else picture())


class TestTheMonitor:
    def test_it_is_off_the_monitor(self):
        """The provider has no ``check``, so nothing asks its service on its
        own: of the catalog's photos and this portal, only the portal is
        checked."""
        assert getattr(R.RequestService, "check", None) is None
        portal = shipped(CHICAGO)
        items = source_checks.roster([*map(shipped, PHOTOS), portal], {}).items
        assert [item.host for item in items] == [urlsplit(portal.provider.base_url).hostname]


# ── the manifest's check ───────────────────────────────────────────────────


class TestTheManifestsCheck:
    @pytest.mark.parametrize("name", list(S.TAKEN))
    def test_a_manifest_is_written_back_as_it_was_read(self, tmp_path, name):
        manifest = read(tmp_path / "read", S.TAKEN[name])
        wrote = M.build_manifest_dict(manifest)
        assert wrote["resources"][0]["request"] == S.TAKEN[name]["resources"][0]["request"]
        assert read(tmp_path / "wrote", wrote) == manifest

    @pytest.mark.parametrize("name", list(S.REFUSED))
    def test_a_manifest_that_is_wrong_is_refused_and_told_what_is(self, tmp_path, name):
        raw, words = S.REFUSED[name]
        assert words in refused(tmp_path, raw)

    def test_a_request_on_another_providers_resource_is_refused(self, tmp_path):
        raw = json.loads((SHIPPED_ROOT / "source.google.street-view@1" / "manifest.json").read_text(encoding="utf-8"))
        raw["resources"][0]["request"] = S.a_request()
        assert "request only applies to a request source" in refused(tmp_path, raw)


class TestHowAPhotoIsCredited:
    def test_each_photo_of_the_catalog_in_its_publishers_own_words(self):
        credited = {
            SOURCE: "Cook County GIS 2025 Imagery",
            RIO: "Instituto Pereira Passos, PCRJ (CC BY 4.0)",
            NEW_YORK: "NYS ITS Geospatial Services",
            FRANCE: "IGN, BD ORTHO (Licence Ouverte)",
            USGS: "Map services and data available from U.S. Geological Survey, National Geospatial Program",
        }
        assert {source: shipped(source).credit for source in credited} == credited
        assert {shipped(source).credit for source in PHOTOS} - set(credited.values()) == {
            "Beeldmateriaal.nl (CC BY 4.0)",
        }


class TestHowManyTilesItIsAskedFor:
    def test_a_manifest_that_names_no_number_has_these(self, tmp_path):
        assert read(tmp_path, S.TAKEN["no limits"]).tile_limits == M.TileLimits(
            at_once=4, per_minute=600, per_run=2000, per_day=20_000,
        )

    def test_a_lower_number_is_the_sources_and_the_others_stay(self, tmp_path):
        assert read(tmp_path, S.photo_source(limits={"tilesPerRun": 100})).tile_limits == M.TileLimits(
            at_once=4, per_minute=600, per_run=100, per_day=20_000,
        )

    def test_each_number_is_read_from_its_own_field_and_written_back_to_it(self, tmp_path):
        numbers = {"tilesAtOnce": 1, "tilesPerMinute": 60, "tilesPerRun": 100, "tilesPerDay": 1000}
        assert S.TAKEN["lower limits"]["limits"] == numbers
        manifest = read(tmp_path, S.TAKEN["lower limits"])
        assert manifest.tile_limits == M.TileLimits(at_once=1, per_minute=60, per_run=100, per_day=1000)
        limits = M.build_manifest_dict(manifest)["limits"]
        assert {name: limits.get(name) for name in numbers} == numbers

    @pytest.mark.parametrize("name", ["tilesAtOnce", "tilesPerMinute", "tilesPerRun", "tilesPerDay"])
    @pytest.mark.parametrize("source", ["source.google.street-view@1", "source.aws.sentinel-2-chicago@1", CHICAGO])
    def test_a_source_of_another_provider_has_none_and_may_name_none(self, tmp_path, source, name):
        """A service, a storage source and a portal."""
        manifest = load_source_manifest(SHIPPED_ROOT / source)
        assert manifest.tile_limits is None
        assert name not in M.build_manifest_dict(manifest)["limits"]
        raw = json.loads((SHIPPED_ROOT / source / "manifest.json").read_text(encoding="utf-8"))
        raw["limits"] = {**raw.get("limits", {}), name: 1}
        assert f"manifest.limits: {name} only applies to a request source" in refused(tmp_path, raw)


class TestTheRoster:
    def test_an_operators_source_in_the_form_before_is_left_out_and_the_log_says_why(
        self, client, auth, live, caplog,
    ):
        old, _words = S.REFUSED["the form it had before"]
        path = write_source(storage.instance_root(), "source.example.before@1", {**old, "id": "source.example.before"})
        write_source(storage.instance_root(), "source.example.wms@1", S.photo_source())
        with caplog.at_level("WARNING"):
            listed = client.get("/api/discovery/catalog", headers=auth).get_json()["sources"]
        operators = {row["dirName"] for row in listed if row["dirName"].startswith("source.example.")}
        assert operators == {"source.example.wms@1"}
        said = [record.getMessage() for record in caplog.records if "source.example." in record.getMessage()]
        assert said == [
            f"Discovery Catalog source {path} is not listed: manifest.resources[0].request has no field largestImage; "
            "it takes path, query, returns, tile"
        ]


# ── an add, through the app ────────────────────────────────────────────────


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def live(app, shipped_root, fixture_corpus):
    return app


@pytest.fixture()
def asked(monkeypatch) -> list[str]:
    """Every service is down: each request the app makes of one is noted here,
    then fails."""
    urls: list[str] = []

    def ask(self, url, *_args, **_kwargs):
        urls.append(url)
        raise T.DiscoveryTransportError(f"{urlsplit(url).hostname} did not answer", unanswered=True)

    for verb in ("json_get", "get_page", "download"):
        monkeypatch.setattr(T.FixtureDiscoveryTransport, verb, ask)
    return urls


@pytest.fixture()
def dated(monkeypatch) -> None:
    """An add happens at :data:`ADDED`. Only the module that dates it is given
    another clock, since a test waits for its job by the real one."""
    monkeypatch.setattr(service_acquire, "time", SimpleNamespace(
        time=lambda: float(ADDED), gmtime=lambda: time.gmtime(ADDED), strftime=time.strftime,
    ))


def add(client, auth, source: str = SOURCE, **body) -> dict:
    res = acquire(client, auth, source, "photo", **body)
    assert res.status_code == 202, res.get_data(as_text=True)
    return wait_for(client, auth, res.get_json()["jobId"], timeout=60)


def added(client, auth, source: str = SOURCE, **body) -> dict:
    """The dataset an add of *source*'s photo makes."""
    job = add(client, auth, source, **body)
    assert job["status"] == "completed", job
    return job["dataset"]


def of_the_county(client, auth) -> list[str]:
    """The ids of the datasets this account added from Cook County's source,
    whose photo of 2025 the Data Catalog ships as well."""
    return [
        item["id"] for item in catalog_items(client, auth)
        if (item.get("discoverySource") or {}).get("sourceId") == SOURCE and item["origin"] == "imported"
    ]


def left_behind() -> list[str]:
    """The adds' work folders still under the users' folders."""
    return [str(path) for path in users_base().rglob("svc*")]


def spent(monkeypatch) -> list[str]:
    """What adds take, in the order they take it: a download slot and a job
    as one starts, and a token of the source's rate limit as its job asks.

    Each is counted on the object an add calls, not on its class, where an
    attribute of the object's own would hide the count: the ``app`` fixture
    records a test's jobs on ``job_store.jobs`` itself
    (``_end_the_tests_downloads``), and a test that patched
    ``ratelimit.limiter.check`` leaves the limiter a ``check`` of its own."""
    taken: list[str] = []

    def counted(owner, name: str, what: str) -> None:
        real = getattr(owner, name)

        def take(*args, **kwargs):
            taken.append(what)
            return real(*args, **kwargs)

        monkeypatch.setattr(owner, name, take)

    counted(ratelimit.download_slots, "acquire", "a download slot")
    counted(job_store.jobs, "create", "a job")
    counted(ratelimit.limiter, "check", "a token")
    return taken


def words_shown(monkeypatch) -> list[str]:
    """Every word a download's job says of where it is, in order, from here on."""
    said: list[str] = []

    def keep(job, name, value):
        if name == "stage_message":
            said.append(value)
        object.__setattr__(job, name, value)

    monkeypatch.setattr(job_store.DownloadJob, "__setattr__", keep)
    return said


class TestASearch:
    @pytest.mark.parametrize("source", PHOTOS)
    def test_every_photo_is_found_by_words_only_its_source_says(self, client, auth, live, source):
        """On its source's own page and in a search of every source."""
        manifest = shipped(source)
        [photo] = manifest.resources
        its_own = text_match.fold(f"{photo.name} {photo.description}")
        said = text_match.query_words(" ".join((manifest.name, manifest.description, *manifest.tags)))
        words = [word for word in said if not text_match.has_word(its_own, word)]
        assert words
        query = quote(" ".join(words))
        here = client.get(f"/api/discovery/sources/{source}/search?q={query}", headers=auth).get_json()
        assert [row["resourceId"] for row in here["resources"]] == ["photo"]
        everywhere = client.get(f"/api/discovery/search?q={query}", headers=auth).get_json()
        assert (manifest.id, "photo") in {(row["sourceId"], row["resourceId"]) for row in everywhere["resources"]}


class TestItsRows:
    """What says that a row is an endpoint's: what its request answers with,
    and where it lies, as its source's manifest says."""

    @pytest.mark.parametrize("source", PHOTOS)
    def test_each_says_what_its_request_answers_with_and_where_it_lies(self, client, auth, live, source):
        [photo] = shipped(source).resources
        page = f"/api/discovery/sources/{source}"
        [declared] = client.get(page, headers=auth).get_json()["resources"]
        [found] = client.get(f"{page}/search", headers=auth).get_json()["resources"]
        described = client.get(f"{page}/resources/photo", headers=auth).get_json()
        for row in (declared, found, described):
            assert (row["returns"], row["bounds"]) == ("tiles", list(photo.request.tile.bounds))

    def test_no_row_of_another_kind_says_either(self, client, auth, live):
        sources = client.get("/api/discovery/catalog", headers=auth).get_json()["sources"]
        others = [row for source in sources if source["dirName"] not in PHOTOS for row in source["resources"]]
        assert others
        assert all((row["returns"], row["bounds"]) == (None, None) for row in others)


class TestAnAdd:
    def test_its_row_asks_nothing(self, client, auth, live):
        [row] = client.get(f"/api/discovery/sources/{SOURCE}/search", headers=auth).get_json()["resources"]
        assert (row["resourceId"], row["name"]) == ("photo", "Cook County aerial photo 2025")
        assert (row["parameters"], row["acquirable"], row["alreadyHeldDatasetId"]) == ([], True, None)

    def test_the_photo_is_one_row_that_says_which_and_where(self, client, auth, live, asked, dated):
        import geopandas as gpd
        import pandas as pd
        from shapely.geometry import box

        frame = gpd.read_parquet(added(client, auth)["path"])
        assert list(frame.columns) == [
            "file_id", "relpath", "name", "ext", "kind", "zoom", "bytes", "mtime", "probe_error", "geometry",
        ]
        [row] = frame.to_dict("records")
        geometry, trouble = row.pop("geometry"), row.pop("probe_error")
        assert row == {
            # 13/2095/3046, the tile under the middle of the bounds at zoom 13.
            "file_id": "0d000082f0000be6", "relpath": "photo", "name": "Cook County aerial photo 2025",
            "ext": "tiles", "kind": "raster", "zoom": 19, "bytes": 0, "mtime": pd.Timestamp("2025-12-22T10:00:00"),
        }
        assert trouble is None
        assert frame.crs.to_epsg() == 4326
        assert geometry.equals(box(-88.2942, 41.4410, -87.4912, 42.1782))

    def test_the_dataset_says_it_is_a_photo_of_tiles(self, client, auth, live, asked, dated):
        dataset = added(client, auth)
        assert (dataset["format"], dataset["title"], dataset["rowCount"]) == (
            "collection", "Cook County aerial photo 2025", 1,
        )
        block = dataset["collection"]
        assert is_photo_of_tiles(block)
        assert block["tiles"] == {"size": 256, "zoom": 19, "minZoom": 8, "maxZoom": 20}
        assert (block["crs"], block["bounds"]) == (["EPSG:3857"], [-88.2942, 41.4410, -87.4912, 42.1782])
        assert (block["kind"], block["provider"], block["resource"]) == ("rasters", "request", "photo")
        assert (block["counts"], block["fileCount"], block["totalBytes"], block["probeErrors"]) == (
            {"raster": 1}, 1, 0, 0,
        )
        # Where it comes from, with nothing answered for it.
        assert dataset["discoverySource"] == {
            "sourceId": SOURCE, "sourceName": "Cook County Aerial Imagery 2025", "resourceId": "photo",
            "fileCount": 1, "fetchedAt": "2025-12-22T10:00:00Z", "fingerprint": block["fingerprint"],
        }

    def test_its_description_carries_the_countys_terms(self, client, auth, live, asked):
        description = added(client, auth)["description"]
        assert description.startswith(
            "Cook County aerial photo 2025 from Cook County Aerial Imagery 2025, as map tiles. No license is named."
        )
        assert "https://www.cookcountyil.gov/news/county-eliminates-charge-gis-data" in description
        assert description.endswith("“as is”. Credit: Cook County GIS 2025 Imagery.")

    @pytest.mark.parametrize("source", PHOTOS)
    def test_every_photo_of_the_catalog_is_added_from_its_manifest_alone(self, client, auth, live, asked, source):
        """With every service down: its zooms, its bounds and its terms, whole."""
        manifest = shipped(source)
        [photo] = manifest.resources
        tile = photo.request.tile
        dataset = added(client, auth, source)
        assert (dataset["format"], dataset["title"], dataset["rowCount"]) == ("collection", photo.name, 1)
        assert dataset["description"] == f"{photo.name} from {manifest.name}, as map tiles. {manifest.license}"
        assert dataset["tags"] == [*manifest.tags, "endpoint"]
        assert (dataset["discoverySource"]["sourceId"], dataset["discoverySource"]["resourceId"]) == (source, "photo")
        block = dataset["collection"]
        assert is_photo_of_tiles(block)
        assert block["tiles"] == {
            "size": tile.size, "zoom": tile.zoom, "minZoom": tile.min_zoom, "maxZoom": tile.max_zoom,
        }
        assert (block["crs"], block["bounds"]) == (["EPSG:3857"], list(tile.bounds))
        assert asked == []

    def test_a_title_a_person_typed_is_the_datasets(self, client, auth, live, asked):
        assert added(client, auth, title="  The county from above ")["title"] == "The county from above"

    def test_it_asks_no_service_for_anything_and_says_so(self, client, auth, live, asked, monkeypatch):
        """With every service down, for the price of a download's slot and job
        alone, and in no words that say one is asked."""
        taken, said = spent(monkeypatch), words_shown(monkeypatch)
        added(client, auth)
        assert (asked, taken) == ([], ["a download slot", "a job"])
        assert said == ["Queued", "Adding to your Data Catalog…", "Adding to your Data Catalog…",
                        "Added to your Data Catalog"]
        # What a source is asked is noted, and its token: this portal's search.
        client.get(f"/api/discovery/sources/{CHICAGO}/search?q=bike", headers=auth)
        assert asked and "a token" in taken[2:]

    def test_it_is_added_before_the_media_folder_is_handed_over(self, client, auth, live, asked, monkeypatch):
        """A service's images wait until the server's start has handed the
        account its media folder. A photo of tiles puts no file there."""
        monkeypatch.setattr(media_dirs, "handed_over", lambda *_args, **_kwargs: False)
        added(client, auth)
        assert list(users_base().rglob("objects")) == []

    def test_a_node_reads_its_one_row_and_no_folder_is_made_for_it(
        self, app, client, auth, live, asked, user_and_token, monkeypatch,
    ):
        """Its tiles come with a run, so a run that reads the photo has no
        folder of its files, and no bucket is mounted for them."""
        mounts = []
        monkeypatch.setattr(bucket_mount_sources, "ensure", lambda *args, **_kwargs: mounts.append(args))
        dataset = added(client, auth)
        user, _token = user_and_token
        code = f'curio_load_tiles(curio_load_collection("{dataset["id"]}"), bounds=(1, 2, 3, 4))'
        with app.app_context():
            collections, _media_dir = resolve_exec_collections(code, str(user.id), user=User.query.get(user.id))
        assert collections == {dataset["id"]: {"kind": "rasters"}}
        assert (mounts, list(users_base().rglob("objects")), asked) == ([], [], [])
        load = make_collection_helpers(lambda _id: dataset["path"], collections, None)["curio_load_collection"]
        photo = load(dataset["id"])
        assert photo[["file_id", "ext", "path"]].to_dict("records") == [
            {"file_id": "0d000082f0000be6", "ext": "tiles", "path": None},
        ]
        assert photo_of_tiles(photo) == dataset["id"]

    def test_a_second_add_gives_the_one_there_is(self, client, auth, live, asked):
        first = added(client, auth)
        res = acquire(client, auth, SOURCE, "photo", title="Another name")
        assert res.status_code == 200
        body = res.get_json()
        assert body["alreadyPresent"] is True and body["dataset"]["id"] == first["id"]
        assert of_the_county(client, auth) == [first["id"]]
        [row] = client.get(f"/api/discovery/sources/{SOURCE}/search", headers=auth).get_json()["resources"]
        assert row["alreadyHeldDatasetId"] == first["id"]

    def test_it_leaves_no_file_behind(self, client, auth, live, asked):
        added(client, auth)
        assert left_behind() == []

    def test_an_add_that_cannot_be_kept_adds_nothing_and_leaves_nothing(self, client, auth, live, asked, monkeypatch):
        rows_written = []

        def full(self, path, *_args, **_kwargs):
            rows_written.append(Path(path).is_file())
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(DiscoveryService, "_install_path", full)
        job = add(client, auth)
        assert job["status"] == "failed", job
        assert rows_written == [True]
        assert (of_the_county(client, auth), left_behind()) == ([], [])


class TestAPhotoOfTiles:
    """``is_photo_of_tiles``, which every reader of a dataset asks."""

    @pytest.mark.parametrize("block, said", [
        ({"kind": "rasters", "tiles": {"size": 256, "zoom": 19, "minZoom": 8, "maxZoom": 20}}, True),
        # A photo added in the form before, one GeoTIFF of a box, from a request source too.
        ({"kind": "rasters", "provider": "request", "crs": ["EPSG:32616"], "fileCount": 1}, False),
        ({"kind": "rasters", "tiles": None}, False),
        ({}, False),
        # A dataset that is no collection.
        (None, False),
    ], ids=["with tiles", "one GeoTIFF", "no tiles given", "an empty block", "no block"])
    def test_a_dataset_is_one_when_its_block_has_tiles(self, block, said):
        assert is_photo_of_tiles(block) is said
