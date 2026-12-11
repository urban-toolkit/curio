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
  its files went first;
- a start's drop of a dataflow's outputs or of the hosted guests' uploads
  that meets a folder whose install lock an action holds waits for it, then
  removes the folder;
- a listing of the store whose count ends while such a drop holds the
  folder's install lock writes nothing beside the folder's file, and the
  Install of a node's output whose count could not be made then waits for
  the drop, writing nothing beside the file while it holds the lock, then
  finds no folder and makes none (``file_meta.keep_counts``);
- the install of an output that names no node waits for an action that
  holds its folder's install lock, as a node's output's install does;
- an upload's install holds its folder's install lock from before it makes
  the folder, as every other install does: a start's drop of the hosted
  guests' uploads that finds the folder as the upload is installed waits
  for the install, then removes the folder whole, and an upload's install
  that meets such a drop holding the lock waits, then makes the folder
  anew.

The interleaving is forced with events, and every wait is bounded, so a
missing wait fails at an assertion and never hangs. The database is a file,
as on a server (``file_db_app``).
"""
from __future__ import annotations

import errno
import io
import json
import os
import shutil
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


#: A hosted guest's folder, named as ``visitor_copies.visitor_of`` names it.
VISITOR = "v" + "0123456789abcdef" * 2

#: What a start drops (``visitor_copies.drop_all``): the outputs a dataflow
#: saved to the store, and the files the hosted guests uploaded.
DROPS = ("a-dataflows-outputs", "the-hosted-guests-uploads")


def _rows_folder(user_key: str, name: str) -> Path:
    """The dataset folder *name* in the store of *user_key*: its manifest and
    a CSV file of one row."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    folder = dataset_dir(user_key, name)
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "rows.csv").write_bytes(PLAY_BYTES)
    (folder / "manifest.json").write_text(json.dumps({
        "id": name.split("@", 1)[0], "name": "Rows", "version": "1.0.0", "format": "csv",
        "dataFile": "data/rows.csv", "compatibility": {"major": 1},
    }), encoding="utf-8")
    return folder


@pytest.mark.parametrize("drop", DROPS)
def test_a_starts_drop_that_meets_a_folders_install_lock_held_waits_and_removes_the_folder(file_db_app, drop):
    """A start's drop of a dataflow's outputs or of the hosted guests'
    uploads (``user_store.drop_dataflow_outputs``, ``drop_uploads``) that
    meets a folder whose install lock an action holds, the store's listing
    as it keeps a count in the folder's manifest among them, waits for the
    action, as a delete does, then removes the folder and names none it
    left."""
    import threading

    from utk_curio.backend.app.datasets.repositories import user_store

    user_key = "7"
    if drop == "a-dataflows-outputs":
        folder = _rows_folder(user_key, f"{installer.computed_dataset_id('count', 'streets')}@1")
        none_left: object = set()

        def dropping():
            return user_store.drop_dataflow_outputs(user_key, ["streets"])
    else:
        folder = _rows_folder(user_key, f"imported.{VISITOR}.x0123456789ab@1")
        none_left = []

        def dropping():
            return user_store.drop_uploads(user_key)

    def in_the_app():
        with file_db_app.app_context():
            return dropping()

    threads: list = []
    ended = threading.Event()
    try:
        with installer.output_install_lock(folder):
            dropped = _start(threads, "drop", in_the_app, ended=ended)
            # Time for a drop that takes no lock to remove the folder.
            ended.wait(2)
            while_held = (ended.is_set(), folder.is_dir())
    finally:
        _release_and_join(threads, threading.Event())

    assert while_held == (False, True), "the drop removed the folder while an action held its install lock"
    assert dropped == {"value": none_left}, dropped
    assert not folder.exists(), "the drop left the folder"


#: A time long past, in nanoseconds, given to a file beside a data file, so
#: that a write of it shows in the time of its last change.
LONG_AGO_NS = 1_000_000_000 * 1_000_000_000


