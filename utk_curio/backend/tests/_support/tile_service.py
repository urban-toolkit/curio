"""A map tile service for tests, in place of the request for a tile
(``discovery/application/tile_home.fetch``), and a run that loads tiles through
Curio's queue as a node's does. Nothing here opens a socket."""

from __future__ import annotations

import os
import threading
import time
import zipfile
from pathlib import Path
from typing import Iterable

from utk_curio.backend.app.discovery.application.tile_answers import Begun, Came
from utk_curio.backend.app.discovery.application.tile_home import Fetched
from utk_curio.backend.app.discovery.application.tile_rules import WAITING_OF_A_RUN
from utk_curio.backend.app.discovery.infrastructure import tile_store
from utk_curio.backend.app.discovery.infrastructure.tile_store import Held
from utk_curio.backend.app.runs.kept import KEPT_DAYS
from utk_curio.common.tile_grid import Tile

#: The picture the service sends for every tile, and what the store holds of it.
PICTURE = Fetched(b"a picture", "jpg")
HELD = Held("jpg", len(PICTURE.data))
#: The picture of every tile that :func:`ship` has come with Curio, and what the
#: store holds of it.
SHIPPED = Fetched(b"a picture that comes with Curio", "png")
UNPACKED = Held("png", len(SHIPPED.data))

#: How long a tile is here after it was fetched, in seconds.
KEPT_S = KEPT_DAYS * 24 * 60 * 60


class StandIn:
    """Sends :data:`PICTURE` for each tile, or what *answers* has for it: an
    answer, an error to raise, or a list of them, one for each time it is asked
    and then the picture. It answers at once, or while *may_answer* is cleared,
    when it is set again. *asked* are the tiles it was asked for, in order."""

    def __init__(self) -> None:
        self.asked: list[Tile] = []
        self.answers: dict = {}
        self.may_answer = threading.Event()
        self.may_answer.set()

    def __call__(self, _photo, tile: Tile):
        self.asked.append(tile)
        assert self.may_answer.wait(30), "the service was never told to answer"
        answer = self.answers.get(tile, PICTURE)
        if isinstance(answer, list):
            answer = answer.pop(0) if answer else PICTURE
        if isinstance(answer, BaseException):
            raise answer
        return answer


def load(calls, begun: Begun) -> Came:
    """All of a run's new tiles, asked for through *calls*, ``source_tiles`` or
    its ``Home``, up to 16 at a time, and what came of them."""
    left, here, none, missing, waiting = list(begun.new), {}, [], {}, 0
    late = time.monotonic() + 60
    while True:
        assert time.monotonic() < late, "the run was not over within 60 s"
        room = WAITING_OF_A_RUN - waiting
        more, left = left[:room], left[room:]
        came = calls.ask(begun.run, more)
        here.update(came.here)
        none += came.none
        missing.update(came.missing)
        waiting += len(more) - len(came.here) - len(came.none) - len(came.missing)
        if came.over or not (left or waiting):
            calls.end(begun.run)
            return Came(here, tuple(none), missing, came.over)


def ship(source: Path, digest: str, tiles: Iterable[Tile]) -> Path:
    """Have *tiles* of a photo come with Curio, in the folder of its *source*:
    the zip they are in, where each is :data:`SHIPPED`."""
    path = tile_store.shipped_zip(source, digest)
    path.parent.mkdir(parents=True)
    with zipfile.ZipFile(path, "w") as zipped:
        for tile in tiles:
            zipped.writestr(tile_store.file_name(tile, SHIPPED.ext), SHIPPED.data)
    return path


def picture_of(digest: str, tile: Tile) -> tuple[bytes, str] | None:
    """What the server's file of a tile holds, and its ending; None when the
    tile is not here."""
    path = tile_store.file_of(digest, tile)
    return None if path is None else (path.read_bytes(), path.suffix.removeprefix("."))


def fetched_ago(digest: str, tiles: Iterable[Tile], seconds: float) -> None:
    """Make *tiles*, which are here, ones that were fetched so long ago."""
    then = time.time() - seconds
    for tile in tiles:
        os.utime(tile_store.file_of(digest, tile), (then, then))


__all__ = [
    "HELD", "KEPT_S", "PICTURE", "SHIPPED", "StandIn", "UNPACKED", "fetched_ago", "load", "picture_of", "ship",
]
