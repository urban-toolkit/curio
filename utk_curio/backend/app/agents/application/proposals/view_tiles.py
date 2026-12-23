"""The tiles ``view.select`` selects on an Autark map: which map takes them,
the check of their ids, how many tiles they stand for, and the words for it.

A map whose basemap sets ``isPick`` (``contracts.autk_tile_picks``) selects its
tiles, which are rows of no table: a selection names each by its ``tile_id``,
such as ``17/33632/48716``. So nothing is read for one, and whoever may ask the
agent for a selection may ask it for tiles.

An id may be of any zoom, and the entry keeps the ids as the agent gave them.
Each tab's map selects tiles of one zoom, its basemap's ``pickZoom``: a coarser
id stands for all of them it holds, a finer one for the one that holds it
(``tile_grid.tiles_of_ids``). A document that writes no ``pickZoom`` leaves it
to the basemap's source, which only the browser knows, so its tiles are not
counted.

A map nobody has written draws the photo that reaches its input, its tiles to
select. The call reads that photo's one row, which gives their zoom
(``view_selects._tiles_of_its_photo``).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from utk_curio.backend.app.agents.domain import agent_text, contracts
from utk_curio.backend.app.collaboration import shared_selections
from utk_curio.common import tile_grid

#: The field that names a tile, as ``TILE_ID`` in the page's ``tileSelections.ts``.
FIELD = "tile_id"
#: The most tiles a selection holds: a selection tag reads no more of them.
MOST = shared_selections.MAX_VALUES
#: How many ids a line names.
NAMED = 3


class Refused(Exception):
    """The call selects no tile, with why in the words a model reads."""


@dataclass(frozen=True)
class TilePicks:
    """That people select a map's tiles, and the zoom of those a selection
    holds, or None when it is not known here how many they are."""

    zoom: Optional[int]


@dataclass(frozen=True)
class Picked:
    """The tiles a call selects: their *ids* as given, how many tiles of the
    map's zoom they stand for (*count*, None when that is not known), and the
    *summary* and the *line* of the change."""

    ids: list
    count: Optional[int]
    summary: str
    line: str


def on_map(document: dict, view: str) -> Optional[TilePicks]:
    """What people select on the map *view* of an Autark node's *document*,
    named by its ``id``, or by ``shared_selections.NODE_VIEW`` when it is the
    node's one view: its tiles, or None for a map that selects none, and for a
    plot."""
    maps = document.get("map")
    maps = maps if isinstance(maps, list) else [maps]
    for pick in contracts.autk_tile_picks(document):
        if view in (shared_selections.NODE_VIEW, maps[pick["index"]].get("id")):
            return at_zoom(pick["zoom"])
    return None


def at_zoom(zoom: object) -> TilePicks:
    """The tiles of *zoom*, not counted when that is no zoom of this server's
    grid of tiles."""
    known = isinstance(zoom, int) and not isinstance(zoom, bool) and 0 <= zoom <= tile_grid.MAX_ZOOM
    return TilePicks(zoom if known else None)


def picked(tiles: TilePicks, view_name: str, mode: str, given: object) -> Picked:
    """The tiles that ``values`` (*given*, each once) select on the map
    *view_name*. Refused for another *mode*, since tiles have no rows a
    condition could read, for a value that names no tile, and for more than
    :data:`MOST` tiles."""
    if mode != "values":
        raise Refused(agent_text.message("view-select.tiles-by-id", view=view_name))
    ids = list(given)
    wrong = [value for value in ids if not _names_a_tile(value)]
    if wrong:
        raise Refused(agent_text.message("view-select.no-such-tile", view=view_name, values=first(wrong)))
    if tiles.zoom is None:
        return Picked(ids, None, agent_text.message("view-select.summary-tiles", view=view_name),
                      agent_text.message("view-select.picked-tiles-uncounted", view=view_name, values=first(ids)))
    count = tile_grid.tiles_of_ids(ids, tiles.zoom).count
    if count > MOST:
        raise Refused(agent_text.message("view-select.too-many-tiles", view=view_name, count=f"{count:,}",
                                         zoom=tiles.zoom, most=f"{MOST:,}"))
    return Picked(ids, count, agent_text.message("view-select.summary", view=view_name, count=f"{count:,}"),
                  agent_text.message("view-select.picked-tiles", count=f"{count:,}", s="" if count == 1 else "s",
                                     zoom=tiles.zoom, values=first(ids)))


def first(ids: list, most: int = NAMED) -> str:
    """The first *most* of *ids*, and how many more there are."""
    shown = ", ".join(json.dumps(each, ensure_ascii=False) for each in ids[:most])
    if len(ids) <= most:
        return shown
    return agent_text.message("view-select.and-more", values=shown, more=f"{len(ids) - most:,}")


def _names_a_tile(value: object) -> bool:
    try:
        tile_grid.tile_of_id(value)
    except tile_grid.TileError:
        return False
    return True
