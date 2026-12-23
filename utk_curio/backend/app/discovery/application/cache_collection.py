"""Copy a bucket collection's files to this machine, so nodes can read them.

A collection in a bucket is indexed from the bucket's listing, and its files
stay there. A node reading pixels, samples or frames needs them on disk, and
under isolation a node has no network at all, so the files are fetched once,
by the backend, through the discovery transport and its egress policy, into the
user's media directory. Until a file is cached its ``path`` is null. A bucket
the deployment mounts is read in place instead (``bucket_mount_sources``), and
none of its files is cached.

Bounded twice, both before a byte is fetched: each object up to
``CURIO_MEDIA_CACHE_MAX_FILE_GB`` (:func:`check_sizes`), and all of a user's
cached objects together up to ``CURIO_MEDIA_CACHE_MAX_GB``. A service's
images land in the same folder and are bounded by the same check,
:func:`check_room`.

One cache of a collection runs at a time for an account (:func:`claim`), and
one writer of its files at a time across backend processes (:func:`writing`):
a cache that another process runs keeps this one waiting until it ends, so
this one then finds the files cached. What the account's running caches and
adds, in every process, have still to land counts against its cap
(:func:`check_room`).
A bucket's index lists its videos and recordings by path and size alone, so
their details are read from the cached files and written into the index
(:func:`record_details`): the collection's own, or, for a collection the Data
Catalog ships, the account's copy of it, never the catalog's
(:func:`details_index`).
"""

from __future__ import annotations

import functools
import json
import os
import shutil
import stat
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from utk_curio.backend.app.common.file_locks import exclusive_lock, interprocess_lock, is_held
from utk_curio.backend.app.common.safe_paths import PathTraversalError, is_within
from utk_curio.backend.app.discovery.domain.errors import (
    CapabilityUnsupported,
    DiscoveryError,
    DownloadTooLarge,
    FolderBeingHandedOver,
    FolderNotOpenedNow,
)
from utk_curio.backend.app.discovery.infrastructure import media_dirs

ENV_CAP = "CURIO_MEDIA_CACHE_MAX_GB"
DEFAULT_CAP_GB = 20

#: The largest file one cache copies (``curio.py --media-cache-max-file-gb``).
ENV_FILE_CAP = "CURIO_MEDIA_CACHE_MAX_FILE_GB"
DEFAULT_FILE_CAP_GB = 4

#: The files a refusal names at most; it counts the rest.
NAMED_FILES = 3

#: The most entries a read of an account's cached files takes: their size
#: (:func:`used_bytes`) and a collection's count (:func:`cached_count`).
CACHED_ENTRIES = 1_000_000


def _gigabytes(env: str, default: float) -> int:
    raw = os.environ.get(env)
    try:
        gigabytes = float(raw) if raw else default
    except ValueError:
        gigabytes = default
    return int(max(0.0, gigabytes) * 1024**3)


def cap_bytes() -> int:
    """What one account may hold in cached files, in bytes."""
    return _gigabytes(ENV_CAP, DEFAULT_CAP_GB)


def file_cap_bytes() -> int:
    """The largest file a cache copies, in bytes. Read on each call, as
    :func:`cap_bytes` is."""
    return _gigabytes(ENV_FILE_CAP, DEFAULT_FILE_CAP_GB)


def cached_name(file_id: str, ext: str) -> str:
    return f"{file_id}.{ext}" if ext else file_id


def objects_dir(user_key: str, dataset_id: str, *, create: bool = True) -> Path:
    """The folder of a collection's cached files, by path, as a node's run
    names it; with *create* made first, by descriptor
    (``media_dirs.media_folder``), but in the folder of an account the
    server's start has not handed to its system account yet
    (``exec_folders.NotHandedOver``), where nothing is made: no run of the
    account runs until the start hands it over, for a run's preparation
    (``exec_folders.prepare_account_work``) is refused there as this is:
    by ``exec_folders.settle_account_folder`` in a folder of another owner,
    and by ``exec_folders._account_folder_in`` in one of the server's own
    that holds anything while the start's pass is not over. An open on the
    way that cannot be made now (``reads.cannot_open_now``: out of open
    files among them) raises its ``OSError`` as it met it
    (``test_an_open_on_the_way_that_cannot_be_made_now_counts_0_cached_files_and_raises_for_a_runs_folder``),
    and a node's run then gets none of its collections
    (``exec_collections.resolve_exec_collections``)."""
    from utk_curio.sandbox.isolation import exec_folders

    if create:
        try:
            media_dirs.media_folder(user_key, "objects", dataset_id, create=True).close()
        except exec_folders.NotHandedOver:
            pass  # its runs are refused until the start hands its folder over
    return media_dirs.media_work_root(user_key) / "objects" / dataset_id


