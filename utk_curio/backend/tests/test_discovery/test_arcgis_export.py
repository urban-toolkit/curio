"""The ArcGIS Hub Open Data source downloads the file ArcGIS Hub makes on request.

Step 5.20 of the agent chat plan, item 3. On dev (11-28,
ci-reports/lean-chat-dev-1128) the pick of the layer
``855a63a958ec4eb9b39b89c11edb1b8a_0``, which the source had described,
failed with "hub.arcgis.com answered 404". The source asked
``/api/v3/datasets/<id>/downloads/data`` for the file, where ArcGIS Hub serves
only a file its Download API has made. That API makes a layer's file on
request, as Esri's own client asks it (hub.js
``packages/common/src/downloads/_internal/file-url-fetchers/fetchHubApiDownloadFile.ts``
at 72f2917ceb): ``/api/download/v1/items/<item>/<format>?redirect=false&layers=<layer>``
answers where the file stands, asked again with ``trackCacheUpdate=true``
until the file is made, and then where it is (``resultUrl``). Asked for that
layer on 11-30, it answered Pending at 14:56Z and Completed at 15:17Z, with
the file's address (``fixtures/arcgis/03.json`` and ``04.json``); the file
there is a stand-in (``fixtures/download/chicago-zip-boundary.geojson``).

The Download API makes the file of a layer of a map or feature service alone
(hub.js ``canUseHubDownloadSystem.ts`` and ``canUseCreateReplica.ts``): an item
of another kind, such as the Document Link the recorded search answers first,
is described as one with no download.

Step 5.24 of the agent chat plan, item 1. On dev (11-30,
ci-reports/batch-dev-1130, side finding 1) one layer in three,
``bbb26b7d1870430e8d8c3011435fbd9c_0``, failed with "ArcGIS Hub Open Data
returned a URL outside its own site": its Download API answered Completed at
once, with the file on the layer's own ArcGIS Online service
(``services7.arcgis.com/.../FeatureServer/replicafilescache/...``), where the
service keeps the files its createReplica makes. Asked on 12-01, it answered
the same (``fixtures/arcgis/05.json``), and the layer's metadata names that
service as the layer's ``url`` (``06.json``, asked for that field alone); the
file there is a stand-in (``fixtures/download/santa-fe-zip-boundary.geojson``).
Such a file is taken on the layer's own service, by the one check of a URL
against a base (``egress_policy.on_base``), and nowhere else on its host,
which other ArcGIS Online organizations share.

Names main lacks are patched with ``raising=False`` or reached through the
routes, so each test fails at its own check on main.
"""

from __future__ import annotations

import json
import time

import pytest

from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport
from utk_curio.backend.app.discovery.providers import build_provider
from utk_curio.backend.tests._support.peers import connected_to
from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, SHIPPED_ROOT
from utk_curio.backend.tests.test_discovery.test_acquire import acquire, wait_for

HUB = "source.esri.hub-opendata@1"
#: The layer whose download failed on dev.
LAYER = "855a63a958ec4eb9b39b89c11edb1b8a_0"
#: The item the recorded search answers first: a Document Link.
DOCUMENT = "a971ab89a5ca4da2ae44b5f55b06edfd"
ITEM = "https://hub.arcgis.com/api/download/v1/items/855a63a958ec4eb9b39b89c11edb1b8a"
#: The first ask of the layer's GeoJSON, as Esri's client asks it.
EXPORT = f"{ITEM}/geojson?redirect=false&layers=0&spatialRefId=4326"
#: Each ask after the first.
POLL = f"{EXPORT}&trackCacheUpdate=true"
#: Where ArcGIS Hub said the file it made is.
MADE = (
    "https://hub.arcgis.com/api/v3/datasets/855a63a958ec4eb9b39b89c11edb1b8a_0/downloads/data"
    "?format=geojson&spatialRefId=4326&where=1%3D1"
)

