"""Step 5.7 of the agent chat plan: the datasets a loader an agent built reads
join its dataflow, as a pick's dataset does.

Each reader of a dataflow resolves the Data Catalog ids a loader's code names
its own way (``DatasetCatalogService.resolve_execution_paths``): an editor the
owner invited reads, of the owner's datasets, only those the dataflow lists,
then his own store and the shared catalog; the owner reads her own store. On
main:

- (a) the owner's agents built a loader on a dataset of her own that the
  dataflow does not list: it ran in her runs and failed in an invited
  editor's, as not available;
- (b) an editor's agents built a loader on a dataset of his own: it ran in his
  runs and failed in hers;
- an editor's build of a loader whose goal names a dataset only the owner
  holds asked its Dataset Finder and spent its rounds on an id his runs never
  read.

The rule is the pick's (the owner's F2b): the owner's build adds such a
dataset as her Add to project does, and an editor's asks her, the loader
waiting for her review as his pick of it does. The resolver's boundary stays:
an editor's run never reads an unlisted dataset of hers.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import json

from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    _a_dataset,
    _Asked,
    _Harness,
    _reads,
    _solve_this_node,
)
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import BOB_TOKEN, _account
from utk_curio.backend.tests.test_agents.test_fetch_delegation import _plan_session
from utk_curio.backend.tests.test_agents.test_finder_candidates_usable import _held_by_the_dataflow, _requests_of
from utk_curio.backend.tests.test_agents.test_finder_follow_ups import _listed, _resume_said, _the_owner_applies

#: A dataset Curio ships, small enough for a test's install.
SHIPPED = "data.curio.example-pedestrians-by-hour"
#: What the Dataset Finder answers when it finds nothing to pick.
NOTHING_FOUND = "I could not find a source for this loader."


def _resolves(user, pid: str, ids) -> dict:
    """The paths the runs of *user* get for *ids* in the dataflow *pid*: what
    ``/processPythonCode`` and a Solve's rounds hand the sandbox."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

    return DatasetCatalogService(user).resolve_execution_paths(list(ids), dataflow_id=pid) or {}


def _read_by_the_loader(h) -> list[str]:
    """The Data Catalog ids the loader's code reads, as it holds it now."""
    return dataset_ids_in_code(h.node_content(h.load))


def _a_loader_on(client, db, user_and_token, monkeypatch, *, whose: str, dataset: str | None = None,
                 discover_replies=None):
    """Alice's dataflow with a plan her Dataflow Builder landed, whose loader's
    goal names a dataset by its id: one of Bob's own Data Catalog (*whose*
    ``his``), of hers (``hers``), or *dataset*; Bob invited to edit it. The
    loader's Node Builder writes a loader that reads it. Returns ``(harness,
    alice, alice's token, bob, dataset id)``; the harness acts as Alice."""
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    dataset_id = dataset or _a_dataset(bob if whose == "his" else alice, "Library branches")
    h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the library branches from {dataset_id}",
                 discover_replies=discover_replies, dl_replies=[_reads(dataset_id)])
    access.add_editor(alice, h.pid, "bob")
    return h, alice, alice_token, bob, dataset_id


def _his_build_waits(client, db, user_and_token, monkeypatch):
    """Bob's Build & validate of a plan whose loader reads a dataset of his
    own, which pauses on the loader. Returns ``(harness, alice, alice's
    token, bob, dataset id, the build's done payload)``; the harness acts as
    Bob."""
    h, alice, alice_token, bob, dataset_id = _a_loader_on(client, db, user_and_token, monkeypatch, whose="his")
    h.token = BOB_TOKEN
    done = h.simulate("auto")[-1][1]
    return h, alice, alice_token, bob, dataset_id, done


def _scripted(monkeypatch, replies: list[str]) -> list:
    """The model answers each call with the next of *replies*, the last one
    again after them; returns the calls, each its messages."""
    from utk_curio.backend.app.agents.application.turns import titles

    calls: list = []

    def _fake_run(config, messages, **kwargs):
        if messages and messages[0].get("content") == titles.title_prompt():
            return "Title"
        calls.append(messages)
        return replies[min(len(calls) - 1, len(replies) - 1)]

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _fake_run)
    return calls


def _a_write(node_id: str, code: str) -> str:
    """A reply that writes *code* into the node *node_id*."""
    request = {"toolRequest": {"tool": "node.content.write", "params": {"nodeId": node_id, "content": code}}}
    return "Writing the loader.\n```curio.v1\n" + json.dumps(request) + "\n```"


def _ask_the_loaders_node_builder(h, token: str, message: str):
    """A message to the loader's Node Builder in its chat, as the account of
    *token* sends it: the answer."""
    ran = h.client.post(
        f"/api/agents/projects/{h.pid}/attachments/{h.node_builder_attachment_id()}/run",
        json={"message": message}, headers=_auth(token),
    )
    assert ran.status_code == 200, ran.get_data(as_text=True)
    return ran


def _paused_on(done: dict) -> tuple:
    """A build's end: its status, and the refs its pause names."""
    return done.get("status"), [n.get("ref") for n in (done.get("reason") or {}).get("nodes") or []]


