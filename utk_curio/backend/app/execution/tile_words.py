"""What a node says when it cannot have the map tiles its code asks for.

Each function, or constant, is one message, the node's error word for word.
What a message names is the photo's own: its source's name, its zooms, its
limits, where it lies, and as an example an id or a box of its own, which works
when it is copied into the code.

What the code asks for is looked at in ``tile_asks.py`` and what came of the
downloads in ``run_tiles.py``, which choose among these.
"""

from __future__ import annotations

import json
import reprlib
from dataclasses import dataclass
from typing import Any

from utk_curio.backend.app.discovery.application import tile_rules
from utk_curio.backend.app.discovery.application.tile_rules import Why
from utk_curio.backend.app.discovery.domain.manifest import DiscoverySourceManifest
from utk_curio.backend.app.discovery.domain.request_form import TileSpec
from utk_curio.common import tile_files
from utk_curio.common.tile_grid import Tile, tile_at

#: The longest text of the code a message quotes whole.
_LONGEST_QUOTED = 60


@dataclass(frozen=True)
class Photo:
    """A photo that comes as map tiles, as its source's manifest has it now:
    the *source*'s folder name in the Discovery Catalog and the id of its
    *resource*; the source's *name*, which is what people know the photo by; its
    *tile*, with its zooms and where it lies; and *per_run*, how many tiles a
    run may take of the source."""

    source: str
    resource: str
    name: str
    tile: TileSpec
    per_run: int

    @classmethod
    def of(cls, manifest: DiscoverySourceManifest, resource: str) -> Photo | None:
        """The photo *resource* of a source; None when it has none by that id."""
        spec = manifest.resource(resource)
        if spec is None or spec.request is None or manifest.tile_limits is None:
            return None
        return cls(manifest.dir_name, spec.id, manifest.name, spec.request.tile, manifest.tile_limits.per_run)

    @property
    def middle(self) -> Tile:
        """The tile under the middle of the photo, at the zoom nodes read it at."""
        west, south, east, north = self.tile.bounds
        return tile_at((west + east) / 2, (south + north) / 2, self.tile.zoom)


# -- which photo, and who asks ------------------------------------------------

NOT_THERE = "This photo is not in the Data Catalog any more. Add it again from its source's page."

NOBODY_KNOWN = (
    "Curio could not tell who started this run, so it asked for no tiles. Reload the page, then run this node again."
)

NOT_NOW = "Curio could not ask for this photo's tiles now. Run this node again."


def no_longer_offered(source_name: str) -> str:
    """The photo's source has it no more."""
    return f"{source_name} no longer offers this photo. Add it again from its source's page."


def source_gone(source_name: str) -> str:
    """The photo's source is gone, so nothing says what to ask for."""
    return (
        f"{source_name} is not in the Discovery Catalog any more, so Curio cannot ask for its tiles. "
        "Use another photo."
    )


# -- what the code writes in the call -----------------------------------------

BOTH = "Give curio_load_tiles either tiles or bounds, not both."

#: What the code must hold for each argument.
_WRITTEN = {"tiles": "a list", "bounds": "a box", "zoom": "a number", "most": "a number"}


def unread(argument: str) -> str:
    """What is in the way of reading a call (``tile_calls.Call.unread``)."""
    kind = _WRITTEN.get(argument)
    if kind is None:
        return (
            "curio_load_tiles takes photo, tiles, bounds, zoom and most, each written once in the call. "
            f"This node's code gives it {argument}."
        )
    return (
        f"{argument} must be {kind} in the code, or a name given one on a line above. "
        "Curio reads it before the node runs, so it cannot be worked out by the code."
    )


#: Neither tiles nor a box.
NONE_NAMED = (
    "No tile is named yet. Select tiles on a map of this photo, press Add selection in this node's Widgets tab, "
    "and put its tag after tiles=."
)

#: An empty list, which a selection tag writes while no tile is selected.
NONE_SELECTED = "No tile is selected. Double-click tiles on the map, then run this node again."


def no_list(photo: Photo, read: Any) -> str:
    """``tiles`` is something else than a list."""
    return f"tiles must be a list of tile ids, such as {_ids(photo)}, and this node's code gives {_quoted(read)}."


