"""A collection's files, as the browser sees them.

The browser names a file by its collection and ``file_id``, never by a path:
the id is looked up in the collection's own index, the relpath found there is
resolved through the collection's source (which checks it against the
source's root), and only then is anything read. What is served:

- ``thumb``: a JPEG drawn from an image, a raster, a video's frame, or an
  audio recording's spectrogram; a ``files`` resource's file has none;
- ``poster``: a video's frame;
- ``original``: the file itself, when a browser can show or play its format.

A photo its service gives as map tiles names none of them in its index: every
tile it offers is a file of it (:func:`_locate_tile`), whose ``thumb`` is the
tile itself. The server asks no service for a tile to show it: a page gets the
address of one that is not here (:attr:`Located.address`), and asks for it
itself.

Every type is decided from the file's own first bytes against an allowlist, so
a file named ``.jpg`` that holds HTML is refused rather than served. A file is
opened once: the open file whose first bytes were read is the one served or
drawn. A file in a media folder, a collection's cached file or one a run
derived, is found and opened there by descriptor, following no link
(``media_dirs.media_folder``).

A picture is drawn by the read ``media.thumbnail`` (``reads.read``), in a
process of its own while isolation is on, else in this one, from the file
the read takes open (:func:`_held_source`), and the larger picture an agent
sees by the read ``media.picture`` (:func:`picture`). This process decodes
no image, video or recording itself: of a picture a read drew, it reads
only its length, its first bytes and its JPEG header (:func:`jpeg_size`).
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import math
import os
import shutil
import tempfile
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utk_curio.backend.app.common import signed_links
from utk_curio.backend.app.common.egress_policy import EgressRefused
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    DiscoveryError,
    DownloadTooLarge,
    FolderBeingHandedOver,
    ResourceNotFound,
)
from utk_curio.backend.app.discovery.domain.request_form import request_digest
from utk_curio.backend.app.discovery.infrastructure import media_dirs, tile_store
from utk_curio.common.tile_grid import TileError, tile_of_file
from utk_curio.sandbox.reads.media import sniff  # noqa: F401 - sniff is media's API too

logger = logging.getLogger(__name__)

#: A remote image is fetched whole to draw its thumbnail, up to this size.
MAX_REMOTE_THUMB_SOURCE_BYTES = 64 * 1024 * 1024

#: The formats served as ``original``: ones a browser shows or plays.
BROWSER_TYPES = {
    "image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp",
    "video/mp4", "video/webm", "video/quicktime",
    "audio/wav", "audio/mpeg", "audio/ogg", "audio/flac", "audio/mp4",
}


class MediaUnavailable(DiscoveryError):
    """The file exists in the index but cannot be served as asked."""

    status = 415


class DrawingUnavailable(DiscoveryError):
    """A picture that cannot be drawn now: the read that draws it could not
    be asked for, or could not be made; or a file that cannot be opened now
    to be served itself (:func:`_looked_up_now`); or a file of a bucket
    whose mount is down, for its picture or itself
    (:attr:`Located.mount_down`)."""

    status = 503


class RecordsNotFollowed(DiscoveryError):
    """An invited editor's read through a dataflow of a file in a folder that
    none of the records of its owner's saved outputs read names, while one
    of those records, or a folder on the way to one, is what no read
    follows: a link, a record that is not a regular file, or a folder on
    another filesystem or deeper than a walk goes
    (:func:`_owners_store_through`). 422 in words that say so, as a read
    answers a file that is a link (``sandbox/reads.open_held``): it stays
    until it is taken away, so asking again would not read it, which a 503
    would say."""

    status = 422


@dataclass(frozen=True)
class IndexRow:
    file_id: str
    relpath: str
    ext: str
    kind: str
    bytes: int
    mtime: str


class _IndexCache:
    """``file_id -> row`` per collection, for the few collections in use."""

    def __init__(self, size: int = 8) -> None:
        self._rows: OrderedDict[tuple[str, int], dict[str, IndexRow]] = OrderedDict()
        self._lock = threading.Lock()
        self.size = size

    def rows(self, index_path: str) -> dict[str, IndexRow]:
        stamp = os.stat(index_path).st_mtime_ns
        key = (index_path, stamp)
        with self._lock:
            if key in self._rows:
                self._rows.move_to_end(key)
                return self._rows[key]
        import pandas as pd

        frame = pd.read_parquet(index_path, columns=["file_id", "relpath", "ext", "kind", "bytes", "mtime"])
        rows = {
            r.file_id: IndexRow(r.file_id, r.relpath, r.ext, r.kind, int(r.bytes), str(r.mtime))
            for r in frame.itertuples(index=False)
        }
        with self._lock:
            self._rows[key] = rows
            while len(self._rows) > self.size:
                self._rows.popitem(last=False)
        return rows


index_cache = _IndexCache()


@dataclass(frozen=True)
class Located:
    dataset_id: str
    row: IndexRow
    #: A readable path on this machine of a source's file, read in place, or
    #: of a photo's map tile in the server's store; None for a file in a media
    #: folder (:attr:`held`) and for a bucket file or a map tile that is not
    #: on this machine.
    local: Path | None
    provider: Any
    #: Why a file of a bucket read in place is not readable: the bucket's
    #: mount is down, or the file is not in the bucket; or that a map tile is
    #: not on this machine. None otherwise.
    problem: str | None = None
    #: For a file a run derived: the store whose media folder holds the
    #: run's folder, and that folder's name (:func:`_locate_derived`).
    store: str | None = None
    kept: str | None = None
    #: For a file in a media folder, a collection's cached file or one a run
    #: derived: the store whose media folder holds it, and the folders and
    #: the name below that folder, by which it is opened (:func:`_open_held`).
    held: tuple[str, tuple[str, ...]] | None = None
    #: Whether :attr:`problem` is a bucket's mount that is down
    #: (``SourceMount`` "down"): a mount's failure, which the server tries
    #: again after its wait, or a failed self-test, until the backend starts
    #: again. A file it refuses for it answers 503
    #: (:class:`DrawingUnavailable`), not 415.
    mount_down: bool = False
    #: For a photo's map tile, here or not: where its service gives it.
    address: str | None = None


def locate(service, dataset_id: str, file_id: str, *, kept: str | None = None, to_draw: bool = False) -> Located:
    """Find one file of this account's collection, by id.

    ``<file_id>@<t_ms>``, or ``<file_id>@<t_ms>-<tag>``, names a file a node
    derived from one of the collection's files, of any kind: an image, a
    video or a recording, such as a video's frame, a recording's window or an
    image's overlay (its tag names the model that drew it), written where
    ``curio_derived_file`` put it, in the folder of the run that derived it,
    which its row's URL names as *kept* (:func:`_locate_derived`). The id of
    a file of any extension but the one
    its source's kind derives by default ends in it:
    ``<file_id>@<t_ms>-<tag>.mp4`` is a video a node made from a video, and
    ``<file_id>@0.png`` a picture a node drew of a raster tile, which derives
    nothing by default. A collection the service's dataflow lists from its
    owner's store
    (``DiscoveryService.collection``) has its cached files read from that
    store's media folder, and nothing else of it. A bucket this deployment
    mounts is read in place (``S3Storage.local_path``), and its copies cached
    before are not read, also while its mount is down, when a file of it
    answers 503 in words that say why (:class:`DrawingUnavailable`), but for
    the thumbnail of an image or a raster, which is fetched
    (:func:`_held_source`; ``test_bucket_mounts_read_in_place.py``'s
    ``test_a_collection_added_before_says_why_wherever_its_files_are_read``).
    A file in a media
    folder is found there by descriptor, following no link: one that is a
    link, or anything else that is not a regular file, is not found. A
    look-up there that cannot be made now answers 503, in words that say the
    file cannot be drawn now, with *to_draw*, for its thumbnail or its
    poster, or opened now, for the file itself (:func:`_looked_up_now`).
    A map tile of a photo, and the source of a file derived from one, is
    found by what its id says, not in the index (:func:`_locate_tile`).
    """
    from utk_curio.backend.app.datasets.domain.manifest import is_photo_of_tiles
    from utk_curio.backend.app.discovery.application import bucket_mount_sources
    from utk_curio.sandbox.util.collections import DERIVED_ID_RE

    item, manifest = service.collection(dataset_id)
    path = item.get("path")
    if not path or not os.path.isfile(path):
        raise ResourceNotFound(f"{dataset_id!r} has no index on disk")
    derived = DERIVED_ID_RE.match(file_id)
    if is_photo_of_tiles(item.get("collection")):
        found = _locate_tile(service, dataset_id, item["collection"], manifest, derived[1] if derived else file_id)
        if not derived:
            return found
        rows = {found.row.file_id: found.row}
    else:
        rows = index_cache.rows(path)
    if derived:
        return _locate_derived(service, dataset_id, rows, file_id, *derived.groups(), kept=kept, to_draw=to_draw)
    row = rows.get(file_id)
    if row is None:
        raise ResourceNotFound(f"{file_id!r} is not a file of {dataset_id!r}")
    if manifest.is_service:
        # A service's files came down with its collection, into the objects
        # folder a bucket's cached files use; there is no source to read.
        return _cached(service.collection_store(item), dataset_id, row, None, to_draw=to_draw)
    provider = service._storage_for(manifest)
    local = provider.local_path(row.relpath)
    if local is not None:
        return Located(dataset_id=dataset_id, row=row, local=Path(local), provider=provider)
    mount = bucket_mount_sources.ensure(manifest)
    if mount.in_place:
        problem = (
            f"{row.relpath} cannot be read now: {mount.reason}" if mount.state == "down"
            else f"{row.relpath} was not found in its bucket"
        )
        return Located(dataset_id=dataset_id, row=row, local=None, provider=provider, problem=problem,
                       mount_down=mount.state == "down")
    return _cached(service.collection_store(item), dataset_id, row, provider, to_draw=to_draw)


def _locate_tile(service, dataset_id: str, block: dict, manifest, file_id: str) -> Located:
    """The map tile *file_id* names, when the photo whose ``collection`` is
    *block* offers it (``TileSpec.offers``), as its source, *manifest*, has it
    now; anything else is not found. A tile a run brought is read where the
    server keeps it, and marked as used (``tile_store.file_of``). Nothing is
    asked for one that is not here: its address is all there is of it."""
    photo = manifest.resource(block.get("resource") or block.get("resourceId"))
    try:
        tile = tile_of_file(file_id)
    except TileError:
        tile = None
    if tile is None or photo is None or photo.request is None or not photo.request.tile.offers(tile):
        raise ResourceNotFound(f"{file_id!r} is not a file of {dataset_id!r}")
    local = tile_store.file_of(request_digest(manifest.provider.base_url, photo.request), tile)
    return Located(
        dataset_id=dataset_id, row=IndexRow(file_id, tile.tile_id, "", "image", 0, ""), local=local, provider=None,
        problem=None if local else f"{tile.tile_id} is not on this machine",
        address=service._service_for(manifest).tile_address(photo, tile),
    )


def _cached(store: str, dataset_id: str, row: IndexRow, provider, *, to_draw: bool = False) -> Located:
    """The collection's file *row* as its cached copy in *store*'s media
    folder, when one is there (``cache_collection.cached_names``); else as a
    file that is not on this machine, which the bucket *provider* serves.
    Not there while *store*'s folder is not that account's own yet, a file
    no bucket serves, a service's, answers 503, in words that say an
    account's files are not ready yet (:class:`FolderBeingHandedOver`),
    not that it is not on this machine, but where its look at the hand-over
    (``media_dirs.handed_over``), made when it finds no file, cannot be made
    now: that look then reads as handed over, and the file answers 415 as
    one not on this machine (:func:`_open`), as its thumbnail does
    (:func:`_held_source`). A look-up that cannot be made now answers 503,
    for a picture (*to_draw*) or the file itself (:func:`_looked_up_now`)."""
    from utk_curio.backend.app.discovery.application import cache_collection

    with _looked_up_now([store], to_draw):
        names = cache_collection.cached_names(store, dataset_id, row.file_id, row.ext)
    if names is None and provider is None and not media_dirs.handed_over(store):
        raise FolderBeingHandedOver(f"This file cannot be read now: {media_dirs.HANDING_OVER}.")
    return Located(dataset_id=dataset_id, row=row, local=None, provider=provider,
                   held=None if names is None else (store, names))


@contextlib.contextmanager
def _looked_up_now(stores, to_draw: bool = True):
    """A block that looks a file up by descriptor in the media folders of
    *stores* (``media_dirs.media_file_status``), or opens it to serve it
    (:func:`original`). An error of an open that cannot be made now
    (``reads.cannot_open_now``), out of open files or memory among them,
    says nothing of the file: while the folder of one of *stores* is not
    that account's own yet, the file cannot be read now, in the words that
    say so (:class:`FolderBeingHandedOver`); else, 503
    (:class:`DrawingUnavailable`), it cannot be drawn now, for a picture
    (*to_draw*), or opened now, for the file itself. Any other error is
    raised as it is."""
    from utk_curio.backend.app import reads

    try:
        yield
    except OSError as exc:
        unopened = reads.cannot_open_now(exc)
        if unopened is None:
            raise
        if not all(media_dirs.handed_over(store) for store in dict.fromkeys(stores)):
            raise FolderBeingHandedOver(f"This file cannot be read now: {media_dirs.HANDING_OVER}.") from exc
        why = unopened.strerror or os.strerror(unopened.errno)
        raise DrawingUnavailable(
            f"This file cannot be drawn now: {why}" if to_draw else f"This file cannot be opened now: {why}"
        ) from exc


def _locate_derived(
    service, dataset_id: str, rows, file_id: str, source_id: str, t_ms: str, tag: str | None, ext: str | None,
    *, kept: str | None = None, to_draw: bool = False,
) -> Located:
    """The file *file_id* names, which ``curio_derived_file`` wrote from the
    collection's file *source_id*, of any kind: the image, video or recording
    its id's extension names, or, with none, the file a source of that kind
    derives by default (``derived_type``), and only under the id
    ``curio_derived_file`` gives it.

    It is read from the folder of the run that wrote it, which the row's URL
    names as *kept* (``media_dirs.derived_root``), and from no other: a URL
    that names no run's folder names no derived file, and a file its run's
    folder took with it is not found, never read as another run's of the
    same id. That folder is looked for where the reader's runs write
    (:func:`_run_folder_candidates`), and, when none holds the file and the
    read goes through a dataflow, in its owner's store for an editor she
    invited, when one of that dataflow's saved outputs records the folder
    (:func:`_owners_store_through`): the files her saved results name,
    which his canvas shows. Each is looked in by descriptor, following no
    link (``media_dirs.media_file_status``): a link where the file belongs,
    or anything else that is not a regular file, is not found. Not found
    where the folder of an account it looked in is not that account's own
    yet, it answers 503, in words that say an account's files are not ready
    yet (:class:`FolderBeingHandedOver`), not that the file has not been
    made, but where its look at the hand-over (``media_dirs.handed_over``),
    made when it finds no file, cannot be made now: that look then reads as
    handed over, and it answers 404, that the file has not been made; or,
    where a record of the owner's is what no read follows, 422 in words that
    say so (:class:`RecordsNotFollowed`). A look-up that cannot be made now
    answers 503, for a picture (*to_draw*) or the file itself
    (:func:`_looked_up_now`)."""
    from utk_curio.sandbox.util.collections import derived_id, derived_relpath, derived_type

    source = rows.get(source_id)
    if source is None:
        raise ResourceNotFound(f"{source_id!r} is not a file of {dataset_id!r}")
    try:
        folder, ext, kind, suffix = derived_type(source.kind, ext)
    except ValueError:
        raise ResourceNotFound(f"{file_id!r} names no file a node derives from a {source.kind}") from None
    if derived_id(source_id, t_ms, tag, suffix) != file_id:
        raise ResourceNotFound(f"{file_id!r} names no file a node derives from a {source.kind}")
    if kept is None:
        raise ResourceNotFound(f"{file_id!r} names no run's folder; run the node that makes it again")
    parts = Path(derived_relpath(folder, dataset_id, source_id, t_ms, ext, tag)).parts
    found = None
    looked_in = []
    for store, names in _run_folder_candidates(service, kept):
        looked_in.append(store)
        with _looked_up_now(looked_in, to_draw):
            status = media_dirs.media_file_status(store, *names, *parts)
        if status is not None:
            found = (store, (*names, *parts), status)
            break
    not_followed = None
    if found is None and service.dataflow_id and service.user is not None:
        # Asked only on a miss: the canvas names its dataflow on every read.
        try:
            owner = _owners_store_through(service, kept, to_draw=to_draw)
        except RecordsNotFollowed as refused:
            owner, not_followed = None, refused  # answered once the hand-over is looked at
        names = (*media_dirs.derived_names(kept=kept), *parts)
        status = None
        if owner is not None:
            looked_in.append(owner)
            with _looked_up_now(looked_in, to_draw):
                status = media_dirs.media_file_status(owner, *names)
        if status is not None:
            found = (owner, names, status)
    if found is None:
        if not all(media_dirs.handed_over(store) for store in dict.fromkeys(looked_in)):
            raise FolderBeingHandedOver(f"This file cannot be read now: {media_dirs.HANDING_OVER}.")
        if not_followed is not None:
            raise not_followed
        raise ResourceNotFound("this file has not been made; run the node that makes it again")
    store, names, status = found
    row = IndexRow(
        file_id=file_id, relpath=f"{source.relpath}@{file_id.split('@', 1)[1]}", ext=ext, kind=kind,
        bytes=status.st_size, mtime=str(status.st_mtime_ns),
    )
    return Located(dataset_id=dataset_id, row=row, local=None, provider=None, store=store, kept=kept,
                   held=(store, names))


def _run_folder_candidates(service, kept: str) -> list[tuple[str, tuple[str, ...]]]:
    """``(store, folders)``: where the run's folder *kept* may be in the
    reader's own media folder, as the folders below it, in the order it is
    looked for: a hosted guest's in their own folder, then the account's,
    where an example's dashboard's steps derive for every visitor; never
    another visitor's. Read through a dataflow by an editor its owner
    invited, the owner's is looked in after these
    (:func:`_owners_store_through`)."""
    from utk_curio.backend.app.projects import visitor_copies

    try:
        visitor = visitor_copies.media_visitor(service.user_key)
        folders = [(service.user_key, media_dirs.derived_names(kept=kept))]
        if visitor:
            folders.insert(0, (service.user_key, media_dirs.derived_names(visitor, kept=kept)))
    except ValueError:
        raise ResourceNotFound(f"{kept!r} is not the name of a run's folder") from None
    return folders


#: Why an invited editor's read through a dataflow cannot be served now
#: when the records of its owner's saved outputs, and of the other datasets
#: it lists from her store (:func:`_listed_folders`), could not all be read
#: and none read names the file's run's folder (:func:`_owners_store_through`).
RECORDS_NOT_READ = "the records of the dataflow's datasets in its owner's store could not all be read"

#: Why an invited editor's read through a dataflow is refused when none of
#: the records of its owner's saved outputs, and of the other datasets it
#: lists from her store, read names the file's run's folder and one of them
#: is what no read follows (:class:`RecordsNotFollowed`).
RECORDS_NOT_FOLLOWED = (
    "a record of the dataflow's datasets in its owner's store was not read: it is a link, is reached through "
    "one, is not a regular file, or lies on another filesystem or deeper than a read goes"
)


def _owners_store_through(service, kept: str, *, to_draw: bool = False) -> str | None:
    """The key of the store of the owner of the dataflow *service* reads
    through (``service.dataflow_id``), when its reader is an editor she
    invited and the run's folder *kept* is recorded by one of that
    dataflow's saved outputs (``media_records.dataflow_folders``, found by
    the dataflow's part of their ids) or by another dataset it lists from
    her store, such as her copy of a published dataset (:func:`_listed_folders`).
    None for the owner, whose folders are her own, for a watcher or anyone
    else, and for a folder none of those records. When none of the records
    read names it and one of them could not be read now, the read answers
    503, for a picture (*to_draw*) or the file itself, that the file cannot
    be drawn or opened now (:class:`DrawingUnavailable`, :data:`RECORDS_NOT_READ`,
    ``test_an_invited_editors_read_through_her_dataflow_answers_503_while_her_record_cannot_be_read``),
    not that it was not made. When none could not be read now, but one of
    them, or a folder on the way to one, is what no read follows, a link
    among it, :class:`RecordsNotFollowed` says so in words, 422, and the log
    names where
    (``test_an_invited_editors_read_through_her_dataflow_answers_422_while_a_link_is_where_her_record_belongs``):
    asking again would not read it."""
    if not service.dataflow_id or service.user is None:
        return None
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.projects import access
    from utk_curio.backend.app.projects.models import Project
    from utk_curio.backend.app.projects.services import _owner_user_dir_key
    from utk_curio.backend.extensions import db

    project = db.session.get(Project, service.dataflow_id)
    if project is None or access.agents_role(service.user, project) not in access.EDIT_ROLES:
        return None
    owner = _owner_user_dir_key(project)
    if owner == service.user_key:
        return None
    links: list[str] = []
    recorded = media_records.dataflow_folders(owner, project.id, links=links)
    if recorded is not None and kept in recorded:
        return owner
    listed = _listed_folders(service, project.id, links)
    if any(folders is not None and kept in folders for folders in listed):
        return owner
    if recorded is None or None in listed:
        raise DrawingUnavailable(
            f"This file cannot be drawn now: {RECORDS_NOT_READ}" if to_draw
            else f"This file cannot be opened now: {RECORDS_NOT_READ}"
        )
    if links:
        logger.warning(
            "An invited editor's read through dataflow %s did not follow what is at %s", project.id, ", ".join(links),
        )
        raise RecordsNotFollowed(
            f"This file cannot be drawn: {RECORDS_NOT_FOLLOWED}" if to_draw
            else f"This file cannot be opened: {RECORDS_NOT_FOLLOWED}"
        )
    return None


def _listed_folders(service, dataflow_id: str, links: list) -> list:
    """The runs' folders the record of each dataset the dataflow
    *dataflow_id* lists from its owner's store names, as its editor reads
    them (``DatasetCatalogService.listed_from_the_owners_store``), a set for
    each, or None for one whose record could not be read now
    (``media_records.folders_of_data_file``); what no read follows goes in
    *links*."""
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.datasets.service import DatasetCatalogService

    return [
        media_records.folders_of_data_file(item["path"], links=links)
        for item in DatasetCatalogService(service.user).listed_from_the_owners_store(dataflow_id).values()
        if item.get("path")
    ]


# ── what is served ─────────────────────────────────────────────────────────


def original(found: Located):
    """The file itself, open to read from its start, and its sniffed type,
    when a browser can use it. It is opened once: the type is read from the
    open file, which is the one served; the caller closes it. An open that
    cannot be made now answers 503, in words that say the file cannot be
    opened now (:func:`_looked_up_now`)."""
    with _looked_up_now([found.held[0]] if found.held is not None else [], to_draw=False):
        handle = _open(found)
    done = False
    try:
        kind = sniff(handle.read(32))
        if kind not in BROWSER_TYPES:
            raise MediaUnavailable(f"{found.row.relpath} is not a format a browser shows")
        handle.seek(0)
        done = True
        return handle, kind
    finally:
        if not done:
            handle.close()


def on_this_machine(found: Located) -> Located:
    """*found*, when its file is on this machine: in a media folder
    (:attr:`Located.held`), or a source's file read in place, a mounted
    bucket's among them. A bucket's file or a map tile that is not is
    refused, and nothing is fetched: 503 while its bucket's mount is down
    (:attr:`Located.mount_down`), else 415, saying why, or to cache the
    collection's files first."""
    if found.held is None and found.local is None:
        if found.mount_down:
            raise DrawingUnavailable(found.problem)
        raise MediaUnavailable(
            found.problem
            or f"{found.row.relpath} is in a bucket and not on this machine; cache the collection's files first"
        )
    return found


