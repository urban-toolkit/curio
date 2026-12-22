"""What the calls for map tiles answer (``source_tiles.py``): objects where they
are asked, JSON on their way from the home process.

A tile that is here comes with what the store holds of it, its file's ending and
size (``tile_store.Held``), and a refusal or an end with its reason in a code and
numbers (``tile_rules.Why``).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Iterable, Mapping

from utk_curio.backend.app.discovery.application.tile_rules import Why
from utk_curio.backend.app.discovery.infrastructure.tile_store import Held
from utk_curio.common.tile_grid import Tile, tile_of_id


@dataclass(frozen=True)
class Begun:
    """How a run begins. Of the tiles it names, *here* are those that are here,
    *none* those the service has no picture for, and *new* those to be asked
    for, in the order they were named. *run* is the id to ask with: None when
    there is no new one, or when the run was *refused*, which says why.
    *digest* names the folder of the store its tiles are in
    (``tile_store.folder``)."""

    digest: str
    run: str | None = None
    here: dict[Tile, Held] = field(default_factory=dict)
    none: tuple[Tile, ...] = ()
    new: tuple[Tile, ...] = ()
    refused: Why | None = None

    def to_json(self) -> dict:
        return {
            "digest": self.digest, "run": self.run, "here": _held_to_json(self.here), "none": _ids(self.none),
            "new": _ids(self.new), "refused": _why_to_json(self.refused),
        }

    @classmethod
    def from_json(cls, doc: Mapping) -> "Begun":
        return cls(
            digest=doc["digest"], run=doc["run"], here=_held_from_json(doc["here"]), none=_tiles(doc["none"]),
            new=_tiles(doc["new"]), refused=_why_from_json(doc["refused"]),
        )


@dataclass(frozen=True)
class Came:
    """What came of a run's tiles since it was last asked about: those that are
    *here* now, those the service has no picture for (*none*), and those this
    run does not get (*missing*), each with what was answered. *over* is why
    the run ended, None while it goes on."""

    here: dict[Tile, Held] = field(default_factory=dict)
    none: tuple[Tile, ...] = ()
    missing: dict[Tile, str] = field(default_factory=dict)
    over: Why | None = None

    def to_json(self) -> dict:
        return {
            "here": _held_to_json(self.here), "none": _ids(self.none),
            "missing": {tile.tile_id: words for tile, words in self.missing.items()},
            "over": _why_to_json(self.over),
        }

    @classmethod
    def from_json(cls, doc: Mapping) -> "Came":
        return cls(
            here=_held_from_json(doc["here"]), none=_tiles(doc["none"]),
            missing={tile_of_id(tile_id): words for tile_id, words in doc["missing"].items()},
            over=_why_from_json(doc["over"]),
        )


@dataclass(frozen=True)
class Shown:
    """The picture of one tile, for a page, one of three: the tile is here
    (*held*, its bytes read with ``tile_store.read(digest, tile)``), the service
    has no picture there (*none*), or it is not to be had now, and *why*."""

    digest: str
    held: Held | None = None
    none: bool = False
    why: Why | None = None

    def to_json(self) -> dict:
        held = None if self.held is None else [self.held.ext, self.held.size]
        return {"digest": self.digest, "held": held, "none": self.none, "why": _why_to_json(self.why)}

    @classmethod
    def from_json(cls, doc: Mapping) -> "Shown":
        held = None if doc["held"] is None else Held(*doc["held"])
        return cls(digest=doc["digest"], held=held, none=doc["none"], why=_why_from_json(doc["why"]))


def _ids(tiles: Iterable[Tile]) -> list[str]:
    return [tile.tile_id for tile in tiles]


def _tiles(ids: Iterable[str]) -> tuple[Tile, ...]:
    return tuple(tile_of_id(tile_id) for tile_id in ids)


def _held_to_json(here: Mapping[Tile, Held]) -> dict:
    return {tile.tile_id: [held.ext, held.size] for tile, held in here.items()}


def _held_from_json(doc: Mapping) -> dict[Tile, Held]:
    return {tile_of_id(tile_id): Held(*held) for tile_id, held in doc.items()}


def _why_to_json(why: Why | None) -> dict | None:
    """Its code, and of the rest only what it says."""
    return None if why is None else {name: value for name, value in asdict(why).items() if value not in ("", None)}


def _why_from_json(doc: Mapping | None) -> Why | None:
    return None if doc is None else Why(**doc)


__all__ = ["Begun", "Came", "Shown"]
