"""What the ArcGIS Hub Open Data source asks of ArcGIS Hub, and how a person
reaches each layer of what it lists.

On 12-23 every search of the source failed, and every page of a dataset with
it: Esri had switched off the API it asked, ``/api/v3/datasets``, which
answers 410 on every ArcGIS Hub site. What answers is its search API,
``/api/search/v1``, which lists items: a service is one item however many
layers it holds, where the older API listed each layer apart. So a search for
an item lists its layers, and the ids people already have, ``<item>_<n>`` and
``<item>``, keep their page and their download.

The answers are recorded (``fixtures/arcgis/``), or made up in their shape
(:class:`_Hub`). The size of a search is held in ``test_providers.py``, the
downloads in ``test_arcgis_export.py``, the source's check in
``test_source_checks.py``.
"""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import pytest

from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.domain.resource import SearchQuery
from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport, answered
from utk_curio.backend.app.discovery.providers import arcgis, build_provider
from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, SHIPPED_ROOT

SOURCE = "source.esri.hub-opendata@1"
SITE = "https://hub.arcgis.com"
#: Where an ArcGIS Hub site describes its items: any one, by its id.
ITEMS = "/api/search/v1/collections/all/items"
#: The search for the items hub.arcgis.com offers as data.
SEARCH = f"{SITE}/api/search/v1/collections/dataset/items"

ITEM = "0123456789abcdef0123456789abcdef"
SERVICE = "https://services.arcgis.com/abc/arcgis/rest/services/Lanes/FeatureServer"

#: A recorded service of five layers, the City of Centennial's Transportation.
SEVERAL = "6e5c9e97df7c4077b0f85aabea610896"
ITS_LAYERS = [
    (f"{SEVERAL}_1", "Existing Sharrow"), (f"{SEVERAL}_2", "Off Street"), (f"{SEVERAL}_3", "Bike Lanes & Routes"),
    (f"{SEVERAL}_4", "Metro Trails"), (f"{SEVERAL}_5", "Centennial Centerlines Volume Capacity"),
]
#: The one ask that names them.
ASKS_ITS_LAYERS = f"{SITE}{ITEMS}?recordId={SEVERAL}&fields=layers"


def _entry(item_id: str, **said) -> dict:
    """An item as ArcGIS Hub lists one, a feature service, with *said* in
    place of any of its words."""
    return {"id": item_id, "type": "Feature", "properties": {
        "title": "Bike lanes", "type": "Feature Service", "typeKeywords": ["Feature Service", "Singlelayer"],
        "url": SERVICE, "owner": "someone", "modified": 1700000000000, **said,
    }}


class _Hub:
    """ArcGIS Hub as a transport, holding *entries*. Its search answers the
    page it is asked for, and that *matched* match; it lists an item's layers
    only when asked for them. Its Download API answers that the file is made,
    on the item's own service. Its older API answers 410, as everywhere since
    12-23. Keeps each URL asked."""

    def __init__(self, *entries: dict, matched: int | None = None) -> None:
        self.entries = entries
        self.matched = len(entries) if matched is None else matched
        self.calls: list[str] = []

    def json_get(self, url, **_kwargs):
        self.calls.append(url)
        at, _, query = url.partition("?")
        asked = parse_qs(query)
        if at.startswith(f"{SITE}/api/download/v1/items/"):
            return json.dumps({"status": "Completed", "resultUrl": f"{SERVICE}/replicafilescache/Lanes_1.csv"})
        if at.startswith(f"{SITE}{ITEMS}/"):
            return json.dumps(next(entry for entry in self.entries if at.endswith(entry["id"])))
        if at not in (SEARCH, f"{SITE}{ITEMS}"):
            raise answered(url, 410)
        if "recordId" in asked:
            found = [entry for entry in self.entries if entry["id"] == asked["recordId"][0]]
        else:
            first = int(asked["startindex"][0]) - 1
            found = self.entries[first:first + int(asked["limit"][0])]
        if asked.get("fields") != ["layers"]:
            found = [{**entry, "properties": {**entry["properties"]}} for entry in found]
            for entry in found:
                entry["properties"].pop("layers", None)
        return json.dumps({"type": "FeatureCollection", "numberMatched": self.matched, "features": list(found)})