#: The layer whose file ArcGIS Hub keeps on the layer's own service (dev, 11-30).
SANTA_FE = "bbb26b7d1870430e8d8c3011435fbd9c_0"
#: The first ask of its GeoJSON.
SANTA_FE_ASK = (
    "https://hub.arcgis.com/api/download/v1/items/bbb26b7d1870430e8d8c3011435fbd9c/geojson"
    "?redirect=false&layers=0&spatialRefId=4326"
)
#: What the source asks ArcGIS Hub of the layer: the service its metadata names.
SANTA_FE_META = "https://hub.arcgis.com/api/v3/datasets/bbb26b7d1870430e8d8c3011435fbd9c_0?fields[datasets]=url"
#: The layer's own service, as that metadata names it, up to its FeatureServer.
SANTA_FE_SERVICE = (
    "https://services7.arcgis.com/p0Gk2nDbPs7KEqSZ/arcgis/rest/services/CityZipCodeBoundary_1/FeatureServer"
)
#: Where ArcGIS Hub said the file it made is: on that service.
SANTA_FE_MADE = f"{SANTA_FE_SERVICE}/replicafilescache/CityZipCodeBoundary_1_2764593636677654684.geojson"
#: The words of a file's address Curio refuses, which say what Curio refused.
REFUSED = "Curio refused to download the file ArcGIS Hub Open Data made: it is"


@pytest.fixture()
def auth(user_and_token):
    return {"Authorization": f"Bearer {user_and_token[1]}"}


@pytest.fixture()
def live(app, shipped_root, fixture_corpus):
    return app


def _provider(transport=None):
    manifest = load_source_manifest(SHIPPED_ROOT / HUB)
    transport = transport or FixtureDiscoveryTransport(FIXTURES)
    return build_provider(manifest, transport), transport


def _asks_again_at_once(monkeypatch, *, within: float | None = None) -> None:
    """A download asks a portal that makes its file again after a short
    pause, under the source's limit of requests a minute, and gives up after
    *within* seconds when given."""
    from utk_curio.backend.app.discovery.application import acquire as acquire_mod

    monkeypatch.setattr(acquire_mod, "FIRST_PAUSE_S", 0.05, raising=False)
    monkeypatch.setattr(acquire_mod, "LONGEST_PAUSE_S", 0.05, raising=False)
    if within is not None:
        monkeypatch.setattr(acquire_mod, "MADE_WITHIN_S", within, raising=False)


def _answers(monkeypatch, url: str, body: str) -> None:
    """ArcGIS Hub answers *url* with *body*, in place of what it answered."""
    get_page = FixtureDiscoveryTransport.get_page

    def _get_page(self, asked, *, credential=None, headers=None):
        if asked == url:
            self.calls.append(asked)
            return body, {"Content-Type": "application/json"}
        return get_page(self, asked, credential=credential, headers=headers)

    monkeypatch.setattr(FixtureDiscoveryTransport, "get_page", _get_page)


def _held_from_the_hub(client, auth) -> list[dict]:
    items = client.get("/api/datasets/catalog", headers=auth).get_json()["items"]
    return [item for item in items if (item.get("discoverySource") or {}).get("sourceId") == HUB]


class TestTheDownloadAsksArcgisHubToMakeTheFile:
    def test_a_layers_download_names_its_export_and_asks_nothing_yet(self):
        provider, transport = _provider()
        target = provider.download_url(LAYER, "geojson")
        assert target.url == EXPORT, target.url
        assert target.declared_format == "geojson"
        assert transport.calls == [], "naming the download cost a request"

    def test_a_csv_export_names_no_spatial_reference(self):
        """Esri's client names one for GeoJSON and KML alone, the formats that
        hold only WGS 84."""
        provider = _provider()[0]
        assert provider.download_url(LAYER, "csv").url == f"{ITEM}/csv?redirect=false&layers=0"


