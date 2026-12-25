"""The scenarios of Curio's dataflows in the Scenario Catalog (#662).

Curio's account owns the dataflows Curio ships, so an account's catalog lists
their scenarios beside those of its own dataflows, opens them, and drags one
into a dataflow of its own: the saved outputs it reads come from Curio's Data
Catalog into the account's. Nothing is dragged into one of Curio's, and a
scenario whose context Curio has not saved cannot be run there by anyone else:
the plan says to copy the dataflow first."""

from __future__ import annotations

import pytest

from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
from utk_curio.backend.tests._support.curio_account import curios_key, signed_in_as_curio
from utk_curio.backend.tests.test_scenario_catalog.test_copy import (
    BASELINE,
    _copied_data,
    _copy,
    _create,
    _headers,
    _node,
    _plan,
    _save_outputs,
    _spec,
)


@pytest.fixture()
def curios(client):
    """``(id, token)``: a dataflow of Curio's with one scenario, Baseline,
    which reads its loader, and a sign-in of Curio's account."""
    _account, token = signed_in_as_curio()
    return _create(client, token, "Shadows", _spec("Shadows", [BASELINE])), token


@pytest.fixture()
def mine(client, user_and_token):
    """A dataflow of the account's own, of one node."""
    _user, token = user_and_token
    return _create(client, token, "Elsewhere", _spec("Elsewhere", [], nodes=[_node("mine", content="return 2")],
                                                     edges=[]))


def test_the_catalog_lists_curios_scenarios_beside_the_accounts_own(client, user_and_token, curios):
    _user, token = user_and_token
    own = _create(client, token, "Hers", _spec("Hers", [{**BASELINE, "name": "Tall"}]))

    listed = client.get("/api/scenarios/catalog", headers=_headers(token))

    assert listed.status_code == 200, listed.get_data(as_text=True)
    found = {item["project"]["id"]: (item["name"], item["project"]["isExample"]) for item in listed.get_json()["items"]}
    assert found == {own: ("Tall", False), curios[0]: ("Baseline", True)}


def test_a_scenario_of_curios_opens_with_the_outputs_curio_saved(client, user_and_token, curios):
    source, curios_token = curios
    _save_outputs(client, curios_token, source, {"load": "id,height\n1,10\n", "a": "id,sunlight\n1,0.5\n"})
    _user, token = user_and_token

    opened = client.get(f"/api/scenarios/{source}/s1", headers=_headers(token))

    assert opened.status_code == 200, opened.get_data(as_text=True)
    details = opened.get_json()
    assert details["project"]["isExample"] is True
    [context], [lever] = details["context"], details["levers"]
    assert [row["datasetId"] for row in context["results"]] == [computed_dataset_id("load", source)]
    assert [row["datasetId"] for row in lever["results"]] == [computed_dataset_id("a", source)]


def test_a_scenario_of_curios_drops_into_the_accounts_dataflow_with_its_saved_outputs(
    client, user_and_token, curios, mine,
):
    source, curios_token = curios
    saved = _save_outputs(client, curios_token, source, {"load": "id,height\n1,10\n", "a": "id,sunlight\n1,0.5\n"})
    user, token = user_and_token

    plan = _plan(client, token, source, mine)
    assert plan.status_code == 200, plan.get_data(as_text=True)
    assert (plan.get_json()["problems"], plan.get_json()["toRun"]) == ([], [])
    dropped = _copy(client, token, source, mine, [
        {"source": "load", "node": "loader-1"}, {"source": "a", "node": "a-copy"},
    ])

    assert dropped.status_code == 200, dropped.get_data(as_text=True)
    key = str(user.id)
    assert _copied_data(key, "loader-1", mine) == "id,height\n1,10\n"
    assert _copied_data(key, "a-copy", mine) == "id,sunlight\n1,0.5\n"
    manifest = load_dataset_manifest(dataset_dir(key, f"{computed_dataset_id('loader-1', mine)}@1"))
    assert manifest.producer_dataflow_id == mine
    assert sorted((each["node_id"], each["filename"]) for each in dropped.get_json()["outputs"]) == [
        ("a-copy", saved["a"]), ("loader-1", saved["load"]),
    ]
    # Curio's own saved outputs stay where they were.
    assert _copied_data(curios_key(), "load", source) == "id,height\n1,10\n"


def test_a_scenario_whose_context_curio_did_not_save_says_to_copy_the_dataflow(client, user_and_token, curios, mine):
    """No one but Curio runs its dataflow on the server, so the drop asks for
    no run there."""
    source, _curios_token = curios
    _user, token = user_and_token

    plan = _plan(client, token, source, mine).get_json()

    assert plan["toRun"] == []
    [problem] = plan["problems"]
    assert "Data Loading" in problem and "Shadows" in problem and "no saved output" in problem
    assert "copy" in problem.lower() and "to your account" in problem
    refused = _copy(client, token, source, mine, [{"source": "load", "node": "loader-1"}])
    assert refused.status_code == 409 and refused.get_json()["error"] == problem


def test_nothing_drops_into_one_of_curios(client, user_and_token, curios):
    source, _curios_token = curios
    _user, token = user_and_token
    own = _create(client, token, "Hers", _spec("Hers", [BASELINE]))
    _save_outputs(client, token, own, {"load": "id\n1\n"})

    assert _plan(client, token, own, source).status_code == 404
    assert _copy(client, token, own, source, [{"source": "load", "node": "loader-1"}]).status_code == 404
