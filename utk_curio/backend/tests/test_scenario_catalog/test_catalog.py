"""The Scenario Catalog (#662): every scenario in the account's projects.

Scenarios live in projects, so the catalog stores nothing: its listing is read
off the project summaries, and a scenario's details off its project's spec and
the outputs the project saved to the Data Catalog. So:

* the listing holds every scenario of every project, keyed by project and
  scenario, with its project and a plain-box preview of its graph;
* another account's scenarios are neither listed nor readable;
* a deleted project's scenarios are gone, and an edit shows at once;
* a scenario's details name its fixed context, levers and outcomes, each with
  the output its project saved for it, and never a path on this machine.

Run::

    CURIO_TESTING=1 pytest utk_curio/backend/tests/test_scenario_catalog -v
"""
from __future__ import annotations

import json

from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
from utk_curio.backend.tests.test_datasets.computed_test_helpers import store_sandbox_artifact

BASELINE = {"id": "s1", "name": "Baseline", "color": "#2a9d8f", "description": "Today's heights", "nodes": ["a", "chart"]}
TALL = {"id": "s2", "name": "Twice as tall", "color": "#e76f51", "nodes": ["b"]}


def _headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def _node(node_id, kind="python-computation", content="return input_0", x=0):
    return {"id": node_id, "type": f"curio.builtin/{kind}@1", "content": content, "x": x, "y": 0}


def _spec(name, scenarios):
    """A loader feeding two branches: ``a`` into a chart, and ``b``."""
    return {
        "dataflow": {
            "name": name,
            "nodes": [
                _node("load", "data-loading", "return 1"),
                _node("a", x=300),
                _node("chart", "vis-vega", "{}", x=600),
                _node("b", x=300),
            ],
            "edges": [
                {"id": "e1", "source": "load", "target": "a"},
                {"id": "e2", "source": "a", "target": "chart"},
                {"id": "e3", "source": "load", "target": "b"},
            ],
            "scenarios": scenarios,
        }
    }