class TestTheFileLandsOnceArcgisHubMadeIt:
    def test_the_layer_dev_could_not_download_lands_once_its_file_is_made(self, client, auth, live, monkeypatch):
        _asks_again_at_once(monkeypatch)
        job = wait_for(client, auth, acquire(client, auth, HUB, LAYER, format="geojson").get_json()["jobId"])
        assert job["status"] == "completed", job
        dataset = job["dataset"]
        assert dataset["format"] == "geojson"
        assert dataset["featureCount"] == 1
        # The dataset names the file it was made from, which its details link.
        assert dataset["discoverySource"]["resourceUrl"] == MADE, dataset["discoverySource"]
        assert dataset["discoverySource"]["finalUrl"] == MADE, dataset["discoverySource"]

    def test_a_file_arcgis_hub_is_still_making_is_never_taken_for_it(self, client, auth, live, monkeypatch):
        """Every ask answers Pending, as the first one did: the download
        gives up, saying so, and nothing reaches the Data Catalog. Its
        answer is a JSON document, which a GeoJSON download would take."""
        _asks_again_at_once(monkeypatch, within=0.3)
        with open(FIXTURES / "arcgis" / "03.json", encoding="utf-8") as pending:
            _answers(monkeypatch, POLL, pending.read())
        job = wait_for(client, auth, acquire(client, auth, HUB, LAYER, format="geojson").get_json()["jobId"])
        assert job["status"] == "failed", job
        assert "was still making the file" in job["error"], job["error"]
        assert _held_from_the_hub(client, auth) == []

    def test_a_file_arcgis_hub_could_not_make_says_so(self, client, auth, live, monkeypatch):
        """Esri's client reads a failure from the answer's status, which
        ArcGIS Hub sends with a 200."""
        _asks_again_at_once(monkeypatch)
        _answers(monkeypatch, POLL, json.dumps({"status": "Failed"}))
        job = wait_for(client, auth, acquire(client, auth, HUB, LAYER, format="geojson").get_json()["jobId"])
        assert job["status"] == "failed", job
        assert "could not make the file" in job["error"], job["error"]
        assert _held_from_the_hub(client, auth) == []


class _OneDocument:
    """A transport that answers every request with the same document."""

    def __init__(self, body: str) -> None:
        self.body = body
        self.calls: list[str] = []

    def json_get(self, url, **_kwargs):
        self.calls.append(url)
        return self.body


#: ArcGIS Hub's description of a layer of a feature service, with only the
#: attributes the source reads.
A_LAYER = {"data": {"id": LAYER, "type": "dataset", "attributes": {
    "name": "Chicago zip code boundary", "access": "public", "type": "Feature Service",
    "url": "https://services.arcgis.com/abc/arcgis/rest/services/Zips/FeatureServer/0",
    "layer": {"id": 0, "name": "Zips"}, "fields": [{"name": "ZIP", "type": "esriFieldTypeString"}],
}}}


class TestAnItemArcgisHubMakesNoFileOfSaysSo:
    def test_the_recorded_document_link_is_described_with_no_download(self, client, auth, live):
        body = client.get(f"/api/discovery/sources/{HUB}/resources/{DOCUMENT}", headers=auth).get_json()
        assert body["name"] == "Bike Lanes"
        assert body["acquirable"] is False, body
        assert "Document Link" in (body.get("unavailableReason") or ""), body.get("unavailableReason")

    def test_a_layer_of_a_feature_service_keeps_its_download(self):
        """Guard: the layer's description says nothing against its download."""
        provider = _provider(_OneDocument(json.dumps(A_LAYER)))[0]
        detail = provider.describe(LAYER)
        assert detail.resource.name == "Chicago zip code boundary"
        assert getattr(detail, "unavailable_reason", None) is None


class _ByUrl:
    """A transport that answers each URL with its own document, and any other
    with an empty one."""

    def __init__(self, answers: dict) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def json_get(self, url, **_kwargs):
        self.calls.append(url)
        return self.answers.get(url, "{}")


def _completed_at(result_url: str) -> str:
    """The Download API's answer that the file is made, at *result_url*."""
    return json.dumps({"message": "Download is available at the result url.", "status": "Completed",
                       "resultUrl": result_url})


