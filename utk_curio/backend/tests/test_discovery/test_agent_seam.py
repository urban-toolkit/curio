"""The Discovery Catalog as an agent surface.

The Dataset Finder's external lane used to dead-end: it could *name* a portal
dataset and nothing could act on it, so the only move was a handoff to Node
Builder to write fetch code. These cover what makes it actionable, and the
guard rails on that.

The structural one matters most: a download writes bytes into the user's store
and mints a catalog row, so it is a **mutate** contract. It goes through the
proposal/apply path and cannot be executed by the model loop at all.

An endpoint of the catalog, such as an aerial photo whose service is asked for
its tiles as they are used, takes the same path. Adding one downloads nothing,
and what offers it to an agent or a person says so.
"""

from __future__ import annotations

import json

import pytest
from flask import g

from utk_curio.backend.app.agents.domain import agent_text, builtin, content
from utk_curio.backend.app.agents.application import tool_rounds
from utk_curio.backend.app.agents.application import tools
from utk_curio.backend.app.agents.application import verify
from utk_curio.backend.app.agents.application.proposals import acquire
from utk_curio.backend.app.agents.application.proposals.acquire import _mint_row_acquirable
from utk_curio.backend.app.agents.application.tool_rounds import _egress_cost
from utk_curio.backend.app.agents.application.turns import delegates
from utk_curio.backend.app.agents.application.turns.grounding import _verify_candidate_parts
from utk_curio.backend.app.agents.application.turns.roster import _LazyRoster
from utk_curio.backend.app.agents.infrastructure import egress
from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository
from utk_curio.backend.app.discovery.infrastructure import transport
from utk_curio.backend.app.discovery.service import DiscoveryService
from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT, workers_finish_first, write_source

CHICAGO = "source.cityofchicago.data-portal@1"
#: What the roster says of a portal, and of a service beside what it offers.
ROSTER_ROW = {"sourceId", "name", "provider", "publisher", "description", "formats", "searchable", "credential"}
#: Each source of the shipped catalog, its manifest as it is written.
SHIPPED = {
    path.parent.name: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted(SHIPPED_ROOT.glob("*/manifest.json"))
}
#: Each endpoint of it, by its source and its own id: a resource whose service
#: is asked for its files as they are used, as its ``request`` says.
ENDPOINTS = [
    (source_id, resource["id"])
    for source_id, manifest in SHIPPED.items()
    for resource in manifest.get("resources", ())
    if resource.get("request")
]


def _protocol(name: str) -> str:
    """A section of the base entry's ``protocol.md``, as a run reads it."""
    return agent_text.section(builtin.PROTOCOL_FILE, name)


def _roster() -> list[dict]:
    """The rows ``discovery.sources`` answers a run with."""
    status, text = tools.execute_read_tool(
        "discovery.sources", user_key="1", project_id="p", target=None, params={}
    )
    assert status == "ok", text
    return json.loads(text)["sources"]


def _resource(source_id: str, resource_id: str) -> dict:
    """A resource of the shipped catalog, as its source's manifest is written."""
    [resource] = [row for row in SHIPPED[source_id]["resources"] if row["id"] == resource_id]
    return resource


def _said_of(source_id: str, resource_id: str) -> dict:
    """What an agent reads of an endpoint: its id and its name, what its
    request answers with, and where it lies."""
    resource = _resource(source_id, resource_id)
    request = resource["request"]
    return {"resourceId": resource_id, "name": resource["name"],
            "returns": request["returns"], "bounds": request["tile"]["bounds"]}


def _asks_a_person(source_id: str, resource_id: str) -> bool:
    """Whether adding the resource needs an answer of a person: a parameter of
    its own, or of its source, is required."""
    taken = {}
    for declared in (SHIPPED[source_id], _resource(source_id, resource_id)):
        taken.update({parameter["id"]: parameter for parameter in declared.get("parameters", ())})
    return any(parameter.get("required") for parameter in taken.values())


@pytest.fixture()
def asked(fixture_corpus, monkeypatch) -> list[str]:
    """No portal and no service answers: each request the Discovery Catalog
    makes of one is noted here, then fails."""
    urls: list[str] = []

    def ask(self, url, *_args, **_kwargs):
        urls.append(url)
        raise transport.DiscoveryTransportError(f"{url} did not answer", unanswered=True)

    for verb in ("json_get", "get_page", "download"):
        monkeypatch.setattr(transport.FixtureDiscoveryTransport, verb, ask)
    return urls


@pytest.fixture()
def propose(app, monkeypatch):
    """Asks for a ``discovery.acquire`` proposal as a run does, in a dataflow
    that is saved: its status, what the model reads, the card, and the
    proposal that is kept, the last two None when it is refused."""
    kept: list[dict] = []
    monkeypatch.setattr(acquire.dataflow_docs, "live", lambda *_args, **_kwargs: {"dataflow": {"nodes": []}})
    monkeypatch.setattr(
        acquire.agents_store, "_store_proposal",
        lambda _user_key, _project_id, _spec, _loop_ctx, proposal, _part: kept.append(proposal),
    )

    def ask(source_id: str, resource_id: str, **params):
        kept.clear()
        status, text, card = acquire._mint_discovery_acquire(
            "1", "p", {}, {"params": {"sourceId": source_id, "resourceId": resource_id, **params}}
        )
        return status, text, card, kept[0] if kept else None

    return ask


@pytest.fixture()
def alice(app, user_and_token, shipped_root, monkeypatch):
    """The account the request is of. A job ends before the request that
    starts it goes on."""
    user, _token = user_and_token
    workers_finish_first(monkeypatch)
    g.user = user
    return user


