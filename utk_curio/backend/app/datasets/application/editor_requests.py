"""An invited editor's own dataset, asked of the dataflow's owner: the ``datasets`` kind of request.

The requests and their review are ``projects/editor_requests.py``'s; this
module says what a request for a dataset asks and what the owner's Apply of
it does. An editor's drop of a file, his Add to project and his drag of a card
of his Data Catalog onto her dataflow each ask her (:func:`asked`), as a
``dataset.install`` of ``src/contracts/agentInstalls.json``:

* a dataset or a layer group of his Data Catalog: her Apply (:func:`apply`)
  copies its folders from his store into hers, unless hers holds them already,
  and adds it to the dataflow as her Add to project does: her own change, so
  her editors' runs then read it from her store;
* a collection of his Data Catalog: the same, its files coming with its index.
  A collection of a folder on this machine is read where the folder is, and
  one of a bucket or a service reads the copies of its files his media cache
  holds (``discovery/application/cache_collection.py``), which her Apply copies
  into hers, within her cache's bound;
* a dataset of the shared Data Catalog needs no copy: his Add to project of one
  asks her to add it, and his drop of one asks nothing, since every account's
  runs read the shared catalog;
* a dataset of her own Data Catalog needs no copy either: his pick of one on a
  Dataset Finder's card, which a run of hers offered, asks her to add it
  (``ownersOwn``), and her Apply adds it as her Add to project does. Only
  that pick asks for one (``owners_own``): no route does, and no build of
  his, so no ask he makes by an id names what her store holds;
* a dataset of her own a build of hers reads while the dataflow has editors
  asks her too (``herBuild``, ``agents/application/loader_datasets.py``), so
  nothing of hers joins the dataflow without her Apply.

A copy of a dataflow another account made brings the datasets it lists as an
Apply copies one (:func:`copy_for_a_copy`).
"""

from __future__ import annotations

import dataclasses
import filecmp
import functools
import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from utk_curio.backend.app.datasets.domain.constants import is_layer_group_id
from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError, ListedNotDated
from utk_curio.backend.app.datasets.domain.manifest import shown_format
from utk_curio.backend.app.projects.editor_requests import Asked

logger = logging.getLogger(__name__)

#: The install tool of the review a request is (``agentInstalls.json``).
TOOL = "dataset.install"
#: The request's field naming the dataset, and its name.
ITEM = "datasetId"
NAME = "datasetName"
#: What a refusal calls the items of this kind.
ITEMS = "datasets"
#: What the owner is told who asks herself.
OWNERS_OWN = "You own this dataflow: add the dataset to it with Add to project."
NOT_FOUND = "Dataset not found"
#: What a copy of a dataflow says of a dataset it lists that the account holds
#: already, with other rows (:func:`copy_for_a_copy`).
OTHER_VERSION = "Your account already has another version of {name}, and the copy loads that one."
#: An editor's pick on a Dataset Finder's card may ask her for a dataset of
#: her own (``projects/editor_requests.ask``'s ``owners_own``).
ASKS_FOR_THE_OWNERS_OWN = True


# ---------------------------------------------------------------------------
# What a request asks for
# ---------------------------------------------------------------------------

