"""An agent attached to a dataflow, taken off it or changed is told to its room.

The agents' attachments are kept beside the dataflow's doc, so no change of
the doc tells a tab of them. The dataflow's one writer tells the tabs of its
owner and editors instead (``agent_attachments_changed``), whatever writes
it: a person's attach, detach or new title for an agent's chat through the
routes, or the listing that takes off the agent of a node removed through the
doc. Each tab then lists the agents again, with no click on its canvas. A
watcher's tab, whose dock lists none, is told nothing, and so is every tab of
a write that leaves the attachments as they were. The room is told at once,
then at most once more per wait (``ATTACHMENTS_TOLD_EVERY_S``): the changes
made during a wait are told when it ends, so a burst's last is told too.

alice owns the dataflow, bob is an editor she invited, and carol watches. The
app runs on a SQLite file, as the room's other tests do. A word can come when
a wait ends, so each test reads what its tabs heard over a while.

On main, where the room is told nothing of the agents, every test but the
guard of a write that changes no attachment fails at its check of what the
tabs were told.
"""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from utk_curio.backend.tests._support.agent_routes import _auth
from utk_curio.backend.tests.test_agents.test_agent_changes import _setup
from utk_curio.backend.tests.test_agents.test_attachments_follow_the_doc import _listed, _remove_on_the_canvas
from utk_curio.backend.tests.test_agents.test_turn_jobs import _tab

NB = "agent.curio.node-builder@1"
DF = "agent.curio.dataset-finder@1"
DL = "curio.builtin/data-loading"
#: The row a loader's Dataset Finder proposed, which a pick names by its url.
ROW = {"name": "Parks", "sourceType": "portal", "url": "https://data.example.org/parks.geojson", "format": "geojson"}
ALICE = "alice-token-room-agents"
BOB = "bob-token-room-agents"
CAROL = "carol-token-room-agents"
#: The room's namespace, as a tab joins it.
NAMESPACE = "/collab"
#: What the room tells a tab when the dataflow's agents change.
EVENT = "agent_attachments_changed"
#: How long a test reads what its tabs were told: past the end of any wait.
HEARD_FOR_S = 1.5


@pytest.fixture()
def flow(tmp_curio, tmp_path):
    """alice's dataflow, a loader feeding a sum, with the Node Builder
    attached to the sum; bob invited to edit it, carol signed in and invited
    to nothing."""
    from utk_curio.backend.app import create_app
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.users.models import User, UserSession
    from utk_curio.backend.extensions import db
    from utk_curio.backend.tests._unit_fixtures import TestConfig

    class FileTestConfig(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'room-agents.db'}"

    application = create_app(FileTestConfig)
    with application.app_context():
        db.create_all()
        people = {}
        for username, name, token in (("alice", "Alice", ALICE), ("bob", "Bob", BOB), ("carol", "Carol", CAROL)):
            person = User(username=username, name=name, email=f"{username}@test.com")
            db.session.add(person)
            db.session.flush()
            db.session.add(UserSession(user_id=person.id, token=token))
            people[username] = person
        db.session.commit()
        client = application.test_client()
        project, att = _setup(client, people["alice"], ALICE, target={"kind": "node", "targetId": "sum"})
        access.add_editor(people["alice"], project, "bob")
        yield SimpleNamespace(app=application, client=client, project=project, att=att, **people)
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


@pytest.fixture()
def tabs(flow):
    """A tab of alice's, one of bob's and one of carol's in the dataflow's room."""
    joined = {"alice": _tab(flow, ALICE), "bob": _tab(flow, BOB), "carol": _tab(flow, CAROL)}
    yield joined
    for socket in joined.values():
        socket.disconnect(namespace=NAMESPACE)


def _heard(tabs, seconds: float = HEARD_FOR_S) -> dict[str, list[dict]]:
    """What the room told each tab of the dataflow's agents over *seconds*."""
    heard: dict[str, list[dict]] = {name: [] for name in tabs}
    end = time.monotonic() + seconds
    while True:
        for name, socket in tabs.items():
            heard[name] += [e["args"][0] for e in socket.get_received(namespace=NAMESPACE) if e["name"] == EVENT]
        if time.monotonic() >= end:
            return heard
        time.sleep(0.05)


