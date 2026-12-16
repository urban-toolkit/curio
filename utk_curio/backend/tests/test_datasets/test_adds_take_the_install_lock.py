"""An add of a Data Catalog dataset copies its folder into the account's
store under the folder's install lock.

An add of a dataset the Data Catalog holds copies the dataset's folder into
the account's store where the store holds none, or one cut short
(``installer.install_dataset_from_catalog``). Taking no lock, two adds of one
dataset into one account at once each looked at the folder and copied it
with no regard for the other, and one removed what the other made: the
account's store kept no copy of a dataset its dataflow lists.

- two adds of one dataset at once, into two dataflows of one account, each
  answer 200, the account's folder holds the dataset's whole copy, with
  nothing else of it beside it, and each dataflow lists the dataset: where
  the second starts as the first is about to copy the folder, as the first
  is about to make it, and while the first copies its files;
- an add that cannot take the lock, its file finding no room, answers 503 in
  words that say why, and the store and the dataflow hold nothing of the
  dataset;
- an add whose copy finds no room on the disk or within its quota, or meets
  an input or output error, answers 503 in words that say why, and the store
  and the dataflow hold nothing of the dataset, its copy taken back; added
  again once there is room, it answers 200;
- an add whose count of its copy's rows, made under the lock, cannot be made
  now answers 503 in the read's words, and the store and the dataflow hold
  nothing of the dataset; one whose count is made writes it into the copy's
  manifest while the lock is still held, under the hold of the installer or
  of the add's caller, which such a write runs under only where that hold
  names the copy's folder (``installer.install_lock_held``);
- an add of a dataset whose rows name files of two collections the Data
  Catalog does not hold brings the first into the account's store, and is
  held as it writes the second's index, which then finds no room. An add of
  the first collection alone to another dataflow, started meanwhile, lists
  it only where the store holds it whole once both ended, and the dataset's
  add answers 503 in words that say why and keeps nothing of it.

The interleavings are forced with events, and every wait is bounded, so a
missing wait fails at an assertion and never hangs. The database is a file,
as on a server (``file_db_app``), and the Data Catalog is the test's own,
named by ``CURIO_CATALOG_ROOT``, which the install reads at each call. The
thread helpers are ``test_unpublish_takes_the_install_lock.py``'s.
"""
from __future__ import annotations

import errno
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
    HOLD_SECONDS,
    STEP_SECONDS,
    _AskOrEnd,
    _held_at,
    _output_in,
    _published,
    _release_and_join,
    _start,
)

TOKEN = "adds-install-lock-token"
#: A dataset the Data Catalog holds, which bob's store does not hold yet.
DATASET = "data.curio.street-counts"
#: A file of the dataset's entry in a second folder of it, and what it holds.
#: With two folders in the entry, an add held at the first file it copies
#: still has a folder to make, whichever the entry lists first.
NOTES, NOTES_BYTES = "notes/about.txt", b"Counted on a weekday.\n"
#: Where the first add is held, before the call runs, by the case's id: at
#: the copy of the dataset's folder into bob's store, at the copy of the
#: folder's tree, which makes the folder, and at the first file copied into
#: the folder. Each is a module and a function of it, found as the test runs.
HELD_AT = {
    "before-the-copy": ("utk_curio.backend.app.datasets.install.carry", "copy_folder"),
    "as-the-folder-is-made": ("shutil", "copytree"),
    "partway": ("shutil", "copyfile"),
}
#: A dataset of the Data Catalog whose rows name a file of each of
#: :data:`COLLECTIONS`, collections the Data Catalog does not hold, which
#: publishing kept for it, and the file of each its rows name.
FRAMES = "data.curio.street-frames"
COLLECTIONS = ("imported.x0123456789ab", "imported.x0123456789cd")
FILE_ID = "0123456789abcdef"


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