def cached_names(user_key: str, dataset_id: str, file_id: str, ext: str) -> tuple[str, ...] | None:
    """Where a collection's cached file is below *user_key*'s media folder,
    as names (``objects``, the collection, the file), when it is there as a
    regular file, looked up by descriptor without following a link
    (``media_dirs.media_file_status``); None otherwise."""
    names = ("objects", dataset_id, cached_name(file_id, ext))
    return names if media_dirs.media_file_status(user_key, *names) is not None else None


def cached_file(user_key: str, dataset_id: str, file_id: str, ext: str) -> Path | None:
    """The path of a collection's cached file, as a node's run names it,
    when it is there (:func:`cached_names`); None otherwise."""
    names = cached_names(user_key, dataset_id, file_id, ext)
    return None if names is None else objects_dir(user_key, dataset_id, create=False) / names[-1]


def cached_count(user_key: str, dataset_id: str) -> tuple[int, int]:
    """How many of a collection's files are on this machine, and their bytes:
    the regular files of its folder, read by descriptor without following a
    link (``media_dirs.media_folder``), one entry at a time through a sweep
    (``exec_folders.Sweep.statuses``), a file still being fetched (a
    ``.part``) left out. Both are 0 when the folder is not there, or is not reached
    without following a link. Of a folder that holds more than
    :data:`CACHED_ENTRIES` entries, the files among the first
    :data:`CACHED_ENTRIES` entries read count. While the account's folder is
    not its own yet, the server's start not having handed it over, it
    raises :class:`FolderBeingHandedOver` (503), in words that say so,
    rather than count its files as none. Both are 0, though, when an open on
    the way cannot be made now (``reads.cannot_open_now``: out of open files
    among them), whether or not the folder was handed over
    (``test_an_open_on_the_way_that_cannot_be_made_now_counts_0_cached_files_and_raises_for_a_runs_folder``):
    the collection's panel reads them (``service.collection_status``), and a
    cache it then offers skips each file it finds cached (:func:`_cache`).
    Both are 0 too when an open on the way fails for another reason,
    refused among them, and a file whose details cannot be read is left out
    (``exec_folders.Sweep.statuses``): a count that errs toward files not cached.
    A cache the panel then offers looks at each file itself, and fetches
    none while its open of the folder is refused (:func:`reaching`) or the
    size of the account's cached files cannot be read whole
    (:func:`check_room`)
    (``test_a_count_that_cannot_read_a_cached_file_or_open_its_folder_reads_fewer_and_a_cache_then_fetches_no_file``)."""
    from utk_curio.sandbox.isolation import exec_folders

    try:
        folder = media_dirs.media_folder(user_key, "objects", dataset_id)
    except exec_folders.NotHandedOver:
        raise FolderBeingHandedOver(
            f"This collection's files cannot be read now: {media_dirs.HANDING_OVER}."
        ) from None
    except (OSError, ValueError):  # no folder of its cached files
        return 0, 0
    count = total = 0
    sweep = exec_folders.Sweep()
    with folder:
        for name, status in sweep.statuses(folder, budget=[CACHED_ENTRIES]):
            if stat.S_ISREG(status.st_mode) and not name.endswith(".part"):
                count += 1
                total += status.st_size
    return count, total


def used_bytes(user_key: str) -> int | None:
    """What this account's cached files take: the regular files below its
    media folder's ``objects``, read by descriptor without following a link
    through a sweep (``exec_folders.Sweep.walked``), from the folder this
    request opens. A file still being fetched (a ``.part``) counts
    in its cache's pending bytes instead (:func:`check_room`). None when
    they hold more than :data:`CACHED_ENTRIES` entries, the most it reads,
    or a folder more than ``exec_folders.DEPTH`` folders deep. A folder
    not handed to its system account yet, and an open on the way that cannot
    be made now, are refused with 503 (:func:`reaching`) rather than read as
    no cached files, since :func:`check_room` decides on what this reads
    (``test_the_size_of_the_cached_files_of_an_account_not_handed_over_yet_answers_503``,
    ``test_a_cache_whose_size_cannot_be_read_now_takes_no_more_files``).
    0 when ``objects`` is not there, or is not reached without following a
    link. ``objects`` or a folder on the way to it that cannot be opened for
    another reason, a folder below it that cannot be opened, ``objects`` or a
    folder below it that cannot be listed, and a file below it whose details
    cannot be read (what the sweep counts, ``exec_folders.Sweep.unread``) are
    refused with 503 too, in words that name no folder
    (:class:`FolderNotOpenedNow`), rather than left out of the size
    (``test_a_cache_whose_folder_or_file_cannot_be_read_takes_no_more_files``)."""
    from utk_curio.sandbox.isolation import exec_folders

    refused = "The size of this account's cached files cannot be read now"
    try:
        with reaching(user_key, refused):
            objects = media_dirs.media_folder(user_key, "objects")
    except (FileNotFoundError, exec_folders.LinkRefused, ValueError):  # no cached files
        return 0
    except OSError as exc:  # a folder that cannot be opened: their size is not known
        raise FolderNotOpenedNow(f"{refused}: {exc.strerror or 'a folder of them cannot be opened'}") from exc
    budget = [CACHED_ENTRIES]
    sweep = exec_folders.Sweep()
    total = 0
    with objects:
        for names, status in sweep.walked(objects, budget=budget, too_deep_spends=True):
            if stat.S_ISREG(status.st_mode) and not names[-1].endswith(".part"):
                total += status.st_size
    if budget[0] < 0:
        return None
    if sweep.unread[0]:
        raise FolderNotOpenedNow(f"{refused}: a folder or a file among them cannot be read")
    return total


