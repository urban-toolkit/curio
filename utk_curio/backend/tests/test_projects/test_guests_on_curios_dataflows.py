"""A hosted guest on one of Curio's dataflows works on a copy that is the
guests' own, and nothing of theirs runs, reads or writes as Curio
(``projects/visitor_copies.py``, ``runs/viewer.py``).

Curio's account owns the dataflows every hosted guest opens, and the guests
sign in to another one, the shared guest's. A guest's first change makes the
copy, in the guests' store and owned by their account. The copy's dashboard is
where that matters most: a dashboard's steps run as the dataflow's owner, so
a copy taken for Curio's would run whatever code a guest wrote as Curio, with
Curio's store open to it. Only the code Curio stores runs so.

A guest copies what every guest opens and nothing else: another account's
dataflow, named by its id, is neither copied nor changed.

The example, its code and the fake sandbox are ``test_guest_dashboard_copy.py``'s:
Shade, a pinned Python node that reads its own Period, and a chart it feeds."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from utk_curio.backend import config
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.projects import storage
from utk_curio.backend.app.projects.models import Project
from utk_curio.backend.app.runs.models import KeptStepOutput
from utk_curio.backend.tests._support.curio_account import (
    curios_dataflow,
    curios_key,
    hosted_guests,
    signed_in_as_curio,
)
from utk_curio.backend.tests.test_projects.test_guest_copy_leaks import VISITOR_A, VISITOR_B
from utk_curio.backend.tests.test_projects.test_guest_dashboard_copy import (  # noqa: F401 - fixtures
    COPY_CODE,
    EDGES,
    MINE,
    SHIPPED_CODE,
    _headers,
    _nodes,
    _ran,
    _shade,
    app,
    sandbox,
)

#: Two values of Period, neither the one the example is stored with.
MONTH, YEAR = {"shade": {"period": "Month"}}, {"shade": {"period": "Year"}}


def _spec(name: str, nodes=None) -> dict:
    return {"dataflow": {"name": name, "nodes": nodes or _nodes(), "edges": EDGES}}


@pytest.fixture()
def guest(db):
    """The hosted guests' one account, with two visitors signed in to it."""
    return hosted_guests(VISITOR_A, VISITOR_B)


@pytest.fixture()
def example(client, guest, monkeypatch):
    """A dataflow of Curio's, on a Curio started with ``--deploy``."""
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    return curios_dataflow(client, {"name": "Example", "spec": _spec("Example"), "outputs": []})


@pytest.fixture()
def alices(client, db, user_and_token):
    """A dataflow of an account's: its id, whose link anyone may open."""
    _user, token = user_and_token
    made = client.post("/api/projects", json={"name": "Alice's", "spec": _spec("Alice's"), "outputs": []},
                       headers={"Authorization": f"Bearer {token}"})
    assert made.status_code == 201, made.get_data(as_text=True)
    return made.get_json()["id"]


def _copy_with(guest, token: str, example: str, code: str) -> str:
    """The id of the copy of the guest signed in as *token*, made now, with
    Shade's code changed to *code* as an agent's change lands there."""
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import visitor_copies

    own = visitor_copies.for_request(guest, example, make=True, sign_in=token)
    assert own == visitor_copies.copy_id(token, example), "the guest's copy was not made"
    with dataflow_docs.writing(GUEST_KEY, own, dataflow_docs.by_curio(GUEST_KEY, "agent")) as spec:
        _shade(spec)["content"] = code
    return own


def _files(key: str, project_id: str) -> dict:
    """Every file of a dataflow's folder, with its bytes."""
    folder = storage.project_dir(key, project_id)
    return {path.relative_to(folder).as_posix(): path.read_bytes()
            for path in folder.rglob("*") if path.is_file() and not path.name.endswith(".lock")}


def _copies() -> list:
    """The dataflows' folders the guests' store holds."""
    folder = storage.project_dir(GUEST_KEY, "any").parent
    return sorted(each.name for each in folder.iterdir()) if folder.is_dir() else []


