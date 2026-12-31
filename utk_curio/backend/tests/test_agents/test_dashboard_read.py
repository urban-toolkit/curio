"""``dashboard.read``: the dataflow's dashboard as its page shows it.

alice's dataflow has five tiles: a chart of the buildings' heights, placed
and sized, which draws the output she saved; a Python node with two controls,
a slider a visitor may change and a text a visitor may not, which draws none
of its input; a table of that input, which has no saved output, so the page
computes it on the server; a chart of a map's parks, which only a browser
computes; and a map that loads its own data,
which the page cannot carry. An unpinned node is no tile, and a dataflow with
no node pinned has none. bob, whom she invited to edit it, reads the same
tiles. Nothing runs and nothing is written.

A hosted guest's agent reads its own copy's dashboard: a node the copy
changed draws as the page computes it, one it did not as the example saved it.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.agents.domain import agent_text
from utk_curio.backend.tests._support.curio_account import curios_key, hosted_guests, signed_in_as_curio
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

CODE = "curio.builtin/python-computation"
CHART = "curio.builtin/vis-vega"
TABLE = "curio.builtin/vis-simple"
AUTARK = "curio.builtin/autk-grammar"
BOB_TOKEN = "bob-token-for-dashboard-reads"
#: A visitor's sign-in to the shared guest account.
VISITOR = "dashboard-reads-visitor"


def _loads(layer: str) -> str:
    """An Autark spec that loads a layer of its own and draws it."""
    return json.dumps({"data": [{"name": layer}], "map": {}})


def _nodes() -> list:
    return [
        {"id": "heights", "type": CODE, "content": "# node heights\nreturn input_0"},
        {"id": "chart", "type": CHART, "content": "{}", "title": "Building heights", "dashboardPinned": True,
         "dashboardX": 0, "dashboardY": 0, "dashboardWidth": 640, "dashboardHeight": 420},
        {"id": "filter", "type": CODE, "content": "# node filter\nreturn input_0"},
        {"id": "tall", "type": CODE, "content": "# node tall\nreturn input_0", "dashboardPinned": True,
         "metadata": {"widgets": [
             {"name": "min_height", "type": "slider", "label": "Minimum height", "default": 100, "value": 150},
             {"name": "units", "type": "text", "default": "m"},
         ]}},
        {"id": "filtered", "type": TABLE, "content": "", "dashboardPinned": True},
        {"id": "parks", "type": AUTARK, "content": _loads("parks")},
        {"id": "parks-chart", "type": CHART, "content": "{}", "dashboardPinned": True},
        {"id": "map", "type": AUTARK, "content": _loads("loop"), "dashboardPinned": True},
        {"id": "unpinned", "type": CHART, "content": "{}"},
    ]


def _edges() -> list:
    return [
        {"id": "heights-chart", "source": "heights", "target": "chart", "targetHandle": "in"},
        {"id": "filter-tall", "source": "filter", "target": "tall", "targetHandle": "in"},
        {"id": "filter-filtered", "source": "filter", "target": "filtered", "targetHandle": "in"},
        {"id": "parks-chart", "source": "parks", "target": "parks-chart", "targetHandle": "in"},
        {"id": "heights-unpinned", "source": "heights", "target": "unpinned", "targetHandle": "in"},
    ]


#: The tiles of alice's dataflow, as dashboard.read gives them.
TILES = [
    {"nodeId": "chart", "title": "Building heights", "kind": "Vega-Lite",
     "place": {"x": 0, "y": 0}, "size": {"width": 640, "height": 420},
     "drawsFrom": [{"nodeId": "heights", "data": "saved"}]},
    {"nodeId": "tall", "title": "Python Computation", "kind": "Python Computation",
     "controls": [
         {"widget": "min_height", "type": "slider", "label": "Minimum height", "value": 150, "viewersChange": True},
         {"widget": "units", "type": "text", "value": "m", "viewersChange": False},
     ],
     "place": "automatic", "size": "automatic"},
    {"nodeId": "filtered", "title": "Simple View", "kind": "Simple View", "place": "automatic", "size": "automatic",
     "drawsFrom": [{"nodeId": "filter", "data": "computed on the server"}]},
    {"nodeId": "parks-chart", "title": "Vega-Lite", "kind": "Vega-Lite", "place": "automatic", "size": "automatic",
     "drawsFrom": [{"nodeId": "parks", "data": "computed in the browser"}]},
    {"nodeId": "map", "title": "Autark", "kind": "Autark", "place": "automatic", "size": "automatic",
     "cannotCarry": agent_text.message("dashboard-read.loads-own-data")},
]


def _dataflow(client, token, name, nodes, edges=()) -> str:
    resp = client.post("/api/projects", data=json.dumps({
        "name": name,
        "spec": {"dataflow": {"name": name, "nodes": list(nodes), "edges": list(edges)}},
        "outputs": [],
    }), headers=auth_headers(token))
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _record_as_saved(user_key, project_id, names: dict):
    """*names* (``{node id: output name}``) recorded as the nodes' saved
    outputs, each with a computed dataset of its node, as a save records them."""
    from utk_curio.backend.app.datasets.install.installer import install_computed_file_for_node
    from utk_curio.backend.app.projects import storage

    for node in names:
        install_computed_file_for_node(user_key, b"a\n1\n", f"{node}.csv", "csv", node_id=node, dataflow_id=project_id)
    storage.record_outputs(user_key, project_id, [{"node_id": node, "filename": name} for node, name in names.items()])


@pytest.fixture()
def alices(client, db, user_and_token, tmp_curio):
    """alice's dataflow, with the heights' output saved and bob invited to edit it."""
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.users.models import User, UserSession

    alice, token = user_and_token
    bob = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(bob)
    db.session.flush()
    db.session.add(UserSession(user_id=bob.id, token=BOB_TOKEN))
    db.session.commit()
    project_id = _dataflow(client, token, "Loop buildings", _nodes(), _edges())
    _record_as_saved(str(alice.id), project_id, {"heights": "saved-heights"})
    access.add_editor(alice, project_id, "bob")
    return SimpleNamespace(id=project_id, key=str(alice.id), alice=alice, token=token, bob=bob)


def _read(app, owner_key, project_id, user, token) -> dict:
    """dashboard.read of *project_id*, asked by *user* in a request signed
    in as *token*, as a chat turn's job asks it."""
    from flask import g

    from utk_curio.backend.app.agents.application import tools

    with app.test_request_context(headers={"Authorization": f"Bearer {token}"}):
        g.user = user
        status, text = tools.execute_read_tool(
            "dashboard.read", user_key=owner_key, project_id=project_id, target=None, params={}, reader=user,
        )
    assert status == "ok", text
    return json.loads(text)


