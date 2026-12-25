"""Every package and model Curio's dataflows use is in the shared catalog, and stays in each account.

Curio's account owns the dataflows it ships, and everyone else opens them as
another account's (#1868). A node saved from such a dataflow as a package node
is refused when only the dataflow's owner has a package it needs, with "ask
them to export the package", and a copy of the dataflow takes its packages
from the shared catalog. Nobody can ask Curio's account."""

from __future__ import annotations

import json

import pytest

from utk_curio.backend.app.datasets.domain.code_refs import model_ids_in_code
from utk_curio.backend.app.packages.repositories.catalog_dir import catalog_root
from utk_curio.backend.app.projects.shipped import shipped_dataflows


def _used_by(dataflow: dict) -> set:
    """The packages and models *dataflow* uses: those its lockfile names, each
    ``<id>@<major>``, and that of each node's type and of each model its code
    loads, by its id, with the major it names."""
    named = {name for name in dataflow.get("packages") or [] if isinstance(name, str)}
    for node in dataflow.get("nodes") or []:
        template, _, major = str(node.get("type") or "").partition("@")
        package = template.rpartition("/")[0]
        if package:
            named.add(f"{package}@{major}" if major else package)
        named.update(model_ids_in_code(node.get("content")))
    return named


def test_every_package_and_model_curios_dataflows_use_is_in_the_shared_catalog():
    held = {folder.name for folder in catalog_root().iterdir() if (folder / "manifest.json").is_file()}
    in_any_major = {name.rpartition("@")[0] for name in held}
    missing, used = {}, set()
    for each in shipped_dataflows():
        needs = _used_by(json.loads(each.path.read_text(encoding="utf-8"))["dataflow"])
        used |= needs
        gone = sorted(name for name in needs if name not in held and name not in in_any_major)
        if gone:
            missing[each.key] = gone

    assert missing == {}, "a dataflow of Curio's uses a package only its owner has"
    assert len({name.partition("@")[0] for name in used}) >= 10, sorted(used)


def test_an_account_has_every_package_curios_dataflows_declare(client, user_and_token, tmp_curio, monkeypatch):
    """What an account runs on one of Curio's dataflows takes the packages of
    the account's own store, and no copy brings them there first. A Curio
    started with ``--with-examples`` puts them there as the account's canvas
    lists its packages (``packages/application/seeding.py``)."""
    from utk_curio.backend.app.packages.application import seeding

    monkeypatch.setattr(seeding, "CURIO_SEED_EXAMPLES", True)
    _user, token = user_and_token

    listed = client.get("/api/packages", headers={"Authorization": f"Bearer {token}"})

    assert listed.status_code == 200, listed.get_data(as_text=True)
    held = {each["packageId"] for each in listed.get_json()["packages"]}
    declared = {name.partition("@")[0] for each in shipped_dataflows()
                for name in json.loads(each.path.read_text(encoding="utf-8"))["dataflow"].get("packages") or []}
    assert len(declared) >= 5 and declared <= held, sorted(declared - held)


@pytest.mark.parametrize("ships", [True, False], ids=["with-examples", "without"])
def test_removing_one_from_ones_own_dataflow_leaves_it_in_the_account(
    client, user_and_token, tmp_curio, monkeypatch, ships,
):
    """The removal takes a package no dataflow of the account uses off the
    account, and Curio's are none of the account's."""
    from utk_curio.backend.app.packages.application import seeding

    monkeypatch.setattr(seeding, "CURIO_SEED_EXAMPLES", True)
    _user, token = user_and_token
    signed_in = {"Authorization": f"Bearer {token}"}

    def held() -> set:
        listed = client.get("/api/packages", headers=signed_in)
        assert listed.status_code == 200, listed.get_data(as_text=True)
        return {each["dirName"] for each in listed.get_json()["packages"]}

    package = "curio.weather@1"  # which no other package needs
    assert package in held()
    made =client.post("/api/projects", json={"name": "Mine", "outputs": [], "spec": {"dataflow": {
        "name": "Mine", "nodes": [], "edges": [], "packages": [package],
    }}}, headers=signed_in)
    assert made.status_code == 201, made.get_data(as_text=True)
    monkeypatch.setattr(seeding, "CURIO_SEED_EXAMPLES", ships)

    removed = client.delete(f"/api/packages/projects/{made.get_json()['id']}/{package}", headers=signed_in)

    assert removed.status_code == 200, removed.get_data(as_text=True)
    assert package not in removed.get_json()["packages"]
    assert (package in held(), removed.get_json()["pruned"]) == (ships, [] if ships else [package])