def _provider(transport=None):
    transport = transport or FixtureDiscoveryTransport(FIXTURES)
    return build_provider(load_source_manifest(SHIPPED_ROOT / SOURCE), transport), transport


class TestASearchListsFeatureServices:
    def test_it_asks_once_for_twenty_feature_services_at_most(self):
        """ArcGIS Hub sends each item with its whole description and license,
        so a page is what fits the transport's bound: 20 of the heaviest."""
        provider, hub = _provider(_Hub(*(_entry(f"{n:032x}") for n in range(1, 61))))
        page = provider.search(SearchQuery(text="bike lanes & paths", limit=50))
        assert hub.calls == [f"{SEARCH}?limit=20&startindex=1&type=Feature%20Service&q=bike%20lanes%20%26%20paths"]
        assert (len(page.resources), page.next_cursor, page.total_hint) == (20, "21", 60)

    def test_a_search_with_no_words_asks_for_any_feature_service(self):
        provider, hub = _provider(_Hub(_entry(ITEM)))
        page = provider.search(SearchQuery(text="  ", limit=5))
        assert hub.calls == [f"{SEARCH}?limit=5&startindex=1&type=Feature%20Service"]
        assert (len(page.resources), page.next_cursor) == (1, None)

    def test_no_page_is_offered_past_the_10000_items_arcgis_hub_goes_to(self):
        """A page past them answers 500, and it counts no more matches than
        that (12-23), so 10,000 is no count to show."""
        provider = _provider(_Hub(*(_entry(f"{n:032x}") for n in range(1, 10_041)), matched=10_000))[0]
        assert provider.search(SearchQuery(text="water", cursor="9961")).next_cursor == "9981"
        last = provider.search(SearchQuery(text="water", cursor="9981"))
        assert (len(last.resources), last.next_cursor, last.total_hint) == (20, None, None)

    def test_a_row_reads_as_arcgis_hubs_own_page_does(self):
        """Its name with a space for each underscore, its description as
        plain words, its organization before the account that owns it, whose
        name is often a person's mail address, and its date as an ISO time."""
        provider = _provider(_Hub(_entry(
            ITEM, title="SVI2020_US_tract", description="<p>Lanes&nbsp;&amp; paths<br>of the city</p>",
            source="City of Springfield", owner="someone@example.org_city",
        )))[0]
        [row] = provider.search(SearchQuery(text="lanes")).resources
        assert (row.resource_id, row.name, row.description) == (ITEM, "SVI2020 US tract", "Lanes & paths of the city")
        assert (row.publisher, row.updated_at) == ("City of Springfield", "2023-11-14T22:13:20Z")
        assert row.landing_url == f"{SITE}/datasets/{ITEM}"

    @pytest.mark.parametrize("address", ["MapServer/13", "FeatureServer/13/", "FeatureServer/13\r\n"])
    def test_a_row_of_an_item_that_is_one_layer_of_a_service_names_that_layer(self, address):
        """Its download is then that layer's, never another of the service's."""
        provider = _provider(_Hub(_entry(ITEM, url=SERVICE.replace("FeatureServer", address))))[0]
        [row] = provider.search(SearchQuery(text="lanes")).resources
        assert row.resource_id == f"{ITEM}_13"

    def test_a_row_of_a_service_of_several_layers_says_how_to_list_them(self):
        """The recorded search, whose answer says of a service's layers no
        more than that there are several."""
        rows = _provider()[0].search(SearchQuery(text="bike lanes")).resources
        several = [row for row in rows if "several layers" in row.description]
        assert [row.publisher for row in several] == ["City of Detroit", "City of Seattle ArcGIS Online"]
        for row in several:
            assert row.description.startswith(
                f"Holds several layers, each a download of its own: search for {row.resource_id} to list them."
            ), row.description