def _own_folders(user_key: str, dataset_id: str) -> tuple[list[Any], bool]:
    """The rows of the dataset index of the store *user_key* that hold
    *dataset_id*: its folder, or for a layer group each layer's; and whether
    one of them is a collection. Read from the store's manifests when the
    index does not read (``index.rows_or_manifests``)."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    rows = list((index_repo.rows_or_manifests(user_key) or {}).values())
    if is_layer_group_id(dataset_id):
        held = [row for row in rows if row.group_id == dataset_id]
    else:
        held = [row for row in rows if row.dataset_id == dataset_id]
    collection = any(row.collection_json or row.format == "collection" for row in held)
    return held, collection


def shared_item(dataset_id: str) -> dict[str, Any] | None:
    """The shared catalog's dataset *dataset_id*, which every account reads,
    or None: a dataset Curio ships. The agents ask it too, of what a loader
    they build reads (``agents/application/loader_datasets.py``)."""
    from utk_curio.backend.app.datasets.repositories.local import LocalDatasetRepository
    from utk_curio.backend.app.datasets.repositories.registry import DatasetRegistryRepository

    for repository in (DatasetRegistryRepository(), LocalDatasetRepository()):
        try:
            item = next((i for i in repository.list_items() if i.get("id") == dataset_id), None)
        except Exception:  # noqa: BLE001 - an unreadable catalog holds nothing to ask for
            logger.warning("the shared catalog could not be read for %s", dataset_id, exc_info=True)
            item = None
        if item is not None:
            return item
    return None


def _shared_items() -> list[dict[str, Any]]:
    """Every dataset the shared catalog holds, read in one pass: the datasets
    Curio ships."""
    from utk_curio.backend.app.datasets.repositories.local import LocalDatasetRepository
    from utk_curio.backend.app.datasets.repositories.registry import DatasetRegistryRepository

    items: list[dict[str, Any]] = []
    for repository in (DatasetRegistryRepository(), LocalDatasetRepository()):
        try:
            items.extend(item for item in repository.list_items() if item.get("id"))
        except Exception:  # noqa: BLE001 - an unreadable catalog holds nothing Curio ships
            logger.warning("the shared catalog could not be read", exc_info=True)
    return items


def shared_index() -> tuple[set[str], dict[str, set[str]]]:
    """The ids of every dataset the shared catalog holds (:func:`shared_item`
    reads one), and the ids of the layers of each layer group among them, by
    the group's id (``groupId``), read in one pass: what Curio ships. A
    layer published from an account's store keeps its group's id, so a
    group is no dataset Curio ships of itself: its layers are."""
    ids: set[str] = set()
    groups: dict[str, set[str]] = {}
    for item in _shared_items():
        ids.add(str(item["id"]))
        if item.get("groupId"):
            groups.setdefault(str(item["groupId"]), set()).add(str(item["id"]))
    return ids, groups


def shared_ids() -> set[str]:
    """The ids of every dataset the shared catalog holds, read in one pass:
    the datasets Curio ships (:func:`shared_index`)."""
    return shared_index()[0]


def _listed(flow, dataset_ids: list[str]) -> bool:
    """Whether the dataflow lists each of *dataset_ids* already, by its
    owner's own record (``installed.listed_by_the_owner``), for her ask and
    an editor's alike: a ref an editor's tab wrote lists nothing."""
    from utk_curio.backend.app.datasets.repositories.installed import listed_by_the_owner

    listed = listed_by_the_owner(flow.owner_key, flow.project_id)
    return bool(dataset_ids) and all(dataset_id in listed for dataset_id in dataset_ids)


def asked(flow, dataset_id: str, *, add: bool, owners_own: bool = False) -> Asked:
    """What an editor's ask for *dataset_id* is for: one of his own Data
    Catalog, which he dropped as a file, dragged as a card or added with Add to
    project (*add*), a collection among them; or one of the shared catalog,
    asked for only by Add to project, since every account's runs read it; or,
    with *owners_own*, one of the owner's own Data Catalog, which his pick on
    a Dataset Finder's card asks her to add (:func:`_owners_own`); and the
    owner's own ask, a build of hers (``her_build``), for one of her store,
    the same request. The answer says why nothing needs asking: the dataflow
    lists it already, or a drop of a shared one."""
    from utk_curio.backend.app.projects.services import _history_person

    if flow.owner:
        # A build of hers asks for a dataset of her own store, which her
        # Apply adds with no copy, as an editor's ask for one of hers.
        owned, _collection = _own_folders(flow.owner_key, dataset_id)
        if owned and _listed(flow, [row.dataset_id for row in owned]):
            return Asked(reason="listed")
        return _owners_own(flow, dataset_id)
    folders, collection = _own_folders(flow.asker_key, dataset_id)
    if _listed(flow, [row.dataset_id for row in folders] if folders else [dataset_id]):
        return Asked(reason="listed")
    if folders:
        first = folders[0]
        title = (first.title or dataset_id) if not is_layer_group_id(dataset_id) else _group_title(folders, dataset_id)
        fmt = _shown_format(folders)
        store: str | None = flow.asker_key
        where = f"from {_history_person(flow.user)['name']}'s Data Catalog"
    else:
        shared = shared_item(dataset_id)
        if shared is None:
            if owners_own:
                return _owners_own(flow, dataset_id)
            raise DatasetCatalogError(NOT_FOUND, 404)
        if not add:
            # Every account's runs read the shared catalog: nothing to ask.
            return Asked(reason="shared")
        title = str(shared.get("title") or dataset_id)
        fmt = shown_format(str(shared.get("format") or ""), shared.get("collection"))
        store = None
        where = "from the shared Data Catalog"
    return Asked(item=dataset_id, fields={
        **_said(title, fmt, collection, where),
        "shared": store is None,
        "store": store,
        "dirNames": [row.dir_name for row in folders],
    })


def _owners_own(flow, dataset_id: str) -> Asked:
    """An editor's ask for *dataset_id*, a dataset of the owner's own Data
    Catalog the dataflow does not list: her Apply copies nothing, since her
    store holds it, and adds it to the dataflow as her Add to project does.
    Not found when her store does not hold it."""
    folders, collection = _own_folders(flow.owner_key, dataset_id)
    if not folders:
        raise DatasetCatalogError(NOT_FOUND, 404)
    first = folders[0]
    title = (first.title or dataset_id) if not is_layer_group_id(dataset_id) else _group_title(folders, dataset_id)
    return Asked(item=dataset_id, fields={
        **_said(title, _shown_format(folders), collection, f"from {flow.owner_name}'s Data Catalog"),
        "shared": False,
        "ownersOwn": True,
        "store": None,
        "dirNames": [],
    })


def _shown_format(folders: list[Any]) -> str:
    """The format of the dataset whose index rows are *folders* as people read
    it (``manifest.shown_format``), ``layers`` for a layer group's."""
    from utk_curio.backend.app.datasets.repositories.index import manifest_from_row

    if len(folders) > 1:
        return "layers"
    manifest = manifest_from_row(folders[0])
    return shown_format(manifest.format, manifest.collection) or ""


