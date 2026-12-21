"""Request sources: a service that answers one request with one file.

A ``request`` source's manifest describes the request (``domain/request_form.py``)
and the ``request`` provider sends it (``providers/request.py``). Nothing here
reaches a socket and no county pixels are kept: Cook County's source is checked
by the exact request its manifest builds for a small box in the Loop, answered
with a tiny GeoTIFF each test makes, and the WMS source is written here, on the
shape of a real GetMap request.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from urllib.parse import parse_qsl, urlsplit

import pytest

from utk_curio.backend.app.common.user_storage import users_base
from utk_curio.backend.app.discovery.application import jobs as job_store
from utk_curio.backend.app.discovery.domain import manifest as M
from utk_curio.backend.app.discovery.domain import parameters as P
from utk_curio.backend.app.discovery.domain import request_form
from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge, ProviderError, ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import ManifestError, load_source_manifest
from utk_curio.backend.app.discovery.infrastructure import ratelimit
from utk_curio.backend.app.discovery.infrastructure import transport as T
from utk_curio.backend.app.discovery.providers import build_service
from utk_curio.backend.app.discovery.providers import request as R
from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT, write_source
from utk_curio.backend.tests.test_discovery.test_acquire import acquire, catalog_items, wait_for

SOURCE = "source.cookcounty.aerial-imagery-2025@1"
LOOP = {"box": [-87.6305, 41.8835, -87.6295, 41.8843], "label": "Daley Plaza"}
WEST_LOOP = {"box": [-87.66, 41.87, -87.60, 41.90], "label": "West Loop"}
#: What Cook County's manifest asks for LOOP at its default 0.3 m a pixel.
LOOP_URL = (
    "https://gis.cookcountyil.gov/imagery/rest/services/CookOrtho2025/ImageServer/exportImage"
    "?bbox=-87.6305%2C41.8835%2C-87.6295%2C41.8843&bboxSR=4326&imageSR=32616&size=277%2C296"
    "&bandIds=0%2C1%2C2&format=tiff&compression=LZ77&f=image"
)
#: The county's image service's answer to an image over its size limit, sent
#: with a 200 and the Content-Type image/tiff.
OVER_ITS_LIMIT = (
    b'{"error":{"code":400,"extendedCode":-2147024809,"message":"Invalid or missing input parameters.",'
    b'"details":["The requested image exceeds the size limit."]}}'
)
#: What Cook County's source says of WEST_LOOP at its default 0.3 m a pixel.
TOO_LARGE = (
    "At 0.3 m a pixel, Cook County Aerial Imagery 2025 takes a box of at most 4.50 km west to east "
    "and 1.23 km south to north (15,000 by 4,100 pixels); this box is 4.98 km by 3.33 km "
    "(16,600 by 11,107 pixels). Draw a smaller box or choose a larger pixel size."
)

AREA = {"id": "area", "type": "area", "label": "Area", "required": True, "accepts": ["box"]}
PIXEL_SIZE = {"id": "pixelSize", "type": "number", "label": "Pixel size", "unit": "m", "default": 0.3, "min": 0.1}
LAYER = {"id": "layer", "type": "text", "label": "Layer", "default": "ortho:2025"}
#: A WMS 1.3.0 GetMap of a GeoTIFF in longitude and latitude, as a real one asks.
GET_MAP = {
    "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": "{layer}", "STYLES": "",
    "CRS": "CRS:84", "BBOX": "{area.west},{area.south},{area.east},{area.north}",
    "WIDTH": "{width}", "HEIGHT": "{height}", "FORMAT": "image/tiff",
}
WMS_URL = (
    "https://maps.example.org/geoserver/wms?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=ortho%3A2025"
    "&STYLES=&CRS=CRS%3A84&BBOX=-87.6305%2C41.8835%2C-87.6295%2C41.8843&WIDTH=277&HEIGHT=296"
    "&FORMAT=image%2Ftiff"
)


@pytest.fixture()
def tiny_tif(tmp_path) -> bytes:
    """A GeoTIFF of 4 by 3 pixels, red, green and blue, in UTM zone 16N at
    the Loop: made here, so no county pixels are kept."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    path = tmp_path / "made" / "tiny.tif"
    path.parent.mkdir()
    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=3, count=3, dtype="uint8",
        crs="EPSG:32616", transform=from_origin(447688.2, 4637122.5, 0.3, 0.3),
    ) as dst:
        dst.write(np.arange(36, dtype=np.uint8).reshape(3, 3, 4))
    return path.read_bytes()


