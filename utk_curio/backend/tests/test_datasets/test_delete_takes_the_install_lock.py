"""A delete removes the account's folders of a dataset under each folder's
install lock, the lock each install of the dataset's output takes.

A play installs a node's output into the account's folder of its dataset,
one install at a time under the folder's install lock
(``installer.output_install_lock``). Taking no lock, a delete that started
while a play installed the output removed the folder under it, and the play
then wrote its manifest into a folder of its own making: the store kept a
manifest whose data file was gone, after the delete answered that the
dataset was gone.

- a delete that starts while a play installs the dataset's output waits for
  the play, answers 200, and the store holds nothing of the dataset;
- a delete that cannot take the lock, its file finding no room, answers 200,
  saying the dataset is not gone and naming the folder it left, and the
  store keeps that folder whole, with its index row; what Curio made from
  its files went first.

The interleaving is forced with events, and every wait is bounded, so a
missing wait fails at an assertion and never hangs. The database is a file,
as on a server (``file_db_app``).
"""
from __future__ import annotations

import errno
import io
import os
from pathlib import Path

import pytest

from utk_curio.backend.app.datasets.install import installer
from utk_curio.backend.extensions import db
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers
from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import (
    PLAY_BYTES,
    STEP_SECONDS,
    _AskOrEnd,
    _held_at,
    _hers,
    _left_of,
    _output_in,
    _release_and_join,
    _start,
)

TOKEN = "delete-install-lock-token"


@pytest.fixture()
def alice(file_db_app):
    """alice, signed in, in the file database."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username="alice", name="Alice", email="alice@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=TOKEN))
    db.session.commit()
    return user


def _delete(application, dataset_id: str) -> tuple:
    """alice's delete of *dataset_id*: its status, whether it says the
    dataset is gone, and the words of its error."""
    resp = application.test_client().delete(f"/api/datasets/{dataset_id}", headers=auth_headers(TOKEN))
    body = resp.get_json(silent=True) or {}
    return resp.status_code, body.get("deleted"), str(body.get("error", ""))


def test_a_delete_that_starts_while_a_play_installs_the_output_waits_and_removes_it(
    file_db_app, alice, tmp_path, monkeypatch,
):
    """alice's play installs an output of a node of hers into her folder of
    its dataset, which holds none yet, and is held once it wrote the output's
    data file, before its manifest; her delete of the dataset starts then.
    The delete waits for the play and answers 200, saying the dataset is
    gone, and her store holds nothing of it."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(tmp_path / "shared_catalog"))
    dataset_id = installer.computed_dataset_id("count", "streets")
    user_key = _user_dir_key(alice)
    reached, release = _held_at(monkeypatch, installer, "replace_manifest", "play")
    delete_step = _AskOrEnd(monkeypatch, "delete", reached, release)

    def play():
        with file_db_app.app_context():
            return installer.install_computed_file_for_node(
                user_key, PLAY_BYTES, "play.csv", "csv", node_id="count", dataflow_id="streets",
            ).dest.name

    threads: list = []
    try:
        played = _start(threads, "play", play)
        reached.wait(STEP_SECONDS)
        deleted = _start(threads, "delete", delete_step.run(lambda: _delete(file_db_app, dataset_id)))
        delete_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (delete_step.while_held, played.get("value"), deleted.get("value")) == (
        True, f"{dataset_id}@1", (200, True, ""),
    ), (played, deleted)
    assert _left_of(alice, dataset_id) == []


def test_a_delete_that_cannot_take_the_install_lock_leaves_her_folder_and_names_it(
    file_db_app, alice, monkeypatch,
):
    """alice's store holds a table she uploaded, and the file of its folder's
    install lock finds no room as her delete of the table starts. The delete
    answers 200, saying the table is not gone and naming its folder as one it
    left, and her store keeps the folder whole, with its index row. What
    Curio made from the table's files, a thumbnail here, went first."""
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.projects.services import _user_dir_key

    table = b"tree,height\noak,12\n"
    uploaded = file_db_app.test_client().post(
        "/api/datasets/import", headers=auth_headers(TOKEN),
        data={"file": (io.BytesIO(table), "trees.csv")}, content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201, uploaded.get_data(as_text=True)
    dataset_id = uploaded.get_json()["id"]
    folder = _hers(alice, dataset_id)
    kept = _output_in(folder)
    lock = folder.parent / f".{folder.name}.install.lock"
    thumbnail = media_dirs.media_cache_dir(_user_dir_key(alice), dataset_id) / "0123456789abcdef-thumb.jpg"
    thumbnail.write_bytes(b"a thumbnail")
    real = file_locks.interprocess_lock

    def no_room_for_the_lock(lock_path, *args, **kwargs):
        if Path(lock_path) == lock:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(lock_path))
        return real(lock_path, *args, **kwargs)

    monkeypatch.setattr(file_locks, "interprocess_lock", no_room_for_the_lock)

    resp = file_db_app.test_client().delete(f"/api/datasets/{dataset_id}", headers=auth_headers(TOKEN))
    body = resp.get_json(silent=True) or {}

    assert (resp.status_code, body.get("deleted"), body.get("failedDirs")) == (200, False, [folder.name]), body
    assert (kept[1], _output_in(folder), index_repo.get_by_dir(_user_dir_key(alice), folder.name) is not None) == (
        table, kept, True,
    ), "her store lost the folder, or the row, of the table the delete left"
    assert not thumbnail.exists(), "what Curio made from the table's files stayed"


def test_a_delete_removes_what_curio_made_again_under_the_install_lock(file_db_app, alice, monkeypatch):
    """alice's store holds a table she uploaded. Her delete of it removes
    what Curio made from its files twice (``media_dirs.forget_media``):
    first, before its folder and its row go, with no lock held, and again
    once its folder has gone, while the delete still holds the folder's install lock,
    which an install of the dataset into her store takes. The delete answers
    200, saying the table is gone."""
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    uploaded = file_db_app.test_client().post(
        "/api/datasets/import", headers=auth_headers(TOKEN),
        data={"file": (io.BytesIO(b"tree,height\noak,12\n"), "trees.csv")}, content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201, uploaded.get_data(as_text=True)
    dataset_id = uploaded.get_json()["id"]
    folder = _hers(alice, dataset_id)
    lock = folder.parent / f".{folder.name}.install.lock"
    held, real = [], media_dirs.forget_media

    def forget_media(user_key, removed):
        held.append(file_locks.is_held(lock))
        return real(user_key, removed)

    monkeypatch.setattr(media_dirs, "forget_media", forget_media)

    assert _delete(file_db_app, dataset_id) == (200, True, "")
    assert held == [False, True], f"the install lock was held at each removal as {held}"
