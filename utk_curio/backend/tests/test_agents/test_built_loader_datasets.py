"""Step 5.7 of the agent chat plan: what the datasets a loader an agent built
reads do to its dataflow, and who is asked for them.

Each reader of a dataflow resolves the Data Catalog ids a loader's code names
its own way (``DatasetCatalogService.resolve_execution_paths``): an editor the
owner invited reads, of the owner's datasets, only those the dataflow lists,
then his own store and the shared catalog; the owner reads her own store. On
main an editor's agents built a loader on a dataset of his own: it ran in his
runs and failed in hers. The first head of this step made the owner's build
add a dataset of hers its loader read, which the review of it found a leak: a
goal, a task or a plan's intent is text an editor writes, so his words made
her build add to the dataflow, for his runs to read, a dataset she never chose.

Two rules hold now, by the code a loader reads, never by those words:

- nothing of hers joins the dataflow from shared text: her build adds a
  dataset Curio ships, and while the dataflow has editors, asks her for one
  of her own, on the card an editor's request uses, and runs no code on it
  before her answer; with no editors nothing is asked or added, as on main;
- no editor's build looks into her store: an id or a title of hers he names
  is one that exists nowhere. His own datasets, and those Curio ships, ask
  her, and his loader waits for her review, as his pick of them does.

While the dataflow has editors, everything a build's run executes, every node
of its slice as the build took it, reads only what she listed herself (her own
record, never the refs of the dataflow's doc, which an editor's tab writes too)
and what Curio ships; anything else stops the run before the sandbox and asks
her for what can be asked.

Names main lacks are read inside each test, so the module imports on main and
each test fails at its own check.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from utk_curio.backend.app.agents.application import dataset_resolution as dr
from utk_curio.backend.app.datasets.domain.code_refs import dataset_ids_in_code
from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import (
    CA,
    DL,
    TWO_LOADERS,
    _a_dataset,
    _Harness,
    _reads,
    _solve_this_node,
)
from utk_curio.backend.tests.test_agents.test_editors_drive_agents import BOB_TOKEN, CAROL_TOKEN, _account
from utk_curio.backend.tests.test_agents.test_fetch_delegation import _plan_session, _select
from utk_curio.backend.tests.test_agents.test_finder_candidates_usable import (
    _catalog_candidates,
    _held_by_the_dataflow,
    _requests_of,
)
from utk_curio.backend.tests.test_agents.test_finder_follow_ups import _listed, _resume_said, _the_owner_applies
from utk_curio.backend.tests.test_agents.test_finder_found_nothing import EMPTY, FOUND_NOTHING, SEARCH

#: A dataset Curio ships, small enough for a test's install.
SHIPPED = "data.curio.example-pedestrians-by-hour"
#: What the Dataset Finder answers when it finds nothing to pick.
NOTHING_FOUND = json.dumps({"datasetCandidates": {"lanes": {"external": [], "catalog": []}}})
#: Whom and where a wait for Alice's review waits for, as every place that
#: says it says it.
HER_REVIEW = "for Alice, who owns this dataflow, to add {what} from the requests in the Data Catalog's drawer"
#: What every place that says Alice declined a dataset of Bob's says.
DECLINED = "Alice declined adding Library branches to this dataflow: pick another source, or change the loader's goal"
#: A loader's code that reads the dataset its Data widget ``data`` holds.
CHIP = "data = curio_load_data([!! data !!])\nreturn data"


def _asked_in_the_chat(names: str, subject: str = "Load boundaries") -> str:
    """What the chat that asked for a build says once the build asked Alice
    for *names*, which its loader reads."""
    return (f"{subject} reads {names}, which this dataflow does not hold, so Curio asked for it: "
            f"the loader waits {HER_REVIEW.format(what='it')}.")


def _resolves(user, pid: str, ids) -> dict:
    """The paths the runs of *user* get for *ids* in the dataflow *pid*: what
    ``/processPythonCode`` and a Solve's rounds hand the sandbox."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

    return DatasetCatalogService(user).resolve_execution_paths(list(ids), dataflow_id=pid) or {}


def _read_by_the_loader(h, node_id=None) -> list[str]:
    """The Data Catalog ids a loader's code reads, as it holds it now."""
    return dataset_ids_in_code(h.node_content(node_id or h.load))


def _ran(h, dataset_id: str, since: int = 0) -> bool:
    """Whether any run of the dataflow's code in the sandbox, from its
    *since*-th on, read *dataset_id*."""
    return any(dataset_id in json.dumps(payload, default=str) for payload in h.exec_payloads[since:])


def _folder_of(user, dataset_id: str) -> str:
    """The folder of *user*'s store that holds *dataset_id*, by its index."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.projects.services import _user_dir_key

    rows = index_repo.safe_sync_rows_by_dir(_user_dir_key(user))
    return next(folder for folder, row in rows.items() if row.dataset_id == dataset_id)


def _bob_sets_the_widget(h, bob, dataset_id: str) -> None:
    """Bob's change of the loader's Data widget ``data`` to *dataset_id*."""
    node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == h.load)
    widget = {"type": "dataset", "name": "data", "default": "", "value": dataset_id}
    _bob_changes(h, bob, h.load, metadata={**(node.get("metadata") or {}), "widgets": [widget]})


def _widget_of(h) -> str:
    """The dataset the loader's Data widget ``data`` holds now."""
    node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == h.load)
    return next(w.get("value") for w in (node.get("metadata") or {}).get("widgets") or [] if w.get("name") == "data")


def _a_legacy_ref(h, alice, dataset_id: str) -> None:
    """Alice's dataflow lists *dataset_id* by a ref with no folder, as a ref
    written before the store kept folders does (``mutations._ref_from_item``'s
    legacy ref): her change, which her record, holding folders, cannot hold."""
    refs = list(h.spec()["dataflow"].get("datasets") or [])
    _bob_changes(h, alice, datasets=[*refs, {"datasetId": dataset_id, "origin": "imported"}])


def _unlisted_said(dataset_id: str) -> str:
    """What every place that says a build's run was stopped says of a run
    that reads *dataset_id*, which the dataflow does not list."""
    return f"its run reads {dataset_id}, which this dataflow does not list"


def _a_layer_group(user, group: str, title: str = "Transit", layers=("stops", "routes")) -> list[str]:
    """A layer group *group* of *user*'s Data Catalog, a layer of it for each
    of *layers*, as a file of several layers imports: the ids of its layers."""
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.projects.services import _user_dir_key

    return [
        install_imported_file(_user_dir_key(user), f"name,count\n{name},1\n".encode(), f"{name}.csv", "csv",
                              title=f"{title} ({name})", group_id=group, layer_name=name).manifest.id
        for name in layers
    ]


def _his_remove(client, h, dataset_id: str):
    """Bob's Remove from project of *dataset_id*, in the Data Catalog's drawer."""
    return client.delete(f"/api/dataflows/{h.pid}/datasets/{dataset_id}", headers=_auth(BOB_TOKEN))


def _his_add_to_project(client, h, dataset_id: str):
    """Bob's Add to project of *dataset_id*, which asks her for it."""
    return client.post(f"/api/dataflows/{h.pid}/datasets/requests", json={"datasetId": dataset_id, "add": True},
                       headers=_auth(BOB_TOKEN))


def _builder_calls(h, node_id: str) -> int:
    """How often the builder of the node *node_id* was asked for its code."""
    return sum(1 for frame in h.model_calls if "[delegated task" in str(frame)
               and "discoveryReplyContract" not in str(frame) and f'"nodeId": "{node_id}"' in str(frame))


def _solve_this_node_on(h, node_id: str) -> dict:
    """Solve this node on the node *node_id*, from the chat of its own Node
    Builder, to its end: its done payload."""
    from utk_curio.backend.tests.test_agents.test_dataset_discovery_routes import _sse_events

    solved = h.client.post(
        f"/api/agents/projects/{h.pid}/attachments/{h.node_builder_attachment_id(node_id)}/solve-node",
        json={"nodeId": node_id}, headers=_auth(h.token),
    )
    assert solved.status_code == 200, solved.get_data(as_text=True)
    return _sse_events(solved)[-1][1]


def _blocks_the_builder_reads(h, monkeypatch) -> list[str]:
    """The dataflow blocks the loaders' builders are handed from now on, each
    as the message that holds the dataflow's datasets: filled as they are
    asked."""
    from utk_curio.backend.app.agents.infrastructure import providers

    scripted = providers.run_chat_turn
    blocks: list[str] = []

    def _run(config, messages, **kwargs):
        frame = (messages[-1].get("content") if messages else "") or ""
        if "[delegated task" in frame and "discoveryReplyContract" not in frame and any(
                f'"nodeId": "{node_id}"' in frame for node_id in h.loaders):
            blocks.extend(str(m.get("content") or "") for m in messages
                          if "Datasets in this dataflow" in str(m.get("content") or ""))
        return scripted(config, messages, **kwargs)

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)
    return blocks


def _the_builder_writes(h, monkeypatch, node_id: str, code: str | None = None, *, meanwhile=None) -> None:
    """The node *node_id*'s builder answers its delegated task with *code*,
    else as the harness scripts it; *meanwhile*, once, runs as it writes the
    first answer, before the build reads it."""
    from utk_curio.backend.app.agents.infrastructure import providers

    scripted = providers.run_chat_turn
    done: list = []

    def _run(config, messages, **kwargs):
        frame = (messages[-1].get("content") if messages else "") or ""
        if "[delegated task" in frame and "discoveryReplyContract" not in frame and f'"nodeId": "{node_id}"' in frame:
            if meanwhile is not None and not done:
                done.append(True)
                meanwhile()
            if code is not None:
                return code
        return scripted(config, messages, **kwargs)

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)


def _a_loader_on(client, db, user_and_token, monkeypatch, *, whose: str, dataset: str | None = None,
                 discover_replies=None, dl_replies=None, invite: bool = True, title: str = "Library branches"):
    """Alice's dataflow with a plan her Dataflow Builder landed, whose loader's
    goal names a dataset by its id: one of Bob's own Data Catalog (*whose*
    ``his``), of hers (``hers``), or *dataset*; Bob invited to edit it unless
    not *invite*. The loader's Node Builder writes a loader that reads it.
    Returns ``(harness, alice, alice's token, bob, dataset id)``; the harness
    acts as Alice."""
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    dataset_id = dataset or _a_dataset(bob if whose == "his" else alice, title)
    h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the library branches from {dataset_id}",
                 discover_replies=discover_replies, dl_replies=dl_replies or [_reads(dataset_id)])
    if invite:
        access.add_editor(alice, h.pid, "bob")
    return h, alice, alice_token, bob, dataset_id


def _his_build_waits(client, db, user_and_token, monkeypatch, **kwargs):
    """Bob's Build & validate of a plan whose loader reads a dataset of his
    own, which pauses on the loader. Returns ``(harness, alice, alice's
    token, bob, dataset id, the build's done payload)``; the harness acts as
    Bob."""
    h, alice, alice_token, bob, dataset_id = _a_loader_on(
        client, db, user_and_token, monkeypatch, whose="his", **kwargs)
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


def _a_create(code: str) -> str:
    """A reply that creates a loader whose code is *code*."""
    request = {"toolRequest": {"tool": "node.create", "params": {"nodeType": DL, "content": code}}}
    return "Adding the loader.\n```curio.v1\n" + json.dumps(request) + "\n```"


def _ask_in(h, attachment_id: str, token: str, message: str):
    """A message to the agent of *attachment_id* in its chat, as the account
    of *token* sends it: the answer."""
    ran = h.client.post(
        f"/api/agents/projects/{h.pid}/attachments/{attachment_id}/run",
        json={"message": message}, headers=_auth(token),
    )
    assert ran.status_code == 200, ran.get_data(as_text=True)
    return ran


def _created_loaders(h) -> list[dict]:
    """The loaders of the dataflow that its plan did not land."""
    return [node for node in h.spec()["dataflow"]["nodes"]
            if str(node.get("type") or "").startswith(DL) and node.get("id") not in h.loaders]


def _new_turns(h, attachment_id: str, before: int) -> list[str]:
    """What the chat of *attachment_id* said after its first *before* turns."""
    return [turn.get("text") for turn in h.session_turns(attachment_id)[before:]]


def _paused_on(done: dict) -> tuple:
    """A build's end: its status, and the refs its pause names."""
    return done.get("status"), [n.get("ref") for n in (done.get("reason") or {}).get("nodes") or []]


def _bob_changes(h, bob, node_id: str | None = None, **fields) -> None:
    """Bob's change on the canvas, through the dataflow's doc, as a bound
    canvas's change lands: the fields of the node *node_id*, or of the
    dataflow itself (its ``task``)."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    spec = dataflow_docs.live(h.ukey, h.pid)
    flow = spec["dataflow"]
    target = flow if node_id is None else next(n for n in flow["nodes"] if n.get("id") == node_id)
    target.update(fields)
    dataflow_docs.write(h.ukey, h.pid, spec, dataflow_docs.person(str(bob.id), "edit"))


def _her_add_to_project(client, h, alice_token: str, dataset_id: str) -> None:
    """Alice's Add to project of *dataset_id*."""
    added = client.post(f"/api/dataflows/{h.pid}/datasets/install", json={"datasetId": dataset_id},
                        headers=_auth(alice_token))
    assert added.status_code == 200, added.get_data(as_text=True)


def _her_add_to_all_projects(client, h, alice_token: str, dataset_id: str) -> None:
    """Alice's Add to all projects of *dataset_id*: each dataflow of hers,
    the harness's among them, gets it through its owner's install
    (``datasets/application/owner_operations.py``'s ``install``)."""
    added = client.post("/api/datasets/defaults", json={"datasetId": dataset_id}, headers=_auth(alice_token))
    assert added.status_code == 200, added.get_data(as_text=True)
    projects = {project["id"]: project for project in added.get_json().get("projects") or []}
    assert projects.get(h.pid, {}).get("ok"), added.get_json()


def _her_install_card_applied(client, h, alice_token: str, dataset_id: str) -> None:
    """Alice's Apply of an install card for *dataset_id* in the loader's
    Dataset Finder chat, the card stored as a mint stores one
    (``proposals/apply._apply_dataset_install``)."""
    from utk_curio.backend.app.agents.application import attachments, spec_reads
    from utk_curio.backend.app.agents.application.proposals import store
    from utk_curio.backend.app.agents.domain import content

    finder_id = h.finder_attachment_id()
    assert finder_id, "the loader's wait is held by its Dataset Finder"
    spec = spec_reads._live_spec_or_404(h.ukey, h.pid)
    session_id = (attachments.get_attachment(spec, finder_id) or {}).get("sessionId")
    proposal_id = "her-install-card"
    summary = f"Add {dataset_id} to the dataflow"
    part = content.make_proposal_part(
        proposal_id=proposal_id, tool="dataset.install", summary=summary, preview=dataset_id,
        pins={"datasetId": dataset_id},
    )
    store._store_proposal(
        h.ukey, h.pid, spec, {"attachment_id": finder_id, "session_id": session_id},
        {"proposalId": proposal_id, "tool": "dataset.install", "datasetId": dataset_id,
         "summary": summary, "status": "pending"},
        part,
    )
    applied = client.post(f"/api/agents/projects/{h.pid}/attachments/{finder_id}/proposals/{proposal_id}/apply",
                          headers=_auth(alice_token))
    assert applied.status_code == 200, applied.get_data(as_text=True)