@pytest.fixture()
def plain_tif(tmp_path) -> bytes:
    """A TIFF of 4 by 3 pixels, red, green and blue, that says nothing of
    where it lies: no coordinate system and no transform."""
    import numpy as np
    from PIL import Image

    path = tmp_path / "plain" / "plain.tif"
    path.parent.mkdir()
    Image.fromarray(np.arange(36, dtype=np.uint8).reshape(3, 4, 3)).save(path, format="TIFF")
    return path.read_bytes()


@pytest.fixture()
def out(tmp_path):
    """The empty folder a provider's answer lands in."""
    folder = tmp_path / "out"
    folder.mkdir()
    return folder


class Wire:
    """A transport that answers each URL it is given as the real one does
    (``HttpDiscoveryTransport.download``): the body handed to the sink a KiB
    at a time, then a status that is not a 2xx raised as the service's; or
    *fails* raised after the first KiB. Any other URL has no answer."""

    def __init__(self, answers: dict[str, tuple[int, bytes]] | None = None, *, fails: Exception | None = None):
        self.answers = answers or {}
        self.fails = fails
        self.asked: list[str] = []
        self.handed = 0

    def download(self, url, sink, *, max_bytes, **_kwargs):
        self.asked.append(url)
        if url not in self.answers:
            raise T.FixtureMissing(f"no answer for {url!r}")
        status, body = self.answers[url]
        for at in range(0, len(body), 1024):
            chunk = body[at:at + 1024]
            self.handed += len(chunk)
            sink(chunk)
            if self.fails is not None:
                raise self.fails
        if not 200 <= status < 300:
            raise T.DiscoveryTransportError(f"{urlsplit(url).hostname} answered {status}", portal_status=status)


def cook():
    return load_source_manifest(SHIPPED_ROOT / SOURCE)


def load_cook(wire, out, **answers):
    """Cook County's aerial photo for *answers*, through *wire*, into *out*."""
    manifest = cook()
    values = P.validate_values(manifest.declared_parameters("orthophotos"), answers)
    return build_service(manifest, wire).load(manifest.resource("orthophotos"), values, out)


def wms_request(**changes) -> dict:
    """The GetMap request, with *changes*; a field changed to None is left out."""
    request = {"path": "wms", "query": dict(GET_MAP), "returns": "geotiff", "largestImage": [4096, 4096]}
    request.update(changes)
    return {name: value for name, value in request.items() if value is not None}


def wms_source(*, request=None, parameters=None, **resource_changes) -> dict:
    """A request source of one resource: an aerial photo from a WMS."""
    resource = {
        "id": "photo", "name": "Aerial photo", "kind": "rasters", "description": "One image of the box.",
        "request": wms_request() if request is None else request,
        "parameters": [AREA, PIXEL_SIZE, LAYER] if parameters is None else parameters,
    }
    resource.update(resource_changes)
    return {
        "id": "source.example.wms", "name": "Example WMS", "version": "1.0.0", "compatibility": {"major": 1},
        "description": "An example.", "publisher": "Example", "tags": ["example"],
        "provider": {"type": "request", "baseUrl": "https://maps.example.org/geoserver"},
        "auth": {"mode": "public"}, "limits": {"requestsPerMinute": 10}, "resources": [resource],
    }


def without_request() -> dict:
    raw = wms_source()
    raw["resources"][0].pop("request")
    return raw


def written(tmp_path, raw: dict):
    return write_source(tmp_path / "sources", f"{raw['id']}@1", raw)


