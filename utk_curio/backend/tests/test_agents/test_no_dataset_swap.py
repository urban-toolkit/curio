"""Step 5.19 of the agent chat plan: a loader is never built on a dataset
other than the one it names.

The owner-and-editor dev check of 11-30 (ci-reports/owner-editor-dev-1130/
SUMMARY.md, check 1659.1 and side finding 1) found it. Bob, an editor Alice
invited, landed a plan whose loader's Data widget, and its intent, named H, a
dataset of hers the dataflow does not list, while the dataflow listed one
other dataset, L. His Build & validate refused two rounds that read H, in the
words any unknown id gets, then a third round loaded L: the chat said "Built
its node", the plan line said Ready, and the row, the goal and the widget
still named H. His Dataflow Builder had told him the loader's Dataset Finder
would offer candidates in his chat, and none came.

On main since 09-10 any id no listing holds, a typo among them, swaps the
same way in a dataflow that lists another dataset: a dataset of the dataflow
grounds the loader's first attempt, so its Finder is never asked, and only
ids of the asker's own listing count as requested (#411), so the check that
refuses a read of another dataset in their place holds nothing.

A dataset whose id a loader's Data widget holds, or its intent writes, is the
dataset it is built on, until the user picks a source on its card: its rounds
are tied to it (#1670's tie), and a round that loads another is refused. One
the asker's listing does not hold grounds nothing, and nothing else stands in
for it: its Dataset Finder is asked before any round, as for a loader with no
source (#1642), and the pick on its card, or a change of what the loader
names, is the way on. For an editor, a dataset of the owner's that the
dataflow does not list and an id that exists nowhere take the same path, in
the same words. A title names nothing a round is held to.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json
import re

import pytest

from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.app.collaboration import dataflow_docs
from utk_curio.backend.app.projects import storage as projects_storage
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _Asked,
    _Harness,
    _in_the_dataflow,
    _pick_on,
    _reads,
    _source_picks,
)
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import BOB_TOKEN, _account
from utk_curio.backend.tests.test_agents.test_fetch_delegation import _plan_session
from utk_curio.backend.tests.test_agents.test_finder_candidates_usable import _catalog_candidates, _requests_of
from utk_curio.backend.tests.test_agents.test_finder_found_nothing import EMPTY, SEARCH

#: An id no listing holds, shaped as the ids Curio gives an account's import.
NOWHERE = "imported.x000000000000"
#: A typo of an imported dataset's id, which no listing holds either.
TYPO = "imported.x0a1b2c3d4e5f"
#: The loader's intent as the dev check's plan wrote it, naming its dataset.
INTENT = "Loads the Data Catalog dataset {id} through curio_load_data and returns it as its output."
#: A loader's code that reads the dataset its Data widget ``data`` holds.
CHIP = "data = curio_load_data([!! data !!])\nreturn data"
#: What the Dataset Finder answers when it finds nothing to pick.
NOTHING_FOUND = json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": []}}})
#: The words a plan's build says once a node of it is built.
BUILT = "Built its node"
#: Her dataset's title, which nothing Bob sees or any model he asks is told.
HERS = "Employee salaries"
#: Ids that differ from one dataflow to the next, a run's among them, and
#: times: what two builds that ought to read alike may differ by.
_RUN_IDS = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\b[0-9a-f]{32}\b"
    r"|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
)
#: A field of an event, as JSON writes it, whose value is a clock's reading or
#: a time span, which two builds that ought to read alike may differ by.
_TIMED_FIELDS = re.compile(r'"(\w*(?:At|Since|Ms|Seconds|[Dd]uration|[Ee]lapsed)\w*)": (?:"[^"]*"|-?[0-9.eE+]+)')


def _the_loader_names(h, writer: str, *, widget: str | None = None, goal: str | None = None) -> None:
    """The loader as *writer*, the person id of the account whose tab
    changes it, leaves it: its Data widget ``data`` holding *widget*, and its
    goal *goal*, as the dev check's plan set them."""
    with projects_storage.spec_write_lock(h.ukey, h.pid):
        spec = dataflow_docs.live(h.ukey, h.pid)
        node = next(n for n in spec["dataflow"]["nodes"] if n.get("id") == h.load)
        if goal is not None:
            node["goal"] = goal
        if widget is not None:
            node["metadata"] = {**(node.get("metadata") or {}), "widgets": [
                {"type": "dataset", "name": "data", "label": "Data", "default": "", "value": widget}]}
        dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.person(writer, "edit"))