class TestTheContracts:
    def test_the_roster_and_search_are_reads(self):
        assert tools.REGISTRY["discovery.sources"].effect == "read"
        assert tools.REGISTRY["discovery.search"].effect == "read"

    def test_a_download_is_a_mutate(self):
        assert tools.REGISTRY["discovery.acquire"].effect == "mutate"

    def test_a_download_cannot_be_executed_by_the_model_loop(self, monkeypatch):
        """The gate is structural, not a flag: the read executor has no branch
        for it, so a granted mutate contract falls through to "unknown read
        tool" and can only ever mint a proposal."""
        from utk_curio.backend.app.projects import storage as projects_storage

        # A spec exists, so the fall-through is reached rather than the earlier
        # "no saved project spec" guard - which would pass this test for the
        # wrong reason.
        monkeypatch.setattr(projects_storage, "read_spec", lambda *a, **k: {"nodes": []})
        status, text = tools.execute_read_tool(
            "discovery.acquire", user_key="1", project_id="p", target=None, params={}
        )
        assert status == "error"
        assert "unknown read tool" in text

    def test_the_read_tools_reach_their_own_branch(self, monkeypatch, app, shipped_root):
        """The twin of the above: proving the fall-through is reached for the
        mutate contract means little unless the reads are NOT falling through
        to it."""
        status, _text = tools.execute_read_tool(
            "discovery.sources", user_key="1", project_id="p", target=None, params={}
        )
        assert status == "ok"

    def test_the_search_description_warns_about_the_fan_out_cost(self):
        """A model that does not know a fan-out costs one call per portal will
        spend the whole run budget on its first search."""
        description = tools.REGISTRY["discovery.search"].description
        assert "PER PORTAL" in description
        assert "sourceId" in description

    def test_the_acquire_description_says_review_comes_first(self):
        description = tools.REGISTRY["discovery.acquire"].description
        assert "review" in description.lower()
        assert "without their approval" in description


class TestTheEgressBudget:
    def test_the_roster_is_free(self):
        """It reads manifests off disk. Charging it would burn a run's
        allowance on a call that contacts nobody."""
        from utk_curio.backend.app.agents.application.tool_rounds import _EGRESS_TOOLS

        assert "discovery.sources" not in _EGRESS_TOOLS

    def test_a_targeted_search_costs_one(self):
        assert _egress_cost("discovery.search", {"sourceId": "source.a.b@1"}) == 1

    def test_a_fan_out_costs_one_per_portal(self, app, shipped_root):
        """A flat tick would let one tool call issue five requests against a
        budget of four - the same undercount CallBudget's docstring records
        being fixed once already."""
        cost = _egress_cost("discovery.search", {})
        assert cost > 1, "the shipped set has several searchable portals"

    def test_a_search_of_one_source_costs_nothing_when_it_asks_no_one(self, app, shipped_root):
        """A storage and a service source declare what they hold, a model
        source holds no dataset, and a portal may take no search: a search of
        one of those reaches no one. That of any other portal costs one."""
        sources = tools._discovery_service().list_catalog()["sources"]
        costs = {s["dirName"]: _egress_cost("discovery.search", {"sourceId": s["dirName"]}) for s in sources}
        assert costs == {
            s["dirName"]: 1 if s["kind"] == "portal" and s["capabilities"]["search"] else 0 for s in sources
        }
        assert set(costs.values()) == {0, 1}

    def test_a_search_that_asks_no_one_runs_when_the_web_budget_is_spent(self, app, shipped_root, asked):
        """It is charged nothing, before the budget is spent and after. A
        portal's search is refused then, as every read of the web is."""
        source_id, resource_id = ENDPOINTS[0]
        spent = egress.MAX_CALLS_PER_RUN

        def search(source: str, calls: int) -> tuple[str, str, int]:
            run = {"granted": ["discovery.search"], "attachment_id": "a1", "egressCalls": calls}
            status, text = tool_rounds._execute_tool_request(
                "1", "p", run, {"tool": "discovery.search", "params": {"sourceId": source}}, [], []
            )
            return status, text, run["egressCalls"]

        for calls in (0, spent):
            status, text, charged = search(source_id, calls)
            assert (status, charged) == ("ok", calls), text
            assert [row["resourceId"] for row in json.loads(text)["resources"]] == [resource_id]
        refusal = agent_text.message("tool-round.egress-spent", calls=spent)
        assert search(CHICAGO, spent) == ("error", refusal, spent)
        assert asked == []

    def test_an_unreadable_roster_falls_back_to_one(self, monkeypatch):
        """A cost calculation must never fail a run."""
        monkeypatch.setattr(
            tools, "_discovery_service", lambda: (_ for _ in ()).throw(RuntimeError("no"))
        )
        assert _egress_cost("discovery.search", {}) == 1

    def test_other_tools_still_cost_one(self):
        assert _egress_cost("web.fetch", {}) == 1


class TestTheCandidateLane:
    def _part(self, **row):
        base = {"name": "Bike Routes", "sourceType": "portal"}
        base.update(row)
        return {"type": "datasetCandidates", "lanes": {"external": [base]}}

    def test_a_row_with_neither_field_parses_as_before(self):
        row = content._parse_candidate_row(
            {"name": "X", "sourceType": "portal", "url": "https://a.example/x"}, "external"
        )
        assert row is not None
        assert "sourceId" not in row and "resourceId" not in row

    def test_a_row_may_carry_a_grounded_coordinate(self):
        row = content._parse_candidate_row(
            {
                "name": "X",
                "sourceType": "discovery",
                "sourceId": "source.a.b@1",
                "resourceId": "abcd-1234",
            },
            "external",
        )
        assert row["sourceId"] == "source.a.b@1"
        assert row["resourceId"] == "abcd-1234"

    def test_half_a_coordinate_invalidates_the_row(self):
        """Fail-open to text, the same rule every other field follows."""
        for partial in ({"sourceId": "source.a.b@1"}, {"resourceId": "abcd-1234"}):
            assert (
                content._parse_candidate_row(
                    {"name": "X", "sourceType": "portal", **partial}, "external"
                )
                is None
            )

    def test_discovery_is_an_accepted_source_type(self):
        assert "discovery" in content._CANDIDATE_SOURCE_TYPES

    def test_the_byte_budget_grew_with_the_fields(self):
        """Derived rather than picked, so a widened field cannot silently
        re-open the #269 leak - which means it has to actually be re-derived."""
        assert content._CANDIDATE_ROW_MAX_BYTES >= 2 * content._CANDIDATE_NAME_MAX_CHARS


