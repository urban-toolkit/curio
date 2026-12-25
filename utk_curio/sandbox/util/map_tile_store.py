"""The folders map tiles are kept in, one for each source, in the store's
``map-tiles/``.

A source is what a map draws the tiles of (``util/map_tile_source.py``). Its
folder is named for its key, a digest of what it was opened from
(:func:`key_of`), by which a request names it. Only the sandbox server writes
there (``app/map_tiles.py``): a file a read made is copied in, never moved, and
a read is handed the files it needs by link. Node code reaches none of it, as
nothing of the store it lies in (``isolation/hardening.py``).

A source's folder holds:

- ``record.json``: what it was opened from, the account that opens its files,
  and what its opening answers, in the format that ``map_tile_source.FORMAT``
  numbers. It never changes;
- ``source.json``: its description, which the reads are handed;
- ``overviews.tif``: the levels made for it, when it needs some: without them
  it is not ready (:meth:`MapTileStore.is_ready`). Those of a copied raster are
  a second name of the ones made for the raster it was copied from;
- ``tiles/``: a file for each block of its tiles that was read, those with
  nothing in them too;
- ``failed/``: why the source, or a block of it, cannot be read;
- ``used``: a file whose time is when it was last asked for.

It goes when its files do, or once nobody asked for it for :data:`UNUSED_DAYS`
(:meth:`MapTileStore.sweep`). Its tiles, then its levels, go before that when
the folders hold more than they may (:func:`most_bytes`), those of the sources
asked for longest ago first: the levels are made again at its next request.
``test_map_tile_store.py`` holds what goes and what stays.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shutil
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path

from utk_curio.common import map_tiles
from utk_curio.sandbox.util import map_tile_source as sources

#: The folder of the sources' folders, in the shared data folder.
FOLDER = "map-tiles"

RECORD, SOURCE, OVERVIEWS, USED = "record.json", "source.json", "overviews.tif", "used"
TILES, FAILED = "tiles", "failed"

#: What the folders may hold together, in gigabytes (``curio.py
#: --map-tiles-max-gb``).
ENV_CAP = "CURIO_MAP_TILES_MAX_GB"
DEFAULT_CAP_GB = 10

#: How many days a source nobody asks for is kept.
UNUSED_DAYS = 7

#: The mode of a file a read is handed: the link shares it, and a read runs as
#: an account of its own.
_FILE_MODE = 0o644

#: How a file of a block of tiles starts: how many bytes each of its tiles
#: takes, row by row, none for one with nothing in it. The tiles follow.
_SIZES = struct.Struct(f"<{map_tiles.BLOCK ** 2}I")

_KEY = re.compile(r"\A[0-9a-f]{64}\Z")
_A_KEY_IN_TEXT = re.compile(r"[0-9a-f]{64}")


def key_of(*facts) -> str:
    """The key of the source opened from *facts*, plain JSON: their digest."""
    return hashlib.sha256(json.dumps([sources.FORMAT, *facts], sort_keys=True).encode("utf-8")).hexdigest()


def without_keys(text: str) -> str:
    """*text* for a log line, with no source's key in it."""
    return _A_KEY_IN_TEXT.sub("<a source>", text)


def most_bytes() -> int:
    """What the sources' folders may hold together, in bytes, read at each
    call."""
    try:
        return int(max(float(os.environ.get(ENV_CAP) or DEFAULT_CAP_GB), 0.0) * 1024 ** 3)
    except (ValueError, OverflowError):
        return DEFAULT_CAP_GB * 1024 ** 3