def _the_task_is(h, task: str) -> None:
    """The dataflow's task, as its owner wrote it."""
    with projects_storage.spec_write_lock(h.ukey, h.pid):
        spec = dataflow_docs.live(h.ukey, h.pid)
        spec["dataflow"]["task"] = task
        dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.person(h.ukey, "edit"))


def _ran(h, dataset_id: str) -> bool:
    """Whether any run of the dataflow's code in the sandbox read *dataset_id*."""
    return any(dataset_id in json.dumps(payload, default=str) for payload in h.exec_payloads)


def _resolves(user, pid: str, ids) -> list[str]:
    """The ids of *ids* that the runs of *user* resolve in the dataflow *pid*:
    what ``/processPythonCode`` and a build's rounds hand the sandbox."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

    return sorted(DatasetCatalogService(user).resolve_execution_paths(list(ids), dataflow_id=pid) or {})


def _every_model_message(monkeypatch) -> list[str]:
    """Every message each model call is sent from now on, the system prompt
    and the dataflow's block among them, each call's as one text: filled as
    the models are asked."""
    from utk_curio.backend.app.agents.infrastructure import providers

    scripted = providers.run_chat_turn
    sent: list[str] = []

    def _run(config, messages, **kwargs):
        sent.append(json.dumps(messages, default=str))
        return scripted(config, messages, **kwargs)

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)
    return sent


#: What the loader's Dataset Finder answers, by the case's name: a function of
#: the id the loader names and of the dataset the dataflow lists.
FINDER_ANSWERS = {
    "finds nothing": lambda named, listed: NOTHING_FOUND,
    "offers the named id": lambda named, listed: _catalog_candidates((named, "A dataset", 90)),
    "offers the listed one": lambda named, listed: _catalog_candidates((listed, "Bilby counts", 90)),
}


def _his_build_naming(client, alice, alice_token, bob, monkeypatch, *, named: str, listed: str, finder: str) -> dict:
    """Bob's Build & validate of a fresh dataflow of Alice's that lists
    *listed*, through her Add to project, and that he edits: its loader's
    Data widget holds *named*, and its goal names it, as the dev check's plan
    set them. Its Node Builder writes the loader on its widget, then on
    *listed*, as the dev check's rounds did, and its Dataset Finder answers
    as *finder* says. Returns what the build leaves for him to see, what it
    cost and what its models were sent, with *named* written ``<id>`` and the
    ids and times that differ from one dataflow to the next masked, and what
    it read."""
    from utk_curio.backend.app.projects import access

    h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[FINDER_ANSWERS[finder](named, listed)],
                 dl_replies=[CHIP, _reads(listed)])
    _in_the_dataflow(h, listed)
    access.add_editor(alice, h.pid, "bob")
    _the_loader_names(h, str(bob.id), widget=named, goal=INTENT.format(id=named))
    h.token = BOB_TOKEN
    finder_asked = len(h.discover_calls)
    sent = _every_model_message(monkeypatch)
    events = h.simulate("auto")
    done = events[-1][1]
    record = dr.source_record(h.spec(), h.load) or {}
    chats = [card for card in (h.att, h.node_builder_attachment_id(), h.finder_attachment_id()) if card]
    roles = {h.pid: "<dataflow>", **{card: f"<chat {at}>" for at, card in enumerate(chats)},
             **{str(node.get("id")): f"<node {at}>" for at, node in enumerate(h.spec()["dataflow"]["nodes"])}}

    def unnamed(text) -> str:
        text = str(text or "").replace(named, "<id>")
        for value, role in roles.items():
            text = text.replace(value, role)
        return _TIMED_FIELDS.sub(r'"\1": "<time>"', _RUN_IDS.sub("<run id>", text))

    def unnamed_json(payload) -> str:
        """*payload* as JSON with :func:`unnamed`'s masks, its keys sorted
        once masked: a key that is a node's id sorts by its role."""
        return json.dumps(json.loads(unnamed(json.dumps(payload, default=str))), sort_keys=True)

    turns = [turn for card in chats for turn in h.session_turns(card)]
    reason = done.get("reason") or {}
    return {
        "loader": h.node_content(h.load),
        "ran": (_ran(h, listed), _ran(h, named)),
        "his runs resolve": (_resolves(bob, h.pid, [listed]), _resolves(bob, h.pid, [named])),
        "build": (done.get("status"), [n.get("ref") for n in reason.get("nodes") or []], unnamed(reason.get("message"))),
        "record": (record.get("status"), len(record.get("picks") or []), unnamed(record.get("next")),
                   unnamed(record.get("detail"))),
        "calls": (len(h.model_calls), len(h.discover_calls), len(h.dl_calls)),
        "requests": (_requests_of(client, h, alice_token), _requests_of(client, h, BOB_TOKEN)),
        "said": [unnamed(turn.get("text")) for turn in turns],
        "cards": [(part.get("type"), unnamed(json.dumps(part.get("lanes"), sort_keys=True)))
                  for turn in turns for part in turn.get("content") or []
                  if isinstance(part, dict) and part.get("type") in ("datasetCandidates", "sourcePick")],
        "ledger": _plan_session(h).get("nodeStates"),
        "events": [(name, unnamed_json(payload)) for name, payload in events],
        "finder was sent": [unnamed(frame) for frame in h.discover_calls[finder_asked:]],
        "models were sent": sent,
    }


