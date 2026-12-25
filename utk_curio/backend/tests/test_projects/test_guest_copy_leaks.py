"""What one hosted guest does to an example stays in their own copy of it
(``projects/visitor_copies.py``).

Every hosted guest (a guest on a Curio started with ``--deploy``) signs in to
the one shared guest account and opens the shipped examples, which Curio's own
account owns. Its agents already work on a copy of the example of its own; so
do its plays, its Data Catalog Add and Remove, and its rename of the dataflow.
These tests sign two visitors, A and B, in to that account, as two browsers
do, and have A act on an example. A sees what A did; B opens the example as it
ships; and the example's spec and manifest on disk, and the dataset stores of
the guests' account and of Curio's, are byte for byte what they were.

The sandbox is a fake: each node's run answers an artifact the store holds for
that node, written beforehand as a run writes it, so a run's output can be
installed as a run's is. A play is posted as the canvas posts it.
"""
from __future__ import annotations

import hashlib
import io
import json

import pandas as pd
import pytest

from utk_curio.backend import config
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.projects import storage
from utk_curio.backend.app.runs import kept
from utk_curio.backend.app.runs.models import KeptStepOutput
from utk_curio.backend.tests._support.curio_account import CURIO_TOKEN, curios_dataflow, hosted_guests
from utk_curio.backend.tests.test_datasets.computed_test_helpers import (
    auth_headers,
    store_sandbox_artifact,
)
from utk_curio.common.kept_sessions import is_kept_session

#: Two visitors' sign-ins to the shared guest account.
VISITOR_A = "hosted-guest-visitor-a"
VISITOR_B = "hosted-guest-visitor-b"
CODE = "curio.builtin/python-computation"
#: A dataset of the Data Catalog the example ships with, and its folder.
SHIPPED = "data.test.park-shade"
SHIPPED_DIR = f"{SHIPPED}@1"


class _Reply:
    status_code = 200
    ok = True
    text = ""
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=1):
        yield json.dumps(self._payload).encode("utf-8")

    def close(self):
        pass


@pytest.fixture()
def app(tmp_curio, monkeypatch):
    """The app on a fresh workspace whose store a test writes artifacts to,
    as a run writes them."""
    from utk_curio.backend.app import create_app
    from utk_curio.backend.extensions import db as _db
    from utk_curio.backend.tests._unit_fixtures import TestConfig
    from utk_curio.sandbox.util.db import release_connection

    release_connection()
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_curio / ".curio" / "data"))
    application = create_app(TestConfig)
    with application.app_context():
        _db.create_all()
        yield application
        _db.session.remove()
        _db.drop_all()
    release_connection()


@pytest.fixture()
def sandbox(app, monkeypatch):
    """The sandbox as these plays meet it: a node's run answers the artifact
    the store holds for it (``artifacts``), which is all its session made; a
    read is noted with the session it names."""
    from utk_curio.backend.app.api import routes as api_routes
    from utk_curio.backend.app.execution import node_exec

    state = {
        "runs": {}, "made": {}, "reads": [],
        "artifacts": {
            node: store_sandbox_artifact(pd.DataFrame({"node": [node], "value": [i]}), node_id=node)
            for i, node in enumerate(("a", "b"))
        },
    }

    def run(method, path, **kwargs):
        body = json.loads(kwargs["data"])
        node = body["code"].split("# node ", 1)[1].split("\n", 1)[0]
        state["runs"][node] = body
        made = state["artifacts"][node]
        state["made"][body["session_id"]] = made
        return _Reply({"stdout": [], "stderr": "", "output": {"path": made, "dataType": "dataframe"}})

    def sessions(method, path, **kwargs):
        named = json.loads(kwargs["data"])["sessionIds"]
        if path.endswith("/describe"):
            return _Reply({"sessions": {s: {"bytes": 10, "ids": [state["made"].get(s, "")]} for s in named}})
        return _Reply({"forgotten": len(named)})

    def read(method, path, *, label, timeout, **kwargs):
        state["reads"].append(kwargs["params"])
        return _Reply({"rows": []})

    monkeypatch.setattr(node_exec, "sandbox_request", run)
    monkeypatch.setattr(kept, "sandbox_request", sessions)
    monkeypatch.setattr(api_routes, "_sandbox_call", read)
    return state


def _content(node: str) -> str:
    return f"# node {node}\nreturn input_0"