def _open(found: Located):
    """The file *found* names, open to read: one in a media folder by
    descriptor (:func:`_open_held`), a source's by its path. A bucket file
    that is not on this machine is not opened (:func:`on_this_machine`)."""
    if found.held is not None:
        return _open_held(found)
    return on_this_machine(found).local.open("rb")


def _open_held(found: Located):
    """The file in a media folder *found* names (:attr:`Located.held`), open
    to read: reached by descriptor, following no link, and only a regular
    file the server opens there (``media_dirs.open_media_file``). Anything
    else is not found, as a file that is not there."""
    store, names = found.held
    try:
        return media_dirs.open_media_file(store, *names)
    except FileNotFoundError:
        raise ResourceNotFound(f"{found.row.relpath} is not there now") from None


def thumbnail(service, found: Located, *, variant: str = "thumb") -> Path:
    """A cached JPEG for the file, drawn on first request, keyed by the
    file's size and time: for a file in a media folder, those of its entry
    there, read by descriptor without following a link before the read that
    draws it opens it (:func:`_draw`), a look-up that cannot be made now
    answering 503 (:func:`_looked_up_now`). A file a run derived is keyed by where
    it is in its store's media folder too, and cached in a folder named
    after its run's, in the media cache of the store whose media folder
    holds that run's (:func:`_locate_derived`): one id names a file in each
    run's folder, and two runs' thumbnails of it never take each other's
    place. They go with the run's folder (``media_dirs.forget_kept``). The
    media cache's folders and the picture's file are this server's own
    (:func:`_made_for_its_picture`), though its look for a picture kept
    there raises its error as it is (``Path.is_file``). Once the new picture
    is kept, the sweep of the file's older pictures there stops at the first
    it cannot remove, which stays with those the sweep had not reached, and
    the log says so: the new picture answers (``test_media_reads.py``'s
    ``test_a_thumbnail_whose_older_picture_cannot_be_removed_answers_with_its_new_picture``)."""
    from utk_curio.sandbox.util.collections import DERIVED_ID_RE

    _drawn_kind(found, variant)
    if found.held is None:
        stamp = f"{found.row.bytes}:{found.row.mtime}"
    else:
        store, names = found.held
        with _looked_up_now([store]):
            status = media_dirs.media_file_status(store, *names)
        if status is None:
            raise ResourceNotFound(f"{found.row.relpath} is not there now")
        where = ":" + "/".join(names) if DERIVED_ID_RE.match(found.row.file_id) else ""
        stamp = f"{status.st_size}:{status.st_mtime_ns}{where}"
    stamp = hashlib.sha1(stamp.encode()).hexdigest()[:10]
    with _made_for_its_picture(found, "its picture could not be kept"):
        cache = media_dirs.media_cache_dir(found.store or service.user_key, found.dataset_id)
        if found.kept:
            cache = cache / found.kept
            cache.mkdir(exist_ok=True)
    target = cache / f"{found.row.file_id}-{variant}-{stamp}.jpg"
    if target.is_file():
        return target
    _render(found, variant, target, account=_drawn_for(service, found))
    try:
        for stale in cache.glob(f"{found.row.file_id}-{variant}-*.jpg"):
            if stale != target:
                stale.unlink(missing_ok=True)
    except OSError:
        # The picture drawn is kept and answers; this older one stays, and
        # so do those the sweep had not reached.
        logger.warning("The picture of %s is kept, and an older one of it in the media cache could not be removed",
                       found.row.relpath, exc_info=True)
    return target


