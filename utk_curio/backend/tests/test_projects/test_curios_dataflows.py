"""Curio's account owns the one set of dataflows Curio ships, and every gallery
lists them beside the account's own (``projects/seed.py``,
``services.list_projects``).

Each account used to be given a copy of every one at sign-up. Now a new
account owns nothing: each row of its gallery says whose it is (``owner``,
``curio`` or ``you``), one of Curio's opens as any dataflow another account
shares, and only a copy the account asks for is its own. Nobody changes
Curio's, a start puts them back as shipped with what was stored for them, and
the copies accounts were given before are theirs as any other dataflow."""

from __future__ import annotations

import json
import uuid

import pytest

from utk_curio.backend import config
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.projects import seed, services, storage
from utk_curio.backend.app.projects.models import Project
from utk_curio.backend.app.projects.schemas import ProjectCreate
from utk_curio.backend.app.projects.shipped import SOURCE_EXAMPLE, SOURCE_TEST, SOURCE_USE_CASE, ShippedDataflow
from utk_curio.backend.tests._support.curio_account import (
    curio_account,
    curios_dataflow,
    curios_key,
    hosted_guests,
    seeded,
)

CODE = "curio.builtin/python-computation"
VISITOR = "curios-gallery-visitor"


@pytest.fixture(autouse=True)
def with_examples(monkeypatch):
    """A Curio started with ``--with-examples``."""
    monkeypatch.setenv("CURIO_SEED_EXAMPLES", "1")


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _sign_up(client, username: str) -> tuple:
    """``(id, token)`` of a new account, made as the sign-up page makes one."""
    made = client.post("/api/auth/signup", json={"name": username.title(), "username": username,
                                                 "password": "password123"})
    assert made.status_code == 201, made.get_data(as_text=True)
    answer = made.get_json()
    return answer["user"]["id"], answer["token"]


def _gallery(client, token: str, sort: str = "last_opened") -> list:
    listed = client.get("/api/projects", query_string={"sort": sort}, headers=_auth(token))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    return listed.get_json()


def _spec(name: str, code: str = "return 1") -> dict:
    return {"dataflow": {"name": name, "nodes": [{"id": "n1", "type": CODE, "content": code}], "edges": []}}


def _create(client, token: str, name: str) -> str:
    made = client.post("/api/projects", json={"name": name, "spec": _spec(name), "outputs": []}, headers=_auth(token))
    assert made.status_code == 201, made.get_data(as_text=True)
    return made.get_json()["id"]


def _shipped_ids() -> set:
    """The ids Curio's dataflows have: a digest of each one's key alone, the
    ids the shared guest's examples had, which links to them name."""
    return {str(uuid.uuid5(seed._EXAMPLES_NAMESPACE, each.key)) for each in seed.shipped_dataflows()}


# ---------------------------------------------------------------------------
# The gallery
# ---------------------------------------------------------------------------

def test_a_new_account_owns_nothing_and_its_gallery_lists_curios(client, db):
    from utk_curio.backend.app.common.user_storage import users_base

    before_id, before = _sign_up(client, "dana")
    assert Project.query.filter_by(user_id=before_id).count() == 0, "sign-up gave the account dataflows"

    seeded()
    after_id, after = _sign_up(client, "erin")

    assert len(_shipped_ids()) == len(seed.shipped_dataflows()) > 60
    for user_id, token in ((before_id, before), (after_id, after)):
        rows = _gallery(client, token)
        assert {row["id"] for row in rows} == _shipped_ids() and len(rows) == len(_shipped_ids())
        assert {row["owner"] for row in rows} == {"curio"}
        assert [row["name"] for row in rows if row["last_opened_at"] is not None] == []
        assert {row["categories"]["source"] for row in rows} == {SOURCE_EXAMPLE, SOURCE_USE_CASE, SOURCE_TEST}
        assert all("is_example" not in row for row in rows)
        # Listing copies nothing either.
        assert Project.query.filter_by(user_id=user_id).count() == 0
        projects = users_base() / str(user_id) / "projects"
        assert not projects.exists() or list(projects.iterdir()) == []


