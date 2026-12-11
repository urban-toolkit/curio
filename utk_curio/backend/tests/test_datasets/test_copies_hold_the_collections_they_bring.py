"""A copy that brings a collection into a store holds the collection's
install lock, and an add lists a folder of the store only once it found it
whole under its lock.

A dataset's rows can name files of a collection the shared catalog does not
hold, which a copy of the dataset into another store brings with it
(``datasets/install/carry.py``): it puts the collection in that store, with
only the files the rows name, or adds the rows it lacks to the index of the
collection the store holds. Each action that makes, replaces or removes a
folder of a store holds the folder's install lock
(``installer.output_install_lock``), and a copy that brings a collection
holds the collection's too, in one set with those of its own folders.

- bob, invited to edit two dataflows of alice's, asks her to add his
  collection to one and a table whose rows name a file of it to the other.
  Her Apply of the collection puts it in her store, then finds no room for
  its cached files, while her Apply of the table starts: the collection's
  answers 409, the table's 200, and her store holds the collection whole,
  with the file the table's rows name;
- her Apply of the collection that starts as her Apply of the table is
  about to put the collection in her store waits for it, and both answer
  200;
- her delete of the collection that starts as her add of a published
  dataset adds rows to the collection's index leaves no folder of the
  collection without its manifest, and a later Apply of the table puts the
  collection in her store whole;
- an add given a folder that is gone, which looks the dataset up again as
  an Apply puts the dataset in her store and then takes it back, lists it
  only where her store holds it whole; and so does an add of a layer group
  whose layer an Apply puts in her store and takes back, twice;
- an add, an add of a layer group, a seed of an example's dataset, an
  unpublish and an Apply each hold the install lock of each collection they
  bring; each says to try again, and keeps nothing, where carry would bring
  a collection it does not hold each time it tries, an add of a layer group
  copying its layers as they resolved at each try; and carry refuses a
  collection whose install lock its caller does not hold;
- an add, an add of a layer group and an Apply list a folder of the store
  only where they found it whole under its lock, a folder looked up again
  among them;
- an add of a dataset the shared catalog holds, which her dataflow lists
  and her store no longer holds, copies it again and lists it, and so do an
  add of its layer group and her Add to all projects; an add of her own
  dataset, which her dataflow lists and her store no longer holds, answers
  404 in words that say so; an add whose folder in her store is not whole
  refuses in words that say so and lists nothing; and an add whose folder
  is gone at each look, after each look-up found it, says to try again and
  lists nothing.

The interleavings are forced with events, and every wait is bounded; no
wait is asserted. A hook records where each step came, and that is asserted
with the end state once the threads ended. The database is a file, as on a
server (``file_db_app``), and the shared catalog is the test's own, named by
``CURIO_CATALOG_ROOT``. The thread helpers are
``test_unpublish_takes_the_install_lock.py``'s. Names main lacks are looked
up inside the tests, so the module imports there and each test fails on its
own.
"""
from __future__ import annotations

import contextlib
import errno
import json
import os
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.extensions import db
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers, create_project
from utk_curio.backend.tests.test_datasets.test_unpublish_takes_the_install_lock import (
    HOLD_SECONDS,
    STEP_SECONDS,
    _held_at,
    _release_and_join,
    _start,
)

#: How alice and bob sign in.
SIGN_INS = {"alice": "alice-sign-in-for-collections-held", "bob": "bob-sign-in-for-collections-held"}
#: bob's collection, by its id in his store, which the shared catalog does
#: not hold, and the files it holds.
COLLECTION = "imported.x0123456789ab"
FILES = ("0123456789abcdef", "0123456789abcdee")
#: bob's table, whose rows name the first of :data:`FILES`.
TABLE = "imported.x0123456789cd"
#: bob's table, whose rows name no file.
PLAIN = "imported.x0123456789aa"
#: A dataset the shared catalog holds, whose rows name the second of
#: :data:`FILES`, and for which publishing kept :data:`COLLECTION`.
PUBLISHED = "imported.x0123456789ef"
#: A layer group's id, and two of its layers, tables that name no file.
LAYER_GROUP = "netcdf.xlayers"
LAYERS = ("imported.layer-near", "imported.layer-far")
#: Two layers of the group the shared catalog holds, tables whose rows name
#: one of :data:`FILES` each, for which publishing kept :data:`COLLECTION`.
FRAME_LAYERS = ("imported.frames-near", "imported.frames-far")
#: How many times a copy tries where the collections it would bring change
#: under it (``installer.TRIES``).
TRIES = 3
#: How the words of an Apply that finds no room end.
NO_ROOM = f" could not be copied: {os.strerror(errno.ENOSPC)}."
#: How the words of a copy whose collections changed each time it tried end.
TRY_AGAIN = " could not be copied: another action was changing them. Try again."
#: A table the shared catalog holds, whose rows name no file.
SHARED = "imported.x0123456789bb"
#: How the words of an add of a dataset neither her store nor the shared
#: catalog holds end.
NOT_IN_HER_STORE = " could not be added: it is not in your store."
#: How the words of an add of a dataset whose folder in her store is not
#: whole end.
NOT_WHOLE = " could not be added: your store's copy of it is not whole."
#: How the words of an add whose folder another action changed each time it
#: looked at it end.
CHANGING = " could not be added: another action was changing it. Try again."


def _signed_in(username: str):
    """The account *username*, signed in as :data:`SIGN_INS` names it."""
    from utk_curio.backend.app.users.models import User, UserSession

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.flush()
    db.session.add(UserSession(user_id=user.id, token=SIGN_INS[username]))
    db.session.commit()
    return user


@pytest.fixture()
def people(file_db_app, tmp_path, monkeypatch):
    """alice and bob, in the file database, as on a server, and a shared
    catalog of the test's own."""
    catalog = tmp_path / "data_catalog"
    catalog.mkdir()
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    return SimpleNamespace(alice=_signed_in("alice"), bob=_signed_in("bob"), catalog=catalog, app=file_db_app)


def _key(user) -> str:
    from utk_curio.backend.app.projects.services import _user_dir_key

    return _user_dir_key(user)


def _folder(user, dataset_id: str) -> Path:
    """The folder of *dataset_id* in the store of *user*."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    return dataset_dir(_key(user), f"{dataset_id}@1")


def _collection(folder: Path, files) -> None:
    """:data:`COLLECTION` in the store folder *folder*, its index of
    *files*, as an add from the Discovery Catalog keeps one."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    (folder / "data").mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({
        "id": COLLECTION, "name": "Street photos", "version": "1.0.0", "format": "collection",
        "dataFile": "data/index.parquet", "compatibility": {"major": 1},
        "collection": {"kind": "image", "sourceId": "source.curio.example-storage@1", "resourceId": COLLECTION,
                       "fileCount": len(files)},
    }), encoding="utf-8")
    pq.write_table(pa.table({"file_id": list(files), "kind": ["image"] * len(files)}),
                   folder / "data" / "index.parquet")