def _drawn_for(service, found: Located) -> str | None:
    """The account the read that draws *found*'s file is made for
    (``exec_collections.read_account``): the account whose media folder holds
    it, for a file there (:attr:`Located.held`), as the runs that wrote it
    ran. In the shared guest account's, a file of its own runs' folders
    (``kept/<name>/``), which the steps of an example's own dashboard derive
    in, is read as that account; a file of a hosted guest's own folder, or a
    collection's cached file, as the hosted guests' account. A source's file,
    read in place or fetched, is read as the reader's (*service*'s
    ``user_key``)."""
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.sandbox.util.collections import KEPT_MEDIA

    if found.held is None:
        return read_account(service.user_key)
    store, names = found.held
    return read_account(store, viewers_step=bool(names) and names[0] == KEPT_MEDIA)


def _render(found: Located, variant: str, target: Path, *, account) -> None:
    """Write at *target* the picture of *found*'s file, drawn by a read made
    for *account* (:func:`_draw`), in a file of this server's own
    (:func:`_made_for_its_picture`)."""
    try:
        picture = _draw(found, variant, account=account)
    except (DiscoveryError, EgressRefused):
        raise  # the route answers each with its own status and words
    except Exception as exc:  # noqa: BLE001 - a file that cannot be drawn
        raise MediaUnavailable(f"{found.row.relpath} could not be drawn: {exc}"[:200]) from exc
    # A name of its own: two requests can draw the same thumbnail at once.
    part = None
    try:
        with _made_for_its_picture(found, "its picture could not be kept"):
            fd, part = tempfile.mkstemp(dir=target.parent, prefix=target.name + ".", suffix=".part")
            with os.fdopen(fd, "wb") as handle:
                handle.write(picture)
            os.replace(part, target)
    except BaseException:
        if part is not None:
            with contextlib.suppress(OSError):
                Path(part).unlink(missing_ok=True)
        raise