def test_recent_activity_lists_the_accounts_own_first_then_curios_led_by_the_examples(client, db):
    seeded()
    _user_id, token = _sign_up(client, "dana")
    opened, later = _create(client, token, "Opened"), _create(client, token, "Made later")
    assert client.get(f"/api/projects/{opened}", headers=_auth(token)).status_code == 200

    rows = _gallery(client, token)

    assert [(row["id"], row["owner"]) for row in rows[:2]] == [(opened, "you"), (later, "you")]
    curios = rows[2:]
    assert {row["owner"] for row in curios} == {"curio"} and len(curios) == len(_shipped_ids())
    sources = [row["categories"]["source"] for row in curios]
    tests = sources.count(SOURCE_TEST)
    assert tests and set(sources[-tests:]) == {SOURCE_TEST}, "a test comes before an example"
    assert SOURCE_TEST not in sources[:-tests]


def test_curios_stay_in_the_order_a_fresh_gallery_has_whoever_opens_them(client, db):
    """Curio's own sign-in opens one, as a deploy's run of its dataflows does:
    no account sees the order change, nor when it was opened."""
    from utk_curio.backend.tests._support.curio_account import signed_in_as_curio

    seeded()
    _user_id, token = _sign_up(client, "dana")
    before = [row["id"] for row in _gallery(client, token)]
    _account, curios = signed_in_as_curio()
    assert client.get(f"/api/projects/{before[-1]}", headers=_auth(curios)).status_code == 200

    rows = _gallery(client, token)

    assert [row["id"] for row in rows] == before
    assert {row["last_opened_at"] for row in rows} == {None}


def test_by_name_and_by_date_the_gallery_lists_all_together(client, db):
    from datetime import datetime

    seeded()
    _user_id, token = _sign_up(client, "dana")
    mine = _create(client, token, "Crown of the city")
    db.session.get(Project, mine).created_at = datetime(2020, 1, 1)
    db.session.commit()

    by_name, by_date = _gallery(client, token, "name"), _gallery(client, token, "created")

    names = [row["name"] for row in by_name]
    assert names == sorted(names) and 0 < names.index("Crown of the city") < len(names) - 1
    dates = [row["created_at"] for row in by_date]
    assert dates == sorted(dates, reverse=True) and by_date[-1]["id"] == mine


def test_without_the_examples_there_is_no_curio_and_the_gallery_lists_ones_own(client, db, monkeypatch):
    from utk_curio.backend.app.users.repositories import curio_account as found

    monkeypatch.setenv("CURIO_SEED_EXAMPLES", "0")
    _user_id, token = _sign_up(client, "dana")
    mine = _create(client, token, "Mine")

    assert [(row["id"], row["owner"]) for row in _gallery(client, token)] == [(mine, "you")]
    assert found() is None


def test_a_dataflow_of_curios_whose_file_is_gone_is_left_out_and_never_deleted(client, db):
    """A row of the account's own whose spec is gone is dropped as it is
    listed. One of Curio's waits for the next start, which puts it back."""
    curios = seeded()
    _user_id, token = _sign_up(client, "dana")
    gone = _gallery(client, token)[0]["id"]
    (storage.project_dir(str(curios.id), gone) / storage.SPEC_FILE).unlink()

    rows = _gallery(client, token)

    assert gone not in {row["id"] for row in rows} and len(rows) == len(_shipped_ids()) - 1
    assert db.session.get(Project, gone) is not None
    seeded()
    assert gone in {row["id"] for row in _gallery(client, token)}


# ---------------------------------------------------------------------------
# Opening, changing and copying one
# ---------------------------------------------------------------------------