class TestOnlyTheRuntimeSaysActionable:
    """The model may NAME a source; it may not claim Curio can download it.

    This is the catalog lane's mandatory-``datasetId`` discipline applied one
    lane over. One function answers it, from the roster and the probe.
    """

    CHICAGO = {"sourceId": "source.cityofchicago.data-portal@1", "resourceId": "ijzp-q8t2"}
    DIRECT = "source.curio.direct-url@1"
    URL = "https://data.example.org/areas.geojson"
    GEOJSON = {"status": "verified", "httpStatus": 200, "contentType": "application/geo+json"}

    def _row(self, **fields):
        row = {"name": "Bike Routes", "sourceType": "discovery", **fields}
        if "verification" in row:
            row["access"] = verify.classify_access(row["verification"], row.get("url"))["access"]
        _mint_row_acquirable(row, _LazyRoster())
        return row

    def test_a_model_claim_is_stripped(self, app, shipped_root):
        assert self._row(acquirable=True).get("acquirable") is None

    def test_a_real_connector_source_is_marked(self, app, shipped_root, fixture_corpus):
        assert self._row(**self.CHICAGO)["acquirable"] is True

    def test_the_run_grant_does_not_decide_it(self, app, shipped_root, fixture_corpus):
        # A person confirming the row uses the download route, which needs only
        # their sign-in; there is no grant to consult here at all.
        row = {"name": "Bike Routes", "sourceType": "discovery", **self.CHICAGO}
        parts = [{"type": "datasetCandidates", "lanes": {"external": [row]}}]
        _verify_candidate_parts(parts)
        assert row["acquirable"] is True

    def test_a_connector_row_whose_landing_page_is_a_portal_is_still_downloadable(
        self, app, shipped_root, fixture_corpus
    ):
        row = self._row(**self.CHICAGO, url="https://data.cityofchicago.org/d/ijzp-q8t2",
                        verification={"status": "verified", "httpStatus": 200,
                                      "contentType": "text/html"})
        assert row["access"] == verify.ACCESS_MANUAL
        assert row["acquirable"] is True

    def test_an_invented_source_is_not_marked(self, app, shipped_root):
        assert self._row(sourceId="source.made.up@1", resourceId="x").get("acquirable") is None

    def test_a_resource_its_source_does_not_describe_is_not_marked(
        self, app, shipped_root, fixture_corpus
    ):
        """A real source with a resource id it does not have: the Discovery
        Catalog is asked to describe the resource, as for a discovery.acquire
        proposal, and the coordinate it does not confirm leaves the row. The
        recorded resource of the same source stays downloadable."""
        made_up = self._row(sourceId=self.CHICAGO["sourceId"], resourceId="zzzz-0000")
        assert made_up.get("acquirable") is None
        assert "sourceId" not in made_up and "resourceId" not in made_up
        assert self._row(**self.CHICAGO)["acquirable"] is True

    def test_a_spent_web_budget_confirms_no_resource(self, app, shipped_root, fixture_corpus):
        """Asking the source spends the run's web budget, like a probe: with
        none left, the source is not asked, and the row stays on the card
        with its coordinate, unconfirmed and not offered for download."""
        row = {"name": "Crimes", "sourceType": "discovery", **self.CHICAGO}
        parts = [{"type": "datasetCandidates", "lanes": {"external": [row]}}]
        _verify_candidate_parts(parts, {"_egress_budget": egress.CallBudget(0)})
        assert row.get("acquirable") is None
        assert (row["sourceId"], row["resourceId"]) == (self.CHICAGO["sourceId"], self.CHICAGO["resourceId"])

    def test_a_parent_is_told_how_many_ids_went_unconfirmed(self, app, shipped_root, fixture_corpus):
        """The parent model reads a delegated card through its summary, which
        says how many ids the spent budget left unconfirmed, as a cut list
        says what it left out."""
        from utk_curio.backend.app.agents.application.turns import delegates

        child = json.dumps({"datasetCandidates": {"lanes": {
            "external": [{"name": "Crimes", "sourceType": "discovery", **self.CHICAGO}],
            "catalog": [],
        }}})
        part, text, outcome = delegates._mint_candidates_from_delegate(
            {"_egress_budget": egress.CallBudget(0)}, child, [],
        )
        assert outcome == "ok" and part["lanes"]["external"][0].get("acquirable") is None
        assert "1 Discovery resource id went unconfirmed, and a row whose id went unconfirmed" in text

    def test_a_row_with_no_coordinate_is_not_marked(self, app, shipped_root):
        assert self._row(url="https://a.example/x").get("acquirable") is None

    def test_a_direct_url_row_needs_the_probe(self, app, shipped_root):
        row = self._row(sourceId=self.DIRECT, resourceId=self.URL, url=self.URL,
                        verification=self.GEOJSON)
        assert row["acquirable"] is True

    def test_a_direct_url_row_is_refused_on_any_missing_condition(self, app, shipped_root):
        http = self.URL.replace("https://", "http://")
        cases = {
            "not https": dict(resourceId=http, url=http, verification=self.GEOJSON),
            "resourceId is not the probed url": dict(
                resourceId="https://elsewhere.example/x.geojson", url=self.URL,
                verification=self.GEOJSON),
            "the probe saw a page": dict(resourceId=self.URL, url=self.URL, verification={
                "status": "verified", "httpStatus": 200, "contentType": "text/html"}),
            "a type the source cannot store": dict(resourceId=self.URL, url=self.URL, verification={
                "status": "verified", "httpStatus": 200,
                "contentType": "application/octet-stream"}),
            # A zip was refused here too until Curio unpacked zips; see
            # test_a_direct_url_archive_curio_unpacks_is_downloadable.
            "an archive Curio does not unpack": dict(resourceId=self.URL, url=self.URL, verification={
                "status": "verified", "httpStatus": 200,
                "contentType": "application/x-7z-compressed"}),
        }
        for why, fields in cases.items():
            assert self._row(sourceId=self.DIRECT, **fields).get("acquirable") is None, why

    def test_a_direct_url_archive_curio_unpacks_is_downloadable(self, app, shipped_root):
        """A GTFS feed or a zipped shapefile: the Discovery Catalog unpacks it,
        so the row downloads rather than teaching a manual download, whether
        the probe saw a zip content type or only the link's suffix."""
        url = "https://data.example.org/google_transit.zip"
        for content_type in ("application/zip", "application/octet-stream"):
            row = self._row(sourceId=self.DIRECT, resourceId=url, url=url, verification={
                "status": "verified", "httpStatus": 200, "contentType": content_type})
            assert row["access"] == verify.ACCESS_FETCHABLE, content_type
            assert row["acquirable"] is True, content_type

    def test_a_plain_link_to_a_storable_file_becomes_a_direct_url_download(
        self, app, shipped_root
    ):
        row = self._row(url=self.URL, verification=self.GEOJSON)
        assert row["acquirable"] is True
        assert (row["sourceId"], row["resourceId"]) == (self.DIRECT, self.URL)

    def test_a_plain_link_that_does_not_qualify_keeps_no_coordinate(self, app, shipped_root):
        page = {"status": "verified", "httpStatus": 200, "contentType": "text/html"}
        row = self._row(url=self.URL, verification=page)
        assert row.get("acquirable") is None
        assert "sourceId" not in row and "resourceId" not in row
        http = self._row(url=self.URL.replace("https://", "http://"), verification=self.GEOJSON)
        assert "sourceId" not in http

    def test_a_downloadable_row_carries_no_portal_steps(self, app, shipped_root, fixture_corpus):
        row = {"name": "Bike Routes", "sourceType": "discovery", **self.CHICAGO,
               "access": verify.ACCESS_MANUAL, "downloadSteps": ["Open the portal page"]}
        _mint_row_acquirable(row, _LazyRoster())
        assert row["acquirable"] is True and "downloadSteps" not in row

    def test_a_charset_parameter_does_not_hide_the_type(self, app, shipped_root):
        row = self._row(sourceId=self.DIRECT, resourceId=self.URL, url=self.URL,
                        verification={**self.GEOJSON,
                                      "contentType": "application/geo+json; charset=utf-8"})
        assert row["acquirable"] is True