def refused(tmp_path, raw: dict) -> str:
    """What the manifest's check says of *raw*, which it must refuse."""
    with pytest.raises(ManifestError) as caught:
        load_source_manifest(written(tmp_path, raw))
    return str(caught.value)


# ── Cook County's request ──────────────────────────────────────────────────


class TestCookCountysRequest:
    def test_a_box_in_the_loop_asks_this_request(self, out, tiny_tif):
        wire = Wire({LOOP_URL: (200, tiny_tif)})
        load_cook(wire, out, area=LOOP)
        assert wire.asked == [LOOP_URL]
        assert parse_qsl(urlsplit(LOOP_URL).query, keep_blank_values=True) == [
            ("bbox", "-87.6305,41.8835,-87.6295,41.8843"), ("bboxSR", "4326"), ("imageSR", "32616"),
            ("size", "277,296"), ("bandIds", "0,1,2"), ("format", "tiff"), ("compression", "LZ77"),
            ("f", "image"),
        ]

    def test_its_answer_is_the_one_file_kept(self, out, tiny_tif):
        answer = load_cook(Wire({LOOP_URL: (200, tiny_tif)}), out, area=LOOP)
        [image] = answer.images
        assert answer.found == 1
        assert image.relpath == "orthophotos.tif" and image.path == out / "orthophotos.tif"
        assert image.path.read_bytes() == tiny_tif and image.size == len(tiny_tif)
        assert image.image_id == hashlib.sha256(tiny_tif).hexdigest()
        assert [path.name for path in out.iterdir()] == ["orthophotos.tif"]

    @pytest.mark.parametrize("pixel, size", [(0.15, "553%2C592"), (1.0, "83%2C89")])
    def test_the_pixel_size_sets_the_images_size(self, out, tiny_tif, pixel, size):
        url = LOOP_URL.replace("size=277%2C296", f"size={size}")
        wire = Wire({url: (200, tiny_tif)})
        load_cook(wire, out, area=LOOP, pixelSize=pixel)
        assert wire.asked == [url]

    def test_a_box_too_large_for_the_service_is_refused_before_it_is_asked(self, out):
        wire = Wire()
        with pytest.raises(P.ParameterError) as caught:
            load_cook(wire, out, area=WEST_LOOP)
        assert str(caught.value) == TOO_LARGE
        assert wire.asked == [] and list(out.iterdir()) == []

    def test_the_same_box_at_a_larger_pixel_size_is_asked(self, out, tiny_tif):
        url = (
            "https://gis.cookcountyil.gov/imagery/rest/services/CookOrtho2025/ImageServer/exportImage"
            "?bbox=-87.66%2C41.87%2C-87.6%2C41.9&bboxSR=4326&imageSR=32616&size=2490%2C1666"
            "&bandIds=0%2C1%2C2&format=tiff&compression=LZ77&f=image"
        )
        wire = Wire({url: (200, tiny_tif)})
        load_cook(wire, out, area=WEST_LOOP, pixelSize=2)
        assert wire.asked == [url]

    def test_it_is_off_the_monitor(self):
        assert getattr(R.RequestService, "check", None) is None


# ── what the service answers ───────────────────────────────────────────────