def _his(user, dataset_id: str = DATASET) -> Path:
    """The folder of *dataset_id*, :data:`DATASET` by default, in the store
    of *user*."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    return dataset_dir(_key(user), f"{dataset_id}@1")


def _left_of_it(user, dataset_id: str = DATASET) -> list[str]:
    """What the store of *user* holds of *dataset_id*, :data:`DATASET` by
    default: each name in it that names the dataset's folder, a folder set
    aside or cut short among them, but the file of the folder's install
    lock, which stays beside the folder."""
    store = _his(user, dataset_id).parent
    lock = f".{dataset_id}@1.install.lock"
    if not store.is_dir():
        return []
    return sorted(name for name in os.listdir(store) if f"{dataset_id}@1" in name and name != lock)


def _notes_in(folder: Path) -> bytes | None:
    """What the file :data:`NOTES` of the dataset folder *folder* holds; None
    where there is none."""
    notes = folder / NOTES
    return notes.read_bytes() if notes.is_file() else None


def _lists_it(user, dataflow_id: str, dataset_id: str = DATASET) -> bool:
    """Whether the dataflow *dataflow_id* of *user* lists *dataset_id*,
    :data:`DATASET` by default."""
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(_key(user), dataflow_id) or {}
    return dataset_id in {ref.get("datasetId") for ref in (spec.get("dataflow") or {}).get("datasets") or []}


def _add(application, dataflow_id: str, dataset_id: str = DATASET) -> tuple:
    """bob's add of *dataset_id*, :data:`DATASET` by default, to his dataflow
    *dataflow_id*: its status and the words of its error."""
    resp = application.test_client().post(
        f"/api/dataflows/{dataflow_id}/datasets/install",
        data=json.dumps({"datasetId": dataset_id}), headers=auth_headers(TOKEN),
    )
    return resp.status_code, str((resp.get_json(silent=True) or {}).get("error", ""))


@pytest.mark.parametrize("held", list(HELD_AT))
def test_two_adds_of_one_catalog_dataset_at_once_both_keep_its_whole_copy(
    held, file_db_app, bob, catalog, monkeypatch,
):
    """bob adds a dataset the Data Catalog holds, of which his store holds no
    copy, to two dataflows of his at once: the first add is held where the
    case says (:data:`HELD_AT`), and the second starts then. Each answers
    200, his folder holds the dataset's whole copy, with nothing else of it
    beside it, and each dataflow lists the dataset."""
    module, name = HELD_AT[held]
    entry = _published(catalog, DATASET, "Curio")
    (entry / NOTES).parent.mkdir()
    (entry / NOTES).write_bytes(NOTES_BYTES)
    his = _his(bob)
    client = file_db_app.test_client()
    flows = [create_project(client, TOKEN, name=flow) for flow in ("Bob's streets", "Bob's counts")]
    reached, release = _held_at(
        monkeypatch, importlib.import_module(module), name, "first",
        lambda _source, target, *_args, **_kwargs: his in (Path(target), *Path(target).parents),
    )
    second_step = _AskOrEnd(monkeypatch, "second", reached, release)
    threads: list = []
    try:
        first = _start(threads, "first", lambda: _add(file_db_app, flows[0]))
        reached.wait(STEP_SECONDS)
        second = _start(threads, "second", second_step.run(lambda: _add(file_db_app, flows[1])))
        second_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (second_step.while_held, first.get("value"), second.get("value")) == (
        True, (200, ""), (200, ""),
    ), (first, second)
    assert (_output_in(his), _notes_in(his), _left_of_it(bob)) == (
        ("data/out.csv", ENTRY_BYTES), NOTES_BYTES, [f"{DATASET}@1"],
    )
    assert [_lists_it(bob, flow) for flow in flows] == [True, True]


def test_an_add_that_cannot_take_the_install_lock_says_why_and_keeps_nothing(
    file_db_app, bob, catalog, monkeypatch,
):
    """bob adds a dataset the Data Catalog holds, of which his store holds no
    copy, where the file of his folder's install lock finds no room. The add
    answers 503 in words that say why, his store holds nothing of the
    dataset, and his dataflow does not list it."""
    from utk_curio.backend.app.common import file_locks

    _published(catalog, DATASET, "Curio")
    flow = create_project(file_db_app.test_client(), TOKEN, name="Bob's streets")
    lock = _his(bob).parent / f".{DATASET}@1.install.lock"
    real = file_locks.interprocess_lock

    def no_room_for_the_lock(lock_path, *args, **kwargs):
        if Path(lock_path) == lock:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(lock_path))
        return real(lock_path, *args, **kwargs)

    monkeypatch.setattr(file_locks, "interprocess_lock", no_room_for_the_lock)

    added = _add(file_db_app, flow)

    assert added == (503, f"The files of Street counts could not be copied: {os.strerror(errno.ENOSPC)}.")
    assert (_left_of_it(bob), _lists_it(bob, flow)) == ([], False)


@pytest.mark.parametrize("number", [errno.ENOSPC, errno.EDQUOT, errno.EIO], ids=errno.errorcode.get)
def test_an_add_from_the_data_catalog_that_finds_no_room_answers_503_and_keeps_nothing(
    number, file_db_app, bob, catalog, monkeypatch,
):
    """bob adds a dataset the Data Catalog holds, of which his store holds no
    copy, where each write of the copy into his store fails with *number*:
    no room on the disk, none within his quota, or an input or output error
    (``_support/full_disk.NoRoom``). The add answers 503 in words that say
    why, as an add whose count cannot be made now does, and takes its copy
    back: his store holds no folder and no index row of the dataset, and
    his dataflow does not list it. Added again once there is room, it
    answers 200, his store holds the dataset's whole copy, and his dataflow
    lists it."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.tests._support.full_disk import NoRoom

    entry = _published(catalog, DATASET, "Curio")
    (entry / NOTES).parent.mkdir()
    (entry / NOTES).write_bytes(NOTES_BYTES)
    flow = create_project(file_db_app.test_client(), TOKEN, name="Bob's streets")
    full = NoRoom(monkeypatch, number).fill(_his(bob).parent)

    added = _add(file_db_app, flow)
    left = (_left_of_it(bob), index_repo.get_by_dir(_key(bob), f"{DATASET}@1"), _lists_it(bob, flow))
    full.empty()
    again = _add(file_db_app, flow)

    assert full.failed, "the add wrote nothing where his store had no room"
    assert added == (503, f"The files of Street counts could not be copied: {os.strerror(number)}.")
    assert left == ([], None, False)
    assert (again, _output_in(_his(bob)), _notes_in(_his(bob)), _lists_it(bob, flow)) == (
        (200, ""), ("data/out.csv", ENTRY_BYTES), NOTES_BYTES, True,
    )