def no_id(photo: Photo, read: Any) -> str:
    """What ``tiles`` holds that is no tile's id."""
    return (
        "tiles must hold the ids of tiles, each its zoom/column/row, such as "
        f"{_quoted(photo.middle.tile_id)}, and this node's code gives {_quoted(read)}."
    )


def no_box(photo: Photo, read: Any) -> str:
    """``bounds`` is no box: not four numbers, out of order, or outside the world."""
    return (
        "bounds must be a box in degrees as (west, south, east, north), such as "
        f"{tuple(round(side, 4) for side in photo.middle.degrees)}, and this node's code gives {_quoted(read)}."
    )


def no_whole_zoom(photo: Photo, read: Any) -> str:
    """``zoom`` is no whole number."""
    return f"zoom must be a whole number, such as {photo.tile.zoom}, and this node's code gives {_quoted(read)}."


def no_such_zoom(photo: Photo, zoom: int) -> str:
    """The photo has no tiles of the zoom."""
    low, high = photo.tile.min_zoom, photo.tile.max_zoom
    zooms = f"zoom {low}" if low == high else f"zooms {low} to {high}"
    return (
        f"{photo.name} has tiles of {zooms}, and this node's code asks for zoom {zoom}. Write a zoom it has in "
        f"curio_load_tiles, or, if the node needs zoom {zoom}, use a photo that has it."
    )


def no_limit(read: Any) -> str:
    """``most`` lets the node take no tile."""
    return f"most must be a whole number of 1 or more, and this node's code gives {_quoted(read)}."


# -- how many tiles it comes to -----------------------------------------------


#: What holds the tiles a message counts: a call's box, its list of ids, as a
#: map's selection gives one, or several calls.
BOX, SELECTION, CODE = "The box holds", "The selection holds", "The code names"


def more_than_the_node_takes(count: int, most: int, *, by: str) -> str:
    """One call comes to more tiles than its own ``most``."""
    return (
        f"{by} {count:,} tiles, and this node takes at most {most:,} (most in its code). "
        "Select fewer, or raise that limit. Nothing was downloaded."
    )


def more_than_the_source_gives(photo: Photo, count: int, *, by: str) -> str:
    """The calls about a source's photos come to more tiles than it gives a run."""
    return (
        f"{by} {count:,} tiles, and {photo.name} gives at most {photo.per_run:,} in a run. "
        "Select fewer. Nothing was downloaded."
    )


def more_than_a_run_takes(count: int, photos: int) -> str:
    """The calls about photos of several sources come to more than a run takes."""
    return (
        f"{CODE} {count:,} tiles of {photos} photos, and a run takes at most {tile_files.MOST_A_RUN:,}. "
        "Select fewer. Nothing was downloaded."
    )


def none_on_the_photo(photo: Photo, count: int) -> str:
    """Not one of the tiles a call names lies on the photo."""
    where = f"on the photo, which covers {_coverage(photo.tile.bounds)}. Select tiles on it."
    return f"The selected tile is not {where}" if count == 1 else f"None of the {count:,} selected tiles is {where}"


# -- what came of the downloads -----------------------------------------------


@dataclass(frozen=True)
class Count:
    """How far a run came with one photo: how many tiles the run has of it in
    all (*total*), those here before it among them, how many are *here*, and
    how many the service has no picture for (*none*)."""

    total: int
    here: int
    none: int = 0

    @property
    def answered(self) -> int:
        """How many need no more asking: what a download's progress counts."""
        return self.here + self.none


def stopped(photo: Photo, why: Why, count: Count) -> str:
    """The queue refused the run, or ended it (``tile_rules.Why``)."""
    if why.code == tile_rules.DAY:
        return _day_used_up(photo, why)
    if why.code == tile_rules.DISK:
        return _not_saved(why.words, count)
    if why.code in (tile_rules.LEFT, tile_rules.ENDED):
        return NOT_NOW
    if why.code == tile_rules.SILENT:
        return not_every_tile(photo, count, f"no tile came in {_minutes(tile_rules.SILENT_S // 60)}", why.minutes)
    return not_every_tile(photo, count, why.words, why.minutes)