def test_an_account_opens_one_of_curios_as_anyones_and_is_told_whose_it_is(client, db):
    curios = curios_dataflow(client, {"name": "Shade", "spec": _spec("Shade"), "outputs": []})
    _bob, bobs_token = _sign_up(client, "bobby")
    bobs = _create(client, bobs_token, "Bob's")
    _user_id, token = _sign_up(client, "dana")
    mine = _create(client, token, "Mine")

    assert client.get(f"/api/projects/{curios}", headers=_auth(token)).status_code == 404
    for headers in (_auth(token), {}):
        shared = client.get(f"/api/projects/{curios}/shared", query_string={"results": "last"}, headers=headers)
        assert shared.status_code == 200, shared.get_data(as_text=True)
        answer = shared.get_json()
        assert (answer["owner"], answer["project"]["owner"]) == ("curio", "curio")
        assert answer["project"]["last_opened_at"] is None
    another = client.get(f"/api/projects/{bobs}/shared", headers=_auth(token)).get_json()
    assert "owner" not in another and another["project"]["owner"] is None
    own = client.get(f"/api/projects/{mine}", headers=_auth(token)).get_json()
    assert "owner" not in own and own["project"]["owner"] == "you"


def test_any_backend_process_opens_one_of_curios_as_its_owner_does_and_counts_no_stray(client, db, monkeypatch):
    """An account's canvas names an id of its own there, so any process answers
    it (``src/utils/requestHeaders.ts``). Another account's dataflow, whose
    pages name it, is read elsewhere only by a stray request, which is counted."""
    from utk_curio.backend.app.collaboration import owner_guard
    from utk_curio.backend.tests.test_collaboration._processes import as_process, owner_of

    seeded()
    _bob, bobs_token = _sign_up(client, "bobby")
    bobs = _create(client, bobs_token, "Bob's")
    _user_id, token = _sign_up(client, "dana")

    def opened(dataflow: str, process: int) -> dict:
        as_process(monkeypatch, process)
        answer = client.get(f"/api/projects/{dataflow}/shared", query_string={"results": "last"}, headers=_auth(token))
        assert answer.status_code == 200, answer.get_data(as_text=True)
        return answer.get_json()

    owner_guard.reset_for_tests()
    for row in _gallery(client, token)[:2]:
        owner = owner_of(row["id"])
        assert opened(row["id"], 1 - owner) == opened(row["id"], owner), row["name"]
    assert owner_guard.counts() == {}
    opened(bobs, 1 - owner_of(bobs))
    assert set(owner_guard.counts()) == {"read"}


def test_no_account_changes_or_deletes_one_of_curios(client, db):
    curios = curios_dataflow(client, {"name": "Shade", "spec": _spec("Shade"), "outputs": []})
    key = curios_key()
    before = storage.read_spec(key, curios)
    _user_id, token = _sign_up(client, "dana")
    refused = {
        "rename": client.put(f"/api/projects/{curios}", json={"name": "Mine now"}, headers=_auth(token)),
        "save": client.put(f"/api/projects/{curios}", json={"spec": _spec("Mine now")}, headers=_auth(token)),
        "categories": client.put(f"/api/projects/{curios}", json={"categories": {"tags": ["mine"]}},
                                 headers=_auth(token)),
        "rename on the canvas": client.put(f"/api/projects/{curios}/name", json={"name": "Mine now"},
                                           headers=_auth(token)),
        "outputs": client.post(f"/api/projects/{curios}/outputs", json={"outputs": []}, headers=_auth(token)),
        "a dataset": client.post(f"/api/dataflows/{curios}/datasets/install", json={"datasetId": "data.x"},
                                 headers=_auth(token)),
        "editors": client.post(f"/api/projects/{curios}/editors", json={"username": "dana"}, headers=_auth(token)),
        "delete": client.delete(f"/api/projects/{curios}", headers=_auth(token)),
    }

    assert {what: answer.status_code for what, answer in refused.items() if answer.status_code not in (403, 404)} == {}
    assert storage.read_spec(key, curios) == before
    assert db.session.get(Project, curios).name == "Shade"