def test_a_guest_opens_one_of_curios_as_its_own_and_is_told_whose_it_is(client, guest, example):
    from utk_curio.backend.app.projects import visitor_copies

    listed = client.get("/api/projects", headers=_headers(VISITOR_A)).get_json()
    assert [(row["id"], row["owner"]) for row in listed] == [(example, "curio")]

    for own in (False, True):
        if own:
            _copy_with(guest, VISITOR_A, example, COPY_CODE)
        opened = client.get(f"/api/projects/{example}", query_string={"results": "last"}, headers=_headers(VISITOR_A))
        assert opened.status_code == 200, opened.get_data(as_text=True)
        answer = opened.get_json()
        assert (answer["owner"], answer["project"]["owner"]) == ("curio", "curio")
        assert answer["copy_id"] == visitor_copies.copy_id(VISITOR_A, example)
        assert _shade(answer["spec"])["content"] == (COPY_CODE if own else SHIPPED_CODE)
    # Another guest opens Curio's, as it ships.
    theirs = client.get(f"/api/projects/{example}", headers=_headers(VISITOR_B)).get_json()
    assert _shade(theirs["spec"])["content"] == SHIPPED_CODE


def test_a_guests_canvas_of_one_of_curios_is_refused_none_of_its_reads(client, guest, example):
    """What the canvas reads of its dataflow as it opens, before the guest
    has a copy and after: as its owner's canvas is, it is refused nothing. No
    editor asks a guest for anything, whose copy is nobody else's."""
    asks = [f"/api/dataflows/{example}/{kind}/requests" for kind in ("datasets", "packages")]
    reads = [
        f"/api/projects/{example}?results=last",
        f"/api/projects/{example}/categories",
        f"/api/projects/{example}/history",
        f"/api/packages/projects/{example}",
        f"/api/packages/dataflows/{example}",
        f"/api/agents/projects/{example}",
        f"/api/agents/projects/{example}/attachments",
        f"/api/datasets/catalog?dataflowId={example}",
        f"/nodeRuntime?dataflowId={example}&nodeId=shade",
        f"/starters?dataflowId={example}",
        *asks,
    ]
    for own in (False, True):
        if own:
            _copy_with(guest, VISITOR_A, example, COPY_CODE)
        answers = {read: client.get(read, headers=_headers(VISITOR_A)) for read in reads}
        assert {read: answer.status_code for read, answer in answers.items()} == dict.fromkeys(reads, 200)
        assert [answers[read].get_json() for read in asks] == [{"requests": []}] * 2


def test_a_guests_copy_is_their_accounts_and_curios_stays_as_it_was(client, guest, example):
    from utk_curio.backend.app.projects import visitor_copies

    key = curios_key()
    before = _files(key, example)

    own = _copy_with(guest, VISITOR_A, example, COPY_CODE)

    row = visitor_copies.as_row(own)
    assert (row.user_id, row.owner.id, row.copies) == (guest.id, guest.id, example)
    assert _shade(storage.read_spec(GUEST_KEY, own))["content"] == COPY_CODE
    assert storage.read_spec(key, own) is None, "the copy is in Curio's store"
    assert _files(key, example) == before