def _create(client, token, name, scenarios):
    resp = client.post(
        "/api/projects",
        data=json.dumps({"name": name, "spec": _spec(name, scenarios), "outputs": []}),
        headers=_headers(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    return resp.get_json()["id"]


def _listing(client, token, q=None):
    """The account's own scenarios: the examples Curio seeds may hold some."""
    url = "/api/scenarios/catalog" + (f"?q={q}" if q else "")
    resp = client.get(url, headers=_headers(token))
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return [i for i in resp.get_json()["items"] if not i["project"]["isExample"]]


def _details(client, token, project_id, scenario_id):
    return client.get(f"/api/scenarios/{project_id}/{scenario_id}", headers=_headers(token))


def test_the_listing_holds_every_scenario_across_projects(client, user_and_token):
    _, token = user_and_token
    first = _create(client, token, "Shadows", [BASELINE, TALL])
    second = _create(client, token, "Floods", [{**TALL, "name": "No NbS"}])
    _create(client, token, "No scenarios", [])

    items = _listing(client, token)

    assert sorted((i["project"]["name"], i["name"]) for i in items) == [
        ("Floods", "No NbS"), ("Shadows", "Baseline"), ("Shadows", "Twice as tall"),
    ]
    baseline = next(i for i in items if i["key"] == f"{first}/s1")
    assert baseline["id"] == "s1"
    assert baseline["color"] == "#2a9d8f"
    assert baseline["description"] == "Today's heights"
    assert baseline["nodeCount"] == 2
    assert baseline["project"]["id"] == first
    assert baseline["project"]["isExample"] is False
    # The project's graph, for the card to draw with the scenario's nodes marked.
    assert {n["id"] for n in baseline["preview"]["nodes"]} == {"load", "a", "chart", "b"}
    assert {(e["source"], e["target"]) for e in baseline["preview"]["edges"]} == {
        ("load", "a"), ("a", "chart"), ("load", "b"),
    }
    # Two projects may hold a scenario with one id: a copy keeps its ids.
    assert {i["key"] for i in items if i["id"] == "s2"} == {f"{first}/s2", f"{second}/s2"}


def test_a_search_matches_the_name_the_description_and_the_project(client, user_and_token):
    _, token = user_and_token
    _create(client, token, "Shadows", [BASELINE, TALL])
    _create(client, token, "Floods", [{**TALL, "name": "No NbS"}])

    assert [i["name"] for i in _listing(client, token, q="tall")] == ["Twice as tall"]
    assert [i["name"] for i in _listing(client, token, q="heights")] == ["Baseline"]
    assert [i["name"] for i in _listing(client, token, q="floods")] == ["No NbS"]
    # By each word typed, in any order, over the three together.
    assert [i["name"] for i in _listing(client, token, q="shadows+heights+baseline")] == ["Baseline"]
    assert [i["name"] for i in _listing(client, token, q="shadow+TALL")] == ["Twice as tall"]
    assert _listing(client, token, q="floods+tall") == []


def test_another_accounts_scenarios_are_neither_listed_nor_readable(
    client, user_and_token, other_user_and_token
):
    _, token = user_and_token
    _, other_token = other_user_and_token
    theirs = _create(client, other_token, "Their study", [BASELINE])

    assert _listing(client, token) == []
    resp = _details(client, token, theirs, "s1")
    assert resp.status_code == 404
    assert _details(client, other_token, theirs, "s1").status_code == 200


def test_a_deleted_projects_scenarios_are_gone(client, user_and_token):
    _, token = user_and_token
    project_id = _create(client, token, "Shadows", [BASELINE])
    assert [i["key"] for i in _listing(client, token)] == [f"{project_id}/s1"]

    resp = client.delete(f"/api/projects/{project_id}", headers=_headers(token))
    assert resp.status_code in (200, 204), resp.get_data(as_text=True)

    assert _listing(client, token) == []
    assert _details(client, token, project_id, "s1").status_code == 404


def test_an_edit_to_the_project_is_an_edit_to_its_scenario(client, user_and_token):
    _, token = user_and_token
    project_id = _create(client, token, "Shadows", [BASELINE])

    resp = client.put(
        f"/api/projects/{project_id}",
        data=json.dumps({"spec": _spec("Shadows", [{**BASELINE, "name": "Existing", "nodes": ["a"]}])}),
        headers=_headers(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)

    [item] = _listing(client, token)
    assert (item["name"], item["nodeCount"]) == ("Existing", 1)
    assert [n["id"] for n in _details(client, token, project_id, "s1").get_json()["levers"]] == ["a"]


def test_an_unknown_scenario_is_not_found(client, user_and_token):
    _, token = user_and_token
    project_id = _create(client, token, "Shadows", [BASELINE])

    resp = _details(client, token, project_id, "nope")

    assert resp.status_code == 404
    assert resp.get_json()["error"] == "Shadows has no scenario nope"


def test_the_details_list_its_parts_by_role_with_the_saved_outputs_of_what_it_saves(client, user_and_token):
    """Its whole shared context, its own nodes and its shared outcomes. The
    nodes whose outputs it saves, the context node its output crosses into it
    from and each shared outcome, come with their saved outputs; a node deeper
    upstream and its own nodes are listed without an output line."""
    import pandas as pd

    _, token = user_and_token
    spec = {"dataflow": {
        "name": "Shadows",
        "nodes": [
            _node("raw", "data-loading", "return 1"),
            _node("load", x=150),
            _node("a", x=300),
            _node("chart", "vis-vega", "{}", x=600),
            _node("b", x=300),
        ],
        "edges": [
            {"id": "e0", "source": "raw", "target": "load"},
            {"id": "e1", "source": "load", "target": "a"},
            {"id": "e2", "source": "a", "target": "chart"},
            {"id": "e3", "source": "load", "target": "b"},
        ],
        "scenarios": [{**BASELINE, "nodes": ["a"]}, TALL],
    }}
    resp = client.post(
        "/api/projects", data=json.dumps({"name": "Shadows", "spec": spec, "outputs": []}), headers=_headers(token),
    )
    assert resp.status_code == 201, resp.get_data(as_text=True)
    project_id = resp.get_json()["id"]
    outputs = {
        node_id: store_sandbox_artifact(pd.DataFrame({"id": [1], "value": [n]}))
        for n, node_id in enumerate(["raw", "load", "a"])
    }
    resp = client.put(
        f"/api/projects/{project_id}",
        data=json.dumps({"outputs": [{"node_id": k, "filename": v} for k, v in outputs.items()]}),
        headers=_headers(token),
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)

    resp = _details(client, token, project_id, "s1")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()

    assert (body["key"], body["name"], body["project"]["name"]) == (f"{project_id}/s1", "Baseline", "Shadows")
    assert [n["id"] for n in body["context"]] == ["raw", "load"]
    assert [n["id"] for n in body["levers"]] == ["a"]
    assert [n["id"] for n in body["outcomes"]] == ["chart"]
    assert body["outcomes"][0]["type"] == "curio.builtin/vis-vega@1"
    # The chart saves nothing itself: what it draws is node a's saved output.
    [outcome] = body["outcomes"][0]["results"]
    assert (outcome["datasetId"], outcome["nodeId"]) == (computed_dataset_id("a", project_id), "a")
    # The node whose output crosses into it has its output line, and so has
    # its own last node, which the chart reads; the node deeper upstream has
    # none, saved or not.
    [context] = body["context"][1]["results"]
    assert (context["datasetId"], context["nodeId"]) == (computed_dataset_id("load", project_id), "load")
    assert "results" not in body["context"][0]
    [own] = body["levers"][0]["results"]
    assert (own["datasetId"], own["nodeId"]) == (computed_dataset_id("a", project_id), "a")
    assert "path" not in json.dumps(body["context"] + body["levers"] + body["outcomes"])


def test_the_catalog_needs_a_signed_in_account(client):
    assert client.get("/api/scenarios/catalog").status_code == 401
    assert client.get("/api/scenarios/p/s").status_code == 401