def test_each_tile_has_its_title_kind_controls_place_and_the_data_it_draws(app, alices):
    read = _read(app, alices.key, alices.id, alices.alice, alices.token)

    assert read == {"tiles": TILES}


def test_an_editor_reads_the_same_tiles(app, alices):
    assert _read(app, alices.key, alices.id, alices.bob, BOB_TOKEN) == {"tiles": TILES}


def test_a_read_runs_nothing_and_writes_nothing(app, alices, monkeypatch):
    from utk_curio.backend.app.execution import node_exec
    from utk_curio.backend.app.projects import storage

    def no_run(*_args, **_kwargs):
        raise AssertionError("dashboard.read ran something")

    monkeypatch.setattr(node_exec, "sandbox_request", no_run)
    before = (storage.spec_revision(alices.key, alices.id), storage.read_manifest(alices.key, alices.id))

    _read(app, alices.key, alices.id, alices.alice, alices.token)

    assert (storage.spec_revision(alices.key, alices.id), storage.read_manifest(alices.key, alices.id)) == before


def test_a_dataflow_with_no_node_pinned_has_no_tiles(app, client, user_and_token, tmp_curio):
    alice, token = user_and_token
    project_id = _dataflow(client, token, "Nothing pinned", [{"id": "chart", "type": CHART, "content": "{}"}])

    assert _read(app, str(alice.id), project_id, alice, token) == {"tiles": []}


@pytest.fixture()
def example(client, db, monkeypatch, tmp_curio):
    """An example Curio's account owns, as alice's dataflow, the heights' and
    the filter's outputs saved. Its visitor, signed in to the shared guest
    account, comes with sign-in on, as on a Curio started with ``--deploy``,
    and opens it once, as a canvas does. *key* is the guests' store's, which
    holds the visitor's copy, and *curio* Curio's, which holds the example."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import GUEST_KEY

    guest = hosted_guests(VISITOR)
    _curio, curios_token = signed_in_as_curio()
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    example_id = _dataflow(client, curios_token, "Example", _nodes(), _edges())
    _record_as_saved(curios_key(), example_id, {"heights": "saved-heights", "filter": "saved-filter"})
    resp = client.get(f"/api/projects/{example_id}", query_string={"results": "last"}, headers=auth_headers(VISITOR))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return SimpleNamespace(id=example_id, guest=guest, key=GUEST_KEY, curio=curios_key())


def test_a_hosted_guests_agent_reads_its_own_copys_dashboard(app, example):
    from utk_curio.backend.app.collaboration import dataflow_docs
    from utk_curio.backend.app.projects import visitor_copies

    with app.test_request_context(headers={"Authorization": f"Bearer {VISITOR}"}):
        own = visitor_copies.for_request(example.guest, example.id, make=True)
    assert own != example.id
    with dataflow_docs.writing(example.key, own, dataflow_docs.person(example.guest.id, "save")) as spec:
        filter_node = next(node for node in spec["dataflow"]["nodes"] if node["id"] == "filter")
        filter_node["content"] = "# node filter\nreturn input_0.head(5)"

    tiles = {tile["nodeId"]: tile for tile in _read(app, example.key, own, example.guest, VISITOR)["tiles"]}
    on_the_example = {tile["nodeId"]: tile for tile in _read(app, example.curio, example.id, example.guest, VISITOR)["tiles"]}

    assert tiles["chart"]["drawsFrom"] == [{"nodeId": "heights", "data": "saved"}]
    assert tiles["filtered"]["drawsFrom"] == [{"nodeId": "filter", "data": "computed on the server"}]
    assert on_the_example["filtered"]["drawsFrom"] == [{"nodeId": "filter", "data": "saved"}]
