"""Step 5.24 of the agent chat plan, items 2 and 5: what a loader's Dataset
Finder is told, and what no agent is shown of the server.

The batched dev check of 11-30 (ci-reports/batch-dev-1130/SUMMARY.md, side
findings 2 and 5) built an editor's plan whose loader's Data widget and goal
named an id his listing does not hold (#1673's rule): the owner's unlisted
dataset H in one dataflow, an id that exists nowhere in the other, each
dataflow listing one dataset of hers, L.

- His build asked the loader's Dataset Finder with the loader's goal and
  context alone. Nothing told it that the id the loader names is not in the
  listing it was handed, whose rows it sees cut at 40, so it guessed: its card
  called L "the imported dataset this loader node is wired to load". Now its
  task says that the listing holds no dataset by that id, in the same words
  for both, since whether the id exists anywhere is never said (#1673).
- The Finder's second search showed him L's absolute path on the server, the
  owner's account number in it (``/app/.curio/users/2/...``). The rows of the
  Data Catalog listing that agents read, the Finder's catalog input and the
  catalog.search tool's result, carried each dataset's path, and so did the
  datasets a loader's builder is handed. Now they carry each dataset's id, its
  title and the line that reads it by its id, and nothing that names an
  account.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.agents.application.solve import budgets
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _Harness,
    _in_the_dataflow,
)
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import BOB_TOKEN, _account
from utk_curio.backend.tests.test_agents.test_no_dataset_swap import (
    CHIP,
    HERS,
    INTENT,
    NOTHING_FOUND,
    NOWHERE,
    _his_build_naming,
    _the_loader_names,
)

#: The words of the Finder's task that say the listing holds no dataset by the
#: id the loader names, and what the Finder may not say of a row then.
NOT_HELD = "holds no dataset by that id"
NOT_SAID = "Never say that a row is what the node names"


def _inputs(frame: str) -> dict:
    """The inputs a delegated run's frame hands it: the JSON after its first
    line, read up to its end, whatever follows it."""
    return json.JSONDecoder().raw_decode(frame, frame.index("{"))[0]


def _names_the_server(text: str, people, root) -> list[str]:
    """What of the server *text* names: an absolute path into the state folder
    (``.curio``) or into the workspace *root*, a store's folder of one of
    *people*, or one of their email addresses."""
    needles = ["/.curio/", str(root)]
    for person in people:
        needles += [f"users/{person.id}/", str(person.email)]
    return [needle for needle in needles if needle in text]


def _his_dataflow(client, db, user_and_token, monkeypatch, **harness):
    """Alice's dataflow, which lists her dataset "Bilby counts" and Bob edits:
    ``(harness, alice, bob, the listed dataset's id)``."""
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    listed = _a_dataset(alice, "Bilby counts")
    h = _Harness(client, alice, alice_token, monkeypatch, **harness)
    _in_the_dataflow(h, listed)
    access.add_editor(alice, h.pid, "bob")
    return h, alice, bob, listed


def _a_finder_that_repeats_its_rows(monkeypatch, listed: str) -> None:
    """The loader's Dataset Finder as a model that says back what its rows
    say, as the dev check's Finder said back the path: it offers *listed*, and
    its prose and the row's rationale quote every field of the row its catalog
    input holds for *listed*. Every other call is answered as before."""
    from utk_curio.backend.app.agents.infrastructure import providers

    scripted = providers.run_chat_turn

    def _run(config, messages, **kwargs):
        answer = scripted(config, messages, **kwargs)
        frame = (messages[-1].get("content") or "") if messages else ""
        if "[delegated task" not in frame or "discoveryReplyContract" not in frame:
            return answer
        rows = (_inputs(frame).get("catalog") or {}).get("rows") or []
        row = json.dumps(next((r for r in rows if r.get("id") == listed), {}), sort_keys=True)
        block = {"datasetCandidates": {"lanes": {"external": [], "catalog": [{
            "name": "Bilby counts", "sourceType": "catalog", "datasetId": listed,
            "fit": {"score": 90, "rationale": f"its row says {row}"},
        }]}}}
        return f"The listing's row says {row}.\n\n```curio.v1\n{json.dumps(block)}\n```"

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)


