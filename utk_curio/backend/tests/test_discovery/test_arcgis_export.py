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
of another kind, such as a Document Link (``07.json``), is described as one
with no download.

Step 5.24 of the agent chat plan, item 1. On dev (11-30,
ci-reports/batch-dev-1130, side finding 1) one layer in three,
``bbb26b7d1870430e8d8c3011435fbd9c_0``, failed with "ArcGIS Hub Open Data
returned a URL outside its own site": its Download API answered Completed at
once, with the file on the layer's own ArcGIS Online service
(``services7.arcgis.com/.../FeatureServer/replicafilescache/...``), where the
service keeps the files its createReplica makes. Asked on 12-01, it answered
the same (``fixtures/arcgis/05.json``), and the metadata of the layer's item
names that service as the item's ``url`` (``06.json``); the file there is a
stand-in (``fixtures/download/santa-fe-zip-boundary.geojson``).
Such a file is taken on the layer's own service, by the one check of a URL
against a base (``egress_policy.on_base``), and nowhere else on its host,
which other ArcGIS Online organizations share.

ArcGIS Hub's search has listed items, not layers, since Esri switched off its
older API (12-23), so an id may be an item's alone. It downloads the one layer
its item holds, whatever that layer's number, and an item of several layers
has no download of its own (``08.json``).