def _said(title: str, shown: str, collection: bool, where: str) -> dict[str, Any]:
    """What a request says of the dataset *title*, a *collection* or not,
    whose format reads *shown* and which comes from *where*. Its ``format`` is
    the dataset's own, ``collection`` for a photo of map tiles, and
    ``shownFormat`` is what its card names."""
    endpoint = shown == "endpoint"
    fmt = "collection" if collection or endpoint else shown
    return {
        "summary": f"Add {'endpoint' if endpoint else 'collection' if collection else 'dataset'} · {title}",
        "preview": " · ".join(part for part in (title, shown.upper(), where) if part),
        "datasetName": title,
        "format": fmt,
        "shownFormat": shown if endpoint else fmt,
    }


def _group_title(folders: list[Any], group_id: str) -> str:
    """A layer group's name: its layers' title before the layer, else its id."""
    titles = sorted({str(row.title or "") for row in folders if row.title})
    if not titles:
        return group_id
    first = titles[0]
    layer = next((row.layer_name for row in folders if row.title == first and row.layer_name), None)
    if layer and first.endswith(f" ({layer})"):
        return first[: -len(f" ({layer})")]
    return first


# ---------------------------------------------------------------------------
# The owner's Apply
# ---------------------------------------------------------------------------

def apply(flow, request: dict[str, Any]) -> dict[str, Any]:
    """The owner's Apply of a request for a dataset, in two parts.

    First it copies the dataset from the asker's store into hers
    (:func:`_copy_dataset`). Then, the locks let go, the dataset is added to
    the dataflow as her Add to project adds it, as her change. Where it
    cannot be added, what this Apply copied stays in her store, whole and
    unlisted: once the locks are let go, another action may have found it
    there. Where the dataflow lists it and only its updated date could not be
    written now, the add's error says so, and the dataset is added
    (:func:`added_anyway`)."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService

    dataset_id = str(request["datasetId"])
    store = str(request.get("store") or "")
    if store:
        _copy_dataset(
            store, flow.owner_key, dataset_id, [str(dir_name) for dir_name in request.get("dirNames") or []],
            name=str(request.get(NAME) or dataset_id), collection=request.get("format") == "collection",
        )
    item = DatasetCatalogService(flow.user).install_dataset(flow.project_id, dataset_id)
    return {"installedDataset": {"id": item.get("id") or dataset_id,
                                 "name": request.get("datasetName") or item.get("title")}}


def copy_for_a_copy(from_key: str, to_key: str, dataset_id: str) -> str | None:
    """Copy the dataset *dataset_id*, which a dataflow of the account
    *from_key* lists, into the store of *to_key*, whose copy of that dataflow
    lists it too (``projects/services._bring_what_it_lists``), as an Apply
    copies one (:func:`_copy_dataset`). One the shared catalog holds is every
    account's, and its cached files come. One the account holds already stays
    as it is, since its other dataflows load it: returns the words that say so
    where the two are not the same. One of the hosted guests' account that is
    another guest's own is not copied (``visitor_copies.lists_for``): a guest's
    page may name any. Raises ``carry.FilesNotCopied``, whose
    words name the dataset and say why, where it cannot copy it."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.repositories.user_store import UserDatasetRepository

    folders, collection = _own_folders(from_key, dataset_id)
    listing = UserDatasetRepository(None)
    if not all(listing.lists_row(from_key, row) for row in folders):
        return None
    name = (folders[0].title if folders else None) or dataset_id
    dir_names = [row.dir_name for row in folders]
    try:
        other = not collection and any(_holds_another(from_key, to_key, dir_name) for dir_name in dir_names)
        _copy_dataset(from_key, to_key, dataset_id, dir_names, name=name, collection=collection)
    except carry.FilesNotCopied:
        raise
    except Exception as error:
        raise carry.FilesNotCopied(name, error) from error
    return OTHER_VERSION.format(name=name) if other else None