def test_curio_is_invited_to_no_dataflow_and_a_person_named_curio_is(client, db):
    from utk_curio.backend.app.users.models import User

    person = User(username="curio", name="A person", type="programmer")
    db.session.add(person)
    db.session.commit()
    account = curio_account()
    _user_id, token = _sign_up(client, "dana")
    mine = _create(client, token, "Mine")

    refused = client.post(f"/api/projects/{mine}/editors", json={"username": account.username}, headers=_auth(token))
    invited = client.post(f"/api/projects/{mine}/editors", json={"username": "curio"}, headers=_auth(token))

    assert refused.status_code == 400, refused.get_data(as_text=True)
    assert invited.status_code == 201, invited.get_data(as_text=True)
    assert [each["user_id"] for each in invited.get_json()["editors"]] == [person.id]


def test_duplicate_copies_one_of_curios_into_the_account_and_no_other_accounts(client, db):
    curios = curios_dataflow(client, {"name": "Shade", "spec": _spec("Shade"), "outputs": []})
    before = storage.read_spec(curios_key(), curios)
    _bob, bobs_token = _sign_up(client, "bobby")
    bobs = _create(client, bobs_token, "Bob's")
    user_id, token = _sign_up(client, "dana")

    made = client.post(f"/api/projects/{curios}/duplicate", headers=_auth(token))

    assert made.status_code == 201, made.get_data(as_text=True)
    copy = made.get_json()
    assert copy["id"] != curios and (copy["name"], copy["owner"]) == ("Shade (copy)", "you")
    assert copy["categories"]["source"] is None
    assert db.session.get(Project, copy["id"]).user_id == user_id
    assert [n["id"] for n in storage.read_spec(str(user_id), copy["id"])["dataflow"]["nodes"]] == ["n1"]
    assert {(row["id"], row["owner"]) for row in _gallery(client, token)} == {(curios, "curio"), (copy["id"], "you")}
    # It is theirs to change and delete, and Curio's is as it was.
    renamed = client.put(f"/api/projects/{copy['id']}", json={"name": "Mine"}, headers=_auth(token))
    assert renamed.status_code == 200 and renamed.get_json()["owner"] == "you"
    deleted = client.delete(f"/api/projects/{copy['id']}", headers=_auth(token))
    assert deleted.status_code == 204 and storage.read_spec(curios_key(), curios) == before
    # Another account's is copied by File > Save a copy, from its link.
    assert client.post(f"/api/projects/{bobs}/duplicate", headers=_auth(token)).status_code == 404


def test_a_hosted_guest_duplicates_none_of_curios(client, db, monkeypatch):
    """Such a guest saves no dataflow, and a refused copy makes none, not a
    new dataflow of the guest's own either."""
    curios = curios_dataflow(client, {"name": "Shade", "spec": _spec("Shade"), "outputs": []})
    guest = hosted_guests(VISITOR)
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)

    refused = client.post(f"/api/projects/{curios}/duplicate", headers=_auth(VISITOR))

    assert refused.status_code == 403, refused.get_data(as_text=True)
    assert Project.query.filter_by(user_id=guest.id).count() == 0
    assert [row["id"] for row in _gallery(client, VISITOR)] == [curios]


# ---------------------------------------------------------------------------
# A start puts them back
# ---------------------------------------------------------------------------

@pytest.fixture()
def ships(tmp_path, monkeypatch):
    """Curio ships two dataflows, Alpha and Beta; ``ships(name, code)``
    changes what one of them ships."""
    folder = tmp_path / "shipped"
    folder.mkdir()

    def write(name: str, code: str = "return 1") -> None:
        (folder / f"{name.lower()}.json").write_text(json.dumps(_spec(name, code)), encoding="utf-8")

    write("Alpha")
    write("Beta")
    listed = [ShippedDataflow(key=path.stem, path=path, source=SOURCE_EXAMPLE) for path in sorted(folder.glob("*.json"))]
    monkeypatch.setattr(seed, "shipped_dataflows", lambda: list(listed))
    write.listed = listed
    return write