def _table(folder: Path, dataset_id: str, name: str, files=(), *, publisher: str = "bob", **fields) -> None:
    """The table *dataset_id*, named *name*, in the folder *folder*, of a
    store or of the shared catalog: a row for each of *files*, naming it as
    a file of :data:`COLLECTION`, or one row that names none."""
    from utk_curio.backend.app.datasets.domain.manifest import DatasetManifest, write_manifest

    rows = [{"image_url": f"/api/datasets/{COLLECTION}/media/{file_id}?variant=original"} for file_id in files]
    (folder / "data").mkdir(parents=True)
    (folder / "data" / "rows.json").write_text(json.dumps(rows or [{"tree": "oak"}]), encoding="utf-8")
    write_manifest(DatasetManifest(
        id=dataset_id, name=name, version="1.0.0", format="json", description="", publisher=publisher,
        license="MIT", tags=[], data_file="data/rows.json", major=1, **fields,
    ), folder)


def _layer(folder: Path, layer: str, *, newer: bool, files=()) -> None:
    """The layer *layer* of :data:`LAYER_GROUP` in the folder *folder*, the
    newer of two or the older: a table whose rows name *files*."""
    dated = "2026-08-02T00:00:00Z" if newer else "2026-08-01T00:00:00Z"
    where = layer.rsplit("-", 1)[1]
    _table(folder, layer, f"Street layer {where}", files, group_id=LAYER_GROUP, layer_name=where,
           created_at=dated, updated_at=dated)


def _bobs(people) -> None:
    """bob's store: :data:`COLLECTION`, with each of :data:`FILES`,
    :data:`TABLE` and :data:`PLAIN`."""
    _collection(_folder(people.bob, COLLECTION), FILES)
    _table(_folder(people.bob, TABLE), TABLE, "Street frames", FILES[:1])
    _table(_folder(people.bob, PLAIN), PLAIN, "Street trees")


def _kept_for(entry: Path, files) -> None:
    """:data:`COLLECTION`, its index of *files*, kept for the shared
    catalog's entry *entry* beside the accounts' folders, as publishing
    keeps each collection the rows of a dataset it publishes name
    (``carry.companion``)."""
    from utk_curio.backend.app.datasets.install import carry

    _collection(carry.companion(entry.name) / carry.COLLECTIONS / f"{COLLECTION}@1", files)


def _published(people, publisher: str = "bob") -> Path:
    """:data:`PUBLISHED` in the shared catalog, published by *publisher*, and
    :data:`COLLECTION`, with each of :data:`FILES`, kept for it."""
    entry = people.catalog / f"{PUBLISHED}@1"
    _table(entry, PUBLISHED, "Street counts", FILES[1:], publisher=publisher)
    _kept_for(entry, FILES)
    return entry


def _dataflows(people, *names: str) -> list:
    """Dataflows of alice's, named *names*, which bob is invited to edit."""
    from utk_curio.backend.app.projects import access

    client = people.app.test_client()
    flows = [create_project(client, SIGN_INS["alice"], name=name) for name in names]
    for flow in flows:
        access.add_editor(people.alice, flow, "bob")
    return flows


def _answer(resp) -> tuple:
    """A route's answer: its status and the words of its error."""
    return resp.status_code, str((resp.get_json(silent=True) or {}).get("error", ""))


def _asked(people, flow: str, dataset_id: str) -> dict:
    """bob's request that alice add his *dataset_id* to her dataflow *flow*."""
    asked = people.app.test_client().post(f"/api/dataflows/{flow}/datasets/requests", json={"datasetId": dataset_id},
                                          headers=auth_headers(SIGN_INS["bob"]))
    assert asked.status_code == 201, asked.get_data(as_text=True)
    return asked.get_json()["request"]


def _apply(people, flow: str, request: dict) -> tuple:
    """alice's Apply of *request* on her dataflow *flow*: its answer."""
    return _answer(people.app.test_client().post(
        f"/api/dataflows/{flow}/datasets/requests/{request['proposalId']}/apply",
        headers=auth_headers(SIGN_INS["alice"]),
    ))


def _add(people, flow: str, dataset_id: str, given: dict | None = None, *, by: str = "alice") -> tuple:
    """The add of *dataset_id* to the dataflow *flow* by *by*, given the
    item *given* where one is: its answer."""
    body = {"datasetId": dataset_id, **({"sourceItem": given} if given else {})}
    return _answer(people.app.test_client().post(f"/api/dataflows/{flow}/datasets/install", json=body,
                                                 headers=auth_headers(SIGN_INS[by])))


def _listed_item(people, flow: str, dataset_id: str) -> dict:
    """The item of *dataset_id* the Data Catalog lists for alice's dataflow
    *flow*, which her Add to project gives the add."""
    got = people.app.test_client().get(f"/api/datasets/{dataset_id}?dataflowId={flow}",
                                       headers=auth_headers(SIGN_INS["alice"]))
    assert got.status_code == 200, got.get_data(as_text=True)
    return got.get_json()


def _in_all_projects(people, dataset_id: str) -> tuple:
    """alice's Add to all projects of *dataset_id*: its status, and the words
    of its error and of each project it did not add it to."""
    resp = people.app.test_client().post("/api/datasets/defaults", json={"datasetId": dataset_id},
                                         headers=auth_headers(SIGN_INS["alice"]))
    body = resp.get_json(silent=True) or {}
    said = [str(body.get("error") or "")] + [
        str(project.get("error") or "not added") for project in body.get("projects") or [] if not project.get("ok")
    ]
    return resp.status_code, " ".join(words for words in said if words)


def _delete(people, dataset_id: str) -> tuple:
    """alice's delete of her dataset *dataset_id*: its answer."""
    return _answer(people.app.test_client().delete(f"/api/datasets/{dataset_id}",
                                                   headers=auth_headers(SIGN_INS["alice"])))


def _unpublish(people, dataset_id: str) -> tuple:
    """bob's unpublish of *dataset_id*: its answer."""
    return _answer(people.app.test_client().delete(f"/api/datasets/publish/{dataset_id}",
                                                   headers=auth_headers(SIGN_INS["bob"])))


def _listed(user, flow: str) -> set:
    """The ids of the datasets the dataflow *flow* of *user* lists."""
    from utk_curio.backend.app.projects import storage as projects_storage

    spec = projects_storage.read_spec(_key(user), flow) or {}
    return {ref.get("datasetId") for ref in (spec.get("dataflow") or {}).get("datasets") or []}