class TestTheInstructionIsGrantShaped:
    def test_a_run_without_the_discovery_tool_gets_the_old_text_byte_identical(self):
        """Changing the prompt for every existing agent would be a behaviour
        change nobody asked for."""
        without = content.tail_instruction([("catalog.search", "x")])
        assert _protocol("dataset-candidates-from-portals") not in without

    def test_a_run_with_it_is_told_about_the_fields(self):
        with_discovery = content.tail_instruction(
            [("catalog.search", "x"), ("discovery.search", "y")]
        )
        assert _protocol("dataset-candidates-from-portals") in with_discovery
        assert "sourceId" in with_discovery

    def test_the_discovery_tool_alone_still_unlocks_the_schema(self):
        """A run that can search portals can fill the external lane even
        without the Data Catalog tool."""
        only_discovery = content.tail_instruction([("discovery.search", "y")])
        assert _protocol("dataset-candidates") in only_discovery

    def test_the_addendum_forbids_inventing_a_pair(self):
        assert "Never invent" in _protocol("dataset-candidates-from-portals")


class TestTheRosterExecutor:
    def test_it_reports_sources_without_a_credential_value(self, app, shipped_root):
        status, text = tools.execute_read_tool(
            "discovery.sources", user_key="1", project_id="p", target=None, params={}
        )
        assert status == "ok"
        payload = json.loads(text)
        assert payload["sources"]
        assert {row["credential"] for row in payload["sources"]} <= {"none needed", "in place", "missing"}
        kinds = {s["dirName"]: s["kind"] for s in tools._discovery_service().list_catalog()["sources"]}
        for row in payload["sources"]:
            # A service is listed for what it offers, which its row names.
            offers = {"resources"} if kinds[row["sourceId"]] == "service" else set()
            assert set(row) == ROSTER_ROW | offers

    @pytest.mark.parametrize("required, present, said", [
        (False, False, "none needed"),
        (False, True, "in place"),
        (True, True, "in place"),
        (True, False, "missing"),
    ])
    def test_a_row_says_whether_a_credential_is_needed_and_there(self, required, present, said):
        """The row said ``credentialReady: true`` of a public source, and the
        Dataset Finder told a person adding France's photo, which takes no
        key, that their account already held the credential for it."""
        row = tools._discovery_source_row(
            {"dirName": "source.a.b@1", "auth": {"required": required, "present": present}})
        assert row["credential"] == said

    def test_every_public_source_needs_none(self, app, shipped_root):
        public = {s["dirName"] for s in tools._discovery_service().list_catalog(auth="public")["sources"]}
        said = {row["sourceId"]: row["credential"] for row in _roster() if row["sourceId"] in public}
        assert set(said.values()) == {"none needed"}, said
        assert {source for source, _resource_id in ENDPOINTS} <= set(said)

    def test_it_lists_every_portal_then_the_services(self, app, shipped_root):
        kinds = {s["dirName"]: s["kind"] for s in tools._discovery_service().list_catalog()["sources"]}
        listed = [row["sourceId"] for row in _roster()]
        portals = [source for source, kind in kinds.items() if kind == "portal"]
        assert listed[:len(portals)] == portals
        assert {kinds[source] for source in listed[len(portals):]} == {"service"}