class TestASearchForAnItemListsItsLayers:
    @pytest.mark.parametrize("text", [
        SEVERAL,
        f" https://hub.arcgis.com/datasets/{SEVERAL}/explore ",
        f"https://www.arcgis.com/home/item.html?id={SEVERAL}",
    ], ids=["its-id", "its-page", "its-page-on-arcgis-online"])
    def test_each_of_a_services_layers_is_a_row(self, text):
        """What the older API's search did, a layer a row, from one ask."""
        provider, transport = _provider()
        page = provider.search(SearchQuery(text=text))
        assert [(row.resource_id, row.name) for row in page.resources] == ITS_LAYERS
        assert all(row.description.startswith("A layer of Transportation. ") for row in page.resources)
        assert (page.total_hint, page.next_cursor) == (5, None)
        assert transport.calls == [ASKS_ITS_LAYERS]

    def test_a_layers_own_id_lists_that_layer(self):
        page = _provider()[0].search(SearchQuery(text=f"https://hub.arcgis.com/datasets/{SEVERAL}_3/about"))
        assert [(row.resource_id, row.name) for row in page.resources] == ITS_LAYERS[2:3]

    def test_a_service_of_more_layers_than_a_page_lists_them_all(self):
        """With its tables, which ArcGIS Hub lists apart. No other search
        reaches the ones left out."""
        layers = [{"id": n, "name": f"Layer_{n}", "type": "Feature Layer"} for n in range(25)]
        tables = [{"id": n, "name": f"Table_{n}"} for n in range(25, 29)]
        provider = _provider(_Hub(_entry(ITEM, layers=layers, server={"tables": tables})))[0]
        page = provider.search(SearchQuery(text=ITEM, limit=20))
        assert [row.resource_id for row in page.resources] == [f"{ITEM}_{n}" for n in range(29)]
        assert (page.resources[24].name, page.resources[28].name) == ("Layer 24", "Table 28")

    def test_an_item_arcgis_hub_does_not_hold_lists_nothing(self):
        page = _provider(_Hub(_entry(ITEM)))[0].search(SearchQuery(text="f" * 32))
        assert (page.resources, page.total_hint, page.next_cursor) == ((), 0, None)


class TestTheIdsPeopleHaveKeepTheirPage:
    """A dataset downloaded before, a card of an old chat and a saved dataflow
    hold ``<item>_<n>``, a layer's id, or ``<item>``."""

    def test_a_layers_id_opens_the_layer_it_named(self):
        provider, transport = _provider()
        detail = provider.describe(f"{SEVERAL}_3")
        assert (detail.resource.resource_id, detail.resource.name) == ITS_LAYERS[2]
        assert detail.resource.landing_url == f"{SITE}/datasets/{SEVERAL}_3"
        assert detail.unavailable_reason is None
        assert transport.calls == [ASKS_ITS_LAYERS]

    def test_a_layer_its_service_no_longer_holds_is_not_found(self):
        with pytest.raises(ResourceNotFound, match=f"^{SEVERAL}_9 is not on ArcGIS Hub Open Data$"):
            _provider()[0].describe(f"{SEVERAL}_9")

    def test_a_page_gives_the_license_and_says_nothing_of_the_columns(self):
        """The API gives no columns and no size of a file, and the source
        asks no other host for them (``allowOffBaseDistributions``)."""
        provider = _provider()[0]
        detail = provider.describe(f"{SEVERAL}_3")
        assert (detail.license, detail.fields, detail.resource.size_hint) == ("custom", (), None)
        assert provider.manifest.capabilities.allow_off_base_distributions is False

    def test_the_page_opens_through_the_routes(self, client, user_and_token, shipped_root, fixture_corpus):
        page = client.get(
            f"/api/discovery/sources/{SOURCE}/resources/{SEVERAL}_3",
            headers={"Authorization": f"Bearer {user_and_token[1]}"},
        ).get_json()
        assert (page["name"], page["acquirable"], page["unavailableReason"]) == ("Bike Lanes & Routes", True, None)
        assert page["fields"] == [], page["fields"]


