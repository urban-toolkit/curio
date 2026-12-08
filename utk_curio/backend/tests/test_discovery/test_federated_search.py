"""Fanning out across portals, and surviving the ones that do not answer.

The property that matters most here is negative: **no single portal can fail
the request**. A federated search that 502s because one of five municipal
sites is having a bad afternoon is worse than no federated search, because it
turns someone else's outage into our bug report.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.discovery.application.browse import DiscoveryBrowse, _interleave
from utk_curio.backend.app.discovery.domain.errors import ProviderError, RateLimited
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.domain.resource import (
    DiscoveryResource,
    SearchPage,
    SearchQuery,
)
from utk_curio.backend.app.discovery.infrastructure import ratelimit
from utk_curio.backend.app.discovery.infrastructure.transport import FixtureDiscoveryTransport
from utk_curio.backend.app.discovery.providers import wfs as wfs_mod
from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(autouse=True)
def _clean():
    ratelimit.limiter.reset()
    wfs_mod.WfsProvider.clear_cache()
    yield
    ratelimit.limiter.reset()
    wfs_mod.WfsProvider.clear_cache()


def manifests(*dir_names):
    return [load_source_manifest(SHIPPED_ROOT / d) for d in dir_names]


def browse(**over):
    kwargs = {
        "user_key": "alice",
        "transport_for": lambda _m: FixtureDiscoveryTransport(FIXTURES),
    }
    kwargs.update(over)
    return DiscoveryBrowse(**kwargs)


class TestTheHappyFanOut:
    def test_rows_come_back_from_several_portals_at_once(self):
        rows, legs = browse().search_all(
            manifests("source.cityofchicago.data-portal@1", "source.saopaulo.geosampa@1"),
            SearchQuery(text="ciclo", limit=10),
        )
        # Chicago has no fixture for "ciclo", so its leg fails; GeoSampa's
        # answers. The point is that the failure did not take the other with it.
        assert any(leg["status"] == "ok" for leg in legs)
        assert rows

    def test_every_source_reports_its_own_status(self):
        sources = manifests(
            "source.saopaulo.geosampa@1",
            "source.curio.direct-url@1",
            "source.cityofchicago.data-portal@1",
        )
        _rows, legs = browse().search_all(sources, SearchQuery(text="ciclo"))
        by_id = {leg["sourceId"]: leg for leg in legs}
        assert set(by_id) == {m.id for m in sources}
        assert by_id["source.saopaulo.geosampa"]["status"] == "ok"
        assert by_id["source.curio.direct-url"]["status"] == "unsupported"

    def test_legs_are_returned_in_a_stable_order(self):
        sources = manifests("source.saopaulo.geosampa@1", "source.cityofchicago.data-portal@1")
        _r, first = browse().search_all(sources, SearchQuery(text="ciclo"))
        _r, second = browse().search_all(sources, SearchQuery(text="ciclo"))
        assert [x["sourceId"] for x in first] == [x["sourceId"] for x in second]


class TestPartialFailureIsData:
    def _legs_for(self, failure):
        class Boom:
            def json_get(self, *a, **k):
                raise failure

            def download(self, *a, **k):  # pragma: no cover
                raise failure

        _rows, legs = browse(transport_for=lambda _m: Boom()).search_all(
            manifests("source.cityofchicago.data-portal@1"), SearchQuery(text="x")
        )
        return legs[0]

    def test_a_provider_error_is_a_failed_leg_not_an_exception(self):
        leg = self._legs_for(ProviderError("the portal is confused"))
        assert leg["status"] == "failed"
        assert "confused" in leg["detail"]

    def test_a_policy_refusal_is_reported_as_refused(self):
        leg = self._legs_for(egress.EgressRefused("resolves to a private address"))
        assert leg["status"] == "refused"

    def test_a_rate_limit_is_reported_as_rate_limited(self):
        leg = self._legs_for(RateLimited("slow down"))
        assert leg["status"] == "rate-limited"

    def test_even_an_unexpected_bug_is_contained(self):
        """A provider raising something nobody anticipated must still not take
        the other portals' rows with it."""
        leg = self._legs_for(ZeroDivisionError("a provider bug"))
        assert leg["status"] == "failed"
        assert "ZeroDivisionError" in leg["detail"]

    def test_one_broken_leg_leaves_the_others_intact(self):
        good = load_source_manifest(SHIPPED_ROOT / "source.saopaulo.geosampa@1")
        bad = load_source_manifest(SHIPPED_ROOT / "source.cityofchicago.data-portal@1")

        class Selective:
            def __init__(self, manifest):
                self.manifest = manifest

            def json_get(self, url, **k):
                if "cityofchicago" in url:
                    raise ProviderError("down for maintenance")
                return FixtureDiscoveryTransport(FIXTURES).json_get(url, **k)

            def download(self, *a, **k):  # pragma: no cover
                raise NotImplementedError

        rows, legs = browse(transport_for=Selective).search_all(
            [good, bad], SearchQuery(text="ciclo", limit=10)
        )
        by_id = {leg["sourceId"]: leg["status"] for leg in legs}
        assert by_id["source.cityofchicago.data-portal"] == "failed"
        assert by_id["source.saopaulo.geosampa"] == "ok"
        assert rows, "the working portal's rows must still be returned"