@contextlib.contextmanager
def _made_for_its_picture(found: Located, what: str):
    """A block that makes a folder or a file of this server's own for the
    picture of *found*'s file: a read inbox folder (``reads.inbox_folder``),
    the copy of a bucket's file fetched into one (:func:`_fetched`), or the
    media cache's folder of the picture and its file (:func:`thumbnail`,
    :func:`_render`). One it cannot make or write, an ``OSError`` whatever
    its number, says nothing of the file, which cannot be drawn now, 503
    (:class:`DrawingUnavailable`), in words that say *what* failed and name
    no folder. Any other error of the block is raised as it is."""
    try:
        yield
    except OSError as exc:
        raise DrawingUnavailable(
            f"{found.row.relpath} cannot be drawn now: {what}: {exc.strerror or exc}"[:200]
        ) from exc


@contextlib.contextmanager
def _held_source(found: Located):
    """*found*'s file as the read that draws it takes it open
    (``reads.held_file``): a file in a media folder (:func:`_held_in_media`), a
    source's file in place, below its own folder, or a bucket's image or
    raster that is not on this machine, fetched first into a read inbox
    folder of its own (:func:`_fetched`), which goes once the read is made.
    An image or a raster of a bucket whose mount is down is fetched, as one
    of a bucket that does not mount is; any other file of a bucket that is
    not on this machine is not drawn: 503 while its bucket's mount is down
    (:attr:`Located.mount_down`), else 415."""
    from utk_curio.backend.app import reads

    if found.held is not None:
        yield _held_in_media(found)
        return
    if found.local is not None:
        yield reads.held_file(found.local, found.local.parent)
        return
    if (found.provider is None or found.row.kind not in ("image", "frame", "raster")
            or found.row.bytes > MAX_REMOTE_THUMB_SOURCE_BYTES):
        if found.mount_down:
            raise DrawingUnavailable(found.problem)
        raise MediaUnavailable(
            found.problem or f"{found.row.relpath} is in a bucket; cache the collection's files to preview it"
        )
    with _made_for_its_picture(found, "no folder could be made for its read"):
        folder = reads.inbox_folder()
    try:
        yield reads.held_file(_fetched(found, folder), folder)
    finally:
        shutil.rmtree(folder, onexc=reads.removal_logged)


