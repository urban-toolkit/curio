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
holds the collection's too, taken with its own.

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
  whose layer an Apply puts in her store and takes back, twice.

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
#: How the words of an Apply that finds no room end.
NO_ROOM = f" could not be copied: {os.strerror(errno.ENOSPC)}."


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


def _delete(people, dataset_id: str) -> tuple:
    """alice's delete of her dataset *dataset_id*: its answer."""
    return _answer(people.app.test_client().delete(f"/api/datasets/{dataset_id}",
                                                   headers=auth_headers(SIGN_INS["alice"])))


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
    as it ends; ``seen`` holds, for each, what it was and, for each of
    *releases*, whether it was not set yet."""

    def __init__(self, monkeypatch, name: str, folder: Path, *releases: threading.Event, steps: int = 1):
        from utk_curio.backend.app.datasets.install import installer

        self.folder = folder.resolve()
        self.releases = releases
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
        self.seen.append((what, tuple(not release.is_set() for release in self.releases)))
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
        """For each of the first *steps* it came to, whether each release
        was not set yet."""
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
    table = _Watched(monkeypatch, "table", _folder(people.alice, COLLECTION), release)
    threads: list = []
    try:
        first = _start(threads, "collection", lambda: _apply(people, flows[0], requests[0]))
        reached.wait(STEP_SECONDS)
        second = _start(threads, "table", table.run(lambda: _apply(people, flows[1], requests[1])))
        table.came[0].wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    status, said = first.get("value") or (None, "")
    assert (reached.is_set(), table.early(), status, said.endswith(NO_ROOM), second.get("value")) == (
        True, [(True,)], 409, True, (200, ""),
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
    collection = _Watched(monkeypatch, "collection", _folder(people.alice, COLLECTION), release)
    threads: list = []
    try:
        first = _start(threads, "table", lambda: _apply(people, flows[0], requests[0]))
        reached.wait(STEP_SECONDS)
        second = _start(threads, "collection", collection.run(lambda: _apply(people, flows[1], requests[1])))
        collection.came[0].wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (reached.is_set(), collection.early(), first.get("value"), second.get("value")) == (
        True, [(True,)], (200, ""), (200, ""),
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
    delete = _Watched(monkeypatch, "delete", hers, release)
    threads: list = []
    try:
        added = _start(threads, "add", lambda: _add(people, flows[0], PUBLISHED))
        reached.wait(STEP_SECONDS)
        deleted = _start(threads, "delete", delete.run(lambda: _delete(people, COLLECTION)))
        delete.came[0].wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (reached.is_set(), delete.early(), added.get("value"), _status(deleted)) == (
        True, [(True,)], (200, ""), 200,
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
    add = _Watched(monkeypatch, "add", hers, release)
    gone = {"id": PLAIN, "title": "Street trees", "origin": "imported", "format": "json", "dirName": f"{PLAIN}@1"}
    try:
        added = _start(threads, "add", add.run(lambda: _add(people, flows[0], PLAIN, gone)))
        add.came[0].wait(STEP_SECONDS)
    finally:
        _release_and_join(threads, release)

    assert (reached.is_set(), add.early(), _status(applied.get("outcome") or {})) == (True, [(True,)], 409), (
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
    group = _Watched(monkeypatch, "group", _folder(people.alice, LAYERS[0]), held["first"][1], held["second"][1],
                     steps=2)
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

    assert ([reached.is_set() for reached, _release in held.values()], group.early(2),
            [_status(applied.get(name) or {}) for name in held]) == (
        [True, True], [(True, True), (False, True)], [409, 409],
    ), (added, applied, group.seen)
    listed = _listed(people.alice, flows[0]) & set(LAYERS)
    whole = {layer for layer in LAYERS if _whole(_folder(people.alice, layer))}
    assert (_status(added), tuple(sorted(listed - whole))) in {(200, ()), (404, ())}, (
        "her dataflow lists a layer her store does not hold whole", added, listed, whole,
    )
