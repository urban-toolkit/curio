"""The Data Catalog says which dataflow saved an output.

An output a node saves takes the node's name, and a copy of a dataflow has the
same nodes, so the outputs of two copies read the same in the catalog. The
listing says of each output one of the caller's own dataflows saved which one
(``fromDataflow``): by the name that dataflow has now, or, once it was deleted,
by the one it had. The search finds an output by it. It says nothing of a
dataset another account published, before the caller adds it and after, nor of
one an editor reads from the owner's store.
"""
from __future__ import annotations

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
    own, _ = _saved_by(client, bob, "Bob's dataflow")
    _asked(client, "POST", f"/api/dataflows/{own}/datasets/install", bob, {"datasetId": published})
    assert _said(client, bob)[published] is None
    assert _said(client, bob, dataflowId=own, includeHub="false")[published] is None
    assert _said(client, token)[output] == {"id": project, "name": "West Loop review", "deleted": False}


def test_an_editor_is_not_told_the_owners_other_dataflow(client, user_and_token, bob):
    _, token = user_and_token
    project, output = _saved_by(client, token, "The owner's own notes")
    shared, _ = _saved_by(client, token, "West Loop review")
    _asked(client, "POST", f"/api/dataflows/{shared}/datasets/install", token, {"datasetId": output})
    _asked(client, "POST", f"/api/projects/{shared}/editors", token, {"username": "bob"})

    assert _said(client, token, dataflowId=shared, includeHub="false")[output]["id"] == project
    assert _said(client, bob, dataflowId=shared, includeHub="false")[output] is None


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