def test_an_add_whose_count_cannot_be_made_now_says_why_and_keeps_nothing(file_db_app, bob, catalog, monkeypatch):
    """bob adds a dataset the Data Catalog holds, whose manifest gives no
    count of its rows, of which his store holds no copy, where the read that
    counts his copy's rows cannot be made now (``dataset.count`` refused 503
    ``runner-unavailable``). The count is asked while his folder's install
    lock is held. The add answers 503 in the read's words, as its read of
    the rows' media is refused, his store holds nothing of the dataset, the
    copy taken back while the lock is still held, and his dataflow does not
    list it. Once the read can be made, the add answers 200 and his copy's
    manifest keeps the count."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.install import copy as dataset_copy
    from utk_curio.backend.app.datasets.install import installer
    from utk_curio.sandbox.reads import ReadRefused

    _published(catalog, DATASET, "Curio")
    flow = create_project(file_db_app.test_client(), TOKEN, name="Bob's streets")
    read, forget_placed = reads.read, dataset_copy.forget_placed
    held = []

    def lock_held(step):
        with installer.output_install_lock_if_free(_his(bob)) as free:
            held.append((step, not free))

    def count_refused(kind, *args, **kwargs):
        if kind == "dataset.count":
            lock_held("counted")
            raise ReadRefused(503, "runner-unavailable", "No read slot is free now.")
        return read(kind, *args, **kwargs)

    def taken_back(user_key, placed):
        lock_held("taken back")
        return forget_placed(user_key, placed)

    monkeypatch.setattr(reads, "read", count_refused)
    monkeypatch.setattr(dataset_copy, "forget_placed", taken_back)
    added = _add(file_db_app, flow)
    left = (_left_of_it(bob), _lists_it(bob, flow))
    monkeypatch.setattr(reads, "read", read)
    again = _add(file_db_app, flow)

    assert added == (503, "The files of Street counts could not be copied: No read slot is free now.")
    assert held == [("counted", True), ("taken back", True)]
    assert left == ([], False)
    assert again == (200, "")
    assert json.loads((_his(bob) / "manifest.json").read_text(encoding="utf-8")).get("rowCount") == 1


def test_an_adds_count_is_written_into_its_copys_manifest_while_the_install_lock_is_held(
    file_db_app, bob, catalog, monkeypatch,
):
    """bob adds a dataset the Data Catalog holds, whose manifest gives no
    count of its rows, of which his store holds no copy. The add writes its
    count into his copy's manifest while his folder's install lock is held,
    so no action that takes the lock makes, replaces or removes the folder
    between the count and that write, and answers 200, the count kept."""
    from utk_curio.backend.app.datasets.install import installer

    _published(catalog, DATASET, "Curio")
    flow = create_project(file_db_app.test_client(), TOKEN, name="Bob's streets")
    his = _his(bob)
    write_whole = installer.write_whole
    held = []

    def written(target, write, **kwargs):
        if Path(target) == his / "manifest.json":
            with installer.output_install_lock_if_free(his) as free:
                held.append(not free)
        return write_whole(target, write, **kwargs)

    monkeypatch.setattr(installer, "write_whole", written)

    added = _add(file_db_app, flow)

    assert added == (200, "")
    assert held == [True]
    assert json.loads((his / "manifest.json").read_text(encoding="utf-8")).get("rowCount") == 1


def test_a_write_under_the_install_lock_its_caller_holds_runs_only_where_that_hold_names_the_folder(
    tmp_path, monkeypatch,
):
    """A write beside a dataset file under the install lock its caller
    holds (``installer.install_lock_held``), as an add's count of its copy,
    runs where the folders of the locks the caller holds name the folder,
    however its path is written, and takes no lock of its own, since the
    lock is not reentrant. Where they do not name it, the write is refused
    before it runs."""
    from utk_curio.backend.app.datasets.install import installer

    store = tmp_path / "store"
    folder = store / "data.curio.streets@1"
    folder.mkdir(parents=True)

    def taken_again(dest):
        raise AssertionError(f"the install lock of {dest.name} was taken again")

    monkeypatch.setattr(installer, "output_install_lock", taken_again)
    held = frozenset({folder.resolve()})
    ran = []

    with installer.install_lock_held(store / ".." / "store" / folder.name, held):
        ran.append("held")
    with pytest.raises(RuntimeError, match="the install lock of data.curio.other@1 is not held"):
        with installer.install_lock_held(store / "data.curio.other@1", held):
            ran.append("not held")

    assert ran == ["held"]


def _frames_with_their_collections(catalog: Path) -> None:
    """:data:`FRAMES` in the Data Catalog *catalog*, its rows naming
    :data:`FILE_ID` of each of :data:`COLLECTIONS`, and each of those
    collections kept for it beside the accounts' folders, its manifest and
    its index of that file, as publishing keeps each collection the rows of
    a dataset it publishes name that the Data Catalog does not hold
    (``carry.companion``)."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, write_manifest
    from utk_curio.backend.app.datasets.install import carry

    entry = catalog / f"{FRAMES}@1"
    (entry / "data").mkdir(parents=True)
    rows = [{"image_url": f"/api/datasets/{collection}/media/{FILE_ID}?variant=original"} for collection in COLLECTIONS]
    (entry / "data" / "rows.json").write_text(json.dumps(rows), encoding="utf-8")
    write_manifest(DatasetManifest(
        id=FRAMES, name="Street frames", version="1.0.0", format="json", description="",
        publisher="alice", license="MIT", tags=[], data_file="data/rows.json", major=1,
    ), entry)
    for collection in COLLECTIONS:
        kept = carry.companion(entry.name) / carry.COLLECTIONS / f"{collection}@1"
        (kept / "data").mkdir(parents=True)
        (kept / "manifest.json").write_text(json.dumps({
            "id": collection, "name": "Street photos", "version": "1.0.0", "format": "collection",
            "dataFile": "data/index.parquet", "compatibility": {"major": 1},
            "collection": {"kind": "image", "sourceId": "source.curio.example-storage@1", "resourceId": collection,
                           "fileCount": 1},
        }), encoding="utf-8")
        pq.write_table(pa.table({"file_id": [FILE_ID], "kind": ["image"]}), kept / "data" / "index.parquet")