class TestStorageSourcesAreNotOffered:
    """A storage row is added from the Discovery Catalog page, where it can be
    narrowed, so no agent tool lists, searches, or proposes one."""

    EXAMPLE = "source.curio.example-storage@1"

    def test_the_roster_leaves_them_out(self, app, shipped_root):
        status, text = tools.execute_read_tool(
            "discovery.sources", user_key="1", project_id="p", target=None, params={}
        )
        assert status == "ok"
        assert self.EXAMPLE not in text
        assert "source.cityofchicago.data-portal@1" in text

    def test_a_search_of_one_says_it_is_unsupported(self, app, shipped_root):
        rows, legs = tools._discovery_search_rows({"sourceId": self.EXAMPLE, "q": "noise"})
        assert rows == [] and legs == [{"sourceId": self.EXAMPLE, "status": "unsupported"}]

    def test_a_fan_out_neither_contacts_nor_charges_for_them(self, app, shipped_root, monkeypatch):
        seen = {}

        def search_all(self, **kwargs):
            seen.update(kwargs)
            return {"resources": [], "sources": []}

        monkeypatch.setattr(DiscoveryService, "search_all", search_all)
        tools._discovery_search_rows({"q": "noise"})
        assert seen["include_storage"] is False
        listing = tools._discovery_service().list_catalog()["sources"]
        # A service (OpenStreetMap) is not a portal either: see the classes below.
        portals = [s for s in listing if s["kind"] == "portal" and s["capabilities"]["search"]]
        assert _egress_cost("discovery.search", {}) == len(portals)

    def test_a_row_from_one_is_not_marked_acquirable(self, app, shipped_root):
        row = {"name": "Noise", "sourceType": "discovery", "sourceId": self.EXAMPLE, "resourceId": "noise"}
        _mint_row_acquirable(row, _LazyRoster())
        assert row.get("acquirable") is None

    def test_a_proposal_for_one_is_refused(self, app, shipped_root, monkeypatch):
        status, text, card = acquire._mint_discovery_acquire(
            "1", "p", {}, {"params": {"sourceId": self.EXAMPLE, "resourceId": "noise"}}
        )
        assert status == "refused" and card is None
        assert "storage source" in text


class TestServicesThatNeedAnAreaAreNotOffered:
    """What such a service holds downloads for an area set on its page in the
    Discovery Catalog, so, as for storage, no agent tool lists, searches, or
    proposes any of it."""

    OSM = "source.osm.openstreetmap@1"

    def test_the_roster_leaves_them_out(self, app, shipped_root):
        status, text = tools.execute_read_tool(
            "discovery.sources", user_key="1", project_id="p", target=None, params={}
        )
        assert status == "ok"
        assert self.OSM not in text

    def test_a_search_of_one_says_it_is_unsupported(self, app, shipped_root):
        rows, legs = tools._discovery_search_rows({"sourceId": self.OSM, "q": "buildings"})
        assert rows == [] and legs == [{"sourceId": self.OSM, "status": "unsupported"}]

    def test_a_fan_out_is_not_charged_for_them(self, app, shipped_root):
        listing = tools._discovery_service().list_catalog()["sources"]
        searchable = [s for s in listing if s["kind"] != "storage" and s["capabilities"]["search"]]
        services = {s["dirName"] for s in searchable if s["kind"] in ("service", "model")}
        assert {self.OSM, "source.mapillary.imagery@1", "source.huggingface.models@1"} <= services
        assert _egress_cost("discovery.search", {}) == len(searchable) - len(services)

    def test_a_row_from_one_is_not_marked_acquirable(self, app, shipped_root):
        row = {"name": "Buildings", "sourceType": "discovery", "sourceId": self.OSM, "resourceId": "buildings"}
        _mint_row_acquirable(row, _LazyRoster())
        assert row.get("acquirable") is None

    def test_a_proposal_for_one_is_refused(self, app, shipped_root):
        status, text, card = acquire._mint_discovery_acquire(
            "1", "p", {}, {"params": {"sourceId": self.OSM, "resourceId": "buildings"}}
        )
        assert status == "refused" and card is None
        assert "downloads for an area set on its page" in text


class TestWhatAServiceOffers:
    """One rule for every service: agents are offered each resource whose add
    needs no answer of a person, and are told of no other, in the roster, in a
    search and on a card."""

    def test_the_catalogs_services_offer_what_needs_no_answer_and_nothing_else(self, app, shipped_root, asked):
        needs = {
            (source["dirName"], resource["resourceId"]): _asks_a_person(source["dirName"], resource["resourceId"])
            for source in tools._discovery_service().list_catalog()["sources"] if source["kind"] == "service"
            for resource in source["resources"]
        }
        offered = {coordinate for coordinate, needs_an_answer in needs.items() if not needs_an_answer}
        assert offered and offered != set(needs), "the catalog has a resource of each kind"
        listed = {(row["sourceId"], resource["resourceId"])
                  for row in _roster() for resource in row.get("resources", ())}
        assert listed == offered
        found = {(row["sourceId"], row["resourceId"])
                 for source_id in sorted({source_id for source_id, _resource_id in needs})
                 for row in tools._discovery_search_rows({"sourceId": source_id})[0]}
        assert found == offered
        roster, on_a_card = _LazyRoster(), set()
        for source_id, resource_id in needs:
            row = {"name": "A row", "sourceType": "discovery", "sourceId": source_id, "resourceId": resource_id}
            _mint_row_acquirable(row, roster)
            if row.get("acquirable"):
                on_a_card.add((source_id, resource_id))
        assert on_a_card == offered
        assert asked == []

    def test_one_service_offers_a_resource_and_keeps_another_out(self, app, discovery_dir, asked, propose):
        """An area one resource can do without and another needs: the first
        is offered, as the download it is, since it is no endpoint."""
        source_id = "source.overture.maps@1"
        manifest = json.loads(json.dumps(SHIPPED[source_id]))
        [area] = manifest["parameters"]
        first, second = manifest["resources"][:2]
        assert area["required"] is True
        first["parameters"] = [{**area, "required": False}]
        write_source(discovery_dir, source_id, manifest)

        [listed] = _roster()
        assert listed["resources"] == [{"resourceId": first["id"], "name": first["name"]}]
        for params in ({"sourceId": source_id}, {"q": second["name"]}, {}):
            [row] = tools._discovery_search_rows(params)[0]
            assert row["resourceId"] == first["id"], params
            assert not {"returns", "bounds"} & set(row)
        status, _text, card, _kept = propose(source_id, first["id"], format="parquet")
        assert (status, card["summary"]) == ("proposed", f"Download dataset · {first['name']}")
        status, text, card, kept = propose(source_id, second["id"], format="parquet")
        assert (status, card, kept) == ("refused", None, None)
        assert "downloads for an area set on its page" in text
        assert asked == []