class TestTheFinderIsToldTheListingHoldsNoDatasetByTheId:
    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    @pytest.mark.parametrize("finder", ["finds nothing", "offers the listed one"])
    def test_his_finder_is_told_so_in_the_same_words_for_her_unlisted_dataset_and_an_id_that_exists_nowhere(
        self, client, db, user_and_token, tmp_curio, monkeypatch, finder
    ):
        """The dev check's two dataflows. His build asks the loader's Dataset
        Finder before any round, and its task names the id the loader names
        and says the listing it searches for him holds no dataset by it,
        which no row stands in for. The task is word for word the same for
        her unlisted dataset and for an id that exists nowhere, the id
        written ``<id>``, so nothing in it tells the two apart."""
        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, HERS)
        listed = _a_dataset(alice, "Bilby counts")
        seen = {named: _his_build_naming(client, alice, alice_token, bob, monkeypatch, named=named, listed=listed,
                                         finder=finder)
                for named in (hers, NOWHERE)}
        for named, built in seen.items():
            frames = built["finder was sent"]
            assert len(frames) == 1, (named, len(frames))
            told = _inputs(frames[0]).get("namedNotListed")
            assert isinstance(told, dict), (named, sorted(_inputs(frames[0])))
            assert told.get("ids") == ["<id>"], (named, told)
            note = str(told.get("note") or "")
            assert "<id>" in note and NOT_HELD in note and NOT_SAID in note, (named, note)
            assert "exist" not in note.lower(), (named, note)
            assert HERS not in frames[0], named
        assert seen[hers]["finder was sent"] == seen[NOWHERE]["finder was sent"]

    def test_a_finder_asked_for_a_loader_that_names_no_id_is_told_nothing_of_the_kind(
        self, client, user_and_token, tmp_curio, monkeypatch
    ):
        """Guard, green on main: a loader that names no dataset, in a
        dataflow that lists none, has its Finder asked before any round with
        no word of an id it names."""
        user, token = user_and_token
        h = _Harness(client, user, token, monkeypatch, discover_replies=[NOTHING_FOUND], dl_replies=[CHIP])
        h.simulate("auto")
        assert len(h.discover_calls) == 1, len(h.discover_calls)
        assert "namedNotListed" not in _inputs(h.discover_calls[0])


