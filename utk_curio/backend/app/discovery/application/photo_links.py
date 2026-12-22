"""The map tiles a photo keeps: links, in the folder of the dataset's cached
files, to the server's one file of each tile
(``infrastructure/tile_store.py``).

A run links the tiles it uses into the photo it uses them for when whoever
started it may delete that photo (``DatasetCatalogService.may_delete``), so
they stay until the photo is deleted, and count in the account's cached files
at their full size though the disk holds each file once. Any other run links
nothing, and reads the server's own files all the same. A run's links come only
from the server's own files.

The folder is made by the first run that links a tile, opened once by a run
and never made again by it: a photo deleted while a run links has its folder
removed for good, and the run is told (:class:`PhotoDeleted`).
"""

from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path
from typing import Mapping

from utk_curio.backend.app.discovery.application import cache_collection
from utk_curio.backend.app.discovery.infrastructure import media_dirs, tile_store
from utk_curio.backend.app.discovery.infrastructure.tile_store import Held
from utk_curio.common.tile_files import file_name
from utk_curio.common.tile_grid import Tile

log = logging.getLogger(__name__)

#: The tiles linked in one hold of the dataset's folder: a delete that waits
#: for them waits a moment.
BATCH = 200


class PhotoDeleted(Exception):
    """The photo a run links tiles into was deleted while it ran."""


class Links:
    """What one run links into the photo *dataset_id* of the account
    *user_key*, whose index is the file *index*.

    What it cannot link is no failure of the run's: once the account's cached
    files take all the room they may (``cache_collection.check_room``'s), or
    their size or their folder cannot be read or written now, it links no
    more, with one line in the log, and the run goes on from the server's
    own files."""

    def __init__(self, user_key: str, dataset_id: str, index: str | Path):
        self._user_key = user_key
        self._dataset_id = dataset_id
        self._index = index
        self._folder = None
        #: The bytes the account's cached files may still take, read once,
        #: before the first link, and counted down from then on.
        self._left: int | None = None
        self._ended = False

    def add(self, digest: str, tiles: Mapping[Tile, Held]) -> None:
        """Link *tiles*, which the server holds of the photo *digest*, into
        the dataset, but those it has already. :class:`PhotoDeleted` when it
        is gone."""
        waiting = list(tiles.items())
        while waiting and not self._ended:
            batch, waiting = waiting[:BATCH], waiting[BATCH:]
            try:
                new = self._linked(digest, batch)
                if new:
                    self._left = cache_collection.room_left(self._user_key)
                    if self._left is None:
                        self._end("the size of the account's cached files cannot be read now")
                        return
                    self._linked(digest, new)
            except (OSError, ValueError) as exc:
                self._end(getattr(exc, "strerror", None) or type(exc).__name__)

    def close(self) -> None:
        if self._folder is not None:
            self._folder.close()
            self._folder = None
        self._ended = True

    def _end(self, why: str) -> None:
        self._ended = True
        log.warning("A run links no more map tiles into %s: %s", self._dataset_id, why)

    def _linked(self, digest: str, batch: list[tuple[Tile, Held]]) -> list[tuple[Tile, Held]]:
        """Link those of *batch* the dataset does not have, once the room of
        the account's cached files is known; before it is, say which they
        are."""
        new = []
        with media_dirs.objects_held(self._user_key, self._dataset_id):
            folder = self._opened()
            for tile, held in batch:
                name = file_name(tile, held.ext)
                try:
                    store = tile_store.folder(digest, tile)
                except FileNotFoundError:
                    continue  # no longer the server's: the run asks for it again
                with store:
                    kept = store.stat_entry(name)
                    if kept is None:
                        continue
                    there = folder.stat_entry(name)
                    if there is not None and (there.st_dev, there.st_ino) == (kept.st_dev, kept.st_ino):
                        continue
                    if self._left is None:
                        new.append((tile, held))
                        continue
                    more = kept.st_size - (there.st_size if there is not None else 0)
                    if more > self._left:
                        self._end("the account's cached files take all the room they may")
                        return []
                    if _put(folder, store, name, in_place_of=there):
                        self._left -= more
        return new

    def _opened(self):
        """The dataset's folder, open, the same from the first call to the
        last. Called holding it (``media_dirs.objects_held``), after a look
        at the dataset: one that is gone gets no folder made."""
        if not os.path.exists(self._index):
            raise PhotoDeleted
        if self._folder is None:
            self._folder = media_dirs.media_folder(self._user_key, "objects", self._dataset_id, create=True)
        return self._folder


def _put(folder, store, name: str, *, in_place_of) -> bool:
    """Give the file *name* of the folder *store* the same name in *folder*,
    by a rename where another file has it (*in_place_of*). False when *store*
    no longer has it; :class:`PhotoDeleted` when *folder* is no longer
    there."""
    # A name that ends in .part is left out of the size of the cached files.
    first = name if in_place_of is None else f"{name}.{uuid.uuid4().hex[:8]}.part"
    try:
        folder.link_in(store, name, first)
        if first != name:
            folder.rename_entry(first, folder, name)
    except FileNotFoundError:
        if store.stat_entry(name) is None:
            return False
        raise PhotoDeleted from None
    finally:
        if first != name:
            folder.remove(first)
    return True


__all__ = ["BATCH", "Links", "PhotoDeleted"]