class TestAnEndpointIsOffered:
    """Every endpoint of the catalog, found and proposed as what it is: added
    to the Data Catalog, with nothing to download. Its source declares it, so
    no service is asked for any of this."""

    def test_the_roster_says_what_it_answers_with_and_where_it_lies(self, app, shipped_root):
        listed = {row["sourceId"]: row["resources"] for row in _roster() if "resources" in row}
        assert ENDPOINTS
        for source_id, resource_id in ENDPOINTS:
            assert _said_of(source_id, resource_id) in listed[source_id]

    def test_a_search_of_its_source_finds_it(self, app, shipped_root, asked):
        for source_id, resource_id in ENDPOINTS:
            said = _said_of(source_id, resource_id)
            rows, unavailable = tools._discovery_search_rows({"sourceId": source_id, "q": said["name"]})
            assert (said, unavailable) in [({key: row.get(key) for key in said}, []) for row in rows]
            # Named as the roster names it, or its row would not be kept on a card.
            assert {row["sourceId"] for row in rows} == {source_id}
        assert asked == []

    def test_a_search_of_every_source_finds_it_though_no_portal_answers(self, app, shipped_root, asked):
        for source_id, resource_id in ENDPOINTS:
            said = _said_of(source_id, resource_id)
            rows, unavailable = tools._discovery_search_rows({"q": said["name"]})
            assert (source_id, said) in [(row["sourceId"], {key: row.get(key) for key in said}) for row in rows]
            assert unavailable, "a portal answered"
        assert asked, "no portal was asked"

    def test_a_search_finds_it_though_the_portals_fill_every_place(self, app, shipped_root, monkeypatch):
        """By a word only its source says, and the portals' rows stay as many
        as they are without it."""
        from utk_curio.backend.app.discovery.application.browse import DiscoveryBrowse
        from utk_curio.backend.app.discovery.domain.resource import DiscoveryResource, SearchPage

        def full_page(self, manifest, query):
            rows = tuple(
                DiscoveryResource(source_id=manifest.id, resource_id=f"r{i}", name=f"Imagery {i}")
                for i in range(query.limit)
            )
            return {"status": "ok", "count": len(rows)}, SearchPage(resources=rows)

        monkeypatch.setattr(DiscoveryBrowse, "_leg", full_page)
        rows, _unavailable = tools._discovery_search_rows({"q": "imagery"})
        found = [(row["sourceId"], row["resourceId"]) for row in rows]
        portals = {row["sourceId"] for row in _roster() if "resources" not in row}
        assert {source_id for source_id, _resource_id in found[:20]} <= portals
        assert set(found[20:]) == set(ENDPOINTS)

    def test_a_finder_that_calls_no_tool_is_told_of_it_whatever_its_one_search_finds(self, app, shipped_root, asked):
        """A Solve's Dataset Finder is handed one search for its node's whole
        goal, and no endpoint says every word of a goal."""
        handed = delegates._delegated_discovery_rows({"mission": "Compare the roofs of two neighborhoods, by year"})
        assert handed["resources"] == []
        # Each service of the roster, and nothing that the roster leaves out.
        assert handed["services"] == [
            {"sourceId": row["sourceId"], "resources": row["resources"]} for row in _roster() if "resources" in row
        ]
        told = {(service["sourceId"], resource["resourceId"]): resource
                for service in handed["services"] for resource in service["resources"]}
        for source_id, resource_id in ENDPOINTS:
            assert told[source_id, resource_id] == _said_of(source_id, resource_id)

    def test_a_roster_that_cannot_be_read_takes_nothing_from_what_the_search_found(
        self, app, shipped_root, asked, monkeypatch
    ):
        def fails(self, **_kwargs):
            raise OSError("the catalog's folder could not be read")

        monkeypatch.setattr(DiscoveryService, "list_catalog", fails)
        source_id, resource_id = ENDPOINTS[0]
        handed = delegates._delegated_discovery_rows({"mission": _said_of(source_id, resource_id)["name"]})
        assert resource_id in [row["resourceId"] for row in handed["resources"]]
        assert "services" not in handed

    def test_its_row_on_a_card_says_what_its_manifest_says_and_not_what_the_model_wrote(
        self, app, shipped_root, asked
    ):
        """It can be added with no web call left to the run, and no format is
        kept of a row that downloads no file."""
        for source_id, resource_id in ENDPOINTS:
            named = {"name": "A photo", "sourceType": "discovery", "sourceId": source_id, "resourceId": resource_id}
            row = {**named, "format": "geotiff", "returns": "one image", "bounds": [0, 0, 1, 1], "acquirable": False}
            _mint_row_acquirable(row, _LazyRoster(), egress.CallBudget(0))
            said = _said_of(source_id, resource_id)
            assert row == {**named, "acquirable": True, "returns": said["returns"], "bounds": said["bounds"]}
        assert asked == []

    def test_a_row_of_a_portal_is_no_endpoint_whatever_the_model_wrote(self, app, shipped_root, fixture_corpus):
        row = {"name": "Crimes", "sourceType": "discovery", "sourceId": CHICAGO, "resourceId": "ijzp-q8t2",
               "returns": "tiles", "bounds": [-88, 41, -87, 42]}
        _mint_row_acquirable(row, _LazyRoster())
        assert row["acquirable"] is True
        assert not {"returns", "bounds"} & set(row)

    def test_its_proposal_says_that_it_is_added_and_that_nothing_downloads(self, shipped_root, asked, propose):
        for source_id, resource_id in ENDPOINTS:
            said, source = _said_of(source_id, resource_id), SHIPPED[source_id]["name"]
            # A format the model names is no refusal: an endpoint takes none.
            status, text, card, kept = propose(source_id, resource_id, format="geotiff")
            assert status == "proposed", text
            assert card["summary"] == f"Add endpoint · {said['name']}"
            assert card["preview"] == f"{said['name']} · {source} · Adding it downloads nothing"
            assert card["pins"] == {"sourceId": source_id, "resourceId": resource_id, "returns": said["returns"]}
            assert text == agent_text.message(
                "acquire.proposed-endpoint", proposal_id=card["proposalId"], name=repr(said["name"]), source=source,
            )
            for words in (card["summary"], card["preview"], text):
                assert "download" not in words.replace("downloads nothing", ""), words
            assert {key: kept[key] for key in ("sourceId", "resourceId", "format", "returns", "bounds")} == {
                "sourceId": source_id, "resourceId": resource_id, "format": None,
                "returns": said["returns"], "bounds": said["bounds"],
            }
        assert asked == []

    def test_a_proposal_for_an_id_its_source_does_not_declare_is_refused(self, shipped_root, asked, propose):
        source_id, _resource_id = ENDPOINTS[0]
        status, text, card, kept = propose(source_id, "not-there")
        assert (status, card, kept) == ("refused", None, None)
        assert "'not-there' is not a resource of" in text
        row = {"name": "A photo", "sourceType": "discovery", "sourceId": source_id, "resourceId": "not-there"}
        _mint_row_acquirable(row, _LazyRoster())
        assert row == {"name": "A photo", "sourceType": "discovery"}