def _layer_at(url) -> str:
    """ArcGIS Hub's metadata of the Santa Fe layer, its ``url`` alone, as
    *url* (left out when None)."""
    attributes = {"errors": []} if url is None else {"errors": [], "url": url}
    return json.dumps({"data": {"id": SANTA_FE, "type": "dataset", "attributes": attributes}})


def _santa_fe(result_url: str, layer_url=f"{SANTA_FE_SERVICE}/0") -> tuple:
    """The Santa Fe layer's download, its Download API answering that the file
    is at *result_url* and its metadata naming *layer_url* as the layer's."""
    transport = _ByUrl({SANTA_FE_ASK: _completed_at(result_url), SANTA_FE_META: _layer_at(layer_url)})
    return _provider(transport)[0].download_url(SANTA_FE, "geojson"), transport


class TestAFileKeptOnTheLayersOwnServiceLands:
    def test_the_layer_dev_refused_lands_from_its_own_service(self, client, auth, live, monkeypatch):
        """The dev check's layer, on its recorded answers: the file lands,
        and the dataset names the file it was made from."""
        _asks_again_at_once(monkeypatch)
        job = wait_for(client, auth, acquire(client, auth, HUB, SANTA_FE, format="geojson").get_json()["jobId"])
        assert job["status"] == "completed", job
        dataset = job["dataset"]
        assert (dataset["format"], dataset["featureCount"]) == ("geojson", 1), dataset
        assert dataset["discoverySource"]["resourceUrl"] == SANTA_FE_MADE, dataset["discoverySource"]

    def test_it_asks_arcgis_hub_for_the_layers_service_once_and_takes_the_file_there(self):
        """The layer's service is read from its metadata on ArcGIS Hub's own
        site, asked for that field alone, after the Download API named a file
        off that site."""
        provider, transport = _provider()
        target = provider.download_url(SANTA_FE, "geojson")
        assert target.made(False) == SANTA_FE_MADE
        assert transport.calls == [SANTA_FE_ASK, SANTA_FE_META], transport.calls

    @pytest.mark.parametrize("result_url", [
        SANTA_FE_MADE,
        SANTA_FE_MADE.replace("https://services7.arcgis.com", "HTTPS://SERVICES7.ARCGIS.COM"),
        SANTA_FE_MADE.replace("services7.arcgis.com", "services7.arcgis.com:443"),
        f"{SANTA_FE_SERVICE}/replicafilescache/CityZipCodeBoundary_1_2764593636677654684.csv",
    ], ids=["as-recorded", "upper-case-host", "default-port", "another-file-of-the-service"])
    def test_a_file_on_the_layers_own_service_is_taken(self, result_url):
        target, transport = _santa_fe(result_url)
        assert target.made(False) == result_url
        assert transport.calls == [SANTA_FE_ASK, SANTA_FE_META], transport.calls

    def test_a_file_on_arcgis_hubs_own_site_asks_nothing_more(self):
        """Guard, green on main: a file the Download API keeps on ArcGIS
        Hub's own site costs no ask of the layer's service."""
        target, transport = _santa_fe(MADE)
        assert target.made(False) == MADE
        assert transport.calls == [SANTA_FE_ASK], transport.calls