# ── (a) The owner's build adds the datasets its loader reads ─────────────────


class TestTheOwnersBuildAddsWhatItsLoaderReads:
    """On main, the owner's agents built a loader on a dataset of her own
    Data Catalog that the dataflow does not list. It validated in her runs,
    but an invited editor's runs resolve only the datasets of hers that the
    dataflow lists, so his runs of the loader failed as not available. Her
    build now adds the dataset to the dataflow, as her pick of it would."""

    def test_her_build_and_validate_adds_her_dataset_so_an_editors_runs_read_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice, _token, bob, dataset_id = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        done = h.simulate("auto")[-1][1]
        assert done.get("status") == "completed", done
        read = _read_by_the_loader(h)
        assert read == [dataset_id], h.node_content(h.load)
        # The harm: every dataset the loader reads resolves in Bob's runs too.
        assert sorted(_resolves(bob, h.pid, read)) == read, _held_by_the_dataflow(h)
        assert dataset_id in _held_by_the_dataflow(h)

    def test_her_solve_this_node_adds_it_too(self, client, db, user_and_token, tmp_curio, monkeypatch):
        """Solve this node runs as a job, on a thread no request holds: the
        add is made as the person the job took when it started."""
        h, _alice, _token, bob, dataset_id = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        done = _solve_this_node(h, h.node_builder_attachment_id())
        assert (done.get("verdict"), done.get("written")) == ("pass", True), done
        assert _read_by_the_loader(h) == [dataset_id], h.node_content(h.load)
        assert sorted(_resolves(bob, h.pid, [dataset_id])) == [dataset_id], _held_by_the_dataflow(h)
        assert dataset_id in _held_by_the_dataflow(h)

    def test_her_build_adds_a_shipped_dataset_its_loader_reads(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """As her pick of a shipped row adds it (the dev check of #1652)."""
        h, *_rest = _a_loader_on(client, db, user_and_token, monkeypatch, whose="shipped", dataset=SHIPPED)
        done = h.simulate("auto")[-1][1]
        assert done.get("status") == "completed", done
        assert _read_by_the_loader(h) == [SHIPPED], h.node_content(h.load)
        assert SHIPPED in _held_by_the_dataflow(h)

    def test_her_node_builders_chat_that_writes_the_loader_adds_its_dataset(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        dataset_id = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        _scripted(monkeypatch, [_a_write(h.load, _reads(dataset_id)), "The loader reads the library branches."])
        _ask_the_loaders_node_builder(h, alice_token, f"Load the library branches, {dataset_id}.")
        assert _read_by_the_loader(h) == [dataset_id], h.node_content(h.load)
        assert sorted(_resolves(bob, h.pid, [dataset_id])) == [dataset_id], _held_by_the_dataflow(h)
        assert dataset_id in _held_by_the_dataflow(h)


# ── (b) An editor's build asks the owner, and waits for her review ───────────


class TestAnEditorsBuildWaitsForTheOwner:
    """On main, an invited editor's agents built a loader on a dataset of his
    own: it validated in his runs, and the owner's runs of it failed, since
    her store does not hold his dataset and the dataflow does not list it.
    His build now asks her to add it, the request naming the loader, and the
    loader waits for her review as his pick of it would: nothing is written,
    and until her Apply no model is asked for it again."""

    def test_his_build_on_his_own_dataset_asks_her_and_waits(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice, alice_token, _bob, dataset_id, done = _his_build_waits(client, db, user_and_token, monkeypatch)
        # The harm: the loader reads only what her runs read, or nothing yet.
        read = _read_by_the_loader(h)
        assert sorted(_resolves(alice, h.pid, read)) == sorted(read), (read, done)
        # So it waits for her review, as his pick of the dataset would.
        assert h.node_content(h.load) == ""
        assert _paused_on(done) == ("paused", ["load"]), done
        assert _plan_session(h)["nodeStates"]["load"] == "awaiting-install"
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"], request.get("nodeNames")) == (
            dataset_id, [h.load], {h.load: "Load boundaries"}), request

    def test_after_his_pause_no_model_is_asked_until_she_adds_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Resume, the loader's row Solve and Solve this node, each before her
        review: the loader still waits, no model is asked, nothing is written
        and no second request is made. The goal names his dataset, which his
        runs read, so on main a Resume grounded the loader on it again and
        built it."""
        h, _alice, alice_token, _bob, _dataset_id, done = _his_build_waits(client, db, user_and_token, monkeypatch)
        assert _paused_on(done) == ("paused", ["load"]), done
        calls = len(h.model_calls)
        resumed = h.simulate("auto")[-1][1]
        assert _paused_on(resumed) == ("paused", ["load"]), resumed
        assert h.validate("load")[-1][1].get("verdict") == "awaiting-source"
        assert _solve_this_node(h, h.node_builder_attachment_id()).get("verdict") == "awaiting-source"
        assert len(h.model_calls) == calls, h.model_calls[calls:]
        assert h.node_content(h.load) == ""
        assert _plan_session(h)["nodeStates"]["load"] == "awaiting-install"
        assert len(_requests_of(client, h, alice_token)) == 1

    def test_after_her_apply_one_resume_builds_the_loader_both_runs_read(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Her Apply starts nothing: the pause stands, saying the source was
        added, as after his pick (#1655), and one Resume builds the loader."""
        h, alice, alice_token, bob, dataset_id, done = _his_build_waits(client, db, user_and_token, monkeypatch)
        assert _paused_on(done) == ("paused", ["load"]), done
        _the_owner_applies(client, h, alice_token)
        said = _resume_said(_listed(h, BOB_TOKEN)[h.att])
        assert said == "the source of Load boundaries was added: press Resume to build it", said
        built = len(h.dl_calls)
        resumed = h.simulate("auto")[-1][1]
        assert resumed.get("status") == "completed", resumed
        assert len(h.dl_calls) == built + 1, h.dl_calls[built:]
        assert _read_by_the_loader(h) == [dataset_id], h.node_content(h.load)
        for user in (alice, bob):
            assert sorted(_resolves(user, h.pid, [dataset_id])) == [dataset_id], user.username

    def test_his_build_on_a_shipped_dataset_asks_her_too_as_his_pick_of_it_does(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """A dataset Curio ships reads in every account's runs, and the
        dataflow does not list it: his pick of one asks her (#1652's F2b), and
        so does his build, through the same code."""
        h, _alice, alice_token, _bob, _dataset_id = _a_loader_on(
            client, db, user_and_token, monkeypatch, whose="shipped", dataset=SHIPPED,
        )
        h.token = BOB_TOKEN
        done = h.simulate("auto")[-1][1]
        assert _paused_on(done) == ("paused", ["load"]), done
        assert h.node_content(h.load) == ""
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request.get("shared"), request.get("nodeNames")) == (
            SHIPPED, True, {h.load: "Load boundaries"}), request

    def test_his_build_whose_goal_names_her_own_dataset_asks_her_and_spends_no_round(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The loader's goal names a dataset of Alice's that the dataflow does
        not list, which no run of his reads. On main his build asked the
        loader's Dataset Finder, then spent its rounds on code the check
        refused. It asks her for the dataset before any round, and waits."""
        h, _alice, alice_token, _bob, dataset_id = _a_loader_on(
            client, db, user_and_token, monkeypatch, whose="hers", discover_replies=[NOTHING_FOUND],
        )
        h.token = BOB_TOKEN
        asked = _Asked(h)
        done = h.simulate("auto")[-1][1]
        assert asked.of_the_loader() == {"the loader's Node Builder": 0, "its Dataset Finder": 0}, (
            asked.counts(), done)
        assert _paused_on(done) == ("paused", ["load"]), done
        assert _plan_session(h)["nodeStates"]["load"] == "awaiting-install"
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request.get("ownersOwn"), request.get("nodeNames")) == (
            dataset_id, True, {h.load: "Load boundaries"}), request

    def test_his_node_builders_chat_that_writes_the_loader_waits_for_her_review(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The chat's write is not written: it asks her, the loader waits, and
        the model is told so, which is no refusal to write it again."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        dataset_id = _a_dataset(bob, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        calls = _scripted(monkeypatch, [_a_write(h.load, _reads(dataset_id)), "It waits for Alice."])
        _ask_the_loaders_node_builder(h, BOB_TOKEN, f"Load the library branches, {dataset_id}.")
        # The harm: the loader reads only what her runs read, or nothing yet.
        read = _read_by_the_loader(h)
        assert sorted(_resolves(alice, h.pid, read)) == sorted(read), read
        assert h.node_content(h.load) == ""
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request.get("nodeNames")) == (dataset_id, {h.load: "Load boundaries"}), request
        assert dr.source_wait(dr.source_record(h.spec(), h.load)) == dr.WAITS_FOR_INSTALL
        execution = h.session_turns(h.node_builder_attachment_id())[-1]["execution"]
        assert [(c["tool"], c["status"]) for c in execution["toolCalls"]] == [("node.content.write", "proposed")]
        assert len(calls) == 2, len(calls)


# ── The resolver's boundary ──────────────────────────────────────────────────


class TestAnEditorsRunReadsNoUnlistedDatasetOfHers:
    """The fix is not in the resolver: an editor's runs read, of the owner's
    datasets, only those the dataflow lists, so he never runs a private
    dataset of hers by typing its id. Her review of a request is what adds
    one."""

    def test_her_unlisted_dataset_does_not_resolve_in_his_runs(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice, _token, bob, dataset_id = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        assert _resolves(bob, h.pid, [dataset_id]) == {}
        assert sorted(_resolves(alice, h.pid, [dataset_id])) == [dataset_id]

    def test_nor_while_his_build_asks_her_for_it(self, client, db, user_and_token, tmp_curio, monkeypatch):
        h, _alice, _token, bob, dataset_id = _a_loader_on(
            client, db, user_and_token, monkeypatch, whose="hers", discover_replies=[NOTHING_FOUND],
        )
        h.token = BOB_TOKEN
        h.simulate("auto")
        assert _resolves(bob, h.pid, [dataset_id]) == {}
        assert dataset_id not in _held_by_the_dataflow(h)