class TestAnEndpointIsAdded:
    """A person confirms an endpoint's row, or applies an agent's proposal of
    it: the photo is in the Data Catalog, and no service was asked for
    anything."""

    def test_by_the_row_a_person_confirms(self, alice, asked):
        source_id, resource_id = ENDPOINTS[0]
        said, roster = _said_of(source_id, resource_id), _LazyRoster()
        row = {"lane": "external", "name": "What the model calls it", "sourceType": "discovery",
               "sourceId": source_id, "resourceId": resource_id}
        _mint_row_acquirable(row, roster)
        rows = [row]
        [added] = acquire._acquire_confirmed_picks(rows, roster=roster)
        assert added["status"] == "acquired", added
        [pick] = rows
        assert (pick["lane"], pick["datasetId"]) == ("catalog", added["datasetId"])
        assert (pick["returns"], pick["bounds"]) == (said["returns"], said["bounds"])
        assert UserDatasetRepository(alice).discovery_resource_index() == {
            (source_id, resource_id): added["datasetId"],
        }
        assert asked == []

    def test_by_the_proposal_a_person_applies(self, alice, asked, propose, monkeypatch):
        """The proposal is settled as well: it is applied, and the dataflow
        that keeps it is written."""
        source_id, resource_id = ENDPOINTS[0]
        *_said, proposal = propose(source_id, resource_id)
        written: list[tuple[str, str]] = []
        monkeypatch.setattr(
            acquire.dataflow_docs, "write",
            lambda user_key, project_id, _spec, _by: written.append((user_key, project_id)),
        )
        applied = acquire._apply_discovery_acquire("1", "p", "a1", proposal["proposalId"], {}, proposal, None)
        assert (applied["status"], applied["mutationApplied"]) == ("applied", True)
        assert (proposal["status"], written) == ("applied", [("1", "p")])
        assert applied["datasetId"]
        assert UserDatasetRepository(alice).discovery_resource_index() == {
            (source_id, resource_id): applied["datasetId"],
        }
        assert asked == []