def _whole(folder: Path) -> bool:
    """Whether *folder* is whole: its manifest loads and names a data file
    it holds."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest

    try:
        return (folder / load_dataset_manifest(folder).data_file).is_file()
    except (ManifestError, OSError, ValueError):
        return False


def _files_in(folder: Path) -> set:
    """The ids of the files the index of the collection in *folder* holds;
    none where the folder is not whole."""
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest

    if not _whole(folder):
        return set()
    return set(pq.read_table(folder / load_dataset_manifest(folder).data_file)["file_id"].to_pylist())


def _strays(user) -> list:
    """What a copy stopped partway could leave in the store of *user*: a
    folder or a file under a temporary name, by its name."""
    store = _folder(user, COLLECTION).parent
    if not store.is_dir():
        return []
    return sorted(name for name in os.listdir(store) if name.endswith((".partial", ".copy", ".earlier", ".aside")))


class _Watched:
    """What the thread *name* came to, each recorded as it came: an ask for
    the install lock of the store folder *folder* while another hold has it
    (``"asked"``), and its end (``"ended"``), which :meth:`run` records.
    ``came[k]`` is set as it comes to the (k + 1)th of those, and every one
    as it ends; ``seen`` holds, for each, what it was and, for each action
    *held* names by its (reached, release) events, whether that action had
    reached its held step and was not released yet, so whether it still
    held its locks."""

    def __init__(self, monkeypatch, name: str, folder: Path, *held: tuple, steps: int = 1):
        from utk_curio.backend.app.datasets.install import installer

        self.folder = folder.resolve()
        self.held = held
        self.came = [threading.Event() for _ in range(steps)]
        self.seen: list = []
        real = installer.output_install_lock

        @contextlib.contextmanager
        def watched(dest):
            if (threading.current_thread().name == name and Path(dest).resolve() == self.folder
                    and self._held()):
                self._record("asked")
            with real(dest):
                yield

        monkeypatch.setattr(installer, "output_install_lock", watched)

    def _held(self) -> bool:
        from utk_curio.backend.app.common import file_locks

        return file_locks.is_held(self.folder.parent / f".{self.folder.name}.install.lock")

    def _record(self, what: str) -> None:
        self.seen.append((what, tuple(reached.is_set() and not release.is_set() for reached, release in self.held)))
        for event in self.came if what == "ended" else self.came[len(self.seen) - 1:len(self.seen)]:
            event.set()

    def run(self, work):
        """*work*, with its end recorded."""
        def ran():
            try:
                return work()
            finally:
                self._record("ended")
        return ran

    def early(self, steps: int = 1) -> list:
        """For each of the first *steps* it came to, whether each held
        action had reached its held step and was not released yet."""
        return [releases for _what, releases in self.seen[:steps]]


def _no_room_once_held(monkeypatch, module, name: str, threads: dict, dataset_name: str) -> None:
    """Hold each thread *threads* names at its first call of *module*'s
    *name* until its release, ``threads[thread] = (reached, release)``, then
    raise that its files find no room, naming *dataset_name*; a held thread
    waits for its release HOLD_SECONDS at most."""
    from utk_curio.backend.app.datasets.install import carry

    real = getattr(module, name)

    def no_room(*args, **kwargs):
        held = threads.get(threading.current_thread().name)
        if held is not None and not held[0].is_set():
            held[0].set()
            held[1].wait(timeout=HOLD_SECONDS)
            raise carry.FilesNotCopied(dataset_name, OSError(errno.ENOSPC, os.strerror(errno.ENOSPC)))
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, no_room)


def _status(outcome: dict):
    """The status of a thread's answer, as :func:`_start` keeps it."""
    return (outcome.get("value") or (None, ""))[0]


# -- A copy's collections and another action's at once ---------------------------

def test_an_apply_whose_table_needs_a_collection_another_apply_takes_back_puts_it_in_her_store_whole(
    people, monkeypatch,
):
    """bob, invited to edit two of alice's dataflows, asks her to add his
    collection to the first and his table, whose rows name a file of it, to
    the second. Her Apply of the collection puts it in her store, which held
    none, and is held as it copies its cached files. Her Apply of the table
    starts then, and is let run until it asks for the collection's install
    lock while the first holds it, or ends. The cached files then find no
    room. Once both ended: the collection's Apply answers 409 in words that
    say why; the table's answers 200 and its dataflow lists the table; and
    her store holds the collection whole, with the file the table's rows
    name."""
    from utk_curio.backend.app.datasets.application import editor_requests as dataset_requests

    _bobs(people)
    flows = _dataflows(people, "Street photos", "Street frames")
    requests = [_asked(people, flows[0], COLLECTION), _asked(people, flows[1], TABLE)]
    reached, release = threading.Event(), threading.Event()
    _no_room_once_held(monkeypatch, dataset_requests, "_copy_cached_files", {"collection": (reached, release)},
                       "Street photos")
    table = _Watched(monkeypatch, "table", _folder(people.alice, COLLECTION), (reached, release))
    threads: list = []
    try:
        first = _start(threads, "collection", lambda: _apply(people, flows[0], requests[0]))
        reached.wait(STEP_SECONDS)
        second = _start(threads, "table", table.run(lambda: _apply(people, flows[1], requests[1])))
        table.came[0].wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    status, said = first.get("value") or (None, "")
    assert (table.early(), status, said.endswith(NO_ROOM), second.get("value")) == (
        [(True,)], 409, True, (200, ""),
    ), (first, second, table.seen)
    assert TABLE in _listed(people.alice, flows[1])
    assert FILES[0] in _files_in(_folder(people.alice, COLLECTION)), (
        "her store lost the collection, or the file, the table her dataflow lists names"
    )


def test_an_apply_of_a_collection_that_starts_as_a_copy_is_about_to_put_it_in_place_waits_and_both_answer_200(
    people, monkeypatch,
):
    """bob, invited to edit two of alice's dataflows, asks her to add his
    table, whose rows name a file of his collection, to the first and the
    collection to the second. Her Apply of the table copies it into her
    store, which held neither, and is held as it is about to put the
    collection, made beside its place, in place. Her Apply of the
    collection starts then, and is let run until it asks for the
    collection's install lock while the first holds it, or ends. Once both
    ended: both answer 200, each dataflow lists what it asked for, and her
    store holds the collection whole, with the file the table's rows name,
    and nothing beside it."""
    from utk_curio.backend.app.datasets.install import carry

    _bobs(people)
    flows = _dataflows(people, "Street frames", "Street photos")
    requests = [_asked(people, flows[0], TABLE), _asked(people, flows[1], COLLECTION)]
    reached, release = _held_at(monkeypatch, carry, "_place_staged", "table",
                                lambda _key, put, *_args, **_kwargs: bool(put.staged))
    collection = _Watched(monkeypatch, "collection", _folder(people.alice, COLLECTION), (reached, release))
    threads: list = []
    try:
        first = _start(threads, "table", lambda: _apply(people, flows[0], requests[0]))
        reached.wait(STEP_SECONDS)
        second = _start(threads, "collection", collection.run(lambda: _apply(people, flows[1], requests[1])))
        collection.came[0].wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (collection.early(), first.get("value"), second.get("value")) == (
        [(True,)], (200, ""), (200, ""),
    ), (first, second, collection.seen)
    assert (TABLE in _listed(people.alice, flows[0]), COLLECTION in _listed(people.alice, flows[1])) == (True, True)
    assert (FILES[0] in _files_in(_folder(people.alice, COLLECTION)), _strays(people.alice)) == (True, [])