def _beside(folder: Path) -> dict:
    """Each file of the ``data/`` of the folder *folder*, with what it holds
    and the time of its last change."""
    return {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in sorted((folder / "data").iterdir())}


def _held_as_it_removes(monkeypatch, folder: Path):
    """Hold the thread ``drop`` at its first removal of *folder*, which a
    start's drop makes under the folder's install lock: the (reached,
    release) events (:func:`_held_at`)."""
    return _held_at(
        monkeypatch, shutil, "rmtree", "drop",
        when=lambda path, *args, **kwargs: Path(path).resolve() == folder.resolve(),
    )


def _dropping(application, drop: str, user_key: str):
    """The start's drop *drop* (:data:`DROPS`) of the store of *user_key*,
    made in the app: what it names as left."""
    from utk_curio.backend.app.datasets.repositories import user_store

    def dropping():
        with application.app_context():
            if drop == "a-dataflows-outputs":
                return user_store.drop_dataflow_outputs(user_key, ["streets"])
            return user_store.drop_uploads(user_key)

    return dropping


@pytest.mark.parametrize("drop", DROPS)
def test_a_listing_whose_count_ends_as_a_starts_drop_holds_the_folders_lock_writes_nothing_beside_the_file(
    file_db_app, alice, monkeypatch, drop,
):
    """alice's listing of her store counts the rows of a dataset whose
    manifest holds no count, a node's output whose count is owed or a table
    a hosted guest uploaded, and its count ends as a start's drop of the
    dataflow's outputs or of the hosted guests' uploads holds the folder's
    install lock, before the drop removes the folder. The listing writes
    nothing beside the dataset's file while the drop holds the lock, and
    lists the dataset with no count; once the drop goes on, it removes the
    folder and names none it left."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure import file_meta
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository
    from utk_curio.backend.app.projects.services import _user_dir_key

    user_key = _user_dir_key(alice)
    if drop == "a-dataflows-outputs":
        folder = _rows_folder(user_key, f"{installer.computed_dataset_id('count', 'streets')}@1")
        file_meta.mark_count_owed(folder / "data" / "rows.csv")
        os.utime(file_meta.meta_path(folder / "data" / "rows.csv"), ns=(LONG_AGO_NS, LONG_AGO_NS))
        none_left: object = set()
    else:
        folder = _rows_folder(user_key, f"imported.{VISITOR}.x0123456789ab@1")
        none_left = []
    reached, release = _held_as_it_removes(monkeypatch, folder)
    read = reads.read
    threads: list = []
    drops: list = []
    as_held: list = []

    def counted_as_the_drop_holds_the_lock(kind, files, *args, **kwargs):
        if kind != "dataset.count" or drops:
            return read(kind, files, *args, **kwargs)
        drops.append(_start(threads, "drop", _dropping(file_db_app, drop, user_key)))
        reached.wait(STEP_SECONDS)
        as_held.append(_beside(folder))
        return {"rows": 1, "features": None}

    monkeypatch.setattr(reads, "read", counted_as_the_drop_holds_the_lock)
    try:
        items = UserDatasetRepository(alice).list_items()
        after_the_listing = _beside(folder)
    finally:
        _release_and_join(threads, release)

    assert as_held == [after_the_listing], "the listing wrote beside the file while the drop held the folder's lock"
    assert [item.get("rowCount") for item in items] == [None], items
    assert drops == [{"value": none_left}], drops
    assert not folder.exists(), "the drop left the folder"


def test_an_installs_owed_count_that_meets_a_starts_drop_holding_the_folders_lock_waits_and_writes_nothing(
    file_db_app, alice, monkeypatch,
):
    """The Install of a node's output of alice's keeps that its count is
    owed where the count could not be made now, waiting for the folder's
    install lock (``file_meta.count_and_keep`` with *owe*, as
    ``CatalogMutations.install_dataset`` calls it). Its count's read is
    refused, 503, as a start's drop of the dataflow's outputs holds the
    folder's install lock, before the drop removes the folder. The Install
    waits for the drop, writing nothing beside the output's file while the
    drop holds the lock; the drop removes the folder and names none it left,
    and the Install, finding no folder, keeps nothing and makes none."""
    import threading

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.infrastructure import file_meta
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.sandbox.reads import ReadRefused

    user_key = _user_dir_key(alice)
    folder = _rows_folder(user_key, f"{installer.computed_dataset_id('count', 'streets')}@1")
    reached, release = _held_as_it_removes(monkeypatch, folder)
    read = reads.read
    threads: list = []
    drops: list = []

    def refused_as_the_drop_holds_the_lock(kind, files, *args, **kwargs):
        if kind != "dataset.count" or drops:
            return read(kind, files, *args, **kwargs)
        drops.append(_start(threads, "drop", _dropping(file_db_app, "a-dataflows-outputs", user_key)))
        reached.wait(STEP_SECONDS)
        raise ReadRefused(503, "runner-unavailable", "No read slot is free now.")

    monkeypatch.setattr(reads, "read", refused_as_the_drop_holds_the_lock)
    ended = threading.Event()
    try:
        kept = _start(threads, "install", lambda: file_meta.count_and_keep(
            folder, "data/rows.csv", "csv", account=None, owe=True,
        ), ended=ended)
        reached.wait(STEP_SECONDS)
        # Time for a keep that takes no lock to write beside the file.
        ended.wait(2)
        while_held = (ended.is_set(), sorted(path.name for path in (folder / "data").iterdir()))
    finally:
        _release_and_join(threads, release)

    assert while_held == (False, ["rows.csv"]), "the Install wrote beside the file while the drop held its lock"
    assert kept == {"value": None}, kept
    assert drops == [{"value": set()}], drops
    assert not folder.exists(), "the folder the drop removed was made again"


def test_the_install_of_an_output_that_names_no_node_waits_for_an_action_holding_its_folders_lock(
    file_db_app, alice,
):
    """The install of an output that names no node into alice's store
    (``installer.install_computed_file``, which an add of such an output
    makes) comes while an action holds its folder's install lock. It waits
    for the action, as the install of a node's output does: nothing of it
    is in her store while the action holds the lock, and once the action
    lets it go the folder holds the output's file."""
    import hashlib
    import threading

    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.projects.services import _user_dir_key

    user_key = _user_dir_key(alice)
    folder = dataset_dir(user_key, f"computed.x{hashlib.sha256(PLAY_BYTES).hexdigest()[:8]}@1")

    def install():
        with file_db_app.app_context():
            return installer.install_computed_file(user_key, PLAY_BYTES, "rows.csv", "csv").dest

    threads: list = []
    ended = threading.Event()
    try:
        with installer.output_install_lock(folder):
            installed = _start(threads, "install", install, ended=ended)
            # Time for an install that takes no lock to write the folder.
            ended.wait(2)
            while_held = (ended.is_set(), folder.exists())
    finally:
        _release_and_join(threads, threading.Event())

    assert while_held == (False, False), "the install wrote the folder while an action held its install lock"
    assert installed == {"value": folder}, installed
    assert (folder / "data" / "rows.csv").read_bytes() == PLAY_BYTES


