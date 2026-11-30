"""Step 5.10 of the agent chat plan: what the leaner chat's dev check found of a pick and a build.

The dev check of #1654 on dev 0.17.445 (11-28,
ci-reports/lean-chat-dev-1128/SUMMARY.md) and the reviews of #1660:

1. A pick whose download failed answered resolved, and the plan's build went
   on with it: its loader then failed all 40 rounds. The pick's record named
   the failed row as the node's source, so the plan's wait was released
   before the failed download was weighed.
2. That row went on claiming Curio downloads it: the card kept its Download
   after the download failed, and the record handed it to the builder as a
   row Curio downloads.
3. Stop did not end a build's rounds: the build looked at Stop only between
   its actions, and a loader's 40 rounds are one action.
4. The Dataflow Builder's chat said "Each attempt's code is below." with
   nothing below it: the attempts are in the node's Node Builder's chat.
6. A pick that lands while the loader's Dataset Finder runs was not the
   loader's source: when the Finder found nothing, the rounds ran without the
   pick's ``confirmedSource``; when it found candidates, their card was
   written over the pick.
7. On a resolved pick of a row that is no Data Catalog dataset, the rounds
   could load any dataset of the Data Catalog listing, which holds datasets
   nobody picked for the loader.

Item 5, the Dataset Finder's instruction, is in ``test_prompt_promises.py``.
Names main lacks are reached through the routes, so the module imports on
main and each test fails at its own check.
"""

from __future__ import annotations

import threading

import pytest

from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.agents.application.proposals import acquire
from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.agents.application.turns import roster as packages_roster
from utk_curio.backend.app.agents.infrastructure import providers
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents import test_routes_turns as routes_turns
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    CANDIDATES,
    URL,
    WAIT_S,
    _a_card,
    _a_dataset,
    _during_the_discovery_of,
    _Harness,
    _offered_while_nothing_waits,
    _picks,
    _reads,
    _source_picks,
    _start_on_a_thread,
)
from utk_curio.backend.tests.test_agents.test_fetch_delegation import (
    CHICAGO,
    DISCOVERY_CANDIDATES,
    PORTAL_OBSERVATION,
    ROSTER,
    _FakeDiscovery,
    _plan_session,
    _select,
    _the_discovery_catalog_is,
)

#: What hub.arcgis.com answered the dev check's download of the ZIP boundaries.
FAILED = "hub.arcgis.com answered 404"
#: The loader's code that reads the row picked for it, the link the card offers.
READS_THE_PICK = f'import pandas as pd\nreturn pd.read_json("{URL}")'
#: A loader's code in each round that reads a file no source gives, a new one
#: each round, so the source check refuses every round and none repeats.
UNGROUNDED = [f'import pandas as pd\nreturn pd.read_csv("areas_{attempt}.csv")' for attempt in range(40)]


def _a_loader_whose_download_fails(client, user, token, monkeypatch, *, fake=None):
    """A plan whose loader Build & validate left waiting for its pick, on a
    card of the rows Curio downloads through the Chicago portal, whose link is
    a web page, as the dev check's rows were (access ``manual-download``, a
    web page, yet Curio downloads them); and the Discovery Catalog whose
    download of the first row ends ``failed`` with what hub.arcgis.com
    answered, as on dev. Returns the harness."""
    fake = fake or _FakeDiscovery(started={"jobId": "job-1", "status": "queued"},
                                  job={"status": "failed", "error": FAILED})
    roster = packages_roster._LazyRoster
    monkeypatch.setattr(packages_roster, "_LazyRoster", lambda: roster(dict(ROSTER)))
    _the_discovery_catalog_is(monkeypatch, fake)
    monkeypatch.setattr(acquire, "_DISCOVERY_APPLY_WAIT_S", 2)
    h = _Harness(client, user, token, monkeypatch, discover_replies=[DISCOVERY_CANDIDATES])
    monkeypatch.setattr(
        "utk_curio.backend.app.agents.application.verify.verify_external_source",
        lambda url, **k: dict(PORTAL_OBSERVATION),
    )
    h.simulate("auto")
    assert h.dl_calls == [], "the loader's builder was asked before its Finder"
    return h


