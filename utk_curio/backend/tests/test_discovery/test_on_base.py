"""A URL is on its Discovery source's base by its parts, never by its text.

``BaseProvider.assert_on_base`` lets a URL a provider would ask through only
when it is on its source's site: the same scheme, the same host (its case
aside, compared in its IDNA form), the same port (one not written is its
scheme's), no user name or password, and, when the base has a path, a path
at it or under it, segment by segment, with no dot segment. A URL that the
standard library and an HTTP client could read two ways is on no base. Every
other check of a URL against a base is the same one: the file ArcGIS Hub says
it made, a CKAN file's, the next page of a Hugging Face listing, an item of
Overture's catalog, and a package build's registry
(``test_packages/test_build_deps.py``).

The last tests ask both HTTP clients Curio sends through, requests (the
Discovery Catalog's) and ``urllib.request`` (a package build's), where each
URL here that the check lets through would go.
"""

from __future__ import annotations

import http.client
import json
import ssl
import urllib.request
from dataclasses import replace
from urllib.parse import urlsplit

import pytest
import requests
from urllib3.util import parse_url

from utk_curio.backend.app.discovery.domain.errors import ProviderError, ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport
from utk_curio.backend.app.discovery.providers import build_provider, build_service
from utk_curio.backend.app.discovery.providers.base import BaseProvider
from utk_curio.backend.app.discovery.providers.huggingface import _next_link
from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, SHIPPED_ROOT

ARCGIS = "source.esri.hub-opendata@1"
CKAN = "source.uk.data-gov@1"
HUGGING_FACE = "source.huggingface.documentation-images@1"
OVERTURE = "source.overture.maps@1"
#: A shipped source with a base that no recorded URL is on: autk-db asks
#: Overpass from the page, never through Curio's transport.
OVERPASS = "source.osm.openstreetmap@1"
#: The other: its tests answer its request with a GeoTIFF they write, so the
#: corpus records nothing of the county's (``test_request_sources.py``).
COOK_COUNTY = "source.cookcounty.aerial-imagery-2025@1"

HUB = "https://hub.arcgis.com"
IDOT = "https://data.urbantk.org/idot"
GEOSAMPA = "https://wms.geosampa.prefeitura.sp.gov.br/geoserver/ows"

#: Each base with and without a trailing slash: a manifest strips one, a
#: provider built some other way may keep it.
HUB_BASES = (HUB, HUB + "/")
PATH_BASES = (IDOT, IDOT + "/", GEOSAMPA, GEOSAMPA + "/")


def _checked_at(base: str) -> BaseProvider:
    """A provider whose base is *base* exactly as written."""
    manifest = load_source_manifest(SHIPPED_ROOT / ARCGIS)
    return BaseProvider(replace(manifest, provider=replace(manifest.provider, base_url=base)), None)


def passes(url: str, base: str) -> bool:
    """Whether the base check lets *url* through for a source based at *base*."""
    try:
        checked = _checked_at(base).assert_on_base(url)
    except ResourceNotFound:
        return False
    assert checked == url, "the check hands back the URL it was given"
    return True


# ── the cases, each a base, a URL and whether the URL is on that base ────────

ANOTHER_HOST = [
    (base, url, False)
    for base in HUB_BASES
    for url in (
        "https://hub.arcgis.com.example.net/api/v3/datasets/x",
        "https://hub.arcgis.comx.example/api/v3/datasets/x",
        "https://example.net/hub.arcgis.com/api/v3/datasets/x",
    )
]

A_USER_NAME_OR_PASSWORD = [
    (base, url, False)
    for base in HUB_BASES
    for url in (
        "https://hub.arcgis.com@other.example/api/v3/datasets/x",
        "https://hub.arcgis.com:443@other.example/api/v3/datasets/x",
        "https://user@hub.arcgis.com/api/v3/datasets/x",
        "https://user:secret@hub.arcgis.com/api/v3/datasets/x",
    )
]

#: Read one way by ``urlsplit`` and another by an HTTP client: urllib3, under
#: requests, ends an authority at a backslash; ``urlsplit`` drops a tab or a
#: line break before it reads a URL; ``urllib.request`` strips whitespace at
#: either end, and takes the fragment from the last ``#``.
TWO_READINGS = [
    (base, url, False)
    for base in HUB_BASES
    for url in (
        "https://other.example\\@hub.arcgis.com/api/v3/datasets/x",
        "https://hub.arcgis.com\\@other.example/api/v3/datasets/x",
        "https://hub.arcgis.com\t@other.example/api/v3/datasets/x",
        "https://hub.arc\ngis.com/api/v3/datasets/x",
        "https://hub.arcgis.com/api/v3/datasets/x\r\n",
        "https://hub.arcgis.com/api/v3/datasets/x ",
        "https://hub.arcgis.com/api/v3/datasets/x#a#b",
    )
]

