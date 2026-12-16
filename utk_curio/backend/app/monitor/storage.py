"""Disk usage across the state tree, as aggregates, from a cached walk.

Public route, so the same rule as ``stats.py`` applies: counts and
distributions, never a per-user row. The per-store sizes this module computes
are reduced to a histogram before they leave ``snapshot()``, and the directory
names they came from (which are user ids) never leave this module's locals.

DELIBERATELY NOT SHIPPING A SORTED SIZE VECTOR. A list like
``[640MB, 120MB, 11MB]`` is a per-user row with the label filed off: anyone who
can obtain any other ordering of the same users can line the two up. Buckets
give the chart everything it needs and carry no per-store identity. If a future
change "just needs the raw sizes for a better chart", it does not.

THE CACHE. A walk over a large state tree is the one expensive thing on this
page, and the page polls. The result is held for ``TTL_SECONDS`` and recomputed
under the lock, so a burst of pollers produces exactly one walk and the rest
wait for it rather than starting their own. With the frontend polling this
route every 60s, the walk runs at most once a minute no matter how many
browsers are open.
"""

from __future__ import annotations

import shutil
import stat
import threading
import time
from pathlib import Path

TTL_SECONDS = 60

# A public endpoint must not be turned into a denial of service by a
# pathological tree. Hitting this sets ``truncated`` rather than failing, so
# the page still reports what it managed to measure; so does a folder or a
# file the walk cannot read (``_measure``).
MAX_ENTRIES = 200_000

# Upper bounds for the store-size histogram, in bytes; the final None is the
# overflow bin. Fixed so the axis is stable between polls.
SIZE_BUCKETS = (1_048_576, 10_485_760, 104_857_600, 1_073_741_824,
                10_737_418_240, None)

# The only four area names that can appear in the payload.
AREAS = ("users", "data", "exec-overlays", "exec-scratch")

_LOCK = threading.Lock()
_cache: dict = {"value": None, "at": 0.0}


def snapshot() -> dict:
    """The cached walk, recomputing it when stale."""
    now = time.monotonic()
    with _LOCK:
        cached = _cache.get("value")
        age = now - _cache.get("at", 0.0)
        if cached is not None and age < TTL_SECONDS:
            return _with_age(cached, age)

        value = _walk_everything()
        _cache["value"] = value
        _cache["at"] = time.monotonic()
        return _with_age(value, 0.0)


def reset() -> None:
    """Drop the cache. For tests only."""
    with _LOCK:
        _cache["value"] = None
        _cache["at"] = 0.0


def _with_age(value: dict, age: float) -> dict:
    out = dict(value)
    out["ageSeconds"] = int(age)
    out["ttlSeconds"] = TTL_SECONDS
    return out


def _roots() -> dict:
    """Where each area lives, resolved the way the rest of the tree resolves it.

    Never hardcodes ``.curio``: the state folder (``CURIO_STATE_DIR``) holds
    the stores, and the shared data folder, which the launch can move apart
    from it, is read as the rest of the backend reads it
    (``backend_runtime.shared_data_dir``, from the launch folder), with
    ``exec-scratch`` and the accounts' node libraries beside it
    (``backend_runtime.node_overlays_dir``).
    """
    from utk_curio.backend.app.common import user_storage
    from utk_curio.backend.app.packages.infrastructure import backend_runtime
    from utk_curio.sandbox.isolation import exec_folders

    root = user_storage.curio_root()
    shared_data = backend_runtime.shared_data_dir()
    return {
        "users": root / "users",
        "data": shared_data,
        "exec-overlays": backend_runtime.node_overlays_dir(),
        "exec-scratch": Path(exec_folders.scratch_base(shared_data)),
    }


def _walk_everything() -> dict:
    from utk_curio.sandbox.isolation.exec_folders import Sweep

    started = time.perf_counter()
    budget = [MAX_ENTRIES]
    # Every open, listing and status of the walk goes through one sweep,
    # which counts what it could not read.
    sweep = Sweep()
    truncated = False
    breakdown = []

    roots = _roots()
    # One file can have several names: a saved output is the store's file
    # linked into its owner's Data Catalog. It counts once, in the first area
    # walked that holds it, users first.
    seen: set = set()
    for area in AREAS:
        total, files, hit_cap = _measure(roots[area], budget, seen, account=_account_of(area), sweep=sweep)
        truncated = truncated or hit_cap
        breakdown.append({"area": area, "bytes": total, "files": files})

    store_sizes, stores_capped = _user_store_sizes(roots["users"], budget, sweep)
    truncated = truncated or stores_capped

    return {
        "computedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "walkMs": int((time.perf_counter() - started) * 1000),
        "truncated": truncated or sweep.unread[0] > 0,
        "userStores": _summarise_stores(store_sizes),
        "breakdown": breakdown,
        "disk": _disk(roots["users"]),
    }