def _held_in_media(found: Located):
    """The file in a media folder *found* names (:attr:`Located.held`), as
    the read that draws it takes it open (``media_dirs.media_file_beneath``):
    reached by descriptor, following no link."""
    from utk_curio.backend.app import reads

    store, names = found.held
    return reads.held_file(*media_dirs.media_file_beneath(store, *names))


def _fetched(found: Located, folder: Path) -> Path:
    """*found*'s file of a bucket, fetched whole into the folder *folder*,
    up to :data:`MAX_REMOTE_THUMB_SOURCE_BYTES`. A fetch that meets an open
    that cannot be made now, out of open files or memory or a bucket's mount
    gone (``reads.cannot_open_now``), says nothing of the file: it cannot be
    drawn now (:class:`DrawingUnavailable`); any other failure of the fetch
    answers as it does. The copy it writes here is this server's own: one it
    cannot make or write (an ``OSError``) cannot be drawn now either
    (:func:`_made_for_its_picture`)."""
    from utk_curio.backend.app import reads

    try:
        body = found.provider.open(
            found.row.relpath, max_bytes=MAX_REMOTE_THUMB_SOURCE_BYTES, ceiling=MAX_REMOTE_THUMB_SOURCE_BYTES,
        ).read()
    except DownloadTooLarge:
        raise MediaUnavailable(f"{found.row.relpath} is too large to preview before it is cached") from None
    except Exception as exc:
        unopened = reads.cannot_open_now(exc)
        if unopened is None:
            raise
        raise DrawingUnavailable(
            f"{found.row.relpath} cannot be drawn now: it could not be fetched now: {unopened.strerror or unopened}"
        ) from exc
    with _made_for_its_picture(found, "its copy could not be written"):
        with tempfile.NamedTemporaryFile(dir=folder, suffix="." + found.row.ext, delete=False) as handle:
            handle.write(body)
    return Path(handle.name)