def _row_key(row: dict) -> str:
    """How a pick names an external row: its link, else its coordinate."""
    return row.get("url") or f"{row.get('sourceId')}/{row.get('resourceId')}"


def _finder_cards(h, finder: str) -> list[dict]:
    """The candidates cards the chat of the Dataset Finder *finder* holds, as
    a tab reads them."""
    return [
        part for turn in h.session_turns(finder) for part in (turn.get("content") or [])
        if part.get("type") == "datasetCandidates"
    ]


@pytest.fixture(autouse=True)
def _six_actions(monkeypatch):
    monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)


# ── 1. A pick whose download failed is no source ─────────────────────────────


class TestAPickWhoseDownloadFailedIsNoSource:
    """A pick of a row Curio downloads, whose download fails, picks nothing
    the loader can be built from. On dev the pick answered resolved and said
    "The Dataflow Builder builds Chicago ZIP boundaries from it.", the build
    went on by itself, and the loader failed all 40 rounds
    (ci-reports/lean-chat-dev-1128/out/c11_a_pick2.out)."""

    def test_the_plan_keeps_waiting_for_a_pick_and_says_the_download_failed(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        h = _a_loader_whose_download_fails(client, user, token, monkeypatch)
        picked = h.select(URL)
        assert picked["status"] == dr.STATE_CANDIDATES_PENDING, picked
        assert (picked.get("delegated") or {}).get("status") == "acquire-failed", picked
        assert FAILED in picked["delegated"]["reason"], picked
        # The plan still waits for the loader's pick, on its card, and nothing
        # built it.
        session = _plan_session(h)
        assert session["nodeStates"]["load"] == "awaiting-source", session["nodeStates"]
        assert [n.get("ref") for n in (session.get("pauseReason") or {}).get("nodes") or []] == ["load"], session
        assert h.cards()[h.finder_attachment_id()]["waitsForYou"] == [h.load]
        record = dr.source_record(h.spec(), h.load)
        assert record["next"] == (
            f"The download of Chicago community areas failed: {FAILED}. Pick another row."
        ), record["next"]
        # The next build spends no model call on the loader, and pauses on it again.
        done = h.simulate("auto")[-1][1]
        assert h.dl_calls == [], len(h.dl_calls)
        assert done.get("status") == "paused", done
        assert (done.get("reason") or {}).get("kind") == "awaiting-source", done

    def test_a_download_that_failed_beside_one_that_landed_is_said_and_not_handed_to_the_builder(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Two rows picked at once: the first one's download lands, the
        second one's fails. The loader is built from the dataset that landed,
        and what comes of the pick says the other download failed first. The
        failed row is recorded with why, as no row Curio downloads, and is no
        source: the builder is handed the dataset that landed alone, so it
        writes no code to fetch what the download could not have (the
        review of #1670)."""
        user, token = user_and_token
        # A file the loader's goal does not name, so its Finder is asked first.
        dataset_id = routes_turns.TestDatasetFinderTools()._seed_dataset(user, filename="wards.csv")

        class _OneLandsOneFails(_FakeDiscovery):
            def start_acquire(self, source_id, resource_id, fmt=None, title=None):
                self.calls.append((source_id, resource_id, fmt))
                if resource_id == "cauq-8yn6":
                    return {"alreadyPresent": True, "dataset": {"id": dataset_id}}
                return {"jobId": "job-2", "status": "queued"}

            def get_job(self, job_id):
                return {"status": "failed", "error": FAILED}

        h = _a_loader_whose_download_fails(client, user, token, monkeypatch, fake=_OneLandsOneFails())
        body = _select(h, h.finder_attachment_id(), [
            {"lane": "external", "key": URL},
            {"lane": "external", "key": f"{CHICAGO}/sp34-6z76"},
        ]).get_json()
        assert body["status"] == dr.STATE_RESOLVED, body
        record = dr.source_record(h.spec(), h.load)
        assert record["next"] == (
            f"The download of Chicago wards failed: {FAILED}. The Dataflow Builder builds Load boundaries from it."
        ), record["next"]
        failed = next(pick for pick in record["picks"] if pick.get("lane") == "external")
        assert failed.get("acquireError") == FAILED and "acquirable" not in failed, failed
        handed = dr.confirmed_source(h.spec(), h.load)["picks"]
        assert [(pick.get("lane"), pick.get("datasetId")) for pick in handed] == [("catalog", dataset_id)], handed


# ── 2. A row whose download failed claims no download ────────────────────────


class TestARowWhoseDownloadFailedClaimsNoDownload:
    """The dev check's row said what its link is, a portal's web page that a
    person downloads by hand (``manual-download``), and that Curio downloads
    it (``acquirable``): its portal described it by its coordinate, as the
    Chicago portal described the row whose download landed 82 rows the same
    day, with the same three fields. Once its download failed, it went on
    claiming the Download: its card kept the button in every tab. Now the
    card, in the Finder's chat and in the chat that asked, serves that row
    with why its download failed, and no Download; the row nobody downloaded
    keeps its own."""

    def test_both_chats_cards_serve_the_failed_row_with_its_failure_and_no_download(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        h = _a_loader_whose_download_fails(client, user, token, monkeypatch)
        h.select(URL)
        cards = [*_finder_cards(h, h.finder_attachment_id()), *_source_picks(h, h.att)]
        assert len(cards) == 2, cards
        for card in cards:
            rows = {_row_key(row): row for row in card["lanes"]["external"]}
            failed = rows[URL]
            assert failed.get("acquireError") == FAILED and not failed.get("acquirable"), failed
            # The row nobody downloaded keeps its Download.
            assert rows[f"{CHICAGO}/sp34-6z76"].get("acquirable") is True, rows


# ── 3. Stop ends the rounds of the node a build builds ──────────────────────


def _during_the_loaders_call(h, monkeypatch, n: int, request) -> dict:
    """Run *request* while the loader's Node Builder is asked for the code of
    its *n*-th round, on a thread of its own, as another tab's request runs,
    and let the round go on once it ended. Returns its answer, filled once it
    ran."""
    ask = providers.run_chat_turn
    answer: dict = {}
    asked: list = []

    def _asked(config, messages, **kwargs):
        frame = (messages[-1].get("content") or "") if messages else ""
        if ("[delegated task" in frame and "discoveryReplyContract" not in frame
                and f'"nodeId": "{h.load}"' in frame):
            asked.append(frame)
            if len(asked) == n:
                ended = threading.Event()
                _start_on_a_thread(request, answer, ended)
                assert ended.wait(WAIT_S), "the request on the other thread never ended"
        return ask(config, messages, **kwargs)

    monkeypatch.setattr(providers, "run_chat_turn", _asked)
    return answer


def _stops_the_build(h):
    """The plan line's Stop, as another tab presses it."""

    def _stop():
        r = h.client.post(
            f"/api/agents/projects/{h.pid}/attachments/{h.att}/simulate/cancel", headers=_auth(h.token),
        )
        return {"status": r.status_code, "body": r.get_json()}

    return _stop


class TestStopEndsTheRoundsOfTheNodeABuildBuilds:
    """A build's Stop ends the rounds of the node it is building before
    their next round, at the latest, and the build ends stopped. On dev,
    Stop was pressed at a loader's sixth round and read "Stopping…" for 65 s,
    until its rounds ran out: the build looked at Stop only between its
    actions, and a node's rounds are one."""

    def test_a_stop_during_a_loaders_second_round_ends_the_build_before_its_third(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "8")
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, dl_replies=UNGROUNDED)
        h.simulate("auto")
        h.select(URL)
        stopped = _during_the_loaders_call(h, monkeypatch, 2, _stops_the_build(h))
        done = h.simulate("auto")[-1][1]
        assert stopped.get("status") == 200, stopped
        assert done.get("status") == "cancelled", done
        assert len(h.dl_calls) == 2, len(h.dl_calls)
        # A stopped build says nothing failed: no row failed, no pause on a
        # failure, and no chat says so.
        session = _plan_session(h)
        assert session["nodeStates"]["load"] not in ("failed", "validated"), session["nodeStates"]
        assert (session.get("pauseReason") or {}).get("kind") != "validation-failed", session.get("pauseReason")
        said = [turn.get("text") or "" for chat in (h.att, h.node_builder_attachment_id())
                for turn in h.session_turns(chat)]
        assert not [text for text in said if "FAIL after" in text], said

    def test_a_stop_during_a_loaders_last_round_ends_the_build_stopped(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Stop pressed during the last round the loader has: no round is
        left to end before, and the build ends stopped all the same, with no
        failure recorded or said. Found by the review of #1670: the rounds
        ran out, and the build paused on the loader's failure."""
        monkeypatch.setenv("CURIO_SOLVE_MAX_ATTEMPTS", "3")
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, dl_replies=UNGROUNDED)
        h.simulate("auto")
        h.select(URL)
        stopped = _during_the_loaders_call(h, monkeypatch, 3, _stops_the_build(h))
        done = h.simulate("auto")[-1][1]
        assert stopped.get("status") == 200, stopped
        assert len(h.dl_calls) == 3, len(h.dl_calls)
        assert done.get("status") == "cancelled", done
        session = _plan_session(h)
        assert session["nodeStates"]["load"] not in ("failed", "validated"), session["nodeStates"]
        said = [turn.get("text") or "" for chat in (h.att, h.node_builder_attachment_id())
                for turn in h.session_turns(chat)]
        assert not [text for text in said if "FAIL after" in text], said


# ── 4. The chat that asked says where the attempts are ──────────────────────


class TestTheChatThatAskedSaysWhereTheAttemptsAre:
    """When a build's or a row's Solve of a node fails, the node's Node
    Builder's chat says so with every attempt below its line, and the chat
    that asked, the Dataflow Builder's, says so too, pointing at the node's
    Node Builder: it holds no attempt. On dev the Dataflow Builder's chat
    read "Each attempt's code is below." with nothing below it."""

    def test_a_check_that_failed_points_at_the_nodes_node_builder(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, dl_replies=UNGROUNDED)
        h.simulate("auto")
        h.select(URL)
        done = h.simulate("auto")[-1][1]
        assert (done.get("reason") or {}).get("kind") == "validation-failed", done
        asked = [turn for turn in h.session_turns(h.att) if "FAIL after" in (turn.get("text") or "")]
        assert len(asked) == 1, [turn.get("text") for turn in h.session_turns(h.att)]
        assert "below" not in asked[0]["text"], asked[0]["text"]
        assert asked[0]["text"].endswith("Each attempt's code is in the node's Node Builder."), asked[0]["text"]
        # Its Node Builder's chat holds every attempt, below its line.
        home = [turn for turn in h.session_turns(h.node_builder_attachment_id())
                if "FAIL after" in (turn.get("text") or "")]
        assert len(home) == 1 and home[0]["text"].endswith("Each attempt's code is below."), home
        assert any(part.get("type") == "solveAttempts" for part in home[0].get("content") or []), home

    def test_a_loader_whose_builder_declined_points_at_the_nodes_node_builder(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch,
                     dl_replies=["The boundaries need an API key I was not given."])
        h.simulate("auto")
        h.select(URL)
        h.simulate("auto")
        asked = [turn for turn in h.session_turns(h.att) if "still fails" in (turn.get("text") or "")]
        assert len(asked) == 1, [turn.get("text") for turn in h.session_turns(h.att)]
        assert "below" not in asked[0]["text"], asked[0]["text"]
        assert "is in the node's Node Builder" in asked[0]["text"], asked[0]["text"]
        home = [turn for turn in h.session_turns(h.node_builder_attachment_id())
                if "still fails" in (turn.get("text") or "")]
        assert len(home) == 1 and "listed below" in home[0]["text"], home
        assert any(part.get("type") == "solveAttempts" for part in home[0].get("content") or []), home


# ── 6. A pick that lands while the Finder runs is the loader's source ───────


class TestAPickThatLandsWhileTheFinderRunsIsTheSource:
    """A build reaches a loader whose Dataset Finder offered a card in its
    own chat while the loader waited for nothing, and asks the Finder for
    candidates; while it runs, the user picks a row on that card. Both what
    the Finder then answers and the rounds after it go by the pick: the
    rounds are handed it, and a card the Finder found is not written over
    it. Found by the review of #1660 (pre_existing): the Finder that found
    nothing left the loader as one whose Finder found nothing, so its rounds
    ran without the pick (``confirmedSource``), up to 40 of them."""

    def test_a_finder_that_found_nothing_leaves_the_pick_the_rounds_source(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=["No source covers that."],
                     dl_replies=[READS_THE_PICK])
        _offered_while_nothing_waits(h, _a_card("its-own"))
        picked = _during_the_discovery_of(h, monkeypatch, h.load, _picks(h, URL))
        done = h.validate("load")[-1][1]
        assert picked.get("status") == 200, picked
        assert h.dl_calls, ("no round ran", done.get("verdict"), done.get("evidence"))
        assert all("confirmedSource" in frame and URL in frame for frame in h.dl_calls), (
            "a round ran without the pick", done.get("verdict"))
        assert done.get("verdict") == "pass", done
        assert dr.source_record(h.spec(), h.load)["status"] == dr.STATE_RESOLVED

    def test_a_card_the_finder_found_is_not_written_over_the_pick(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[CANDIDATES],
                     dl_replies=[READS_THE_PICK])
        _offered_while_nothing_waits(h, _a_card("its-own"))
        picked = _during_the_discovery_of(h, monkeypatch, h.load, _picks(h, URL))
        done = h.validate("load")[-1][1]
        assert picked.get("status") == 200, picked
        record = dr.source_record(h.spec(), h.load)
        assert record["status"] == dr.STATE_RESOLVED, record
        assert [pick.get("url") for pick in record.get("picks") or []] == [URL], record
        assert h.dl_calls and all("confirmedSource" in frame for frame in h.dl_calls), done
        assert done.get("verdict") == "pass", done
        # The Finder's chat holds no card over the pick: only the one picked on.
        assert [card.get("discoveryId") for card in _finder_cards(h, h.finder_attachment_id())] == ["its-own"]


# ── 7. A resolved pick's rounds load only what is tied to the loader ────────


class TestAResolvedPicksRoundsLoadOnlyWhatIsTiedToTheLoader:
    """The pick of a row that is no Data Catalog dataset resolves the
    loader, and its rounds read the pick. The Data Catalog listing holds
    every dataset Curio ships and every dataset of the account, which says
    nothing of this loader: no round loads one that nothing ties to it, and
    none is handed to its builder. #1655's tie held this only after the
    loader's Dataset Finder found nothing; on a resolved pick it was never
    computed, so a round could build the loader from a dataset nobody picked,
    and pass."""

    def test_a_dataset_nobody_picked_is_neither_handed_nor_loaded(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        user, token = user_and_token
        unpicked = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, dl_replies=[_reads(unpicked)])
        h.simulate("auto")
        h.select(URL)
        done = h.validate("load")[-1][1]
        assert h.dl_calls, done
        assert unpicked not in h.dl_calls[0], "the builder was handed a dataset nobody picked"
        assert done.get("verdict") != "pass", done
        assert unpicked not in h.node_content(h.load)

    def test_the_correction_says_the_dataset_is_not_the_pick(self, client, user_and_token, tmp_curio, monkeypatch):
        """The refusal the next round corrects names what it is: a dataset
        that is not the source picked for the loader, which the round is to
        load. Found by the review of #1670: it said the loader's Dataset
        Finder found nothing to pick, and asked for a one-line answer of
        which source the loader needs, though the user had picked one."""
        user, token = user_and_token
        unpicked = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, dl_replies=[_reads(unpicked)])
        h.simulate("auto")
        h.select(URL)
        h.validate("load")
        assert len(h.dl_calls) >= 2, len(h.dl_calls)
        correction = h.dl_calls[1]
        assert "is not the source the user picked for this loader" in correction, correction
        assert "found nothing to pick" not in correction, correction

    def test_the_rounds_still_load_the_pick(self, client, user_and_token, tmp_curio, monkeypatch):
        user, token = user_and_token
        _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, dl_replies=[READS_THE_PICK])
        h.simulate("auto")
        h.select(URL)
        done = h.validate("load")[-1][1]
        assert done.get("verdict") == "pass", done
        assert URL in h.node_content(h.load)