def test_a_delete_of_a_collection_that_starts_as_an_add_adds_rows_to_its_index_leaves_no_folder_of_it_cut_short(
    people, monkeypatch,
):
    """alice's store holds bob's collection with one of its files, as an
    earlier add brought it. She adds to a dataflow of hers a dataset the
    shared catalog holds whose rows name the other file, and the add is held
    as it writes the rows it adds to the collection's index. Her delete of
    the collection starts then, and is let run until it asks for the
    collection's install lock while the add holds it, or ends. Once both
    ended, both answer 200, and no folder of the collection is left in her
    store without its manifest. bob, invited to edit another of her
    dataflows, asks her to add his table, whose rows name the first file:
    her Apply answers 200, and her store holds the collection whole, with
    that file."""
    from utk_curio.backend.app.datasets.install import carry

    _bobs(people)
    _published(people)
    hers = _folder(people.alice, COLLECTION)
    _collection(hers, FILES[:1])
    flows = _dataflows(people, "Street counts", "Street frames")
    request = _asked(people, flows[1], TABLE)
    index = hers / "data" / "index.parquet"
    reached, release = _held_at(monkeypatch, carry, "_write_over", "add",
                                lambda path, *_args, **_kwargs: Path(path) == index)
    delete = _Watched(monkeypatch, "delete", hers, (reached, release))
    threads: list = []
    try:
        added = _start(threads, "add", lambda: _add(people, flows[0], PUBLISHED))
        reached.wait(STEP_SECONDS)
        deleted = _start(threads, "delete", delete.run(lambda: _delete(people, COLLECTION)))
        delete.came[0].wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (delete.early(), added.get("value"), _status(deleted)) == (
        [(True,)], (200, ""), 200,
    ), (added, deleted, delete.seen)
    assert not hers.exists() or (hers / "manifest.json").is_file(), (
        "a folder of the collection is left in her store without its manifest"
    )
    assert (_apply(people, flows[1], request), FILES[0] in _files_in(hers)) == ((200, ""), True)


def test_an_add_given_a_folder_that_is_gone_lists_the_dataset_only_where_her_store_holds_it_whole(
    people, monkeypatch,
):
    """alice adds bob's table to a dataflow of hers, given an item that
    names a folder her store does not hold. As the add looks the table up
    again, her Apply of bob's request for it, on another dataflow he edits,
    puts the table in her store and is held as it brings what its rows
    need, and the add goes on, let run until it asks for the table's
    install lock while the Apply holds it, or ends. What the rows need then
    finds no room. Once both ended, the Apply answers 409, and her dataflow
    lists the table only where her store holds it whole: the add answers
    200 and lists it, or 404 and lists nothing, her store holding none of
    it."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.datasets.install import carry

    _bobs(people)
    flows = _dataflows(people, "Street trees", "Park trees")
    request = _asked(people, flows[1], PLAIN)
    hers = _folder(people.alice, PLAIN)
    reached, release = threading.Event(), threading.Event()
    _no_room_once_held(monkeypatch, carry, "into_account", {"apply": (reached, release)}, "Street trees")
    threads: list = []
    applied: dict = {}
    real = DatasetCatalogService.get_dataset

    def looked_up_again(self, dataset_id, *args, **kwargs):
        """The add's look-up of the table after its look: the Apply starts,
        and the look-up goes on once the Apply is held."""
        if threading.current_thread().name == "add" and dataset_id == PLAIN and not applied:
            applied["outcome"] = _start(threads, "apply", lambda: _apply(people, flows[1], request))
            reached.wait(STEP_SECONDS)
        return real(self, dataset_id, *args, **kwargs)

    monkeypatch.setattr(DatasetCatalogService, "get_dataset", looked_up_again)
    add = _Watched(monkeypatch, "add", hers, (reached, release))
    gone = {"id": PLAIN, "title": "Street trees", "origin": "imported", "format": "json", "dirName": f"{PLAIN}@1"}
    try:
        added = _start(threads, "add", add.run(lambda: _add(people, flows[0], PLAIN, gone)))
        add.came[0].wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (add.early(), _status(applied.get("outcome") or {})) == ([(True,)], 409), (
        added, applied, add.seen,
    )
    assert (_status(added), PLAIN in _listed(people.alice, flows[0]), _whole(hers)) in {
        (200, True, True), (404, False, False),
    }, ("her dataflow lists the table, and her store does not hold it whole", added)


def test_an_add_of_a_layer_group_lists_a_layer_only_where_her_store_holds_it_whole(people, monkeypatch):
    """bob, invited to edit two of alice's dataflows, asks her to add to each
    his layer of a group whose other layer the shared catalog holds. Her
    Apply of the first puts his layer in her store, which held none, and is
    held as it brings what the layer's rows need. She adds the group to a
    third dataflow of hers, and the add is let run until it asks for the
    layer's install lock while the Apply holds it, or ends. The Apply then
    finds no room and takes back the layer. As the add looks the layer up
    again, her Apply of the second request puts the layer in her store and
    is held as the first was, and the add goes on, let run until it asks for
    the layer's install lock while that Apply holds it, or ends. That Apply
    then finds no room too. Once all ended: both Applies answer 409, and the
    group's add lists a layer only where her store holds it whole: it
    answers 200, or 404 where the layer is gone."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.datasets.install import carry

    _layer(_folder(people.bob, LAYERS[0]), LAYERS[0], newer=True)
    _layer(people.catalog / f"{LAYERS[1]}@1", LAYERS[1], newer=False)
    flows = _dataflows(people, "Street layers", "Near street", "Near park")
    requests = [_asked(people, flow, LAYERS[0]) for flow in flows[1:]]
    held = {name: (threading.Event(), threading.Event()) for name in ("first", "second")}
    _no_room_once_held(monkeypatch, carry, "into_account", held, "Street layer near")
    threads: list = []
    applied: dict = {}
    looked: list = []
    real = DatasetCatalogService.get_dataset

    def looked_up_again(self, dataset_id, *args, **kwargs):
        """The group's look-up of the layer after its first look: the
        second Apply starts, and the look-up goes on once it is held."""
        if threading.current_thread().name == "group" and dataset_id == LAYERS[0]:
            looked.append(dataset_id)
            if len(looked) == 2:
                applied["second"] = _start(threads, "second", lambda: _apply(people, flows[2], requests[1]))
                held["second"][0].wait(STEP_SECONDS)
        return real(self, dataset_id, *args, **kwargs)

    monkeypatch.setattr(DatasetCatalogService, "get_dataset", looked_up_again)
    group = _Watched(monkeypatch, "group", _folder(people.alice, LAYERS[0]), held["first"], held["second"], steps=2)
    try:
        applied["first"] = _start(threads, "first", lambda: _apply(people, flows[1], requests[0]))
        held["first"][0].wait(STEP_SECONDS)
        added = _start(threads, "group", group.run(lambda: _add(people, flows[0], LAYER_GROUP)))
        group.came[0].wait(STEP_SECONDS)
        held["first"][1].set()
        group.came[1].wait(STEP_SECONDS)
    finally:
        held["first"][1].set()
        _release_and_join(threads, held["second"][1])

    assert (group.early(2), [_status(applied.get(name) or {}) for name in held]) == (
        [(True, False), (False, True)], [409, 409],
    ), (added, applied, group.seen)
    listed = _listed(people.alice, flows[0]) & set(LAYERS)
    whole = {layer for layer in LAYERS if _whole(_folder(people.alice, layer))}
    assert (_status(added), tuple(sorted(listed - whole))) in {(200, ()), (404, ())}, (
        "her dataflow lists a layer her store does not hold whole", added, listed, whole,
    )