class TestWhatTheServiceAnswers:
    def test_a_json_error_sent_with_a_200_is_refused_in_its_words(self, out):
        with pytest.raises(ProviderError) as caught:
            load_cook(Wire({LOOP_URL: (200, OVER_ITS_LIMIT)}), out, area=LOOP)
        assert str(caught.value) == (
            "Cook County Aerial Imagery 2025 did not send a GeoTIFF: Invalid or missing input parameters. "
            "The requested image exceeds the size limit."
        )
        assert list(out.iterdir()) == []

    def test_an_error_status_is_refused_in_its_pages_words(self, out):
        page = (
            b"<html><head><title>Error</title></head><body><h1>Service unavailable</h1>"
            b"<p>The server is busy &amp; cannot answer.</p></body></html>"
        )
        with pytest.raises(ProviderError) as caught:
            load_cook(Wire({LOOP_URL: (503, page)}), out, area=LOOP)
        assert str(caught.value) == (
            "Cook County Aerial Imagery 2025 answered 503: Error Service unavailable The server is busy & cannot answer."
        )
        assert list(out.iterdir()) == []

    def test_an_answer_that_is_not_the_file_is_stopped_after_its_first_bytes(self, out):
        page = b"<html><body><p>" + b"Busy. " * 50_000 + b"</p></body></html>"
        wire = Wire({LOOP_URL: (200, page)})
        with pytest.raises(ProviderError, match=r"^Cook County Aerial Imagery 2025 did not send a GeoTIFF: Busy\. Busy\."):
            load_cook(wire, out, area=LOOP)
        assert wire.handed == R.HEAD_BYTES < len(page)
        assert list(out.iterdir()) == []

    def test_an_answer_cut_short_leaves_nothing(self, out, tiny_tif):
        cut = DownloadTooLarge("the response exceeded the 1024-byte bound while streaming")
        with pytest.raises(DownloadTooLarge):
            load_cook(Wire({LOOP_URL: (200, tiny_tif)}, fails=cut), out, area=LOOP)
        assert list(out.iterdir()) == []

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
    def test_the_words_of_an_answer_that_is_not_the_file(self, head, words):
        assert R.service_words(head) == words


# ── the URL stays on the base ──────────────────────────────────────────────


class TestTheUrlStaysOnTheBase:
    def test_a_path_that_leaves_the_base_is_refused_before_it_is_sent(self, out):
        manifest = cook()
        spec = manifest.resource("orthophotos")
        away = dataclasses.replace(spec, request=dataclasses.replace(spec.request, path="../../Other/ImageServer/x"))
        values = P.validate_values(manifest.declared_parameters("orthophotos"), {"area": LOOP})
        wire = Wire()
        with pytest.raises(ResourceNotFound, match="a URL outside its own site"):
            build_service(manifest, wire).load(away, values, out)
        assert wire.asked == [] and list(out.iterdir()) == []

    @pytest.mark.parametrize(
        "path", ["../wms", "/wms", "https://elsewhere.example/wms", "a//b", ".well-known/x", "wms?x=1", "a/./b"],
    )
    def test_a_manifest_whose_path_leaves_the_base_does_not_load(self, tmp_path, path):
        assert "path must stay under provider.baseUrl" in refused(tmp_path, wms_source(request=wms_request(path=path)))

    def test_with_no_path_the_request_goes_to_the_base_itself(self, tmp_path):
        manifest = load_source_manifest(written(tmp_path, wms_source(request=wms_request(path=None))))
        values = P.validate_values(manifest.declared_parameters("photo"), {"area": LOOP})
        url = request_form.request_url(
            manifest.provider.base_url, manifest.resource("photo").request, manifest.declared_parameters("photo"),
            values,
        )
        assert url == WMS_URL.replace("/geoserver/wms?", "/geoserver?")


# ── a WMS GetMap ───────────────────────────────────────────────────────────


class TestAWmsGetMap:
    def test_it_asks_this_request(self, tmp_path, out, tiny_tif):
        manifest = load_source_manifest(written(tmp_path, wms_source()))
        values = P.validate_values(manifest.declared_parameters("photo"), {"area": LOOP})
        wire = Wire({WMS_URL: (200, tiny_tif)})
        answer = build_service(manifest, wire).load(manifest.resource("photo"), values, out)
        assert wire.asked == [WMS_URL]
        assert answer.images[0].path.read_bytes() == tiny_tif

    def test_a_service_exception_is_refused_in_its_words(self, tmp_path, out):
        report = (
            b'<?xml version="1.0" encoding="UTF-8"?><ServiceExceptionReport version="1.3.0" '
            b'xmlns="http://www.opengis.net/ogc"><ServiceException code="InvalidDimensionValue">'
            b"Image size out of range</ServiceException></ServiceExceptionReport>"
        )
        manifest = load_source_manifest(written(tmp_path, wms_source()))
        values = P.validate_values(manifest.declared_parameters("photo"), {"area": LOOP})
        with pytest.raises(ProviderError) as caught:
            build_service(manifest, Wire({WMS_URL: (200, report)})).load(manifest.resource("photo"), values, out)
        assert str(caught.value) == "Example WMS did not send a GeoTIFF: Image size out of range"
        assert list(out.iterdir()) == []

    def test_its_request_is_written_back_as_it_was_read(self, tmp_path):
        manifest = load_source_manifest(written(tmp_path, wms_source()))
        assert M.build_manifest_dict(manifest)["resources"][0]["request"] == wms_request()