def not_every_tile(photo: Photo, count: Count, words: str, minutes: int | None = None) -> str:
    """Some tiles did not come, for what the service answered (*words*).
    *minutes* until it is worth asking again, None when that is not known."""
    missing = count.total - count.answered
    here = f"{count.here:,} of {count.total:,} {_is(count.here)} here"
    if count.none:
        here += f", {count.none:,} {'has' if count.none == 1 else 'have'} no picture"
    again = f"Run this node again in {_minutes(minutes)}" if minutes else "Run this node again"
    return (
        f"{photo.name} did not give every tile: {here}, {missing:,} {_is(missing)} missing{_in_brackets(words)}. "
        f"{again} to ask only for the missing {'one' if missing == 1 else 'ones'}."
    )


def no_picture(photo: Photo, count: int) -> str:
    """The service has no picture for any of the photo's tiles."""
    tiles = "the selected tile" if count == 1 else f"any of the {count:,} selected tiles"
    return (
        f"{photo.name} has no picture for {tiles} (404 Not Found). Select tiles elsewhere. "
        "If they have none either, the service may have moved."
    )


def deleted(count: Count) -> str:
    """The photo's dataset was deleted during the run."""
    return (
        f"This photo was deleted while its tiles were coming, so {_stopped_at(count)}. "
        "Add it again from its source's page."
    )


def _day_used_up(photo: Photo, why: Why) -> str:
    """The person may not download so many new tiles of the source for now."""
    needed = "1 tile that is" if why.needed == 1 else f"{why.needed:,} tiles that are"
    again = f"Select fewer tiles, or run this node again in {_minutes(why.minutes)}." if why.minutes else (
        "Select fewer tiles."
    )
    return (
        f"This run needs {needed} not here yet, and you can download {why.left:,} more of {photo.name} for now, "
        f"of {why.per_day:,} a day. {again} Nothing was downloaded."
    )


def _not_saved(words: str, count: Count) -> str:
    """The server could not write a tile that came."""
    return (
        f"Curio could not save a tile{_in_brackets(words)}, so {_stopped_at(count)}. "
        "The tiles already here stay. Run this node again once there is room."
    )


# -- parts of a message -------------------------------------------------------


def _stopped_at(count: Count) -> str:
    return f"the run stopped at {count.answered:,} of {count.total:,}"


def _is(count: int) -> str:
    return "is" if count == 1 else "are"


def _minutes(minutes: int) -> str:
    return "1 minute" if minutes == 1 else f"{minutes:,} minutes"


def _in_brackets(words: str) -> str:
    return f" ({words})" if words else ""


def _ids(photo: Photo) -> str:
    """A list of one id of the photo's own, as code writes it."""
    return json.dumps([photo.middle.tile_id])


def _quoted(read: Any) -> str:
    """A value the code holds, as code writes it, cut when it is long."""
    if isinstance(read, str):
        return json.dumps(read if len(read) <= _LONGEST_QUOTED else f"{read[:_LONGEST_QUOTED]}...", ensure_ascii=False)
    return reprlib.repr(read)


def _coverage(bounds: tuple[float, float, float, float]) -> str:
    """Where a photo lies, from its *bounds*: ``10.0000 to 12.5000 north and
    3.0000 west to 4.5000 east``."""
    west, south, east, north = bounds
    return f"{_from_to(south, north, 'south', 'north')} and {_from_to(west, east, 'west', 'east')}"


def _from_to(low: float, high: float, below: str, above: str) -> str:
    """Two degrees and the side of 0 they are on, or each its own side, for a
    photo that lies across it."""
    if low < 0 < high:
        return f"{-low:.4f} {below} to {high:.4f} {above}"
    return f"{abs(low):.4f} to {abs(high):.4f} {below if low < 0 else above}"


__all__ = [
    "BOTH", "BOX", "CODE", "Count", "NOBODY_KNOWN", "NONE_NAMED", "NONE_SELECTED", "NOT_NOW", "NOT_THERE", "Photo",
    "SELECTION", "deleted", "more_than_a_run_takes", "more_than_the_node_takes", "more_than_the_source_gives",
    "no_box", "no_id", "no_limit", "no_list", "no_longer_offered", "no_picture", "no_such_zoom", "no_whole_zoom",
    "none_on_the_photo", "not_every_tile", "source_gone", "stopped", "unread",
]