#: The table a hosted guest uploads.
UPLOAD_BYTES = b"tree,height\noak,12\n"


def _uploading(application, user_key: str):
    """A hosted guest's upload of a table into the store of *user_key*, made
    in the app as an import of hers makes it
    (``installer.install_imported_file``): the folder it made, resolved."""

    def uploading():
        with application.app_context():
            return installer.install_imported_file(
                user_key, UPLOAD_BYTES, "trees.csv", "csv", visitor=VISITOR,
            ).dest.resolve()

    return uploading


def _files_in(folder: Path) -> dict:
    """Each file the folder *folder* holds, by its path in it, with what it
    holds."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*")) if path.is_file()
    }


def test_a_starts_drop_that_meets_an_uploads_install_waits_for_it_then_removes_the_folder_whole(
    file_db_app, monkeypatch,
):
    """A hosted guest's upload is being installed into the store as a
    start's drop of the hosted guests' uploads comes
    (``user_store.drop_uploads``): the install has made the upload's folder
    and put its file there, and is held before it writes the folder's
    manifest. The drop finds the folder and waits for the install, which
    holds the folder's install lock from before it makes the folder: while
    the install is held, the drop has not ended and the folder is there.
    Once the install goes on, it ends with the folder whole, and the drop
    then removes the folder and names none it left."""
    import threading

    from utk_curio.backend.app.datasets.infrastructure.storage import list_user_datasets

    user_key = "7"
    reached, release = _held_at(monkeypatch, installer, "write_manifest", "upload")
    threads: list = []
    ended = threading.Event()
    try:
        uploaded = _start(threads, "upload", _uploading(file_db_app, user_key))
        reached.wait(STEP_SECONDS)
        folders = [path for path in list_user_datasets(user_key) if path.name.startswith(f"imported.{VISITOR}.")]
        dropped = _start(threads, "drop", _dropping(file_db_app, "the-hosted-guests-uploads", user_key), ended=ended)
        # Time for a drop that meets no lock to remove the folder.
        ended.wait(2)
        while_held = (ended.is_set(), [folder.is_dir() for folder in folders])
    finally:
        _release_and_join(threads, release)

    assert while_held == (False, [True]), "the drop removed the upload's folder while its install was held"
    assert uploaded == {"value": folders[0]}, uploaded
    assert dropped == {"value": []}, dropped
    assert not folders[0].exists(), "the drop left the upload's folder"


def test_an_uploads_install_that_meets_a_starts_drop_holding_its_folders_lock_waits_then_makes_the_folder_anew(
    file_db_app, monkeypatch,
):
    """A start's drop of the hosted guests' uploads holds the install lock
    of the folder of an earlier upload of a hosted guest, before it removes
    the folder, as a new upload of hers is installed into a folder of that
    name (its name given here, since each upload's is new). The install
    waits for the drop, writing nothing in the folder while the drop holds
    the lock; the drop removes the folder and names none it left, and the
    install then makes the folder anew: it holds the new upload's file,
    which its manifest names, and nothing of the earlier upload."""
    import threading
    import types
    import uuid

    user_key = "7"
    folder = _rows_folder(user_key, f"imported.{VISITOR}.x0123456789ab@1").resolve()
    before = _files_in(folder)
    named = uuid.UUID(hex="0123456789ab" + "0" * 20)
    monkeypatch.setattr(installer, "uuid", types.SimpleNamespace(uuid4=lambda: named))
    reached, release = _held_as_it_removes(monkeypatch, folder)
    threads: list = []
    ended = threading.Event()
    try:
        dropped = _start(threads, "drop", _dropping(file_db_app, "the-hosted-guests-uploads", user_key))
        reached.wait(STEP_SECONDS)
        uploaded = _start(threads, "upload", _uploading(file_db_app, user_key), ended=ended)
        # Time for an install that takes no lock to write in the folder.
        ended.wait(2)
        while_held = (ended.is_set(), _files_in(folder))
    finally:
        _release_and_join(threads, release)

    assert while_held == (False, before), "the upload wrote in the folder while the drop held its install lock"
    assert dropped == {"value": []}, dropped
    assert uploaded == {"value": folder}, uploaded
    assert _output_in(folder) == ("data/trees.csv", UPLOAD_BYTES)
    assert sorted(_files_in(folder)) == ["data/trees.csv", "manifest.json"], _files_in(folder)