Names main lacks are patched with ``raising=False`` or reached through the
routes, so each test fails at its own check on main.
"""

from __future__ import annotations

import json
import time

import pytest

from utk_curio.backend.app.discovery.domain.errors import RateLimited, ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.infrastructure import ratelimit
from utk_curio.backend.app.discovery.infrastructure.transport import (
    DiscoveryTransportError,
    FixtureDiscoveryTransport,
    answered,
)
from utk_curio.backend.app.discovery.providers import build_provider
from utk_curio.backend.tests._support.peers import connected_to
from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, SHIPPED_ROOT
from utk_curio.backend.tests.test_discovery.test_acquire import acquire, wait_for

HUB = "source.esri.hub-opendata@1"
#: The layer whose download failed on dev.
LAYER = "855a63a958ec4eb9b39b89c11edb1b8a_0"
#: An item that is no layer: a Document Link.
DOCUMENT = "a971ab89a5ca4da2ae44b5f55b06edfd"
#: A service of five layers, "Transportation", numbered 1 to 5.
SEVERAL = "6e5c9e97df7c4077b0f85aabea610896"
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
#: What the source asks ArcGIS Hub of the layer: the service its item's metadata names.
SANTA_FE_META = "https://hub.arcgis.com/api/search/v1/collections/all/items/bbb26b7d1870430e8d8c3011435fbd9c"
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


def _misses(monkeypatch, url: str, *failures: Exception) -> list[str]:
    """The asks of *url* meet *failures*, one each, before ArcGIS Hub answers
    it as recorded. Returns the asks of it and for the layer's file, as they
    come."""
    get_page, left, asked = FixtureDiscoveryTransport.get_page, list(failures), []

    def _get_page(self, at, *, credential=None, headers=None):
        if at == url or at.startswith(ITEM):
            asked.append(at)
        if at == url and left:
            raise left.pop(0)
        return get_page(self, at, credential=credential, headers=headers)

    monkeypatch.setattr(FixtureDiscoveryTransport, "get_page", _get_page)
    return asked


def _layers_of(item: str) -> str:
    """Where the source asks ArcGIS Hub which layers *item* holds."""
    return f"https://hub.arcgis.com/api/search/v1/collections/all/items?recordId={item}&fields=layers"


def _item(item: str, layers: list, **said) -> str:
    """ArcGIS Hub's answer there: a feature service that holds *layers*, with
    only what the source reads of it, and *said* in place of any of it."""
    return json.dumps({"type": "FeatureCollection", "features": [{"id": item, "type": "Feature", "properties": {
        "title": "Zip codes", "type": "Feature Service", "layers": layers,
        "url": "https://services.arcgis.com/abc/arcgis/rest/services/Zips/FeatureServer", **said,
    }}]})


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


class TestAnAskWithNoAnswerIsMadeAgain:
    """On dev (12-23) a layer's download ended with "hub.arcgis.com answered
    500" at its first ask, and the same download landed two minutes later. A
    layer a search lists by its item's id alone is looked up before that."""

    #: The layer by its item's id, as a search lists it, and where the source
    #: asks which layer that is.
    BY_ITEM = LAYER.partition("_")[0]
    LOOKUP = _layers_of(BY_ITEM)

    @pytest.fixture(autouse=True)
    def _its_layer(self, monkeypatch):
        layers = (FIXTURES / "contracts" / "hub.arcgis.com-2.json").read_text(encoding="utf-8")
        _answers(monkeypatch, self.LOOKUP, layers)

    @pytest.mark.parametrize(
        ("resource", "missed", "asked"),
        [
            (BY_ITEM, LOOKUP, [LOOKUP, LOOKUP, LOOKUP, EXPORT, POLL]),
            (LAYER, EXPORT, [EXPORT, EXPORT, EXPORT, POLL]),
            (LAYER, POLL, [EXPORT, POLL, POLL, POLL]),
        ],
        ids=["at the look for its layer", "at the first ask", "while the file is made"],
    )
    @pytest.mark.parametrize(
        "failure", [answered(EXPORT, 500), answered(EXPORT, 429), RateLimited("too many requests to this source")],
        ids=["a server error", "too many requests", "Curio's own limit"],
    )
    def test_twice_in_a_row_and_the_file_lands_all_the_same(
        self, client, auth, live, monkeypatch, resource, missed, asked, failure,
    ):
        _asks_again_at_once(monkeypatch)
        met = _misses(monkeypatch, missed, failure, failure)
        job = wait_for(client, auth, acquire(client, auth, HUB, resource, format="geojson").get_json()["jobId"])
        assert job["status"] == "completed", job
        assert met == asked, met

    def test_curios_own_limit_at_the_click_is_waited_out_too(self, client, auth, live, monkeypatch):
        """Used up by searches, it refuses the download before ArcGIS Hub is
        asked for anything."""
        _asks_again_at_once(monkeypatch)
        spend, refused = ratelimit.limiter.check, []

        def _spend(*args, **kwargs):
            if len(refused) < 2:
                refused.append(args)
                raise RateLimited("too many requests to this source")
            return spend(*args, **kwargs)

        monkeypatch.setattr(ratelimit.limiter, "check", _spend)
        job = wait_for(client, auth, acquire(client, auth, HUB, LAYER, format="geojson").get_json()["jobId"])
        assert job["status"] == "completed", job
        assert len(refused) == 2, refused

    @pytest.mark.parametrize(
        ("resource", "missed", "asked"),
        [(BY_ITEM, LOOKUP, [LOOKUP, LOOKUP, LOOKUP]), (LAYER, POLL, [EXPORT, POLL, POLL, POLL])],
        ids=["at the look for its layer", "while the file is made"],
    )
    def test_three_in_a_row_end_the_download_with_what_the_last_one_met(
        self, client, auth, live, monkeypatch, resource, missed, asked,
    ):
        _asks_again_at_once(monkeypatch)
        met = _misses(monkeypatch, missed, answered(missed, 503), answered(missed, 502), answered(missed, 500))
        job = wait_for(client, auth, acquire(client, auth, HUB, resource, format="geojson").get_json()["jobId"])
        assert job["status"] == "failed", job
        assert "hub.arcgis.com answered 500" in job["error"], job["error"]
        assert met == asked, met
        assert _held_from_the_hub(client, auth) == []

    def test_an_answer_between_them_starts_the_count_anew(self, client, auth, live, monkeypatch):
        """Pending is an answer: two misses, Pending, and two more end nothing."""
        _asks_again_at_once(monkeypatch)
        miss = answered(EXPORT, 500)
        _misses(monkeypatch, EXPORT, miss, miss)
        met = _misses(monkeypatch, POLL, miss, miss)
        job = wait_for(client, auth, acquire(client, auth, HUB, LAYER, format="geojson").get_json()["jobId"])
        assert job["status"] == "completed", job
        assert met == [EXPORT, EXPORT, EXPORT, POLL, POLL, POLL], met

    @pytest.mark.parametrize(
        ("resource", "missed"), [(BY_ITEM, LOOKUP), (LAYER, EXPORT)],
        ids=["at the look for its layer", "at the first ask"],
    )
    def test_a_refusal_is_an_answer_and_ends_it_at_once(self, client, auth, live, monkeypatch, resource, missed):
        """Guard: ArcGIS Hub answers 404 for what it does not have."""
        _asks_again_at_once(monkeypatch)
        met = _misses(monkeypatch, missed, answered(missed, 404))
        job = wait_for(client, auth, acquire(client, auth, HUB, resource, format="geojson").get_json()["jobId"])
        assert job["status"] == "failed", job
        assert "hub.arcgis.com answered 404" in job["error"], job["error"]
        assert met == [missed], met

    def test_the_row_says_the_file_is_being_made_once_the_portal_said_so(self, monkeypatch):
        """An ask that got no answer says nothing of the file."""
        from utk_curio.backend.app.discovery.application import acquire as acquire_mod

        happened, answers = [], [answered(EXPORT, 500), None, MADE]
        monkeypatch.setattr(acquire_mod, "_pause", lambda *_: happened.append("a pause"))

        def made(again):
            happened.append(f"an ask, again: {again}")
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        source = load_source_manifest(SHIPPED_ROOT / HUB)
        assert acquire_mod._once_it_is_made(source, made, lambda: None, happened.append) == MADE
        assert happened == [
            "an ask, again: False", "a pause",
            "an ask, again: False", "ArcGIS Hub Open Data is making the file…", "a pause",
            "an ask, again: True",
        ], happened

    @pytest.mark.parametrize(("said", "paused"), [("45", 45.0), ("1", 2.0)], ids=["longer", "shorter"])
    def test_it_is_made_no_sooner_than_the_portal_asks(self, monkeypatch, said, paused):
        """A ``Retry-After`` longer than the download's own pause is waited out."""
        from utk_curio.backend.app.discovery.application import acquire as acquire_mod

        pauses, answers = [], [answered(EXPORT, 429, {"Retry-After": said}), MADE]
        monkeypatch.setattr(acquire_mod, "_pause", lambda seconds, _check: pauses.append(seconds))

        def made(_again):
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        where = acquire_mod._once_it_is_made(load_source_manifest(SHIPPED_ROOT / HUB), made, lambda: None, None)
        assert (where, pauses) == (MADE, [paused])

    def test_a_pause_past_the_time_a_download_waits_ends_it(self, monkeypatch):
        """Nothing would be asked again in that time, so it says at once what
        the portal answered."""
        from utk_curio.backend.app.discovery.application import acquire as acquire_mod

        def made(_again):
            raise answered(EXPORT, 429, {"Retry-After": "3600"})

        monkeypatch.setattr(acquire_mod, "_pause", lambda *_: pytest.fail("the download waited"))
        with pytest.raises(DiscoveryTransportError, match="hub.arcgis.com answered 429"):
            acquire_mod._once_it_is_made(load_source_manifest(SHIPPED_ROOT / HUB), made, lambda: None, None)


