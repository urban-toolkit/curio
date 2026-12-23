"""Step 5.20 of the agent chat plan: what #1670's work found of a pick, a download and a Solve, on main.

1. A download that fails after the confirmation's wait was never settled: its
   loader read "Downloading its source" for ever, and its card kept the pick.
   It is settled as one that fails within the wait is (#1670): the node waits
   for another pick, and the card in every tab says why the download failed.
2. A resolved record whose every pick is a download that failed, as main
   wrote such a record before #1670 (dev's dataflow A, 11-28), read Recorded,
   offered no other pick, and its loader's rounds were tied to no dataset. It
   is read as #1670 writes such a record now: waiting for another pick.
3. A row its source describes but has no download of (an ArcGIS Hub item that
   is no layer of a map or feature service) was offered for download. Hub's
   export itself is tested in ``test_discovery/test_arcgis_export.py``.
4. The plan line's Solve, a Solve of the whole plan, asked its Stop only
   between nodes: a loader's rounds ran on to their end. Its Stop now ends
   them at their next round, as a build's does (#1670).

Names main lacks are imported in the test that needs them, or reached through
the routes, so the module imports on main and each test fails at its own check.
"""

from __future__ import annotations

import pytest

from utk_curio.backend.app.agents.application import attachments
from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.agents.application.proposals import acquire
from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.agents.application.turns import roster as packages_roster
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.discovery.application import jobs as discovery_jobs
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import URL, _Harness, _source_picks
from utk_curio.backend.tests.test_agents.test_fetch_delegation import (
    CHICAGO,
    DISCOVERY_CANDIDATES,
    PORTAL_OBSERVATION,
    ROSTER,
    _FakeDiscovery,
    _plan_session,
    _the_discovery_catalog_is,
)
from utk_curio.backend.tests.test_agents.test_finder_pick_bugs import (
    FAILED,
    UNGROUNDED,
    _a_loader_whose_download_fails,
    _during_the_loaders_call,
    _finder_cards,
    _row_key,
)

#: What every tab says once the download of the row picked failed, as #1670
#: says it of a download that failed within the confirmation's wait.
FAILED_NEXT = f"The download of Chicago community areas failed: {FAILED}. Pick another row."
#: The fields main records a pick whose download outlasted the confirmation's
#: wait with (``dataset_resolution.acquiring_pick``), beside its job's id.
AS_MAIN_RECORDS_A_DOWNLOAD = ("lane", "name", "sourceType", "installed", "discoverySource", "provider")


@pytest.fixture(autouse=True)
def _six_actions(monkeypatch):
    monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)


# ── 1. A download that fails after the confirmation's wait ──────────────────


class _ADownloadThatOutlastsTheWait(_FakeDiscovery):
    """The Discovery Catalog whose download of the picked row outlasts the
    confirmation's wait: its job is a job of the store a process keeps its
    download jobs in (``discovery/application/jobs.py``), which runs until
    the test ends it, as the job's worker ends it. *ends_first*: the job ends
    before the pick's record is written, once the confirmation read it."""

    def __init__(self, *, ends_first: bool = False):
        super().__init__()
        self.store = discovery_jobs.JobStore()
        self.job = None
        self.ends_first = ends_first

    def start_acquire(self, source_id, resource_id, fmt=None, title=None):
        self.calls.append((source_id, resource_id, fmt))
        self.job = self.store.create("the-picker", source_id, resource_id)
        return self.job.to_row()

    def get_job(self, job_id):
        from utk_curio.backend.app.discovery.service import JobNotFound

        job = self.store.get("the-picker", job_id)
        if job is None:
            raise JobNotFound(f"no download job {job_id!r}")
        row = job.to_row()
        if self.ends_first:
            self.ends_first = False
            self.ends()
        return row

    def when_job_ends(self, job_id, callback):
        return self.store.when_finished("the-picker", job_id, callback)

    def ends(self, status: str = "failed", error: str = FAILED) -> None:
        """The job's worker ends it, as a portal's 404 ends it."""
        self.store.finish(self.job, status, error=error, stage_message="Failed")