def _drawn_kind(found: Located, variant: str) -> str:
    """The kind of *found*'s file, when it has a picture of *variant*.
    Refused before the file is opened, read or fetched otherwise: only a
    video has a poster, and a ``files`` resource's file has no preview."""
    from utk_curio.sandbox.util.collections import DRAWN

    kind = found.row.kind
    if variant == "poster" and kind != "video":
        raise MediaUnavailable("only a video has a poster")
    if kind not in DRAWN:
        raise CapabilityUnsupported(f"no preview for a {kind}")
    return kind


#: The first bytes of every JPEG: a picture a read drew is kept only when it
#: starts with them.
JPEG_START = b"\xff\xd8\xff"

#: The most bytes a thumbnail a read drew may hold, far more than a JPEG of
#: ``media.THUMB_EDGE`` pixels on a side takes: a larger one is refused
#: before it is read (:func:`_draw`).
MAX_THUMBNAIL_BYTES = 1 << 20

#: The names of the copies this process keeps of a thumbnail and of an
#: agent's picture a read drew, each in a read inbox folder of its own
#: (:func:`_drawn_by`).
THUMBNAIL_COPY = "thumbnail.jpg"
PICTURE_COPY = "picture.jpg"


def _draw(found: Located, variant: str, *, account) -> bytes:
    """The thumbnail of *found*'s file, a JPEG, which the read
    ``media.thumbnail`` draws (:func:`_drawn_by`): an image itself, a
    raster's bands, a video's frame or a recording's spectrogram, made for
    *account*. A thumbnail larger than :data:`MAX_THUMBNAIL_BYTES` is
    refused before it is read."""
    kind = _drawn_kind(found, variant)
    return _drawn_by(
        found, "media.thumbnail", {"kind": kind}, account=account, copy=THUMBNAIL_COPY,
        max_bytes=MAX_THUMBNAIL_BYTES,
    )