def test_a_guests_changed_code_runs_as_the_guest_on_its_dashboard_and_never_as_curio(
    client, guest, example, sandbox,
):
    """A's copy's code runs as the hosted guests' runs do. B, who has no
    copy, and a visitor with no sign-in run the code Curio stores, as Curio."""
    from utk_curio.backend.app.projects import visitor_copies

    copy = _copy_with(guest, VISITOR_A, example, COPY_CODE)

    _ran(client, VISITOR_A, example, MONTH)
    _ran(client, VISITOR_B, example, MONTH)
    _ran(client, None, example, YEAR)

    (_n, mine), (_m, bs), (_o, anyones) = sandbox.runs
    assert MINE in mine["code"] and MINE not in bs["code"] + anyones["code"]
    assert (mine["user_key"], mine.get("visitor")) == (GUEST_KEY, True)
    # What A's code derives goes in A's own folder of the guests' media.
    assert Path(mine["media_dir"]).parts[-4:-1] == ("visitors", visitor_copies.visitor_of(VISITOR_A), "kept")
    assert not any(curios_key() in Path(str(part)).parts for part in (mine["media_dir"], mine.get("work_dir") or ""))
    for sent in (bs, anyones):
        assert (sent["user_key"], sent.get("visitor")) == (curios_key(), None)
    # And what A's run made is kept on A's copy, never on Curio's dataflow.
    assert {entry.project_id for entry in KeptStepOutput.query.filter_by(node_id="shade")} == {copy, example}
    assert KeptStepOutput.query.filter_by(project_id=copy).count() == 1


def test_a_guests_dashboard_code_reads_nothing_of_curios_own_store(client, guest, example, sandbox):
    """A file in Curio's Data Catalog that its dataflow does not list: the
    guest's changed code names it, and the run is handed no path to it."""
    _account, token = signed_in_as_curio()
    kept = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(b"tree,height\noak,12\n"), "private.csv")}, content_type="multipart/form-data",
    )
    assert kept.status_code == 201, kept.get_data(as_text=True)
    private = kept.get_json()["id"]
    _copy_with(guest, VISITOR_A, example, f'# node shade\nrows = curio_load_data("{private}")\nreturn [!! period !!]')

    _ran(client, VISITOR_A, example, MONTH)

    [(_node, sent)] = sandbox.runs
    assert private in sent["code"]
    assert private not in (sent.get("dataset_paths") or {}), sent.get("dataset_paths")


def test_a_read_of_what_a_guests_dashboard_made_is_made_for_the_guests(client, guest, example, sandbox, monkeypatch):
    from utk_curio.backend.app.api import routes as api_routes
    from utk_curio.backend.tests.test_projects.test_guest_copy_leaks import _Reply
    from utk_curio.sandbox.isolation import accounts

    copy = _copy_with(guest, VISITOR_A, example, COPY_CODE)
    _ran(client, VISITOR_A, example, MONTH)
    _ran(client, VISITOR_B, example, MONTH)
    named = []

    def call(method, path, **kwargs):
        named.append(kwargs.get("account"))
        return _Reply({"dataType": "str", "data": "Month"})

    monkeypatch.setattr(api_routes, "_sandbox_call", call)
    for token, kept_on in ((VISITOR_A, copy), (VISITOR_B, example)):
        made = KeptStepOutput.query.filter_by(project_id=kept_on).one()
        read = client.get(f"/api/projects/{example}/dashboard/outputs/get",
                          query_string={"fileName": made.output_path}, headers=_headers(token))
        assert read.status_code == 200, read.get_data(as_text=True)
        read.close()

    assert named == [accounts.VISITORS_KEY, curios_key()]


