"""Save a copy brings the saved outputs of the dataflow it copies.

File > Save a copy makes a new dataflow from the tab and names the outputs the
tab shows. A save installs only the outputs its caller may read (#1150), so a
copy of a dataflow another account shared came with none of its saved
outputs; before that, an output came only while the store still held it,
which it does for seven days (#1141). Now the create names the dataflow it
copies (``copy_of``), and each node whose output is the one that dataflow
saved gets that saved output, copied from its owner's Data Catalog into the
copying account's as Duplicate copies one: its files linked, its manifest
naming the copy's dataflow and node. So the copy reads it after the store
and the owner have let theirs go. Anyone who may open a dataflow may read its
saved outputs (``load_shared_project``), and what its runs kept: a result it
did not save is installed from the store, as a save installs one, but for one
a person's saved key made, which is theirs alone.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pandas as pd
import pytest

from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

#: The warning a save gives an output it cannot install.
MISSING = "output artifact not found at save time"
TABLE_ZONE = "Bob's table zone"
BUNDLE_ZONE = "Bob's bundle zone"
NODES = ("table-node", "bundle-node")


def _spec(name, *nodes):
    return {"dataflow": {
        "name": name,
        "nodes": [{"id": node, "type": "curio.builtin/python-computation"} for node in nodes],
        "edges": [],
    }}


def _account(db, username, token):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=token))
    db.session.commit()
    return user


def _stored(value, session):
    """*value* as a node run stored it in *session*: its artifact id."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, node_id="n", session_id=session)


def _ref(node_id, art_id, data_type="dataframe"):
    return {"node_id": node_id, "filename": art_id, "data_type": data_type}