def _id_of(key: str) -> str:
    return str(uuid.uuid5(seed._EXAMPLES_NAMESPACE, key))


def _stored_for(key: str, project_id: str) -> tuple:
    """What was stored for a dataflow: its record of saved outputs, and the
    results its runs kept."""
    from utk_curio.backend.app.runs.models import KeptStepOutput

    manifest = storage.read_manifest(key, project_id)
    kept = KeptStepOutput.query.filter_by(project_id=project_id).order_by(KeptStepOutput.id).all()
    return manifest["outputs"], [entry.output_path for entry in kept]


def _store_a_result(db, key: str, project_id: str) -> tuple:
    """A result as a run of Curio's leaves one: its node's output saved, and
    the output it kept."""
    from utk_curio.backend.app.runs.models import KeptStepOutput, naive_utc_now
    from utk_curio.common.kept_sessions import new_session_id

    with storage.spec_write_lock(key, project_id):
        storage.record_outputs(key, project_id, [{"node_id": "n1", "filename": f"saved-{project_id}"}])
    now = naive_utc_now()
    db.session.add(KeptStepOutput(
        project_id=project_id, node_id="n1", step_key=uuid.uuid4().hex * 2, session_id=new_session_id(),
        output=json.dumps({"path": "kept", "dataType": "dataframe"}), output_path="kept",
        artifact_ids=json.dumps(["kept"]), size_bytes=10, made_by="owner", created_at=now, used_at=now,
    ))
    db.session.commit()
    return _stored_for(key, project_id)


def test_a_start_that_ships_the_same_changes_nothing_of_curios(client, db, ships):
    curios = seeded()
    key = str(curios.id)
    alpha, beta = _id_of("alpha"), _id_of("beta")
    stored = {each: _store_a_result(db, key, each) for each in (alpha, beta)}
    rows = {each: db.session.get(Project, each) for each in (alpha, beta)}
    before = {each: (row.created_at, row.spec_revision, storage.spec_revision(key, each)) for each, row in rows.items()}

    assert seed.seed_example_projects(curios) == 0

    db.session.expire_all()
    for each in (alpha, beta):
        row = db.session.get(Project, each)
        assert (row.created_at, row.spec_revision, storage.spec_revision(key, each)) == before[each]
        assert _stored_for(key, each) == stored[each], "a start dropped what was stored for a dataflow"


def test_a_start_puts_back_the_shipped_file_and_keeps_what_was_stored_for_it(client, db, ships):
    """Alpha ships another code for n1; Beta ships as before. Alpha's row stays
    the row it was, in its place in the gallery, and so do the results its runs
    kept, which are told by what made them; its saved output of a node whose
    code is another now goes, as a save of that code drops it."""
    curios = seeded()
    key = str(curios.id)
    alpha, beta = _id_of("alpha"), _id_of("beta")
    stored = {each: _store_a_result(db, key, each) for each in (alpha, beta)}
    made_at = db.session.get(Project, alpha).created_at

    ships("Alpha", "return 2")
    assert seed.seed_example_projects(curio_account()) == 1

    db.session.expire_all()
    assert storage.read_spec(key, alpha)["dataflow"]["nodes"][0]["content"] == "return 2"
    assert db.session.get(Project, alpha).created_at == made_at
    assert _stored_for(key, alpha) == ([], stored[alpha][1])
    assert _stored_for(key, beta) == stored[beta]


