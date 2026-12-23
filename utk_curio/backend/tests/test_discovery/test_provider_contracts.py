"""Do the sites Discovery reads still answer in the shape our parsers expect?

Each check reads one site's answer, as recorded, and asserts it still has the
fields a provider reads. No check reaches a site: the answers are files, in
``fixtures/contracts/`` with an index of their own, and the socket guard is
armed here as in every other test. Mapillary's requests need a key, so its
check reads the main corpus's answers, which the recorder asked with its own.

A site that changes its answer shows at the next re-record:

    conda run -n curio python scripts/record_discovery_fixtures.py --only contracts

Read the diff, then let CI run these checks on the new answers. A check that
fails names the field a provider reads that the site no longer sends: adjust
the provider, then record its own fixtures again (``--only <slug>``) and read
that diff too.

No check skips. A recording that cannot show the shape fails, saying what it
lacks and the command that records it again: none was recorded, the one
recorded is a failure or a non-2xx answer, a page that is not the document
asked for, an empty result, or a document over ``MAX_METADATA_BYTES``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
from utk_curio.backend.app.discovery.infrastructure import transport as T

#: The main corpus, beside this file. Mapillary's answers are in it.
FIXTURES = Path(__file__).resolve().parent / "fixtures"
#: The sites' answers these checks read. Not the main corpus: its Overture
#: answers are a stand-in (``overture_fixture.py``) that other tests need.
RECORDINGS = FIXTURES / "contracts"
#: What records them again, which every failure names.
RECORD = "python scripts/record_discovery_fixtures.py --only contracts"


def recorded(root: Path):
    """The recorded answers in *root*. The recorder (``--only contracts``)
    hands the checks a transport that records in its place, so it records
    the answers to just what they ask."""
    return T.FixtureDiscoveryTransport(root)


@dataclass(frozen=True)
class Answer:
    """A recorded answer, as the checks read it."""

    body: str
    content_type: str
    #: Whether it is over the bound the real transport reads a site's
    #: metadata to (``MAX_METADATA_BYTES``), which cuts it short and refuses it.
    truncated: bool


def probe(url: str, *, root: Path | None = None, record: str = RECORD) -> Answer:
    """The recorded answer to *url*, or a failure that says what the
    recording lacks and names *record*, the command that records it again."""
    try:
        body, headers = recorded(root or RECORDINGS).get_page(url)
    except (DiscoveryError, OSError) as exc:  # none recorded, or a failure or a non-2xx recorded
        pytest.fail(f"no usable recording of {url}: {exc}. Record it again with: {record}")
    content_type = next((value for name, value in headers.items() if name.lower() == "content-type"), "")
    return Answer(body, content_type, truncated=len(body.encode("utf-8")) > T.MAX_METADATA_BYTES)


def probe_json(url: str, *, root: Path | None = None, record: str = RECORD):
    result = probe(url, root=root, record=record)
    try:
        return json.loads(result.body)
    except ValueError:
        # A WAF challenge, a maintenance page or a login wall all look exactly
        # like this. None of them shows the shape, so the recording is no use.
        pytest.fail(
            f"the recording of {url} is not JSON (content-type {result.content_type!r}). "
            f"Record it again with: {record}"
        )
    return None


def test_socrata_search_still_carries_resource_id_and_name():
    payload = probe_json(
        "https://data.cityofchicago.org/api/catalog/v1"
        "?search_context=data.cityofchicago.org&only=dataset&limit=1&q=crimes"
    )
    results = payload.get("results")
    if not isinstance(results, list) or not results:
        pytest.fail(f"the recorded search has no results for this query. Record it again with: {RECORD}")
    resource = results[0].get("resource")
    assert isinstance(resource, dict), "results[].resource is no longer an object"
    assert "id" in resource, "results[].resource.id is gone - SocrataProvider._row reads it"
    assert "name" in resource, "results[].resource.name is gone"


def test_socrata_view_metadata_still_carries_columns():
    payload = probe_json("https://data.cityofchicago.org/api/views/ijzp-q8t2.json")
    if not isinstance(payload, dict) or payload.get("error"):
        pytest.fail(f"the recorded view endpoint's answer is not a view document. Record it again with: {RECORD}")
    columns = payload.get("columns")
    assert isinstance(columns, list) and columns, "columns[] is gone - describe() reads it"
    assert "fieldName" in columns[0], "columns[].fieldName is gone"


def test_ckan_package_search_still_nests_results_under_result():
    payload = probe_json(
        "https://ckan.publishing.service.gov.uk/api/3/action/package_search?rows=1&q=cycling"
    )
    if not isinstance(payload, dict) or not payload.get("success"):
        pytest.fail(f"the recorded action API answer does not report success. Record it again with: {RECORD}")
    result = payload.get("result")
    assert isinstance(result, dict), "result is no longer an object"
    results = result.get("results")
    if not isinstance(results, list) or not results:
        pytest.fail(f"no package matched the recorded search. Record it again with: {RECORD}")
    package = results[0]
    assert "id" in package, "result.results[].id is gone"
    assert isinstance(package.get("resources"), list), (
        "result.results[].resources is gone - CkanProvider._rows_for reads it"
    )


def _arcgis_item(url: str) -> dict:
    """The one item of ArcGIS Hub's recorded answer to *url*."""
    payload = probe_json(url)
    items = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        pytest.fail(f"the recorded ArcGIS Hub answer lists no item. Record it again with: {RECORD}")
    assert isinstance(payload.get("numberMatched"), int), "numberMatched is gone - ArcgisProvider.search reads it"
    assert "id" in items[0], "features[].id is gone - ArcgisProvider._row reads it"
    assert isinstance(items[0].get("properties"), dict), "features[].properties is gone"
    return items[0]