ANOTHER_PORT = [
    (base, url, False)
    for base in HUB_BASES
    for url in (
        "https://hub.arcgis.com:8443/api/v3/datasets/x",
        "https://hub.arcgis.com:80/api/v3/datasets/x",
        "https://hub.arcgis.com:65536/api/v3/datasets/x",
        "https://hub.arcgis.com:x443/api/v3/datasets/x",
    )
]

THE_SCHEMES_OWN_PORT = [
    (base, "https://hub.arcgis.com:443/api/v3/datasets/x", True) for base in HUB_BASES
]

ANOTHER_SCHEME = [
    (base, url, False)
    for base in HUB_BASES
    for url in ("http://hub.arcgis.com/api/v3/datasets/x", "//hub.arcgis.com/api/v3/datasets/x")
]

CASE_OF_SCHEME_AND_HOST = [
    (base, url, True)
    for base in HUB_BASES + ("HTTPS://HUB.ARCGIS.COM",)
    for url in (
        "HTTPS://HUB.ARCGIS.COM/api/v3/datasets/x",
        "https://Hub.ArcGIS.com/api/v3/datasets/x",
        "https://hub.arcgis.com/api/v3/datasets/x",
    )
]


def _under(base: str, tail: str) -> str:
    return base.rstrip("/") + tail


OUTSIDE_THE_PATH = [
    (base, _under(base, tail), False)
    for base in PATH_BASES
    for tail in (
        "x/a.json",
        ".x/a.json",
        "/../x/a.json",
        "/./../x/a.json",
        "/%2e%2E/x/a.json",
        "/.%2e/x/a.json",
        "/..%2Fx/a.json",
        "/..%5Cx/a.json",
        "/..\\x/a.json",
        "/..;/x/a.json",
        "/%2e%2e%3b/x/a.json",
        "/a.json#/../../x/b.json#",
        "/.. ",
        "/..　",
    )
] + [
    (IDOT, url, False)
    for url in (
        "https://data.urbantk.org/sideseeing/x.json",
        "https://data.urbantk.org/",
        "https://data.urbantk.org",
        "https://data.urbantk.org/IDOT/W042/data/x.json",
    )
]

AT_OR_UNDER_THE_PATH = [
    (base, _under(base, tail), True)
    for base in PATH_BASES
    for tail in ("", "/", "?service=WFS&request=GetCapabilities", "/W042/data/2025-01-01.json", "/W042/a..b.json")
]

#: A host is compared in its IDNA form, the one both clients send: urllib3
#: encodes a label by IDNA 2008, the standard library by IDNA 2003, which maps
#: some labels onto others (``ß`` to ``ss``, a full-width letter to its ASCII
#: one). A label the two encode two ways is on no base, and makes a base that
#: holds it take no URL.
IDNA = [
    ("https://xn--mnchen-3ya.example", "https://münchen.example/x", True),
    ("https://münchen.example", "https://xn--mnchen-3ya.example/x", True),
    ("https://münchen.example", "https://MÜNCHEN.example/x", True),
    ("https://gis.mass.example", "https://gis.maß.example/x", False),
    ("https://xn--strae-oqa.example", "https://straße.example/x", False),
    ("https://straße.example", "https://xn--strae-oqa.example/x", False),
    ("https://straße.example", "https://straße.example/x", False),
    (HUB, "https://ｈｕｂ.arcgis.com/x", False),
]

ALL = (
    ANOTHER_HOST + A_USER_NAME_OR_PASSWORD + TWO_READINGS + ANOTHER_PORT + THE_SCHEMES_OWN_PORT
    + ANOTHER_SCHEME + CASE_OF_SCHEME_AND_HOST + OUTSIDE_THE_PATH + AT_OR_UNDER_THE_PATH + IDNA
)