def test_an_add_of_a_collection_another_add_brings_lists_it_only_where_the_store_keeps_it_whole(
    file_db_app, bob, catalog, monkeypatch,
):
    """bob adds :data:`FRAMES`, of which his store holds nothing, to a
    dataflow of his: the add copies its folder, brings the first of the two
    collections its rows name into his store, and is held as it writes the
    second's index. He adds the first collection alone to another dataflow
    of his then, and that add is let run until it ends or asks for an
    install lock. The second collection's index then finds no room. Once
    both ended, the dataset's add answers 503 in words that say why, and
    neither his store nor his first dataflow holds anything of the dataset;
    and his other dataflow lists the first collection only where his store
    holds it whole: the add of it alone answers 200 and lists it, or 404 and
    lists nothing, his store holding none of it."""
    from utk_curio.backend.app.datasets.install import carry

    _frames_with_their_collections(catalog)
    client = file_db_app.test_client()
    flows = [create_project(client, TOKEN, name=flow) for flow in ("Bob's frames", "Bob's photos")]
    reached, release = threading.Event(), threading.Event()
    real = carry._write_over

    def no_room_for_the_second(path, *args, **kwargs):
        """The dataset's add's write of the second collection's index: held,
        then no room."""
        if (threading.current_thread().name == "first" and f"{COLLECTIONS[1]}@1" in str(path)
                and not reached.is_set()):
            reached.set()
            release.wait(timeout=HOLD_SECONDS)
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))
        return real(path, *args, **kwargs)

    monkeypatch.setattr(carry, "_write_over", no_room_for_the_second)
    alone_step = _AskOrEnd(monkeypatch, "alone", reached, release)
    threads: list = []
    try:
        first = _start(threads, "first", lambda: _add(file_db_app, flows[0], FRAMES))
        reached.wait(STEP_SECONDS)
        alone = _start(threads, "alone", alone_step.run(lambda: _add(file_db_app, flows[1], COLLECTIONS[0])))
        alone_step.came.wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (alone_step.while_held, first.get("value")) == (
        True, (503, f"The files of Street frames could not be copied: {os.strerror(errno.ENOSPC)}."),
    ), first
    assert (_left_of_it(bob, FRAMES), _lists_it(bob, flows[0], FRAMES)) == ([], False)
    status = (alone.get("value") or (None, ""))[0]
    listed = _lists_it(bob, flows[1], COLLECTIONS[0])
    whole = _output_in(_his(bob, COLLECTIONS[0]))[1] is not None
    assert (status, listed, whole) in {(200, True, True), (404, False, False)}, (
        "his other dataflow lists the collection, and his store does not hold it whole", alone,
    )
