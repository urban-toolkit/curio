"""Which map tiles the calls of ``curio_load_tiles`` in a node's code come to,
or what is wrong with what they ask for.

``tile_calls.py`` reads the calls. Here each is known to be about a photo of map
tiles, so its arguments are looked at, its tiles are counted by arithmetic, and
only a run within its limits has them listed: a call about the whole world costs
no more than one about a street.

Nothing here reads a file or asks a service.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from utk_curio.backend.app.execution import tile_words
from utk_curio.backend.app.execution.tile_calls import Call
from utk_curio.backend.app.execution.tile_words import Photo
from utk_curio.common import tile_files
from utk_curio.common.tile_grid import Tile, TileError, Tiles, tiles_of_box, tiles_of_ids


class Refused(Exception):
    """A run that does not get its map tiles, with what its node then says
    (``tile_words.py``). *in_code* tells whether other code may get them: it may
    where a call asks for too much or names no dataset there is, not where a
    service does not answer or a person has selected no tile yet."""

    def __init__(self, words: str, *, in_code: bool) -> None:
        super().__init__(words)
        self.in_code = in_code


@dataclass(frozen=True)
class Asked:
    """A *call* about a *photo* of map tiles, which is in the Data Catalog as
    the *dataset* of that id."""

    dataset: str
    photo: Photo
    call: Call


@dataclass(frozen=True)
class _Named:
    """The tiles one call names, those off its photo too, not listed yet."""

    asked: Asked
    tiles: Tiles


def tiles_for(calls: Iterable[Asked]) -> dict[str, dict[str, list[Tile]]]:
    """The tiles each call comes to that lie on its photo, by its dataset and by
    its key. The same call written twice is one.

    :class:`Refused` for the first thing wrong: an argument; a call that comes
    to more tiles than its own ``most``, then calls that together come to more
    than a run takes; and a call with none of its tiles on the photo. Each limit
    counts the tiles named, on the photo or not."""
    named: dict[tuple[str, str], _Named] = {}
    for asked in calls:
        if (asked.dataset, asked.call.key) not in named:
            tiles = _named_by(asked.photo, asked.call)
            named[asked.dataset, asked.call.key] = _Named(asked, tiles)
    _keep_to_the_limits(list(named.values()))
    listed: dict[str, dict[str, list[Tile]]] = {}
    for (dataset, key), each in named.items():
        photo = each.asked.photo
        on_it = each.tiles.on(photo.tile.bounds)
        if not on_it.count:
            raise _wrong(tile_words.none_on_the_photo(photo, each.tiles.count))
        listed.setdefault(dataset, {})[key] = on_it.listed(tile_files.MOST_A_RUN)
    return listed


def _named_by(photo: Photo, call: Call) -> Tiles:
    """The tiles a call names, or the first thing wrong with its arguments. A
    zoom the photo has not comes before a call that names no tile yet: naming
    one would not help."""
    if call.unread is not None:
        raise _wrong(tile_words.unread(call.unread))
    if call.tiles is not None and call.bounds is not None:
        raise _wrong(tile_words.BOTH)
    zoom = photo.tile.zoom if call.zoom is None else call.zoom
    if not photo.tile.min_zoom <= zoom <= photo.tile.max_zoom:
        raise _wrong(tile_words.no_such_zoom(photo, zoom))
    if not call.tiles and not call.bounds:
        raise _wrong(tile_words.NONE_NAMED) if call.tiles is None else Refused(tile_words.NONE_SELECTED, in_code=False)
    try:
        if call.tiles:
            return tiles_of_ids(call.tiles, zoom, such_as=photo.middle.tile_id)
        return tiles_of_box(call.bounds, zoom, such_as=photo.middle_box)
    except TileError as wrong:
        raise _wrong(tile_words.names_no_tile(wrong)) from None


def _keep_to_the_limits(named: list[_Named]) -> None:
    """Refuse calls that come to too many tiles: each by itself, then all of them
    together, which keep to the smallest ``per_run`` of their photos."""
    for each in named:
        call, count = each.asked.call, each.tiles.count
        if call.most is not None and count > call.most:
            raise _wrong(tile_words.more_than_the_node_takes(count, call.most, by=_by([each])))
    photo = min((each.asked.photo for each in named), key=lambda photo: photo.per_run)
    count = sum(each.tiles.count for each in named)
    if count > photo.per_run:
        raise _wrong(tile_words.more_than_the_source_gives(photo, count, by=_by(named)))


def _by(named: list[_Named]) -> str:
    """What holds the tiles of *named*, as a message says it."""
    if len(named) > 1:
        return tile_words.CODE
    return tile_words.BOX if named[0].asked.call.tiles is None else tile_words.SELECTION


def _wrong(words: str) -> Refused:
    """What other code would put right."""
    return Refused(words, in_code=True)


__all__ = ["Asked", "Refused", "tiles_for"]
