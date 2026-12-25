"""A start with ``--with-examples`` puts Curio's dataflows in place, whose
they were before, and leaves everyone's own.

The server module runs as the launcher runs it, ``python -m backend.server``,
up to the point where it would serve, on a database and a state folder of the
test's own. Its startup work on the accounts and their dataflows is done for
real; its timers, the monitor and the bucket mount service are left out, by
the pieces ``test_backend_startup_once.py`` names."""

from __future__ import annotations

import runpy
import uuid

import pytest

from utk_curio.backend import config
from utk_curio.backend.app import config_class
from utk_curio.backend.app.common.user_storage import GUEST_KEY
from utk_curio.backend.app.projects import seed, services, storage
from utk_curio.backend.app.projects.models import Project
from utk_curio.backend.app.projects.schemas import ProjectCreate
from utk_curio.backend.extensions import db
from utk_curio.backend.tests._unit_fixtures import app_on_a_file

from .test_backend_startup_once import STARTUP_WORK

#: What of the startup work is not an account's or a dataflow's.
LEFT_OUT = [name for name in STARTUP_WORK if any(part in name for part in (".tasks.", ".kept.", ".monitor.", ".discovery."))]


@pytest.fixture()
def start(tmp_path, monkeypatch):
    """``start()``: the server module started once, with the examples unless
    ``start(examples=False)``, as a start after a stop finds what it left."""
    from flask_socketio import SocketIO

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / ".curio"))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / ".curio" / "data"))
    for name in ("CURIO_BACKEND_PROCESS", "CURIO_BACKEND_PROCESSES", "WERKZEUG_RUN_MAIN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FLASK_USE_RELOADER", "0")
    for name in LEFT_OUT:
        monkeypatch.setattr(name, lambda *args, **kwargs: None)
    monkeypatch.setattr("utk_curio.backend.app.agents.service.start_picture_sweep", lambda app: None)
    monkeypatch.setattr("utk_curio.backend.app.datasets.install.media_grants.start_opening_saved_outputs",
                        lambda app: None)
    monkeypatch.setattr("utk_curio.backend.thread_stacks.register", lambda: True)
    monkeypatch.setattr("utk_curio.sandbox.util.duckdb_threads.release_default_connection",
                        lambda *args, **kwargs: None)
    monkeypatch.setattr(SocketIO, "run", lambda *args, **kwargs: None)
    database = tmp_path / "start.db"
    # The class every app is made with: once a test loaded the settings again
    # (test_backend_debug_flag.py), config.Config is another.
    monkeypatch.setattr(config_class, "SQLALCHEMY_DATABASE_URI", f"sqlite:///{database}")

    def run(examples: bool = True) -> None:
        monkeypatch.setattr(config, "CURIO_SEED_EXAMPLES", examples)
        monkeypatch.setenv("CURIO_SEED_EXAMPLES", "1" if examples else "0")
        db.session.commit()
        runpy.run_module("utk_curio.backend.server", run_name="__main__")
        db.session.expire_all()

    with app_on_a_file(database):
        yield run


def _shipped_ids() -> set:
    return {str(uuid.uuid5(seed._EXAMPLES_NAMESPACE, each.key)) for each in seed.shipped_dataflows()}


def _spec(name: str) -> dict:
    return {"dataflow": {"name": name, "nodes": [
        {"id": "n1", "type": "curio.builtin/python-computation", "content": "return 'mine'"},
    ], "edges": []}}


def _guest():
    from utk_curio.backend.app.users.services import _shared_guest_user

    return _shared_guest_user()


def _owned(user) -> set:
    return {row.id for row in Project.query.filter_by(user_id=user.id)}


def test_a_local_users_dataflows_outlive_a_start_and_curios_are_beside_them(start, monkeypatch):
    """Without ``--deploy`` the shared guest is the one local user. A start
    used to delete every dataflow of theirs that is no example."""
    monkeypatch.setattr(config, "CURIO_NO_AUTH", True)
    start()
    guest = _guest()
    mine = services.save_project(guest, ProjectCreate(name="Mine", spec=_spec("Mine"))).id

    start()

    assert mine in _owned(guest), "the start deleted the local user's own dataflow"
    assert storage.read_spec(GUEST_KEY, mine)["dataflow"]["nodes"][0]["content"] == "return 'mine'"
    from utk_curio.backend.app.users.repositories import curio_account

    assert _owned(guest) == {mine} and _owned(curio_account()) == _shipped_ids()
    assert {row.owner for row in services.list_projects(guest)} == {"you", "curio"}


def test_a_second_start_writes_none_of_curios_again(start):
    from utk_curio.backend.app.users.repositories import curio_account

    start()
    curios = curio_account()
    key = str(curios.id)
    before = {project_id: storage.spec_revision(key, project_id) for project_id in _owned(curios)}

    start()

    assert curio_account().id == curios.id
    assert {project_id: storage.spec_revision(key, project_id) for project_id in _owned(curios)} == before
    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets
    from utk_curio.backend.app.datasets.seed import example_dep_dataset_dirs

    assert {folder.name for folder in list_user_datasets(key)} == set(example_dep_dataset_dirs())


def test_an_upgrade_gives_curio_the_dataflows_the_shared_guest_owned(start):
    """As the version before left them, under the ids links to them name."""
    guest = _guest()
    for project_id in _shipped_ids():
        db.session.add(Project(id=project_id, user_id=guest.id, name="Old", slug=project_id, folder_path=""))
        storage.write_spec(GUEST_KEY, project_id, _spec("Old"))
        storage.write_manifest(GUEST_KEY, project_id, 1, [], name="Old")
    db.session.commit()

    start()

    from utk_curio.backend.app.users.repositories import curio_account

    curios = curio_account()
    assert _owned(guest) == set() and _owned(curios) == _shipped_ids()
    folder = storage.project_dir(GUEST_KEY, "any").parent
    assert not folder.exists() or list(folder.iterdir()) == []
    assert all(storage.read_spec(str(curios.id), project_id) is not None for project_id in _shipped_ids())


def test_a_hosted_start_shows_every_visitor_no_dataflow_of_an_account_that_is_gone(start, monkeypatch):
    """The folder of an account whose row is gone, as after the database is
    emptied. A start moved its dataflows into the shared guest's account, for
    the one local user; on a Curio with accounts, every visitor would open
    them."""
    monkeypatch.setattr(config, "CURIO_NO_AUTH", False)
    theirs = str(uuid.uuid4())
    storage.write_spec("4711", theirs, _spec("Private"))
    storage.write_manifest("4711", theirs, 1, [], name="Private")

    start()

    assert theirs not in {row.id for row in services.list_projects(_guest())}
    assert db.session.get(Project, theirs) is None
    assert storage.read_spec("4711", theirs) is not None, "the start took the dataflow's files"


def test_a_start_without_the_examples_makes_no_account_of_curios(start):
    from utk_curio.backend.app.users.repositories import curio_account

    start(examples=False)

    assert curio_account() is None and Project.query.count() == 0