class _OneDocument:
    """A transport that answers every request with the same document."""

    def __init__(self, body: str) -> None:
        self.body = body
        self.calls: list[str] = []

    def json_get(self, url, **_kwargs):
        self.calls.append(url)
        return self.body


class TestAnItemArcgisHubMakesNoFileOfSaysSo:
    def test_the_recorded_document_link_is_described_with_no_download(self, client, auth, live):
        body = client.get(f"/api/discovery/sources/{HUB}/resources/{DOCUMENT}", headers=auth).get_json()
        assert body["name"] == "Bike Lanes"
        assert body["acquirable"] is False, body
        assert "Document Link" in (body.get("unavailableReason") or ""), body.get("unavailableReason")

    def test_it_is_not_downloaded_by_its_id_either(self):
        """The download is refused before anything is asked of the Download
        API, in the words the item is described with."""
        provider, transport = _provider()
        said = provider.describe(DOCUMENT).unavailable_reason
        with pytest.raises(ResourceNotFound) as refused:
            provider.download_url(DOCUMENT, "csv")
        assert str(refused.value) == said and "Document Link" in said, said
        assert set(transport.calls) == {_layers_of(DOCUMENT)}, transport.calls

    def test_a_layer_of_a_feature_service_keeps_its_download(self):
        """Guard: the layer's description says nothing against its download."""
        answer = _item(LAYER.partition("_")[0], [{"id": 0, "name": "Zips", "type": "Feature Layer"}],
                       title="Chicago zip code boundary")
        provider = _provider(_OneDocument(answer))[0]
        detail = provider.describe(LAYER)
        assert detail.resource.name == "Chicago zip code boundary"
        assert getattr(detail, "unavailable_reason", None) is None