def test_a_start_puts_back_what_curios_own_sign_in_changed(client, db, ships):
    from utk_curio.backend.app.collaboration import dataflow_docs

    key = str(seeded().id)
    alpha = _id_of("alpha")
    with dataflow_docs.writing(key, alpha, dataflow_docs.by_curio(key, "test")) as spec:
        spec["dataflow"]["nodes"][0]["content"] = "return 'changed'"

    assert seed.seed_example_projects(curio_account()) == 1

    assert dataflow_docs.read(key, alpha)["dataflow"]["nodes"][0]["content"] == "return 1"


def test_a_dataflow_curio_ships_no_more_goes_and_one_it_ships_now_comes(client, db, ships, tmp_path):
    seeded()
    gamma = tmp_path / "shipped" / "gamma.json"
    gamma.write_text(json.dumps(_spec("Gamma")), encoding="utf-8")
    ships.listed[:] = [each for each in ships.listed if each.key != "alpha"]
    ships.listed.append(ShippedDataflow(key="gamma", path=gamma, source=SOURCE_EXAMPLE))

    curios = seeded()

    assert {row.id for row in Project.query.filter_by(user_id=curios.id)} == {_id_of("beta"), _id_of("gamma")}
    assert not storage.project_dir(str(curios.id), _id_of("alpha")).exists()


def test_the_guests_old_set_goes_and_what_else_it_owns_stays(client, db, ships, monkeypatch):
    """A Curio of the version before: the shared guest owned the shipped
    dataflows, under the ids Curio's have now, one it shipped then and ships
    no more among them. Its own dataflows, a local user's, are not these."""
    from utk_curio.backend.app.users.services import _shared_guest_user

    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    guest = _shared_guest_user()
    mine = services.save_project(guest, ProjectCreate(name="Mine", spec=_spec("Mine"))).id
    old = {_id_of(key) for key in ("alpha", "beta", "shipped-once")}
    for project_id in old:
        db.session.add(Project(id=project_id, user_id=guest.id, name="Old", slug=project_id, folder_path=""))
        storage.write_spec(GUEST_KEY, project_id, _spec("Old", "return 'old'"))
        storage.write_manifest(GUEST_KEY, project_id, 1, [], name="Old", description=None, thumbnail_accent="sky")
    db.session.commit()

    curios = seeded()

    db.session.expire_all()
    assert {row.id for row in Project.query.filter_by(user_id=curios.id)} == {_id_of("alpha"), _id_of("beta")}
    assert [row.id for row in Project.query.filter_by(user_id=guest.id)] == [mine]
    assert {each for each in old if storage.project_dir(GUEST_KEY, each).exists()} == set()
    assert storage.read_spec(GUEST_KEY, mine)["dataflow"]["name"] == "Mine"
    # What a start reads back from the guest's folder brings none of them back.
    assert services.reconcile_guest_projects(guest) == 0
    assert [(row.id, row.owner) for row in services.list_projects(guest)] == [
        (mine, "you"), (_id_of("beta"), "curio"), (_id_of("alpha"), "curio"),
    ]


def test_the_copies_an_account_was_given_before_are_its_own_and_can_be_deleted(client, db, ships):
    """Sign-up gave each account a copy of every shipped dataflow, under an
    id of its own. They stay, as ordinary dataflows."""
    user_id, token = _sign_up(client, "dana")
    given = str(uuid.uuid5(seed._EXAMPLES_NAMESPACE, f"{user_id}:alpha:a deployment's key"))
    db.session.add(Project(id=given, user_id=user_id, name="Alpha", slug="alpha", folder_path=""))
    db.session.commit()
    storage.write_spec(str(user_id), given, _spec("Alpha"))

    seeded()

    row = next(row for row in _gallery(client, token) if row["id"] == given)
    assert (row["owner"], row["categories"]["source"]) == ("you", None)
    deleted = client.delete(f"/api/projects/{given}", headers=_auth(token))
    assert deleted.status_code == 204 and {row["owner"] for row in _gallery(client, token)} == {"curio"}