class TestEachValueIsTypedAndEncoded:
    def test_numbers_yes_or_no_choices_and_text(self, tmp_path):
        raw = wms_source(
            request=wms_request(path=None, largestImage=None, query={
                "box": "{area.west},{area.south},{area.east},{area.north}", "n": "{count}", "on": "{flag}",
                "x": "{ratio}", "kinds": "{kinds}", "name": "{layer}",
            }),
            parameters=[
                AREA,
                {"id": "count", "type": "integer", "label": "Count", "default": 3},
                {"id": "flag", "type": "boolean", "label": "Flag", "default": False},
                {"id": "ratio", "type": "number", "label": "Ratio", "default": 0.00001},
                {"id": "kinds", "type": "choice", "label": "Kinds", "multiple": True, "default": ["a"],
                 "options": [{"value": "a"}, {"value": "b"}, {"value": "c"}]},
                {"id": "layer", "type": "text", "label": "Layer", "required": True},
            ],
        )
        manifest = load_source_manifest(written(tmp_path, raw))
        values = P.validate_values(manifest.declared_parameters("photo"), {
            "area": {"box": [-0.5, -0.25, 0.5, 0.25], "label": "Null Island"},
            "flag": True, "kinds": ["c", "a"], "layer": "Orto 2025/ç&x=1",
        })
        url = request_form.request_url(
            manifest.provider.base_url, manifest.resource("photo").request, manifest.declared_parameters("photo"),
            values,
        )
        assert url == (
            "https://maps.example.org/geoserver?box=-0.5%2C-0.25%2C0.5%2C0.25&n=3&on=true&x=0.00001"
            "&kinds=a%2Cc&name=Orto%202025%2F%C3%A7%26x%3D1"
        )


# ── the image's size ───────────────────────────────────────────────────────


class TestTheImagesSize:
    @pytest.mark.parametrize("box", [
        LOOP["box"], [-87.9, 42.1, -87.8, 42.15], [-0.01, -0.01, 0.01, 0.01], [10.0, 59.9, 10.02, 59.92],
    ])
    def test_the_ground_size_is_the_ellipsoids(self, box):
        from pyproj import Geod

        geod = Geod(ellps="WGS84")
        west, south, east, north = box
        middle = (south + north) / 2
        width, height = request_form.ground_size(box)
        assert width == pytest.approx(geod.inv(west, middle, east, middle)[2], rel=1e-5)
        assert height == pytest.approx(geod.inv(west, south, west, north)[2], rel=1e-5)

    def test_a_tiny_box_is_one_pixel(self):
        assert request_form.image_size([0.0, 0.0, 1e-9, 1e-9], 10) == (1, 1)


# ── the manifest's check ───────────────────────────────────────────────────


