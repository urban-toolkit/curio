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

What a loader names, by its Data widget, by an id its intent writes, or by a
title of the asker's listing its intent names, is the dataset it is built on.
A round that loads another is refused. One the asker's listing does not hold
grounds nothing: its Dataset Finder is asked before any round, as for a
loader with no source (#1642), and its pick, or a change of the widget, is
the way on. For an editor, a dataset of the owner's that the dataflow does
not list and an id that exists nowhere take the same path, in the same words.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json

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
NOTHING_FOUND = "I could not find a source for this loader."
#: The words a plan's build says once a node of it is built.
BUILT = "Built its node"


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


def _ran(h, dataset_id: str) -> bool:
    """Whether any run of the dataflow's code in the sandbox read *dataset_id*."""
    return any(dataset_id in json.dumps(payload, default=str) for payload in h.exec_payloads)


def _resolves(user, pid: str, ids) -> list[str]:
    """The ids of *ids* that the runs of *user* resolve in the dataflow *pid*:
    what ``/processPythonCode`` and a build's rounds hand the sandbox."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

    return sorted(DatasetCatalogService(user).resolve_execution_paths(list(ids), dataflow_id=pid) or {})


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
    as *finder* says. Returns what the build leaves for him to see and what
    it cost, with *named* written ``<id>`` and the dataflow's own ids by
    their roles, and what it read."""
    from utk_curio.backend.app.projects import access

    h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[FINDER_ANSWERS[finder](named, listed)],
                 dl_replies=[CHIP, _reads(listed)])
    _in_the_dataflow(h, listed)
    access.add_editor(alice, h.pid, "bob")
    _the_loader_names(h, str(bob.id), widget=named, goal=INTENT.format(id=named))
    h.token = BOB_TOKEN
    done = h.simulate("auto")[-1][1]
    record = dr.source_record(h.spec(), h.load) or {}
    chats = [card for card in (h.att, h.node_builder_attachment_id(), h.finder_attachment_id()) if card]
    roles = {h.pid: "<dataflow>", **{card: f"<chat {at}>" for at, card in enumerate(chats)},
             **{str(node.get("id")): f"<node {at}>" for at, node in enumerate(h.spec()["dataflow"]["nodes"])}}

    def unnamed(text) -> str:
        text = str(text or "").replace(named, "<id>")
        for value, role in roles.items():
            text = text.replace(value, role)
        return text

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
    }


class TestALoaderIsNeverBuiltOnAnotherDataset:
    """A loader that names a dataset is built on that one, or waits for the
    user: its Dataset Finder is asked when the asker's listing does not hold
    it, and a round that loads another dataset is refused. A loader that
    names none is built on its dataflow's dataset, as before."""

    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    @pytest.mark.parametrize("finder", ["finds nothing", "offers the named id", "offers the listed one"])
    def test_his_loader_naming_her_unlisted_dataset_is_built_on_no_other_as_one_naming_an_id_that_exists_nowhere(
        self, client, db, user_and_token, tmp_curio, monkeypatch, finder
    ):
        """The dev check's shape. The dataflow lists L for Bob, and her H
        resolves in no run of his. His build asks the loader's Dataset Finder
        before any round, builds nothing on L and calls nothing built, reads
        nothing of hers and files no request, and everything he sees of it is
        what a build naming an id that exists nowhere shows him: the pause and
        its words, the Finder's record, the model calls, the chats' words, the
        cards and the plan's ledger. Her store is never looked into, so
        nothing there can tell the two apart (#1659's invariant)."""
        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Employee salaries")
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
        assert not any("Employee salaries" in said for said in seen[hers]["said"]), seen[hers]["said"]
        for what in ("build", "record", "calls", "requests", "said", "cards", "ledger", "loader", "ran"):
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
        h = _Harness(client, user, token, monkeypatch, discover_replies=[_catalog_candidates((listed, "Bilby counts", 90))],
                     dl_replies=[CHIP if where == "widget" else _reads(TYPO), _reads(listed)])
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

    @pytest.mark.parametrize("named_by", ["widget", "title"])
    def test_a_round_that_loads_another_dataset_than_the_one_its_loader_names_is_refused(
        self, client, user_and_token, tmp_curio, monkeypatch, named_by
    ):
        """The loader names a dataset of the Data Catalog, which its dataflow
        does not list, by its Data widget or by its title in the goal, and the
        dataflow lists L. A round that loads L is refused, naming the dataset
        the loader names, and the next round builds the loader on that one.
        On main only an id the goal writes held a round to it (#411), so the
        round on L passed."""
        user, token = user_and_token
        wards = _a_dataset(user, "Ward offices")
        listed = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch, goal="load the city's ward offices" if named_by == "title" else None,
                     dl_replies=[_reads(listed), _reads(wards)])
        _in_the_dataflow(h, listed)
        if named_by == "widget":
            _the_loader_names(h, h.ukey, widget=wards)
        asked = _Asked(h)
        done = h.validate("load")[-1][1]
        assert h.node_content(h.load) == _reads(wards), (h.node_content(h.load), done)
        assert done.get("verdict") == "pass", done
        assert not _ran(h, listed)
        refused = done.get("attempts") or []
        assert [attempt.get("kind") for attempt in refused] == ["ungrounded-source"], refused
        assert f"loads the Data Catalog dataset {listed!r}, but the user asked for {wards!r}" in refused[0]["detail"], (
            refused[0])
        assert asked.of_the_loader() == {"the loader's Node Builder": 2, "its Dataset Finder": 0}, asked.counts()

    def test_a_dataset_listed_after_its_finder_found_nothing_ends_no_wait_of_a_loader_naming_another(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader's Data widget names an id no listing holds, and its
        Dataset Finder found nothing: it waits for another search. A dataset
        the dataflow lists since, which the loader does not name, ends no such
        wait: the plan's ledger and pause still say it waits, and a Resume asks
        no model and builds nothing on that dataset. On main any dataset
        listed since ended the wait, and the Resume built the loader on it."""
        user, token = user_and_token
        other = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch, discover_replies=[EMPTY], dl_replies=[CHIP, _reads(other)])
        _the_loader_names(h, h.ukey, widget=TYPO)
        h.simulate("auto")
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH, _plan_session(h)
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

    def test_a_loader_naming_no_dataset_is_built_on_its_dataflows_dataset_as_before(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """A guard, which passes on main: the loader names no dataset, and
        its dataflow lists one, which its first round builds it on, with no
        Finder (#1642's rule)."""
        user, token = user_and_token
        listed = _a_dataset(user, "Bilby counts")
        h = _Harness(client, user, token, monkeypatch, dl_replies=[_reads(listed)])
        _in_the_dataflow(h, listed)
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 1, "its Dataset Finder": 0}, asked.counts()
        assert done.get("status") == "completed", done
        assert h.node_content(h.load) == _reads(listed)