def _until_the_word_waits_no_more(project: str, tabs, timeout_s: float = 5.0) -> None:
    """Until the word of *project*'s agents waits no more (``roles.PacedWord``),
    then each tab's queue emptied: a change made from then on is told at once,
    and what the tabs hear is the word of what the test does next. A setup's
    attach starts a wait, and a change made inside it is told only when it
    ends, with the attach."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    end = time.monotonic() + timeout_s
    while project in dataflow_docs._attachments_word._waits:
        assert time.monotonic() < end, f"the word of {project}'s agents still waits after {timeout_s} s"
        time.sleep(0.02)
    for socket in tabs.values():
        socket.get_received(namespace=NAMESPACE)


def _the_editors_are_told_once(flow, tabs) -> None:
    heard = _heard(tabs)
    for name in ("alice", "bob"):
        assert heard[name] == [{"projectId": flow.project}], (
            f"{name}'s tab was not told once that the dataflow's agents changed: {heard[name]}")
    assert heard["carol"] == [], "a watcher's tab was told of the dataflow's agents"


def _retitle(flow, token, title: str) -> None:
    r = flow.client.patch(
        f"/api/agents/projects/{flow.project}/attachments/{flow.att}",
        json={"title": title}, headers=_auth(token),
    )
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["title"] == title


def test_an_agent_an_editor_attaches_is_told_to_the_owners_and_the_editors_tabs(flow, tabs):
    r = flow.client.post(
        f"/api/agents/projects/{flow.project}/attachments",
        json={"coord": NB, "target": {"kind": "canvas"}}, headers=_auth(BOB),
    )
    assert r.status_code == 201, r.get_data(as_text=True)

    _the_editors_are_told_once(flow, tabs)


def test_an_agent_taken_off_the_dataflow_is_told_to_the_owners_and_the_editors_tabs(flow, tabs):
    r = flow.client.delete(f"/api/agents/projects/{flow.project}/attachments/{flow.att}", headers=_auth(ALICE))
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["detached"] is True

    _the_editors_are_told_once(flow, tabs)


def test_a_new_title_for_an_agents_chat_is_told_to_the_owners_and_the_editors_tabs(flow, tabs):
    _retitle(flow, BOB, "Sums")

    _the_editors_are_told_once(flow, tabs)


def _a_loader_and_its_dataset_finder(flow, monkeypatch) -> SimpleNamespace:
    """A dataflow of alice's whose loader's Dataset Finder holds the
    candidates card discovery leaves in its chat, and which bob edits."""
    from utk_curio.backend.app.agents.repositories import sessions
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.tests.test_agents.test_routes_proposals import TestNodeCreate
    from utk_curio.backend.tests.test_agents.test_verified_rounds import TEMPLATES

    ukey = _user_dir_key(flow.alice)
    TestNodeCreate()._write_builtin_package(ukey, templates=TEMPLATES)
    created = flow.client.post("/api/projects", headers=_auth(ALICE), json={
        "name": "parks", "outputs": [],
        "spec": {"dataflow": {"nodes": [
            {"id": "load", "type": DL, "title": "Load", "goal": "Load the parks", "content": "", "x": 0, "y": 0},
        ], "edges": [], "packages": []}},
    })
    assert created.status_code == 201, created.get_data(as_text=True)
    project = created.get_json()["id"]
    flow.client.post(f"/api/agents/projects/{project}/install", json={"coord": DF}, headers=_auth(ALICE))
    attached = flow.client.post(
        f"/api/agents/projects/{project}/attachments",
        json={"coord": DF, "target": {"kind": "node", "targetId": "load"}}, headers=_auth(ALICE),
    )
    assert attached.status_code == 201, attached.get_data(as_text=True)
    finder = attached.get_json()
    sessions.append_turns(ukey, project, finder["sessionId"], finder["attachmentId"], [sessions.make_turn(
        "agent", "I found 1 candidate for Load. Pick one with Use this source.",
        content=[{"type": "datasetCandidates", "lanes": {"external": [dict(ROW)], "catalog": []}}],
    )])
    access.add_editor(flow.alice, project, "bob")
    monkeypatch.setattr(
        "utk_curio.backend.app.agents.application.verify.verify_external_source",
        lambda url, **k: {"status": "verified", "detail": "200 OK"},
    )
    return SimpleNamespace(app=flow.app, project=project, finder=finder["attachmentId"])


def test_a_recorded_dataset_selection_is_told_to_the_owners_and_the_editors_tabs(flow, monkeypatch):
    """bob picks the loader's source on its Dataset Finder's card. The pick is
    kept on that agent's attachment, so the tabs list the agents again, with
    who waits for a pick. The dataflow's writer already tells them on main:
    this guards the word the plan's handoff relies on.

    The pick writes the attachment twice, its record and then what comes of
    it (``next``, ``dataset_selection._keep_what_comes_next``): told at once,
    and once more when the wait ends. The tabs wait out the setup's attach
    first. A pick inside that wait was told once, with the attach, so the
    test passed only when the pick came within 0.25 s of the setup."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    room = _a_loader_and_its_dataset_finder(flow, monkeypatch)
    tabs = {name: _tab(room, token) for name, token in (("alice", ALICE), ("bob", BOB), ("carol", CAROL))}
    try:
        _until_the_word_waits_no_more(room.project, tabs)
        monkeypatch.setattr(dataflow_docs, "ATTACHMENTS_TOLD_EVERY_S", 3.0, raising=False)
        r = flow.client.post(
            f"/api/agents/projects/{room.project}/attachments/{room.finder}/dataset-selection",
            json={"picks": [{"lane": "external", "key": ROW["url"]}]}, headers=_auth(BOB),
        )
        assert r.status_code == 200, r.get_data(as_text=True)
        assert r.get_json()["status"] == "resolved", r.get_json()

        heard = _heard(tabs, seconds=4.0)
        for name in ("alice", "bob"):
            assert heard[name] == [{"projectId": room.project}] * 2, (
                f"{name}'s tab was not told the pick at once and once more when the wait ended: {heard[name]}")
        assert heard["carol"] == [], "a watcher's tab was told of the dataflow's agents"
    finally:
        for socket in tabs.values():
            socket.disconnect(namespace=NAMESPACE)