def _account_of(area: str):
    """The execution account the way to *area* must be closed to: node code
    writes in ``exec-scratch``, so it is walked to as every reach of the
    folders node code writes is (``exec_folders.open_base``)."""
    from utk_curio.sandbox.isolation import exec_folders

    return exec_folders.confined_uid() if area == "exec-scratch" else None


def _measure(path: Path, budget: list, seen: set | None = None, *, account=None, sweep) -> tuple:
    """(bytes, files, hit_cap) for one tree, opened from *path* and walked by
    descriptor without following a link, through *sweep*
    (``exec_folders.Sweep``, ``Sweep.walked``), *account* as for
    ``exec_folders.open_base``. A missing area is normal (no exec-overlays
    without isolation), and a folder that cannot be read is skipped: neither
    fails the response. The area or a folder in it that cannot be opened or
    listed, and a file in it whose details cannot be read, for another
    reason than that it is not there or is not one a walk takes (a link,
    another filesystem), each count one in *sweep*: the response then says
    its measurement is truncated, as it does past :data:`MAX_ENTRIES`
    (``test_a_folder_or_a_file_the_walk_cannot_read_marks_the_measurement_truncated``).

    A file with more than one name (a hard link) counts once: *seen* holds the
    ``(device, inode)`` of each such file already counted, here or in a tree
    walked before with the same set.
    """
    from utk_curio.sandbox.isolation import exec_folders

    base = sweep.opened(exec_folders.open_base, path, account=account)
    if not base:
        return 0, 0, False  # not there, not one a walk takes, or not opened, which the sweep counts
    with base:
        return _measure_folder(base, budget, seen, sweep)


def _measure_folder(folder, budget: list, seen: set | None, sweep) -> tuple:
    """:func:`_measure` of the folder *folder*, open by descriptor."""
    seen = set() if seen is None else seen
    total = 0
    files = 0
    for _names, status in sweep.walked(folder, budget=budget):
        # Regular files only, read without following a link, so a link into
        # a shared tree is not counted as a copy of it.
        if not stat.S_ISREG(status.st_mode):
            continue
        if status.st_nlink > 1:
            name = (status.st_dev, status.st_ino)
            if name in seen:
                continue
            seen.add(name)
        total += status.st_size
        files += 1
    return total, files, budget[0] < 0


def _user_store_sizes(users_root: Path, budget: list, sweep) -> tuple:
    """One size per store directory, each walked by descriptor as the folder
    of stores is read, one entry at a time, through *sweep*
    (``exec_folders.Sweep``), as :func:`_measure` walks. The NAMES stay in
    this function. The folder of stores, or a store, that cannot be opened
    or listed, and what a store's walk cannot read, each count one in
    *sweep*; a store that cannot be opened counts as empty, and a folder of
    stores whose listing stops adds the stores it listed before."""
    from utk_curio.sandbox.isolation import exec_folders

    sizes = []
    users = sweep.opened(exec_folders.open_base, users_root)
    if not users:
        return [], False  # no stores, or their folder is not opened, which the sweep counts
    with users:
        for name in sweep.folder_names(users):
            before = sweep.unread[0]
            store = sweep.reached(users, [name])
            if not store:
                if store is exec_folders.GONE or sweep.unread[0] != before:
                    sizes.append(0)  # gone since it was listed, or not opened: counts as empty
                continue  # else no longer a folder there
            with store:
                # Each store counts each of its own files once.
                sizes.append(_measure_folder(store, budget, set(), sweep)[0])
    return sizes, budget[0] < 0


def _summarise_stores(sizes: list) -> dict:
    ordered = sorted(sizes)
    buckets = []
    for index, bound in enumerate(SIZE_BUCKETS):
        lower = SIZE_BUCKETS[index - 1] if index else 0
        if bound is None:
            count = sum(1 for size in ordered if size > SIZE_BUCKETS[-2])
        else:
            count = sum(1 for size in ordered if lower < size <= bound)
        buckets.append({"leBytes": bound, "count": count})
    return {
        "count": len(ordered),
        "totalBytes": sum(ordered),
        "largestBytes": ordered[-1] if ordered else 0,
        "medianBytes": ordered[len(ordered) // 2] if ordered else 0,
        "buckets": buckets,
    }


def _disk(path: Path) -> dict:
    try:
        usage = shutil.disk_usage(str(path if path.exists() else path.parent))
        return {"totalBytes": int(usage.total), "freeBytes": int(usage.free)}
    except Exception:  # noqa: BLE001
        return {"totalBytes": None, "freeBytes": None}
