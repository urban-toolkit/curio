"""Every map tile this Curio has fetched, kept once for all its accounts.

One file a tile, ``<state>/source-tiles/<digest>/<2f>/<file id>.<jpg|png>``:
*digest* stands for the service and the request the tile was asked for with
(``request_form.request_digest``), so two sources that ask for the same picture
share its file, and the last two digits of the file id spread a photo's tiles
over 256 folders. ``common/tile_files.py`` names all of these, since the
sandbox finds a run's tiles by them too.

A tile is here whole or not at all: it is written beside its place, flushed to
disk and renamed into it, and one that is here is never written again. The
process that asks the services writes the tiles (``application/tile_home.py``);
any process reads them.

A tile is here for ``runs/kept.py``'s ``KEPT_DAYS`` after it was fetched, used or
not: past them the next run that reads it fetches it again, and the sweep of the
runs' outputs removes its file too (:func:`sweep`). When a tile was fetched is
its file's modification time.

Tiles that come with Curio are in a zip beside their source's manifest
(:func:`shipped_zip`), which a pip install downloads before the first run that
needs it (``application/source_tiles.fetch_shipped``). A run that reads one which
is not here has it taken out of there (:func:`unpack`) and not fetched. From then
on it is a tile like any other.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

from utk_curio.backend.app.common import safe_archive
from utk_curio.backend.app.common.owner_only_file import ensure_private_dir
from utk_curio.backend.app.common.user_storage import curio_root
from utk_curio.common.tile_files import EXTS, FOLDER, file_name, is_digest, shard
from utk_curio.common.tile_grid import Tile
from utk_curio.sandbox.isolation import exec_folders

log = logging.getLogger(__name__)

#: How long past its time a file stays: a tile's, which a run that found it here
#: just before has yet to link (``sandbox/util/staging.py``), and an unfinished
#: one's, until the process that wrote it is surely gone.
LATE_S = 60 * 60

_FILE_RE = re.compile(r"[0-9a-f]{16}\.(?:%s)" % "|".join(EXTS))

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


def held(digest: str, tiles: Iterable[Tile]) -> dict[Tile, Held]:
    """Those of *tiles* that are here."""
    photo, since = _photo(digest), _here_since()
    found = {}
    for tile in tiles:
        place = photo / shard(tile)
        for ext in EXTS:
            try:
                status = os.stat(place / file_name(tile, ext))
            except OSError:
                continue  # not here under this ending, or not to be read: asked for as one that is not here
            if _is_here(status, since):
                found[tile] = Held(ext, status.st_size)
                break
    return found


def file_of(digest: str, tile: Tile) -> Path | None:
    """The path of a tile's file, or None when it is not here."""
    here = held(digest, [tile]).get(tile)
    return None if here is None else _place(digest, tile) / file_name(tile, here.ext)


def count(digest: str) -> tuple[int, int]:
    """How many tiles of a photo are here, and their size in bytes together."""
    since = _here_since()
    sizes = [status.st_size for path, status in _files(_photo(digest))
             if _FILE_RE.fullmatch(path.name) and _is_here(status, since)]
    return len(sizes), sum(sizes)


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


def shipped_zip(source: Path, digest: str) -> Path:
    """Where the tiles of a photo that come with Curio are, when some do: in
    the folder of its *source*, each under its file's name here."""
    return source / "tiles" / f"{digest}.zip"


def unpack(digest: str, shipped: Path, tiles: Iterable[Tile]) -> dict[Tile, Held]:
    """Keep those of *tiles* that the zip *shipped* holds, and say what they
    are. One that cannot be read holds none, and the log says why. Once the
    system writes no more, the others are left to be fetched, which says why."""
    came = {}
    try:
        with safe_archive.open_zip(shipped) as zipped:
            names = set(zipped.namelist())
            for tile in tiles:
                for ext in EXTS:
                    if (name := file_name(tile, ext)) in names:
                        came[tile] = keep(digest, tile, zipped.read(name), ext)
    except (FileNotFoundError, TileNotKept):
        pass  # no tile of this photo comes with Curio, or the disk is full
    except Exception:  # noqa: BLE001 - whatever is wrong with it, a run can fetch its tiles
        log.exception("could not read the map tiles in %s", shipped)
    return came


def sweep() -> int:
    """Remove each tile's file, and each unfinished one, whose time was up
    :data:`LATE_S` ago; how many tiles went."""
    tiles_since, others_since = _here_since() - LATE_S, time.time() - LATE_S
    removed = 0
    for photo in _entries(root()):
        for path, status in _files(Path(photo.path)):
            is_tile = _FILE_RE.fullmatch(path.name) is not None
            if not is_tile and not path.name.endswith(_PART):
                continue
            if status.st_mtime < (tiles_since if is_tile else others_since):
                with contextlib.suppress(OSError):  # gone already, or it stays until the next sweep
                    path.unlink()
                    removed += is_tile
    return removed


def _here_since() -> float:
    """When the oldest tile that is here now was fetched, at the earliest."""
    from utk_curio.backend.app.runs.kept import KEPT_DAYS

    return time.time() - KEPT_DAYS * 24 * 60 * 60


def _is_here(status: os.stat_result, since: float) -> bool:
    """Whether a tile's file, by its *status*, is a tile that is here: fetched
    *since* then, and with something in it."""
    return status.st_size > 0 and status.st_mtime >= since


def _photo(digest: str) -> Path:
    """The path of the folder that holds a request's tiles."""
    if not is_digest(digest):
        raise ValueError(f"not a request's digest: {digest!r}")
    return root() / digest


def _place(digest: str, tile: Tile) -> Path:
    """The path of the folder a tile belongs in."""
    return _photo(digest) / shard(tile)


def _files(photo: Path) -> Iterator[tuple[Path, os.stat_result]]:
    """Every file in a request's folder with its status, one at a time. What
    cannot be read is left out."""
    for place in _entries(photo):
        for entry in _entries(place.path):
            with contextlib.suppress(OSError):  # gone since it was listed
                status = entry.stat(follow_symlinks=False)
                if stat.S_ISREG(status.st_mode):
                    yield Path(entry.path), status


def _entries(path) -> Iterator[os.DirEntry]:
    """What the folder *path* holds, as far as it can be read."""
    with contextlib.suppress(OSError), os.scandir(path) as listing:
        yield from listing


__all__ = [
    "EXTS", "FOLDER", "Held", "LATE_S", "TileNotKept", "count", "file_name", "file_of", "held", "keep", "root",
    "shipped_zip", "sweep", "unpack",
]