def test_arcgis_hub_search_still_lists_items_with_what_a_row_reads():
    from utk_curio.backend.app.discovery.providers.arcgis import search_url

    # Asked as ArcgisProvider.search asks.
    said = _arcgis_item(search_url("https://hub.arcgis.com", 1, 1, "bike"))["properties"]
    for name in ("title", "type", "typeKeywords", "url", "owner", "modified"):
        assert name in said, f"features[].properties.{name} is gone"
    # An answer that carries the metadata of each item's service unasked puts
    # a search of services with many columns past MAX_METADATA_BYTES (#967).
    unasked = {"fields", "layers", "metadata", "server", "statistics"} & set(said)
    assert not unasked, f"a search carries what it did not ask for: {sorted(unasked)}"


def test_arcgis_hub_still_lists_the_layers_of_an_item():
    from utk_curio.backend.app.discovery.providers.arcgis import layers_url

    # Asked as ArcgisProvider._item_and_layers asks, of a service of one layer.
    said = _arcgis_item(layers_url("https://hub.arcgis.com", "855a63a958ec4eb9b39b89c11edb1b8a"))["properties"]
    layers = said.get("layers")
    assert isinstance(layers, list) and layers, "features[].properties.layers is gone"
    for name in ("id", "name", "type"):
        assert name in layers[0], f"features[].properties.layers[].{name} is gone"
    assert isinstance((said.get("server") or {}).get("tables"), list), "features[].properties.server.tables is gone"
    assert "type" in (said.get("structuredLicense") or {}), "features[].properties.structuredLicense.type is gone"


def test_geosampa_wfs_still_publishes_feature_types():
    from utk_curio.backend.app.discovery.providers.wfs import _parse_capabilities

    result = probe(
        "https://wms.geosampa.prefeitura.sp.gov.br/geoserver/ows"
        "?service=WFS&request=GetCapabilities&version=2.0.0"
    )
    if not result.body.lstrip().startswith("<"):
        pytest.fail(f"the recorded endpoint's answer is not XML. Record it again with: {RECORD}")
    if result.truncated:
        # Over our metadata bound the real transport refuses the document
        # (HttpDiscoveryTransport.get_page), so WfsProvider could not read it.
        pytest.fail(
            f"the recorded capabilities document exceeds {T.MAX_METADATA_BYTES} bytes, "
            f"more than the transport reads of a site's metadata. Recorded with: {RECORD}"
        )
    try:
        types = _parse_capabilities(result.body)
    except Exception as exc:
        pytest.fail(f"the capabilities document no longer parses: {exc}")
    assert types, "no feature types published"
    assert types[0]["name"], "FeatureType/Name is gone - WfsProvider.search reads it"


def test_the_socket_guard_is_armed_here():
    """Meta, and load-bearing: these checks read recordings only, so the guard
    that refuses every outside connection is armed for them as for every
    other test. A lookup of a site they check is refused."""
    import socket

    from utk_curio.backend.tests import netguard

    with pytest.raises(netguard.NetworkAccessDenied):
        socket.getaddrinfo("data.cityofchicago.org", 443)