def _holds_another(from_key: str, to_key: str, dir_name: str) -> bool:
    """Whether the store *to_key* holds the dataset folder *dir_name* with
    other files than the store *from_key* does, by when each was last written
    and, where that differs, by what the files hold."""
    from utk_curio.backend.app.datasets.domain.manifest import load_dataset_manifest
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    theirs, own = dataset_dir(from_key, dir_name), dataset_dir(to_key, dir_name)
    if not (own / "manifest.json").is_file():
        return False
    if load_dataset_manifest(own).updated_at == load_dataset_manifest(theirs).updated_at:
        return False
    files = [str(path.relative_to(theirs)) for path in (theirs / "data").rglob("*") if path.is_file()]
    return bool(sum(filecmp.cmpfiles(theirs, own, files, shallow=False)[1:], []))


def _copy_dataset(
    from_key: str, to_key: str, dataset_id: str, dir_names: list[str], *, name: str, collection: bool,
) -> None:
    """Copy the dataset *dataset_id*, the folders *dir_names* of the store
    *from_key*, into the store *to_key*, unless that one holds them already,
    with what its rows need (:func:`_copy`). Of a *collection* a store that
    holds a part alone gets the rows it lacks (``carry.into_account``'s
    *whole*), and the files the media cache of *from_key* holds come too, as
    they do of one with no folder, the shared catalog's.

    It holds the install lock of each folder it copies and of each collection
    their rows name that the copies bring (``carry.to_hold``), all of them
    taken in their order by path before the first copy
    (``installer.install_locks``). A copy that cannot finish takes back what
    this one copied, which no other action could use while the locks were
    held, then lets go. Where those collections changed before the locks were
    taken (``carry.NotHeld``), it takes back what it copied, lets go and tries
    again, ``installer.TRIES`` times in all, then refuses in words that say to
    try again (``carry.TryAgain``)."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.install.installer import TRIES, install_locks

    own = dict.fromkeys((dataset_dir(to_key, dir_name) for dir_name in dir_names), name)
    for _attempt in range(TRIES):
        brought = carry.to_hold(
            carry.Account(from_key), to_key, [dataset_dir(from_key, dir_name) for dir_name in dir_names],
        )
        with install_locks({**dict.fromkeys(brought, name), **own}) as held:
            copied: list[Path] = []
            try:
                for dir_name in dir_names:
                    target = _copy(from_key, to_key, dir_name, held=held)
                    if target is not None:
                        copied.append(target)
                if collection and not copied:
                    carry.into_account(carry.Account(from_key), to_key, [], held=held, name=name, whole=[dataset_id])
                if collection or not dir_names:
                    # The last step: a copy of cached files that stops partway
                    # takes back what it copied itself.
                    _copy_cached_files(from_key, to_key, dataset_id, name)
            except Exception as error:
                for target in copied:
                    _forget_copy(to_key, target)
                if isinstance(error, carry.NotHeld):
                    # Its collections changed before the locks were taken:
                    # they are read again, and it tries again.
                    continue
                raise
            break
    else:
        raise carry.TryAgain(name)


def refusal(exc: Exception) -> str | None:
    """Why an Apply that raised *exc* refused, in the words the owner is told;
    None for a fault that is no refusal. An ``OSError`` is told by its reason
    alone, so the words name no path of the server, and an account's folder
    that is not its own yet by words that say an account's files are not
    ready yet (``media_dirs.HANDING_OVER``)."""
    from utk_curio.backend.app.discovery.domain.errors import DiscoveryError
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders

    if isinstance(exc, DatasetCatalogError):
        return str(exc.args[0]) if exc.args else "the dataset could not be added"
    if isinstance(exc, exec_folders.NotHandedOver):
        return f"{media_dirs.HANDING_OVER}."
    if isinstance(exc, OSError):
        number = exc.errno
        return os.strerror(number) if isinstance(number, int) and number > 0 else "its files could not be copied"
    if isinstance(exc, (DiscoveryError, ValueError)):
        return str(exc)
    return None


def added_anyway(exc: Exception) -> bool:
    """Whether an Apply that raised *exc* added its dataset all the same:
    the dataflow lists it, and only the dataflow's updated date could not be
    written now (``ListedNotDated``), in words that say so."""
    return isinstance(exc, ListedNotDated)


def _copy(from_key: str, to_key: str, dir_name: str, *, held: frozenset[Path]) -> Path | None:
    """Copy the dataset folder *dir_name* from the store *from_key* into the
    store *to_key*, whole or not at all, and index it there, with the files
    its rows need (``carry.into_account``), the collections among them under
    the install locks its caller holds, *held* their folders; None when that
    store holds it already. The copy's record leaves out the id of the dataflow
    that saved it, the other account's, which the listing would take for one of
    this account's, deleted (``CatalogListing._name_their_dataflows``). The
    dataflow's name stays, for the details' Lineage tab. Raises when the first
    store no longer holds it, and, having taken the copy back, when its folder
    or the files its rows need cannot be copied, in words that say so and name
    no path (``carry.files_not_copied``), or where the collections changed
    before its caller took the locks (``carry.NotHeld``)."""
    from utk_curio.backend.app.datasets.domain.manifest import ManifestError, load_dataset_manifest
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    if not from_key:
        raise DatasetCatalogError(NOT_FOUND, 404)
    source = dataset_dir(from_key, dir_name)
    try:
        manifest = load_dataset_manifest(source)
    except (ManifestError, OSError, ValueError) as exc:
        raise DatasetCatalogError("the dataset is no longer in the Data Catalog it was asked from", 409) from exc
    target = dataset_dir(to_key, dir_name)
    if (target / "manifest.json").is_file():
        return None
    name = manifest.name or dir_name
    record = {}
    if manifest.producer_dataflow_id:
        record = {
            "ignore": lambda folder, _names: ["manifest.json"] if Path(folder) == source else [],
            "manifest": dataclasses.replace(manifest, producer_dataflow_id=None),
        }
    staging = target.with_name(f".{dir_name}.{uuid.uuid4().hex[:8]}.copy")
    try:
        user_datasets_dir(to_key).mkdir(parents=True, exist_ok=True)
        carry.copy_folder(source, staging, name, **record)
        os.replace(staging, target)
    except OSError as error:
        raise carry.FilesNotCopied(name, error) from error
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    index_repo.safe_upsert_from_dir(to_key, target)
    # What its rows need beyond the table: the files his nodes derived and the
    # collections they came from (``datasets/install/carry.py``), which says
    # why where they cannot be copied.
    try:
        carry.into_account(carry.Account(from_key), to_key, [target], name=name, held=held)
    except Exception:
        _forget_copy(to_key, target)
        raise
    return target


def _copy_cached_files(from_key: str, to_key: str, dataset_id: str, dataset_name: str | None = None) -> list[Path]:
    """Copy the files of the collection *dataset_id* that the media cache of
    the store *from_key* holds, a bucket's or a service's, into the cache of the
    store *to_key*, each one it does not hold yet, within that cache's bound
    (``cache_collection.check_room``), each handed to the node that reads it.
    A collection of a folder holds none: its files are read where they are.
    Returns the files copied. A file that cannot be copied stops it, in words
    that say why, naming the collection *dataset_name*, by default its id
    (``carry.copy_open_file``).

    Both folders are reached by descriptor, following no link
    (``media_dirs.media_folder``), and only a regular file is copied, from
    the file that was opened: a link among the files is left out. Where
    either account's folder is not its own yet, the server's start not
    having handed it over (``exec_folders.NotHandedOver``), nothing is
    copied and it refuses in words that say so (``carry.FilesNotCopied``),
    before any other check, such as the room of the cache it copies into:
    neither account's cached files are ever read as none.

    The copy is the one writer of the collection's files in that cache
    (``cache_collection.writing``), and holds their room until each lands: a
    cache of it waits for the copy, and no cache or add started meanwhile, in
    any backend process, passes the cap with it."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders

    collection = dataset_name or dataset_id
    try:
        source = media_dirs.media_folder(from_key, "objects", dataset_id)
    except exec_folders.NotHandedOver as error:
        raise carry.FilesNotCopied(collection, error) from error
    except (FileNotFoundError, exec_folders.LinkRefused):  # no cached files to copy
        return []
    with source, cache_collection.writing(to_key, dataset_id):
        try:
            held = _cached_names(to_key, dataset_id)
        except exec_folders.NotHandedOver as error:
            raise carry.FilesNotCopied(collection, error) from error
        todo = [
            (entry.name, entry.stat(follow_symlinks=False).st_size) for entry in source.entries()
            if entry.is_file(follow_symlinks=False) and not entry.name.endswith(".part") and entry.name not in held
        ]
        if not todo:
            return []
        cache_collection.check_room(to_key, sum(size for _name, size in todo), caching=dataset_id)
        try:
            target = media_dirs.media_folder(to_key, "objects", dataset_id, create=True)
        except exec_folders.NotHandedOver as error:
            raise carry.FilesNotCopied(collection, error) from error
        with target:
            copied: list[str] = []
            whole = False
            try:
                for name, size in todo:
                    part = name + ".part"
                    if _copy_file(source, name, target, part, collection):
                        cache_collection.land(functools.partial(target.rename_entry, part, target, name), to_key,
                                              dataset_id, size)
                        copied.append(name)
                whole = True
            finally:
                if not whole:  # stopped partway: what it copied goes, and the failure goes on
                    for name in copied:
                        target.remove(name)
            return [Path(target.at(name)) for name in copied]