def check_room(user_key: str, needed: int, *, caching: str | None = None) -> None:
    """Refuse *needed* more bytes in *user_key*'s media cache past its cap.

    What the account's running caches and adds, in every backend process,
    have still to land counts as held (:func:`_reserved`). With *caching*, the
    key of a cache or an add that holds its lock (the collection it writes,
    :func:`writing`, or an add's own, :func:`room_for`), *needed* becomes what
    it holds, in the same step, so two started together, in one process or in
    two, cannot both pass. A cache that holds more than
    :data:`CACHED_ENTRIES` entries, the most :func:`used_bytes` reads, or a
    folder more than ``exec_folders.DEPTH`` folders deep, has no room
    (``test_a_cache_its_size_does_not_read_whole_takes_no_more_files``,
    ``test_cached_files_deeper_than_a_walk_goes_are_not_left_out_of_the_caches_size``).
    One with a folder that cannot be opened or listed, or a file whose
    details cannot be read, has no room known, and is refused with 503
    (:func:`used_bytes`,
    ``test_a_cache_whose_folder_or_file_cannot_be_read_takes_no_more_files``).
    """
    cap = cap_bytes()
    with _room_held(user_key):
        reserved = _reserved(user_key)
        pending = sum(size for key, size in reserved.items() if key != caching)
        used = used_bytes(user_key)
        if used is None:
            from utk_curio.sandbox.isolation.exec_folders import DEPTH

            raise DownloadTooLarge(
                f"caching these files needs {needed:,} bytes; this account's media cache holds more than "
                f"{CACHED_ENTRIES:,} files and folders, or folders more than {DEPTH} deep, past which its size "
                f"is not read, so it takes no more"
            )
        if used + pending + needed > cap:
            coming = f"; caches and adds running now have {pending:,} more to bring in" if pending else ""
            raise DownloadTooLarge(
                f"caching these files needs {needed:,} bytes; this account's media cache is "
                f"limited to {cap:,} ({ENV_CAP}){coming}"
            )
        if caching is not None:
            reserved[caching] = needed
            _keep(user_key, reserved)


def room_left(user_key: str) -> int | None:
    """What *user_key*'s media cache may still take, in bytes: its cap less
    what it holds and what the account's running caches and adds have still to
    land, by which :func:`check_room` refuses. None when it cannot be told now
    (:func:`used_bytes`). It holds nothing: a run that links tiles into a
    dataset reads it once and counts what it links itself
    (``photo_links.Links``)."""
    with _room_held(user_key):
        pending = sum(_reserved(user_key).values())
        try:
            used = used_bytes(user_key)
        except DiscoveryError:
            return None
    return None if used is None else cap_bytes() - used - pending


def check_sizes(rows) -> None:
    """Refuse a cache of *rows* (index rows, with ``relpath`` and ``bytes``)
    when one is larger than a cached file may be, before any is fetched.

    Checked as it is fetched instead, such a file ended the cache partway:
    the files before it were copied, and those after it never could be.
    """
    cap = file_cap_bytes()
    over = [(str(row.relpath), int(row.bytes)) for row in rows if int(row.bytes) > cap]
    if not over:
        return
    if len(over) == 1:
        relpath, size = over[0]
        raise DownloadTooLarge(
            f"{relpath} is {size:,} bytes; one cached file is limited to {cap:,} ({ENV_FILE_CAP})"
        )
    named = ", ".join(f"{relpath} ({size:,} bytes)" for relpath, size in over[:NAMED_FILES])
    if len(over) > NAMED_FILES:
        named += f" and {len(over) - NAMED_FILES:,} more"
    raise DownloadTooLarge(
        f"{len(over):,} files are larger than one cached file may be, {cap:,} bytes "
        f"({ENV_FILE_CAP}): {named}"
    )