def test_an_s3_listing_still_carries_keys_and_sizes():
    import xml.etree.ElementTree as ET

    url = (
        "https://sentinel-cogs.s3.us-west-2.amazonaws.com/?list-type=2&max-keys=5"
        "&prefix=sentinel-s2-l2a-cogs%2F16%2FT%2FDM%2F2024%2F7%2F"
    )
    result = probe(url)
    try:
        root = ET.fromstring(result.body)
    except ET.ParseError:
        pytest.fail(f"the recorded bucket listing is not XML. Record it again with: {RECORD}")
    ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
    contents = list(root.iter(f"{ns}Contents"))
    if not contents:
        pytest.fail(f"the recorded listing of the prefix holds no files. Record it again with: {RECORD}")
    assert contents[0].findtext(f"{ns}Key")
    assert contents[0].findtext(f"{ns}Size")


def test_a_hugging_face_tree_still_lists_files_with_paths_and_sizes():
    url = (
        "https://huggingface.co/api/datasets/huggingface/documentation-images/tree/main/"
        "transformers/tasks?recursive=true&expand=false"
    )
    payload = probe_json(url)
    files = [entry for entry in payload if isinstance(entry, dict) and entry.get("type") == "file"]
    if not files:
        pytest.fail(f"the recorded folder lists no files. Record it again with: {RECORD}")
    assert "path" in files[0] and "size" in files[0]


def test_overtures_catalog_still_names_its_latest_release_and_each_files_box():
    from utk_curio.backend.app.discovery.providers import overture

    root = probe_json(f"{overture.STAC_BASE}/catalog.json")
    release = root.get("latest")
    assert isinstance(release, str) and overture._RELEASE_RE.match(release), "no latest release"
    collection = probe_json(f"{overture.STAC_BASE}/{release}/buildings/building/collection.json")
    boxes = collection["extent"]["spatial"]["bbox"]
    items = [link["href"] for link in collection["links"] if link.get("rel") == "item"]
    assert items and len(boxes) == len(items) + 1, "the boxes no longer follow the items"
    item = probe_json(items[0])
    assert item["bbox"] == boxes[1], "the first item's box is not the collection's first file box"
    asset = item["assets"][overture.ASSET]
    assert asset["href"].startswith("https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/")
    assert isinstance(asset["file:size"], int)


# ── Keyed services: their answers are the main corpus's ──
#
# Mapillary's requests need a key. The main corpus holds its answers to the
# provider's own requests, which the recorder asked with its own key; no
# recorded URL or body holds that key, and no key is in the repository or CI.

#: What records Mapillary's answers in the main corpus again.
RECORD_MAPILLARY = (
    "python scripts/record_discovery_fixtures.py --only mapillary, "
    "with your own key in CURIO_MAPILLARY_TOKEN"
)
#: How many images the recorder asks Mapillary for over the box (its
#: ``SERVICE_PLAN``'s ``maxImages``): the main corpus holds the thumbnails of
#: the ones the provider picked.
RECORDED_IMAGES = 6


def _keyed_probe_json(url: str):
    """A keyed service's answer to *url*, as the main corpus recorded it."""
    return probe_json(url, root=FIXTURES, record=RECORD_MAPILLARY)


def test_a_mapillary_search_still_carries_what_the_rows_read():
    from urllib.parse import urlencode

    from utk_curio.backend.app.discovery.providers import mapillary

    # The provider's own search of the box (MapillaryService._search).
    payload = _keyed_probe_json(
        "https://graph.mapillary.com/images?" + urlencode({
            "bbox": mapillary._bbox([-87.642, 41.918, -87.639, 41.92]),
            "fields": mapillary.IMAGE_FIELDS,
            "limit": mapillary.SEARCH_LIMIT,
        }),
    )
    data = payload.get("data")
    if not isinstance(data, list) or not data:
        pytest.fail(f"the recorded search holds no images for the box. Record it again with: {RECORD_MAPILLARY}")
    image = data[0]
    assert "id" in image and isinstance(image.get("captured_at"), (int, float))
    assert mapillary._point(image) is not None, "neither computed_geometry nor geometry has coordinates"
    assert isinstance(image.get("creator"), dict) and "username" in image["creator"]
    # Its lookup of the thumbnails of the images it picks from that answer
    # (MapillaryService._images, then _thumbnails).
    picked = mapillary.MapillaryService.spread(
        [[r for r in data if isinstance(r, dict) and r.get("id") and mapillary._IMAGE_ID_RE.fullmatch(str(r["id"]))]],
        RECORDED_IMAGES,
    )
    thumbs = _keyed_probe_json(
        "https://graph.mapillary.com/images?"
        + urlencode({"image_ids": ",".join(str(r["id"]) for r in picked), "fields": "id,thumb_256_url"}),
    )
    url = (thumbs.get("data") or [{}])[0].get("thumb_256_url")
    assert url and mapillary.host_allowed(url, ("fbcdn.net",)), "thumbnails left the listed hosts"