# -- Each copy holds the collections it brings -------------------------------------

def _an_add(people) -> SimpleNamespace:
    """bob adds :data:`PUBLISHED`, which the shared catalog holds, to a
    dataflow of his: his store receives its folder and the collection its
    rows name."""
    _published(people)
    flow = create_project(people.app.test_client(), SIGN_INS["bob"], name="Bob's counts")
    return SimpleNamespace(act=lambda: _add(people, flow, PUBLISHED, by="bob"), user=people.bob, own=[PUBLISHED],
                           done=(200, ""), refused=409)


def _an_add_of_a_layer_group(people) -> SimpleNamespace:
    """bob adds a group of two layers the shared catalog holds, whose rows
    name one file of :data:`COLLECTION` each, to a dataflow of his: his store
    receives both layers' folders and the collection."""
    for at, layer in enumerate(FRAME_LAYERS):
        entry = people.catalog / f"{layer}@1"
        _layer(entry, layer, newer=at == 0, files=FILES[at:at + 1])
        _kept_for(entry, FILES[at:at + 1])
    flow = create_project(people.app.test_client(), SIGN_INS["bob"], name="Bob's frames")
    return SimpleNamespace(act=lambda: _add(people, flow, LAYER_GROUP, by="bob"), user=people.bob,
                           own=list(FRAME_LAYERS), done=(200, ""), refused=409)


def _a_seed(people) -> SimpleNamespace:
    """bob's store seeded with :data:`PUBLISHED`, as a start seeds each
    dataset an example declares (``seed._install_missing``): it receives its
    folder and the collection its rows name. A seed has no answer of its
    own: it keeps the words of each copy it could not make for its caller,
    here with no status."""
    from utk_curio.backend.app.datasets import seed

    _published(people)

    def act() -> tuple:
        provisioned = seed._install_missing(_key(people.bob), (f"{PUBLISHED}@1",))
        if provisioned.seeded and not provisioned.not_copied:
            return 200, ""
        return None, " ".join(provisioned.not_copied)

    return SimpleNamespace(act=act, user=people.bob, own=[PUBLISHED], done=(200, ""), refused=None)


def _an_unpublish(people) -> SimpleNamespace:
    """bob unpublishes :data:`PUBLISHED`, of which his store holds no copy:
    his store receives its folder and the collection its rows name."""
    _published(people, str(people.bob))
    return SimpleNamespace(act=lambda: _unpublish(people, PUBLISHED), user=people.bob, own=[PUBLISHED],
                           done=(200, ""), refused=409)


def _an_apply(people) -> SimpleNamespace:
    """bob, invited to edit alice's dataflow, asks her to add his table,
    whose rows name a file of his collection: her Apply puts both in her
    store."""
    _bobs(people)
    (flow,) = _dataflows(people, "Street frames")
    request = _asked(people, flow, TABLE)
    return SimpleNamespace(act=lambda: _apply(people, flow, request), user=people.alice, own=[TABLE],
                           done=(200, ""), refused=409, flow=flow, request=request)


#: Each action that copies a dataset whose rows name a collection the
#: receiving store does not hold, by its id; Save a copy into another
#: account is ``test_published_derived_files.py``'s.
COPIES = {
    "add": _an_add,
    "add-layer-group": _an_add_of_a_layer_group,
    "seed": _a_seed,
    "unpublish": _an_unpublish,
    "apply": _an_apply,
}


def _brought(monkeypatch) -> list:
    """Each collection carry brings, as it brings it: its store folder's
    name, and whether a hold has that folder's install lock then."""
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.datasets.install import carry

    brought: list = []
    real = carry._carry_collection

    def watched(source, target, *args, **kwargs):
        target = Path(target)
        brought.append((target.name, file_locks.is_held(target.parent / f".{target.name}.install.lock")))
        return real(source, target, *args, **kwargs)

    monkeypatch.setattr(carry, "_carry_collection", watched)
    return brought


def _refused(monkeypatch) -> list:
    """The name of the class of each error carry's copy into a store raises,
    as it raises it."""
    from utk_curio.backend.app.datasets.install import carry

    refused: list = []
    real = carry.into_account

    def watched(*args, **kwargs):
        try:
            return real(*args, **kwargs)
        except Exception as error:
            refused.append(type(error).__name__)
            raise

    monkeypatch.setattr(carry, "into_account", watched)
    return refused


@pytest.mark.parametrize("copy", list(COPIES))
def test_each_copy_holds_the_install_lock_of_each_collection_it_brings(copy, people, monkeypatch):
    """Each action of :data:`COPIES` succeeds, and holds the install lock of
    the collection it brings each time carry brings it."""
    case = COPIES[copy](people)
    brought = _brought(monkeypatch)

    answer = case.act()

    assert (answer, bool(brought), [name for name, held in brought if not held]) == (case.done, True, []), brought


@pytest.mark.parametrize("copy", list(COPIES))
def test_a_copy_whose_collections_change_each_time_it_tries_says_to_try_again_and_keeps_nothing(
    copy, people, monkeypatch,
):
    """Each action of :data:`COPIES` where carry would bring a collection the
    action does not hold, each time it tries, as where another action
    changed what the dataset's rows need under it: carry refuses each time,
    the action tries :data:`TRIES` times, then says to try again, with 409
    where it answers, and the receiving store holds nothing of the
    collection or of the action's own copy."""
    from utk_curio.backend.app.datasets.install import carry

    case = COPIES[copy](people)
    # Main lacks it: the action holds its own folders alone.
    monkeypatch.setattr(carry, "to_hold", lambda *_args, **_kwargs: [], raising=False)
    refused = _refused(monkeypatch)

    status, said = case.act()

    assert (status, said.endswith(TRY_AGAIN), refused.count("NotHeld")) == (case.refused, True, TRIES), (
        status, said, refused,
    )
    assert ([_whole(_folder(case.user, dataset_id)) for dataset_id in [COLLECTION, *case.own]],
            _strays(case.user)) == ([False] * (1 + len(case.own)), [])