class TestAFileOffTheSiteAndTheLayersServiceIsRefused:
    """Curio downloads a file the Download API made only from ArcGIS Hub's own
    site or from the layer's own service, as the layer's metadata on that
    site names it, compared as one URL is compared with a base
    (``egress_policy.on_base``): never another service or organization on
    the same ArcGIS Online host, which many share. The refusal says what
    Curio refused, and never that ArcGIS Hub erred."""

    @pytest.mark.parametrize("result_url", [
        SANTA_FE_MADE.replace("p0Gk2nDbPs7KEqSZ", "zZ9yOtherOrgQq01"),
        SANTA_FE_MADE.replace("CityZipCodeBoundary_1/", "CityZipCodeBoundary_10/"),
        SANTA_FE_MADE.replace("/FeatureServer/replicafilescache/", "/FeatureServer/../../Other/FeatureServer/"),
        SANTA_FE_MADE.replace("/FeatureServer/replicafilescache/", "/FeatureServer/%2e%2e/%2e%2e/Other/FeatureServer/"),
        SANTA_FE_MADE.replace("services7.arcgis.com", "services7.arcgis.com@other.example"),
        SANTA_FE_MADE.replace("services7.arcgis.com", "services7.arcgis.com:8443"),
        SANTA_FE_MADE.replace("https://", "http://"),
        SANTA_FE_MADE.replace("services7.arcgis.com", "services9.arcgis.com"),
        SANTA_FE_MADE.replace("services7.arcgis.com", "services7.arcgis.com.example.net"),
        f"{SANTA_FE_SERVICE.rsplit('/', 1)[0]}/MapServer/replicafilescache/x.geojson",
        "https://other.example/replicafilescache/x.geojson",
    ], ids=["another-organization", "a-service-of-a-longer-name", "dot-segments", "escaped-dot-segments",
            "a-user-name", "another-port", "plain-http", "another-host", "a-longer-host",
            "the-services-map-server", "another-site"])
    def test_a_file_anywhere_else_is_refused_saying_what_curio_refused(self, result_url):
        target, transport = _santa_fe(result_url)
        with pytest.raises(ResourceNotFound) as refused:
            target.made(False)
        said = str(refused.value)
        assert said.startswith(REFUSED), said
        assert "or from the layer's own service" in said, said
        assert "returned a URL outside its own site" not in said, said
        assert transport.calls == [SANTA_FE_ASK, SANTA_FE_META], transport.calls

    @pytest.mark.parametrize("layer_url,result_url", [
        (None, SANTA_FE_MADE),
        ("https://www.parkdc.com/pages/parking-basics", "https://www.parkdc.com/pages/parking-basics/x.geojson"),
        ("https://other.example/page?at=/FeatureServer", "https://other.example/page/x.geojson"),
        (f"{SANTA_FE_SERVICE.rsplit('/', 1)[0]}/ImageServer",
         f"{SANTA_FE_SERVICE.rsplit('/', 1)[0]}/ImageServer/replicafilescache/x.geojson"),
        (f"{SANTA_FE_SERVICE}/0".replace("https://", "http://"), SANTA_FE_MADE.replace("https://", "http://")),
        (f"{SANTA_FE_SERVICE}/0".replace("services7.arcgis.com", "services7.arcgis.com@other.example"),
         SANTA_FE_MADE.replace("services7.arcgis.com", "services7.arcgis.com@other.example")),
    ], ids=["no-url", "a-page", "a-service-in-the-query", "an-image-service", "a-plain-http-service", "a-user-name"])
    def test_a_layer_whose_metadata_names_no_service_of_its_own_takes_no_file_off_the_site(self, layer_url, result_url):
        """The file the Download API named is where the layer's own service
        would keep it, under the layer's ``url``, but that ``url`` names no
        https map or feature service, by a segment of its path: nothing off
        ArcGIS Hub's site is taken."""
        target, transport = _santa_fe(result_url, layer_url)
        with pytest.raises(ResourceNotFound) as refused:
            target.made(False)
        assert str(refused.value).startswith(REFUSED), str(refused.value)
        assert transport.calls == [SANTA_FE_ASK, SANTA_FE_META], transport.calls

    def test_the_refusal_ends_the_download_with_those_words(self, client, auth, live, monkeypatch):
        """Through the routes, as the dev check met it: the job fails with the
        words that say what Curio refused, and nothing reaches the Data
        Catalog."""
        _asks_again_at_once(monkeypatch)
        elsewhere = SANTA_FE_MADE.replace("p0Gk2nDbPs7KEqSZ", "zZ9yOtherOrgQq01")
        _answers(monkeypatch, SANTA_FE_ASK, _completed_at(elsewhere))
        job = wait_for(client, auth, acquire(client, auth, HUB, SANTA_FE, format="geojson").get_json()["jobId"])
        assert job["status"] == "failed", job
        assert job["error"].startswith(f"{REFUSED} on services7.arcgis.com,"), job["error"]
        assert "outside its own site" not in job["error"], job["error"]
        assert _held_from_the_hub(client, auth) == []


