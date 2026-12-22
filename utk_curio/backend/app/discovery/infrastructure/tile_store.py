"""Every map tile this Curio has fetched, kept once for all its accounts.

One file a tile, ``<state>/source-tiles/<digest>/<2f>/<file id>.<jpg|png>``:
*digest* stands for the service and the request the tile was asked for with
(``request_form.request_digest``), so two sources that ask for the same picture
share its file, and the last two digits of the file id spread a photo's tiles
over 256 folders.

A tile is here whole or not at all: it is written beside its place, flushed to
disk and renamed into it, and one that is here is never written again. The
process that asks the services writes the tiles (``application/tile_home.py``);
any process reads them.

An account's collection holds a tile by giving its file another name, in a
folder of its own (:func:`folder`), so a tile takes its room once however many
use it. :func:`sweep` removes the tiles nobody holds, the least recently used
first, down to ``curio.py --source-tiles-max-gb``. A file's modification time is
when it was last used.
"""

from __future__ import annotations

import contextlib
import heapq
import os
import re
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Iterator

from utk_curio.backend.app.common.owner_only_file import ensure_private_dir
from utk_curio.backend.app.common.user_storage import curio_root
from utk_curio.common.tile_grid import Tile
from utk_curio.sandbox.isolation import exec_folders

#: The folder of the state folder the tiles are in.
FOLDER = "source-tiles"

#: The endings a tile's file may have, by what its picture is
#: (``providers/request.check_tile``).
EXTS = ("jpg", "png")

#: What the tiles nobody holds may take (``curio.py --source-tiles-max-gb``).
ENV_CAP = "CURIO_SOURCE_TILES_MAX_GB"
DEFAULT_CAP_GB = 2

#: How old the time a tile was last used may be before a use writes it again:
#: a page that shows a tile over and over writes nothing.
USED_EVERY_S = 60

#: How long after its last use a tile stays whatever the room: the time from a
#: look that finds it here to the name an account's folder gives it.
IN_HAND_S = 10 * 60

#: How old a tile's unfinished file is when the process that wrote it is surely
#: gone.
LEFT_BEHIND_S = 60 * 60

_DIGEST_RE = re.compile(r"[0-9a-f]{64}")
_FILE_RE = re.compile(r"([0-9a-f]{16})\.(?:%s)" % "|".join(EXTS))

#: How the name of an unfinished file ends.
_PART = ".part"


@dataclass(frozen=True)
class Held:
    """A tile that is here: its file's ending and its size in bytes."""

    ext: str
    size: int


class TileNotKept(Exception):
    """A tile that could not be written here. Its *words* are the system's own,
    such as ``No space left on device``, and name no path."""

    def __init__(self, words: str) -> None:
        super().__init__(words)
        self.words = words


def root() -> Path:
    """The folder every tile is in, this server's own and closed to all else."""
    return curio_root() / FOLDER


def file_name(tile: Tile, ext: str) -> str:
    """The name of a tile's file, in its folder here and in a collection's."""
    return f"{tile.file_id}.{ext}"


def held(digest: str, tiles: Iterable[Tile], *, now: float | None = None) -> dict[Tile, Held]:
    """Those of *tiles* that are here, each marked as used now
    (:data:`IN_HAND_S`). A file with nothing in it is no tile."""
    now = time.time() if now is None else now
    photo = _photo(digest)
    found = {}
    for tile in tiles:
        place = photo / _shard(tile)
        for ext in EXTS:
            path = place / file_name(tile, ext)
            try:
                status = os.stat(path)
            except OSError:
                continue  # not here under this ending, or not to be read: asked for as one that is not here
            if status.st_size:
                _mark_used(path, status, now)
                found[tile] = Held(ext, status.st_size)
                break
    return found


def read(digest: str, tile: Tile, *, now: float | None = None) -> tuple[bytes, str] | None:
    """A tile's picture and its ending, marked as used now, or None when it is
    not here."""
    now = time.time() if now is None else now
    for ext in EXTS:
        path = _place(digest, tile) / file_name(tile, ext)
        try:
            with open(path, "rb") as handle:
                data = handle.read()
                status = os.fstat(handle.fileno())
        except OSError:
            continue  # not here under this ending, or not to be read
        if data:
            _mark_used(path, status, now)
            return data, ext
    return None


def folder(digest: str, tile: Tile) -> exec_folders.Folder:
    """The folder a tile that is here is in, open, for the caller to close: its
    file, by :func:`file_name`, is what ``Folder.link_in`` gives a second name
    in a collection's folder."""
    return exec_folders.open_base(_place(digest, tile))