@pytest.mark.parametrize("case", ["first", "second"])
def test_what_the_tests_before_searched_spends_no_portals_requests_of_a_test(case):
    """Two builds that ought to read alike are told alike of a portal only
    while it answers both. Each case spends all the requests a portal takes in
    a minute, and the second finds them unspent."""
    from utk_curio.backend.app.discovery.domain.errors import RateLimited
    from utk_curio.backend.app.discovery.infrastructure import ratelimit

    def refused() -> bool:
        try:
            ratelimit.limiter.check("1", "source.a-portal@1", 2)
        except RateLimited:
            return True
        return False

    assert [refused() for _request in range(3)] == [False, False, True]


class TestALoaderIsNeverBuiltOnAnotherDataset:
    """A loader whose Data widget holds a dataset's id, or whose goal writes
    one, is built on that dataset until the user picks a source on its card:
    its Dataset Finder is asked first when the asker's listing does not hold
    it, nothing else stands in for it, and a round that loads another dataset
    is refused. A loader that names none is built on its dataflow's dataset,
    as before, and a title names nothing a round is held to."""

    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    @pytest.mark.parametrize("finder", ["finds nothing", "offers the named id", "offers the listed one"])
    def test_his_loader_naming_her_unlisted_dataset_is_built_on_no_other_as_one_naming_an_id_that_exists_nowhere(
        self, client, db, user_and_token, tmp_curio, monkeypatch, finder
    ):
        """The dev check's shape. The dataflow lists L for Bob, and her H
        resolves in no run of his. His build asks the loader's Dataset Finder
        before any round, builds nothing on L and calls nothing built, runs
        nothing on H, files no request and tells no model H's title, and
        everything he sees of it is what a build naming an id that exists
        nowhere shows him: the build's events, the pause and its words, the
        Finder's record, the model calls and what the Finder was sent, the
        chats' words, the cards and the plan's ledger. What his build reads of her store is what any
        build of his reads, the datasets she listed, so nothing there tells
        the two apart (#1659's invariant)."""
        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, HERS)
        listed = _a_dataset(alice, "Bilby counts")
        seen = {named: _his_build_naming(client, alice, alice_token, bob, monkeypatch, named=named, listed=listed,
                                         finder=finder)
                for named in (hers, NOWHERE)}
        for named, built in seen.items():
            # The dev check's world: his runs read L, and nothing of hers.
            assert built["his runs resolve"] == ([listed], []), (named, built["his runs resolve"])
            # No swap: the loader holds no code on L, and no run read L or H.
            assert listed not in built["loader"], (named, built["loader"])
            assert built["ran"] == (False, False), (named, built["ran"])
            # Its Dataset Finder was asked before any round, and no round ran.
            assert built["calls"][1:] == (1, 0), (named, built["calls"])
            # The build paused on the loader, which nothing calls built.
            assert built["build"][:2] == ("paused", ["load"]), (named, built["build"])
            assert built["ledger"]["load"] in ("awaiting-source", SEARCH), (named, built["ledger"])
            assert not any(BUILT in said for said in built["said"]), (named, built["said"])
        assert seen[hers]["requests"] == ([], []), seen[hers]["requests"]
        assert not any(HERS in said for said in seen[hers]["said"]), seen[hers]["said"]
        assert not any(HERS in message for message in seen[hers]["models were sent"])
        assert not any(HERS in payload for _name, payload in seen[hers]["events"]), seen[hers]["events"]
        for what in ("build", "record", "calls", "requests", "said", "cards", "ledger", "loader", "ran",
                     "events", "finder was sent"):
            assert seen[hers][what] == seen[NOWHERE][what], (what, seen[hers][what], seen[NOWHERE][what])

    @pytest.mark.parametrize("where", ["widget", "goal"])
    def test_a_loader_naming_an_id_no_listing_holds_asks_its_finder_and_is_built_on_the_pick(
        self, client, user_and_token, tmp_curio, monkeypatch, where
    ):
        """One person, and a typo: the loader's Data widget, or an id its
        goal writes, names a dataset no listing holds, and the dataflow lists
        L. Build & validate asks the loader's Dataset Finder before any round,
        and its card comes to the Dataflow Builder's chat, as the Builder told
        the user. Nothing is built on L until the user picks it there with Use
        this source: then the next Build & validate builds the loader on it."""
        user, token = user_and_token
        listed = _a_dataset(user, "Bilby counts")
        # The builder's first round after the pick reads the id the loader
        # named, which the pick's tie refuses. A round that reads the Data
        # widget no longer reads that id: the pick sets the widget to the
        # picked dataset (step 5.24, ``test_a_pick_names_its_source.py``).
        h = _Harness(client, user, token, monkeypatch, discover_replies=[_catalog_candidates((listed, "Bilby counts", 90))],
                     dl_replies=[_reads(TYPO), _reads(listed)])
        _in_the_dataflow(h, listed)
        if where == "widget":
            _the_loader_names(h, h.ukey, widget=TYPO)
        else:
            _the_loader_names(h, h.ukey, goal=INTENT.format(id=TYPO))
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 0, "its Dataset Finder": 1}, asked.counts()
        assert (done.get("status"), (done.get("reason") or {}).get("kind")) == ("paused", "awaiting-source"), done
        assert h.node_content(h.load) == "" and not _ran(h, listed)
        # The card is in the chat that asked, offering what the Finder found.
        (card,) = _source_picks(h, h.att)
        assert [row.get("datasetId") for row in (card.get("lanes") or {}).get("catalog") or []] == [listed], card
        # The way on is the user's pick: only then is the loader built, on it.
        picked = _pick_on(h, card["finderAttachmentId"], card.get("discoveryId"), [{"lane": "catalog", "key": listed}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        done = h.simulate("auto")[-1][1]
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == _reads(listed)

    @pytest.mark.parametrize("source", ["values typed in the chat", "the task names another dataset"])
    def test_nothing_else_stands_in_for_an_id_no_listing_holds(
        self, client, user_and_token, tmp_curio, monkeypatch, source
    ):
        """The loader's Data widget holds an id no listing holds, and its
        Dataset Finder finds nothing. Another source is at hand, which a
        round's check would accept: values the user typed in the chat that
        asked, or a dataset of the Data Catalog whose id the dataflow's task
        writes. No round runs on it: the build pauses on the loader, which
        waits for another search, its pick, or a change of its widget. On main
        the first gave the loader three rounds that built it on the typed
        values, and the second grounded it at once on the task's dataset."""
        user, token = user_and_token
        other = _a_dataset(user, "Bilby counts")
        typed = source == "values typed in the chat"
        inline = 'import pandas as pd\nreturn pd.DataFrame({"rent": [2450, 1500]}, index=["Loop", "Pilsen"])'
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY],
                     message="plan it. Rents: Loop 2450, Pilsen 1500" if typed else "plan it",
                     dl_replies=[inline if typed else _reads(other)])
        _the_loader_names(h, h.ukey, widget=TYPO)
        if not typed:
            _the_task_is(h, f"compare the community areas with the bilby counts of {other}")
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 0, "its Dataset Finder": 1}, asked.counts()
        assert done.get("status") == "paused", done
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH, _plan_session(h)
        assert h.node_content(h.load) == "" and h.exec_payloads == []

    def test_a_round_that_loads_another_dataset_than_the_one_its_loader_names_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader's Data widget holds a dataset of the Data Catalog, which
        its dataflow does not list, and the dataflow lists L. A round that
        loads L is refused, naming the dataset the loader names, and the next
        round builds the loader on that one. On main only an id the goal
        writes held a round to it (#411), so the round on L passed."""
        user, token = user_and_token
        wards = _a_dataset(user, "Ward offices")
        listed = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch, dl_replies=[_reads(listed), _reads(wards)])
        _in_the_dataflow(h, listed)
        _the_loader_names(h, h.ukey, widget=wards)
        asked = _Asked(h)
        done = h.validate("load")[-1][1]
        assert h.node_content(h.load) == _reads(wards), (h.node_content(h.load), done)
        assert done.get("verdict") == "pass", done
        assert not _ran(h, listed)
        refused = [attempt for attempt in done.get("attempts") or [] if attempt.get("verdict") == "fail"]
        assert [attempt.get("kind") for attempt in refused] == ["ungrounded-source"], refused
        detail = refused[0].get("detail") or ""
        assert "a dataset of the Data Catalog that this loader does not name" in detail, detail
        assert listed in detail and wards in detail, detail
        assert asked.of_the_loader() == {"the loader's Node Builder": 2, "its Dataset Finder": 0}, asked.counts()

    @pytest.mark.parametrize("when", ["named before its search", "named after its search"])
    def test_a_dataset_listed_after_its_finder_found_nothing_ends_no_wait_of_a_loader_naming_another(
        self, client, user_and_token, tmp_curio, monkeypatch, when
    ):
        """The loader's Data widget names an id no listing holds, and its
        Dataset Finder found nothing: it waits for another search. A dataset
        the dataflow lists since, which the loader does not name, ends no such
        wait, whether the loader named the id when its Finder found nothing or
        only after: the plan's ledger and pause still say it waits, and a
        Resume asks no model and builds nothing on that dataset. On main any
        dataset listed since ended the wait, and the Resume built the loader
        on it. The second case is the review's: a wait that kept what the
        loader named then let the dataset end it."""
        user, token = user_and_token
        other = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[CHIP, _reads(other)])
        if when == "named before its search":
            _the_loader_names(h, h.ukey, widget=TYPO)
        h.simulate("auto")
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH, _plan_session(h)
        if when == "named after its search":
            _the_loader_names(h, h.ukey, widget=TYPO)
        _in_the_dataflow(h, other)
        session = _plan_session(h)
        assert session["nodeStates"]["load"] == SEARCH, session
        assert "was added" not in str((session.get("pauseReason") or {}).get("message") or ""), session
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.counts() == {"the loader's Node Builder": 0, "its Dataset Finder": 0, "in all": 0}, asked.counts()
        assert done.get("status") == "paused", done
        assert other not in h.node_content(h.load) and not _ran(h, other)

    def test_a_loader_naming_a_dataset_its_dataflow_lists_is_built_on_it_at_once(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """A guard, which passes on main: the dataflow lists two datasets,
        and the loader's Data widget names one of them. Its first round
        builds it on that one, with no other round and no Finder."""
        user, token = user_and_token
        named = _a_dataset(user, "Bilby counts")
        other = _a_dataset(user, "Ward offices")
        h = _Harness(client, user, token, monkeypatch, dl_replies=[CHIP])
        _in_the_dataflow(h, named)
        _in_the_dataflow(h, other)
        _the_loader_names(h, h.ukey, widget=named)
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 1, "its Dataset Finder": 0}, asked.counts()
        assert done.get("status") == "completed", done
        assert _ran(h, named) and not _ran(h, other)

    @pytest.mark.parametrize("goal", [
        None, "load the buildings exported from osm.org", "load the bus stops of the GTFS feed at gtfs.org",
    ], ids=["no-id", "a-host-like-a-group", "another-host-like-a-group"])
    def test_a_loader_naming_no_dataset_is_built_on_its_dataflows_dataset_as_before(
        self, client, user_and_token, tmp_curio, monkeypatch, goal
    ):
        """A guard, which passes on main: the loader names no dataset, and
        its dataflow lists one, which its first round builds it on, with no
        Finder (#1642's rule). A host its goal names that starts as a layer
        group's id does, such as osm.org, names no dataset."""
        user, token = user_and_token
        listed = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch, goal=goal, dl_replies=[_reads(listed)])
        _in_the_dataflow(h, listed)
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 1, "its Dataset Finder": 0}, asked.counts()
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == _reads(listed)

    def test_a_title_its_goal_names_holds_no_round_to_that_dataset(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """A guard, which passes on main: the loader's goal names by its
        title a dataset of the Data Catalog its dataflow does not list, as an
        ordinary goal names a shipped dataset in passing ("Chicago community
        area boundaries" and "Chicago Community Areas"), and the dataflow
        lists the user's own boundaries. Its first round builds it on the
        dataflow's dataset, as before: a title ties no round to its dataset."""
        user, token = user_and_token
        _a_dataset(user, "Chicago Community Areas")
        listed = _a_dataset(user, "Boundaries of the community areas")
        h = _Harness(client, user, token, monkeypatch, goal="load the Chicago community area boundaries",
                     dl_replies=[_reads(listed)])
        _in_the_dataflow(h, listed)
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 1, "its Dataset Finder": 0}, asked.counts()
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == _reads(listed)