class TestTheManifestsCheck:
    """Each placeholder is filled, each parameter fills one, and a request is
    a request source's: refused as the manifest loads."""

    @pytest.mark.parametrize("raw, said", [
        pytest.param(wms_source(parameters=[AREA, PIXEL_SIZE]), "no parameter fills {layer}", id="unfilled"),
        pytest.param(
            wms_source(parameters=[AREA, PIXEL_SIZE, LAYER, {"id": "color", "type": "text", "label": "Color",
                                                              "default": "rgb"}]),
            "reads no parameter named color: each parameter fills a placeholder", id="unread",
        ),
        pytest.param(
            wms_source(parameters=[AREA, PIXEL_SIZE, {"id": "layer", "type": "text", "label": "Layer"}]),
            "layer fills a placeholder, so it is required or has a default", id="unanswered",
        ),
        pytest.param(
            wms_source(parameters=[AREA, {**PIXEL_SIZE, "unit": "ft"}, LAYER]),
            "{width} needs a number parameter named pixelSize, in metres (unit m), whose min is above 0", id="feet",
        ),
        pytest.param(
            wms_source(parameters=[AREA, {key: value for key, value in PIXEL_SIZE.items() if key != "min"}, LAYER]),
            "{width} needs a number parameter named pixelSize", id="no-min",
        ),
        pytest.param(
            wms_source(parameters=[AREA, PIXEL_SIZE, LAYER, {"id": "width", "type": "integer", "label": "Width",
                                                              "default": 512}]),
            "{width} is filled from the area and the pixel size, so no parameter is named width", id="width",
        ),
        pytest.param(
            wms_source(request=wms_request(largestImage=None)),
            "largestImage must give the largest image the service sends", id="no-largest-image",
        ),
        pytest.param(
            wms_source(
                request=wms_request(query={k: v for k, v in GET_MAP.items() if k not in ("WIDTH", "HEIGHT")}),
                parameters=[AREA, LAYER],
            ),
            "largestImage bounds {width} and {height}, which the query does not send", id="largest-image-unsized",
        ),
        pytest.param(
            wms_source(request=wms_request(query={**GET_MAP, "BBOX": "{area.left},{area.south},{area.east},{area.north}"})),
            "{area.left} is no side of the area", id="no-such-side",
        ),
        pytest.param(
            wms_source(request=wms_request(query={**GET_MAP, "BBOX": "{area}"})),
            "one query value cannot send {area}, a parameter of type area", id="whole-area",
        ),
        pytest.param(
            wms_source(request=wms_request(query={**GET_MAP, "STYLES": "{{layer}}"})),
            "holds a brace that is no placeholder", id="stray-brace",
        ),
        pytest.param(
            wms_source(request=wms_request(query={**GET_MAP, "9bad": "x"})),
            "'9bad' is not a query parameter's name", id="query-name",
        ),
        pytest.param(wms_source(request=wms_request(query={})), "query must name 1 to 32 query parameters", id="no-query"),
        pytest.param(wms_source(request=wms_request(method="POST")), "request has no field method", id="unknown-field"),
        pytest.param(wms_source(request=wms_request(returns="png")), "returns must be one of ['geotiff']", id="png"),
        pytest.param(
            wms_source(request=wms_request(largestImage=[4096])),
            "largestImage must be [width, height], two whole numbers of pixels", id="largest-image-shape",
        ),
        pytest.param(without_request(), "request must be an object", id="no-request"),
        pytest.param(wms_source(options={"layer": "x"}), "a request resource says what it sends in request",
                     id="options"),
        pytest.param(wms_source(kind="images"), "kind must be one of ['rasters'] for request", id="images"),
        pytest.param(wms_source(format="geotiff"), "format applies to a table", id="format"),
        pytest.param(wms_source(path="photos/{tile}.tif"), "path only applies to a storage resource", id="listed"),
    ])
    def test_it_is_refused(self, tmp_path, raw, said):
        assert said in refused(tmp_path, raw)

    def test_a_request_on_another_providers_resource_is_refused(self, tmp_path):
        raw = json.loads((SHIPPED_ROOT / "source.google.street-view@1" / "manifest.json").read_text(encoding="utf-8"))
        raw["resources"][0]["request"] = wms_request()
        assert "request only applies to a request source" in refused(tmp_path, raw)


# ── an add, through the app ────────────────────────────────────────────────


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def live(app, shipped_root, fixture_corpus):
    return app


def answer_with(monkeypatch, answers: dict[str, bytes]) -> list[str]:
    """The test rig's transport, answering each URL of *answers* with its
    bytes and a 200, and any other as it does, with no recorded answer.
    Returns the URLs asked, in order."""
    recorded = T.FixtureDiscoveryTransport.download
    asked: list[str] = []

    def download(self, url, sink, **kwargs):
        asked.append(url)
        if url in answers:
            sink(answers[url])
            return None
        return recorded(self, url, sink, **kwargs)

    monkeypatch.setattr(T.FixtureDiscoveryTransport, "download", download)
    return asked