@contextmanager
def reaching(user_key: str, refused: str):
    """A block that reaches *user_key*'s media folder, or a folder in it
    (``media_dirs.media_folder``), for what *refused* names: a cache of a
    collection's files, an add of a service's images, or the read of the
    size of the account's cached files (:func:`used_bytes`). While the
    account's folder is not its own yet, the server's start not having
    handed it over (``exec_folders.NotHandedOver``), it is refused in words
    that start with *refused* and say an account's files are not ready yet
    (:class:`FolderBeingHandedOver`). An error of an open on the way that
    cannot be made now (``reads.cannot_open_now``: out of open files or
    memory among them), the look that tells whether the folder was handed
    over among them, tells nothing of the folder: the hand-over is looked
    at again first (``media_dirs.handed_over``), and told in those words
    when that look finds the folder not handed over; else it is refused
    with 503, in words that say it cannot be made now and name no folder
    (:class:`FolderNotOpenedNow`). Any other error is raised as it is."""
    from utk_curio.backend.app import reads
    from utk_curio.sandbox.isolation import exec_folders

    try:
        yield
    except exec_folders.NotHandedOver:
        raise FolderBeingHandedOver(f"{refused}: {media_dirs.HANDING_OVER}.") from None
    except OSError as exc:
        unopened = reads.cannot_open_now(exc)
        if unopened is None:
            raise
        if not media_dirs.handed_over(user_key):
            raise FolderBeingHandedOver(f"{refused}: {media_dirs.HANDING_OVER}.") from exc
        raise FolderNotOpenedNow(f"{refused}: {unopened.strerror or os.strerror(unopened.errno)}") from exc