@pytest.mark.parametrize(
    "failure", ["refused-as-not-made-now", "the-sandbox-could-not-be-asked", "ended-without-a-result"],
)
def test_an_apply_whose_copy_cannot_be_made_now_answers_503_and_another_refusal_409(failure, people, monkeypatch):
    """alice's Apply of bob's table, whose rows name a file of his
    collection, where the copy's read of the media URLs those rows hold
    (``media.refs``) is refused as one that cannot be made now, or the
    sandbox cannot be asked for it, answers 503, as the Data Catalog's routes
    answer such a copy; where the read ends without a result, which trying
    again does not mend, it answers 409. Each says why in the copy's words,
    the request stays in her review, and her store holds nothing of the
    copy."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    unreachable = "Could not reach the sandbox on /read. Check that the sandbox process is running"
    raised, words, status = {
        "refused-as-not-made-now": (
            ReadRefused(503, "runner-unavailable", "No read slot is free now."), "No read slot is free now", 503,
        ),
        "the-sandbox-could-not-be-asked": (
            SandboxTransportError({"error": "sandbox_unreachable", "message": f"{unreachable}.", "path": "/read"}, 502),
            unreachable,
            503,
        ),
        "ended-without-a-result": (
            ReadFailed("This read ended without a result."), "This read ended without a result", 409,
        ),
    }[failure]
    case = _an_apply(people)
    read = reads.read

    def failing(kind, *args, **kwargs):
        if kind == "media.refs":
            raise raised
        return read(kind, *args, **kwargs)

    monkeypatch.setattr(reads, "read", failing)

    answered, said = case.act()

    listed = people.app.test_client().get(f"/api/dataflows/{case.flow}/datasets/requests",
                                          headers=auth_headers(SIGN_INS["alice"]))
    assert listed.status_code == 200, listed.get_data(as_text=True)
    pending = [asked["proposalId"] for asked in listed.get_json()["requests"]]
    copied = f" could not be added: The files of Street frames could not be copied: {words}."
    assert (answered, said.endswith(copied)) == (status, True), (answered, said)
    assert pending == [case.request["proposalId"]], pending
    assert ([_whole(_folder(case.user, dataset_id)) for dataset_id in [COLLECTION, *case.own]],
            _strays(case.user)) == ([False] * (1 + len(case.own)), [])


def test_an_add_of_a_layer_group_whose_second_layers_collection_changes_each_time_tries_each_time_from_the_start(
    people, monkeypatch,
):
    """alice adds to a dataflow of hers a group of two layers the shared
    catalog holds: the first, the newer, whose rows name no file, and the
    second, whose rows name a file of :data:`COLLECTION`, kept for it. carry
    would bring that collection, which the add does not hold, each time the
    add tries, as where another action changed what the second layer's rows
    need under it: each time the add copies the first layer, then carry
    refuses the second. The add tries :data:`TRIES` times, then says to try
    again, with 409; her store holds nothing of either layer or of the
    collection, and her dataflow lists nothing."""
    from utk_curio.backend.app.datasets.install import carry

    _layer(people.catalog / f"{LAYERS[0]}@1", LAYERS[0], newer=True)
    second = people.catalog / f"{LAYERS[1]}@1"
    _layer(second, LAYERS[1], newer=False, files=FILES[:1])
    _kept_for(second, FILES[:1])
    (flow,) = _dataflows(people, "Street layers")
    # Main lacks it: the add holds its own folders alone.
    monkeypatch.setattr(carry, "to_hold_from_catalog", lambda *_args, **_kwargs: [], raising=False)
    refused = _refused(monkeypatch)

    status, said = _add(people, flow, LAYER_GROUP)

    whole = [_whole(_folder(people.alice, dataset_id)) for dataset_id in [COLLECTION, *LAYERS]]
    listed = sorted(_listed(people.alice, flow))
    assert (status, said.endswith(TRY_AGAIN), refused.count("NotHeld"), whole, listed, _strays(people.alice)) == (
        409, True, TRIES, [False] * 3, [], [],
    ), (status, said, refused, whole, listed)


def test_carry_refuses_a_collection_whose_install_lock_its_caller_does_not_hold(people):
    """A copy into alice's store of bob's table, whose rows name a file of
    his collection, by a caller that holds the install lock of the table's
    folder alone: carry refuses before it puts anything, and her store holds
    nothing of the collection."""
    from utk_curio.backend.app.datasets.install import carry

    _bobs(people)
    hers = _folder(people.alice, TABLE)
    shutil.copytree(_folder(people.bob, TABLE), hers)
    try:
        carry.into_account(carry.Account(_key(people.bob)), _key(people.alice), [hers], held=frozenset({hers}))
        refused = None
    except Exception as error:
        refused = type(error).__name__

    assert (refused, os.path.lexists(_folder(people.alice, COLLECTION)), _strays(people.alice)) == (
        "NotHeld", False, [],
    )


# -- An add lists a folder only once it found it whole -------------------------------

def _her_add_looked_up_again(people) -> SimpleNamespace:
    """alice adds her own table, which her store holds whole, to a dataflow
    of hers, and the add's first look finds it gone: it looks the table up
    again."""
    _table(_folder(people.alice, PLAIN), PLAIN, "Street trees", publisher="alice")
    (flow,) = _dataflows(people, "Street trees")
    return SimpleNamespace(act=lambda: _add(people, flow, PLAIN), flow=flow, gone=PLAIN)


def _her_add_of_a_layer_group_looked_up_again(people) -> SimpleNamespace:
    """alice adds a group of two layers to a dataflow of hers: her store
    holds the first whole, which the add's first look finds gone, so it
    looks it up again, and the shared catalog holds the second, which the
    add copies."""
    _layer(_folder(people.alice, LAYERS[0]), LAYERS[0], newer=True)
    _layer(people.catalog / f"{LAYERS[1]}@1", LAYERS[1], newer=False)
    (flow,) = _dataflows(people, "Street layers")
    return SimpleNamespace(act=lambda: _add(people, flow, LAYER_GROUP), flow=flow, gone=LAYERS[0])


def _her_apply(people) -> SimpleNamespace:
    """alice's Apply of bob's request for his table, whose rows name a file
    of his collection: it lists both, and no first look finds one gone."""
    _bobs(people)
    (flow,) = _dataflows(people, "Street frames")
    request = _asked(people, flow, TABLE)
    return SimpleNamespace(act=lambda: _apply(people, flow, request), flow=flow, gone=None)


#: Each action that lists a folder of her store in her dataflow, by its id.
LISTINGS = {
    "add-looked-up-again": _her_add_looked_up_again,
    "add-layer-group-looked-up-again": _her_add_of_a_layer_group_looked_up_again,
    "apply": _her_apply,
}


@pytest.mark.parametrize("listing", list(LISTINGS))
def test_an_action_lists_each_folder_of_her_store_only_where_it_found_it_whole_under_its_lock(
    listing, people, monkeypatch,
):
    """Each action of :data:`LISTINGS` answers 200, and her dataflow lists
    only datasets ``CatalogMutations._found_whole`` answered True for:
    looked at whole under their install locks, or copied by the action
    itself under them; the first look of the dataset it names gone finds it
    gone."""
    from utk_curio.backend.app.datasets.application.mutations import CatalogMutations

    case = LISTINGS[listing](people)
    found: set = set()
    forced: list = []
    real = CatalogMutations._found_whole

    def looked(self, item, *args, **kwargs):
        if item.get("id") == case.gone and not forced:
            forced.append(item.get("id"))
            return False
        whole = real(self, item, *args, **kwargs)
        if whole:
            found.add(item.get("id"))
        return whole

    monkeypatch.setattr(CatalogMutations, "_found_whole", looked)

    answer = case.act()

    listed = _listed(people.alice, case.flow)
    assert (answer, forced, bool(listed), sorted(listed - found)) == (
        (200, ""), [case.gone] if case.gone else [], True, [],
    ), (answer, listed, found)


# -- An add of what her store no longer holds whole ----------------------------------

def _her_shared_dataset(people) -> SimpleNamespace:
    """alice's dataflow lists :data:`SHARED`, which the shared catalog holds
    and her add copied into her store; her copy is then removed. She adds it
    again, given the item the Data Catalog lists for that dataflow."""
    _table(people.catalog / f"{SHARED}@1", SHARED, "Street benches")
    (flow,) = _dataflows(people, "Street benches")
    assert _add(people, flow, SHARED) == (200, "")
    shutil.rmtree(_folder(people.alice, SHARED))
    given = _listed_item(people, flow, SHARED)
    return SimpleNamespace(act=lambda: _add(people, flow, SHARED, given), flow=flow, own=[SHARED])


def _her_shared_layers(people) -> SimpleNamespace:
    """alice's dataflow lists both layers of :data:`LAYER_GROUP`, which the
    shared catalog holds and her add of the group copied into her store; her
    copy of the first is then removed. She adds the group again."""
    for at, layer in enumerate(LAYERS):
        _layer(people.catalog / f"{layer}@1", layer, newer=at == 0)
    (flow,) = _dataflows(people, "Street layers")
    assert _add(people, flow, LAYER_GROUP) == (200, "")
    shutil.rmtree(_folder(people.alice, LAYERS[0]))
    return SimpleNamespace(act=lambda: _add(people, flow, LAYER_GROUP), flow=flow, own=list(LAYERS))


def _her_shared_dataset_in_all_projects(people) -> SimpleNamespace:
    """alice's one dataflow lists :data:`SHARED`, which the shared catalog
    holds and her add copied into her store; her copy is then removed. She
    adds it to all her projects."""
    _table(people.catalog / f"{SHARED}@1", SHARED, "Street benches")
    (flow,) = _dataflows(people, "Street benches")
    assert _add(people, flow, SHARED) == (200, "")
    shutil.rmtree(_folder(people.alice, SHARED))
    return SimpleNamespace(act=lambda: _in_all_projects(people, SHARED), flow=flow, own=[SHARED])


#: Each add of a dataset the shared catalog holds that her dataflow lists
#: and her store no longer holds, by its id.
SHARED_GONE = {
    "add": _her_shared_dataset,
    "add-layer-group": _her_shared_layers,
    "add-to-all-projects": _her_shared_dataset_in_all_projects,
}


@pytest.mark.parametrize("add", list(SHARED_GONE))
def test_an_add_of_a_shared_dataset_her_store_no_longer_holds_copies_it_again_and_lists_it(add, people):
    """Each add of :data:`SHARED_GONE` answers 200, her store holds each
    dataset it adds whole, and her dataflow lists each."""
    case = SHARED_GONE[add](people)

    answer = case.act()

    whole = [_whole(_folder(people.alice, dataset_id)) for dataset_id in case.own]
    unlisted = sorted(set(case.own) - _listed(people.alice, case.flow))
    assert (answer, whole, unlisted) == ((200, ""), [True] * len(case.own), []), (answer, whole, unlisted)


def _removed_as_asked(monkeypatch, folder: Path) -> None:
    """Remove the store folder *folder* as an action first asks for its
    install lock, as another action could between that action's look-up of
    the dataset and its look at the folder."""
    from utk_curio.backend.app.datasets.install import installer

    target = folder.resolve()
    real = installer.output_install_lock
    removed: list = []

    @contextlib.contextmanager
    def removing(dest):
        if not removed and Path(dest).resolve() == target:
            removed.append(target.name)
            shutil.rmtree(target)
        with real(dest):
            yield

    monkeypatch.setattr(installer, "output_install_lock", removing)


def _her_upload(people, _monkeypatch) -> SimpleNamespace:
    """alice's dataflow lists her own table :data:`PLAIN`, and her store's
    folder of it is then removed. She adds it again, given the item the Data
    Catalog lists for that dataflow."""
    _table(_folder(people.alice, PLAIN), PLAIN, "Street trees", publisher="alice")
    (flow,) = _dataflows(people, "Street trees")
    assert _add(people, flow, PLAIN) == (200, "")
    shutil.rmtree(_folder(people.alice, PLAIN))
    given = _listed_item(people, flow, PLAIN)
    return SimpleNamespace(act=lambda: _add(people, flow, PLAIN, given), gone=PLAIN)


def _her_upload_layer(people, monkeypatch) -> SimpleNamespace:
    """alice's dataflow lists both layers of :data:`LAYER_GROUP`: her own
    first, which her store holds, and the shared catalog's second, which her
    add of the group copied. She adds the group again, and her store's
    folder of the first is removed as the add first asks for its install
    lock, once it looked the layer up."""
    _layer(_folder(people.alice, LAYERS[0]), LAYERS[0], newer=True)
    _layer(people.catalog / f"{LAYERS[1]}@1", LAYERS[1], newer=False)
    (flow,) = _dataflows(people, "Street layers")
    assert _add(people, flow, LAYER_GROUP) == (200, "")
    _removed_as_asked(monkeypatch, _folder(people.alice, LAYERS[0]))
    return SimpleNamespace(act=lambda: _add(people, flow, LAYER_GROUP), gone=LAYERS[0])


#: Each add of her own dataset, which her dataflow lists and her store no
#: longer holds, by its id.
UPLOAD_GONE = {
    "add": _her_upload,
    "add-layer-group": _her_upload_layer,
}


@pytest.mark.parametrize("add", list(UPLOAD_GONE))
def test_an_add_of_her_own_dataset_her_store_no_longer_holds_answers_404_in_words_that_say_so(
    add, people, monkeypatch,
):
    """Each add of :data:`UPLOAD_GONE` answers 404, in words that say the
    dataset is not in her store, and her store holds no folder of it."""
    case = UPLOAD_GONE[add](people, monkeypatch)

    status, said = case.act()

    held = os.path.lexists(_folder(people.alice, case.gone))
    assert (status, said.endswith(NOT_IN_HER_STORE), held) == (404, True, False), (status, said, held)


def _her_upload_cut_short(people) -> SimpleNamespace:
    """alice's own table :data:`PLAIN`, whose folder in her store no longer
    holds its data file. She adds it to a dataflow of hers, given the item
    the Data Catalog lists for it."""
    _table(_folder(people.alice, PLAIN), PLAIN, "Street trees", publisher="alice")
    (_folder(people.alice, PLAIN) / "data" / "rows.json").unlink()
    (flow,) = _dataflows(people, "Street trees")
    given = _listed_item(people, flow, PLAIN)
    return SimpleNamespace(act=lambda: _add(people, flow, PLAIN, given), flow=flow, own=[PLAIN])


def _her_upload_layer_cut_short(people) -> SimpleNamespace:
    """The first layer of :data:`LAYER_GROUP` alice's own, whose folder in
    her store no longer holds its data file, and its second the shared
    catalog's. She adds the group to a dataflow of hers."""
    _layer(_folder(people.alice, LAYERS[0]), LAYERS[0], newer=True)
    (_folder(people.alice, LAYERS[0]) / "data" / "rows.json").unlink()
    _layer(people.catalog / f"{LAYERS[1]}@1", LAYERS[1], newer=False)
    (flow,) = _dataflows(people, "Street layers")
    return SimpleNamespace(act=lambda: _add(people, flow, LAYER_GROUP), flow=flow, own=list(LAYERS))