class TestWhatIsNotEvenTried:
    def test_a_source_with_no_search_is_marked_and_never_contacted(self):
        contacted = []

        class Spy:
            def json_get(self, url, **k):
                contacted.append(url)
                return "{}"

            def download(self, *a, **k):  # pragma: no cover
                raise NotImplementedError

        _rows, legs = browse(transport_for=lambda _m: Spy()).search_all(
            manifests("source.curio.direct-url@1"), SearchQuery(text="x")
        )
        assert legs[0]["status"] == "unsupported"
        assert contacted == [], "a link-only source must not be asked"

    def test_a_source_needing_a_token_you_lack_is_marked_needs_token(self):
        from dataclasses import replace

        base = load_source_manifest(SHIPPED_ROOT / "source.cityofchicago.data-portal@1")
        gated = replace(base, auth=replace(base.auth, mode="required-token"))
        _rows, legs = browse().search_all([gated], SearchQuery(text="crimes"))
        assert legs[0]["status"] == "needs-token"
        assert "token" in legs[0]["detail"]

    def test_holding_the_token_lets_it_through(self):
        from dataclasses import replace

        base = load_source_manifest(SHIPPED_ROOT / "source.cityofchicago.data-portal@1")
        gated = replace(base, auth=replace(base.auth, mode="required-token"))
        _rows, legs = browse(credential_for=lambda _m: "X-App-Token:secret").search_all(
            [gated], SearchQuery(text="crimes")
        )
        assert legs[0]["status"] == "ok"


class TestBounds:
    def test_the_rate_limit_applies_per_leg(self):
        source = load_source_manifest(SHIPPED_ROOT / "source.saopaulo.geosampa@1")
        b = browse()
        # Spend the bucket, then fan out: the leg reports rate-limited rather
        # than the fan-out being a way around the per-source bound.
        for _ in range(source.requests_per_minute):
            ratelimit.limiter.check("alice", source.dir_name, source.requests_per_minute)
        _rows, legs = b.search_all([source], SearchQuery(text="ciclo"))
        assert legs[0]["status"] == "rate-limited"

    def test_the_merge_respects_the_limit(self):
        rows = _interleave(
            [
                SearchPage(resources=tuple(_row(f"a{i}") for i in range(10))),
                SearchPage(resources=tuple(_row(f"b{i}") for i in range(10))),
            ],
            limit=6,
        )
        assert len(rows) == 6

    def test_rows_are_interleaved_so_no_portal_owns_the_first_screen(self):
        rows = _interleave(
            [
                SearchPage(resources=tuple(_row(f"a{i}") for i in range(4))),
                SearchPage(resources=tuple(_row(f"b{i}") for i in range(4))),
            ],
            limit=6,
        )
        assert [r.resource_id for r in rows] == ["a0", "b0", "a1", "b1", "a2", "b2"]

    def test_a_short_source_does_not_stop_the_round_robin(self):
        rows = _interleave(
            [
                SearchPage(resources=(_row("a0"),)),
                SearchPage(resources=tuple(_row(f"b{i}") for i in range(3))),
            ],
            limit=10,
        )
        assert [r.resource_id for r in rows] == ["a0", "b0", "b1", "b2"]

    def test_no_sources_is_an_empty_result_not_a_crash(self):
        rows, legs = browse().search_all([], SearchQuery(text="x"))
        assert rows == [] and legs == []


def _row(rid: str) -> DiscoveryResource:
    return DiscoveryResource(source_id="source.a.b", resource_id=rid, name=rid)


class TestARefusedLegGivesTheHostAndThePolicysReason:
    """A portal whose host resolves to an address the address check refuses
    is a ``refused`` leg, whose detail gives the host and the policy's
    reason. The server's log has the address."""

    def test_a_portal_whose_host_the_check_refuses_is_a_refused_leg_with_the_host_and_the_reason(
        self, tmp_path, monkeypatch, caplog,
    ):
        """The leg goes through the network transport, whose request the
        real check refuses: the stand-in lookup resolves the portal's host
        to a private address."""
        import logging

        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure.transport import HttpDiscoveryTransport
        from utk_curio.backend.tests.test_discovery.conftest import a_manifest, write_source

        host, address = "leg-portal.example", "10.213.17.43"

        def _resolve(name):
            if name == host:
                return [address]
            raise OSError(f"no stand-in answer for {name}")

        portal = load_source_manifest(write_source(tmp_path, "source.test.leg@1", a_manifest(
            id="source.test.leg", name="Leg Portal",
            provider={"type": "ckan", "baseUrl": f"https://{host}", "options": {}})))
        monkeypatch.setattr(egress_policy, "_default_resolver", _resolve)
        caplog.set_level(logging.WARNING, logger="utk_curio.backend.app.common.egress_policy")
        _rows, legs = browse(transport_for=lambda _m: HttpDiscoveryTransport()).search_all(
            [portal], SearchQuery(text="trees")
        )
        leg = legs[0]
        assert leg["status"] == "refused", leg
        assert address not in leg["detail"], leg
        assert host in leg["detail"] and "non-public address" in leg["detail"], leg
        messages = [record.getMessage() for record in caplog.records]
        assert any(host in message and address in message for message in messages), messages