def cache(
    user_key: str,
    dataset: dict[str, Any],
    provider,
    *,
    owner: str | None = None,
    items: Callable[[int, int | None], None] | None = None,
    progress: Callable[[int, int | None], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    describe: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Fetch every file of *dataset* not yet cached, then read the details of
    the videos and recordings among its cached files. Returns counts.

    *owner* is the cache (a job) whose caller claimed the collection already
    (:func:`claim`). Without it this call claims it, and either way it refuses
    while another cache of the collection runs. *describe*, when given, is
    called once their details are written, with the collection as the cache
    wrote into it (its ``path`` the index :func:`details_index` names) and
    what its block says of its files (``probeErrors``, and ``totalSeconds``
    for recordings), for the Data Catalog to keep.

    A bucket this deployment mounts is read in place, so nothing of it is
    cached, also while its mount is down (``bucket_mount_sources``). While
    the account's folder is not its own yet, the server's start not having
    handed it over, nothing is fetched, and it raises
    :class:`FolderBeingHandedOver`, in words that say so; and so, with
    :class:`FolderNotOpenedNow`, while an open on the way to the folder
    cannot be made now (:func:`reaching`). A cached file it cannot read
    stays as found, and once the others are cached it raises
    :class:`FolderNotOpenedNow`, in words that say how many it left
    (:func:`_cache`).
    """
    from utk_curio.backend.app.discovery.application import bucket_mount_sources

    reads = getattr(provider, "reads", None)
    refusal = bucket_mount_sources.cache_refusal(reads.state()) if reads is not None else None
    if refusal is not None:
        raise CapabilityUnsupported(f"{dataset.get('title') or 'This collection'} is not cached: {refusal}")
    owner = owner or uuid.uuid4().hex
    held, claimed = claim(user_key, dataset["id"], lambda: owner)
    if held != owner:
        raise CacheRunning("these files are being cached already")
    try:
        with writing(user_key, dataset["id"]):
            return _cache(
                user_key, dataset, provider,
                items=items, progress=progress, cancelled=cancelled, describe=describe,
            )
    finally:
        if claimed:
            release(user_key, dataset["id"], owner)


def _cache(user_key, dataset, provider, *, items, progress, cancelled, describe) -> dict[str, Any]:
    """:func:`cache`'s fetch, holding the collection's claim and its lock.

    The collection's folder is opened as the cache starts, answered as
    :func:`reaching` says; what is in it is read, looked up and removed
    through a sweep (``exec_folders.Sweep``). A file it cannot look up is
    neither fetched nor replaced, and the cache goes on to the next; once the
    others are cached and their details read, it raises
    :class:`FolderNotOpenedNow` (503), in words that say how many it left
    (``test_a_cache_leaves_a_cached_file_it_cannot_read_as_found``). A file
    whose details cannot be read either, as a refused file's cannot, leaves
    the size of the account's cached files not known, and the cache fetches
    none (:func:`check_room`). What a cache that never ended left half
    fetched, when it cannot be read or removed, stops it with 503 before any
    fetch (:func:`_drop_parts`,
    ``test_a_cache_that_cannot_remove_what_an_earlier_cache_left_fetches_none_of_its_files``)."""
    from utk_curio.backend.app.discovery.application.storage_acquire import Cancelled
    from utk_curio.sandbox.isolation import exec_folders

    if provider.local_path is None or getattr(provider, "type", "") == "folder":
        raise CapabilityUnsupported("this collection's files are already on this machine")
    # The files are those the collection's index lists, which every reader of
    # it reads, wherever what the cache reads of them is written.
    index = _index_columns(dataset["path"], _READ)
    # The collection's folder, open while the cache runs: each file is made
    # in it, handed to the node that reads it before a byte is written, and
    # put in place, by descriptor, following no link.
    with reaching(user_key, "These files cannot be cached now"):
        target = media_dirs.media_folder(user_key, "objects", dataset["id"], create=True)
    sweep = exec_folders.Sweep()
    with target:
        _drop_parts(sweep, target)
        if sweep.unread[0]:
            raise FolderNotOpenedNow(
                "These files cannot be cached now: what an earlier cache left half fetched cannot be read or removed"
            )
        todo = []
        left = 0
        for row in index[["file_id", "relpath", "ext", "bytes"]].itertuples(index=False):
            existing = sweep.status(target, cached_name(row.file_id, row.ext))
            if existing is exec_folders.NOT_READ:
                left += 1
                continue  # not read: neither fetched nor replaced, for a later cache
            if existing and stat.S_ISREG(existing.st_mode) and existing.st_size == int(row.bytes):
                continue
            todo.append(row)
        check_sizes(todo)
        needed = sum(int(r.bytes) for r in todo)
        check_room(user_key, needed, caching=dataset["id"])
        ceiling = file_cap_bytes()
        done_bytes = 0
        try:
            for count, row in enumerate(todo, start=1):
                if cancelled is not None and cancelled():
                    raise Cancelled()
                name = cached_name(row.file_id, row.ext)
                part = name + ".part"
                # Made before the fetch: when another cache writes it, it stays theirs.
                handle = _open_part(target, part, row.relpath)
                landed = False
                try:
                    with handle:
                        provider.stream(
                            row.relpath,
                            handle.write,
                            max_bytes=int(row.bytes) + 1024 * 1024,
                            ceiling=ceiling,
                        )
                    land(functools.partial(target.rename_entry, part, target, name), user_key, dataset["id"],
                         int(row.bytes))
                    landed = True
                finally:
                    if not landed:
                        sweep.removed(target, part)
                done_bytes += int(row.bytes)
                if items is not None:
                    items(count, len(todo))
                if progress is not None:
                    progress(done_bytes, needed)
        finally:
            # What landed is read even when the cache stops partway.
            _read_cached_details(user_key, dataset, describe)
    if left:
        files = "1 file" if left == 1 else f"{left:,} files"
        raise FolderNotOpenedNow(
            f"These files cannot all be cached now: {files} could not be read and stayed as found; "
            f"the others are on this machine"
        )
    return {"cached": len(todo), "bytes": done_bytes, "total": len(index)}


# ── the caches running in this process ─────────────────────────────────────


class CacheRunning(DiscoveryError):
    """A cache of this collection runs already for this account."""

    status = 409


@dataclass
class _Cache:
    #: The job that runs it.
    owner: str


_caches: dict[tuple[str, str], _Cache] = {}
_caches_lock = threading.Lock()


def claim(user_key: str, dataset_id: str, start: Callable[[], str]) -> tuple[str, bool]:
    """Make one cache the only one of *dataset_id* running for *user_key*.

    With none running, ``start()`` makes it (a job, say) and names its owner,
    and this returns ``(owner, True)``. With one running, ``start`` is not
    called, and this returns ``(that cache's owner, False)``. Both under one
    lock, so two requests at once start one cache.
    """
    key = (user_key, dataset_id)
    with _caches_lock:
        held = _caches.get(key)
        if held is not None:
            return held.owner, False
        owner = start()
        _caches[key] = _Cache(owner)
        return owner, True


def release(user_key: str, dataset_id: str, owner: str) -> None:
    """The cache *owner* of *dataset_id* has ended."""
    key = (user_key, dataset_id)
    with _caches_lock:
        held = _caches.get(key)
        if held is not None and held.owner == owner:
            del _caches[key]


def running_cache(user_key: str, dataset_id: str) -> str | None:
    """The owner of the cache of *dataset_id* running for *user_key*, if one is."""
    with _caches_lock:
        held = _caches.get((user_key, dataset_id))
        return held.owner if held is not None else None


def reset_running() -> None:
    """Forget every running cache. Process state, cleared between tests as
    the rate limiter's is."""
    with _caches_lock:
        _caches.clear()


@contextmanager
def writing(user_key: str, dataset_id: str):
    """Be the one writer of collection *dataset_id*'s files in *user_key*'s
    media cache, across threads and backend processes: a cache of it, or an
    owner's Apply that copies an editor's cached files of it in.

    :func:`claim` keeps one cache of it running in this process, and each
    process has its own claims: a cache another process ran would drop this
    one's half-fetched files (:func:`_drop_parts`) and fetch every file again.
    So a writer holds this lock while it writes, and one in another process
    waits for it, then finds the files cached and fetches none of them again.

    The room a writer holds (:func:`check_room` with *caching*) lasts while it
    holds this lock, and what it did not land goes back when it ends.
    """
    with exclusive_lock(
        media_dirs.cache_lock(user_key, dataset_id), namespace="collection-cache", key=f"{user_key}/{dataset_id}",
    ):
        try:
            yield
        finally:
            _give_back(user_key, dataset_id)


@contextmanager
def room_for(user_key: str, needed: int):
    """Hold *needed* bytes of *user_key*'s media cache for files that land in
    it before their collection is in the Data Catalog (a service's images), as
    a cache holds what it has still to fetch: refused past the cap
    (:func:`check_room`), and held until they land (:func:`land`) or the add
    ends. Yields the key :func:`land` takes them off.

    The room is held by a lock file of the add's own, as a collection's is
    (:func:`writing`), which goes when the add ends: nothing else takes it.
    """
    key = f"adding-{uuid.uuid4().hex}"
    lock = media_dirs.cache_lock(user_key, key)
    try:
        with interprocess_lock(lock):
            try:
                check_room(user_key, needed, caching=key)
                yield key
            finally:
                _give_back(user_key, key)
    finally:
        lock.unlink(missing_ok=True)


def land(put: Callable[[], None], user_key: str, key: str, size: int) -> None:
    """Put a file in place with *put*, a rename in the folder it lands in,
    and take its *size* off what the cache or add *key* holds, in the same
    step and in every process's count: :func:`check_room` never counts it
    twice."""
    with _room_held(user_key):
        put()
        reserved = _read_room(user_key)
        if key in reserved:
            reserved[key] = max(0, reserved[key] - size)
            _keep(user_key, reserved)


# ── the room an account's caches and adds hold, in every process ───────────


def _room_held(user_key: str):
    """Hold *user_key*'s room, across threads and backend processes, while it
    is read and written."""
    _room, lock = media_dirs.room_files(user_key)
    return exclusive_lock(lock, namespace="media-room", key=user_key)


def _read_room(user_key: str) -> dict[str, int]:
    """What the account's room file holds, by key. The room is held."""
    path, _lock = media_dirs.room_files(user_key)
    try:
        room = json.loads(path.read_text(encoding="utf-8"))
        return {str(key): int(size) for key, size in room.items()}
    except (OSError, ValueError, TypeError, AttributeError):  # none, or not one Curio wrote
        return {}


def _reserved(user_key: str) -> dict[str, int]:
    """What *user_key*'s running caches and adds, in every process, have still
    to land, by key. The room is held. A cache or an add holds its room only
    while its lock is held, and a process's locks go when it ends, so the room
    of one whose process died is free again."""
    return {key: size for key, size in _read_room(user_key).items() if _running(user_key, key)}


def _running(user_key: str, key: str) -> bool:
    """Whether the cache or add *key* holds its lock (:func:`writing`,
    :func:`room_for`): in another process, or on another thread here."""
    try:
        lock = media_dirs.cache_lock(user_key, key)
    except PathTraversalError:  # no key Curio wrote: nothing holds it
        return False
    return is_held(lock)


def _keep(user_key: str, reserved: dict[str, int]) -> None:
    """Write *reserved* as the account's room, whole: a reader sees the old
    room or this one. The room is held."""
    path, _lock = media_dirs.room_files(user_key)
    part = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        part.write_text(json.dumps(reserved, sort_keys=True), encoding="utf-8")
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def _give_back(user_key: str, key: str) -> None:
    """The cache or add *key* has ended: what it did not land holds no room.
    Called holding its lock, so no later cache of the key has taken room yet."""
    with _room_held(user_key):
        reserved = _read_room(user_key)
        if reserved.pop(key, None) is not None:
            _keep(user_key, reserved)


def _drop_parts(sweep, folder) -> None:
    """Remove what a cache that never ended left half fetched in the
    collection's folder *folder*, open by descriptor, through *sweep*
    (``exec_folders.Sweep``): the folder read one entry at a time, then each
    such file removed by its name. What it cannot list or remove counts in
    *sweep*. Called holding the collection's claim and its lock, so no cache
    in any process is writing one."""
    parts = [entry.name for entry in sweep.listed(folder) if entry.name.endswith(".part")]
    for name in parts:
        sweep.removed(folder, name)


def _open_part(folder, name: str, relpath: str):
    """A new file *name* in the collection's folder *folder* for one fetch,
    the node's before a byte is written: never one another cache writes,
    even in another process, since it must not exist yet."""
    try:
        fd = folder.create(name)
    except FileExistsError:
        raise CacheRunning(f"another cache is writing {relpath}") from None
    return os.fdopen(fd, "wb")


# ── what a cached file says about itself ───────────────────────────────────

#: The kinds a bucket's index lists by path and size alone
#: (``index_collection.build_rows``): their details are read once cached.
READ_ONCE_CACHED = ("video", "audio")

#: The index columns a cache reads, as far as the index has them.
_READ = ("file_id", "relpath", "ext", "bytes", "kind", "duration_s", "probe_error")


def details_index(user_key: str, dataset: dict[str, Any]) -> Path | None:
    """The index a cache of *dataset* writes what it reads of the cached files
    into: *dataset*'s own, at its ``path``, unless that is in the shared Data
    Catalog (``datasets/``, or ``CURIO_CATALOG_ROOT``), which every account
    reads and a pip install keeps in Curio's own package. For a collection the
    catalog holds, it is the account's copy of it, the one Add to project
    makes in its store; with no copy, there is none, and the catalog's index
    keeps the details its build committed."""
    from utk_curio.backend.app.datasets.infrastructure.storage import (
        DatasetIdError,
        catalog_root,
        dataset_dir,
        user_datasets_dir,
    )

    index = Path(dataset["path"])
    resolved = index.resolve()
    # The account's own, wherever the catalog's folder is.
    if is_within(resolved, user_datasets_dir(user_key).resolve()):
        return index
    try:
        within = resolved.relative_to(catalog_root().resolve())
    except ValueError:
        return index
    try:
        copy = dataset_dir(user_key, within.parts[0]).joinpath(*within.parts[1:])
    except (DatasetIdError, PathTraversalError, IndexError):  # no folder of the catalog's
        return None
    return copy if copy.is_file() else None


def _read_cached_details(user_key: str, dataset: dict[str, Any], describe=None) -> None:
    """Read the details of the cached videos and recordings that the index a
    cache writes (:func:`details_index`) lacks, those an earlier cache copied
    among them, and write them into it. Each cached file that is whole, a
    regular file of the collection's folder looked up by descriptor without
    following a link through a sweep (:func:`_whole`), is read by the read
    ``collection.probe``, a batch at a time, from the file the read takes
    open (``index_collection.described``); one that is not there, not whole,
    not looked up or not opened so is left for a later cache, and the others
    are read
    (``test_the_details_of_the_other_cached_files_are_read_while_one_cannot_be_looked_up``).
    A file whose read ended
    without a result, stopped or failed, says why in its row's
    ``probe_error``, with isolation on as with it off
    (``reads.ended_without_a_result``, ``test_media_reads.py``'s
    ``test_a_cached_file_whose_read_ends_without_a_result_says_why``); one
    whose read could not be made now (``reads.not_made_now``), not started
    or not confined, or its file or its result not opened now, is left for
    a later cache too. Each
    read is made for *user_key*'s account, the hosted guests' for the shared
    guest account's cache (``exec_collections.read_account``).
    *describe* then gets the collection as written and what its block says
    of its files, as indexing a folder counts it
    (``index_collection.collection_block``)."""
    import logging

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.backend.app.discovery.application.exec_collections import read_account
    from utk_curio.sandbox.isolation import exec_folders

    try:
        into = details_index(user_key, dataset)
        if into is None:
            return
        sweep = exec_folders.Sweep()
        folder = sweep.opened(media_dirs.media_folder, user_key, "objects", dataset["id"])
        if not folder:
            return  # no cached files, or their folder is not read: left for a later cache
        with folder:
            rows = [row for row in _unread(_index_columns(into, _READ)) if _whole(sweep, folder, row)]
        found = {}
        account = read_account(user_key)
        for start in range(0, len(rows), index_collection.PROBE_BATCH):
            batch = rows[start:start + index_collection.PROBE_BATCH]
            described = index_collection.described(
                [_held_cached(user_key, dataset["id"], row) for row in batch],
                [row.kind for row in batch], sizes=[int(row.bytes) for row in batch], account=account,
            )
            for row, details in zip(batch, described):
                if reads.ended_without_a_result(details):
                    details = {"probe_error": f"its details could not be read: {details}"[:200]}
                if isinstance(details, dict):
                    found[row.file_id] = details
        record_details(str(into), found)
        if found and describe is not None:
            written = dict(dataset, path=str(into))
            describe(written, _block_fields(written))
    except Exception:  # noqa: BLE001 - the files are cached either way
        logging.getLogger(__name__).warning(
            "Could not record the details of %s's cached files", dataset.get("id"), exc_info=True
        )


def _whole(sweep, folder, row) -> bool:
    """Whether the cached file of *row* is in the collection's folder
    *folder*, open by descriptor, as a regular file of the row's size,
    looked up by *sweep* without following a link
    (``exec_folders.Sweep.status``): not when it is not there, or cannot be
    looked up."""
    status = sweep.status(folder, cached_name(row.file_id, row.ext))
    return bool(status) and stat.S_ISREG(status.st_mode) and status.st_size == int(row.bytes)


def _held_cached(user_key: str, dataset_id: str, row):
    """The cached file of *row*, as the read that describes it takes it open
    (``media_dirs.media_file_beneath``): reached by descriptor, following no
    link."""
    from utk_curio.backend.app import reads

    name = cached_name(row.file_id, row.ext)
    return reads.held_file(*media_dirs.media_file_beneath(user_key, "objects", dataset_id, name))


def _index_columns(path, columns):
    """The columns of *columns* a collection's index at *path* has."""
    import pandas as pd
    import pyarrow.parquet as pq

    names = set(pq.read_schema(path).names)
    return pd.read_parquet(path, columns=[c for c in columns if c in names])


def _block_fields(dataset: dict[str, Any]) -> dict[str, Any]:
    """``probeErrors``, and for recordings ``totalSeconds``, from the index as it is now."""
    index = _index_columns(dataset["path"], ("duration_s", "probe_error"))
    fields: dict[str, Any] = {}
    if "probe_error" in index.columns:
        fields["probeErrors"] = int(index["probe_error"].notna().sum())
    kind = (dataset.get("collection") or {}).get("kind")
    if kind == "audio" and "duration_s" in index.columns and index["duration_s"].notna().any():
        fields["totalSeconds"] = round(float(index["duration_s"].fillna(0).sum()), 3)
    return fields


def _unread(index) -> list:
    """The rows of videos and recordings whose details the index has not read."""
    if "kind" not in index.columns:
        return []
    wanted = index["kind"].isin(READ_ONCE_CACHED)
    for column in ("duration_s", "probe_error"):
        if column in index.columns:
            wanted &= index[column].isna()
    return list(index.loc[wanted, ["file_id", "ext", "kind", "bytes"]].itertuples(index=False))


def record_details(index_path: str, details: dict[str, dict[str, Any]]) -> None:
    """Write *details* (``{file_id: what probing its file found}``) into a
    collection's index, filling only what the index lacks: a time a file's
    path or a metadata table gave stays. New columns go before ``bytes``, as
    an index of a folder has them. The file is replaced whole, with its mode,
    so a reader sees the old index or the new one: as GeoParquet when it was
    one, read and written as a table, its geometry the bytes it held and its
    ``geo`` key as it was written."""
    if not details:
        return
    import pandas as pd
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.discovery.application.index_collection import TRAILING_COLUMNS

    path = Path(index_path)
    geo = (pq.read_schema(path).metadata or {}).get(b"geo")
    frame = pd.read_parquet(path)
    found = pd.DataFrame.from_dict(details, orient="index")
    added = []
    for column in found.columns:
        values = frame["file_id"].map(found[column])
        if column in frame.columns:
            frame[column] = frame[column].where(frame[column].notna(), values)
        else:
            frame[column] = values
            added.append(column)
    if added:
        last = [c for c in (*TRAILING_COLUMNS, "geometry") if c in frame.columns]
        frame = frame[[c for c in frame.columns if c not in last] + last]
    part = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
    try:
        if geo is not None:
            table = pa.Table.from_pandas(frame, preserve_index=None)
            pq.write_table(table.replace_schema_metadata({**(table.schema.metadata or {}), b"geo": geo}), part)
        else:
            frame.to_parquet(part, index=False)
        shutil.copymode(path, part)
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)