def picture(service, found: Located, *, at: float | None = None, max_side: int, max_bytes: int) -> bytes:
    """The picture an agent sees of *found*'s file, a JPEG, which the read
    ``media.picture`` draws (:func:`_drawn_by`) as a thumbnail is drawn but
    larger: an image itself, a raster's bands, a video's frame, the one
    shown *at* seconds from its start or with no *at* its poster's, or a
    recording's spectrogram, made for the account its thumbnail is
    (:func:`_drawn_for`). A file with no picture is refused before it is
    opened (:func:`_drawn_kind`), and so is a time that is no number of
    seconds from 0, or that names a file that is no video; a file that is
    not on this machine is refused, and nothing is fetched
    (:func:`on_this_machine`). This process decodes none of it: a picture
    larger than *max_bytes* is refused before it is read, then one that is
    not a JPEG, or whose header gives more than *max_side* pixels on a side
    (:func:`jpeg_size`). A refusal says why as a thumbnail's does."""
    kind = _drawn_kind(found, "thumb")
    if at is not None and (kind != "video" or isinstance(at, bool) or not isinstance(at, (int, float))
                           or not math.isfinite(at) or at < 0):
        raise MediaUnavailable(
            f"{found.row.relpath} has no frame at {at!r}: "
            "a time, a number of seconds from 0, names a frame of a video"
        )
    on_this_machine(found)
    options = {"kind": kind} if at is None else {"kind": kind, "at": at}
    try:
        drawn = _drawn_by(
            found, "media.picture", options, account=_drawn_for(service, found), copy=PICTURE_COPY,
            max_bytes=max_bytes,
        )
    except (DiscoveryError, EgressRefused):
        raise  # each says why with its own status
    except Exception as exc:  # noqa: BLE001 - a file that cannot be drawn
        raise MediaUnavailable(f"{found.row.relpath} could not be drawn: {exc}"[:200]) from exc
    size = jpeg_size(drawn)
    if size is None or max(size) > max_side:
        raise MediaUnavailable(
            f"{found.row.relpath} could not be drawn: the picture drawn has no JPEG header that gives "
            f"at most {max_side} pixels on a side"
        )
    return drawn


def details(service, found: Located) -> dict:
    """What *found*'s file says of itself, as an add of its collection reads
    it (the read ``collection.probe``, ``index_collection.described``): an
    image's size, time and place, a video's or a recording's duration and
    time, a raster's size, bands and coordinate system. The read is made for
    the account its picture is (:func:`_drawn_for`), from the file it takes
    open (:func:`_held_source`), and a file that is not on this machine is
    refused, nothing fetched (:func:`on_this_machine`). A file whose details
    could not be read has why instead, as ``probe_error``."""
    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

    on_this_machine(found)
    try:
        with _held_source(found) as source:
            (said,) = index_collection.described([source], [found.row.kind], account=_drawn_for(service, found))
    except SandboxTransportError:
        raise DrawingUnavailable(f"{found.row.relpath} cannot be read now: the sandbox did not answer") from None
    if isinstance(said, dict):
        return said
    return {"probe_error": str(said) if isinstance(said, Exception) else "its details could not be read"}