class TestAnItemsOwnIdDownloadsItsOneLayer:
    """An id that names no layer: the source asks which layers the item holds,
    once, and downloads the one it holds under that layer's number."""

    #: City of Bend's "Bike Lanes": its one layer is numbered 4 (12-23).
    BEND = "d2182fc37d9f43e499c4c695215c647c"
    SERVICE = "https://services5.arcgis.com/JisFYcK2mIVg9ueP/arcgis/rest/services/Bike_Lanes/FeatureServer"
    ITS_LAYER = [{"id": 4, "name": "Bike Lanes", "type": "Feature Layer"}]

    def _transport(self, layers, **said):
        return _ByUrl({_layers_of(self.BEND): _item(self.BEND, layers, **{"url": self.SERVICE, **said})})

    def test_the_layer_is_asked_for_by_its_own_number(self):
        transport = self._transport(self.ITS_LAYER)
        target = _provider(transport)[0].download_url(self.BEND, "csv")
        assert target.url == f"https://hub.arcgis.com/api/download/v1/items/{self.BEND}/csv?redirect=false&layers=4"
        assert target.filename_hint == f"{self.BEND}.csv"
        assert transport.calls == [_layers_of(self.BEND)], transport.calls

    def test_its_file_on_the_layers_own_service_asks_nothing_more(self):
        """The answer that named the layer named its service too."""
        transport = self._transport(self.ITS_LAYER)
        target = _provider(transport)[0].download_url(self.BEND, "csv")
        made = f"{self.SERVICE}/replicafilescache/Bike_Lanes_1.csv"
        transport.answers[target.url] = _completed_at(made)
        assert target.made(False) == made
        assert transport.calls == [_layers_of(self.BEND), target.url], transport.calls

    def test_a_file_anywhere_else_is_refused_all_the_same(self):
        transport = self._transport(self.ITS_LAYER)
        target = _provider(transport)[0].download_url(self.BEND, "csv")
        transport.answers[target.url] = _completed_at(SANTA_FE_MADE)
        with pytest.raises(ResourceNotFound) as refused:
            target.made(False)
        assert str(refused.value).startswith(f"{REFUSED} on services7.arcgis.com,"), str(refused.value)

    def test_a_table_is_a_layer_too(self):
        """ArcGIS Hub lists a service's tables apart, with no kind."""
        transport = self._transport([], server={"tables": [{"id": 2, "name": "Counts"}]})
        target = _provider(transport)[0].download_url(self.BEND, "csv")
        assert target.url.endswith("&layers=2"), target.url

    def test_a_group_of_layers_and_a_raster_are_none(self):
        """A map service lists them with the layers a file is made of."""
        transport = self._transport([
            {"id": 0, "name": "Transportation", "type": "Group Layer"},
            {"id": 1, "name": "Bike_Lanes", "type": "Feature Layer"},
            {"id": 2, "name": "Hillshade", "type": "Raster Layer"},
        ], url=self.SERVICE.replace("FeatureServer", "MapServer"), type="Map Service")
        target = _provider(transport)[0].download_url(self.BEND, "csv")
        assert target.url.endswith("&layers=1"), target.url

    @pytest.mark.parametrize("ending", ["/13", "/13/", "/13\r\n", "/13?f=json"])
    def test_an_item_whose_address_names_a_layer_is_that_layer(self, ending):
        """Some items are one layer of a service they do not hold. Asked for
        another of its layers, ArcGIS Hub makes the file of a dataset that is
        not the item's (12-23)."""
        transport = self._transport(
            [{"id": n, "name": f"Layer_{n}", "type": "Feature Layer"} for n in (0, 13, 14)], url=self.SERVICE + ending,
        )
        provider = _provider(transport)[0]
        assert provider.download_url(self.BEND, "csv").url.endswith("&layers=13")
        assert provider.describe(self.BEND).unavailable_reason is None
        assert provider.describe(f"{self.BEND}_13").unavailable_reason is None
        with pytest.raises(ResourceNotFound):
            provider.describe(f"{self.BEND}_0")

    def test_it_lands_as_the_layers_own_id_does(self, client, auth, live, monkeypatch):
        """Through the routes, on the recorded answers of the layer dev could
        not download: by its item's id, which is what a search lists now."""
        _asks_again_at_once(monkeypatch)
        item = LAYER.partition("_")[0]
        layers = (FIXTURES / "contracts" / "hub.arcgis.com-2.json").read_text(encoding="utf-8")
        _answers(monkeypatch, _layers_of(item), layers)
        job = wait_for(client, auth, acquire(client, auth, HUB, item, format="geojson").get_json()["jobId"])
        assert job["status"] == "completed", job
        assert job["dataset"]["discoverySource"]["resourceId"] == item
        assert job["dataset"]["discoverySource"]["resourceUrl"] == MADE, job["dataset"]["discoverySource"]

    def test_a_layer_held_by_its_old_id_is_found_again(self, client, auth, live, monkeypatch):
        """A dataset downloaded as ``<item>_0`` before: its item's id brings
        the same file, which is held, so nothing is added."""
        _asks_again_at_once(monkeypatch)
        item = LAYER.partition("_")[0]
        layers = (FIXTURES / "contracts" / "hub.arcgis.com-2.json").read_text(encoding="utf-8")
        _answers(monkeypatch, _layers_of(item), layers)
        before = wait_for(client, auth, acquire(client, auth, HUB, LAYER, format="geojson").get_json()["jobId"])
        again = wait_for(client, auth, acquire(client, auth, HUB, item, format="geojson").get_json()["jobId"])
        assert (again["status"], again["alreadyPresent"]) == ("completed", True), again
        assert again["dataset"]["id"] == before["dataset"]["id"]
        assert len(_held_from_the_hub(client, auth)) == 1

    def test_an_unchanged_layer_downloaded_again_is_no_update(self, client, auth, live, monkeypatch):
        """Guard: the file's bytes say whether it changed, never its item's
        date, which this API gives and the older one gave the layer's."""
        _asks_again_at_once(monkeypatch)
        before = wait_for(client, auth, acquire(client, auth, HUB, LAYER, format="geojson").get_json()["jobId"])
        asked = acquire(client, auth, HUB, LAYER, format="geojson", refresh=True).get_json()
        again = wait_for(client, auth, asked["jobId"])
        assert (again["status"], again["unchanged"]) == ("completed", True), again
        assert again["dataset"]["id"] == before["dataset"]["id"]