def _a_loader_whose_download_runs(client, user, token, monkeypatch, fake):
    """A plan whose loader Build & validate left waiting for its pick, on the
    card of rows Curio downloads, and the Discovery Catalog *fake*, whose
    download of the row picked outlasts the confirmation's wait. Returns the
    harness."""
    roster = packages_roster._LazyRoster
    monkeypatch.setattr(packages_roster, "_LazyRoster", lambda: roster(dict(ROSTER)))
    _the_discovery_catalog_is(monkeypatch, fake)
    monkeypatch.setattr(acquire, "_DISCOVERY_APPLY_WAIT_S", 0)
    h = _Harness(client, user, token, monkeypatch, discover_replies=[DISCOVERY_CANDIDATES])
    monkeypatch.setattr(
        "utk_curio.backend.app.agents.application.verify.verify_external_source",
        lambda url, **k: dict(PORTAL_OBSERVATION),
    )
    h.simulate("auto")
    assert h.dl_calls == [], "the loader's builder was asked before its Finder"
    return h


def _waits_for_another_pick(h, next_words: str) -> None:
    """What every tab reads of the loader once the download of its only pick
    failed, as #1670 settles one that failed within the confirmation's wait:
    its Finder's record waits for another pick and says why, the plan's row
    needs a source, the Finder waits for the user, and both chats' cards
    serve the row with why its download failed and no Download."""
    record = dr.source_record(h.spec(), h.load)
    assert record["status"] == dr.STATE_CANDIDATES_PENDING, record
    assert record["next"] == next_words, record["next"]
    assert _plan_session(h)["nodeStates"]["load"] == "awaiting-source", _plan_session(h)["nodeStates"]
    finder = h.finder_attachment_id()
    assert h.cards()[finder]["waitsForYou"] == [h.load]
    cards = [*_finder_cards(h, finder), *_source_picks(h, h.att)]
    assert len(cards) == 2, cards
    for card in cards:
        failed = {_row_key(row): row for row in card["lanes"]["external"]}[URL]
        assert failed.get("acquireError") and not failed.get("acquirable"), failed


def _the_next_build_asks_no_builder(h) -> None:
    """The next Build & validate spends no model call on the loader, and
    pauses on it, waiting for its source."""
    done = h.simulate("auto")[-1][1]
    assert h.dl_calls == [], len(h.dl_calls)
    assert done.get("status") == "paused", done
    assert (done.get("reason") or {}).get("kind") == "awaiting-source", done