class _Wire:
    """The egress session's request (``egress._session_request``) for the
    real transport: answers by URL, from a public peer, and records what was
    asked. No socket is opened."""

    def __init__(self, routes: dict) -> None:
        self.routes = routes
        self.sent: list[str] = []

    def __call__(self, method, url, **_kwargs):
        self.sent.append(url)
        status, headers, body = self.routes[url]
        return _WireResponse(status, headers, body)


class _WireResponse:
    raw = connected_to()

    def __init__(self, status, headers, body):
        self.status_code = status
        self.headers = dict(headers)
        self._body = body

    def iter_content(self, chunk_size=8192):
        yield self._body

    def close(self):
        pass


class TestTheFileOnTheLayersServiceStillPassesTheAddressPolicy:
    """A file taken on the layer's own service is downloaded as every file is,
    through the address policy, which refuses a host that resolves to an
    address that is not public."""

    @pytest.mark.parametrize("address,lands", [("93.184.216.34", True), ("10.0.0.7", False)],
                             ids=["public", "private"])
    def test_its_host_is_resolved_and_held_to_the_policy(self, monkeypatch, address, lands):
        from utk_curio.backend.app.agents.infrastructure import egress
        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure import transport as discovery_transport

        monkeypatch.setattr(egress_policy, "_default_resolver",
                            lambda host: [address] if host == "services7.arcgis.com" else ["93.184.216.34"])
        wire = _Wire({
            SANTA_FE_ASK: (200, {"Content-Type": "application/json"}, _completed_at(SANTA_FE_MADE).encode()),
            SANTA_FE_META: (200, {"Content-Type": "application/json"}, _layer_at(f"{SANTA_FE_SERVICE}/0").encode()),
            SANTA_FE_MADE: (200, {"Content-Type": "application/geo+json"}, b'{"type": "FeatureCollection"}'),
        })
        monkeypatch.setattr(egress, "_session_request", wire)
        live_transport = discovery_transport.HttpDiscoveryTransport()
        where = _provider(live_transport)[0].download_url(SANTA_FE, "geojson").made(False)
        assert where == SANTA_FE_MADE
        out: list[bytes] = []
        if lands:
            live_transport.download(where, out.append, max_bytes=1000)
            assert b"".join(out) == b'{"type": "FeatureCollection"}'
            assert wire.sent[-1] == SANTA_FE_MADE
        else:
            with pytest.raises(egress_policy.EgressRefused, match="non-public address"):
                live_transport.download(where, out.append, max_bytes=1000)
            assert SANTA_FE_MADE not in wire.sent and out == []


def test_who_asks_to_hear_of_a_downloads_end_hears_of_it(client, auth, live, user_and_token):
    """The Discovery Catalog tells whoever asked when a download job ends,
    once, whether it ended before they asked or after: what settles a pick
    whose download outlasted the confirmation's wait (the agents'
    ``proposals/acquire.py``). A job of another account is none of theirs."""
    from utk_curio.backend.app.discovery.service import DiscoveryService

    user = user_and_token[0]
    started = acquire(client, auth, HUB, "0" * 32 + "_7", format="geojson").get_json()
    heard: list[dict] = []
    service = DiscoveryService(str(user.id), user=user)
    assert service.when_job_ends(started["jobId"], heard.append) is True
    assert DiscoveryService("someone-else").when_job_ends(started["jobId"], heard.append) is False
    job = wait_for(client, auth, started["jobId"])
    deadline = time.monotonic() + 10
    while not heard and time.monotonic() < deadline:
        time.sleep(0.02)
    assert [row["status"] for row in heard] == [job["status"]], heard
    again: list[dict] = []
    assert service.when_job_ends(started["jobId"], again.append) is True
    assert [row["status"] for row in again] == [job["status"]], again