#: Each add of a dataset whose folder in her store is not whole, by its id.
CUT_SHORT = {
    "add": _her_upload_cut_short,
    "add-layer-group": _her_upload_layer_cut_short,
}


@pytest.mark.parametrize("add", list(CUT_SHORT))
def test_an_add_whose_folder_in_her_store_is_not_whole_refuses_in_words_that_say_so_and_lists_nothing(add, people):
    """Each add of :data:`CUT_SHORT` answers 409, in words that say her
    store's copy of the dataset is not whole; her dataflow lists nothing,
    and her store holds none of the datasets whole: the add copied
    nothing."""
    case = CUT_SHORT[add](people)

    status, said = case.act()

    listed = sorted(_listed(people.alice, case.flow))
    whole = [_whole(_folder(people.alice, dataset_id)) for dataset_id in case.own]
    assert (status, said.endswith(NOT_WHOLE), listed, whole) == (409, True, [], [False] * len(case.own)), (
        status, said, listed, whole,
    )


def _gone_at_each_look(monkeypatch, folder: Path, dataset_id: str) -> list:
    """Move the store folder *folder* aside as an action asks for its install
    lock, and back as the action looks *dataset_id* up again, as another
    action could each time: each look at the folder finds it gone, after a
    look-up found it. Returns the looks, each recorded as it comes."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.datasets.install import installer

    target = folder.resolve()
    moved = target.with_name(f"{target.name}.moved")
    looks: list = []
    real_lock = installer.output_install_lock
    real_get = DatasetCatalogService.get_dataset

    @contextlib.contextmanager
    def moving_aside(dest):
        if Path(dest).resolve() == target and target.exists():
            looks.append(target.name)
            os.rename(target, moved)
        with real_lock(dest):
            yield

    def moving_back(self, wanted, *args, **kwargs):
        if wanted == dataset_id and moved.exists():
            os.rename(moved, target)
        return real_get(self, wanted, *args, **kwargs)

    monkeypatch.setattr(installer, "output_install_lock", moving_aside)
    monkeypatch.setattr(DatasetCatalogService, "get_dataset", moving_back)
    return looks


def _her_upload_moved(people, monkeypatch) -> SimpleNamespace:
    """alice's own table :data:`PLAIN`, which her store holds whole and
    another action moves aside each time her add of it looks at its folder,
    and back each time the add looks it up again. She adds it to a dataflow
    of hers."""
    _table(_folder(people.alice, PLAIN), PLAIN, "Street trees", publisher="alice")
    (flow,) = _dataflows(people, "Street trees")
    looks = _gone_at_each_look(monkeypatch, _folder(people.alice, PLAIN), PLAIN)
    return SimpleNamespace(act=lambda: _add(people, flow, PLAIN), flow=flow, looks=looks, copies=[])


def _her_upload_layer_moved(people, monkeypatch) -> SimpleNamespace:
    """The first layer of :data:`LAYER_GROUP` alice's own, which her store
    holds whole and another action moves aside each time her add of the
    group looks at its folder, and back each time the add looks it up again,
    and its second the shared catalog's. She adds the group to a dataflow of
    hers."""
    _layer(_folder(people.alice, LAYERS[0]), LAYERS[0], newer=True)
    _layer(people.catalog / f"{LAYERS[1]}@1", LAYERS[1], newer=False)
    (flow,) = _dataflows(people, "Street layers")
    looks = _gone_at_each_look(monkeypatch, _folder(people.alice, LAYERS[0]), LAYERS[0])
    return SimpleNamespace(act=lambda: _add(people, flow, LAYER_GROUP), flow=flow, looks=looks, copies=[LAYERS[1]])


#: Each add whose folder in her store another action moves aside at each
#: look, by its id.
GONE_AT_EACH_LOOK = {
    "add": _her_upload_moved,
    "add-layer-group": _her_upload_layer_moved,
}


@pytest.mark.parametrize("add", list(GONE_AT_EACH_LOOK))
def test_an_add_whose_folder_is_gone_at_each_look_answers_409_and_lists_nothing(add, people, monkeypatch):
    """Each add of :data:`GONE_AT_EACH_LOOK` looks at the folder
    :data:`TRIES` times, each look finding it gone after a look-up found it
    in her store, then answers 409 in words that say to try again; her
    dataflow lists nothing, and, for the group, her store holds no copy of
    the shared catalog's layer: the add copied nothing."""
    case = GONE_AT_EACH_LOOK[add](people, monkeypatch)

    status, said = case.act()

    listed = sorted(_listed(people.alice, case.flow))
    copied = [os.path.lexists(_folder(people.alice, dataset_id)) for dataset_id in case.copies]
    assert (status, said.endswith(CHANGING), len(case.looks), listed, copied) == (
        409, True, TRIES, [], [False] * len(case.copies),
    ), (status, said, case.looks, listed, copied)