class TestADownloadThatFailsAfterTheWaitIsSettled:
    """The pick of a row Curio downloads, whose download outlasts the
    confirmation's wait, waits for that download ("Downloading its source").
    On main nothing settled a download that then failed: only one that
    landed was settled, at the next Solve, so the loader waited for it for
    ever, whatever the user pressed."""

    def test_a_download_that_fails_after_the_wait_leaves_the_loader_waiting_for_a_pick(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        fake = _ADownloadThatOutlastsTheWait()
        h = _a_loader_whose_download_runs(client, user, token, monkeypatch, fake)
        picked = h.select(URL)
        assert picked["status"] == dr.STATE_AWAITING_INSTALL, picked
        assert _plan_session(h)["nodeStates"]["load"] == "awaiting-download"
        fake.ends()
        _waits_for_another_pick(h, FAILED_NEXT)
        _the_next_build_asks_no_builder(h)

    def test_a_download_that_ended_before_its_pick_was_recorded_is_settled_too(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The job ended between the confirmation's wait and the write of the
        pick's record: the record holds a download that already ended."""
        user, token = user_and_token
        fake = _ADownloadThatOutlastsTheWait(ends_first=True)
        h = _a_loader_whose_download_runs(client, user, token, monkeypatch, fake)
        h.select(URL)
        _waits_for_another_pick(h, FAILED_NEXT)
        _the_next_build_asks_no_builder(h)

    def test_a_download_an_earlier_start_ran_is_settled_by_the_next_build(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """A process keeps its download jobs in memory, so a restart loses a
        download in flight (``discovery/application/jobs.py``). Its pick, as
        main records one, names its job alone, and nothing of it landed: the
        next Build & validate settles it as a download that failed."""
        user, token = user_and_token
        fake = _ADownloadThatOutlastsTheWait()
        h = _a_loader_whose_download_runs(client, user, token, monkeypatch, fake)
        h.select(URL)
        # The restart: the job is gone with its process, and the pick is as
        # main records one, which names its job alone.
        fake.store.reset()
        with projects_storage.spec_write_lock(h.ukey, h.pid):
            spec = dataflow_docs.live(h.ukey, h.pid)
            state = dr.finder_attachment(spec, h.load)[dr.RECORD_KEY]
            state["picks"] = [
                {**{key: pick[key] for key in AS_MAIN_RECORDS_A_DOWNLOAD if key in pick},
                 "acquiring": {"jobId": pick["acquiring"]["jobId"]}} if pick.get("acquiring") else pick
                for pick in state["picks"]
            ]
            dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.by_curio(h.ukey, "dataset"))
        done = h.simulate("auto")[-1][1]
        _waits_for_another_pick(
            h, "The download of Chicago community areas failed: Curio restarted before it finished. Pick another row.",
        )
        assert h.dl_calls == [], len(h.dl_calls)
        assert done.get("status") == "paused", done

    def test_a_download_still_running_is_waited_for(self, client, user_and_token, tmp_curio, monkeypatch):
        """Guard: a build while the download runs waits for it, as before."""
        user, token = user_and_token
        fake = _ADownloadThatOutlastsTheWait()
        h = _a_loader_whose_download_runs(client, user, token, monkeypatch, fake)
        h.select(URL)
        done = h.simulate("auto")[-1][1]
        assert h.dl_calls == [], len(h.dl_calls)
        assert done.get("status") == "paused", done
        assert _plan_session(h)["nodeStates"]["load"] == "awaiting-download", _plan_session(h)["nodeStates"]
        assert dr.source_record(h.spec(), h.load)["status"] == dr.STATE_AWAITING_INSTALL


#: One resource of the Chicago portal offered on one card as three rows: by
#: its GeoJSON link, by its CSV link, and by its coordinate alone.
AS_GEOJSON = {"lane": "external", "name": "Chicago community areas (GeoJSON)", "sourceType": "discovery",
              "url": "https://data.example.org/areas.geojson", "sourceId": CHICAGO, "resourceId": "cauq-8yn6",
              "acquirable": True}
AS_CSV = {**AS_GEOJSON, "name": "Chicago community areas (CSV)", "url": "https://data.example.org/areas.csv"}
BY_ITS_COORDINATE = {"lane": "external", "name": "Chicago community areas", "sourceType": "discovery",
                     "sourceId": CHICAGO, "resourceId": "cauq-8yn6", "acquirable": True}


def _failed(row: dict, error: str = FAILED) -> dict:
    """*row* as a pick whose download failed holds it."""
    return {**{key: value for key, value in row.items() if key != "acquirable"}, "acquireError": error}


def _marked(rows: list[dict], failed_pick: dict) -> list[str]:
    """The rows, by name, that the card offering *rows* serves as failed
    (``acquireError``, no ``acquirable``) once *failed_pick*, a pick made on
    it, failed."""
    spec = {"dataflow": {"agentAttachments": [{
        "attachmentId": "f1", "coord": "agent.curio.dataset-finder@1",
        "target": {"kind": "node", "targetId": "n1"},
        dr.RECORD_KEY: {"status": dr.STATE_CANDIDATES_PENDING, "discoveryId": "card-1", "pickedFrom": "card-1",
                        "picks": [failed_pick]},
    }]}}
    card = {"type": "datasetCandidates", "discoveryId": "card-1",
            "lanes": {"external": [dict(row) for row in rows], "catalog": []}}
    served = dr.card_as_held(card, set(), failed=dr.downloads_failed(spec))
    return [row["name"] for row in served["lanes"]["external"]
            if row.get("acquireError") and not row.get("acquirable")]


class TestTheRowWhoseDownloadFailedIsTheOnlyOneMarked:
    """A card can offer one resource as several rows. A pick whose download
    failed marks its own row alone, and the others keep their Download.
    Found by the reviews of #1674: the card also found a failed pick's row by
    its coordinate, so it marked every row of the resource."""

    def test_a_failed_pick_of_a_linked_row_marks_that_row(self):
        assert _marked([AS_GEOJSON, AS_CSV, BY_ITS_COORDINATE], _failed(AS_GEOJSON)) == [AS_GEOJSON["name"]]

    def test_a_failed_pick_of_a_row_with_no_link_marks_that_row(self):
        assert _marked([AS_GEOJSON, AS_CSV, BY_ITS_COORDINATE], _failed(BY_ITS_COORDINATE)) == [
            BY_ITS_COORDINATE["name"],
        ]

    def test_a_pick_recorded_before_picks_kept_their_row_marks_the_one_row_of_its_resource(self):
        """Main recorded a pick whose download ran with its resource alone,
        and a restart ended that download (``settle_failed_downloads``): the
        card's one row of that resource is its row. With two, which one was
        picked is not known, and neither is marked."""
        legacy = {"lane": "external", "name": "Chicago community areas", "sourceType": "discovery",
                  "sourceId": CHICAGO, "resourceId": "cauq-8yn6", "acquireError": "Curio restarted before it finished"}
        assert _marked([AS_GEOJSON], legacy) == [AS_GEOJSON["name"]]
        assert _marked([AS_GEOJSON, AS_CSV], legacy) == []


# ── 2. A resolved record whose only pick failed, as main wrote it ────────────

#: The two shapes of a pick whose only download failed: as #1670 writes it,
#: and as main wrote it before, which dev's dataflow A holds.
AS_1670_WRITES_IT = "as #1670 writes it"
AS_MAIN_WROTE_IT = "as main wrote it before #1670"


def _as_main_wrote_it(h) -> None:
    """The loader's Finder record as main wrote it before #1670, for a pick
    whose only download failed: resolved, the failed row still claiming its
    download beside why it failed, and what came next promising a build.
    The build then went on with the loader, which failed its rounds: the
    plan's ledger holds it failed, and the build paused on that failure, as
    dev's dataflow A holds them."""
    with projects_storage.spec_write_lock(h.ukey, h.pid):
        spec = dataflow_docs.live(h.ukey, h.pid)
        state = dr.finder_attachment(spec, h.load)[dr.RECORD_KEY]
        state["status"] = dr.STATE_RESOLVED
        for pick in state["picks"]:
            pick["acquirable"] = True
        state["next"] = "The Dataflow Builder builds Load boundaries from it."
        session = attachments.get_attachment(spec, h.att)["builderSession"]
        session["nodeStates"]["load"] = "failed"
        session["pauseReason"] = {"kind": "validation-failed", "ref": "load",
                                  "message": "validation failed and nothing was written"}
        dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.by_curio(h.ukey, "dataset"))


class TestARecordWhoseOnlyPickFailedWaitsForAnotherPick:
    """dev's dataflow A holds such a record from main's old bug: its card read
    Recorded and offered no other pick, the Finder waited for no one, and its
    loader's rounds ran on no tie: a build's Resume of its failed loader ran
    them again. It reads as #1670 writes such a record now, with no
    migration: both shapes answer alike, and the Resume asks no builder."""

    @pytest.mark.parametrize("shape", [AS_1670_WRITES_IT, AS_MAIN_WROTE_IT])
    def test_the_card_offers_its_rows_again_and_the_loader_waits_for_a_pick(
        self, client, user_and_token, tmp_curio, monkeypatch, shape
    ):
        user, token = user_and_token
        h = _a_loader_whose_download_fails(client, user, token, monkeypatch)
        h.select(URL)
        if shape == AS_MAIN_WROTE_IT:
            _as_main_wrote_it(h)
        finder = h.finder_attachment_id()
        listed = h.cards()[finder]
        assert listed["waitsForYou"] == [h.load], listed["waitsForYou"]
        # The record every tab reads, as the listing serves it.
        assert listed["sourceRecord"]["status"] == dr.STATE_CANDIDATES_PENDING, listed["sourceRecord"]
        assert listed["sourceRecord"]["next"] == FAILED_NEXT, listed["sourceRecord"]["next"]
        for card in [*_finder_cards(h, finder), *_source_picks(h, h.att)]:
            failed = {_row_key(row): row for row in card["lanes"]["external"]}[URL]
            assert failed.get("acquireError") == FAILED and not failed.get("acquirable"), failed
        _the_next_build_asks_no_builder(h)

    def test_a_record_with_a_pick_beside_the_failed_one_stays_resolved(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Guard: a failed download beside a source the node is built from
        leaves a record of main's shape resolved, as #1670's rule leaves a
        pick of both resolved."""
        user, token = user_and_token
        h = _a_loader_whose_download_fails(client, user, token, monkeypatch)
        h.select(URL)
        _as_main_wrote_it(h)
        with projects_storage.spec_write_lock(h.ukey, h.pid):
            spec = dataflow_docs.live(h.ukey, h.pid)
            state = dr.finder_attachment(spec, h.load)[dr.RECORD_KEY]
            state["picks"].append({"lane": "catalog", "name": "Ward offices", "sourceType": "catalog",
                                   "datasetId": "imported.wards", "installed": True, "imported": True})
            dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.by_curio(h.ukey, "dataset"))
        listed = h.cards()[h.finder_attachment_id()]
        assert listed["waitsForYou"] == [], listed["waitsForYou"]
        assert listed["sourceRecord"]["status"] == dr.STATE_RESOLVED, listed["sourceRecord"]


# ── 3. A row its source has no download of ──────────────────────────────────

HUB = "source.esri.hub-opendata@1"
#: The item the ArcGIS Hub Open Data source's recorded search answers first:
#: a Document Link, which no export of ArcGIS Hub serves.
DOCUMENT = "a971ab89a5ca4da2ae44b5f55b06edfd"


class _DescribesItWithNoDownload(_FakeDiscovery):
    """The Discovery Catalog as its describe answers for an item its source
    has no download of (``unavailableReason``), as ArcGIS Hub's Document
    Link is described."""

    def describe_resource(self, source_id, resource_id):
        return {
            "resourceId": resource_id, "name": "Bike Lanes", "acquirable": False,
            "unavailableReason": "ArcGIS Hub exports a layer of a map or feature service, and Bike Lanes is a "
                                 "Document Link",
        }


def test_a_row_whose_source_has_no_download_of_it_is_not_offered_for_download(monkeypatch):
    """On main the row was acquirable because its source described it, and
    its card offered a Download that could only fail."""
    _the_discovery_catalog_is(monkeypatch, _DescribesItWithNoDownload())
    roster = packages_roster._LazyRoster({HUB: {
        "dirName": HUB, "provider": "arcgis", "capabilities": {"download": True, "formats": ["geojson", "csv"]},
    }})
    row = {"lane": "external", "name": "Bike Lanes", "url": f"https://hub.arcgis.com/datasets/{DOCUMENT}",
           "sourceId": HUB, "resourceId": DOCUMENT}
    acquire._mint_row_acquirable(row, roster)
    assert not row.get("acquirable"), row


# ── 4. The plan line's Solve ends a loader's rounds at its Stop ─────────────


def _stops_the_solve(h):
    """The plan line's Stop of a Solve of the whole plan, as another tab
    presses it."""

    def _stop():
        r = h.client.post(f"/api/agents/projects/{h.pid}/attachments/{h.att}/solve/cancel", headers=_auth(h.token))
        return {"status": r.status_code, "body": r.get_json()}

    return _stop


class TestTheSolvesStopEndsTheRoundsOfTheNodeInFlight:
    """A Solve of the whole plan, from its line's Solve, asked its Stop only
    between nodes, so a loader's rounds ran on to their last after Stop was
    pressed. Now its Stop is asked before each of a node's rounds, as a
    build's is (#1670): the rounds end at the next, and nothing of the node
    is written or said failed."""

    def test_a_stop_during_a_loaders_second_round_ends_the_solve_before_its_third(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "8")
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, dl_replies=UNGROUNDED)
        h.simulate("auto")
        h.select(URL)
        stopped = _during_the_loaders_call(h, monkeypatch, 2, _stops_the_solve(h))
        done = h.solve()
        assert stopped.get("status") == 200, stopped
        assert len(h.dl_calls) == 2, len(h.dl_calls)
        runs = done["builderSession"]["nodeRuns"]
        assert runs[h.load] not in ("failed", "solved"), runs
        said = [turn.get("text") or "" for chat in (h.att, h.node_builder_attachment_id())
                for turn in h.session_turns(chat)]
        assert not [text for text in said if "FAIL after" in text], said