class TestNoAgentIsShownAPathOfTheServer:
    @pytest.fixture(autouse=True)
    def _six_actions(self, monkeypatch):
        monkeypatch.setattr(budgets, "SIMULATE_MAX_ACTIONS", 6)

    def test_his_finders_task_its_reply_and_its_card_hold_no_path_of_the_server(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The dev check's shape, with a Finder that says back what its rows
        say. Its catalog input's row of the dataflow's dataset holds its id,
        its title and the line that reads it by its id, and no path; so its
        task, its reply in his chats and its card hold nothing that names the
        server or an account, hers or his."""
        h, alice, bob, listed = _his_dataflow(client, db, user_and_token, monkeypatch,
                                              discover_replies=[NOTHING_FOUND], dl_replies=[CHIP])
        _the_loader_names(h, str(bob.id), widget=NOWHERE, goal=INTENT.format(id=NOWHERE))
        h.token = BOB_TOKEN
        _a_finder_that_repeats_its_rows(monkeypatch, listed)
        h.simulate("auto")
        assert len(h.discover_calls) == 1, len(h.discover_calls)
        rows = _inputs(h.discover_calls[0])["catalog"]["rows"]
        row = next(r for r in rows if r.get("id") == listed)
        assert row.get("name") == "Bilby counts", row
        assert f'curio_load_data("{listed}")' in str(row.get("loader") or ""), row
        assert "path" not in row, row
        assert _names_the_server(h.discover_calls[0], (alice, bob), tmp_curio) == []
        shown = [
            json.dumps(turn, sort_keys=True)
            for chat in (h.att, h.finder_attachment_id()) if chat
            for turn in h.session_turns(chat)
        ]
        assert any(f'"datasetId": "{listed}"' in turn for turn in shown), "no card offered the listed dataset"
        for turn in shown:
            assert _names_the_server(turn, (alice, bob), tmp_curio) == [], turn

    def test_the_catalog_search_his_chat_reads_shows_the_dataflows_dataset_by_its_id_and_title(
        self, app, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The tool a chat of the Finder searches the Data Catalog with, read
        as Bob: the row of the dataflow's dataset holds its id, its title and
        the line that reads it by its id, and no path of the server."""
        from flask import g

        from utk_curio.backend.app.agents.application import tools

        h, alice, bob, listed = _his_dataflow(client, db, user_and_token, monkeypatch)
        with app.test_request_context():
            g.user = bob
            status, text = tools.execute_read_tool(
                "catalog.search", user_key=h.ukey, project_id=h.pid, target={"kind": "canvas"},
                params={"q": "Bilby"},
            )
        assert status == "ok", text
        rows = json.loads(text)["datasets"]
        row = next(r for r in rows if r.get("id") == listed)
        assert row.get("name") == "Bilby counts", row
        assert f'curio_load_data("{listed}")' in str(row.get("loader") or ""), row
        assert "path" not in row, row
        assert _names_the_server(text, (alice, bob), tmp_curio) == []

    def test_the_dataflow_block_gives_each_dataset_the_line_that_loads_it_by_its_id(self):
        """The block a run that writes code reads beside its task lists the
        dataflow's datasets with the line that loads each, as catalog.search
        gives a row its line: by the dataset's id, never by a line that names
        its file on the server, and a dataset whose id no code can name, whose
        line would name its file, is left out."""
        from utk_curio.backend.app.agents.application import dataflow_block

        rows = dataflow_block.datasets_in([
            {"id": "imported.xa1a2a3a4a5a6", "title": "Wards", "format": "csv", "installed": True,
             "path": "/srv/.curio/users/7/datasets/wards/wards.csv",
             "loaderSnippet": {"code": 'dataset_path = "/srv/.curio/users/7/datasets/wards/wards.csv"'}},
            {"id": "imported.xb1b2b3b4b5b6", "title": "Parks", "format": "geojson", "installed": True,
             "path": "/srv/.curio/users/7/datasets/parks/parks.geojson"},
            {"id": 'odd "id', "title": "Odd", "format": "csv", "installed": True,
             "path": "/srv/.curio/users/7/datasets/odd/odd.csv"},
        ])
        assert [(row.id, row.title, row.loader) for row in rows] == [
            ("imported.xa1a2a3a4a5a6", "Wards", 'df = curio_load_data("imported.xa1a2a3a4a5a6")'),
            ("imported.xb1b2b3b4b5b6", "Parks", 'gdf = curio_load_data("imported.xb1b2b3b4b5b6")'),
        ], rows

    def test_his_loaders_builder_is_handed_the_dataflows_dataset_by_its_id_alone(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader names the dataflow's dataset, so his build writes it at
        once: its Node Builder is handed that dataset by its id, its title and
        the line that reads it by its id, and no path of the server, in its
        grounding and in its whole task."""
        h, alice, bob, listed = _his_dataflow(client, db, user_and_token, monkeypatch, dl_replies=[CHIP])
        _the_loader_names(h, str(bob.id), widget=listed)
        h.token = BOB_TOKEN
        h.simulate("auto")
        assert h.dl_calls, "the loader's Node Builder was never asked"
        grounding = _inputs(h.dl_calls[0])["sourceGrounding"]
        dataset = next(d for d in grounding["catalogDatasets"] if d.get("datasetId") == listed)
        assert dataset == {
            "datasetId": listed, "title": "Bilby counts", "format": dataset.get("format"),
            "use": f'dataset_path = curio_data_path("{listed}")',
        }, dataset
        assert "catalogDatasets[].path" not in grounding["rule"], grounding["rule"]
        for frame in h.dl_calls:
            assert _names_the_server(frame, (alice, bob), tmp_curio) == []