def _create(client, token, name, spec, outputs, **extra) -> dict:
    resp = client.post(
        "/api/projects",
        data=json.dumps({"name": name, "spec": spec, "outputs": outputs, **extra}),
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()


def _kept_by(db, project_id, node_id, art_id, session, step, *, private_to=None):
    """*art_id*, made in the kept session *session*, kept for the runs of
    *project_id*'s owner as a run of *step* keeps it (:func:`_steps_of`), for
    whoever opens it, or for *private_to* alone."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now

    now = naive_utc_now()
    key, made_from = step
    db.session.add(KeptStepOutput(
        project_id=project_id, node_id=node_id, step_key=key, made_from=made_from, session_id=session,
        output=json.dumps({"path": art_id, "dataType": "dataframe"}), output_path=art_id,
        artifact_ids=json.dumps([art_id]), private_to=private_to, made_by=kept.MADE_BY_OWNER,
        created_at=now, used_at=now,
    ))
    db.session.commit()


def _steps_of(user, project_id, spec) -> dict:
    """``{node: (the key a run of it on *project_id*, *user*'s, keeps its output
    under, and what makes that output)}``, none of the nodes of *spec* reading
    another."""
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.runs.reopen import _Steps

    steps = _Steps(user, _user_dir_key(user), project_id, spec, browser=True)
    return {node: (key, made_from) for node, _step, key, made_from in steps.told({}, {})}


def _forget_the_store():
    """What the store's sweep does to every output once its days are up."""
    from utk_curio.sandbox.util import parsers

    parsers.forget_made_before(int((time.time() + 3 * 24 * 3600) * 1000))


def _outputs(body) -> list:
    return sorted(output["node_id"] for output in body["outputs"])


def _warnings(body) -> dict:
    return {warning["node_id"]: warning["reason"] for warning in body["dataset_install_warnings"]}


def _no_dataset_of(user, project_id, node_id) -> bool:
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    return not dataset_dir(str(user.id), f"{computed_dataset_id(node_id, project_id)}@1").exists()


@pytest.fixture()
def bobs(client, db):
    """Bob's dataflow, which saved a table and a bundle from his own runs."""
    token = "bob-token-789"
    bob = _account(db, "bob", token)
    table = _stored(pd.DataFrame({"zone": [TABLE_ZONE, "South"], "pm25": [12.1, 9.8]}), token)
    bundle = _stored((pd.DataFrame({"zone": [BUNDLE_ZONE]}), pd.DataFrame({"n": [1, 2]})), token)
    saved = [_ref("table-node", table), _ref("bundle-node", bundle, "outputs")]
    body = _create(client, token, "Bob's dataflow", _spec("Bob's dataflow", *NODES), saved)
    assert _outputs(body) == sorted(NODES), body
    return SimpleNamespace(id=body["id"], user=bob, token=token, refs=saved)


def _shared_outputs(client, project_id) -> list:
    """The outputs a tab showing the dataflow's share link holds."""
    resp = client.get(f"/api/projects/{project_id}/shared")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return resp.get_json()["outputs"]


def _save_a_copy(client, token, source_id, outputs) -> dict:
    name = "Bob's dataflow (copy)"
    return _create(client, token, name, _spec(name, *NODES), outputs, copy_of=source_id)


def _reads_both(client, token, copy_id):
    """The copy's two saved outputs, listed and read in the Data Catalog of
    the account *token* signs in to."""
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    table_id, bundle_id = (computed_dataset_id(node, copy_id) for node in NODES)
    listing = client.get("/api/datasets/catalog?includeHub=true", headers=auth_headers(token))
    assert listing.status_code == 200, listing.get_data(as_text=True)
    items = {item["id"]: item for item in listing.get_json()["items"]}
    assert table_id in items and bundle_id in items, sorted(items)
    assert items[table_id]["producerDataflowId"] == items[bundle_id]["producerDataflowId"] == copy_id

    table = client.get(f"/api/datasets/{table_id}/preview", headers=auth_headers(token))
    download = client.get(f"/api/datasets/{table_id}/download", headers=auth_headers(token))
    bundle = client.get(f"/api/datasets/{bundle_id}/preview", headers=auth_headers(token))
    assert table.status_code == download.status_code == bundle.status_code == 200
    assert TABLE_ZONE in table.get_data(as_text=True)
    assert TABLE_ZONE in download.get_data(as_text=True)
    assert bundle.get_json().get("bundle") is True
    assert BUNDLE_ZONE in bundle.get_data(as_text=True)


# -- Another account's dataflow ---------------------------------------------------

def test_a_copy_of_another_accounts_dataflow_brings_its_saved_outputs(client, user_and_token, bobs):
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.projects import services, storage

    alice, token = user_and_token
    copy = _save_a_copy(client, token, bobs.id, _shared_outputs(client, bobs.id))

    assert _warnings(copy) == {}
    assert _outputs(copy) == sorted(NODES)
    _reads_both(client, token, copy["id"])
    alice_key, bob_key = services._user_dir_key(alice), services._user_dir_key(bobs.user)
    for ref in bobs.refs:
        copied = storage.saved_output_file(alice_key, copy["id"], ref["filename"])
        theirs = storage.saved_output_file(bob_key, bobs.id, ref["filename"])
        assert copied is not None and theirs is not None
        assert Path(copied.path).resolve().is_relative_to(user_datasets_dir(alice_key).resolve())
        assert os.path.samefile(copied.path, theirs.path)


def test_the_copy_reads_its_outputs_once_the_store_and_their_owner_let_go(client, user_and_token, bobs):
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    _, token = user_and_token
    copy = _save_a_copy(client, token, bobs.id, _shared_outputs(client, bobs.id))
    assert _outputs(copy) == sorted(NODES), copy

    _forget_the_store()
    _reads_both(client, token, copy["id"])

    for node in NODES:
        resp = client.delete(f"/api/datasets/{computed_dataset_id(node, bobs.id)}", headers=auth_headers(bobs.token))
        assert resp.status_code == 200, resp.get_data(as_text=True)
    _reads_both(client, token, copy["id"])
    reopened = client.get(f"/api/projects/{copy['id']}", headers=auth_headers(token))
    assert reopened.status_code == 200, reopened.get_data(as_text=True)
    assert _outputs(reopened.get_json()) == sorted(NODES)


def _saved_files(user, project_id) -> dict:
    """Every file of *project_id*'s two saved datasets in *user*'s store, by
    path, with its bytes."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id

    files = {}
    for node in NODES:
        folder = dataset_dir(str(user.id), f"{computed_dataset_id(node, project_id)}@1")
        files.update({path: path.read_bytes() for path in folder.rglob("*") if path.is_file()})
    return files


def test_saving_the_copy_leaves_the_owners_files_as_they_were(client, user_and_token, bobs):
    """The copy's files are the owner's, linked: renaming the copy and saving
    it with the same outputs rewrites no file of the owner's datasets."""
    _, token = user_and_token
    copy = _save_a_copy(client, token, bobs.id, _shared_outputs(client, bobs.id))
    assert _outputs(copy) == sorted(NODES), copy
    before = _saved_files(bobs.user, bobs.id)

    resaved = client.put(
        f"/api/projects/{copy['id']}",
        data=json.dumps({"name": "Alice's own copy", "outputs": copy["outputs"]}),
        headers=auth_headers(token),
    )

    assert resaved.status_code == 200, resaved.get_data(as_text=True)
    assert _warnings(resaved.get_json()) == {}
    assert _saved_files(bobs.user, bobs.id) == before
    _reads_both(client, token, copy["id"])


def test_a_copy_brings_the_results_the_dataflows_runs_kept(client, db, user_and_token, bobs, monkeypatch):
    """guard, the owner's rule: whoever opens the dataflow reads its results,
    so a copy brings a newer result kept for a node that saved one, and one
    kept for a node that saved none, each in its owner's account, and reads
    them once the store lets go of Bob's. One his saved key made is his alone,
    and does not come."""
    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.backend.tests._support import sandbox_reads
    from utk_curio.common.kept_sessions import account_of, new_session_id

    sandbox_reads.every_call_answered_here(monkeypatch)
    alice, token = user_and_token
    name = "A copy of what Bob's runs kept"
    spec = _spec(name, *NODES, "kept-node", "keyed-node")
    for node in spec["dataflow"]["nodes"]:
        node["content"] = f"return '{node['id']}'"
    steps, made = _steps_of(bobs.user, bobs.id, spec), {}
    for node, rows, private_to in (
        ("table-node", {"zone": ["Bob's kept zone"]}, None), ("kept-node", {"zone": ["Bob's unsaved zone"]}, None),
        ("keyed-node", {"zone": ["Bob's keyed zone"]}, "owner"),
    ):
        session = new_session_id()
        made[node] = _stored(pd.DataFrame(rows), session)
        _kept_by(db, bobs.id, node, made[node], session, steps[node], private_to=private_to)

    copy = _create(
        client, token, name, spec, [_ref(node, artifact) for node, artifact in made.items()], copy_of=bobs.id,
    )

    assert (_outputs(copy), _warnings(copy)) == (["kept-node", "table-node"], {"keyed-node": MISSING})
    assert _no_dataset_of(alice, copy["id"], "keyed-node")
    assert {
        entry.node_id: account_of(entry.session_id) for entry in KeptStepOutput.query.filter_by(project_id=copy["id"])
    } == dict.fromkeys(("table-node", "kept-node"), str(alice.id))
    _forget_the_store()
    for node, zone in (("table-node", "Bob's kept zone"), ("kept-node", "Bob's unsaved zone")):
        rows = client.get(f"/api/datasets/{computed_dataset_id(node, copy['id'])}/preview", headers=auth_headers(token))
        assert (rows.status_code, zone in rows.get_data(as_text=True)) == (200, True), (node, rows.status_code)


def test_a_copy_of_no_dataflow_or_of_a_name_it_did_not_save_brings_nothing(client, user_and_token, bobs):
    alice, token = user_and_token
    table = bobs.refs[0]["filename"]
    never_saved = _stored(pd.DataFrame({"zone": ["Bob's unsaved zone"]}), bobs.token)

    from_nowhere = _save_a_copy(client, token, str(uuid4()), bobs.refs)
    not_saved = _save_a_copy(client, token, bobs.id, [
        # A name Bob made but never saved, and the name his dataflow saved
        # for the other node.
        _ref("table-node", never_saved), _ref("bundle-node", table),
    ])

    for copy in (from_nowhere, not_saved):
        assert _outputs(copy) == []
        assert _warnings(copy) == {"table-node": MISSING, "bundle-node": MISSING}
        assert all(_no_dataset_of(alice, copy["id"], node) for node in NODES)


# -- The owner's own dataflow -----------------------------------------------------

def test_an_owners_copy_of_their_own_dataflow_links_its_saved_outputs(client, bobs):
    """The same path, with nothing read from the store, which has forgotten
    the outputs by then."""
    from utk_curio.backend.app.projects import services, storage

    _forget_the_store()
    copy = _save_a_copy(client, bobs.token, bobs.id, bobs.refs)

    assert _warnings(copy) == {}
    assert _outputs(copy) == sorted(NODES)
    bob_key = services._user_dir_key(bobs.user)
    for ref in bobs.refs:
        copied = storage.saved_output_file(bob_key, copy["id"], ref["filename"])
        source = storage.saved_output_file(bob_key, bobs.id, ref["filename"])
        assert copied is not None and source is not None
        assert copied.path != source.path
        assert os.path.samefile(copied.path, source.path)
