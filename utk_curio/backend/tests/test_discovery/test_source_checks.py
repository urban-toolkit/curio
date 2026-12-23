"""Each Discovery source's check, and the Discovery part of /monitor's status
row (``application/source_checks.py``).

No test reaches a site. A check asks a fake transport, or the real transport
with the egress session's request standing in for the network, as
``test_transport.py`` does; the socket guard is armed as for every test. The
sites' recorded answers (``fixtures/contracts/``) are read through the parse
each check shares with its provider's search, and each is handed to its
check as the answer to the check's own request, which reads Online. Overture's
check asks the very URL recorded, so it asks the recordings themselves.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import replace

import pytest
import requests

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.common import egress_policy, service_checks
from utk_curio.backend.app.discovery.application import places, source_checks
from utk_curio.backend.app.discovery.application.catalog import DiscoveryCatalog
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.infrastructure import ratelimit, storage
from utk_curio.backend.app.discovery.infrastructure.transport import DiscoveryTransportError
from utk_curio.backend.app.discovery.providers import ckan as ckan_module
from utk_curio.backend.app.discovery.providers import wfs as wfs_module
from utk_curio.backend.app.discovery.providers.arcgis import search_url
from utk_curio.backend.tests._support.peers import connected_to
from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT
from utk_curio.backend.tests.test_discovery.test_provider_contracts import (
    RECORDINGS,
    probe,
    probe_json,
    recorded,
)

ONLINE = service_checks.online()

SOCRATA = "source.cityofchicago.data-portal@1"
CKAN = "source.uk.data-gov@1"
ARCGIS = "source.esri.hub-opendata@1"
WFS = "source.saopaulo.geosampa@1"
S3 = "source.aws.sentinel-2-chicago@1"
OVERTURE = "source.overture.maps@1"
URBANTK = ("source.sage.idot-crossings@1", "source.sideseeing.street-captures@1")
HUGGING_FACE_MODELS = "source.huggingface.models@1"

#: Each provider's answer to its check, the least it reads.
ANSWERS = {
    SOCRATA: json.dumps({"results": [{"resource": {"id": "ijzp-q8t2", "name": "Crimes"}}]}),
    CKAN: json.dumps({"success": True, "result": {"results": [{"id": "a1", "name": "cycling", "resources": []}]}}),
    ARCGIS: json.dumps({"features": [{"id": "0123456789abcdef" * 2, "properties": {"title": "Bike lanes"}}]}),
    WFS: (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0" '
        'xmlns:ows="http://www.opengis.net/ows/1.1" version="2.0.0">'
        "<ows:ServiceIdentification><ows:Title>GeoSampa</ows:Title></ows:ServiceIdentification>"
        "</wfs:WFS_Capabilities>"
    ),
    S3: (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Name>b</Name>'
        "<Contents><Key>sentinel-s2-l2a-cogs/16/T/DM/2024/7/a.tif</Key><Size>10</Size></Contents>"
        "</ListBucketResult>"
    ),
    OVERTURE: json.dumps({"type": "Catalog", "latest": "2025-11-19.0"}),
}

#: Each provider's answer with a field its parser reads taken out.
WITHOUT_A_FIELD = {
    SOCRATA: json.dumps({"results": [{"resource": {"name": "Crimes"}}]}),
    CKAN: json.dumps({"success": True, "result": {"results": [{"id": "a1", "name": "cycling"}]}}),
    ARCGIS: json.dumps({"features": [{"properties": {"title": "Bike lanes"}}]}),
    WFS: (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0" version="2.0.0">'
        "<wfs:FeatureTypeList><wfs:FeatureType><wfs:Title>Ciclovia</wfs:Title></wfs:FeatureType>"
        "</wfs:FeatureTypeList></wfs:WFS_Capabilities>"
    ),
    S3: (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Error><Code>AccessDenied</Code><Message>Access Denied</Message></Error>'
    ),
    OVERTURE: json.dumps({"type": "Catalog"}),
}

#: Each provider's answer to a request for one entry that holds none.
WITH_NO_ENTRY = {
    SOCRATA: json.dumps({"results": []}),
    CKAN: json.dumps({"success": True, "result": {"results": []}}),
    ARCGIS: json.dumps({"features": []}),
    WFS: (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0" version="2.0.0">'
        "<wfs:FeatureTypeList/></wfs:WFS_Capabilities>"
    ),
    S3: (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Name>b</Name>'
        "<KeyCount>0</KeyCount></ListBucketResult>"
    ),
}

#: The hosts of Curio's own services that the shipped sources join.
CORE_HOSTS = {
    "overpass": "overpass-api.de",
    "nominatim": "nominatim.openstreetmap.org",
    "hugging_face": "huggingface.co",
}


@pytest.fixture(autouse=True)
def _fresh_place_search():
    places.reset()
    yield
    places.reset()


class _Answers:
    """A transport that answers every request with *answer*, a body or a
    failure to raise (or each URL by *by_url*), and keeps what it was asked
    and with which headers."""

    def __init__(self, answer=None, *, by_url: dict | None = None):
        self.answer = answer
        self.by_url = by_url or {}
        self.asked: list[tuple[str, dict]] = []

    def _answer(self, url, headers):
        self.asked.append((url, dict(headers or {})))
        answer = next((value for prefix, value in self.by_url.items() if url.startswith(prefix)), self.answer)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def json_get(self, url, *, credential=None, headers=None):
        return self._answer(url, headers)

    def get_page(self, url, *, credential=None, headers=None):
        return self._answer(url, headers), {}

    def download(self, *_args, **_kwargs):  # pragma: no cover - no check downloads
        raise AssertionError("a check downloads nothing")


def _manifest(dir_name: str):
    return replace(load_source_manifest(SHIPPED_ROOT / dir_name), origin=storage.SHIPPED)


def _item(*dir_names: str) -> source_checks.SourceItem:
    manifests = tuple(_manifest(name) for name in dir_names)
    host = source_checks.host_of(manifests[0].provider.base_url)
    return source_checks.SourceItem(
        host=host, name=host, sources=tuple(m.name for m in manifests), manifests=manifests,
    )


def _check(dir_name: str, transport) -> service_checks.Outcome:
    return source_checks.check_item(_item(dir_name), transport, seconds=5)


class TestEachProvidersCheck:
    @pytest.mark.parametrize("dir_name", sorted(ANSWERS))
    def test_its_answer_reads_online(self, dir_name):
        transport = _Answers(ANSWERS[dir_name])
        assert _check(dir_name, transport) == ONLINE
        # One request, its cheapest: never a download.
        assert len(transport.asked) == 1

    @pytest.mark.parametrize("dir_name", sorted(WITHOUT_A_FIELD))
    def test_an_answer_without_a_field_its_parser_reads_is_a_query_issue(self, dir_name):
        outcome = _check(dir_name, _Answers(WITHOUT_A_FIELD[dir_name]))
        assert outcome == service_checks.query_issue(service_checks.UNREADABLE)

    @pytest.mark.parametrize("dir_name", sorted(WITH_NO_ENTRY))
    def test_an_answer_with_no_entry_is_a_query_issue_of_no_results(self, dir_name):
        outcome = _check(dir_name, _Answers(WITH_NO_ENTRY[dir_name]))
        assert outcome == service_checks.query_issue(service_checks.NO_RESULTS)

    @pytest.mark.parametrize("dir_name", sorted(ANSWERS))
    def test_an_answer_that_is_not_its_format_is_a_query_issue(self, dir_name):
        outcome = _check(dir_name, _Answers("<html><body>Down for maintenance</body></html>"))
        assert outcome == service_checks.query_issue(service_checks.UNREADABLE)

    @pytest.mark.parametrize("dir_name", sorted(ANSWERS))
    def test_no_answer_is_offline(self, dir_name):
        failure = DiscoveryTransportError("could not reach the portal", unanswered=True)
        outcome = _check(dir_name, _Answers(failure))
        assert outcome == service_checks.offline(service_checks.NO_ANSWER)

    @pytest.mark.parametrize("dir_name", sorted(ANSWERS))
    def test_a_503_is_offline_with_its_status(self, dir_name):
        failure = DiscoveryTransportError("the portal answered 503", unanswered=True, portal_status=503)
        outcome = _check(dir_name, _Answers(failure))
        assert outcome == service_checks.offline(service_checks.HTTP_STATUS, http_status=503)

    def test_each_check_asks_for_one_entry(self):
        asked = {}
        for dir_name in (SOCRATA, CKAN, ARCGIS, S3):
            transport = _Answers(ANSWERS[dir_name])
            _check(dir_name, transport)
            asked[dir_name] = transport.asked[0][0]
        assert "limit=1&" in asked[SOCRATA]
        assert "rows=1&" in asked[CKAN]
        # As a search with no words asks, for one, and not for its layers.
        assert asked[ARCGIS] == search_url("https://hub.arcgis.com", 1, 1)
        assert "limit=1&" in asked[ARCGIS] and "fields=" not in asked[ARCGIS]
        assert "max-keys=1&" in asked[S3]


class TestGeoSampasCapabilities:
    """The check asks for the service section alone, and reads either the
    short document a server that honours it sends or the whole one."""

    WHOLE = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0" '
        'xmlns:ows="http://www.opengis.net/ows/1.1" version="2.0.0">'
        "<ows:ServiceIdentification><ows:Title>GeoSampa</ows:Title></ows:ServiceIdentification>"
        "<wfs:FeatureTypeList><wfs:FeatureType><wfs:Name>geoportal:ciclovia</wfs:Name>"
        "<wfs:Title>Ciclovia</wfs:Title></wfs:FeatureType></wfs:FeatureTypeList>"
        "</wfs:WFS_Capabilities>"
    )

    def test_it_asks_for_the_service_section(self):
        transport = _Answers(ANSWERS[WFS])
        _check(WFS, transport)
        [(url, _headers)] = transport.asked
        assert url.endswith("&sections=ServiceIdentification")
        assert "request=GetCapabilities" in url

    def test_the_short_document_reads_online(self):
        assert _check(WFS, _Answers(ANSWERS[WFS])) == ONLINE

    def test_the_whole_document_reads_online(self):
        assert _check(WFS, _Answers(self.WHOLE)) == ONLINE

    def test_a_short_document_without_its_service_section_is_a_query_issue(self):
        bare = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<wfs:WFS_Capabilities xmlns:wfs="http://www.opengis.net/wfs/2.0" version="2.0.0"/>'
        )
        assert _check(WFS, _Answers(bare)) == service_checks.query_issue(service_checks.UNREADABLE)

    def test_the_check_never_fills_the_searchs_cache(self):
        _check(WFS, _Answers(self.WHOLE))
        assert wfs_module.WfsProvider._cache == {}


class TestAHostOfSeveralSources:
    def test_it_is_online_only_when_every_source_answers(self):
        item = _item(*URBANTK)
        both = _Answers(ANSWERS[S3])
        assert source_checks.check_item(item, both, seconds=5) == ONLINE
        assert len(both.asked) == 2

        one_down = _Answers(ANSWERS[S3], by_url={
            "https://data.urbantk.org/sideseeing/": DiscoveryTransportError("down", unanswered=True),
        })
        assert source_checks.check_item(item, one_down, seconds=5) == service_checks.offline(
            service_checks.NO_ANSWER)

    def test_the_worst_outcome_wins(self):
        item = _item(*URBANTK)
        transport = _Answers(ANSWERS[S3], by_url={
            "https://data.urbantk.org/idot/": WITH_NO_ENTRY[S3],
            "https://data.urbantk.org/sideseeing/": DiscoveryTransportError("503", portal_status=503),
        })
        assert source_checks.check_item(item, transport, seconds=5) == service_checks.offline(
            service_checks.HTTP_STATUS, http_status=503)


class TestAModelSource:
    """A model source's provider is built by its kind, as the provider of
    every registry ``_check_of`` looks in is, so a check it offers is asked."""

    def test_its_providers_check_is_asked(self, monkeypatch):
        from utk_curio.backend.app.discovery.providers.huggingface_models import HuggingFaceModels

        asked = []
        monkeypatch.setattr(HuggingFaceModels, "check", lambda provider: asked.append(provider), raising=False)
        assert source_checks._check_of(_manifest(HUGGING_FACE_MODELS)) is not None
        assert _check(HUGGING_FACE_MODELS, _Answers(AssertionError("no request here"))) == ONLINE
        assert [type(provider) for provider in asked] == [HuggingFaceModels]


class _Wire:
    """The egress session's request for the real transport: answers every
    URL with *answer*, a ``(status, headers, body)`` or a failure to raise,
    from a public peer, and keeps the headers each request sent."""

    def __init__(self, answer):
        self.answer = answer
        self.sent: list[tuple[str, dict]] = []

    def __call__(self, method, url, **kwargs):
        self.sent.append((url, dict(kwargs.get("headers") or {})))
        if isinstance(self.answer, BaseException):
            raise self.answer
        status, headers, body = self.answer
        return _Response(status, headers, body)


class _Response:
    def __init__(self, status, headers, body):
        self.status_code = status
        self.headers = dict(headers)
        self.raw = connected_to(body=body)

    def close(self):
        pass


@pytest.fixture()
def wire(monkeypatch):
    monkeypatch.setattr(egress_policy, "_default_resolver", lambda host: ["93.184.216.34"])

    def _install(answer):
        fake = _Wire(answer)
        monkeypatch.setattr(egress, "_session_request", fake)
        return fake

    return _install


class TestThroughTheNetworkTransport:
    """The transport a check asks through: the real one, with Curio's user
    agent, its failures read by their kind."""

    def test_an_answer_reads_online_and_carries_curios_user_agent(self, wire):
        fake = wire((200, {"Content-Type": "application/json"}, ANSWERS[SOCRATA].encode()))
        assert _check(SOCRATA, source_checks.network_transport()) == ONLINE
        assert fake.sent[0][1]["User-Agent"] == service_checks.USER_AGENT

    def test_a_503_is_offline_with_its_status(self, wire):
        wire((503, {}, b"Service Unavailable"))
        outcome = _check(SOCRATA, source_checks.network_transport())
        assert outcome == service_checks.offline(service_checks.HTTP_STATUS, http_status=503)

    def test_a_refused_connection_is_offline_with_no_answer(self, wire):
        wire(requests.exceptions.ConnectionError("connection refused by data.cityofchicago.org"))
        outcome = _check(SOCRATA, source_checks.network_transport())
        assert outcome == service_checks.offline(service_checks.NO_ANSWER)

    def test_a_timeout_is_offline_timed_out(self, wire):
        wire(requests.exceptions.ReadTimeout("read timed out"))
        outcome = _check(SOCRATA, source_checks.network_transport())
        assert outcome == service_checks.offline(service_checks.TIMED_OUT)

    def test_a_refused_address_is_offline_with_no_answer_and_nothing_is_sent(self, wire, monkeypatch):
        fake = wire((200, {"Content-Type": "application/json"}, ANSWERS[SOCRATA].encode()))
        monkeypatch.setattr(egress_policy, "_default_resolver", lambda host: ["10.0.0.7"])
        outcome = _check(SOCRATA, source_checks.network_transport())
        assert outcome == service_checks.offline(service_checks.NO_ANSWER)
        assert fake.sent == []

    def test_an_answer_that_comes_after_the_checks_deadline_is_offline_timed_out(self, wire, monkeypatch):
        seconds = 0.5
        fake = wire((200, {"Content-Type": "application/json"}, ANSWERS[SOCRATA].encode()))

        def answers_late(method, url, **kwargs):
            time.sleep(seconds + 0.2)
            return fake(method, url, **kwargs)

        monkeypatch.setattr(egress, "_session_request", answers_late)
        outcome = source_checks.check_item(_item(SOCRATA), source_checks.network_transport(), seconds=seconds)
        assert outcome == service_checks.offline(service_checks.TIMED_OUT)
        assert len(fake.sent) == 1

    def test_a_check_takes_no_accounts_budget_or_rate_limit(self, wire, monkeypatch):
        charged = []
        monkeypatch.setattr(ratelimit.limiter, "check", lambda *args, **kwargs: charged.append(args))
        wire((200, {}, ANSWERS[SOCRATA].encode()))
        transport = source_checks.network_transport()
        assert transport.inner.budget is None
        assert _check(SOCRATA, transport) == ONLINE
        assert charged == []


class TestTheMonitorTransport:
    def test_it_sends_curios_user_agent_unless_the_caller_names_its_own(self):
        inner = _Answers("{}")
        transport = source_checks.MonitorTransport(inner)
        transport.json_get("https://portal.example/a")
        transport.get_page("https://portal.example/b", headers={"User-Agent": places.USER_AGENT})
        assert [headers["User-Agent"] for _url, headers in inner.asked] == [
            service_checks.USER_AGENT, places.USER_AGENT,
        ]


class TestNominatimsCheck:
    def test_it_asks_the_status_endpoint_as_nominatim_asks(self):
        transport = _Answers({"status": 0, "message": "OK"})
        assert source_checks.check_place_search(transport, seconds=5) == ONLINE
        assert transport.asked == [(places.status_url(), {"User-Agent": places.USER_AGENT})]

    def test_it_takes_the_place_searchs_one_second_slot(self, monkeypatch):
        slept: list[float] = []
        monkeypatch.setattr(places.time, "sleep", lambda seconds: slept.append(seconds))
        source_checks.check_place_search(_Answers({"status": 0}), seconds=5)
        places.search_places(_Answers([]), "Loop, Chicago")
        assert slept and 0 < slept[-1] <= places.MIN_INTERVAL_S

    @pytest.mark.parametrize("answer", [{"status": 700, "message": "Database connection failed"}, {"message": "OK"},
                                        "<html>busy</html>", {"status": False}])
    def test_an_answer_that_does_not_say_it_is_fine_is_a_query_issue(self, answer):
        outcome = source_checks.check_place_search(_Answers(answer), seconds=5)
        assert outcome == service_checks.query_issue(service_checks.UNREADABLE)

    def test_no_answer_is_offline(self):
        failure = DiscoveryTransportError("could not reach Nominatim", unanswered=True)
        outcome = source_checks.check_place_search(_Answers(failure), seconds=5)
        assert outcome == service_checks.offline(service_checks.NO_ANSWER)


class TestOverpasssCheck:
    PAGE = (
        "Connected as: 1234567\nCurrent time: 2026-12-04T17:05:00Z\nAnnounced endpoint: none\n"
        "Rate limit: 2\n2 slots available now.\nCurrently running queries (pid, space limit, time limit, start time):\n"
    )

    def test_its_status_page_reads_online(self):
        transport = _Answers(self.PAGE)
        assert source_checks.check_overpass(transport, base="https://overpass-api.de", seconds=5) == ONLINE
        assert transport.asked[0][0] == "https://overpass-api.de/api/status"

    def test_a_page_without_its_rate_limit_is_a_query_issue(self):
        page = self.PAGE.replace("Rate limit: 2\n", "")
        outcome = source_checks.check_overpass(_Answers(page), base="https://overpass-api.de", seconds=5)
        assert outcome == service_checks.query_issue(service_checks.UNREADABLE)

    def test_a_503_is_offline_with_its_status(self):
        failure = DiscoveryTransportError("503", unanswered=True, portal_status=503)
        outcome = source_checks.check_overpass(_Answers(failure), base="https://overpass-api.de", seconds=5)
        assert outcome == service_checks.offline(service_checks.HTTP_STATUS, http_status=503)

    def test_the_rate_limit_is_read(self):
        assert source_checks.read_overpass_status(self.PAGE) == 2


class TestAFailureIsReadByItsKind:
    def test_an_unexpected_failure_is_a_query_issue_and_its_text_is_not_logged(self, caplog):
        caplog.set_level(logging.WARNING)
        outcome = source_checks.outcome_of(RuntimeError("https://key.zqx.example/?token=zqx-secret"))
        assert outcome == service_checks.query_issue(service_checks.UNREADABLE)
        assert "RuntimeError" in caplog.text
        assert "zqx" not in caplog.text

    def test_a_refused_address_is_no_answer_and_a_passed_deadline_timed_out(self):
        assert source_checks.outcome_of(egress.EgressRefused("private address")) == service_checks.offline(
            service_checks.NO_ANSWER)
        assert source_checks.outcome_of(egress.EgressDeadlinePassed("too slow")) == service_checks.offline(
            service_checks.TIMED_OUT)


class TestTheRoster:
    """Which shipped sources are in the row, and in which item."""

    def test_every_shipped_source_is_in_one_item_or_left_out_by_a_rule(self, shipped_root):
        manifests = DiscoveryCatalog().manifests()
        roster = source_checks.roster(manifests, CORE_HOSTS)
        listed = {name: item for item in roster.items for name in item.sources}
        joined = {name: service for service, names in roster.joined.items() for name in names}
        service_of = {host: service for service, host in CORE_HOSTS.items()}
        assert roster.items, "no shipped source is in the row"
        for manifest in manifests:
            host = source_checks.host_of(manifest.provider.base_url)
            if manifest.auth.needs_token or manifest.provider.root or not host:
                assert manifest.name not in listed and manifest.name not in joined, manifest.id
            elif host in service_of:
                assert joined.get(manifest.name) == service_of[host], manifest.id
                assert manifest.name not in listed, manifest.id
            elif source_checks._check_of(manifest) is not None:
                assert listed[manifest.name].host == host, manifest.id
            else:
                assert manifest.name not in listed, manifest.id

    def test_the_shipped_row_is_the_sources_of_seven_hosts(self, shipped_root):
        """The plan's twelve items: five of Curio's own, and these seven."""
        roster = source_checks.roster(DiscoveryCatalog().manifests(), CORE_HOSTS)
        assert sorted(item.host for item in roster.items) == sorted([
            "data.cityofchicago.org", "ckan.publishing.service.gov.uk", "hub.arcgis.com",
            "wms.geosampa.prefeitura.sp.gov.br", "sentinel-cogs.s3.us-west-2.amazonaws.com",
            "data.urbantk.org", "stac.overturemaps.org",
        ])
        urbantk = next(item for item in roster.items if item.host == "data.urbantk.org")
        assert urbantk.name == "data.urbantk.org"
        assert sorted(urbantk.sources) == sorted(_manifest(name).name for name in URBANTK)
        assert roster.joined["overpass"] == (_manifest("source.osm.openstreetmap@1").name,)
        assert len(roster.joined["hugging_face"]) == 2
        assert "nominatim" not in roster.joined

    def test_the_items_are_in_the_order_of_their_names(self, shipped_root):
        roster = source_checks.roster(DiscoveryCatalog().manifests(), CORE_HOSTS)
        names = [item.name for item in roster.items]
        assert names == sorted(names, key=str.lower)

    def test_sources_on_one_host_share_an_item_named_by_the_host(self):
        first = _manifest(CKAN)
        second = replace(first, id="source.uk.data-gov-two", name="Second portal")
        roster = source_checks.roster([first, second], {})
        [item] = roster.items
        assert item.name == "ckan.publishing.service.gov.uk"
        assert item.sources == (first.name, "Second portal")

    def test_a_host_with_one_source_takes_its_name(self):
        [item] = source_checks.roster([_manifest(CKAN)], {}).items
        assert item.name == _manifest(CKAN).name

    def test_a_source_on_a_core_services_host_joins_it(self):
        roster = source_checks.roster([_manifest(CKAN)], {"overpass": "ckan.publishing.service.gov.uk"})
        assert roster.items == ()
        assert roster.joined == {"overpass": (_manifest(CKAN).name,)}

    def test_an_operators_source_is_left_out(self):
        operator = replace(_manifest(CKAN), origin=storage.INSTANCE)
        assert source_checks.roster([operator], {}) == source_checks.Roster(joined={}, items=())

    def test_a_source_that_needs_a_key_is_left_out(self):
        keyed = _manifest(CKAN)
        keyed = replace(keyed, auth=replace(keyed.auth, mode="required-token"))
        assert source_checks.roster([keyed], {}).items == ()

    def test_a_source_with_no_host_is_left_out(self):
        hostless = _manifest(CKAN)
        hostless = replace(hostless, provider=replace(hostless.provider, base_url=""))
        assert source_checks.roster([hostless], {}).items == ()
        assert source_checks.roster([_manifest("source.curio.direct-url@1")], {}).items == ()

    def test_a_local_folder_is_left_out(self):
        assert source_checks.roster([_manifest("source.curio.example-storage@1")], {}).items == ()

    def test_a_source_whose_provider_has_no_check_is_left_out(self):
        hugging_face = _manifest("source.huggingface.documentation-images@1")
        assert source_checks._check_of(hugging_face) is None
        assert source_checks.roster([hugging_face], {}).items == ()


class TestRecordedAnswersReadOnline:
    """The sites' recorded answers, read by the parse each check shares with
    its provider's search, and each handed to its check as the answer to the
    check's own request, which reads Online. Each is whole, under the bound
    the real transport reads a site's metadata to. Overture's check asks the
    very URL recorded, so it asks the recordings themselves."""

    @staticmethod
    def _provider(dir_name: str):
        return source_checks._provider(_manifest(dir_name), _Answers(AssertionError("no request here")))

    @staticmethod
    def _whole(url: str) -> str:
        """The recorded answer to *url*, which the real transport reads whole."""
        answer = probe(url)
        assert not answer.truncated, f"the recording of {url} is over the bound the transport reads"
        return answer.body

    def test_socratas_catalog_search(self):
        url = (
            "https://data.cityofchicago.org/api/catalog/v1"
            "?search_context=data.cityofchicago.org&only=dataset&limit=1&q=crimes"
        )
        provider = self._provider(SOCRATA)
        results = provider._results_of(probe_json(url))
        assert results and provider._row(results[0]) is not None
        assert _check(SOCRATA, _Answers(self._whole(url))) == ONLINE

    def test_ckans_package_search(self):
        url = "https://ckan.publishing.service.gov.uk/api/3/action/package_search?rows=1&q=cycling"
        provider = self._provider(CKAN)
        packages = provider._packages_of(probe_json(url))
        assert packages and ckan_module._package_id(packages[0])
        assert isinstance(packages[0].get("resources"), list)
        assert _check(CKAN, _Answers(self._whole(url))) == ONLINE

    def test_arcgis_hubs_dataset_list(self):
        url = search_url("https://hub.arcgis.com", 1, 1, "bike")
        provider = self._provider(ARCGIS)
        items = provider._items_of(probe_json(url))
        assert items and provider._row(items[0]) is not None
        assert _check(ARCGIS, _Answers(self._whole(url))) == ONLINE

    def test_geosampas_whole_capabilities_document(self):
        url = (
            "https://wms.geosampa.prefeitura.sp.gov.br/geoserver/ows"
            "?service=WFS&request=GetCapabilities&version=2.0.0"
        )
        body = self._whole(url)
        root = wfs_module._capabilities_root(body)
        assert wfs_module._local(root.tag).endswith("Capabilities")
        assert wfs_module._feature_types_of(root)
        assert _check(WFS, _Answers(body)) == ONLINE

    def test_a_bucket_listing(self):
        url = (
            "https://sentinel-cogs.s3.us-west-2.amazonaws.com/?list-type=2&max-keys=5"
            "&prefix=sentinel-s2-l2a-cogs%2F16%2FT%2FDM%2F2024%2F7%2F"
        )
        body = self._whole(url)
        root = self._provider(S3)._listing(body)
        namespace = "{http://s3.amazonaws.com/doc/2006-03-01/}"
        assert root.tag == f"{namespace}ListBucketResult"
        assert any(item.findtext(f"{namespace}Key") for item in root.iter(f"{namespace}Contents"))
        assert _check(S3, _Answers(body)) == ONLINE

    def test_overtures_catalog_asked_by_the_url_recorded(self):
        from utk_curio.backend.app.discovery.providers import overture

        transport = recorded(RECORDINGS)
        assert _check(OVERTURE, transport) == ONLINE
        assert transport.calls == [f"{overture.STAC_BASE}/catalog.json"]
