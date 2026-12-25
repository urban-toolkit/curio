"""``reset-db`` leaves Curio's account and its dataflows in place, as shipped.

The e2e harness resets the database between tests (``POST
/api/testing/reset-db``). A start of the test rig made Curio's account and its
dataflows once, with their datasets and packages, and nothing gives them to an
account as it signs up any more: a reset that took them would leave every later
test an empty gallery. Making them again takes seconds, before and after each
test, so a reset keeps them, and takes the dataflow a test gave Curio's
account. After a test that signed in as Curio, which alone changes one it
ships, it makes them again.

On a rig with no Curio account a reset leaves no account at all, as
``test_reset_db_waits.py`` holds."""

from __future__ import annotations

import json
import uuid

import pytest

from utk_curio.backend.app.projects import seed, storage
from utk_curio.backend.app.projects.models import Project
from utk_curio.backend.extensions import db as _db
from utk_curio.backend.tests._support.curio_account import (
    curios_dataflow,
    hosted_guests,
    seeded,
    signed_in_as_curio,
)
from utk_curio.backend.tests._unit_fixtures import app_on_a_file, tmp_curio  # noqa: F401 - a fixture


@pytest.fixture()
def app(tmp_curio, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CURIO_SEED_EXAMPLES", "1")
    with app_on_a_file(tmp_path / "reset.db") as application:
        yield application


@pytest.fixture()
def client(app):
    return app.test_client()


def _reset(client) -> dict:
    answer = client.post("/api/testing/reset-db", json={})
    assert answer.status_code == 200, answer.get_data(as_text=True)
    _db.session.expire_all()
    return answer.get_json()


def _signs_up(client, username: str) -> dict:
    made = client.post("/api/auth/signup", json={"name": username, "username": username, "password": "password123"})
    assert made.status_code == 201, made.get_data(as_text=True)
    return made.get_json()


def _gallery(client, token: str) -> dict:
    listed = client.get("/api/projects", headers={"Authorization": f"Bearer {token}"})
    assert listed.status_code == 200, listed.get_data(as_text=True)
    return {row["id"]: row["owner"] for row in listed.get_json()}


def _shipped() -> set:
    return {str(uuid.uuid5(seed._EXAMPLES_NAMESPACE, each.key)) for each in seed.shipped_dataflows()}


def _as_shipped(key: str) -> bool:
    """Whether each of Curio's dataflows has the nodes it ships with, and no
    saved output on record."""
    for each in seed.shipped_dataflows():
        project_id = str(uuid.uuid5(seed._EXAMPLES_NAMESPACE, each.key))
        shipped = json.loads(each.path.read_text(encoding="utf-8"))["dataflow"]["nodes"]
        held = storage.read_spec(key, project_id)
        if [node["id"] for node in held["dataflow"]["nodes"]] != [node["id"] for node in shipped]:
            return False
        if storage.read_manifest(key, project_id)["outputs"]:
            return False
    return True


def test_after_a_reset_curios_dataflows_are_in_place_and_every_other_account_is_gone(client):
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.users.models import User, UserSession

    curios = seeded()
    curios_id = curios.id
    rows = {row.id: row.created_at for row in Project.query.filter_by(user_id=curios_id)}
    rita = _signs_up(client, "rita")
    token = rita["token"]
    mine = client.post("/api/projects", json={"name": "Mine", "spec": {"dataflow": {"name": "Mine", "nodes": [],
                                                                                     "edges": []}}},
                       headers={"Authorization": f"Bearer {token}"}).get_json()["id"]
    assert _gallery(client, token) == {mine: "you", **dict.fromkeys(_shipped(), "curio")}

    _reset(client)

    assert [user.id for user in User.query.all()] == [curios_id]
    assert UserSession.query.count() == 0
    assert {row.id: row.created_at for row in Project.query.all()} == rows
    assert [folder.name for folder in users_base().iterdir() if folder.is_dir()] == [str(curios_id)]
    assert _as_shipped(str(curios_id))
    # The next test's first account finds them, and nothing of the last one's.
    ada = _signs_up(client, "ada")
    assert _gallery(client, ada["token"]) == dict.fromkeys(_shipped(), "curio")


def test_a_reset_takes_the_example_a_test_had_made_and_leaves_the_shipped_ones_as_they_were(client, monkeypatch):
    """A test of the hosted guests asks for an example of its own, a dataflow
    of Curio's (``stub-project`` for the guests' account). The reset after it
    takes that one, its row and its folder, and makes none of the shipped
    ones again, which takes longer than a test waits for a reset."""
    from utk_curio.backend import config
    from utk_curio.backend.app.common.user_storage import users_base

    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    curios_id = seeded().id
    rows = {row.id: row.created_at for row in Project.query.filter_by(user_id=curios_id)}
    guest = hosted_guests("a-visit")
    made = client.post("/api/testing/stub-project", json={"username": guest.username, "name": "A test's"})
    assert made.status_code == 201, made.get_data(as_text=True)
    stand_in = made.get_json()["id"]
    assert _gallery(client, "a-visit") == dict.fromkeys({stand_in, *_shipped()}, "curio")

    _reset(client)

    assert {row.id: row.created_at for row in Project.query.all()} == rows
    assert {folder.name for folder in (users_base() / str(curios_id) / "projects").iterdir()} == _shipped()
    assert _as_shipped(str(curios_id))


def test_a_reset_makes_curios_dataflows_again_after_a_test_signed_in_as_curio(client):
    curios = seeded()
    key = str(curios.id)
    _account, token = signed_in_as_curio()
    changed, deleted = sorted(_shipped())[:2]
    headers = {"Authorization": f"Bearer {token}"}
    empty = {"dataflow": {"name": "Emptied", "nodes": [], "edges": []}}
    emptied = client.put(f"/api/projects/{changed}", json={"name": "Emptied", "spec": empty}, headers=headers)
    gone = client.delete(f"/api/projects/{deleted}", headers=headers)
    assert (emptied.status_code, gone.status_code) == (200, 204)
    stand_in = curios_dataflow(client, {"name": "A test's", "spec": empty, "outputs": []})

    _reset(client)

    ada = _signs_up(client, "ada")
    assert _gallery(client, ada["token"]) == dict.fromkeys(_shipped(), "curio")
    assert client.get("/api/projects", headers=headers).status_code == 401, "the sign-in as Curio outlived the reset"
    assert storage.read_spec(key, stand_in) is None
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.backend.app.users.repositories import curio_account

    assert _as_shipped(_user_dir_key(curio_account()))