#: The loader's code when it writes the values the user typed in the chat,
#: in the user's own words, which a round's source check accepts.
TYPED = 'import pandas as pd\nreturn pd.DataFrame({"Rents": [2450, 1500]}, index=["Loop", "Pilsen"])'


class TestNothingStandsInAfterItsFinder:
    """Step 5.17 of the agent chat plan: the two gaps #1673 left in "a loader
    is built on no dataset but the one it names", each a way another source
    still stood in for what a loader names."""

    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    def test_a_finder_that_could_not_run_gives_a_loader_naming_an_id_no_listing_holds_no_round(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader's Data widget holds an id no listing holds, the user
        typed values in the chat that asked, and the first run of its Dataset
        Finder fails, as when its model's endpoint is down. No round runs, so
        the typed values build nothing, and the Finder is asked again, as
        after rounds refused for their source; finding nothing then, the build
        pauses on the loader, which holds no code. On main a Finder that could
        not run gave the rounds their whole budget, and the first built the
        loader on the typed values, which its check accepts."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _the_finders_first_run_fails

        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY],
                     message="plan it. Rents: Loop 2450, Pilsen 1500", dl_replies=[TYPED])
        _the_loader_names(h, h.ukey, widget=TYPO)
        failed = _the_finders_first_run_fails(monkeypatch)
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 0, "its Dataset Finder": 1}, (
            asked.counts(), len(failed))
        assert len(failed) == 1, failed
        assert h.node_content(h.load) == "" and h.exec_payloads == []
        assert done.get("status") == "paused", done

    def test_a_solve_asks_a_finder_that_could_not_run_again_only_once_something_changed(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The case above in a Solve of the whole plan, every run of the
        loader's Dataset Finder failing. Its first pass asks the Finder twice,
        before the rounds, which do not run, and once more after them; then
        the Solve waits, the loader failed, and asks the Finder nothing more
        while nothing the loader names changes. A pass that runs no round ends
        at once, so a Solve that asked for the loader at every pass would ask
        the Finder twice more each time, back to back. On main every pass ran
        the loader's rounds."""
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.tests.test_agents._solve_session import _bound_session_by_passes

        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY],
                     message="plan it. Rents: Loop 2450, Pilsen 1500", dl_replies=[TYPED])
        _the_loader_names(h, h.ukey, widget=TYPO)
        ask = providers.run_chat_turn
        failed: list = []

        def _every_finder_run_fails(config, messages, **kwargs):
            if "discoveryReplyContract" in ((messages[-1].get("content") or "") if messages else ""):
                failed.append(True)
                raise RuntimeError("the model endpoint is down")
            return ask(config, messages, **kwargs)

        monkeypatch.setattr(providers, "run_chat_turn", _every_finder_run_fails)
        _bound_session_by_passes(monkeypatch, 4)
        asked = _Asked(h)
        body = h.solve()
        assert asked.of_the_loader()["the loader's Node Builder"] == 0, asked.counts()
        assert len(failed) == 2, (len(failed), body.get("passes"), body.get("endedBy"))
        assert body["results"][h.load]["status"] == "failed", body["results"][h.load]
        assert h.node_content(h.load) == "" and h.exec_payloads == []

    def test_a_solve_asks_for_that_loader_again_once_its_widget_names_a_dataset_the_dataflow_lists(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The case above, and while the Solve waits the person fixes the
        loader's Data widget, as its failure says to, to a dataset the
        dataflow lists. The next pass builds the loader on it, and the node
        that reads it. A loader that holds no code changes no length a
        Solve's signature reads when its widget or its goal changes, so a
        Solve that waited for that change would wait to its end."""
        from utk_curio.backend.app.agents.application.solve import session as solve_session
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.tests.test_agents._solve_session import _bound_session_by_passes
        from utk_curio.backend.tests.test_agents.test_solve_waits_upstream import _asked_by_node

        user, token = user_and_token
        listed = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[CHIP])
        _in_the_dataflow(h, listed)
        _the_loader_names(h, h.ukey, widget=TYPO)
        ask = providers.run_chat_turn

        def _every_finder_run_fails(config, messages, **kwargs):
            if "discoveryReplyContract" in ((messages[-1].get("content") or "") if messages else ""):
                raise RuntimeError("the model endpoint is down")
            return ask(config, messages, **kwargs)

        monkeypatch.setattr(providers, "run_chat_turn", _every_finder_run_fails)
        # The node that reads the loader is answered by its own task: built in
        # the pass that builds the loader, its task carries the loader's id in
        # the rows of what it reads, which the harness takes for the loader's.
        _asked_by_node(h, monkeypatch, {h.stats: "df = input_0[0]\nreturn df.describe()"})
        _bound_session_by_passes(monkeypatch, 4)
        wait = solve_session._wait_for_stop
        fixed: list = []

        def _while_it_waits(stop, seconds):
            if not fixed:
                fixed.append(len(h.dl_calls))
                _the_loader_names(h, h.ukey, widget=listed)
            return wait(stop, seconds)

        monkeypatch.setattr(solve_session, "_wait_for_stop", _while_it_waits)
        body = h.solve()
        # The premise: no round of the loader ran before the person's fix.
        assert fixed == [0], fixed
        assert body["results"][h.load]["status"] == "solved", (body["results"][h.load], body.get("endedBy"))
        assert _ran(h, listed) and not _ran(h, TYPO)
        assert body["results"][h.stats]["status"] == "solved", body["results"][h.stats]
        assert body["endedBy"] == "complete", (body.get("endedBy"), body.get("passes"))

    def test_after_a_url_is_picked_for_it_no_dataset_of_its_dataflow_stands_in(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader's Data widget holds an id no listing holds, and the
        dataflow lists L. Its Dataset Finder offers a URL, which the user
        picks. A round that loads L in the URL's place is refused, and the
        next one builds the loader on the URL. On main the pick released the
        loader from what it names, and the tie of a pick then held every
        dataset of the dataflow, so the round on L passed."""
        from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import CANDIDATES, FETCHABLE, URL

        user, token = user_and_token
        listed = _a_dataset(user, "Bilby counts")
        fetch = f'import pandas as pd\nreturn pd.read_json("{URL}")'
        h = _Harness(client, user, token, monkeypatch, discover_replies=[CANDIDATES], dl_replies=[_reads(listed), fetch])
        monkeypatch.setattr("utk_curio.backend.app.agents.application.verify.verify_external_source",
                            lambda url, **k: dict(FETCHABLE))
        monkeypatch.setattr("utk_curio.backend.app.agents.application.solve.node_solve.solve_node_stream",
                            lambda *a, **k: None)
        _in_the_dataflow(h, listed)
        _the_loader_names(h, h.ukey, widget=TYPO)
        h.simulate("auto")
        assert h.recorded_urls()[0] == dr.STATE_CANDIDATES_PENDING, h.recorded_urls()
        picked = h.select(URL)
        assert picked["status"] == dr.STATE_RESOLVED, picked
        done = h.simulate("auto")[-1][1]
        assert URL in h.node_content(h.load), (h.node_content(h.load), done)
        assert not _ran(h, listed)