def _cached_names(user_key: str, dataset_id: str) -> set[str]:
    """The names of the regular files the media cache of *user_key* holds of
    the collection *dataset_id*, reached by descriptor. Where the account's
    folder is not its own yet, the server's start not having handed it over,
    ``exec_folders.NotHandedOver`` is raised: what it holds is not known,
    and is never read as none."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders

    try:
        folder = media_dirs.media_folder(user_key, "objects", dataset_id)
    except (FileNotFoundError, exec_folders.LinkRefused) as error:
        if isinstance(error, exec_folders.NotHandedOver):
            raise
        return set()  # holds none
    with folder:
        return {entry.name for entry in folder.entries() if entry.is_file(follow_symlinks=False)}


def _copy_file(source, name: str, target, part: str, dataset_name: str) -> bool:
    """The regular file *name* of the folder *source* copied into the folder
    *target* as *part*, made anew there, the node's before a byte is
    written; both folders open by descriptor (``carry.copy_open_file``,
    which says why one cannot be copied, naming the collection
    *dataset_name*). False, copying nothing, when *name* is not a file the
    server opens (``exec_folders``)."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.sandbox.isolation import exec_folders

    try:
        handle = source.open_file(name)
    except (exec_folders.NotARegularFile, FileNotFoundError):  # left out
        return False
    with handle:
        carry.copy_open_file(handle, target, part, dataset_name)
    return True


def _forget_copy(owner_key: str, target: Path) -> None:
    """Take back a copy an Apply made and could not finish, with its index
    row, while the Apply still holds the folder's install lock (:func:`apply`)."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    shutil.rmtree(target, ignore_errors=True)
    index_repo.safe_forget(owner_key, target.name)
