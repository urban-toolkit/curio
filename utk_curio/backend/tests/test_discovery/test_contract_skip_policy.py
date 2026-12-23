"""The contract checks fail on any recording that cannot show the shape.

They read recorded answers only, so nothing outside the run decides their
outcome, and none of them skips. A recording that is missing, a recorded
failure or non-2xx answer, a page that is not the document asked for, an
empty result or a document over the metadata bound fails, naming what it
lacks. These drive the helpers and checks of ``test_provider_contracts``
through each of those, on made-up recordings in a corpus on ``tmp_path``,
read through the same transport as the recorded ones. A good recording
still reaches the assertions, and they still fail on a changed shape.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.discovery.infrastructure import transport as T
from utk_curio.backend.app.discovery.providers.arcgis import layers_url, search_url
from utk_curio.backend.tests.test_discovery import test_provider_contracts as contracts

#: The URLs the checks below ask, as they ask them: the transport looks a
#: recording up by its exact URL.
SOCRATA_SEARCH = (
    "https://data.cityofchicago.org/api/catalog/v1"
    "?search_context=data.cityofchicago.org&only=dataset&limit=1&q=crimes"
)
CKAN_SEARCH = "https://ckan.publishing.service.gov.uk/api/3/action/package_search?rows=1&q=cycling"
ARCGIS_SEARCH = search_url("https://hub.arcgis.com", 1, 1, "bike")
ARCGIS_LAYERS = layers_url("https://hub.arcgis.com", "855a63a958ec4eb9b39b89c11edb1b8a")
GEOSAMPA_CAPABILITIES = (
    "https://wms.geosampa.prefeitura.sp.gov.br/geoserver/ows"
    "?service=WFS&request=GetCapabilities&version=2.0.0"
)


@pytest.fixture()
def recordings(tmp_path, monkeypatch):
    """Records made-up answers in a corpus on *tmp_path*, which the checks
    read in place of ``fixtures/contracts/``. Until the first is recorded,
    the corpus has no index at all."""
    monkeypatch.setattr(contracts, "RECORDINGS", tmp_path)
    index: dict[str, dict] = {}

    def record(url, body="", *, status=200, content_type="application/json", error=None):
        if error is not None:
            index[url] = {"error": error}
        else:
            name = f"answer-{len(index)}"
            (tmp_path / name).write_text(body, encoding="utf-8")
            index[url] = {"file": name, "status": status, "headers": {"Content-Type": content_type}}
        (tmp_path / "index.json").write_text(json.dumps(index), encoding="utf-8")

    return record


#: Each case leaves the corpus with no answer for https://p.example.
MISSING_RECORDINGS = [
    pytest.param(lambda record: None, id="no-index"),
    pytest.param(lambda record: record("https://p.example/another", "{}"), id="url-not-recorded"),
    pytest.param(lambda record: record("https://p.example", error="timeout"), id="recorded-as-no-answer"),
    pytest.param(lambda record: record("https://p.example", error="too-large"), id="recorded-as-too-large"),
]


class TestABadRecordingFails:
    @pytest.mark.parametrize("recorded", MISSING_RECORDINGS)
    def test_a_missing_recording_fails_naming_the_recorder(self, recordings, recorded):
        recorded(recordings)
        with pytest.raises(pytest.fail.Exception) as failed:
            contracts.probe("https://p.example")
        assert "https://p.example" in str(failed.value)
        assert contracts.RECORD in str(failed.value)

    @pytest.mark.parametrize("status", [301, 403, 404, 429, 500, 503])
    def test_a_recorded_non_2xx_fails(self, recordings, status):
        recordings("https://p.example", '{"ok": true}', status=status)
        with pytest.raises(pytest.fail.Exception, match=f"answered {status}"):
            contracts.probe("https://p.example")

    def test_a_recorded_waf_challenge_or_maintenance_page_fails(self, recordings):
        """A 200 that is HTML rather than JSON: a captive portal, a WAF or a
        maintenance page answered when it was recorded. It shows no shape."""
        recordings("https://p.example", "<html>Request Rejected</html>", content_type="text/html")
        with pytest.raises(pytest.fail.Exception, match="not JSON"):
            contracts.probe_json("https://p.example")

    def test_a_recorded_2xx_with_json_reaches_the_assertions(self, recordings):
        """The one path that reaches an assertion. If this failed too, the
        checks would be decorative."""
        recordings("https://p.example", '{"ok": true}')
        assert contracts.probe_json("https://p.example") == {"ok": True}


class TestTheShapeAssertionsStillBite:
    """A helper that failed on everything would make the whole file
    decorative too, so prove a good recording reaches the assertions and
    they fail on a changed shape."""

    def test_socrata_fails_when_resource_id_disappears(self, recordings):
        recordings(SOCRATA_SEARCH, '{"results": [{"resource": {"name": "x"}}]}')
        with pytest.raises(AssertionError, match="resource.id"):
            contracts.test_socrata_search_still_carries_resource_id_and_name()

    def test_socrata_fails_on_an_empty_result_set(self, recordings):
        """A recorded query that matched nothing shows no shape: record it again."""
        recordings(SOCRATA_SEARCH, '{"results": []}')
        with pytest.raises(pytest.fail.Exception, match="no results"):
            contracts.test_socrata_search_still_carries_resource_id_and_name()

    def test_ckan_fails_when_resources_stops_being_a_list(self, recordings):
        recordings(CKAN_SEARCH, '{"success": true, "result": {"results": [{"id": "a", "resources": {}}]}}')
        with pytest.raises(AssertionError, match="resources"):
            contracts.test_ckan_package_search_still_nests_results_under_result()

    #: What a row of an ArcGIS Hub search reads of its item.
    ARCGIS_ROW = {
        "title": "Bike lanes", "type": "Feature Service", "typeKeywords": [], "url": "https://p.example/FeatureServer",
        "owner": "o", "modified": 1700000000000,
    }

    def test_arcgis_fails_when_properties_disappears(self, recordings):
        recordings(ARCGIS_SEARCH, '{"numberMatched": 1, "features": [{"id": "x"}]}')
        with pytest.raises(AssertionError, match="properties"):
            contracts.test_arcgis_hub_search_still_lists_items_with_what_a_row_reads()

    @pytest.mark.parametrize("name", sorted(ARCGIS_ROW))
    def test_arcgis_fails_when_a_row_loses_a_word_of_its_item(self, recordings, name):
        said = {key: value for key, value in self.ARCGIS_ROW.items() if key != name}
        recordings(ARCGIS_SEARCH, json.dumps({"numberMatched": 1, "features": [{"id": "x", "properties": said}]}))
        with pytest.raises(AssertionError, match=f"properties.{name} is gone"):
            contracts.test_arcgis_hub_search_still_lists_items_with_what_a_row_reads()

    def test_arcgis_fails_when_a_search_carries_the_services_metadata_unasked(self, recordings):
        """The search asks for no layer, whose answer holds the metadata of
        each service (#967). An answer that sends it all the same is a
        contract change."""
        said = {**self.ARCGIS_ROW, "metadata": {}, "layers": []}
        recordings(ARCGIS_SEARCH, json.dumps({"numberMatched": 1, "features": [{"id": "x", "properties": said}]}))
        with pytest.raises(AssertionError, match=r"did not ask for: \['layers', 'metadata'\]"):
            contracts.test_arcgis_hub_search_still_lists_items_with_what_a_row_reads()

    def test_arcgis_fails_when_a_layer_loses_its_number(self, recordings):
        said = {"layers": [{"name": "Lanes", "type": "Feature Layer"}], "server": {"tables": []}}
        recordings(ARCGIS_LAYERS, json.dumps({"numberMatched": 1, "features": [{"id": "x", "properties": said}]}))
        with pytest.raises(AssertionError, match=r"layers\[\].id is gone"):
            contracts.test_arcgis_hub_still_lists_the_layers_of_an_item()

    def test_wfs_fails_when_the_document_is_over_the_metadata_bound(self, recordings):
        """The real transport refuses a capabilities document past its
        metadata bound, so WfsProvider could not read one."""
        recordings(
            GEOSAMPA_CAPABILITIES, "<wfs:WFS_Capabilities>" + " " * T.MAX_METADATA_BYTES,
            content_type="application/xml",
        )
        with pytest.raises(pytest.fail.Exception, match=f"exceeds {T.MAX_METADATA_BYTES} bytes"):
            contracts.test_geosampa_wfs_still_publishes_feature_types()