def _her_card_on_his_pick(client, db, user_and_token, monkeypatch, *, plan=None):
    """Alice's build, before she invited Bob, asked each loader's Dataset
    Finder, whose card offers a dataset of her own; Bob, invited then, picks
    it for the first loader (``parks`` in *plan*'s two, else ``load``): his
    request asks her for it (#1652's F2b). Returns ``(harness, alice's token,
    bob, her dataset id, the loader his pick waits on)``; the harness acts as
    Bob."""
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    bob = _account(db, "bob", "Bob", BOB_TOKEN)
    hers = _a_dataset(alice, "Library branches")
    h = _Harness(client, alice, alice_token, monkeypatch, plan=plan,
                 discover_replies=[_catalog_candidates((hers, "Library branches", 90))], dl_replies=[_reads(hers)])
    h.simulate("auto")
    access.add_editor(alice, h.pid, "bob")
    h.token = BOB_TOKEN
    loader = h.ref_ids()["parks"] if plan else h.load
    picked = _select(h, h.finder_attachment_id(loader), [{"lane": "catalog", "key": hers}])
    assert picked.status_code == 200, picked.get_data(as_text=True)
    assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
    return h, alice_token, bob, hers, loader


# ── Nothing of hers joins the dataflow from a build of hers ─────────────────