class TestALinkLandsAsTheFileItServes:
    """A person confirms a row whose link is a portal's file. Such a link has
    a query, so it is downloaded as it is, through Direct URL. On main it
    landed as the type its check read, which for these is JSON: a Socrata
    portal's metadata stands for a link to its data, and so did ArcGIS Hub's,
    which also sends its GeoJSON files as JSON. A CSV was then a JSON dataset
    nothing can load, and a map plain JSON. The first four links send the
    type and the file name here that they sent on 12-23. The last two are an
    API's, which answers JSON, whatever file its address names."""

    CSV = b"name,city\nHarold Washington,Chicago\n"
    GEOJSON = json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"name": "Harold Washington"},
        "geometry": {"type": "Point", "coordinates": [-87.628, 41.876]},
    }]}).encode()
    FILES = "https://hub.arcgis.com/api/v3/datasets"

    @pytest.mark.parametrize("link,sent_as,named,body,kind", [
        ("https://data.cityofchicago.org/resource/x8fc-8rcq.csv?$limit=50000", "text/csv; charset=UTF-8", None,
         CSV, "csv"),
        ("https://data.cityofchicago.org/resource/x8fc-8rcq.geojson?$limit=50000", "application/vnd.geo+json", None,
         GEOJSON, "geojson"),
        (f"{FILES}/119af23daa9f4bd18d5f81d79bc269fd_0/downloads/data?format=csv&spatialRefId=6923", "text/csv",
         "Bike_Lanes_in_Larger_Kansas_Cities.csv", CSV, "csv"),
        (f"{FILES}/855a63a958ec4eb9b39b89c11edb1b8a_0/downloads/data?format=geojson&spatialRefId=4326",
         "application/json", "Chicago_zip_code_boundary.geojson", GEOJSON, "geojson"),
        ("https://data.example.org/branches?limit=10", "application/json", None, b'[{"name": "Harold"}]', "json"),
        ("https://data.example.org/contents/branches.csv?ref=main", "application/json", None,
         b'[{"name": "branches.csv", "size": 20}]', "json"),
    ], ids=["socrata-csv", "socrata-geojson", "arcgis-hub-csv", "arcgis-hub-geojson", "an-api", "an-api-of-files"])
    def test_a_confirmed_row_lands_as_its_links_file(
        self, alice, tmp_path, monkeypatch, link, sent_as, named, body, kind,
    ):
        sent = {"Content-Type": sent_as}
        if named:
            sent["Content-Disposition"] = f'attachment; filename="{named}"'

        def _portal(method, url, headers=None):
            if url == link:
                return 200, sent, body, None
            return 200, {"Content-Type": "application/json"}, b'{"name": "What the portal says of it"}', None

        checked = verify.verify_external_source(link, request_fn=_portal, resolver=lambda host: ["93.184.216.34"])
        row = {"lane": "external", "name": "What the model calls it", "sourceType": "portal", "url": link,
               "verification": checked, "access": verify.classify_access(checked, link)["access"]}
        roster = _LazyRoster()
        _mint_row_acquirable(row, roster)
        direct = "source.curio.direct-url@1"
        assert (row.get("sourceId"), row.get("resourceId"), row.get("acquirable")) == (direct, link, True), row

        answers = tmp_path / "answers"
        answers.mkdir()
        (answers / "file").write_bytes(body)
        (answers / "index.json").write_text(json.dumps({link: {"file": "file", "headers": sent}}), encoding="utf-8")
        monkeypatch.setenv(transport.ENV_FIXTURES, str(answers))
        [landed] = acquire._acquire_confirmed_picks([row], roster=roster)
        assert landed["status"] == "acquired", landed
        assert UserDatasetRepository(alice).discovery_resource_formats() == {
            (direct, link): {kind: landed["datasetId"]},
        }


class TestAPortalWhoseHostTheCheckRefuses:
    """A proposal to add a resource of a portal whose host the address check
    refuses is refused, as one the portal could not describe is: its words
    give the host and the policy's reason, never the address."""

    def test_a_proposal_for_its_resource_is_refused_with_the_host_and_the_reason(
        self, app, discovery_dir, monkeypatch,
    ):
        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.tests.test_discovery.conftest import a_manifest

        host, address = "portal.example", "10.213.17.43"

        def _resolve(name):
            if name == host:
                return [address]
            raise OSError(f"no stand-in answer for {name}")

        monkeypatch.delenv(transport.ENV_FIXTURES, raising=False)
        monkeypatch.setattr(egress_policy, "_default_resolver", _resolve)
        write_source(discovery_dir, "source.example.portal@1", a_manifest())

        status, text, card = acquire._mint_discovery_acquire(
            "1", "p", {}, {"params": {"sourceId": "source.example.portal@1", "resourceId": "street-trees:trees-csv"}}
        )

        assert (status, card) == ("refused", None), text
        assert "street-trees:trees-csv" in text, text
        assert f"'{host}'" in text and "non-public address" in text, text
        assert address not in text, text


class TestAServiceOfSeveralLayers:
    """The ArcGIS Hub Open Data source lists a service as one row and has a
    download of each of its layers alone. So no download of the service is
    offered, and an agent that proposes one reads how to list its layers; a
    layer it finds so is offered as any resource is."""

    HUB = "source.esri.hub-opendata@1"
    #: A recorded service of five layers, the City of Centennial's.
    SERVICE = "6e5c9e97df7c4077b0f85aabea610896"

    def test_its_proposal_is_refused_with_how_to_list_its_layers(self, shipped_root, fixture_corpus, propose):
        status, text, card, kept = propose(self.HUB, self.SERVICE, format="csv")
        assert (status, card, kept) == ("refused", None, None)
        assert f"{SHIPPED[self.HUB]['name']} has no download of '{self.SERVICE}'" in text, text
        assert "holds 5 layers" in text and f"search for {self.SERVICE} to list them" in text, text

    def test_a_layer_found_by_that_search_is_proposed(self, shipped_root, fixture_corpus, propose):
        rows, unavailable = tools._discovery_search_rows({"sourceId": self.HUB, "q": self.SERVICE})
        assert [row["resourceId"] for row in rows] == [f"{self.SERVICE}_{number}" for number in range(1, 6)]
        assert ({row["sourceId"] for row in rows}, unavailable) == ({self.HUB}, [])
        status, text, card, kept = propose(self.HUB, rows[2]["resourceId"], format="csv")
        assert status == "proposed", text
        assert card["summary"] == "Download dataset · Bike Lanes & Routes"
        assert (kept["resourceId"], kept["format"]) == (f"{self.SERVICE}_3", "csv")

    def test_its_row_on_a_card_offers_no_download_and_a_layers_row_does(self, app, shipped_root, fixture_corpus):
        for resource_id, offered in ((self.SERVICE, None), (f"{self.SERVICE}_3", True)):
            row = {"name": "Bike lanes", "sourceType": "discovery", "sourceId": self.HUB, "resourceId": resource_id}
            _mint_row_acquirable(row, _LazyRoster())
            assert (row.get("acquirable"), row.get("resourceId")) == (offered, resource_id if offered else None)