def test_a_guest_copies_and_changes_no_other_accounts_dataflow(client, db, guest, alices):
    """The guest opens it from its link, and its changes stay in the guest's
    tab. Asked by the guest's own requests, each is refused, and no copy of it
    is made in the guests' store."""
    from utk_curio.backend.app.projects import visitor_copies

    before = _files(str(db.session.get(Project, alices).user_id), alices)
    shared = client.get(f"/api/projects/{alices}/shared", headers=_headers(VISITOR_A))
    assert shared.status_code == 200, "the guest may open the link"

    asked = {
        "open as its own": client.get(f"/api/projects/{alices}", headers=_headers(VISITOR_A)),
        "rename": client.put(f"/api/projects/{alices}", json={"name": "Mine"}, headers=_headers(VISITOR_A)),
        "a dataset": client.post(f"/api/dataflows/{alices}/datasets/install", json={"datasetId": "data.x"},
                                 headers=_headers(VISITOR_A)),
        "a package": client.post(f"/api/packages/projects/{alices}/install", json={"dirName": "curio.vega-lite@1"},
                                 headers=_headers(VISITOR_A)),
        "an agent": client.post(f"/api/agents/projects/{alices}/install", json={"coord": "agent.curio.node-builder@1"},
                                headers=_headers(VISITOR_A)),
        "its history": client.post(f"/api/projects/{alices}/history/saved", headers=_headers(VISITOR_A)),
        "a copy": client.post(f"/api/projects/{alices}/duplicate", headers=_headers(VISITOR_A)),
        "delete": client.delete(f"/api/projects/{alices}", headers=_headers(VISITOR_A)),
    }

    assert {what: answer.status_code for what, answer in asked.items() if answer.status_code not in (403, 404)} == {}
    assert visitor_copies.for_request(guest, alices, make=True, sign_in=VISITOR_A) == alices
    assert visitor_copies.own_copy_id(guest, db.session.get(Project, alices), sign_in=VISITOR_A) is None
    assert visitor_copies.make(visitor_copies.copy_id(VISITOR_A, alices)) is False
    assert _copies() == [], "a guest copied an account's dataflow"
    assert _files(str(db.session.get(Project, alices).user_id), alices) == before


def test_a_guest_deletes_and_changes_nothing_every_guest_opens(client, db, guest, example, monkeypatch):
    """Curio's, and a dataflow the guests' account itself owns: one a local
    user of this Curio made before it was started with ``--deploy``. A guest's
    change to that one makes a copy of it too."""
    from utk_curio.backend.app.projects import visitor_copies

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    made = client.post("/api/projects", json={"name": "Left behind", "spec": _spec("Left behind"), "outputs": []},
                       headers=_headers(VISITOR_A))
    assert made.status_code == 201, made.get_data(as_text=True)
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    left = made.get_json()["id"]
    before = {left: _files(GUEST_KEY, left), example: _files(curios_key(), example)}

    for each in (left, example):
        deleted = client.delete(f"/api/projects/{each}", headers=_headers(VISITOR_A))
        assert deleted.status_code in (403, 404), deleted.get_data(as_text=True)
        renamed = client.put(f"/api/projects/{each}", json={"name": "Mine"}, headers=_headers(VISITOR_A))
        assert renamed.status_code == 200, renamed.get_data(as_text=True)
        own = visitor_copies.copy_id(VISITOR_A, each)
        assert storage.read_spec(GUEST_KEY, own)["dataflow"]["name"] == "Mine"
        theirs = client.get(f"/api/projects/{each}", headers=_headers(VISITOR_B)).get_json()
        assert theirs["spec"]["dataflow"]["name"] != "Mine"

    assert {left: _files(GUEST_KEY, left), example: _files(curios_key(), example)} == before
    names = {row["id"]: (row["name"], row["owner"])
             for row in client.get("/api/projects", headers=_headers(VISITOR_B)).get_json()}
    assert names == {left: ("Left behind", "you"), example: ("Example", "curio")}


def test_an_accounts_tab_makes_no_copy_of_curios_by_itself(client, db, user_and_token, example):
    """An account that opens one of Curio's works in its tab, and only File >
    Save or Duplicate makes a dataflow of it."""
    from utk_curio.backend.app.projects import visitor_copies

    user, token = user_and_token
    headers = {"Authorization": f"Bearer {token}"}

    assert visitor_copies.for_request(user, example, make=True, sign_in=token) == example
    installed = client.post(f"/api/packages/projects/{example}/install", json={"dirName": "curio.vega-lite@1"},
                            headers=headers)
    assert installed.status_code in (403, 404), installed.get_data(as_text=True)
    saved = client.post("/api/projects", data=json.dumps({
        "name": "Example (copy)", "spec": _spec("Example (copy)"), "outputs": [], "copy_of": example,
    }), headers={**headers, "Content-Type": "application/json"})
    assert saved.status_code == 201 and saved.get_json()["owner"] == "you"
    assert [row.id for row in Project.query.filter_by(user_id=user.id)] == [saved.get_json()["id"]]