def _node(node: str) -> dict:
    return {"id": node, "type": CODE, "content": _content(node)}


@pytest.fixture()
def example(client, db, monkeypatch):
    """An example Curio's account owns, a to b. The visitors come with sign-in
    on, as on a Curio started with ``--deploy``, and each opens it once, as
    their canvases do, before anything is measured."""
    hosted_guests(VISITOR_A, VISITOR_B)
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    example_id = curios_dataflow(client, {
        "name": "Example",
        "spec": {"dataflow": {
            "name": "Example", "nodes": [_node("a"), _node("b")],
            "edges": [{"id": "a-b", "source": "a", "target": "b", "targetHandle": "in"}],
        }},
        "outputs": [],
    })
    for token in (VISITOR_A, VISITOR_B):
        _open(client, token, example_id)
    return example_id


def _as_a_play_posts(code: str) -> str:
    """``playIndent`` in ``PythonInterpreter.ts``."""
    return "".join("    " + line + "\n" for line in code.split("\n"))


def _play(client, token, project_id, node, *, inputs=(), content=None) -> dict:
    """The visitor signed in as *token* plays *node*, saving its output as a
    dataset as the canvas asks by default; the reply. *content* is the code
    it plays, :func:`_content` of *node* unless given."""
    body = {
        "code": _as_a_play_posts(content or _content(node)), "nodeType": f"{CODE}@1",
        "nodeId": node, "dataflowId": project_id,
        "input": {"path": inputs[0], "dataType": "dataframe"} if inputs else "",
        "saveOutputDataset": True,
    }
    if inputs:
        body["inputSlots"] = list(range(len(inputs)))
    resp = client.post("/processPythonCode", data=json.dumps(body), headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _open(client, token, project_id) -> dict:
    """The dataflow as the canvas of the visitor signed in as *token* opens it
    (``?results=last``)."""
    resp = client.get(f"/api/projects/{project_id}", query_string={"results": "last"},
                      headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()


def _results(client, token, project_id) -> dict:
    """``{node id: output}`` the canvas of *token*'s visitor opens with."""
    return {o["node_id"]: o["filename"] for o in _open(client, token, project_id)["outputs"]}


def _computed_in_the_store() -> list[str]:
    """The node outputs saved as datasets in the guest account's store, which
    every guest's Data Catalog lists."""
    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets

    return sorted(p.name for p in list_user_datasets(GUEST_KEY) if p.name.startswith("computed."))


def _key_of(example_id: str) -> str:
    """The key of the store that holds the example: its owner's, Curio's."""
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key
    from utk_curio.backend.extensions import db

    return _owner_user_dir_key(db.session.get(Project, example_id))


def _digests(example_id: str) -> dict:
    """The example's spec and manifest on disk, and every file of the guest
    account's dataset store and of the example's owner's, each by the digest
    of its bytes."""
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir

    folder = storage.project_dir(_key_of(example_id), example_id)
    files = {name: folder / name for name in (storage.SPEC_FILE, "manifest.json")}
    for key in dict.fromkeys((GUEST_KEY, _key_of(example_id))):
        store = user_datasets_dir(key)
        if store.is_dir():
            files.update({
                f"datasets/{key}/{path.relative_to(store).as_posix()}": path
                for path in store.rglob("*") if path.is_file() and not path.name.endswith(".lock")
            })
    return {
        name: hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        for name, path in sorted(files.items())
    }


def _copy_of(token: str, project_id: str) -> str:
    from utk_curio.backend.app.projects import visitor_copies

    return visitor_copies.copy_id(token, project_id)


def test_a_hosted_guests_play_adds_nothing_to_the_shared_data_catalog(client, example, sandbox):
    before = _digests(example)

    reply = _play(client, VISITOR_A, example, "a")

    # The guests' Data Catalog is every guest's: B's "Saved outputs" would
    # list it.
    assert reply["installedDataset"] is None
    assert _computed_in_the_store() == []
    assert _digests(example) == before


def test_a_hosted_guests_results_reopen_for_them_alone(client, example, sandbox):
    before = _digests(example)
    made_a = sandbox["artifacts"]["a"]
    made_b = sandbox["artifacts"]["b"]

    _play(client, VISITOR_A, example, "a")
    _play(client, VISITOR_A, example, "b", inputs=[made_a])

    # The next guest opens the example as it ships, with none of A's results.
    assert _results(client, VISITOR_B, example) == {}
    # A's canvas opens with them: b read a's output, which A's play kept.
    assert is_kept_session(sandbox["runs"]["b"]["session_id"])
    assert _results(client, VISITOR_A, example) == {"a": made_a, "b": made_b}
    # Nothing is kept on the example itself.
    assert KeptStepOutput.query.filter_by(project_id=example).count() == 0
    assert _digests(example) == before


def test_another_hosted_guest_reads_none_of_a_guests_results(client, example, sandbox):
    before = _digests(example)
    made_a = sandbox["artifacts"]["a"]
    _play(client, VISITOR_A, example, "a")

    for read in (f"/api/projects/{example}/outputs/get", "/get"):
        client.get(read, query_string={"fileName": made_a}, headers=auth_headers(VISITOR_B))
        # B reads under B's own sign-in, never under the session A's play kept.
        assert sandbox["reads"][-1]["sessionId"] == VISITOR_B, read
        client.get(read, query_string={"fileName": made_a}, headers=auth_headers(VISITOR_A))
        assert is_kept_session(sandbox["reads"][-1]["sessionId"]), read
    assert _digests(example) == before


def test_a_hosted_guests_run_outcomes_are_recorded_on_their_copy(client, example, sandbox):
    from utk_curio.backend.app.execution import runtime_journal

    before = _digests(example)
    _play(client, VISITOR_A, example, "a")

    # The runtime journal agents and node bodies read is A's copy's.
    assert runtime_journal.read_record(GUEST_KEY, example, "a") is None
    assert runtime_journal.read_record(_key_of(example), example, "a") is None
    assert runtime_journal.read_record(GUEST_KEY, _copy_of(VISITOR_A, example), "a")["status"] == "ok"

    def recorded(token, node):
        resp = client.get("/nodeRuntime", query_string={"dataflowId": example, "nodeId": node},
                          headers=auth_headers(token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()

    assert recorded(VISITOR_A, "a")["run"]["status"] == "ok"
    assert recorded(VISITOR_B, "a")["run"] is None

    # A render a node reports from the browser is recorded on its guest's
    # copy, and nowhere for a guest who has none.
    for token, said in ((VISITOR_B, "B's chart failed"), (VISITOR_A, "A's chart failed")):
        resp = client.post("/nodeRuntime", data=json.dumps({
            "dataflowId": example, "nodeId": "b", "status": "error", "message": said,
        }), headers=auth_headers(token))
        assert resp.status_code == 204, resp.get_data(as_text=True)
    assert runtime_journal.read_render_record(GUEST_KEY, example, "b") is None
    assert runtime_journal.read_render_record(_key_of(example), example, "b") is None
    assert recorded(VISITOR_A, "b")["render"]["stderrTail"] == "A's chart failed"
    assert recorded(VISITOR_B, "b")["render"] is None
    assert _digests(example) == before


@pytest.fixture()
def datasets(client, example, tmp_path, monkeypatch):
    """The example ships with a Data Catalog dataset, which the guest
    account's store holds once a visitor opened it, and the store holds a file
    someone uploaded too. Both are in place, and each visitor has opened the
    example again, with its Data Catalog, whose first listing marks the store,
    before anything is measured. The upload's id."""
    catalog = tmp_path / "catalog"
    folder = catalog / SHIPPED_DIR
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "park_shade.csv").write_text("design,shade\nlawn,0.1\ntrees,0.6\n", encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps({
        "id": SHIPPED, "name": "Park area in shade", "version": "1.0.0", "format": "csv",
        "description": "A test table.", "publisher": "Curio", "license": "MIT", "tags": ["csv"],
        "dataFile": "data/park_shade.csv", "compatibility": {"major": 1}, "sourceLabel": "Test tables",
        "rowCount": 2, "featureCount": None, "schema": None,
        "createdAt": "2026-10-17T00:00:00Z", "updatedAt": "2026-10-17T00:00:00Z",
    }), encoding="utf-8")
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    shipped = client.post(f"/api/dataflows/{example}/datasets/install", data=json.dumps({"datasetId": SHIPPED}),
                          headers=auth_headers(CURIO_TOKEN))
    assert shipped.status_code == 200, shipped.get_data(as_text=True)
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    uploaded = client.post(
        "/api/datasets/import", headers={"Authorization": f"Bearer {VISITOR_A}"},
        data={"file": (io.BytesIO(b"tree,height\noak,12\n"), "trees.csv")}, content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201, uploaded.get_data(as_text=True)
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    for token in (VISITOR_A, VISITOR_B):
        _open(client, token, example)
        assert _listed_as_installed(client, token, example, SHIPPED)
    return uploaded.get_json()["id"]


def _in_the_dataflow(client, token, project_id) -> list[str]:
    """The datasets the canvas of *token*'s visitor opens the dataflow with."""
    spec = _open(client, token, project_id)["spec"]
    return [r["datasetId"] for r in (spec.get("dataflow") or {}).get("datasets") or []]


def _listed_as_installed(client, token, project_id, dataset_id) -> bool:
    """Whether *token*'s visitor's Data Catalog lists *dataset_id* as in the
    dataflow."""
    resp = client.get("/api/datasets/catalog", query_string={"dataflowId": project_id, "includeHub": "true"},
                      headers=auth_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return any(i.get("id") == dataset_id and i.get("installed") is True for i in resp.get_json()["items"])


def test_a_hosted_guests_datasets_change_their_copy_alone(client, example, datasets):
    uploaded = datasets
    before = _digests(example)

    added = client.post(f"/api/dataflows/{example}/datasets/install", data=json.dumps({"datasetId": uploaded}),
                        headers=auth_headers(VISITOR_A))
    assert added.status_code == 200, added.get_data(as_text=True)

    # B opens the example with the datasets it ships with, and A with A's.
    assert _in_the_dataflow(client, VISITOR_B, example) == [SHIPPED]
    assert _in_the_dataflow(client, VISITOR_A, example) == [SHIPPED, uploaded]
    assert _listed_as_installed(client, VISITOR_A, example, uploaded)
    assert not _listed_as_installed(client, VISITOR_B, example, uploaded)

    for dataset_id in (SHIPPED, uploaded):
        removed = client.delete(f"/api/dataflows/{example}/datasets/{dataset_id}", headers=auth_headers(VISITOR_A))
        assert removed.status_code == 200, removed.get_data(as_text=True)

    assert _in_the_dataflow(client, VISITOR_A, example) == []
    assert not _listed_as_installed(client, VISITOR_A, example, SHIPPED)
    assert _in_the_dataflow(client, VISITOR_B, example) == [SHIPPED]
    assert _listed_as_installed(client, VISITOR_B, example, SHIPPED)
    # The upload A took out of A's copy stays in the store every guest reads.
    assert _digests(example) == before


def test_a_hosted_guests_rename_names_their_copy_alone(client, db, example):
    from utk_curio.backend.app.projects.models import Project

    before = _digests(example)

    renamed = client.put(f"/api/projects/{example}", data=json.dumps({"name": "Mine"}),
                         headers=auth_headers(VISITOR_A))

    assert renamed.status_code == 200, renamed.get_data(as_text=True)
    assert renamed.get_json()["name"] == "Mine"
    mine, theirs = _open(client, VISITOR_A, example), _open(client, VISITOR_B, example)
    assert (mine["project"]["name"], mine["spec"]["dataflow"]["name"]) == ("Mine", "Mine")
    assert (theirs["project"]["name"], theirs["spec"]["dataflow"]["name"]) == ("Example", "Example")
    assert db.session.get(Project, example).name == "Example"
    assert _digests(example) == before


def test_a_hosted_guests_results_go_with_the_copies_when_the_server_starts(client, example, sandbox):
    from utk_curio.backend.app.projects import visitor_copies

    before = _digests(example)
    _play(client, VISITOR_A, example, "a")

    assert visitor_copies.drop_all() == 1

    assert KeptStepOutput.query.filter_by(project_id=_copy_of(VISITOR_A, example)).count() == 0
    # The same sign-in's next copy starts from the example as it ships, with
    # none of the results its last one held.
    renamed = client.put(f"/api/projects/{example}", data=json.dumps({"name": "Mine"}),
                         headers=auth_headers(VISITOR_A))
    assert renamed.status_code == 200, renamed.get_data(as_text=True)
    assert _results(client, VISITOR_A, example) == {}
    assert _digests(example) == before


def test_another_guest_never_copies_a_guests_copy(client, example, sandbox):
    """A's copy, named by its id, is no dataflow of B's: B's requests neither
    copy it for B nor read it as theirs."""
    from utk_curio.backend.app.projects import visitor_copies
    from utk_curio.backend.app.projects.repositories import NotFoundError
    from utk_curio.backend.app.users.repositories import user_by_username

    _play(client, VISITOR_A, example, "a")
    a_copy = _copy_of(VISITOR_A, example)
    assert visitor_copies.is_copy(a_copy), "A's play made no copy, so this proves nothing"
    guest = user_by_username(config.CURIO_SHARED_GUEST_USERNAME)

    for make in (True, False):
        with pytest.raises(NotFoundError):
            visitor_copies.for_request(guest, a_copy, make=make, sign_in=VISITOR_B)
    assert not visitor_copies.is_copy(visitor_copies.copy_id(VISITOR_B, a_copy))
    # B's own copy of the example is made for B as before.
    own = visitor_copies.for_request(guest, example, make=True, sign_in=VISITOR_B)
    assert own == _copy_of(VISITOR_B, example)


def test_another_guest_reads_no_record_of_a_guests_copy(client, example, sandbox):
    """B, naming A's copy by its id, reads none of the runtime journal A's
    node bodies and agents read, and writes nothing to it."""
    _play(client, VISITOR_A, example, "a")
    reported = client.post("/nodeRuntime", data=json.dumps({
        "dataflowId": example, "nodeId": "a", "status": "error", "message": "A's chart failed",
    }), headers=auth_headers(VISITOR_A))
    assert reported.status_code == 204, reported.get_data(as_text=True)
    a_copy = _copy_of(VISITOR_A, example)

    def recorded(token, dataflow_id):
        resp = client.get("/nodeRuntime", query_string={"dataflowId": dataflow_id, "nodeId": "a"},
                          headers=auth_headers(token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()

    mine = recorded(VISITOR_A, example)
    assert mine["run"]["status"] == "ok"
    assert mine["render"]["stderrTail"] == "A's chart failed"
    theirs = recorded(VISITOR_B, a_copy)
    assert (theirs["run"], theirs["render"]) == (None, None)
    written = client.post("/nodeRuntime", data=json.dumps({
        "dataflowId": a_copy, "nodeId": "a", "status": "error", "message": "B's chart failed",
    }), headers=auth_headers(VISITOR_B))
    assert written.status_code == 204, written.get_data(as_text=True)
    assert recorded(VISITOR_A, example)["render"]["stderrTail"] == "A's chart failed"


def test_another_guests_play_naming_a_guests_copy_writes_nothing_of_theirs(client, example, sandbox):
    """B's play that names A's copy by its id keeps nothing on it, records
    nothing in its journal, and adds no dataset to the store under its id,
    which A's Data Catalog lists."""
    from utk_curio.backend.app.execution import runtime_journal

    made_a = sandbox["artifacts"]["a"]
    _play(client, VISITOR_A, example, "a")
    a_copy = _copy_of(VISITOR_A, example)
    assert runtime_journal.read_record(GUEST_KEY, a_copy, "a")["status"] == "ok"

    reply = _play(client, VISITOR_B, a_copy, "b")

    assert runtime_journal.read_record(GUEST_KEY, a_copy, "b") is None
    assert reply["installedDataset"] is None
    assert _computed_in_the_store() == []
    assert _results(client, VISITOR_A, example) == {"a": made_a}


def test_no_one_reads_a_guests_results_through_a_dashboard_naming_its_copy(client, example, sandbox):
    """A's results are read on A's own dashboard of the example, never
    through the dashboard's output routes naming A's copy by its id, by B or
    by a visitor who sends no sign-in."""
    made_a = sandbox["artifacts"]["a"]
    _play(client, VISITOR_A, example, "a")
    a_copy = _copy_of(VISITOR_A, example)

    mine = client.get(f"/api/projects/{example}/dashboard/outputs/get", query_string={"fileName": made_a},
                      headers=auth_headers(VISITOR_A))
    assert mine.status_code == 200, mine.get_data(as_text=True)
    assert is_kept_session(sandbox["reads"][-1]["sessionId"])
    reads = len(sandbox["reads"])
    for headers in (auth_headers(VISITOR_B), {}):
        resp = client.get(f"/api/projects/{a_copy}/dashboard/outputs/get", query_string={"fileName": made_a},
                          headers=headers)
        assert resp.status_code == 404, resp.get_data(as_text=True)
    assert len(sandbox["reads"]) == reads