def _drawn_by(found: Located, read: str, options: dict, *, account, copy: str, max_bytes: int) -> bytes:
    """The picture of *found*'s file, a JPEG, which the read *read* draws
    with *options* (``reads.read``) from the file it takes open
    (:func:`_held_source`), in a process of its own while isolation is on,
    else in this one, made for *account*, and copied as *copy* into a read
    inbox folder of this server's own (:func:`_made_for_its_picture`). A
    refusal says why in the words a page shows (:func:`_not_drawn`), the
    refusal of a picture this process cannot open now to read it back among
    them (``reads.made_file_opened_now``); a picture larger than
    *max_bytes* is refused before it is read, and one that is not a JPEG is
    not kept."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    with _held_source(found) as source:
        with _made_for_its_picture(found, "no folder could be made for its read"):
            folder = reads.inbox_folder()
        try:
            drawn = folder / copy
            reads.read(read, [source], options, into=drawn, account=account)
            with reads.made_file_opened_now():
                if drawn.stat().st_size > max_bytes:
                    raise MediaUnavailable(
                        f"{found.row.relpath} could not be drawn: the picture drawn is larger than "
                        f"{max_bytes} bytes"
                    )
                made = drawn.read_bytes()
        except ReadRefused as refused:
            raise _not_drawn(found, refused) from None
        except ReadFailed as failed:
            raise MediaUnavailable(f"{found.row.relpath} could not be drawn: {failed}"[:200]) from None
        except SandboxTransportError:
            raise DrawingUnavailable(f"{found.row.relpath} cannot be drawn now: the sandbox did not answer") from None
        finally:
            shutil.rmtree(folder, onexc=reads.removal_logged)
    if not made.startswith(JPEG_START):
        raise MediaUnavailable(f"{found.row.relpath} could not be drawn: the picture drawn is not a JPEG")
    return made


#: The markers of a JPEG's frame header, which gives its size: every start
#: of frame, C0 to CF but DHT (C4), JPG (C8) and DAC (CC).
_FRAME_MARKERS = frozenset({0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF})


def jpeg_size(jpeg: bytes) -> tuple[int, int] | None:
    """The width and height a JPEG's frame header gives (:func:`_jpeg_frame`);
    None when it gives none."""
    frame = _jpeg_frame(jpeg)
    return None if frame is None else frame[1:]


def jpeg_is_whole(jpeg: bytes) -> bool:
    """Whether a JPEG goes on to its end mark, which one cut short does not
    hold. The end mark of a thumbnail it holds comes before its own frame
    header. Nothing is decoded."""
    frame = _jpeg_frame(jpeg)
    return frame is not None and b"\xff\xd9" in jpeg[frame[0]:]


def _jpeg_frame(jpeg: bytes) -> tuple[int, int, int] | None:
    """Where a JPEG's frame header starts, and the width and height it
    gives, found by walking the markers from its start, each segment skipped
    by the length it gives: None when *jpeg* does not start as a JPEG, or its
    frame header is not whole, or does not come before its scan or its end.
    Nothing past the header is read, and nothing is decoded."""
    if not jpeg.startswith(b"\xff\xd8"):
        return None
    at = 2
    while at + 1 < len(jpeg):
        if jpeg[at] != 0xFF:
            return None
        marker = jpeg[at + 1]
        if marker == 0xFF:  # a fill byte before a marker
            at += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # TEM and RST carry no length
            at += 2
            continue
        if marker in (0xD8, 0xD9, 0xDA) or at + 4 > len(jpeg):
            return None
        length = int.from_bytes(jpeg[at + 2:at + 4], "big")
        if length < 2:
            return None
        if marker in _FRAME_MARKERS:
            if length < 7 or at + 9 > len(jpeg):
                return None
            height = int.from_bytes(jpeg[at + 5:at + 7], "big")
            width = int.from_bytes(jpeg[at + 7:at + 9], "big")
            return at, width, height
        at += 2 + length
    return None


def _not_drawn(found: Located, refused) -> DiscoveryError:
    """What a thumbnail answers when the read that draws *found*'s file was
    refused (``reads.ReadRefused``): a file with no such picture, 415 in
    the read's words; a file in a media folder that is not there, or that is
    a link or no regular file, 404, as one that is not found; a read that
    cannot be made now (``reads.not_made_now``), one the sandbox could not
    start or confine among them, 503; anything else, 415, saying why, a read
    stopped past its time or its memory budget, or that ended without a
    result, among them, which asking again would not draw, as with isolation
    off (``test_media_reads.py``'s
    ``test_a_thumbnail_whose_read_is_stopped_over_its_budget_is_not_asked_for_again``)."""
    from utk_curio.backend.app import reads

    if refused.code == "no-picture":
        return MediaUnavailable(str(refused))
    if found.held is not None and refused.status in (403, 404, 422) and refused.code != "undrawable":
        return ResourceNotFound(f"{found.row.relpath} is not there now")
    if reads.not_made_now(refused):
        return DrawingUnavailable(f"{found.row.relpath} cannot be drawn now: {refused}"[:200])
    return MediaUnavailable(f"{found.row.relpath} could not be drawn: {refused}"[:200])


# ── sample thumbnails, before anything is added ────────────────────────────


def sample_thumbnail(manifest, provider, sample, *, user_key: str | None = None) -> Path:
    """A thumbnail of one of a source row's sample files.

    Cached with the listing it belongs to: per source for a public one, and in
    *user_key*'s own media cache for a source that sends a token. Never in the
    source itself. Drawn by a read made for *user_key*'s account
    (``exec_collections.read_account``), or for none for a public source.
    The cache's folder is this server's own: one it cannot make (an
    ``OSError``) says nothing of the file, which cannot be drawn now, 503, in
    words that name no folder, as :func:`_made_for_its_picture`'s do. A
    sample of a bucket whose mount is down that is not fetched answers 503
    too, as a collection's file does (:func:`_held_source`;
    ``test_bucket_mounts_read_in_place.py``'s
    ``test_a_source_pages_thumbnail_of_a_video_answers_503_while_the_mount_is_down``).
    """
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.sandbox.util.collections import DRAWN

    if sample.kind not in DRAWN:
        raise MediaUnavailable("no preview for this file")
    try:
        if user_key is None:
            folder = curio_root() / "discovery-cache" / manifest.dir_name / "samples"
            folder.mkdir(parents=True, exist_ok=True)
        else:
            source = hashlib.sha1(manifest.dir_name.encode("utf-8")).hexdigest()[:16]
            folder = media_dirs.media_cache_dir(user_key, "discovery-samples") / source
            folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DrawingUnavailable(
            f"{sample.relpath} cannot be drawn now: its picture could not be kept: {exc.strerror or exc}"[:200]
        ) from exc
    stamp = f"{sample.relpath}:{sample.bytes}:{sample.mtime}:{sample.etag or ''}"
    key = hashlib.sha1(stamp.encode()).hexdigest()[:20]
    target = folder / f"{key}.jpg"
    if target.is_file():
        return target
    local = provider.local_path(sample.relpath)
    problem = None
    down = False
    if local is None:
        from utk_curio.backend.app.discovery.application import bucket_mount_sources

        mount = bucket_mount_sources.ensure(manifest)
        down = mount.state == "down"
        if down:
            problem = f"{sample.relpath} cannot be read now: {mount.reason}"
        elif mount.mounted:
            problem = f"{sample.relpath} was not found in its bucket"
    row = IndexRow(key, sample.relpath, sample.relpath.rsplit(".", 1)[-1].lower(), sample.kind, sample.bytes, "")
    _render(Located(dataset_id="", row=row, local=Path(local) if local else None, provider=provider,
                    problem=problem, mount_down=down), "thumb", target, account=read_account(user_key))
    return target


# ── signed links, for <video> and <audio> ──────────────────────────────────

LINK_TTL_SECONDS = 600
_LINK_SALT = "curio-collection-media"


def sign(
    user_id: int | None, user_key: str, dataset_id: str, file_id: str, dataflow_id: str | None = None,
    visitor: str | None = None, kept: str | None = None,
) -> str:
    """A link to one file, for ten minutes: *dataflow_id*, when the file was
    found through a dataflow's collections, is the dataflow its use reads
    through again, *visitor*, for a hosted guest, the visitor it is read
    as again (``visitor_copies.visitor_of``, the middle of the names of the
    datasets they add), and *kept*, for a file a run derived, that run's
    folder, which its row's URL names (:func:`_locate_derived`). Whoever
    holds a link can read what it says, so it never says the sign-in."""
    claims = {"u": user_id, "k": user_key, "d": dataset_id, "f": file_id}
    if dataflow_id:
        claims["df"] = dataflow_id
    if visitor:
        claims["v"] = visitor
    if kept:
        claims["kept"] = kept
    return signed_links.serializer(_LINK_SALT).dumps(claims)


def verify(token: str) -> dict[str, Any]:
    from itsdangerous import BadSignature, SignatureExpired

    try:
        return signed_links.serializer(_LINK_SALT).loads(token, max_age=LINK_TTL_SECONDS)
    except SignatureExpired as exc:
        raise ResourceNotFound("this media link has expired") from exc
    except BadSignature as exc:
        raise ResourceNotFound("not a media link") from exc