class TestALinkPeoplePasteIsDescribedOnItsOwnSite:
    """``verify.py`` reads a link's item where these say. Every ArcGIS Hub
    site describes its own items (opendata.dc.gov and data.detroitmi.gov did
    on 12-23), and hub.arcgis.com every public one."""

    @pytest.mark.parametrize("link,named,site", [
        (f"https://hub.arcgis.com/datasets/{ITEM}_3/about", f"{ITEM}_3", SITE),
        (f"https://opendata.dc.gov/api/search/v1/collections/all/items/{ITEM}", ITEM, "https://opendata.dc.gov"),
        (f"https://data.detroitmi.gov/api/v3/datasets/{ITEM}_3", f"{ITEM}_3", "https://data.detroitmi.gov"),
        (f"https://www.arcgis.com/home/item.html?id={ITEM}", ITEM, SITE),
        (f"https://dcgis.maps.arcgis.com/home/item.html?id={ITEM}#overview", ITEM, SITE),
    ], ids=["a-page", "a-citys-search", "the-older-api", "arcgis-online", "an-organizations-page"])
    def test_a_link_names_its_item_and_where_it_is_described(self, link, named, site):
        assert arcgis.recognize(link) == named
        assert arcgis.metadata_url(link, named) == f"{site}{ITEMS}/{ITEM}"

    @pytest.mark.parametrize("link", [
        f"{SITE}/api/download/v1/items/{ITEM}/csv?layers=3",
        f"https://data.detroitmi.gov/api/download/v1/items/{ITEM}/csv?layers=3",
        f"{SITE}/api/v3/datasets/{ITEM}_3/downloads/data?format=csv",
        f"https://opendata.dc.gov/api/v3/datasets/{ITEM}_3/downloads/data?format=csv",
    ], ids=["a-download", "a-citys-download", "a-file", "a-citys-file"])
    def test_a_link_to_a_file_is_read_as_any_link_to_a_file(self, link):
        """What kind of file it is, and whether it is there, the file's own
        answer says, not its item's metadata."""
        assert arcgis.recognize(link) is None

    @pytest.mark.parametrize("link", [
        f"https://example.org/files/{ITEM}.csv", "https://hub.arcgis.com/search?q=bike%20lanes", "", None,
    ])
    def test_any_other_link_is_not_arcgis_hubs(self, link):
        assert arcgis.recognize(link) is None


def test_nothing_asks_the_api_esri_switched_off():
    """Whatever the source is asked for, a search, an item's layers, a page,
    a file and where the file is, or its check, it asks ArcGIS Hub's search
    and download APIs, never ``/api/v3/``; and no source Curio ships names
    that one. A file the Download API made may still lie under it
    (``test_arcgis_export.MADE``): that address is its answer's."""
    provider, hub = _provider(_Hub(_entry(ITEM, layers=[{"id": 4, "name": "Lanes", "type": "Feature Layer"}])))
    provider.check()
    for text in ("bike lanes", "", ITEM, f"{ITEM}_4"):
        assert provider.search(SearchQuery(text=text)).resources, text
    for resource_id in (ITEM, f"{ITEM}_4"):
        assert provider.describe(resource_id).unavailable_reason is None
        assert provider.download_url(resource_id, "csv").made(False), resource_id
    assert {url.partition("?")[0] for url in hub.calls} == {
        SEARCH, f"{SITE}{ITEMS}", f"{SITE}{ITEMS}/{ITEM}", f"{SITE}/api/download/v1/items/{ITEM}/csv",
    }
    manifests = {path.parent.name: path.read_text(encoding="utf-8") for path in SHIPPED_ROOT.glob("*/manifest.json")}
    assert SOURCE in manifests
    assert [name for name, words in manifests.items() if "/api/v3" in words] == []