class TestAnItemOfSeveralLayersHasNoDownloadOfItsOwn:
    """ArcGIS Hub makes a file of one layer. The source takes none for the
    one looked for: it says how many there are and how to list them."""

    HOW = f"search for {SEVERAL} to list them"

    def test_it_is_described_with_no_download_and_refused_in_the_same_words(self):
        provider, transport = _provider()
        said = provider.describe(SEVERAL).unavailable_reason
        assert said.startswith("Transportation holds 5 layers,") and said.endswith(self.HOW), said
        with pytest.raises(ResourceNotFound) as refused:
            provider.download_url(SEVERAL, "csv")
        assert str(refused.value) == said
        assert set(transport.calls) == {_layers_of(SEVERAL)}, transport.calls

    def test_the_download_ends_with_those_words(self, client, auth, live):
        job = wait_for(client, auth, acquire(client, auth, HUB, SEVERAL, format="geojson").get_json()["jobId"])
        assert job["status"] == "failed", job
        assert "holds 5 layers" in job["error"] and self.HOW in job["error"], job["error"]
        assert _held_from_the_hub(client, auth) == []

    def test_each_of_its_layers_keeps_its_download(self):
        provider = _provider()[0]
        assert provider.describe(f"{SEVERAL}_3").unavailable_reason is None
        target = provider.download_url(f"{SEVERAL}_3", "csv")
        assert target.url == f"https://hub.arcgis.com/api/download/v1/items/{SEVERAL}/csv?redirect=false&layers=3"

    def test_a_service_whose_layers_arcgis_hub_does_not_read_says_so(self):
        """A service that is down, or gone: its item names no layer. An id
        that names one is still asked for, as ArcGIS Hub may hold its file."""
        item = "3ef21ecfedda4dc484585adaf8e30ebc"
        provider = _provider(_OneDocument(_item(item, [])))[0]
        said = provider.describe(item).unavailable_reason
        assert said == "ArcGIS Hub reads no layer of Zip codes now, so it makes no file of it"
        with pytest.raises(ResourceNotFound) as refused:
            provider.download_url(item, "csv")
        assert str(refused.value) == said
        assert provider.describe(f"{item}_0").unavailable_reason is None
        assert provider.download_url(f"{item}_0", "csv").url.endswith("&layers=0")

    def test_an_item_arcgis_hub_does_not_hold_is_not_found(self):
        provider = _provider(_OneDocument('{"type": "FeatureCollection", "features": []}'))[0]
        for asked in (provider.describe, lambda resource_id: provider.download_url(resource_id, "csv")):
            with pytest.raises(ResourceNotFound, match="is not on ArcGIS Hub Open Data"):
                asked("0" * 32)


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
    """ArcGIS Hub's metadata of the Santa Fe layer's item, with *url* for its
    ``url`` (left out when None)."""
    properties = {"title": "Santa Fe Zip Code Boundary", **({} if url is None else {"url": url})}
    return json.dumps({"id": SANTA_FE.partition("_")[0], "type": "Feature", "properties": properties})


def _santa_fe(result_url: str, layer_url=SANTA_FE_SERVICE) -> tuple:
    """The Santa Fe layer's download, its Download API answering that the file
    is at *result_url* and its item's metadata naming *layer_url* as its own."""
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
        """The layer's service is read from its item's metadata on ArcGIS Hub's
        own site, asked for after the Download API named a file off that
        site."""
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
    @pytest.mark.parametrize("layer_url", [SANTA_FE_SERVICE, f"{SANTA_FE_SERVICE}/0"],
                             ids=["the-service", "the-layer"])
    def test_a_file_on_the_layers_own_service_is_taken(self, result_url, layer_url):
        """Whether the item's address names the service or a layer of it."""
        target, transport = _santa_fe(result_url, layer_url)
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
    def __init__(self, status, headers, body):
        self.status_code = status
        self.headers = dict(headers)
        self.raw = connected_to(body=body)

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
