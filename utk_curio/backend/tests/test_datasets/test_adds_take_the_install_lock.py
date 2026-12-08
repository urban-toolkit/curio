"""An add of a Data Catalog dataset copies its folder into the account's
store under the folder's install lock.

An add of a dataset the Data Catalog holds copies the dataset's folder into
the account's store where the store holds none
(``installer.install_dataset_from_catalog``). Taking no lock, a second add of
the dataset into the same account could copy the folder while the first,
which had found none, was about to: the first then found the folder there,
failed, and removed it, the copy the second's dataflow lists.

- two adds of one dataset at once, into two dataflows of one account, each
  answer 200, the account's folder holds the dataset's whole copy, with
  nothing else of it beside it, and each dataflow lists the dataset.

The interleaving is forced with events, and every wait is bounded, so a
missing wait fails at an assertion and never hangs. The database is a file,
as on a server (``file_db_app``), and the Data Catalog is the test's own,
named by ``CURIO_CATALOG_ROOT``, which the install reads at each call. The
thread helpers are ``test_unpublish_takes_the_install_lock.py``'s.
"""
from __future__ import annotations

import importlib
import json
import os
import threading
from pathlib import Path

import pytest

from utk_curio.backend.extensions import db
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project
from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import (
    ENTRY_BYTES,
    STEP_SECONDS,
    _held_at,
    _output_in,
    _published,
    _release_and_join,
    _signal_at_the_install_lock,
    _start,
)

TOKEN = "adds-install-lock-token"
#: A dataset the Data Catalog holds, which bob's store does not hold yet.
DATASET = "data.curio.street-counts"
#: Where the first add is held, before the call runs: at the copy of the
#: dataset's folder into bob's store, and at the copy of the folder's tree
#: that copy makes. Each is a module and a function of it, found as the test
#: runs.
HELD_AT = {
    "at-the-folders-copy": ("utk_curio.backend.app.datasets.install.carry", "copy_folder"),
    "at-the-trees-copy": ("shutil", "copytree"),
}


@pytest.fixture()
def bob(file_db_app):
    """bob, signed in, in the file database."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKEN))
    db.session.commit()
    return user


@pytest.fixture()
def catalog(tmp_path, monkeypatch):
    """The Data Catalog's folder, the test's own."""
    root = tmp_path / "data_catalog"
    root.mkdir()
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(root))
    return root


def _key(user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


def _his(user) -> Path:
    """The folder of the dataset in the store of *user*."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    return dataset_dir(_key(user), f"{DATASET}@1")


def _left_of_it(user) -> list[str]:
    """What the store of *user* holds of the dataset: each name in it that
    names the dataset's folder, a folder set aside or cut short among them,
    but the file of the folder's install lock, which stays beside the
    folder."""
    store = _his(user).parent
    lock = f".{DATASET}@1.install.lock"
    if not store.is_dir():
        return []
    return sorted(name for name in os.listdir(store) if f"{DATASET}@1" in name and name != lock)


def _lists_it(user, dataflow_id: str) -> bool:
    """Whether the dataflow *dataflow_id* of *user* lists the dataset."""
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(_key(user), dataflow_id) or {}
    return DATASET in {ref.get("datasetId") for ref in (spec.get("dataflow") or {}).get("datasets") or []}


def _add(application, dataflow_id: str) -> tuple:
    """bob's add of the dataset to his dataflow *dataflow_id*: its status and
    the words of its error."""
    resp = application.test_client().post(
        f"/api/dataflows/{dataflow_id}/datasets/install",
        data=json.dumps({"datasetId": DATASET}), headers=auth_headers(TOKEN),
    )
    return resp.status_code, str((resp.get_json(silent=True) or {}).get("error", ""))


@pytest.mark.parametrize("held", list(HELD_AT))
def test_two_adds_of_one_catalog_dataset_at_once_both_keep_its_whole_copy(
    held, file_db_app, bob, catalog, monkeypatch,
):
    """bob adds a dataset the Data Catalog holds, of which his store holds no
    copy, to two dataflows of his at once: the first add is held as it is
    about to copy the dataset's folder into his store, and the second starts
    then. Each answers 200, his folder holds the dataset's whole copy, with
    nothing else of it beside it, and each dataflow lists the dataset."""
    module, name = HELD_AT[held]
    _published(catalog, DATASET, "Curio")
    his = _his(bob)
    client = file_db_app.test_client()
    flows = [create_project(client, TOKEN, name=flow) for flow in ("Bob's streets", "Bob's counts")]
    reached, release = _held_at(
        monkeypatch, importlib.import_module(module), name, "first",
        lambda _source, target, *_args, **_kwargs: Path(target) == his,
    )
    settled = threading.Event()
    _signal_at_the_install_lock(monkeypatch, "second", settled)
    threads: list = []
    try:
        first = _start(threads, "first", lambda: _add(file_db_app, flows[0]))
        reached_in_time = reached.wait(STEP_SECONDS)
        assert reached_in_time, "the first add never copied the dataset's folder"
        second = _start(threads, "second", lambda: _add(file_db_app, flows[1]), ended=settled)
        settled_in_time = settled.wait(STEP_SECONDS)
        assert settled_in_time, "the second add neither asked for the install lock nor ended"
    finally:
        _release_and_join(threads, release)

    assert (first.get("value"), second.get("value")) == ((200, ""), (200, "")), (first, second)
    assert (_output_in(his), _left_of_it(bob)) == (("data/out.csv", ENTRY_BYTES), [f"{DATASET}@1"])
    assert [_lists_it(bob, flow) for flow in flows] == [True, True]