class MapTileStore:
    """The sources' folders in *folder*, which the first source kept makes."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self._lock = threading.RLock()
        #: What each source's tiles and levels take, by its key (:meth:`_held`).
        self._sizes = None

    # -- a source ---------------------------------------------------------------

    def at(self, key: str, name: str) -> Path:
        """The path of the file *name* of the source *key*."""
        if not _KEY.match(key):
            raise ValueError("not a source's key")
        return self.folder / key / name

    def record(self, key):
        """The record of the source *key*, or None when there is none, or one
        kept in another format than ``map_tile_source.FORMAT``: for a text that
        is no key too, of which no path is made."""
        if not isinstance(key, str) or not _KEY.match(key):
            return None
        kept = _json_in(self.at(key, RECORD))
        if kept is None or kept.pop("format", None) != sources.FORMAT:
            return None
        return kept

    def source(self, key):
        """The description of the source *key*, or None when there is none."""
        return _json_in(self.at(key, SOURCE))

    def keep(self, key, record, source, *, levels=None) -> dict:
        """Make the folder of the source *key*, whole at once, with its *record*
        and its description *source*, unless there is one. Returns the record
        of the one there. *levels* is the file of the levels made for another
        source of the same cells: this one is ready with a second name of it."""
        from utk_curio.sandbox.util.staging import _link_or_copy

        kept = self.record(key)
        if kept is not None:
            return kept
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        made = Path(tempfile.mkdtemp(prefix=".new-", dir=self.folder))
        broken = None
        try:
            _write(made / SOURCE, source)
            _write(made / RECORD, {**record, "format": sources.FORMAT})
            if levels is not None:
                _link_or_copy(levels, made / OVERVIEWS)
            (made / USED).touch()
            with self._lock:
                kept = self.record(key)
                if kept is None:
                    # One whose record does not read, as a full disk leaves it.
                    broken = self._take_away(key)
                    os.rename(made, self.folder / key)
                    if levels is not None:
                        self._held().setdefault(key, {})[OVERVIEWS] = _size(self.at(key, OVERVIEWS))
                    kept = record
            return kept
        finally:
            _delete(made)
            _delete(broken)

    def is_ready(self, key, record) -> bool:
        """Whether the tiles of the source *key*, of the record *record*, can be
        read now: once its levels are made, when it needs some."""
        return not record["needsLevels"] or self.at(key, OVERVIEWS).is_file()

    def keep_levels(self, key, handle, source) -> None:
        """Keep the levels made for the source *key*, copied from the open file
        *handle*, with its description, *source*, which now has them. Raises
        ``FileNotFoundError`` when the source went meanwhile. One build of a
        source runs at a time (``MapTilePlaces.build``), so its copy has one
        name, and one that a stopped server left is written over."""
        copy = self.at(key, f".{OVERVIEWS}")
        try:
            with open(copy, "wb") as out:
                shutil.copyfileobj(handle, out, 1 << 20)
                out.flush()
                os.fsync(out.fileno())
                size = out.tell()
            os.chmod(copy, _FILE_MODE)
            with self._lock:
                held = self._held()
                _write(self.at(key, SOURCE), source)
                os.replace(copy, self.at(key, OVERVIEWS))
                held.setdefault(key, {})[OVERVIEWS] = size
        finally:
            copy.unlink(missing_ok=True)

    def asked_for(self, key) -> None:
        """Note that somebody asked for the source *key* now."""
        with contextlib.suppress(FileNotFoundError):
            os.utime(self.at(key, USED))

    def last_asked_for(self, key) -> float:
        """When somebody last asked for the source *key*, 0 when its folder does
        not say."""
        try:
            return self.at(key, USED).stat().st_mtime
        except OSError:
            return 0.0

    def remove(self, key) -> bool:
        """Remove the source *key*, and return whether it was there."""
        with self._lock:
            gone = self._take_away(key)
        _delete(gone)
        return gone is not None

    def _take_away(self, key):
        """Take the folder of the source *key* aside, the lock held, and what it
        took out of the count (:meth:`_aside`)."""
        if self._sizes is not None:
            self._sizes.pop(key, None)
        return self._aside(self.folder / key)

    # -- why one cannot be read -----------------------------------------------

    def fail(self, key, message, *, status=422, block=None, lapses=None) -> None:
        """Note that the source *key* cannot be read, or its *block* (``z, x,
        y`` of its north-west tile), and is answered *status* with *message*:
        until it goes, or for *lapses* seconds."""
        until = None if lapses is None else time.time() + lapses
        with contextlib.suppress(FileNotFoundError):  # it went meanwhile
            with contextlib.suppress(FileExistsError):
                os.mkdir(self.at(key, FAILED), 0o700)
            _write(self._failed(key, block), {"status": status, "message": message, "until": until})

    def failure(self, key, block=None):
        """``(status, message)`` of the source *key*, or of its *block*, when it
        cannot be read (:meth:`fail`), else None."""
        failed = _json_in(self._failed(key, block))
        if failed is None or (failed["until"] is not None and time.time() >= failed["until"]):
            return None
        return failed["status"], failed["message"]

    def _failed(self, key, block) -> Path:
        return self.at(key, FAILED) / ("source" if block is None else _named(block))

    # -- its tiles --------------------------------------------------------------

    def block(self, key, block):
        """The tiles kept of the *block* of the source *key*, row by row, each
        its picture's bytes, none for one with nothing in it; None when they are
        not kept whole."""
        try:
            held = (self.at(key, TILES) / _named(block)).read_bytes()
            sizes = _SIZES.unpack_from(held)
        except (FileNotFoundError, NotADirectoryError, struct.error):
            return None
        tiles, start = [], _SIZES.size
        for size in sizes:
            tiles.append(held[start:start + size])
            start += size
        return tiles if start == len(held) else None

    def keep_block(self, key, block, tiles) -> None:
        """Keep the *tiles* of the *block* of the source *key*, as :meth:`block`
        gives them. A source that went meanwhile keeps none."""
        folder, name = self.at(key, TILES), _named(block)
        copy = folder / f".{name}-{secrets.token_hex(4)}"
        body = _SIZES.pack(*map(len, tiles)) + b"".join(tiles)
        with contextlib.suppress(FileNotFoundError):
            with contextlib.suppress(FileExistsError):
                os.mkdir(folder, 0o700)
            try:
                copy.write_bytes(body)
                with self._lock:
                    held, before = self._held(), _size(folder / name)
                    os.replace(copy, folder / name)
                    parts = held.setdefault(key, {})
                    parts[TILES] = parts.get(TILES, 0) + len(body) - before
            finally:
                copy.unlink(missing_ok=True)

    # -- what they take, and what goes ------------------------------------------

    def keep_within(self, most: int, serving) -> None:
        """Have the folders hold *most* bytes of tiles and levels at most. What
        goes first is the tiles, then the levels, of the source asked for
        longest ago, and so on to the latest: of *serving*, the one in hand,
        only the tiles go, and last."""
        going = []
        with self._lock:
            held = self._held()
            over = sum(size for parts in held.values() for size in parts.values()) - most
            if over <= 0:
                return
            for key in sorted((key for key in held if key != serving), key=self.last_asked_for):
                for part in (TILES, OVERVIEWS):
                    if over > 0:
                        over -= self._drop(key, part, going)
            if over > 0 and serving in held:
                self._drop(serving, TILES, going)
        for path in going:
            _delete(path)

    def _drop(self, key, part, going) -> int:
        """Take the tiles or the levels of the source *key* away, the lock held,
        adding them to *going*, and return the bytes they took."""
        size = self._held()[key].pop(part, 0)
        if size:
            going.append(self._aside(self.at(key, part)))
        return size

    def _held(self) -> dict:
        """What the tiles and the levels of each source take, in bytes, the lock
        held: read from the disk once, and kept from then on."""
        if self._sizes is None:
            self._sizes = {
                key: {TILES: _size_within(self.at(key, TILES)), OVERVIEWS: _size(self.at(key, OVERVIEWS))}
                for key in self.keys()
            }
        return self._sizes

    def keys(self) -> list:
        """The key of each source there is."""
        return [name for name in self._names() if _KEY.match(name)]

    def sweep(self, gone, now=None) -> int:
        """Remove each source that nobody asked for in :data:`UNUSED_DAYS`, or
        whose files are *gone*, a function of its key and its record, and return
        how many went. What a server that stopped left half made or half
        deleted goes too."""
        now = time.time() if now is None else now
        went = 0
        for name in self._names():
            if not _KEY.match(name):
                if now - _changed_at(self.folder / name) > 3600:
                    _delete(self.folder / name)
                continue
            try:
                record = self.record(name)
                if record is None or now - self.last_asked_for(name) > UNUSED_DAYS * 86400 or gone(name, record):
                    went += self.remove(name)
            except OSError as exc:  # the next sweep tries again, and this one goes on
                print(f"[map tiles] a source could not be swept: {exc.strerror}", file=sys.__stderr__, flush=True)
        return went

    def _names(self) -> list:
        try:
            return sorted(os.listdir(self.folder))
        except (FileNotFoundError, NotADirectoryError):
            return []

    def _aside(self, path):
        """Take *path*, a source's folder or a part of one, away from every
        reader at once, and return where it is now, for its caller to delete;
        None when it is not there."""
        aside = self.folder / f".gone-{secrets.token_hex(8)}"
        try:
            os.rename(path, aside)
        except FileNotFoundError:
            return None
        return aside


def _named(block) -> str:
    return "-".join(map(str, block))


def _json_in(path):
    """The object the file *path* holds as JSON, None when it is not there or
    does not read as one. Any other error of its open is raised: it says nothing
    of the source."""
    try:
        with open(path, encoding="utf-8") as handle:
            held = json.load(handle)
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return None
    return held if isinstance(held, dict) else None


def _write(path, value) -> None:
    """Write *value* as the JSON file *path*, whole at once."""
    copy = path.with_name(f".{path.name}-{secrets.token_hex(4)}")
    try:
        with open(copy, "x", encoding="utf-8") as handle:
            json.dump(value, handle, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(copy, _FILE_MODE)
        os.replace(copy, path)
    finally:
        copy.unlink(missing_ok=True)


def _size(path) -> int:
    try:
        return os.stat(path).st_size
    except OSError:
        return 0


def _size_within(folder) -> int:
    try:
        with os.scandir(folder) as entries:
            return sum(
                entry.stat(follow_symlinks=False).st_size for entry in entries if not entry.name.startswith(".")
            )
    except OSError:
        return 0


def _changed_at(path) -> float:
    try:
        return os.stat(path, follow_symlinks=False).st_mtime
    except OSError:
        return 0.0


def _delete(path) -> None:
    """Delete *path*, a folder or a file taken aside, or nothing for None. What
    cannot go now is left to the next sweep."""
    if path is None:
        return
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        with contextlib.suppress(OSError):
            os.unlink(path)