def test_the_agent_of_a_node_removed_through_the_doc_is_told_once_the_listing_takes_it_off(flow, tabs):
    """The removal reaches the tabs through the doc; the agent it takes along
    leaves the dataflow when a listing prunes it, a write no route makes."""
    _remove_on_the_canvas(flow.alice, flow.project, "sum")
    assert _heard(tabs) == {"alice": [], "bob": [], "carol": []}, "the removal itself is the doc's to tell"

    assert _listed(flow.client, BOB, flow.project) == []

    _the_editors_are_told_once(flow, tabs)


def test_a_write_that_leaves_the_attachments_as_they_were_tells_no_one(flow, tabs):
    """A node's new code, as an agent or a canvas writes it, changes no agent."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    ukey = _user_dir_key(flow.alice)
    spec = dataflow_docs.live(ukey, flow.project)
    for node in spec["dataflow"]["nodes"]:
        if node["id"] == "sum":
            node["content"] = "return input_0 * 2"
    written = dataflow_docs.write(ukey, flow.project, spec, dataflow_docs.person(ukey, "edit"))
    assert written.wrote

    assert _heard(tabs) == {"alice": [], "bob": [], "carol": []}


def test_a_dataset_added_to_the_dataflow_is_told_to_the_owners_and_the_editors_tabs(flow, tabs):
    """alice adds a dataset of her Data Catalog to her dataflow with Add to
    project. No agent's attachment changes, but which of its loaders wait for
    their source follows the dataflow's datasets (a search a dataset added
    since ends), so the owner's and the editors' tabs list the agents again,
    with no reload. On 5f225afe8c no tab was told. Review of #1664's round 6,
    finding A."""
    from utk_curio.backend.app.datasets.install.installer import install_imported_file
    from utk_curio.backend.app.projects.services import _user_dir_key

    dataset_id = install_imported_file(
        _user_dir_key(flow.alice), b"a,b\n1,2\n", "rows.csv", "csv", title="Ward offices",
    ).manifest.id
    r = flow.client.post(f"/api/dataflows/{flow.project}/datasets/install", json={"datasetId": dataset_id},
                         headers=_auth(ALICE))
    assert r.status_code == 200, r.get_data(as_text=True)

    _the_editors_are_told_once(flow, tabs)


def test_the_datasets_a_writer_changes_in_the_doc_are_told_to_the_owners_and_the_editors_tabs(flow, tabs):
    """A writer changes the dataflow's datasets in its doc, as the owner's
    Apply of an editor's request and an applied install do: the owner's and
    the editors' tabs are told the same way."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects.services import _user_dir_key

    ukey = _user_dir_key(flow.alice)
    spec = dataflow_docs.live(ukey, flow.project)
    spec["dataflow"]["datasets"] = [*(spec["dataflow"].get("datasets") or []), {"datasetId": "data.utk.ward-offices"}]
    written = dataflow_docs.write(ukey, flow.project, spec, dataflow_docs.person(ukey, "edit"))
    assert written.wrote

    _the_editors_are_told_once(flow, tabs)


def test_a_burst_of_changes_is_told_at_once_and_once_more_when_the_wait_ends(flow, tabs, monkeypatch):
    """Three new titles in a row, well inside one wait: the first is told at
    once, and the two after it once, when the wait ends, so the last is told."""
    from utk_curio.backend.app.collaboration import dataflow_docs

    _until_the_word_waits_no_more(flow.project, tabs)
    monkeypatch.setattr(dataflow_docs, "ATTACHMENTS_TOLD_EVERY_S", 3.0, raising=False)
    for title in ("One", "Two", "Three"):
        _retitle(flow, BOB, title)

    heard = _heard(tabs, seconds=4.0)

    for name in ("alice", "bob"):
        assert heard[name] == [{"projectId": flow.project}] * 2, (
            f"{name}'s tab was not told the burst at once and once more when the wait ended: {heard[name]}")
    assert heard["carol"] == []
    assert [a["title"] for a in _listed(flow.client, ALICE, flow.project)] == ["Three"]