def add(client, auth, area) -> dict:
    res = acquire(client, auth, SOURCE, "orthophotos", parameters={"area": area})
    assert res.status_code == 202, res.get_data(as_text=True)
    return wait_for(client, auth, res.get_json()["jobId"], timeout=60)


def left_behind() -> list[str]:
    """The add's work folders and partial files still under the users' folders."""
    return [str(path) for path in users_base().rglob("*") if path.name.startswith("svc") or path.name.endswith(".part")]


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


class TestAnAdd:
    def test_the_photo_is_a_collection_of_one_raster(self, client, auth, live, monkeypatch, tiny_tif):
        asked = answer_with(monkeypatch, {LOOP_URL: tiny_tif})
        job = add(client, auth, LOOP)
        assert job["status"] == "completed", job
        dataset = job["dataset"]
        assert dataset["format"] == "collection" and dataset["title"] == "Aerial photo, Daley Plaza"
        assert dataset["rowCount"] == 1
        block = dataset["collection"]
        assert (block["kind"], block["fileCount"], block["probeErrors"]) == ("rasters", 1, 0)
        assert block["crs"] == ["EPSG:32616"]
        assert asked == [LOOP_URL]
        assert left_behind() == []

    def test_its_description_carries_the_countys_terms(self, client, auth, live, monkeypatch, tiny_tif):
        answer_with(monkeypatch, {LOOP_URL: tiny_tif})
        description = add(client, auth, LOOP)["dataset"]["description"]
        assert description.startswith(
            "1 aerial photo from Cook County Aerial Imagery 2025 for Daley Plaza. No license is named."
        )
        assert "https://www.cookcountyil.gov/news/county-eliminates-charge-gis-data" in description
        assert description.endswith("“as is”. Credit: Cook County GIS 2025 Imagery.")

    def test_a_refused_answer_adds_nothing_and_leaves_nothing(self, client, auth, live, monkeypatch):
        answer_with(monkeypatch, {LOOP_URL: OVER_ITS_LIMIT})
        before = {item["id"] for item in catalog_items(client, auth)}
        job = add(client, auth, LOOP)
        assert job["status"] == "failed", job
        assert (
            "did not send a GeoTIFF: Invalid or missing input parameters. The requested image exceeds the size limit."
            in job["error"]
        )
        assert {item["id"] for item in catalog_items(client, auth)} == before
        assert left_behind() == []

    def test_a_tiff_with_no_coordinate_system_adds_nothing_and_leaves_nothing(
        self, client, auth, live, monkeypatch, plain_tif,
    ):
        assert plain_tif[:4] in R.TIFF_SIGNATURES
        asked = answer_with(monkeypatch, {LOOP_URL: plain_tif})
        before = {item["id"] for item in catalog_items(client, auth)}
        job = add(client, auth, LOOP)
        assert job["status"] == "failed", job
        assert job["error"] == (
            "Cook County Aerial Imagery 2025 sent a TIFF with no coordinate system, so no map can place it."
        )
        assert asked == [LOOP_URL]
        assert {item["id"] for item in catalog_items(client, auth)} == before
        assert left_behind() == []

    def test_a_box_too_large_is_refused_before_a_job_a_slot_or_a_token(
        self, client, auth, live, monkeypatch, tiny_tif,
    ):
        asked = answer_with(monkeypatch, {LOOP_URL: tiny_tif})
        taken = spent(monkeypatch)
        res = acquire(client, auth, SOURCE, "orthophotos", parameters={"area": WEST_LOOP})
        assert res.status_code == 400, res.get_data(as_text=True)
        assert res.get_json()["error"] == TOO_LARGE
        assert (taken, asked, left_behind()) == ([], [], [])
        # A box it takes spends each of them, so none was spent above.
        assert add(client, auth, LOOP)["status"] == "completed"
        assert (taken, asked) == (["a download slot", "a job", "a token"], [LOOP_URL])