class TestAUrlIsOnItsBaseByItsParts:
    @pytest.mark.parametrize("base,url,on", ANOTHER_HOST)
    def test_a_host_that_extends_the_bases_host_is_another_site(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", A_USER_NAME_OR_PASSWORD)
    def test_a_url_with_a_user_name_or_password_is_on_no_base(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", TWO_READINGS)
    def test_a_url_two_parsers_read_two_ways_is_on_no_base(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", ANOTHER_PORT)
    def test_another_port_is_another_site(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", THE_SCHEMES_OWN_PORT)
    def test_the_schemes_own_port_written_out_is_the_same_site(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", ANOTHER_SCHEME)
    def test_another_scheme_is_another_site(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", CASE_OF_SCHEME_AND_HOST)
    def test_the_scheme_and_host_are_compared_whatever_their_case(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", OUTSIDE_THE_PATH)
    def test_a_path_outside_the_bases_path_is_another_site(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", AT_OR_UNDER_THE_PATH)
    def test_a_path_at_or_under_the_bases_path_is_on_it(self, base, url, on):
        assert passes(url, base) is on

    @pytest.mark.parametrize("base,url,on", IDNA)
    def test_a_host_is_compared_in_the_idna_form_the_client_sends(self, base, url, on):
        assert passes(url, base) is on

    def test_a_trailing_slash_on_the_base_changes_no_verdict(self):
        differ = [
            (base, url)
            for base, url, _on in ALL
            if not base.endswith("/") and passes(url, base) != passes(url, base + "/")
        ]
        assert differ == []


def _recorded_urls() -> list[str]:
    """Every URL the recorded corpus answers, a Range entry's without its range."""
    index = json.loads((FIXTURES / "index.json").read_text(encoding="utf-8"))
    return sorted({key.split(" bytes=")[0] for key in index})


def _shipped_with_a_base() -> list[str]:
    return sorted(
        path.parent.name
        for path in SHIPPED_ROOT.glob("*/manifest.json")
        if load_source_manifest(path.parent).provider.base_url
    )


def _base_of(dir_name: str) -> str:
    return load_source_manifest(SHIPPED_ROOT / dir_name).provider.base_url


def _its_own(base: str, urls: list[str]) -> list[str]:
    """The recorded URLs a source based at *base* asked: its base, or its base
    and then a path or a query. The corpus writes every URL as it was asked."""
    return [url for url in urls if url == base or url.startswith((base + "/", base + "?"))]


class TestEveryShippedSourceKeepsItsRecordedUrls:
    """The recorded corpus holds what the portals answered to the URLs Curio
    asked them, so each is a URL its source must keep asking."""

    @pytest.mark.parametrize("dir_name", [d for d in _shipped_with_a_base() if d not in (COOK_COUNTY, OVERPASS)])
    def test_its_recorded_urls_are_on_its_base_and_its_hosts_others_are_not(self, dir_name):
        manifest = load_source_manifest(SHIPPED_ROOT / dir_name)
        base = manifest.provider.base_url
        provider = BaseProvider(manifest, None)
        on_its_host = [url for url in _recorded_urls() if urlsplit(url).hostname == urlsplit(base).hostname]
        its_own = _its_own(base, on_its_host)
        assert its_own
        for url in its_own:
            assert provider.assert_on_base(url) == url
        for url in sorted(set(on_its_host) - set(its_own)):
            with pytest.raises(ResourceNotFound, match="outside its own site"):
                provider.assert_on_base(url)

    @pytest.mark.parametrize("url, on", [
        # The request ``test_request_sources.py`` pins for a box in the Loop.
        ("https://gis.cookcountyil.gov/imagery/rest/services/CookOrtho2025/ImageServer/exportImage"
         "?bbox=-87.6305%2C41.8835%2C-87.6295%2C41.8843&bboxSR=4326&imageSR=32616&size=277%2C296"
         "&bandIds=0%2C1%2C2&format=tiff&compression=LZ77&f=image", True),
        # The county's 2024 photos: another service on its host.
        ("https://gis.cookcountyil.gov/imagery/rest/services/CookOrtho2024/ImageServer/exportImage"
         "?bbox=-87.6305%2C41.8835%2C-87.6295%2C41.8843&bboxSR=4326&f=image", False),
    ])
    def test_cook_countys_request_is_on_its_base_and_its_hosts_other_services_are_not(self, url, on):
        provider = BaseProvider(load_source_manifest(SHIPPED_ROOT / COOK_COUNTY), None)
        if on:
            assert provider.assert_on_base(url) == url
        else:
            with pytest.raises(ResourceNotFound, match="outside its own site"):
                provider.assert_on_base(url)

    def test_overpass_and_cook_countys_photos_are_the_shipped_bases_with_no_recorded_urls(self):
        recorded = _recorded_urls()
        assert [d for d in _shipped_with_a_base() if not _its_own(_base_of(d), recorded)] == [COOK_COUNTY, OVERPASS]


class _Answers:
    """A transport that answers every request with one document."""

    def __init__(self, body: str) -> None:
        self.body = body
        self.calls: list[str] = []

    def json_get(self, url, **_kwargs):
        self.calls.append(url)
        return self.body


def _one_package(file_url: str) -> _Answers:
    """A CKAN portal whose one package holds one CSV file at *file_url*."""
    return _Answers(json.dumps({"result": {
        "id": "pkg", "name": "pkg", "title": "A package",
        "resources": [{"id": "file", "name": "file.csv", "format": "CSV", "url": file_url}],
    }}))


#: The recorded layer whose file ArcGIS Hub's Download API made, and where it
#: said the file is.
HUB_LAYER = "855a63a958ec4eb9b39b89c11edb1b8a_0"
HUB_MADE = (
    "https://hub.arcgis.com/api/v3/datasets/855a63a958ec4eb9b39b89c11edb1b8a_0/downloads/data"
    "?format=geojson&spatialRefId=4326&where=1%3D1"
)


class TestEveryCheckOfAUrlAgainstABaseIsTheSame:
    def test_the_file_arcgis_hub_made_where_it_said_is_on_its_site(self):
        provider = build_provider(load_source_manifest(SHIPPED_ROOT / ARCGIS), FixtureDiscoveryTransport(FIXTURES))
        assert provider.download_url(HUB_LAYER, "geojson").made(True) == HUB_MADE

    @pytest.mark.parametrize("result_url,taken", [
        (HUB_MADE, True),
        (HUB_MADE.replace("https://hub.arcgis.com", "HTTPS://HUB.ARCGIS.COM"), True),
        (HUB_MADE.replace("hub.arcgis.com", "hub.arcgis.com:443"), True),
        (HUB_MADE.replace("hub.arcgis.com", "hub.arcgis.com.example.net"), False),
        (HUB_MADE.replace("hub.arcgis.com", "hub.arcgis.com@other.example"), False),
        (HUB_MADE.replace("hub.arcgis.com", "hub.arcgis.com:8443"), False),
    ])
    def test_the_file_arcgis_hub_says_it_made_is_taken_by_the_base_check(self, result_url, taken):
        """ArcGIS Hub's Download API answers where the file it made is
        (``resultUrl``), and the download then asks there, so that address is
        held to the source's base. One off the base is taken only on the
        layer's own service, which the layer's metadata on the base names
        (step 5.24, ``test_arcgis_export.TestAFileOffTheSiteAndTheLayersServiceIsRefused``):
        here every ask answers the same document, which names no layer's
        ``url``, so each one off the base is refused after that one ask, in
        words that say what Curio refused."""
        answers = _Answers(json.dumps({"status": "Completed", "resultUrl": result_url}))
        target = build_provider(load_source_manifest(SHIPPED_ROOT / ARCGIS), answers).download_url(HUB_LAYER, "geojson")
        if taken:
            assert target.made(False) == result_url
            assert answers.calls == [target.url]
        else:
            with pytest.raises(ResourceNotFound, match="^Curio refused to download the file ArcGIS Hub Open Data made: it is "):
                target.made(False)
            assert answers.calls == [
                target.url, f"https://hub.arcgis.com/api/v3/datasets/{HUB_LAYER}?fields[datasets]=url",
            ]

    @pytest.mark.parametrize("url,on_the_portal", [
        ("https://ckan.publishing.service.gov.uk/dataset/pkg/resource/file/download/file.csv", True),
        ("HTTPS://CKAN.PUBLISHING.SERVICE.GOV.UK/dataset/pkg/resource/file/download/file.csv", True),
        ("https://ckan.publishing.service.gov.uk.example.net/file.csv", False),
        ("https://ckan.publishing.service.gov.uk@other.example/file.csv", False),
        ("https://ckan.publishing.service.gov.uk:8443/file.csv", False),
    ])
    def test_a_ckan_file_is_on_its_portal_by_the_base_check(self, url, on_the_portal):
        """A file off the portal is downloaded only where the source allows
        it, so whether a file is on the portal is the base check's to say."""
        manifest = load_source_manifest(SHIPPED_ROOT / CKAN)
        strict = replace(
            manifest,
            capabilities=replace(manifest.capabilities, allow_off_base_distributions=False),
        )
        provider = build_provider(strict, _one_package(url))
        if on_the_portal:
            assert provider.download_url("pkg:file", None).url == url
        else:
            with pytest.raises(ResourceNotFound, match="another host"):
                provider.download_url("pkg:file", None)

    @pytest.mark.parametrize("link,followed", [
        ("https://huggingface.co/api/datasets/x/tree/main?cursor=2", True),
        ("HTTPS://HUGGINGFACE.CO/api/datasets/x/tree/main?cursor=2", True),
        ("https://huggingface.co:443/api/datasets/x/tree/main?cursor=2", True),
        ("https://huggingface.co.example.net/api/datasets/x/tree/main?cursor=2", False),
        ("https://huggingface.co@other.example/api/datasets/x/tree/main?cursor=2", False),
        ("https://huggingface.co:8443/api/datasets/x/tree/main?cursor=2", False),
    ])
    def test_a_hugging_face_listings_next_page_is_followed_by_the_base_check(self, link, followed):
        base = load_source_manifest(SHIPPED_ROOT / HUGGING_FACE).provider.base_url
        assert _next_link({"Link": f'<{link}>; rel="next"'}, base) == (link if followed else None)

    @pytest.mark.parametrize("href,read", [
        ("https://stac.overturemaps.org/2000-01-01.0/buildings/building/00000/00000.json", True),
        ("HTTPS://STAC.OVERTUREMAPS.ORG/2000-01-01.0/buildings/building/00000/00000.json", True),
        ("https://stac.overturemaps.org:443/2000-01-01.0/buildings/building/00000/00000.json", True),
        ("https://stac.overturemaps.org.example.net/00000.json", False),
        ("https://stac.overturemaps.org@other.example/00000.json", False),
        ("https://stac.overturemaps.org:8443/00000.json", False),
    ])
    def test_an_overture_catalog_item_is_read_by_the_base_check(self, href, read):
        answers = _Answers("{}")
        service = build_service(load_source_manifest(SHIPPED_ROOT / OVERTURE), answers)
        if read:
            assert service._json(href) == {}
            assert answers.calls == [href]
        else:
            with pytest.raises(ProviderError, match="pointed off"):
                service._json(href)
            assert answers.calls == []


def _sent(url: str) -> tuple[str, str, int, str] | None:
    """Where requests sends a GET of *url*: the scheme, host, port and path of
    the URL it prepares, as urllib3 reads it, or None when it sends nothing."""
    try:
        prepared = requests.Request("GET", url).prepare().url
    except (requests.exceptions.RequestException, ValueError):
        return None
    sent = parse_url(prepared)
    port = sent.port or {"https": 443, "http": 80}.get(sent.scheme or "")
    return sent.scheme or "", sent.host or "", port, sent.path or "/"


def _without_dot_segments(path: str) -> str:
    """*path* with its ``.`` and ``..`` segments resolved, as a server
    resolves the path of a request it is sent."""
    kept: list[str] = []
    for segment in path.split("/")[1:]:
        if segment == "..":
            kept = kept[:-1]
        elif segment != ".":
            kept.append(segment)
    return "/" + "/".join(kept)


#: A TLS context that loads no certificate store: a connection object is made
#: only to read the host and port it would dial, and never connects.
_NO_CERTIFICATES = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def _sent_by_urllib(url: str) -> tuple[str, str, int, str] | None:
    """Where ``urllib.request`` sends a GET of *url*: the scheme, the host as
    its socket encodes it, the port, and the path of the request line with
    its dot segments resolved; or None when it sends nothing."""
    try:
        request = urllib.request.Request(url)
        connection = http.client.HTTPSConnection(request.host, context=_NO_CERTIFICATES)
        host = connection.host.encode("idna").decode("ascii").lower()
    except (ValueError, UnicodeError, http.client.InvalidURL):
        return None
    path = request.selector.split("?", 1)[0] or "/"
    return request.type, host, connection.port, _without_dot_segments(path)


def _lands_on_the_base(sent_by, url: str, base: str) -> bool:
    """Whether the client that *sent_by* stands for sends *url* to *base*'s
    site: its scheme, host and port, and its path or one under it."""
    sent, site = sent_by(url), sent_by(base)
    if sent is None:
        return True
    root = site[3].rstrip("/")
    under = not root or sent[3] == root or sent[3].startswith(root + "/")
    return sent[:3] == site[:3] and under


class TestBothClientsSendWhatTheCheckLetsThroughToTheBasesSite:
    @pytest.mark.parametrize("sent_by", [_sent, _sent_by_urllib], ids=["requests", "urllib.request"])
    def test_every_url_the_check_lets_through_is_sent_to_the_bases_site(self, sent_by):
        strays = [
            (base, url, sent_by(url))
            for base, url, _on in ALL
            if passes(url, base) and not _lands_on_the_base(sent_by, url, base)
        ]
        assert strays == []
