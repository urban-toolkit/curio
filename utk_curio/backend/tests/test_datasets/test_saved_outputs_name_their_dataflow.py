"""The Data Catalog says which dataflow saved an output.

An output a node saves takes the node's name, and a copy of a dataflow has the
same nodes, so the outputs of two copies read the same in the catalog. The
listing says of each output one of the caller's own dataflows saved which one
(``fromDataflow``): by the name that dataflow has now, or, once it was deleted,
by the one it had. The search finds an output by it. It says nothing of a
dataset another account published, before the caller adds it and after, nor of
one an editor reads from the owner's store, nor of one copied from another
account, whose record leaves that account's dataflow out. The details say of
such a dataset which kind of node made it, and in no dataflow.
"""
from __future__ import annotations

import dataclasses
import json

import pandas as pd
import pytest

from utk_curio.backend.app.datasets.install.installer import computed_dataset_id, install_computed_file_for_node
from utk_curio.backend.tests._support.curio_account import guest_writes, hosted_guests, signed_in_as_curio
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

NODE = "fixed-network"
CODE = "curio.builtin/python-computation"


def _saved_by(client, token, name) -> tuple[str, str]:
    """A dataflow called *name* whose node saved a table: ``(its id, the
    saved output's)``."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    table = save_to_duckdb(pd.DataFrame({"segment_id": ["s1"]}), node_id=NODE, session_id=token)
    created = client.post("/api/projects", data=json.dumps({
        "name": name,
        "spec": {"dataflow": {"name": name, "nodes": [{"id": NODE, "type": CODE, "content": ""}], "edges": []}},
        "outputs": [{"node_id": NODE, "filename": table, "data_type": "dataframe"}],
    }), headers=auth_headers(token))
    assert created.status_code == 201, created.get_data(as_text=True)
    project_id = created.get_json()["id"]
    return project_id, computed_dataset_id(NODE, project_id)


def _said(client, token, **query) -> dict:
    """What the listing says of the dataflow behind each dataset, by its id."""
    listed = client.get("/api/datasets/catalog", query_string=query, headers=auth_headers(token))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    return {item["id"]: item["fromDataflow"] for item in listed.get_json()["items"]}


def _generated_by(client, token, dataset_id, **query) -> tuple[str | None, str | None]:
    """What the details' Lineage tab says made the dataset *dataset_id*: the
    kind of its node, and the name of the dataflow that node is in."""
    item = client.get(f"/api/datasets/{dataset_id}", query_string=query, headers=auth_headers(token)).get_json()
    return item["producerNodeType"], item["producerDataflowName"]


def _asked(client, method, url, token, body=None):
    answered = client.open(url, method=method, data=json.dumps(body or {}), headers=auth_headers(token))
    assert answered.status_code < 300, answered.get_data(as_text=True)
    return answered.get_json(silent=True)


@pytest.fixture()
def bob(db):
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token="bobs-sign-in"))
    db.session.commit()
    return "bobs-sign-in"


def test_the_outputs_of_two_copies_name_the_dataflow_each_comes_from(client, user_and_token):
    _, token = user_and_token
    source, output = _saved_by(client, token, "West Loop review")
    copy = _asked(client, "POST", f"/api/projects/{source}/duplicate", token)["id"]
    copied = computed_dataset_id(NODE, copy)

    said = _said(client, token)

    assert said[output] == {"id": source, "name": "West Loop review", "deleted": False}
    assert said[copied] == {"id": copy, "name": "West Loop review (copy)", "deleted": False}
    # The list beside the canvas asks for one dataflow's own datasets.
    assert _said(client, token, dataflowId=copy, includeHub="false")[copied]["name"] == "West Loop review (copy)"


def test_an_output_says_the_name_its_dataflow_has_now(client, user_and_token):
    _, token = user_and_token
    project, output = _saved_by(client, token, "West Loop review")
    _asked(client, "PUT", f"/api/projects/{project}", token, {"name": "West Loop, second reader"})

    assert _said(client, token)[output] == {"id": project, "name": "West Loop, second reader", "deleted": False}


def test_an_output_whose_dataflow_was_deleted_says_so_by_the_name_it_had(client, user_and_token):
    _, token = user_and_token
    project, output = _saved_by(client, token, "West Loop review")
    _asked(client, "DELETE", f"/api/projects/{project}", token)

    assert _said(client, token)[output] == {"id": project, "name": "West Loop review", "deleted": True}


def test_the_search_finds_an_output_by_its_dataflows_name(client, user_and_token):
    _, token = user_and_token
    _, wanted = _saved_by(client, token, "West Loop, second reader")
    _, other = _saved_by(client, token, "West Loop review")

    found = _said(client, token, q="second reader")

    assert wanted in found and other not in found


def test_a_published_output_names_its_dataflow_to_nobody_but_its_owner(client, user_and_token, bob, tmp_path, monkeypatch):
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(tmp_path / "catalog"))
    _, token = user_and_token
    project, output = _saved_by(client, token, "West Loop review")
    published = _asked(client, "POST", "/api/datasets/publish", token, {"datasetId": output, "dataflowId": project})["id"]

    assert _said(client, bob)[published] is None
    assert _generated_by(client, bob, published) == (CODE, None)
    own, _ = _saved_by(client, bob, "Bob's dataflow")
    _asked(client, "POST", f"/api/dataflows/{own}/datasets/install", bob, {"datasetId": published})
    assert _said(client, bob)[published] is None
    assert _said(client, bob, dataflowId=own, includeHub="false")[published] is None
    assert _generated_by(client, bob, published, dataflowId=own) == (CODE, None)
    assert _said(client, token)[output] == {"id": project, "name": "West Loop review", "deleted": False}
    assert _generated_by(client, token, output) == (CODE, "West Loop review")


def test_an_editor_is_not_told_the_owners_other_dataflow(client, user_and_token, bob):
    _, token = user_and_token
    project, output = _saved_by(client, token, "The owner's own notes")
    shared, _ = _saved_by(client, token, "West Loop review")
    _asked(client, "POST", f"/api/dataflows/{shared}/datasets/install", token, {"datasetId": output})
    _asked(client, "POST", f"/api/projects/{shared}/editors", token, {"username": "bob"})

    assert _said(client, token, dataflowId=shared, includeHub="false")[output]["id"] == project
    assert _said(client, bob, dataflowId=shared, includeHub="false")[output] is None
    assert _generated_by(client, token, output, dataflowId=shared) == (CODE, "The owner's own notes")
    assert _generated_by(client, bob, output, dataflowId=shared) == (CODE, None)


def test_a_dataset_that_a_copy_of_a_dataflow_brings_names_none_of_the_other_accounts(client, user_and_token, bob):
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest, write_manifest
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.repositories import index
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.users.models import User

    _, token = user_and_token
    private, output = _saved_by(client, token, "The owner's own notes")
    shared, _ = _saved_by(client, token, "West Loop review")
    _asked(client, "POST", f"/api/dataflows/{shared}/datasets/install", token, {"datasetId": output})
    # Bob, who has the link, saves a copy: the dataset it lists comes along.
    spec = _asked(client, "GET", f"/api/projects/{shared}/shared", bob)["spec"]
    copy = _asked(client, "POST", "/api/projects", bob, {
        "name": "West Loop review (copy)", "spec": spec, "copy_of": shared, "outputs": [],
    })["id"]

    def bob_is_told_nothing():
        assert _said(client, bob)[output] is None
        assert _said(client, bob, dataflowId=copy, includeHub="false")[output] is None
        assert _generated_by(client, bob, output, dataflowId=copy) == (CODE, None)
        assert output not in _said(client, bob, q="own notes")

    bob_is_told_nothing()
    key = _user_dir_key(User.query.filter_by(username="bob").one())
    folder = dataset_dir(key, f"{output}@1")
    record = load_dataset_manifest(folder)
    assert (record.producer_node_id, record.producer_dataflow_id, record.producer_dataflow_name) == (NODE, None, None)
    # Nor by the record of a copy made before, which held the dataflow.
    write_manifest(
        dataclasses.replace(record, producer_dataflow_id=private, producer_dataflow_name="The owner's own notes"), folder,
    )
    index.safe_upsert_from_dir(key, folder)
    bob_is_told_nothing()


def test_an_editors_dataset_the_owner_adds_names_none_of_the_editors_dataflows(client, user_and_token, bob):
    _, token = user_and_token
    shared, _ = _saved_by(client, token, "West Loop review")
    _asked(client, "POST", f"/api/projects/{shared}/editors", token, {"username": "bob"})
    drafts, output = _saved_by(client, bob, "Bob's drafts")
    requests = f"/api/dataflows/{shared}/datasets/requests"
    request = _asked(client, "POST", requests, bob, {"datasetId": output})["request"]
    _asked(client, "POST", f"{requests}/{request['proposalId']}/apply", token)

    assert _said(client, token)[output] is None
    assert _said(client, bob)[output] == {"id": drafts, "name": "Bob's drafts", "deleted": False}


def test_a_hosted_guests_copy_which_is_no_row_is_not_said_deleted(client, db, monkeypatch):
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY

    hosted_guests("a-guest")
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    example, _ = _saved_by(client, signed_in_as_curio()[1], "Example")
    copy = guest_writes("a-guest", example)
    install_computed_file_for_node(
        GUEST_KEY, b'{"a": 1}', "output.json", "json", node_id=NODE, dataflow_id=copy, dataflow_name="Example",
    )

    assert _said(client, "a-guest")[computed_dataset_id(NODE, copy)] == {"id": copy, "name": "Example", "deleted": False}