def keep(digest: str, tile: Tile, data: bytes, ext: str) -> Held:
    """Put a tile's picture here, whole, and say what is here now: the tile as
    it was when it is here already. :class:`TileNotKept` when the system does
    not write it."""
    here = held(digest, [tile]).get(tile)
    if here is not None:
        return here
    name = file_name(tile, ext)
    part = f".{name}.{uuid.uuid4().hex}{_PART}"
    try:
        ensure_private_dir(root())
        with exec_folders.open_base(_place(digest, tile), create=True) as place:
            try:
                fd = place.create(part, exec_folders.FIXED_MODE, exact=True)
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                place.rename_entry(part, place, name)
            except BaseException:
                with contextlib.suppress(OSError):
                    place.remove(part)
                raise
    except OSError as exc:
        raise TileNotKept(os.strerror(exc.errno) if exc.errno else str(exc)) from exc
    return Held(ext, len(data))


def cap_bytes() -> int:
    """What the tiles nobody holds may take, in bytes. Read on each call."""
    try:
        gigabytes = float(os.environ.get(ENV_CAP) or DEFAULT_CAP_GB)
    except ValueError:
        gigabytes = DEFAULT_CAP_GB
    return int(max(0.0, gigabytes) * 1024**3)


def sweep(
    in_use: Callable[[str, str], bool], *, limit: int | None = None, now: float | None = None
) -> int:
    """Remove tiles, the least recently used first, until those whose files
    have one name take at most *limit* bytes (:func:`cap_bytes`), and say how
    many went. A file with more names, a tile used in the last
    :data:`IN_HAND_S`, and one *in_use* says yes to by its digest and file id
    stay. Unfinished files of a process that is gone go too."""
    limit = cap_bytes() if limit is None else limit
    now = time.time() if now is None else now
    over = -limit
    for _digest, path, status in _files():
        if _FILE_RE.fullmatch(path.name):
            over += status.st_size if status.st_nlink == 1 else 0
        elif path.name.endswith(_PART) and now - status.st_mtime >= LEFT_BEHIND_S:
            with contextlib.suppress(OSError):
                path.unlink()
    if over <= 0:
        return 0

    def may_go(digest: str, path: Path, status: os.stat_result) -> bool:
        named = _FILE_RE.fullmatch(path.name)
        return (
            named is not None and status.st_nlink == 1 and now - status.st_mtime >= IN_HAND_S
            and not in_use(digest, named[1])
        )

    # The oldest that make room enough, the newest of them first in the heap,
    # so the list never holds more than what goes.
    oldest: list[tuple[float, str, int]] = []
    room = 0
    for digest, path, status in _files():
        if not may_go(digest, path, status):
            continue
        heapq.heappush(oldest, (-status.st_mtime, str(path), status.st_size))
        room += status.st_size
        while room - oldest[0][2] >= over:
            room -= heapq.heappop(oldest)[2]
    removed = 0
    for _used, name, _size in oldest:
        path = Path(name)
        with contextlib.suppress(OSError):  # gone already, or it stays until the next sweep
            # Looked at again: it may have been used, or given a name, since.
            if may_go(path.parent.parent.name, path, os.stat(path)):
                path.unlink()
                removed += 1
    return removed


def _photo(digest: str) -> Path:
    """The path of the folder that holds a request's tiles."""
    if not _DIGEST_RE.fullmatch(digest):
        raise ValueError(f"not a request's digest: {digest!r}")
    return root() / digest


def _shard(tile: Tile) -> str:
    """The name of the folder in it a tile belongs in: the last two digits of
    its file id, which spread neighbors as no other two do."""
    return tile.file_id[-2:]


def _place(digest: str, tile: Tile) -> Path:
    """The path of the folder a tile belongs in."""
    return _photo(digest) / _shard(tile)


def _mark_used(path: Path, status: os.stat_result, now: float) -> None:
    """Make *now* the time the file *path* was last used, unless the time it
    has is close enough (:data:`USED_EVERY_S`)."""
    if abs(now - status.st_mtime) >= USED_EVERY_S:
        with contextlib.suppress(OSError):  # it keeps the time it has
            os.utime(path, (now, now))


def _files() -> Iterator[tuple[str, Path, os.stat_result]]:
    """Every file here with the digest it is under and its status, one at a
    time. What cannot be read is left out."""
    for digest in _entries(root()):
        for place in _entries(digest.path):
            for entry in _entries(place.path):
                with contextlib.suppress(OSError):  # gone since it was listed
                    # Not the entry's own status, which counts no names on Windows.
                    status = os.stat(entry.path, follow_symlinks=False)
                    if stat.S_ISREG(status.st_mode):
                        yield digest.name, Path(entry.path), status


def _entries(path) -> Iterator[os.DirEntry]:
    """What the folder *path* holds, as far as it can be read."""
    with contextlib.suppress(OSError), os.scandir(path) as listing:
        yield from listing


__all__ = [
    "DEFAULT_CAP_GB", "ENV_CAP", "EXTS", "FOLDER", "Held", "IN_HAND_S", "LEFT_BEHIND_S", "TileNotKept",
    "USED_EVERY_S", "cap_bytes", "file_name", "folder", "held", "keep", "read", "root", "sweep",
]
