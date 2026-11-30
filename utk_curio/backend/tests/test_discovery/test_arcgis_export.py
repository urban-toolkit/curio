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

Names main lacks are patched with ``raising=False`` or reached through the
routes, so each test fails at its own check on main.
"""

from __future__ import annotations

import json
import time

import pytest

from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport
from utk_curio.backend.app.discovery.providers import build_provider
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