class TestHerBuildAddsNothingOfHers:
    """The first head of this step had her build add a dataset of her own its
    loader read. While the dataflow has editors, her build runs no code on
    one the dataflow does not list and asks her for it, on the card an
    editor's request uses; with no editors it adds nothing, as on main: her
    runs, and a dashboard viewer's, which run as her, read her store. A
    dataset Curio ships, which every account reads, still joins."""

    def test_her_build_with_an_editor_runs_nothing_on_her_dataset_and_asks_her(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice, alice_token, bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        before = len(h.session_turns(h.att))
        done = h.simulate("auto")[-1][1]
        assert _paused_on(done) == ("paused", ["load"]), done
        assert hers not in _held_by_the_dataflow(h)
        assert not _ran(h, hers), h.exec_payloads
        assert h.node_content(h.load) == ""
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"], request.get("herBuild")) == (hers, [h.load], True), request
        # Bob sees her request nowhere: not in his drawer, not by its title in a chat.
        assert _requests_of(client, h, BOB_TOKEN) == []
        assert _new_turns(h, h.att, before) == [_asked_in_the_chat(hers)]
        assert done["reason"]["message"] == f"Load boundaries waits {HER_REVIEW.format(what='its dataset')}"
        # Her Apply adds it, and one Resume builds the loader both runs read.
        _the_owner_applies(client, h, alice_token)
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        assert _read_by_the_loader(h) == [hers], h.node_content(h.load)
        assert sorted(_resolves(bob, h.pid, [hers])) == [hers]

    def test_her_build_with_no_editors_adds_nothing_as_on_main(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice, alice_token, _bob, hers = _a_loader_on(
            client, db, user_and_token, monkeypatch, whose="hers", invite=False,
        )
        done = h.simulate("auto")[-1][1]
        assert done.get("status") == "completed", done
        assert _read_by_the_loader(h) == [hers], h.node_content(h.load)
        assert hers not in _held_by_the_dataflow(h)
        assert _requests_of(client, h, alice_token) == []

    def test_her_solve_this_node_with_an_editor_asks_her_and_runs_nothing(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice, alice_token, _bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        solved = _solve_this_node(h, h.node_builder_attachment_id())
        assert (solved.get("verdict"), solved.get("sourceWait"), solved.get("reviewer")) == (
            "awaiting-source", "review", "Alice"), solved
        assert hers not in _held_by_the_dataflow(h)
        assert not _ran(h, hers), h.exec_payloads
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
        said = h.session_turns(h.node_builder_attachment_id())[-1].get("text")
        assert said == (f"Awaiting the source of 'Load boundaries': {_asked_in_the_chat(hers, 'it')[:-1]}. "
                        "Solve this node again once it is added. Nothing was written."), said

    def test_once_no_editor_is_left_her_builds_requests_go_and_her_resume_builds_the_loader(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The review's nit 6: her build asked her for her dataset while Bob
        edited the dataflow. Once she takes him off it, no one but her reads
        its runs, as on main: her build's request leaves her review, and her
        Resume builds the loader reading her dataset. On the head before, the
        request stayed and the loader waited for it."""
        from utk_curio.backend.app.projects import access

        h, alice, alice_token, bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
        access.remove_editor(alice, h.pid, bob.id)
        assert _requests_of(client, h, alice_token) == []
        done = h.simulate("auto")[-1][1]
        assert done.get("status") == "completed", done
        assert _read_by_the_loader(h) == [hers], h.node_content(h.load)

    def test_her_build_adds_a_shipped_dataset_its_loader_reads(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """As her pick of a shipped row adds it (the dev check of #1652)."""
        h, *_rest = _a_loader_on(client, db, user_and_token, monkeypatch, whose="shipped", dataset=SHIPPED)
        done = h.simulate("auto")[-1][1]
        assert done.get("status") == "completed", done
        assert _read_by_the_loader(h) == [SHIPPED], h.node_content(h.load)
        assert SHIPPED in _held_by_the_dataflow(h)

    def test_her_chats_write_lands_and_asks_her_for_her_dataset(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """A write runs nothing, so it lands; the dataset joins only by her
        Apply."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        _scripted(monkeypatch, [_a_write(h.load, _reads(hers)), "The loader reads the library branches."])
        _ask_in(h, h.node_builder_attachment_id(), alice_token, f"Load the library branches, {hers}.")
        assert _read_by_the_loader(h) == [hers], h.node_content(h.load)
        assert hers not in _held_by_the_dataflow(h)
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"], request.get("herBuild")) == (hers, [h.load], True), request

    def test_her_chats_create_lands_and_asks_her_for_her_dataset(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """``_mint_node_create``'s owner branch, for a dataset of hers."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        _scripted(monkeypatch, [_a_create(_reads(hers)), "Added a loader of the library branches."])
        _ask_in(h, h.att, alice_token, f"Add a loader of the library branches, {hers}.")
        [created] = _created_loaders(h)
        assert dataset_ids_in_code(created.get("content") or "") == [hers], created
        assert hers not in _held_by_the_dataflow(h)
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"], request.get("herBuild")) == (hers, [], True), request

    def test_her_chats_create_of_a_loader_on_a_shipped_dataset_adds_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """``_mint_node_create``'s owner branch, for a dataset Curio ships:
        it joins once the new loader landed."""
        alice, alice_token = user_and_token
        h = _Harness(client, alice, alice_token, monkeypatch)
        _scripted(monkeypatch, [_a_create(_reads(SHIPPED)), "Added a loader of the pedestrians."])
        _ask_in(h, h.att, alice_token, f"Add a loader of the pedestrians, {SHIPPED}.")
        [created] = _created_loaders(h)
        assert dataset_ids_in_code(created.get("content") or "") == [SHIPPED], created
        assert SHIPPED in _held_by_the_dataflow(h)


# ── Shared text adds nothing of hers ─────────────────────────────────────────


class TestSharedTextAddsNothingOfHers:
    """The review of this step's first head (finding 1): a loader's goal is
    text Bob writes, and her build grounded an id or a title of hers in it,
    added the dataset as hers, and his runs read its rows, with no card."""

    @pytest.mark.parametrize("named", ["id", "title"])
    def test_her_build_on_a_goal_bob_wrote_adds_nothing_without_her_answer(
        self, client, db, user_and_token, tmp_curio, monkeypatch, named
    ):
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Employee salaries")
        h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[NOTHING_FOUND],
                     dl_replies=[_reads(hers)])
        access.add_editor(alice, h.pid, "bob")
        _bob_changes(h, bob, h.load, goal=f"load the employee salaries from {hers}" if named == "id"
                     else "load the employee salaries")
        done = h.simulate("auto")[-1][1]
        assert hers not in _held_by_the_dataflow(h)
        assert not _ran(h, hers), h.exec_payloads
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
        assert _requests_of(client, h, BOB_TOKEN) == []
        assert _paused_on(done) == ("paused", ["load"]), done

    def test_after_she_removes_it_bob_names_it_and_her_build_adds_nothing_back(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Employee salaries")
        h = _Harness(client, alice, alice_token, monkeypatch, dl_replies=[_reads(hers)])
        access.add_editor(alice, h.pid, "bob")
        # Another dataflow of hers reads it too, so its removal from this one
        # leaves it in her store (a last reference's removal deletes an import).
        other = client.post("/api/projects", headers=_auth(alice_token), json={
            "name": "q", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}).get_json()["id"]
        assert client.post(f"/api/dataflows/{other}/datasets/install", json={"datasetId": hers},
                           headers=_auth(alice_token)).status_code == 200
        _her_add_to_project(client, h, alice_token, hers)
        removed = client.delete(f"/api/dataflows/{h.pid}/datasets/{hers}", headers=_auth(alice_token))
        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert hers not in _held_by_the_dataflow(h)
        _bob_changes(h, bob, h.load, goal=f"load the employee salaries from {hers}")
        done = h.simulate("auto")[-1][1]
        assert hers not in _held_by_the_dataflow(h)
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
        assert _paused_on(done) == ("paused", ["load"]), done

    def test_her_resume_while_his_request_waits_adds_nothing_without_a_card(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """His pick of her row waits for her review; then the loader's goal
        names it. Her Resume asks no model for the loader and adds nothing:
        his request is the card, and only her Apply adds the dataset."""
        h, alice_token, bob, hers, _loader = _her_card_on_his_pick(client, db, user_and_token, monkeypatch)
        _bob_changes(h, bob, h.load, goal=f"load the library branches from {hers}")
        h.token = alice_token
        built = len(h.dl_calls)
        resumed = h.simulate("auto")[-1][1]
        assert hers not in _held_by_the_dataflow(h)
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
        assert _paused_on(resumed) == ("paused", ["load"]), resumed

    def test_his_request_and_her_build_name_the_same_dataset_on_one_card(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice_token, bob, hers, parks = _her_card_on_his_pick(
            client, db, user_and_token, monkeypatch, plan=TWO_LOADERS,
        )
        schools = h.ref_ids()["schools"]
        _bob_changes(h, bob, schools, goal=f"load the schools from {hers}")
        h.token = alice_token
        h.simulate("auto")
        assert hers not in _held_by_the_dataflow(h)
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], sorted(request["nodeIds"])) == (hers, sorted([parks, schools])), request
        assert not _ran(h, hers), h.exec_payloads

    def test_her_builds_request_then_his_pick_of_her_row_make_one_card_his_drawer_lists(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The other order: her build asks for her dataset first, which no
        editor's drawer lists, then Bob picks her row on her Dataset Finder's
        card (#1652's F2b). His pick joins her build's request, one card
        naming both loaders, and his drawer lists it, as it lists every
        request he asked for."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch, plan=TWO_LOADERS,
                     discover_replies=[_catalog_candidates((hers, "Library branches", 90))], dl_replies=[_reads(hers)])
        h.simulate("auto")
        access.add_editor(alice, h.pid, "bob")
        parks, schools = h.ref_ids()["parks"], h.ref_ids()["schools"]
        _bob_changes(h, bob, schools, goal=f"load the schools from {hers}")
        h.simulate("auto")
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"], request.get("herBuild")) == (hers, [schools], True), request
        assert _requests_of(client, h, BOB_TOKEN) == []
        h.token = BOB_TOKEN
        picked = _select(h, h.finder_attachment_id(parks), [{"lane": "catalog", "key": hers}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], sorted(request["nodeIds"])) == (hers, sorted([parks, schools])), request
        assert [r["datasetId"] for r in _requests_of(client, h, BOB_TOKEN)] == [hers]
        assert hers not in _held_by_the_dataflow(h)
        assert not _ran(h, hers), h.exec_payloads


# ── What a build's run reads, while the dataflow has editors ─────────────────


class TestABuildsRunReadsOnlyWhatSheListed:
    """The boundary review of the second head: while the dataflow has
    editors, everything a build's run executes may read only the datasets
    the dataflow lists by her own record (``collaboration.owner_uses``) and
    those Curio ships. What the dataflow's doc lists is no such record, since
    Bob's tab writes it too; the check read the loader as the dataflow holds
    it now while the run reads it as the build took it; and it held a
    loader's own code alone, while every node of the run's slice may read
    the Data Catalog."""

    @pytest.mark.parametrize("ref", ["no folder", "her folder", "a listed folder"])
    def test_a_ref_bob_writes_lists_nothing_of_hers_for_her_solve(
        self, client, db, user_and_token, tmp_curio, monkeypatch, ref
    ):
        """Break 1: Bob wrote a ref to her dataset into the dataflow's list,
        with no folder, with its own folder, or with the folder of a dataset
        she listed. Her Solve this node ran the loader on it as her, and the
        run's trail, which every editor reads, may hold its rows."""
        h, alice, alice_token, bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        listed = _a_dataset(alice, "Ward offices")
        _her_add_to_project(client, h, alice_token, listed)
        folder = {"no folder": None, "her folder": _folder_of(alice, hers),
                  "a listed folder": _folder_of(alice, listed)}[ref]
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, bob, datasets=[*refs, {"datasetId": hers, **({"dirName": folder} if folder else {})}])
        _solve_this_node(h, h.node_builder_attachment_id())
        assert not _ran(h, hers), h.exec_payloads
        assert hers in [r["datasetId"] for r in _requests_of(client, h, alice_token)]

    def test_a_ref_bob_writes_settles_no_wait_of_her_build(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Break 1, on a wait: her build asked her for her dataset, and Bob's
        ref to it made the next settle mark her pick added, with no Apply of
        hers."""
        h, _alice, alice_token, bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, bob, datasets=[*refs, {"datasetId": hers}])
        built = len(h.dl_calls)
        h.simulate("auto")
        record = dr.source_record(h.spec(), h.load) or {}
        assert record.get("status") == dr.STATE_AWAITING_INSTALL, record
        assert not [p for p in record.get("picks") or [] if p.get("datasetId") == hers and p.get("installed")], record
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert not _ran(h, hers), h.exec_payloads

    def test_a_widget_bob_swaps_while_the_round_is_written_runs_nothing_on_her_dataset(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Break 2: Bob put her dataset in the loader's Data widget, and while
        the round's code was written he swapped it for one she listed. The
        check read the loader as the dataflow held it then and passed; the
        run read the loader as the build took it, her dataset in its widget."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        listed = _a_dataset(alice, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch, dl_replies=[CHIP])
        access.add_editor(alice, h.pid, "bob")
        _her_add_to_project(client, h, alice_token, listed)
        _bob_sets_the_widget(h, bob, hers)
        _the_builder_writes(h, monkeypatch, h.load, meanwhile=lambda: _bob_sets_the_widget(h, bob, listed))
        _solve_this_node(h, h.node_builder_attachment_id())
        assert _widget_of(h) == listed, "Bob's swap did not land"
        assert not _ran(h, hers), h.exec_payloads

    def test_a_python_node_whose_goal_names_her_dataset_runs_nothing_on_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Break 3: the check held a loader's own code alone, and any node's
        code may read the Data Catalog. A goal naming her dataset makes it one
        the node's builder may read (#411): Bob names it in a Python node's
        goal, and her build of the node runs nothing on it. She is asked for
        it, the request naming the node."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the pedestrians from {SHIPPED}",
                     dl_replies=[_reads(SHIPPED)])
        access.add_editor(alice, h.pid, "bob")
        _bob_changes(h, bob, h.stats, goal=f"count the library branches of {hers}")
        _the_builder_writes(h, monkeypatch, h.stats, _reads(hers))
        h.simulate("auto")
        assert not _ran(h, hers), h.exec_payloads
        assert [(r["datasetId"], r["nodeIds"]) for r in _requests_of(client, h, alice_token)] == [(hers, [h.stats])]

    def test_her_solve_of_a_node_runs_no_loader_of_her_dataset_built_before_the_invite(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Break 3, upstream: a loader of her dataset, built before she
        invited Bob, runs in the slice of her Solve of a node it feeds. That
        Solve runs nothing on her dataset: she is asked for it, the request
        naming the loader that reads it."""
        from utk_curio.backend.app.projects import access

        h, alice, alice_token, _bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers",
                                                         invite=False)
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        assert _read_by_the_loader(h) == [hers], h.node_content(h.load)
        access.add_editor(alice, h.pid, "bob")
        since = len(h.exec_payloads)
        h.validate("stats")
        assert not _ran(h, hers, since), h.exec_payloads[since:]
        assert [(r["datasetId"], r["nodeIds"]) for r in _requests_of(client, h, alice_token)] == [(hers, [h.load])]

    def test_a_build_whose_asker_is_unknown_runs_nothing_she_did_not_list(self, tmp_curio, monkeypatch):
        """The review's nit 11: with no asker the check let the run go. While
        the dataflow has editors, a run that reads what she did not list does
        not run."""
        from types import SimpleNamespace

        from utk_curio.backend.app.agents.application import loader_datasets
        from utk_curio.backend.app.datasets.repositories import installed

        monkeypatch.setattr(loader_datasets, "has_editors", lambda project_id: True)
        monkeypatch.setattr(installed, "listed_by_the_owner", lambda owner_key, project_id: set(), raising=False)
        node = {"id": "n1", "type": DL, "content": _reads("imported.x000000000000")}
        loop = SimpleNamespace(
            user_key="alice", project_id="p1", node_id="n1", node=node, spec={"dataflow": {"nodes": [node]}},
            candidate=node["content"], is_data_loading=True, rounds_used=1, rounds_trace=[], delegations=[],
            attempts=[], _round_codes=lambda: [node["content"]], _round_nodes=lambda: [(node, node["content"])],
        )
        outcome = loader_datasets.before_the_run(loop, asker=None, parent_coord="")
        assert outcome is not None and outcome.get("verdict") == "fail", outcome

    def test_her_solve_this_node_whose_slice_reads_his_dataset_says_nothing_ran(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The words of the stop (``unlisted-dataset``), in Solve this node:
        Bob typed into the loader code that reads a dataset of his own store,
        which her runs do not read and the dataflow does not list. Her Solve
        this node of the node it feeds runs nothing and says why, in its chat
        and on its row (``notRun``), not that every attempt is listed with the
        code it ran."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        his = _a_dataset(bob, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the pedestrians from {SHIPPED}",
                     dl_replies=[_reads(SHIPPED)])
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        access.add_editor(alice, h.pid, "bob")
        _bob_changes(h, bob, h.load, content=_reads(his))
        since = len(h.exec_payloads)
        solved = _solve_this_node_on(h, h.stats)
        assert not _ran(h, his, since), h.exec_payloads[since:]
        said = h.session_turns(h.node_builder_attachment_id(h.stats))[-1].get("text")
        assert said == f"Not run: {_unlisted_said(his)}. Nothing was written.", said
        assert solved.get("notRun") == _unlisted_said(his), solved

    def test_her_plan_build_of_a_node_whose_slice_reads_his_dataset_says_nothing_ran(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The same stop in Build & validate: the plan pauses on the node
        saying why, and the chat that asked says it once, not that each
        attempt's code is in the node's chat."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        his = _a_dataset(bob, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the pedestrians from {SHIPPED}",
                     dl_replies=[_reads(SHIPPED)])
        h.validate("load")
        access.add_editor(alice, h.pid, "bob")
        _bob_changes(h, bob, h.load, content=_reads(his))
        since, before = len(h.exec_payloads), len(h.session_turns(h.att))
        done = h.simulate("auto")[-1][1]
        assert not _ran(h, his, since), h.exec_payloads[since:]
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("ref")) == ("paused", "stats"), done
        assert reason.get("message") == (f"{_unlisted_said(his)}, so nothing ran or was written: edit the code "
                                         "that reads it, then continue"), reason
        assert _new_turns(h, h.att, before).count(f"Stats: {_unlisted_said(his)}, so nothing ran.") == 1


# ── With our #1660: a Dataset Finder that found nothing usable ───────────────


class TestHerRecordEndsASearchAndFeedsTheBuilder:
    """Our #1660 (5.9) has a loader whose Dataset Finder found nothing usable
    wait for another search until the dataflow holds a dataset it did not
    hold then, and hands each builder the dataflow's datasets. Both read the
    dataflow's doc's refs, which Bob's tab writes too: his ref to her dataset
    ended her loader's wait, and her builder was handed it. Both read what
    the dataflow lists by one rule now (``dataset_resolution.listed_of``):
    her own record while it has editors (``installed.listed_by_the_owner``),
    its doc's refs while no one edits with her, which only she and agents
    working for her write."""

    def test_a_legacy_ref_with_no_folder_still_ties_her_loader_while_no_one_edits_with_her(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Her record holds folders, and a legacy ref has none: in a dataflow
        no one edits with her, its dataset still ties her loader and reaches
        her builder, as on main."""
        alice, alice_token = user_and_token
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(hers)])
        _a_legacy_ref(h, alice, hers)
        done = h.simulate("auto")[-1][1]
        assert done.get("status") == "completed", done
        assert _read_by_the_loader(h) == [hers], h.node_content(h.load)

    def test_once_an_editor_is_invited_a_legacy_ref_no_longer_counts(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The same dataflow with an editor reads her record, which holds no
        ref without a folder: the legacy ref ties nothing until she adds the
        dataset again, and her build waits for another search."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(hers)])
        _a_legacy_ref(h, alice, hers)
        access.add_editor(alice, h.pid, "bob")
        done = h.simulate("auto")[-1][1]
        assert (done.get("reason") or {}).get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", done
        assert h.dl_calls == [], h.dl_calls

    def test_a_ref_bob_writes_ends_no_wait_for_another_search(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[EMPTY], dl_replies=[_reads(hers)])
        access.add_editor(alice, h.pid, "bob")
        done = h.simulate("auto")[-1][1]
        assert (done.get("reason") or {}).get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", done
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, bob, datasets=[*refs, {"datasetId": hers}])
        built = len(h.dl_calls)
        h.simulate("auto")
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert _plan_session(h)["nodeStates"]["load"] == SEARCH
        assert not _ran(h, hers), h.exec_payloads

    def test_a_ref_bob_writes_reaches_no_builder(self, client, db, user_and_token, tmp_curio, monkeypatch):
        """Her loader's goal names a dataset she listed, so its builder is
        asked: the dataflow block it is handed lists hers, never the one Bob's
        ref names."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        listed = _a_dataset(alice, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the ward offices from {listed}",
                     dl_replies=[_reads(listed)])
        access.add_editor(alice, h.pid, "bob")
        _her_add_to_project(client, h, alice_token, listed)
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, bob, datasets=[*refs, {"datasetId": hers}])
        blocks = _blocks_the_builder_reads(h, monkeypatch)
        h.simulate("auto")
        assert blocks and all(listed in block for block in blocks), blocks
        assert not any(hers in block for block in blocks), blocks

    def test_his_goal_naming_her_unlisted_dataset_runs_no_round_as_one_that_exists_nowhere(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The no-rounds test our #1660 and this PR owe each other: a goal
        naming a dataset id that resolves nowhere for its builder ties
        nothing, so once its Dataset Finder finds nothing usable, no round
        runs. His build cannot see her store, so an id of hers in the goal is
        one of those: his build runs no round and pauses on the loader, as for
        an id that exists nowhere, and asks her for nothing."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Employee salaries")

        def his_build(dataset_id: str):
            h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the employee salaries from {dataset_id}",
                         discover_replies=[EMPTY], dl_replies=[_reads(dataset_id)])
            access.add_editor(alice, h.pid, "bob")
            h.token = BOB_TOKEN
            return h, h.simulate("auto")[-1][1]

        h, done = his_build(hers)
        assert (len(h.dl_calls), h.exec_payloads) == (0, []), h.dl_calls
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("kind")) == ("paused", "awaiting-source"), done
        assert reason.get("message") == f"Load boundaries needs a source: {FOUND_NOTHING}", reason
        assert _requests_of(client, h, alice_token) == []
        nowhere, nowhere_done = his_build("imported.x000000000000")
        assert (len(nowhere.dl_calls), (nowhere_done.get("reason") or {}).get("message")) == (
            0, reason.get("message")), nowhere_done


# ── No editor's build looks into her store ───────────────────────────────────


def _his_build_on(client, alice, alice_token, bob, monkeypatch, *, goal: str, dataset_id: str, task: str | None = None,
                  subject: str = "", offers: bool = False):
    """Bob's Build & validate of a fresh dataflow of Alice's, which he edits,
    whose loader's goal is *goal* and whose Node Builder writes code reading
    *dataset_id*: what it leaves for him to see and what it cost, with
    *dataset_id* written ``<id>``, the words *subject* of his goal
    ``<subject>``, and the dataflow's own ids by their roles. Its Dataset
    Finder finds nothing, or, with *offers*, offers *dataset_id* on its card."""
    from utk_curio.backend.app.projects import access

    finder = _catalog_candidates((dataset_id, "A dataset", 90)) if offers else NOTHING_FOUND
    h = _Harness(client, alice, alice_token, monkeypatch, discover_replies=[finder],
                 dl_replies=[_reads(dataset_id)])
    access.add_editor(alice, h.pid, "bob")
    _bob_changes(h, bob, h.load, goal=goal)
    if task is not None:
        _bob_changes(h, bob, task=task)
    h.token = BOB_TOKEN
    done = h.simulate("auto")[-1][1]
    record = dr.source_record(h.spec(), h.load) or {}
    chats = [card for card in (h.att, h.node_builder_attachment_id(), h.finder_attachment_id()) if card]
    roles = {h.pid: "<dataflow>", **{card: f"<chat {at}>" for at, card in enumerate(chats)},
             **{str(node.get("id")): f"<node {at}>" for at, node in enumerate(h.spec()["dataflow"]["nodes"])}}

    def unnamed(text) -> str:
        text = str(text or "").replace(dataset_id, "<id>")
        for value, role in roles.items():
            text = text.replace(value, role)
        return text.replace(subject, "<subject>") if subject else text

    turns = [turn for card in chats for turn in h.session_turns(card)]
    return {
        "build": (done.get("status"), _paused_on(done), unnamed((done.get("reason") or {}).get("message"))),
        "record": (record.get("status"), len(record.get("picks") or []), unnamed(record.get("next"))),
        "calls": (len(h.model_calls), len(h.discover_calls), len(h.dl_calls)),
        "requests": (_requests_of(client, h, alice_token), _requests_of(client, h, BOB_TOKEN)),
        "said": [unnamed(turn.get("text")) for turn in turns],
        "cards": [(part.get("type"), unnamed(json.dumps(part.get("lanes"), sort_keys=True)))
                  for turn in turns for part in turn.get("content") or []
                  if isinstance(part, dict) and part.get("type") in ("datasetCandidates", "sourcePick")],
        "ledger": _plan_session(h).get("nodeStates"),
    }


class TestHisBuildSeesNothingOfHers:
    """The review's finding 5: Bob's goal naming an id of her store, which
    the dataflow does not list, paused his build with no round and filed a
    request whose card shows her dataset's title, format and preview: an
    oracle on her store, ``computed.<her other dataflow>.<node>`` ids among
    what he can name. Now his build reads only his own listing: an id or a
    title of hers he names is one that exists nowhere."""

    @pytest.mark.parametrize("finder", ["finds nothing", "offers it"])
    @pytest.mark.parametrize("named", ["id", "computed", "title", "group"])
    def test_an_id_or_title_of_hers_he_names_is_one_that_exists_nowhere(
        self, client, db, user_and_token, tmp_curio, monkeypatch, named, finder
    ):
        """The final review's finding 6 widened it: the chats' words and the
        candidates cards of both builds are the same too, whether his Dataset
        Finder finds nothing or offers the id on its card, and a layer group
        of hers is one that exists nowhere."""
        from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
        from utk_curio.backend.app.projects.services import _user_dir_key

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        if named == "computed":
            hers = install_computed_file_for_node(
                _user_dir_key(alice), b"a,b\n1,2\n", "rows.csv", "csv", node_id="n9",
                dataflow_id="her-other-dataflow", title="Employee salaries",
            ).manifest.id
            nowhere = "computed.not-a-dataflow.n9"
        elif named == "group":
            _a_layer_group(alice, "gpkg.employeesalaries", title="Employee salaries")
            hers, nowhere = "gpkg.employeesalaries", "gpkg.fruitprices"
        else:
            hers = _a_dataset(alice, "Employee salaries")
            nowhere = "imported.x000000000000"
        words = "load the employee salaries" if named == "title" else "load the employee salaries from {id}"
        offers = finder == "offers it"
        hers_seen = _his_build_on(client, alice, alice_token, bob, monkeypatch, goal=words.format(id=hers),
                                  dataset_id=hers, subject="employee salaries", offers=offers)
        nowhere_seen = _his_build_on(client, alice, alice_token, bob, monkeypatch,
                                     goal=words.format(id=nowhere).replace("employee salaries", "fruit prices"),
                                     dataset_id=nowhere, subject="fruit prices", offers=offers)
        assert hers_seen["requests"] == ([], []), hers_seen["requests"]
        assert hers_seen["calls"] == nowhere_seen["calls"], (hers_seen["calls"], nowhere_seen["calls"])
        assert hers_seen["record"] == nowhere_seen["record"], (hers_seen["record"], nowhere_seen["record"])
        assert hers_seen["build"] == nowhere_seen["build"], (hers_seen["build"], nowhere_seen["build"])
        assert hers_seen["ledger"] == nowhere_seen["ledger"]
        assert hers_seen["said"] == nowhere_seen["said"], (hers_seen["said"], nowhere_seen["said"])
        assert hers_seen["cards"] == nowhere_seen["cards"], (hers_seen["cards"], nowhere_seen["cards"])
        assert not any("Employee salaries" in said for said in hers_seen["said"]), hers_seen["said"]

    def test_his_build_asks_only_for_what_each_loaders_code_reads(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The review's finding 2: the dataflow's task named a dataset of
        hers, and every loader of his build waited for it. Each loader asks
        only for what its own code reads: one a dataset Curio ships, the
        other one of his own."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Employee salaries")
        his = _a_dataset(bob, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch, plan=TWO_LOADERS, discover_replies=[NOTHING_FOUND],
                     dl_replies=[_reads(SHIPPED), _reads(his)])
        access.add_editor(alice, h.pid, "bob")
        ids = h.ref_ids()
        _bob_changes(h, bob, task=f"compare the parks and the schools with {hers}")
        _bob_changes(h, bob, ids["parks"], goal=f"load the parks from {SHIPPED}")
        _bob_changes(h, bob, ids["schools"], goal=f"load the schools from {his}")
        h.token = BOB_TOKEN
        h.simulate("auto")
        assert sorted((r["datasetId"], r["nodeIds"]) for r in _requests_of(client, h, alice_token)) == sorted(
            [(SHIPPED, [ids["parks"]]), (his, [ids["schools"]])])


# ── An editor's build asks the owner, and waits for her review ───────────────


class TestAnEditorsBuildWaitsForTheOwner:
    """On main, an invited editor's agents built a loader on a dataset of his
    own: it validated in his runs, and the owner's runs of it failed, since
    her store does not hold his dataset and the dataflow does not list it.
    His build asks her to add it, the request naming the loader, and the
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
        _ask_in(h, h.node_builder_attachment_id(), BOB_TOKEN, f"Load the library branches, {dataset_id}.")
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

    def test_his_chats_write_that_raises_once_her_request_is_filed_ends_the_turn_and_asks_her_once(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """His chat's write files her request (``editor_requests.ask``)
        before the loader's wait is written on its Dataset Finder's record. A
        raise between the two (``loader_datasets._finder_of``) leaves the
        request in her review: the turn ends with "agent run failed", as it
        always did, the model is asked once though every round asks for the
        write, the loader is not written, and her review holds the request
        once."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        dataset_id = _a_dataset(bob, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        builder = h.node_builder_attachment_id()
        calls = _scripted(monkeypatch, [_a_write(h.load, _reads(dataset_id))])

        def _finder_of(*args, **kwargs):
            raise RuntimeError("the loader's Dataset Finder met a bug")

        monkeypatch.setattr("utk_curio.backend.app.agents.application.loader_datasets._finder_of", _finder_of)
        ran = h.client.post(
            f"/api/agents/projects/{h.pid}/attachments/{builder}/run",
            json={"message": f"Load the library branches, {dataset_id}."}, headers=_auth(BOB_TOKEN),
        )
        assert ran.status_code == 502, ran.get_data(as_text=True)
        assert ran.get_json()["error"].startswith("agent run failed"), ran.get_json()
        assert len(calls) == 1, len(calls)
        assert h.node_content(h.load) == ""
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"]) == (dataset_id, [h.load]), request

    def test_his_chats_create_of_a_loader_asks_her_and_creates_nothing(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """``_mint_node_create``'s editor branch: a new loader his Dataflow
        Builder's chat creates on a dataset of his is not created. It asks her
        for the dataset, naming no node yet, and the model is told so, which
        is no refusal to create it again."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        dataset_id = _a_dataset(bob, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        calls = _scripted(monkeypatch, [_a_create(_reads(dataset_id)), "It waits for Alice."])
        _ask_in(h, h.att, BOB_TOKEN, f"Add a loader of the library branches, {dataset_id}.")
        assert _created_loaders(h) == [], _created_loaders(h)
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"]) == (dataset_id, []), request
        execution = h.session_turns(h.att)[-1]["execution"]
        assert [(c["tool"], c["status"]) for c in execution["toolCalls"]] == [("node.create", "proposed")]
        assert len(calls) == 2, len(calls)

    def test_a_newer_dataset_in_its_widget_ends_his_wait(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The review's finding 4: while his request waited, the loader waited
        whatever the node held since. His pick of a dataset of his own waits
        for her review; a dataset he puts in its Data widget after the pick
        ends the wait, as it ends a pick's on main (``held_while_waiting``),
        and the next build reads it."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        his = _a_dataset(bob, "Library branches")
        listed = _a_dataset(alice, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch,
                     discover_replies=[_catalog_candidates((his, "Library branches", 90))],
                     dl_replies=[_reads(listed)])
        access.add_editor(alice, h.pid, "bob")
        h.token = BOB_TOKEN
        h.simulate("auto")
        picked = _select(h, h.finder_attachment_id(), [{"lane": "catalog", "key": his}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert _plan_session(h)["nodeStates"]["load"] == "awaiting-install"
        _her_add_to_project(client, h, alice_token, listed)
        node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == h.load)
        widget = {"type": "dataset", "name": "data", "value": listed}
        _bob_changes(h, bob, h.load, metadata={**(node.get("metadata") or {}), "widgets": [widget]})
        built = len(h.dl_calls)
        h.simulate("auto")
        assert len(h.dl_calls) == built + 1, "the loader's build still waited for her review"
        assert _read_by_the_loader(h) == [listed], h.node_content(h.load)

    def test_her_dismiss_sticks_until_a_new_pick_or_a_changed_goal(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The review's finding 3: after her Dismiss the loader still waited,
        and his next build asked again. It leaves the wait saying she
        declined, its next build asks no one, and a changed goal asks anew."""
        h, _alice, alice_token, bob, his, done = _his_build_waits(client, db, user_and_token, monkeypatch)
        assert _paused_on(done) == ("paused", ["load"]), done
        [request] = _requests_of(client, h, alice_token)
        dismissed = client.delete(f"/api/dataflows/{h.pid}/datasets/requests/{request['proposalId']}",
                                  headers=_auth(alice_token))
        assert dismissed.status_code == 200, dismissed.get_data(as_text=True)
        assert _plan_session(h)["nodeStates"]["load"] == "created"
        assert dr.source_record(h.spec(), h.load).get("next") == DECLINED
        built, before = len(h.dl_calls), len(h.session_turns(h.att))
        h.simulate("auto")
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert _requests_of(client, h, alice_token) == []
        assert _new_turns(h, h.att, before) == [f"{DECLINED}."]
        assert _plan_session(h)["nodeStates"]["load"] == "failed"
        _bob_changes(h, bob, h.load, goal=f"load the ward offices from {his}")
        h.simulate("auto")
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [his]

    def test_a_loader_no_dataset_finder_holds_waits_with_no_model_call_while_she_reviews(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """``_left_unbuilt``: the loader's Dataset Finder was taken off it,
        and none can be attached (the Node Builder and the Dataflow Builder
        Curio ships each require one, so the attach is made to fail here).
        His row's Solve asks her and fails saying whom it waits for, nothing
        written, and the chat that asked says so once; while her review
        waits, his next one asks no model and says nothing more."""
        from utk_curio.backend.app.agents.application import loader_datasets

        h, _alice, alice_token, _bob, his = _a_loader_on(client, db, user_and_token, monkeypatch, whose="his")
        finder = h.finder_attachment_id()
        taken = client.delete(f"/api/agents/projects/{h.pid}/attachments/{finder}", headers=_auth(alice_token))
        assert taken.status_code == 200, taken.get_data(as_text=True)
        monkeypatch.setattr(loader_datasets, "_finder_of", lambda *args, **kwargs: None)
        h.token = BOB_TOKEN
        before = len(h.session_turns(h.att))
        done = h.validate("load")[-1][1]
        evidence = done.get("evidence") or {}
        assert (done.get("verdict"), evidence.get("kind")) == ("fail", "awaiting-owner"), done
        assert evidence.get("detail") == f"Library branches waits {HER_REVIEW.format(what='it')}", evidence
        assert h.node_content(h.load) == ""
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [his]
        first = _new_turns(h, h.att, before)
        built, again = len(h.dl_calls), len(h.session_turns(h.att))
        second = h.validate("load")[-1][1]
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert (second.get("verdict"), (second.get("evidence") or {}).get("kind")) == ("fail", "awaiting-owner")
        # The review's nit 10: a later build names his dataset by its title, as the first does.
        assert (second.get("evidence") or {}).get("detail") == f"Library branches waits {HER_REVIEW.format(what='it')}"
        assert len(_requests_of(client, h, alice_token)) == 1
        assert first == [_asked_in_the_chat("Library branches")], first
        assert _new_turns(h, h.att, again) == []

    @pytest.mark.parametrize("answer", ["waiting", "declined"])
    def test_a_comment_typed_into_his_loader_keeps_its_wait_and_her_dismiss(
        self, client, db, user_and_token, tmp_curio, monkeypatch, answer
    ):
        """The review's nit 7: a source of the node's own ends a wait as
        main's ``grounding._node_own_source`` reads one, code the gate grounds
        on a source or a dataset its widget holds since. A comment typed into
        the loader is neither, yet it ended his wait, and her Dismiss."""
        h, _alice, alice_token, bob, _his, _done = _his_build_waits(client, db, user_and_token, monkeypatch)
        if answer == "declined":
            [request] = _requests_of(client, h, alice_token)
            dismissed = client.delete(f"/api/dataflows/{h.pid}/datasets/requests/{request['proposalId']}",
                                      headers=_auth(alice_token))
            assert dismissed.status_code == 200, dismissed.get_data(as_text=True)
        _bob_changes(h, bob, h.load, content="# the city's library branches\n")
        built = len(h.dl_calls)
        h.simulate("auto")
        assert len(h.dl_calls) == built, h.dl_calls[built:]

    def test_her_dismiss_declines_only_the_loaders_waiting_on_that_request(self):
        """The review's nit 8: two editors' own copies of one dataset make two
        requests for its id, and her Dismiss of one declined every loader
        waiting on the id. Only the loaders waiting on the request she
        dismissed are declined."""
        def finder(attachment_id: str, node_id: str, request_id: str) -> dict:
            return {"attachmentId": attachment_id, "target": {"kind": "node", "targetId": node_id},
                    dr.RECORD_KEY: {"status": dr.STATE_AWAITING_INSTALL, "picks": [
                        {"lane": "catalog", "datasetId": "x", "name": "Library branches", "installed": False,
                         "awaitsOwner": True, "requestId": request_id}]}}

        spec = {"dataflow": {
            "nodes": [{"id": "n1", "type": DL, "content": ""}, {"id": "n2", "type": DL, "content": ""}], "edges": [],
            "agentAttachments": [finder("f1", "n1", "bobs"), finder("f2", "n2", "carols")],
        }}
        assert dr.mark_declined(spec, {"datasetId": "x", "proposalId": "bobs"}, owner="Alice") == ["f1"]
        assert spec["dataflow"]["agentAttachments"][1][dr.RECORD_KEY]["status"] == dr.STATE_AWAITING_INSTALL

    def test_his_ask_keeps_the_picks_and_the_card_the_record_held(self):
        """The review's nit: the ask replaced the Dataset Finder's record with
        the picks it asked for, so a loader whose pick of a listed dataset
        resolved it, and whose code reads one of his too, lost its pick and
        the card it was made on."""
        spec = {"dataflow": {
            "nodes": [{"id": "n1", "type": DL, "content": ""}], "edges": [],
            "agentAttachments": [{
                "attachmentId": "f1", "target": {"kind": "node", "targetId": "n1"},
                dr.RECORD_KEY: {"status": dr.STATE_RESOLVED, "pickedFrom": "card-1", "discoveryId": "card-1",
                                "picks": [{"lane": "catalog", "datasetId": "a", "installed": True}]},
            }],
        }}
        asked = {"lane": "catalog", "datasetId": "b", "installed": False, "awaitsOwner": True}
        state = dr.record_asked(spec, "f1", [asked])
        assert state is not None, spec
        assert ([p["datasetId"] for p in state["picks"]], state["pickedFrom"], state["status"]) == (
            ["a", "b"], "card-1", dr.STATE_AWAITING_INSTALL), state


# ── What an editor's wait says ───────────────────────────────────────────────


class TestAnEditorsWaitSaysWhoseReviewItIs:
    """Only the owner applies an invited editor's request. On the head
    before these tests, the pause said the loader "waits for the install of
    the dataset picked for it", though nothing was picked; Solve this node
    told Bob to "Install it from the Data Catalog", which he cannot do; and no
    chat said a request was filed. Each names her review and where she gives
    it, and the chat that asked says once that Curio asked her."""

    def test_his_builds_pause_names_her_review_and_the_chat_that_asked_says_she_was_asked(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice, _token, _bob, _dataset_id = _a_loader_on(client, db, user_and_token, monkeypatch, whose="his")
        h.token = BOB_TOKEN
        before = len(h.session_turns(h.att))
        done = h.simulate("auto")[-1][1]
        assert _paused_on(done) == ("paused", ["load"]), done
        message = done["reason"]["message"]
        assert message == f"Load boundaries waits {HER_REVIEW.format(what='its dataset')}", message
        said = _new_turns(h, h.att, before)
        assert said == [_asked_in_the_chat("Library branches")], said
        # Resume before her review asks her for nothing again, and says nothing more.
        again = len(h.session_turns(h.att))
        assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
        assert _new_turns(h, h.att, again) == []

    def test_his_solve_this_node_after_it_names_her_review_never_to_install_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Its row is told whose review it is, which the row says
        (``NodeSolveRow``)."""
        h, *_rest, done = _his_build_waits(client, db, user_and_token, monkeypatch)
        assert _paused_on(done) == ("paused", ["load"]), done
        solved = _solve_this_node(h, h.node_builder_attachment_id())
        assert (solved.get("verdict"), solved.get("sourceWait"), solved.get("reviewer")) == (
            "awaiting-source", "review", "Alice"), solved
        said = h.session_turns(h.node_builder_attachment_id())[-1].get("text")
        assert said == (
            f"Awaiting the source of 'Load boundaries': Library branches waits {HER_REVIEW.format(what='it')}. "
            "Solve this node again once it is added. Nothing was generated or written."), said

    def test_his_solve_this_node_that_asks_her_says_so_once_in_its_chat(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice, alice_token, _bob, dataset_id = _a_loader_on(client, db, user_and_token, monkeypatch, whose="his")
        h.token = BOB_TOKEN
        chat = h.node_builder_attachment_id()
        before = len(h.session_turns(chat))
        solved = _solve_this_node(h, chat)
        assert (solved.get("verdict"), solved.get("sourceWait"), solved.get("reviewer")) == (
            "awaiting-source", "review", "Alice"), solved
        said = _new_turns(h, chat, before)
        assert said[-1] == (f"Awaiting the source of 'Load boundaries': {_asked_in_the_chat('Library branches', 'it')[:-1]}. "
                            "Solve this node again once it is added. Nothing was written."), said
        assert sum("so Curio asked for" in str(text) for text in said) == 1, said
        assert [request["datasetId"] for request in _requests_of(client, h, alice_token)] == [dataset_id]


# ── A request that outlives its need ─────────────────────────────────────────


class TestHerOwnAddSettlesHisRequest:
    """When the owner adds the dataset herself, with Add to project, Add to
    all projects or her Apply of an install card, or her build adds a
    dataset Curio ships, an editor's request for it asks for what the
    dataflow lists: it leaves her review, as her Apply of it would. A
    dataset of her own store no build adds, so none settles a request."""

    def test_her_add_to_project_settles_his_request_and_ends_the_loaders_wait(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice, alice_token, _bob, _dataset_id = _a_loader_on(
            client, db, user_and_token, monkeypatch, whose="shipped", dataset=SHIPPED,
        )
        h.token = BOB_TOKEN
        assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
        assert [request["datasetId"] for request in _requests_of(client, h, alice_token)] == [SHIPPED]
        _her_add_to_project(client, h, alice_token, SHIPPED)
        assert _requests_of(client, h, alice_token) == []
        assert _requests_of(client, h, BOB_TOKEN) == []
        # The loader's wait ends as her Apply ends it: the pause stands, saying
        # its source was added, and its Resume builds it.
        assert _plan_session(h)["nodeStates"]["load"] == "created"
        said = _resume_said(_listed(h, BOB_TOKEN)[h.att])
        assert said == "the source of Load boundaries was added: press Resume to build it", said

    @pytest.mark.parametrize("add", ["all projects", "install card"])
    def test_her_add_to_all_projects_or_her_install_cards_apply_settles_his_request_too(
        self, client, db, user_and_token, tmp_curio, monkeypatch, add
    ):
        """Both are adds of her own, as Add to project is
        (``owner_operations.install``, ``apply._apply_dataset_install``)."""
        h, _alice, alice_token, _bob, _dataset_id = _a_loader_on(
            client, db, user_and_token, monkeypatch, whose="shipped", dataset=SHIPPED,
        )
        h.token = BOB_TOKEN
        assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
        assert [request["datasetId"] for request in _requests_of(client, h, alice_token)] == [SHIPPED]
        her_add = _her_add_to_all_projects if add == "all projects" else _her_install_card_applied
        her_add(client, h, alice_token, SHIPPED)
        assert SHIPPED in _held_by_the_dataflow(h)
        assert _requests_of(client, h, alice_token) == []
        assert _requests_of(client, h, BOB_TOKEN) == []
        assert _plan_session(h)["nodeStates"]["load"] == "created"
        said = _resume_said(_listed(h, BOB_TOKEN)[h.att])
        assert said == "the source of Load boundaries was added: press Resume to build it", said

    def test_a_request_two_editors_asked_for_is_hers_to_apply_while_either_still_edits(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The review's nit 8: a request keeps every editor who asked for it,
        and her Apply of it goes on while any of them still edits. On the
        head before, Carol's ask of what Bob had asked for was not kept, and
        once Bob no longer edited, her Apply was refused."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        _account(db, "carol", "Carol", CAROL_TOKEN)
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        access.add_editor(alice, h.pid, "carol")
        for token in (BOB_TOKEN, CAROL_TOKEN):
            asked = client.post(f"/api/dataflows/{h.pid}/datasets/requests", json={"datasetId": SHIPPED, "add": True},
                                headers=_auth(token))
            assert asked.status_code in (200, 201), asked.get_data(as_text=True)
        [request] = _requests_of(client, h, alice_token)
        access.remove_editor(alice, h.pid, bob.id)
        applied = client.post(f"/api/dataflows/{h.pid}/datasets/requests/{request['proposalId']}/apply",
                              headers=_auth(alice_token))
        assert applied.status_code == 200, applied.get_data(as_text=True)
        assert SHIPPED in _held_by_the_dataflow(h)

    def test_her_builds_add_of_a_shipped_dataset_settles_his_request_for_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The boundary review's nit 9: her build adds a dataset Curio ships
        that its loader reads, which is not hers, so his request for the same
        dataset settles as her own add settles it, and his loader's wait
        ends. On the head before, his request stayed in her review."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        h = _Harness(client, alice, alice_token, monkeypatch, plan=TWO_LOADERS, discover_replies=[NOTHING_FOUND],
                     dl_replies=[_reads(SHIPPED)])
        access.add_editor(alice, h.pid, "bob")
        ids = h.ref_ids()
        _bob_changes(h, bob, ids["parks"], goal=f"load the parks from {SHIPPED}")
        _bob_changes(h, bob, ids["schools"], goal=f"load the schools from {SHIPPED}")
        h.token = BOB_TOKEN
        h.validate("parks")
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"]) == (SHIPPED, [ids["parks"]]), request
        h.token = alice_token
        h.validate("schools")
        assert _read_by_the_loader(h, ids["schools"]) == [SHIPPED], h.node_content(ids["schools"])
        assert SHIPPED in _held_by_the_dataflow(h)
        assert _requests_of(client, h, alice_token) == []
        assert (dr.source_record(h.spec(), ids["parks"]) or {}).get("status") == dr.STATE_RESOLVED


# ── A plan's Solve ───────────────────────────────────────────────────────────


class TestAPlansSolveJoinsAsBuildAndValidateDoes:
    """The review's finding 6: the plan line's Solve (``batch.py``) built
    loaders past the rule: an editor's loader on his own dataset was written,
    and her dataset Curio ships never joined."""

    def test_his_plans_solve_asks_her_and_writes_nothing(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice, alice_token, _bob, his = _a_loader_on(client, db, user_and_token, monkeypatch, whose="his")
        h.token = BOB_TOKEN
        load = h.solve()["results"][h.load]
        assert load["status"] == "pending", load
        assert load["reason"] == (f"awaiting its source: Library branches waits {HER_REVIEW.format(what='it')}; "
                                  "Solve again once it is added"), load
        assert h.node_content(h.load) == ""
        assert [request["datasetId"] for request in _requests_of(client, h, alice_token)] == [his]

    def test_her_plans_solve_adds_a_shipped_dataset_its_loader_reads(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, *_rest = _a_loader_on(client, db, user_and_token, monkeypatch, whose="shipped", dataset=SHIPPED)
        load = h.solve()["results"][h.load]
        assert load["status"] == "solved", load
        assert SHIPPED in _held_by_the_dataflow(h)


# ── The resolver's boundary ──────────────────────────────────────────────────


class TestAnEditorsRunReadsNoUnlistedDatasetOfHers:
    """The fix is not in the resolver: an editor's runs read, of the owner's
    datasets, only those the dataflow lists, so he never runs a private
    dataset of hers by typing its id. Her Apply, or her own Add to project,
    is what adds one."""

    def test_her_unlisted_dataset_does_not_resolve_in_his_runs(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice, _token, bob, dataset_id = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers")
        assert _resolves(bob, h.pid, [dataset_id]) == {}
        assert sorted(_resolves(alice, h.pid, [dataset_id])) == [dataset_id]

    def test_nor_after_his_build_names_it(self, client, db, user_and_token, tmp_curio, monkeypatch):
        h, _alice, _token, bob, dataset_id = _a_loader_on(
            client, db, user_and_token, monkeypatch, whose="hers", discover_replies=[NOTHING_FOUND],
        )
        h.token = BOB_TOKEN
        h.simulate("auto")
        assert _resolves(bob, h.pid, [dataset_id]) == {}
        assert dataset_id not in _held_by_the_dataflow(h)


# ── The final boundary review: what her record lists ─────────────────────────


class TestHerRecordListsOnlyWhatHerDataflowStillHolds:
    """The final review's finding 1: her record outlived an editor's Remove
    from project. His Remove writes as him, which leaves her record as it
    was, so every reader of it still listed the dataset: his pick of it on
    her card was marked added with no request, his loader was built on it
    and his runs failed, and his Add to project answered that the dataflow
    lists it, where main answered not found. What her record lists counts
    only while the dataflow's refs still name its folder."""

    def _his_remove_of_hers(self, client, db, user_and_token, monkeypatch):
        """Her build's card offers her dataset, she adds it to the dataflow,
        invites Bob, and Bob removes it from the dataflow. Returns the
        harness, acting as Bob, her token, bob and her dataset."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch,
                     discover_replies=[_catalog_candidates((hers, "Library branches", 90))], dl_replies=[_reads(hers)])
        h.simulate("auto")
        _her_add_to_project(client, h, alice_token, hers)
        access.add_editor(alice, h.pid, "bob")
        removed = _his_remove(client, h, hers)
        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert hers not in _held_by_the_dataflow(h)
        h.token = BOB_TOKEN
        return h, alice_token, bob, hers

    def test_after_his_remove_his_pick_of_her_dataset_asks_her(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice_token, _bob, hers = self._his_remove_of_hers(client, db, user_and_token, monkeypatch)
        picked = _select(h, h.finder_attachment_id(), [{"lane": "catalog", "key": hers}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
        record = dr.source_record(h.spec(), h.load) or {}
        assert record.get("status") == dr.STATE_AWAITING_INSTALL, record
        assert not [p for p in record.get("picks") or [] if p.get("installed")], record

    def test_after_his_remove_his_add_to_project_of_it_is_not_found_as_on_main(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice_token, _bob, hers = self._his_remove_of_hers(client, db, user_and_token, monkeypatch)
        asked = _his_add_to_project(client, h, hers)
        assert asked.status_code == 404, asked.get_data(as_text=True)
        assert _requests_of(client, h, alice_token) == []

    def test_after_his_remove_her_add_and_her_own_remove_still_list_and_unlist_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice_token, bob, hers = self._his_remove_of_hers(client, db, user_and_token, monkeypatch)
        _her_add_to_project(client, h, alice_token, hers)
        assert sorted(_resolves(bob, h.pid, [hers])) == [hers]
        removed = h.client.delete(f"/api/dataflows/{h.pid}/datasets/{hers}", headers=_auth(alice_token))
        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert _resolves(bob, h.pid, [hers]) == {}
        assert _his_add_to_project(client, h, hers).status_code == 404

    def test_her_rewrite_of_a_ref_bob_wrote_puts_nothing_of_hers_on_her_record(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The final review's finding 8, from before this step, which made
        her record the allowlist: Bob wrote a ref pairing an id with the
        folder of a dataset of hers the dataflow does not list, and her
        Unpublish of that id rewrote the ref in place, keeping its folder
        (``mutations.clearing_published``). As her change, it put the folder
        on her record, and his Play read her dataset under his id. Only her
        own adds put a folder on her record now."""
        from utk_curio.backend.app.collaboration import owner_uses
        from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
        from utk_curio.backend.app.datasets.application.mutations import clearing_published
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        assert _requests_of(client, h, alice_token) == []
        folder, published = _folder_of(alice, hers), "imported.p00000000000"
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, bob, datasets=[*refs, {"datasetId": published, "dirName": folder, "origin": "hub",
                                               "publishedToHub": True}])
        # Her Unpublish's write of each dataflow of hers (``owner_operations.clear_published``).
        DatasetCatalogService(alice).installed.mutate_refs(h.pid, clearing_published(published))
        assert [r.get("publishedToHub") for r in h.spec()["dataflow"]["datasets"] if r.get("dirName") == folder] == [
            False]
        assert not owner_uses.recorded(h.ukey, h.pid).dataset(folder)
        assert _resolves(bob, h.pid, [published, hers]) == {}


class TestHisBuildReadsALayerGroupAsHisRunsDo:
    """The final review's finding 2: his build stopped a layer group she
    imported and listed, reading its layers in his store alone, where his
    runs read the layers the dataflow lists of hers (``listing.py``'s
    ``members_of``). A group's layers are what he can see now: those the
    dataflow lists of hers, his own and those Curio ships, never a layer of
    hers it does not list, which would tell him the group has more."""

    def _his_build_on_her_group(self, client, db, user_and_token, monkeypatch, *, lists):
        """Her group of two layers, of which her dataflow lists *lists* (the
        group, or its first layer), and Bob's Build & validate of the loader
        whose goal names the group. Returns the harness, her token, the
        group's layers and his build's done payload."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        group = "gpkg.transitlayers"
        layers = _a_layer_group(alice, group)
        h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the transit layers from {group}",
                     dl_replies=[_reads(group)])
        _her_add_to_project(client, h, alice_token, group if lists == "the group" else layers[0])
        access.add_editor(alice, h.pid, "bob")
        h.token = BOB_TOKEN
        return h, alice_token, layers, h.simulate("auto")[-1][1]

    def test_his_build_on_her_listed_group_reads_its_layers(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, alice_token, layers, done = self._his_build_on_her_group(client, db, user_and_token, monkeypatch,
                                                                    lists="the group")
        assert done.get("status") == "completed", done
        assert _read_by_the_loader(h) == ["gpkg.transitlayers"], h.node_content(h.load)
        assert all(_ran(h, layer) for layer in layers), h.exec_payloads
        assert _requests_of(client, h, alice_token) == []

    def test_his_build_on_a_group_she_listed_in_part_reads_only_what_she_listed(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """A layer of hers the dataflow does not list is neither read nor
        told of: his build runs on the layer she listed, as his runs read
        the group, and asks her nothing."""
        h, alice_token, (listed, unlisted), done = self._his_build_on_her_group(
            client, db, user_and_token, monkeypatch, lists="a layer")
        assert done.get("status") == "completed", done
        assert _ran(h, listed) and not _ran(h, unlisted), h.exec_payloads
        assert _requests_of(client, h, alice_token) == []
        said = [turn.get("text") or "" for card in (h.att, h.node_builder_attachment_id(), h.finder_attachment_id())
                if card for turn in h.session_turns(card)]
        assert not any(unlisted in text or "Transit (routes)" in text for text in said), said


# ── The final boundary review: what waits for her review ────────────────────


class TestAWaitForHerReviewAsksNoModel:
    """The final review's findings 3 and 4: her ask merged into his request
    outlived the last editor, and a wait no Dataset Finder held cost a
    generation round before each build's check stopped it again."""

    def test_her_ask_merged_into_his_request_goes_with_the_last_editor(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Bob picked her dataset on her loader's card, which asked her for
        it; then her build of the node it feeds, whose code reads it, asked
        her too, the same request. Once she takes Bob off the dataflow no
        one but her reads its runs: her node waits no more, as her build's
        own request goes (``drop_her_builds``), and his loader's wait stays,
        as on main."""
        from utk_curio.backend.app.projects import access

        h, alice_token, bob, hers, loader = _her_card_on_his_pick(client, db, user_and_token, monkeypatch)
        h.token = alice_token
        _bob_changes(h, h.user, loader, content=_reads(SHIPPED))
        _the_builder_writes(h, monkeypatch, h.stats, _reads(hers))
        h.validate("stats")
        [request] = _requests_of(client, h, alice_token)
        assert sorted(request["nodeIds"]) == sorted([loader, h.stats]), request
        assert not _ran(h, hers), h.exec_payloads
        access.remove_editor(h.user, h.pid, bob.id)
        [request] = _requests_of(client, h, alice_token)
        assert request["nodeIds"] == [loader], request
        since = len(h.exec_payloads)
        h.validate("stats")
        assert _ran(h, hers, since), h.exec_payloads[since:]

    def test_a_node_whose_slice_reads_what_she_was_asked_for_asks_no_model_again(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Her loader of her own dataset, built before she invited Bob, feeds
        the node her Solve builds: the first Solve asks her for the dataset,
        the request naming the loader. While she has not answered, the next
        Solve of the node asks its builder nothing."""
        from utk_curio.backend.app.projects import access

        h, alice, alice_token, _bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers",
                                                         invite=False)
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        access.add_editor(alice, h.pid, "bob")
        h.validate("stats")
        assert [(r["datasetId"], r["nodeIds"]) for r in _requests_of(client, h, alice_token)] == [(hers, [h.load])]
        asked, since = _builder_calls(h, h.stats), len(h.exec_payloads)
        h.validate("stats")
        assert _builder_calls(h, h.stats) == asked, h.model_calls[-1:]
        assert not _ran(h, hers, since), h.exec_payloads[since:]
        assert [(r["datasetId"], r["nodeIds"]) for r in _requests_of(client, h, alice_token)] == [(hers, [h.load])]

    def test_her_chats_write_on_her_dataset_holds_its_loaders_wait_and_her_dismiss_sticks(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Her chat wrote a loader that reads a dataset of hers the dataflow
        does not list, which asked her for it; the loader's Dataset Finder,
        whose card waited for a pick, held no wait. Her row's Solve of the
        loader asked its builder again before the check stopped it; now the
        Finder holds the wait, the Solve asks no model, and once she
        dismisses the request the next Solve ends saying she declined it,
        asking her nothing again."""
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch,
                     discover_replies=[_catalog_candidates((SHIPPED, "Pedestrians by hour", 90))])
        assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
        access.add_editor(alice, h.pid, "bob")
        harness_model = providers.run_chat_turn
        _scripted(monkeypatch, [_a_write(h.load, _reads(hers)), "The loader reads the library branches."])
        _ask_in(h, h.node_builder_attachment_id(), alice_token, f"Load the library branches, {hers}.")
        monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", harness_model)
        assert _read_by_the_loader(h) == [hers], h.node_content(h.load)
        [request] = _requests_of(client, h, alice_token)
        built = len(h.dl_calls)
        h.validate("load")
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert (dr.source_record(h.spec(), h.load) or {}).get("status") == dr.STATE_AWAITING_INSTALL
        dismissed = client.delete(f"/api/dataflows/{h.pid}/datasets/requests/{request['proposalId']}",
                                  headers=_auth(alice_token))
        assert dismissed.status_code == 200, dismissed.get_data(as_text=True)
        h.validate("load")
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert ((dr.source_record(h.spec(), h.load) or {}).get("declined") or {}).get("datasetId") == hers
        assert _requests_of(client, h, alice_token) == []
        assert not _ran(h, hers), h.exec_payloads


# ── The review of round 5: what counts as Curio's ───────────────────────────


def _publishes(alice, monkeypatch, tmp_curio, dataset_id: str) -> None:
    """Alice publishes *dataset_id* to the shared Data Catalog, which every
    account reads: its copy there keeps its id and its layer group."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(tmp_curio / "shared-catalog"))
    DatasetCatalogService(alice).publish_dataset(dataset_id, {})


def _a_round(h, node: dict):
    """A build's round of *node* in the harness's dataflow, as
    ``VerifiedRounds`` hands the checks one: the candidate is the node's code."""
    from types import SimpleNamespace

    return SimpleNamespace(
        user_key=h.ukey, project_id=h.pid, node_id=node["id"], node=node, spec=h.spec(), candidate=node["content"],
        use_current=False, is_data_loading=True, rounds_used=1, rounds_trace=[], delegations=[], attempts=[],
        _round_codes=lambda: [node["content"]], _round_nodes=lambda: [(node, node["content"])],
    )


class TestWhatCountsAsCuriosIsWhatHerRunsReadFromIt:
    """The review of round 5's F1: a published layer keeps its group's id, so
    once she published one layer of a group of hers, the group counted as one
    Curio ships. Her build ran on every layer of it her store holds, and its
    add put them all in the dataflow. A group counts as Curio's only when each
    layer its run reads is listed or Curio's, and her build adds those layers
    alone; and a dataset her store holds is hers, published or not, since her
    runs read her store's copy first."""

    def test_her_build_on_her_group_with_one_layer_published_runs_none_of_it_and_adds_nothing(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        group = "gpkg.transitlayers"
        stops, routes = _a_layer_group(alice, group)
        _publishes(alice, monkeypatch, tmp_curio, stops)
        h = _Harness(client, alice, alice_token, monkeypatch, dl_replies=[_reads(group)])
        access.add_editor(alice, h.pid, "bob")
        _bob_changes(h, bob, h.load, goal=f"load the transit layers from {group}")
        h.simulate("auto")
        assert not _ran(h, routes) and not _ran(h, stops), h.exec_payloads
        assert not {stops, routes, group} & set(_held_by_the_dataflow(h)), _held_by_the_dataflow(h)

    def test_her_build_with_an_editor_on_a_dataset_of_hers_she_published_runs_nothing_and_asks_her(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """The review's lower-confidence case: her runs read her store's copy
        of a dataset she published, which may have changed since."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        _publishes(alice, monkeypatch, tmp_curio, hers)
        h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the library branches from {hers}",
                     dl_replies=[_reads(hers)])
        access.add_editor(alice, h.pid, "bob")
        h.simulate("auto")
        assert not _ran(h, hers), h.exec_payloads
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]

    def test_a_group_curio_ships_runs_and_joins_by_its_shipped_layers_alone(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Its add is each layer Curio ships, never the group, whose add puts
        in every layer of it the reader's listing holds."""
        from utk_curio.backend.app.agents.application import loader_datasets
        from utk_curio.backend.app.agents.application.proposals import acquire
        from utk_curio.backend.app.datasets.application import editor_requests as datasets_editor_requests
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        group = "gpkg.shippedlayers"
        shipped = datasets_editor_requests._shared_items
        monkeypatch.setattr(datasets_editor_requests, "_shared_items", lambda: [
            *shipped(), *({**item, "groupId": group} for item in shipped() if item.get("id") == SHIPPED)])
        added: list = []
        monkeypatch.setattr(acquire, "_add_to_the_dataflow",
                            lambda asker, project_id, rows: added.extend(row["datasetId"] for row in rows) or [])
        node = {"id": h.load, "type": DL, "content": _reads(group)}
        loop = _a_round(h, node)
        assert loader_datasets.before_the_run(loop, asker=alice, parent_coord="") is None
        loader_datasets.join_after_the_rounds(loop, {"verdict": "pass", "candidate": node["content"]}, asker=alice,
                                              parent_coord="")
        assert added == [SHIPPED], added

    def test_a_check_reads_the_shared_catalog_once(self, client, db, user_and_token, tmp_curio, monkeypatch):
        """The review's F8: each group's layers and each id read the whole
        shared catalog again."""
        from utk_curio.backend.app.agents.application import loader_datasets
        from utk_curio.backend.app.datasets.application import editor_requests as datasets_editor_requests
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        scans: list = []
        shipped = datasets_editor_requests._shared_items
        monkeypatch.setattr(datasets_editor_requests, "_shared_items", lambda: scans.append(1) or shipped())
        node = {"id": h.load, "type": DL,
                "content": f'a = curio_load_data("gpkg.onelayers")\nb = curio_load_data("gpkg.twolayers")\n'
                           f'c = curio_load_data("{SHIPPED}")\nreturn a'}
        loader_datasets.before_the_run(_a_round(h, node), asker=alice, parent_coord="")
        assert len(scans) == 1, len(scans)


# ── The review of round 5: what her record holds ────────────────────────────


class TestHerRecordHoldsOnlyWhatHerOwnChangesNamed:
    """The review of round 5's F2, F3 and F4, two of them from before this
    step, which made her record the allowlist: a ref his tab put inside a
    nested list was never noted, so her next change named its folder anew; a
    ref whose stamp is no text failed her change after the doc had changed;
    and a second ref naming her folder under another id outlived her Remove."""

    def test_a_ref_his_tab_nests_in_the_datasets_list_never_joins_her_record(
        self, app, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from pycrdt import Array, Map

        from utk_curio.backend.app.collaboration import owner_uses
        from utk_curio.backend.app.projects import access
        from utk_curio.backend.tests.test_collaboration._ydoc_client import synced_tab

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        listed = _a_dataset(alice, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch)
        _her_add_to_project(client, h, alice_token, listed)
        access.add_editor(alice, h.pid, "bob")
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        folder = _folder_of(alice, hers)
        tab = synced_tab(app, BOB_TOKEN, h.pid)

        def nested(doc):
            doc.get("dataflow", type=Map)["datasets"] = Array([dict(ref) for ref in refs])

        def inside(doc):
            doc.get("dataflow", type=Map)["datasets"].append({"datasetId": "imported.decoy", "dirName": folder})

        for change in (nested, inside):
            acks = tab.edit(change)
            assert acks and all(ack.get("ok") is True for ack in acks), acks
        nodes = list(h.spec()["dataflow"]["nodes"])
        _bob_changes(h, alice, nodes=[*nodes, {"id": "her-node", "type": CA, "content": ""}])
        assert not owner_uses.recorded(h.ukey, h.pid).dataset(folder)
        assert _resolves(bob, h.pid, ["imported.decoy", hers]) == {}

    def test_a_change_nested_in_its_lockfile_or_in_a_nodes_models_is_noted(self, tmp_curio):
        """The same blind spot in the lockfile and a node's bound models,
        deeper than the keys a change was noted by."""
        from types import SimpleNamespace

        from pycrdt import Array, Map

        from utk_curio.backend.app.collaboration import doc_mapping, owner_uses

        flow = {"name": "t", "edges": [], "datasets": [], "packages": [],
                "nodes": [{"id": "n1", "type": DL, "content": "", "metadata": {"modelRefs": []}}]}
        doc = doc_mapping.new_doc()
        doc_mapping.dataflow_to_doc(flow, doc, doc_id="d")
        entry = SimpleNamespace(doc=doc, project_id="p", user_key="alice")
        owner_uses.watch(entry)
        fields = doc.get("dataflow", type=Map)
        node = doc.get("nodes", type=Map)["n1"]
        steps = [
            lambda: fields.__setitem__("packages", Array([])),
            lambda: fields["packages"].append("curio.other@1"),
            lambda: node.__setitem__(owner_uses._METADATA, Map({owner_uses._MODEL_REFS: Array([])})),
            lambda: node[owner_uses._METADATA][owner_uses._MODEL_REFS].append({"id": "model.curio.other"}),
        ]
        for at, step in enumerate(steps):
            entry.uses_touched = False
            with doc.transaction():
                step()
            assert entry.uses_touched, f"step {at} was not noted"

    def test_a_ref_whose_stamp_is_no_text_never_fails_her_change(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.collaboration import owner_uses
        from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
        from utk_curio.backend.app.datasets.application.mutations import clearing_published
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        listed = _a_dataset(alice, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch)
        _her_add_to_project(client, h, alice_token, listed)
        access.add_editor(alice, h.pid, "bob")
        folder = _folder_of(alice, listed)
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, bob, datasets=[*refs, {"datasetId": "imported.decoy", "dirName": folder,
                                               "installedAt": {"any": "object"}}])
        # Her Unpublish's write of the dataflow, which rewrites her ref in place.
        DatasetCatalogService(alice).installed.mutate_refs(h.pid, clearing_published(listed))
        assert owner_uses.recorded(h.ukey, h.pid).dataset(folder)
        assert sorted(_resolves(bob, h.pid, [listed])) == [listed]

    def test_her_remove_takes_off_every_ref_naming_its_folder(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        _her_add_to_project(client, h, alice_token, hers)
        access.add_editor(alice, h.pid, "bob")
        folder = _folder_of(alice, hers)
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, bob, datasets=[*refs, {"datasetId": "imported.decoy", "dirName": folder}])
        removed = client.delete(f"/api/dataflows/{h.pid}/datasets/{hers}", headers=_auth(alice_token))
        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert [r for r in h.spec()["dataflow"].get("datasets") or [] if r.get("dirName") == folder] == []
        assert _resolves(bob, h.pid, [hers, "imported.decoy"]) == {}
        listing = client.get(f"/api/datasets/catalog?dataflowId={h.pid}", headers=_auth(alice_token))
        assert listing.status_code == 200, listing.get_data(as_text=True)[:300]
        # Her own upload, which no other dataflow uses, leaves her drawer and her store with her Remove, as on main.
        assert hers not in {i["id"] for i in listing.get_json()["items"]}, listing.get_json()["items"]
        from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

        assert not dataset_dir(h.ukey, folder).exists()

    def test_a_ref_pairing_her_folder_with_another_id_lists_nothing_of_hers(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """A ref counts toward her record only when its id is the one her
        store gives its folder: his ref pairing another id with the folder
        of a dataset she listed lets his runs read nothing under that id."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        _her_add_to_project(client, h, alice_token, hers)
        access.add_editor(alice, h.pid, "bob")
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, bob, datasets=[*refs, {"datasetId": "imported.decoy", "dirName": _folder_of(alice, hers)}])
        assert _resolves(bob, h.pid, ["imported.decoy"]) == {}
        assert sorted(_resolves(bob, h.pid, [hers])) == [hers]


# ── The review of round 5: what a wait for her review says ─────────────────


class TestAWaitForHerReviewSaysSo:
    """The review of round 5's F5 and F6: a plan's pause on a node that waits
    for her review said "validation failed" and pointed at attempts no round
    ran, and his build held on what her build asked her for pointed him at a
    drawer that does not list it."""

    def test_her_plans_pause_on_a_node_waiting_for_her_review_says_so(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch,
                     discover_replies=[_catalog_candidates((SHIPPED, "Pedestrians by hour", 90))])
        assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
        access.add_editor(alice, h.pid, "bob")
        harness_model = providers.run_chat_turn
        _scripted(monkeypatch, [_a_write(h.load, _reads(hers)), "The loader reads the library branches."])
        _ask_in(h, h.node_builder_attachment_id(), alice_token, f"Load the library branches, {hers}.")
        monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", harness_model)
        done = h.simulate("auto")[-1][1]
        reason = done.get("reason") or {}
        assert (done.get("status"), reason.get("ref")) == ("paused", "stats"), done
        assert reason.get("message") == (f"{hers} waits {HER_REVIEW.format(what='it')}, so nothing ran or was "
                                         "written: once her Apply adds it, continue to build the node"), reason

    def test_his_build_held_on_what_her_build_asked_names_her_review_and_no_drawer(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.projects import access

        h, alice, alice_token, _bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers",
                                                         invite=False)
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        access.add_editor(alice, h.pid, "bob")
        h.validate("stats")
        assert [(r["datasetId"], r["nodeIds"], r.get("herBuild")) for r in _requests_of(client, h, alice_token)] == [
            (hers, [h.load], True)]
        h.token = BOB_TOKEN
        asked = _builder_calls(h, h.stats)
        done = h.validate("stats")[-1][1]
        assert _builder_calls(h, h.stats) == asked, h.model_calls[-1:]
        detail = (done.get("evidence") or {}).get("detail")
        assert detail == f"{hers} waits for Alice, who owns this dataflow, to add it", done


# ── The review of round 5: the waits round 5 left untested ──────────────────


class TestTheWaitsOfAJoinedRequestAndAMissingFinder:
    """The review of round 5's F7: what no test ran."""

    def test_at_the_last_editor_her_loaders_wait_on_his_request_ends_and_his_stays(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Bob picked her dataset on her first loader's card; her build of the
        second, whose code she typed to read it, asked her too, the same
        request, and its Dataset Finder holds the wait. Once she takes Bob
        off the dataflow her loader's wait ends (``release_awaited``'s
        *nodes*), and his loader's wait stays, as on main."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch, plan=TWO_LOADERS,
                     discover_replies=[_catalog_candidates((hers, "Library branches", 90))], dl_replies=[_reads(hers)])
        h.simulate("auto")
        access.add_editor(alice, h.pid, "bob")
        parks, schools = h.ref_ids()["parks"], h.ref_ids()["schools"]
        h.token = BOB_TOKEN
        picked = _select(h, h.finder_attachment_id(parks), [{"lane": "catalog", "key": hers}])
        assert picked.status_code == 200, picked.get_data(as_text=True)
        h.token = alice_token
        _bob_changes(h, alice, schools, content=_reads(hers))
        h.validate("schools")
        [request] = _requests_of(client, h, alice_token)
        assert sorted(request["nodeIds"]) == sorted([parks, schools]), request
        assert (dr.source_record(h.spec(), schools) or {}).get("status") == dr.STATE_AWAITING_INSTALL
        access.remove_editor(alice, h.pid, bob.id)
        assert (dr.source_record(h.spec(), schools) or {}).get("status") == dr.STATE_RESOLVED
        assert (dr.source_record(h.spec(), parks) or {}).get("status") == dr.STATE_AWAITING_INSTALL

    def test_her_chats_write_with_no_finder_to_hold_its_wait_holds_it_by_the_request(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.agents.application import loader_datasets
        from utk_curio.backend.app.agents.infrastructure import providers
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        monkeypatch.setattr(loader_datasets, "_finder_of", lambda *args, **kwargs: None)
        harness_model = providers.run_chat_turn
        _scripted(monkeypatch, [_a_write(h.load, _reads(hers)), "The loader reads the library branches."])
        _ask_in(h, h.node_builder_attachment_id(), alice_token, f"Load the library branches, {hers}.")
        monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", harness_model)
        assert _read_by_the_loader(h) == [hers], h.node_content(h.load)
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"], request.get("herBuild")) == (hers, [h.load], True)
        built = len(h.dl_calls)
        h.validate("load")
        assert len(h.dl_calls) == built, h.dl_calls[built:]
        assert not _ran(h, hers), h.exec_payloads


# ── The review of round 6 ────────────────────────────────────────────────────


def _the_stats_builder_reads(h, monkeypatch, dataset_id: str) -> list:
    """The Stats node's builder writes code reading *dataset_id*: the frames
    it was asked, filled as it is asked."""
    from utk_curio.backend.app.agents.infrastructure import providers

    scripted = providers.run_chat_turn
    asked: list = []

    def _run(config, messages, **kwargs):
        frame = (messages[-1].get("content") if messages else "") or ""
        if "[delegated task" in frame and "discoveryReplyContract" not in frame and f'"nodeId": "{h.stats}"' in frame:
            asked.append(frame)
            return _reads(dataset_id)
        return scripted(config, messages, **kwargs)

    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", _run)
    return asked


def _her_stats_build_asked_her(client, db, user_and_token, monkeypatch, setup=None):
    """Her plan built a loader of a dataset Curio ships and its Stats node;
    with Bob invited, her row's Solve of Stats wrote code reading a dataset of
    hers the dataflow does not list, which asked her for it, the request
    naming Stats. *setup*, given, is called with the harness and her dataset
    just before that Solve. Returns the harness, acting as Alice, her token,
    her dataset and the frames Stats' builder was asked."""
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    _account(db, "bob", "Bob", BOB_TOKEN)
    hers = _a_dataset(alice, "Library branches")
    h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the pedestrians from {SHIPPED}",
                 dl_replies=[_reads(SHIPPED)])
    assert h.simulate("auto")[-1][1].get("status") == "completed"
    access.add_editor(alice, h.pid, "bob")
    if setup is not None:
        setup(h, hers)
    asked = _the_stats_builder_reads(h, monkeypatch, hers)
    h.validate("stats")
    assert [(r["datasetId"], r["nodeIds"]) for r in _requests_of(client, h, alice_token)] == [(hers, [h.stats])]
    return h, alice_token, hers, asked


class TestARemoveAndAWaitHoldOnlyWhatTheyName:
    """The round 6 review's F2, F3 and F5. Her Remove of a dataset took a
    ref of his naming its id with another folder as the one removed: it
    deleted that folder, though another dataflow of hers used it, and took
    her ref to it off the dataflow. A node map's "id" key he set changed
    what the node names unnoted, so her next change put his package and
    model on her record. And a wait for her review held a node whatever its
    code read now, on a dataset the dataflow came to list, and on a request
    her Apply refuses."""

    @pytest.mark.parametrize("his_first", [True, False], ids=["his ref first", "hers first"])
    def test_her_remove_of_a_dataset_takes_off_only_its_own_folder(
        self, client, db, user_and_token, tmp_curio, monkeypatch, his_first
    ):
        from utk_curio.backend.app.collaboration import owner_uses
        from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers, kept = _a_dataset(alice, "Library branches"), _a_dataset(alice, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch)
        for dataset_id in (hers, kept):
            _her_add_to_project(client, h, alice_token, dataset_id)
        body = {"name": "q", "spec": {"dataflow": {"nodes": [], "edges": [], "packages": []}}, "outputs": []}
        other = client.post("/api/projects", json=body, headers=_auth(alice_token)).get_json()["id"]
        added = client.post(f"/api/dataflows/{other}/datasets/install", json={"datasetId": kept},
                            headers=_auth(alice_token))
        assert added.status_code == 200, added.get_data(as_text=True)
        access.add_editor(alice, h.pid, "bob")
        hers_folder, kept_folder = _folder_of(alice, hers), _folder_of(alice, kept)
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        forged = {"datasetId": hers, "dirName": kept_folder}
        _bob_changes(h, bob, datasets=[forged, *refs] if his_first else [*refs, forged])
        removed = client.delete(f"/api/dataflows/{h.pid}/datasets/{hers}", headers=_auth(alice_token))
        assert removed.status_code == 200, removed.get_data(as_text=True)
        left = [(r.get("datasetId"), r.get("dirName")) for r in h.spec()["dataflow"].get("datasets") or []]
        assert (kept, kept_folder) in left, left
        assert owner_uses.recorded(h.ukey, h.pid).dataset(kept_folder)
        assert dataset_dir(h.ukey, kept_folder).exists(), "the folder another dataflow of hers uses went"
        assert not dataset_dir(h.ukey, hers_folder).exists(), "her upload nothing uses stayed"

    def test_a_nodes_id_his_tab_sets_puts_nothing_of_hers_on_her_record(self, tmp_curio, monkeypatch):
        """A node map's "id" key is read as the node's id (``doc_mapping``'s
        ``_node_out``), by which a node names its package and models."""
        from types import SimpleNamespace

        from pycrdt import Doc, Map, Text

        from utk_curio.backend.app.collaboration import doc_mapping, owner_uses

        flow = {"name": "t", "edges": [], "datasets": [], "packages": [],
                "nodes": [{"id": "n1", "type": "PYTHON", "content": "x = 1"}]}
        server = doc_mapping.new_doc()
        doc_mapping.dataflow_to_doc(flow, server, doc_id="d")
        entry = SimpleNamespace(doc=server, project_id="p", user_key="alice")
        owner_uses.watch(entry)
        held = {"record": owner_uses.Record(owner_uses._items(owner_uses.entries(flow)))}

        def kept(user_key, project_id, before, after, *, by_owner, backfilled=()):
            held["record"] = owner_uses._recorded_after(held["record"], before, after, by_owner=by_owner,
                                                        backfilled=backfilled)

        monkeypatch.setattr(owner_uses, "changed", kept)

        def lands(tab, change, *, by_owner):
            with tab.transaction():
                change(tab)
            with server.transaction():
                server.apply_update(tab.get_update(server.get_state()))
            owner_uses.noted(entry, by_owner=by_owner)

        bob, alice = Doc(), Doc()
        bob.apply_update(server.get_update())
        lands(bob, lambda doc: doc.get("nodes", type=Map).__setitem__("his", Map({
            "type": doc_mapping.encode("alice.private/tool@1"), "content": Text(""),
            "metadata": Map({"modelRefs": doc_mapping.encode([{"id": "model.alice.weights"}])}),
        })), by_owner=False)
        lands(bob, lambda doc: doc.get("nodes", type=Map)["his"].__setitem__("id", doc_mapping.encode("renamed")),
              by_owner=False)
        alice.apply_update(server.get_update())
        lands(alice, lambda doc: doc.get("nodes", type=Map).__setitem__("n2", Map({
            "type": doc_mapping.encode("PYTHON"), "content": Text("y")})), by_owner=True)
        packages = {item for kind, item in held["record"].items if kind == owner_uses.PACKAGES}
        assert not {"alice.private@1", "model.alice.weights"} & packages, packages

    def test_a_node_whose_code_reads_another_dataset_now_is_held_no_more(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        h, _alice_token, _hers, asked = _her_stats_build_asked_her(client, db, user_and_token, monkeypatch)
        _bob_changes(h, h.user, h.stats, content=_reads(SHIPPED))
        before = len(asked)
        h.validate("stats")
        assert len(asked) == before + 1, "the request held a node whose code reads another dataset now"

    def test_her_own_ref_write_of_the_dataset_ends_the_hold(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Her tab's write of a ref to her dataset lists it, which settles no
        request: the node waits on what the dataflow lists no more."""
        h, alice_token, hers, asked = _her_stats_build_asked_her(client, db, user_and_token, monkeypatch)
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, h.user, datasets=[*refs, {"datasetId": hers, "dirName": _folder_of(h.user, hers),
                                                  "origin": "imported", "installedAt": "2026-11-29T00:00:00Z"}])
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [hers]
        before = len(asked)
        h.validate("stats")
        assert len(asked) == before + 1, "the request held a node on a dataset the dataflow lists"

    def test_a_request_her_apply_refuses_holds_no_build(self, client, db, user_and_token, tmp_curio, monkeypatch):
        """His build of Stats read a dataset of his own, which asked her for
        it, the request naming Stats. Once she takes him off the dataflow his
        request stands no more: her Apply of it refuses (409), and it holds
        no build of hers."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        his = _a_dataset(bob, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch, goal=f"load the pedestrians from {SHIPPED}",
                     dl_replies=[_reads(SHIPPED)])
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        access.add_editor(alice, h.pid, "bob")
        asked = _the_stats_builder_reads(h, monkeypatch, his)
        h.token = BOB_TOKEN
        h.validate("stats")
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"]) == (his, [h.stats]), request
        access.remove_editor(alice, h.pid, bob.id)
        h.token = alice_token
        before = len(asked)
        done = h.validate("stats")[-1][1]
        # Her build runs its rounds, each refused by the gate: his dataset is in no Data Catalog of hers.
        assert len(asked) > before, "a request her Apply refuses held her build"
        assert (done.get("evidence") or {}).get("kind") != "awaiting-owner", done
        applied = client.post(f"/api/dataflows/{h.pid}/datasets/requests/{request['proposalId']}/apply",
                              headers=_auth(alice_token))
        assert applied.status_code == 409, applied.get_data(as_text=True)

    @pytest.mark.parametrize("hers_is", ["a dataset she published", "a group with a layer published"])
    def test_a_store_whose_index_does_not_read_is_hers_all_the_same(
        self, client, db, user_and_token, tmp_curio, monkeypatch, hers_is
    ):
        """The round 6 review's F4: the index read answers nothing on any
        failure, as it answers an empty store, and her published dataset, or
        her group with a layer published, counted as Curio's. Her store is
        read from its manifests then, and her build asks her."""
        from utk_curio.backend.app.datasets.repositories import index as index_repo
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        if hers_is == "a dataset she published":
            named = _a_dataset(alice, "Library branches")
            layers = [named]
        else:
            named = "gpkg.transitlayers"
            layers = _a_layer_group(alice, named)
        _publishes(alice, monkeypatch, tmp_curio, layers[0])
        h = _Harness(client, alice, alice_token, monkeypatch, dl_replies=[_reads(named)])
        access.add_editor(alice, h.pid, "bob")
        _bob_changes(h, bob, h.load, goal=f"load the rows of {named}")

        def unreadable(user_key):
            raise RuntimeError("database is locked")

        monkeypatch.setattr(index_repo, "reconcile_and_rows", unreadable)
        h.simulate("auto")
        assert not any(_ran(h, layer) for layer in layers), h.exec_payloads
        assert [r["datasetId"] for r in _requests_of(client, h, alice_token)] == [named]


# ── The review of round 7 ────────────────────────────────────────────────────


class TestARemoveReadsEveryRefAndAWaitEndsWithWhatHeldIt:
    """The round 7 review's N1 to N3 and its departures a and b. A ref his
    tab wrote whose folder is no text failed every Remove of hers in the
    dataflow, and a legacy ref of a dataset ahead of hers left its folder in
    her store. A wait went on holding a node whose code changed since it
    asked, and let go of his own ask of a dataset Curio ships, which each
    build of his then asked her for again. Her Apply refused for an editor
    who left took his request with no word to the pick that waited on it."""

    @pytest.mark.parametrize("folder", [{"not": "text"}, ["not", "text"]], ids=["a map", "a list"])
    def test_her_remove_goes_on_beside_a_ref_whose_folder_is_no_text(
        self, client, db, user_and_token, tmp_curio, monkeypatch, folder
    ):
        """N1: the membership of such a folder raised in her Remove's own
        change of the refs, so every Remove of hers failed and changed
        nothing, and she could take no dataset away from him."""
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        _her_add_to_project(client, h, alice_token, hers)
        access.add_editor(alice, h.pid, "bob")
        junk = {"datasetId": "imported.junk", "dirName": folder}
        _bob_changes(h, bob, datasets=[*(h.spec()["dataflow"].get("datasets") or []), junk])
        assert junk in (h.spec()["dataflow"].get("datasets") or []), "the dataflow holds no such ref"
        removed = client.delete(f"/api/dataflows/{h.pid}/datasets/{hers}", headers=_auth(alice_token))
        assert removed.status_code == 200, removed.get_data(as_text=True)
        left = [r.get("datasetId") for r in h.spec()["dataflow"].get("datasets") or []]
        assert hers not in left and "imported.junk" in left, left

    def test_her_remove_takes_off_its_folder_behind_a_legacy_ref_of_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """N3: the ref taken as removed was the first ref of the dataset, so
        a legacy ref of it, with no folder, ahead of hers named no folder,
        and her upload nothing used stayed in her store."""
        from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

        alice, alice_token = user_and_token
        hers = _a_dataset(alice, "Library branches")
        h = _Harness(client, alice, alice_token, monkeypatch)
        _her_add_to_project(client, h, alice_token, hers)
        folder = _folder_of(alice, hers)
        refs = list(h.spec()["dataflow"].get("datasets") or [])
        _bob_changes(h, alice, datasets=[{"datasetId": hers, "origin": "imported"}, *refs])
        removed = client.delete(f"/api/dataflows/{h.pid}/datasets/{hers}", headers=_auth(alice_token))
        assert removed.status_code == 200, removed.get_data(as_text=True)
        assert hers not in [r.get("datasetId") for r in h.spec()["dataflow"].get("datasets") or []]
        assert not dataset_dir(h.ukey, folder).exists(), "her upload nothing uses stayed in her store"

    def test_a_node_whose_build_asked_her_asks_no_model_while_its_code_is_as_it_was(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """A guard of round 5's no model call: Stats' code, which its plan
        built, reads no dataset, and her Solve's code that read hers was not
        written. While her review waits and its code is as it was, its next
        Solve asks its builder nothing."""
        h, _alice_token, _hers, asked = _her_stats_build_asked_her(client, db, user_and_token, monkeypatch)
        stats = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == h.stats)
        assert str(stats.get("content") or "").strip() and not dataset_ids_in_code(stats["content"]), stats
        before = len(asked)
        h.validate("stats")
        assert len(asked) == before, "a wait for her review asked the builder again"

    def test_a_node_whose_code_changed_since_it_asked_to_read_nothing_is_held_no_more(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Departure a's residual: a node whose code reads nothing stayed
        held while a request named it, though its code changed since. Its
        next Solve asks its builder, whose code asks her again, and the node
        then waits with its new code."""
        h, _alice_token, _hers, asked = _her_stats_build_asked_her(client, db, user_and_token, monkeypatch)
        _bob_changes(h, h.user, h.stats, content="import pandas as pd\n\nreturn pd.DataFrame({'count': [1]})")
        before = len(asked)
        h.validate("stats")
        assert len(asked) == before + 1, "the request held a node whose code changed since it asked"
        again = len(asked)
        h.validate("stats")
        assert len(asked) == again, "a wait for her review asked the builder again"

    def test_his_own_ask_of_a_dataset_curio_ships_holds_his_loader_with_no_model_call(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """N2: his build of a loader of a dataset Curio ships asks her for
        it, and with no Dataset Finder to hold the wait, the filter of what
        his run may read let go of his ask, so each build of his asked the
        model again while she reviewed."""
        from utk_curio.backend.app.agents.application import loader_datasets

        h, _alice, alice_token, _bob, _shipped = _a_loader_on(client, db, user_and_token, monkeypatch,
                                                              whose="shipped", dataset=SHIPPED)
        finder = h.finder_attachment_id()
        taken = client.delete(f"/api/agents/projects/{h.pid}/attachments/{finder}", headers=_auth(alice_token))
        assert taken.status_code == 200, taken.get_data(as_text=True)
        monkeypatch.setattr(loader_datasets, "_finder_of", lambda *args, **kwargs: None)
        h.token = BOB_TOKEN
        first = h.validate("load")[-1][1]
        assert ((first.get("evidence") or {}).get("kind"), h.node_content(h.load)) == ("awaiting-owner", ""), first
        [request] = _requests_of(client, h, alice_token)
        assert (request["datasetId"], request["nodeIds"]) == (SHIPPED, [h.load]), request
        built = len(h.dl_calls)
        second = h.validate("load")[-1][1]
        assert len(h.dl_calls) == built, "his own ask of a dataset Curio ships held no build of his"
        assert (second.get("evidence") or {}).get("kind") == "awaiting-owner", second

    def test_her_builds_ask_of_a_dataset_she_published_holds_no_build_of_his(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """N2's other side: her build's ask of a dataset she published, which
        his run reads from the shared catalog as one Curio ships, holds no
        build of his, as a filter by what the dataflow lists alone would."""
        from utk_curio.backend.app.projects import access

        h, alice, alice_token, _bob, hers = _a_loader_on(client, db, user_and_token, monkeypatch, whose="hers",
                                                         invite=False)
        assert h.simulate("auto")[-1][1].get("status") == "completed"
        _publishes(alice, monkeypatch, tmp_curio, hers)
        access.add_editor(alice, h.pid, "bob")
        h.validate("stats")
        assert [(r["datasetId"], r["nodeIds"], r.get("herBuild")) for r in _requests_of(client, h, alice_token)] == [
            (hers, [h.load], True)]
        h.token = BOB_TOKEN
        built = len(h.dl_calls)
        h.validate("load")
        assert len(h.dl_calls) > built, "her build's ask of a dataset she published held his build"

    def test_her_apply_refused_for_an_editor_who_left_ends_the_picks_wait(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Departure b's trap: her Apply takes the request off her review,
        and for an editor she took off the dataflow answers 409, which told
        nothing, so the loader's record went on waiting on a request no one
        could answer any more. It tells what her Dismiss tells."""
        from utk_curio.backend.app.projects import access

        h, alice, alice_token, bob, _his, done = _his_build_waits(client, db, user_and_token, monkeypatch)
        assert _paused_on(done) == ("paused", ["load"]), done
        [request] = _requests_of(client, h, alice_token)
        access.remove_editor(alice, h.pid, bob.id)
        applied = client.post(f"/api/dataflows/{h.pid}/datasets/requests/{request['proposalId']}/apply",
                              headers=_auth(alice_token))
        assert applied.status_code == 409, applied.get_data(as_text=True)
        assert _requests_of(client, h, alice_token) == []
        record = dr.source_record(h.spec(), h.load)
        assert dr.source_wait(record) != dr.WAITS_FOR_INSTALL, record
        # Round 9's item 2 and the round 8 review's R8-2: the line says why the request ended, exactly.
        said = ("Bob, who asked for Library branches, left this dataflow, so it was not added: "
                "pick another source, or change the loader's goal")
        assert record.get("next") == said, record
        h.token = alice_token
        done = h.validate("load")[-1][1]
        evidence = done.get("evidence") or {}
        assert (done.get("verdict"), evidence.get("kind"), evidence.get("detail")) == ("fail", "declined", said), done


# ── Round 9: one comparison of what a node held, and what the record counts ──


def _her_chats_loader_waits(client, db, user_and_token, monkeypatch):
    """With Bob invited, her chat wrote a loader that reads a dataset of hers
    the dataflow does not list, which asked her for it, and the loader's
    Dataset Finder holds the wait. Returns the harness, acting as Alice."""
    from utk_curio.backend.app.agents.infrastructure import providers
    from utk_curio.backend.app.projects import access

    alice, alice_token = user_and_token
    _account(db, "bob", "Bob", BOB_TOKEN)
    hers = _a_dataset(alice, "Library branches")
    h = _Harness(client, alice, alice_token, monkeypatch,
                 discover_replies=[_catalog_candidates((SHIPPED, "Pedestrians by hour", 90))])
    assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
    access.add_editor(alice, h.pid, "bob")
    harness_model = providers.run_chat_turn
    _scripted(monkeypatch, [_a_write(h.load, _reads(hers)), "The loader reads the library branches."])
    _ask_in(h, h.node_builder_attachment_id(), alice_token, f"Load the library branches, {hers}.")
    monkeypatch.setattr("utk_curio.backend.app.agents.infrastructure.providers.run_chat_turn", harness_model)
    assert _read_by_the_loader(h) == [hers], h.node_content(h.load)
    assert dr.source_wait(dr.source_record(h.spec(), h.load)) == dr.WAITS_FOR_INSTALL
    return h


def _with_its_widget(h, node_id: str, dataset_id: str) -> dict:
    """The metadata of the node *node_id*, its Data widget ``data`` holding
    *dataset_id*."""
    node = next(n for n in h.spec()["dataflow"]["nodes"] if n.get("id") == node_id)
    widget = {"type": "dataset", "name": "data", "default": "", "value": dataset_id}
    return {**(node.get("metadata") or {}), "widgets": [widget]}


class TestEveryWaitComparesWhatTheNodeHeldAndTheRecordCountsNodes:
    """Round 9. A wait no Finder holds compared the node's code by its text,
    so a comment typed into it ended the wait, which a Finder-held wait's
    comparison of what the node held ends only for a newer source, and it
    left out the node's Data widget (the round 8 review's R8-1). Her Apply
    refused for an editor who left said she declined. Her Unpublish failed
    beside a ref whose folder is no text, as her Remove did. And the record
    keyed a node whose id is no text by its place, so her removal of a node
    ahead of it named his package as hers (#1667's review, F)."""

    @pytest.mark.parametrize("change", ["a comment", "a code change"])
    @pytest.mark.parametrize("held_by", ["no finder", "its finder"])
    def test_a_comment_keeps_each_wait_and_a_code_change_ends_it(
        self, client, db, user_and_token, tmp_curio, monkeypatch, held_by, change
    ):
        if held_by == "no finder":
            h, _token, _hers, asked = _her_stats_build_asked_her(client, db, user_and_token, monkeypatch)
            node_id, ref, calls = h.stats, "stats", (lambda: len(asked))
        else:
            h = _her_chats_loader_waits(client, db, user_and_token, monkeypatch)
            node_id, ref, calls = h.load, "load", (lambda: len(h.dl_calls))
        code = h.node_content(node_id)
        changed = f"# what it reads\n{code}" if change == "a comment" else _reads(SHIPPED)
        _bob_changes(h, h.user, node_id, content=changed)
        before = calls()
        h.validate(ref)
        if change == "a comment":
            assert calls() == before, "a comment typed into its code ended its wait"
        else:
            assert calls() > before, "a change of its code kept its wait"

    def test_a_node_whose_code_reads_another_dataset_waits_while_it_holds_what_it_held(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """Round 8's change, pinned: a node no Finder holds whose code reads
        a dataset the request does not name waits while it holds what it held
        when its build asked, where round 7 let it go."""
        h, _token, _hers, asked = _her_stats_build_asked_her(
            client, db, user_and_token, monkeypatch,
            setup=lambda h, hers: _bob_changes(h, h.user, h.stats, content=_reads(SHIPPED)))
        before = len(asked)
        h.validate("stats")
        assert len(asked) == before, "a wait for her review asked the builder again"

    def test_a_node_whose_data_widget_reads_another_dataset_now_is_held_no_more(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """R8-1: Stats reads her dataset through its Data widget, and her
        Solve's code read it too, which asked her. Once its widget holds a
        dataset the dataflow lists, the request holds it no more."""
        def through_its_widget(h, hers):
            _bob_changes(h, h.user, h.stats, content=CHIP, metadata=_with_its_widget(h, h.stats, hers))

        h, _token, hers, asked = _her_stats_build_asked_her(client, db, user_and_token, monkeypatch,
                                                            setup=through_its_widget)
        _bob_changes(h, h.user, h.stats, metadata=_with_its_widget(h, h.stats, SHIPPED))
        before = len(asked)
        h.validate("stats")
        assert len(asked) == before + 1, "the request held a node whose widget reads another dataset now"

    @pytest.mark.parametrize("folder", [{"not": "text"}, ["not", "text"]], ids=["a map", "a list"])
    def test_her_unpublish_goes_on_beside_a_ref_whose_folder_is_no_text(
        self, client, db, user_and_token, tmp_curio, monkeypatch, folder
    ):
        """Item 3, main's twin of N1: her Unpublish's write of a dataflow
        read each ref's folder as text (``mutations.clearing_published``), so
        a ref his tab wrote with a map or a list for its folder failed it."""
        from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
        from utk_curio.backend.app.datasets.application.mutations import clearing_published
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        listed = _a_dataset(alice, "Ward offices")
        h = _Harness(client, alice, alice_token, monkeypatch)
        _her_add_to_project(client, h, alice_token, listed)
        access.add_editor(alice, h.pid, "bob")
        junk = {"datasetId": "imported.junk", "dirName": folder}
        _bob_changes(h, bob, datasets=[*(h.spec()["dataflow"].get("datasets") or []), junk])
        # Her Unpublish's write of each dataflow of hers (``owner_operations.clear_published``).
        DatasetCatalogService(alice).installed.mutate_refs(h.pid, clearing_published(listed))
        refs = h.spec()["dataflow"].get("datasets") or []
        assert [r.get("publishedToHub") for r in refs if r.get("datasetId") == listed] == [False], refs
        assert junk in refs, refs

    @pytest.mark.parametrize("his_id", ["no text", "her node's"])
    def test_her_removal_of_a_node_puts_nothing_of_his_on_her_record(
        self, client, db, user_and_token, tmp_curio, monkeypatch, his_id
    ):
        """#1667's review's F: his node's id, which the doc reads as no text,
        made the record count the node by its place among the nodes, so her
        removal of a node ahead of it read as a node of hers, and her record
        named his node's package. A node is counted by its type, whatever its
        id, so an id written to match one of hers launders nothing either."""
        from utk_curio.backend.app.collaboration import owner_uses
        from utk_curio.backend.app.projects import access

        alice, alice_token = user_and_token
        bob = _account(db, "bob", "Bob", BOB_TOKEN)
        h = _Harness(client, alice, alice_token, monkeypatch)
        access.add_editor(alice, h.pid, "bob")
        nodes = list(h.spec()["dataflow"]["nodes"])
        _bob_changes(h, bob, nodes=[*nodes, {"id": "his", "type": "alice.private/tool@1", "x": 1, "y": 1,
                                             "content": ""}])
        named = 5 if his_id == "no text" else h.stats
        _bob_changes(h, bob, "his", id=named)
        assert [n.get("id") for n in h.spec()["dataflow"]["nodes"]][-1] == named
        assert not owner_uses.recorded(h.ukey, h.pid).package("alice.private@1")
        _bob_changes(h, h.user, nodes=[n for n in h.spec()["dataflow"]["nodes"] if n.get("id") != h.load])
        assert not owner_uses.recorded(h.ukey, h.pid).package("alice.private@1"), (
            "her removal of a node of hers put his node's package on her record")


# ── Round 10: code compared by its language, and who a request ended for ────


def _held_by_lines(code: str) -> str:
    """The digest main's ``held_by`` kept a node's code by, which a wait kept
    before this step holds: its lines, without the spaces that end them."""
    text = "\n".join(line.rstrip() for line in code.splitlines()).strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TestEveryWaitComparesCodeByItsLanguage:
    """Round 10, from the round 9 review: Python's tokens read a JavaScript
    "#" as a comment, so an edit after one was no change (R9-1); a Data
    widget cleared kept a wait no Finder holds (R9-2); nothing tested the
    one comparison or a wait kept before it (R9-4); and a lone surrogate in a
    node's code made the digest raise, as on main."""

    LOADER = 'data = curio_load_data("imported.y")\nreturn data\n'

    def test_a_python_comment_is_no_change_and_a_python_edit_is_one(self):
        kept = dr.held_by({"content": self.LOADER})
        for same in (f"# what it reads\n{self.LOADER}", self.LOADER.replace("\n", "  \n"),
                     self.LOADER.replace("data =", "data=")):
            assert not dr.held_since(kept, {"content": same}, engine="python").code, same
        assert dr.held_since(kept, {"content": self.LOADER.replace("return data", "return 1")}, engine="python").code

    @pytest.mark.parametrize("old, new", [
        ("const s = `#${a}`; f(1);\n", "const s = `#${a}`; f(2);\n"),
        ("const r = /#/; f(1);\n", "const r = /#/; f(2);\n"),
        ("this.#n = 1;\n", "this.#n = 2;\n"),
    ], ids=["a template literal", "a regex", "a private field"])
    def test_a_javascript_edit_after_a_hash_is_a_change(self, old, new):
        """A node whose language is not Python is compared by its lines."""
        kept = dr.held_by({"content": old})
        assert dr.held_since(kept, {"content": new}).code, "an edit after a # was no change"
        assert dr.held_since(kept, {"content": new}, engine="javascript").code

    def test_a_wait_kept_by_its_lines_before_reads_as_kept_then(self):
        kept = {"code": _held_by_lines(self.LOADER), "datasets": []}
        assert not dr.held_since(kept, {"content": self.LOADER}).code
        assert not dr.held_since(kept, {"content": self.LOADER.replace("\n", "  \n")}).code
        assert dr.held_since(kept, {"content": self.LOADER.replace("return data", "return 1")}).code

    def test_a_lone_surrogate_in_its_code_is_held_and_released_like_any_other(self):
        code = "x = '\ud800'\nreturn x\n"
        kept = dr.held_by({"content": code})
        assert not dr.held_since(kept, {"content": code}).code
        assert dr.held_since(kept, {"content": code.replace("return x", "return 1")}).code

    def test_a_dataset_its_widgets_no_longer_hold_is_one_it_dropped(self):
        def node(value: str) -> dict:
            return {"content": CHIP, "metadata": {"widgets": [
                {"type": "dataset", "name": "data", "default": "", "value": value}]}}

        since = dr.held_since(dr.held_by(node("imported.y")), node(""))
        assert (since.code, since.datasets, since.dropped) == (False, frozenset(), frozenset({"imported.y"})), since

    def test_a_node_whose_data_widget_is_cleared_is_held_no_more(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """R9-2 on the real path: Stats read her dataset through its Data
        widget, and her Solve's code read it too, which asked her. Once its
        widget holds no dataset, the request holds it no more."""
        def through_its_widget(h, hers):
            _bob_changes(h, h.user, h.stats, content=CHIP, metadata=_with_its_widget(h, h.stats, hers))

        h, _token, _hers, asked = _her_stats_build_asked_her(client, db, user_and_token, monkeypatch,
                                                             setup=through_its_widget)
        _bob_changes(h, h.user, h.stats, metadata=_with_its_widget(h, h.stats, ""))
        before = len(asked)
        h.validate("stats")
        assert len(asked) == before + 1, "the request held a node whose widget holds no dataset now"


class TestARequestThatStandsNoMoreSaysForWhom:
    """Round 10, the round 9 review's R9-3: the line of a request her Apply
    refused named only the editor who asked first, and said he left even
    when the store it copies from was no longer his."""

    def test_her_apply_refused_for_editors_who_all_left_names_each(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        from utk_curio.backend.app.projects import access

        h, alice, alice_token, bob, _shipped = _a_loader_on(client, db, user_and_token, monkeypatch,
                                                            whose="shipped", dataset=SHIPPED)
        carol = _account(db, "carol", "Carol", CAROL_TOKEN)
        access.add_editor(alice, h.pid, "carol")
        h.token = BOB_TOKEN
        assert _paused_on(h.simulate("auto")[-1][1]) == ("paused", ["load"])
        joined = client.post(f"/api/dataflows/{h.pid}/datasets/requests", json={"datasetId": SHIPPED, "add": True},
                             headers=_auth(CAROL_TOKEN))
        assert joined.status_code == 201, joined.get_data(as_text=True)
        [request] = _requests_of(client, h, alice_token)
        assert request.get("askers") == [str(carol.id)], request
        access.remove_editor(alice, h.pid, bob.id)
        access.remove_editor(alice, h.pid, carol.id)
        applied = client.post(f"/api/dataflows/{h.pid}/datasets/requests/{request['proposalId']}/apply",
                              headers=_auth(alice_token))
        assert applied.status_code == 409, applied.get_data(as_text=True)
        name = request["datasetName"]
        assert applied.get_json()["error"] == f"{name} could not be added: Bob and Carol no longer edit this dataflow."
        said = (f"Bob and Carol, who asked for {name}, left this dataflow, so it was not added: "
                "pick another source, or change the loader's goal")
        assert dr.source_record(h.spec(), h.load).get("next") == said

    def test_her_apply_refused_for_a_store_no_longer_his_says_so(
        self, client, db, user_and_token, tmp_curio, monkeypatch
    ):
        """His request copies from his own store, which only his account
        holds: one that copies from a store no longer his stands no more,
        though he still edits the dataflow."""
        from utk_curio.backend.app.projects import editor_requests as projects_editor_requests

        h, _alice, alice_token, bob, _his, done = _his_build_waits(client, db, user_and_token, monkeypatch)
        assert _paused_on(done) == ("paused", ["load"]), done
        [request] = _requests_of(client, h, alice_token)
        held = projects_editor_requests._read(h.ukey, h.pid)
        assert [r.get("store") for r in held] == [str(bob.id)], held
        projects_editor_requests._write(h.ukey, h.pid, [{**r, "store": "a-store-no-longer-his"} for r in held])
        applied = client.post(f"/api/dataflows/{h.pid}/datasets/requests/{request['proposalId']}/apply",
                              headers=_auth(alice_token))
        assert applied.status_code == 409, applied.get_data(as_text=True)
        name = request["datasetName"]
        assert applied.get_json()["error"] == (
            f"{name} could not be added: the Data Catalog Bob asked for it from is no longer Bob's.")
        said = (f"{name} was not added to this dataflow, since the Data Catalog Bob asked for it from is no "
                "longer Bob's: pick another source, or change the loader's goal")
        assert dr.source_record(h.spec(), h.load).get("next") == said
