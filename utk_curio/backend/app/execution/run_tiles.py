"""The map tiles a node's run reads, brought before its code runs.

Node code has no network, so what it asks ``curio_load_tiles`` for is read out
of its text (``tile_calls.py``), looked at and counted (``tile_asks.py``), and
only then downloaded, each tile once for every account of this Curio, by the
one queue that asks the services (``discovery/application/source_tiles.py``).
The sandbox's request names the tiles, and the sandbox gives the run their
files.

Every kind of run looks first (:func:`look`), before anything is downloaded for
its node, a model's weights among it, so a run that is refused for what its code
asks has downloaded nothing. The tiles come last (:meth:`Looked.bring`). What
differs between runs is who started one, the Data Catalog it reads
(:class:`Photos`), and what comes in on its circles (:func:`stored_on`,
:func:`read_first_row`).

A run also links its tiles into the photo's dataset when whoever started it may
delete that dataset (``discovery/application/photo_links.py``), so they stay
until it is deleted. Any other run reads the server's own files and adds nothing
to any account.
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from utk_curio.backend.app.collaboration.owner_calls import OwnerCallFailed
from utk_curio.backend.app.common import job_registry
from utk_curio.backend.app.common.asker import ACCOUNT, Asker
from utk_curio.backend.app.datasets.domain.manifest import is_photo_of_tiles
from utk_curio.backend.app.datasets.infrastructure import left_out_files
from utk_curio.backend.app.discovery.application import source_tiles
from utk_curio.backend.app.discovery.application.photo_links import Links, PhotoDeleted
from utk_curio.backend.app.discovery.application.source_tiles import PhotoId
from utk_curio.backend.app.discovery.application.tile_rules import WAITING_OF_A_RUN
from utk_curio.backend.app.discovery.domain.errors import DiscoveryError, ResourceNotFound, SourceNotFound
from utk_curio.backend.app.discovery.infrastructure import tile_store
from utk_curio.backend.app.discovery.infrastructure.tile_store import Held
from utk_curio.backend.app.execution import tile_calls, tile_words
from utk_curio.backend.app.execution.tile_asks import Asked, Refused, tiles_for
from utk_curio.backend.app.execution.tile_calls import Call, Dataset
from utk_curio.backend.app.execution.tile_words import Count, Photo
from utk_curio.common.tile_grid import Tile, tile_of_id
from utk_curio.sandbox.util.collections import TILES_EXT

log = logging.getLogger(__name__)

#: The most bytes a read of an input's first row holds: a photo of map tiles is
#: one short row.
FIRST_ROW_MAX_BYTES = 512_000

#: The first row of the table that comes in on a circle, by the circle; None
#: for one that brings no table.
FirstRow = Callable[[int], Mapping[str, Any] | None]


@dataclass(frozen=True)
class InCatalog:
    """A photo of map tiles as a run finds it in the Data Catalog: the id of its
    *dataset*; the *photo*, as its source has it now; the file of the dataset's
    one row (*index*), which is gone once the dataset is deleted; and the key of
    the store whose dataset keeps the tiles the run brings (*keeper*), None for
    a run that adds them to nobody's."""

    dataset: str
    photo: Photo
    index: Path
    keeper: str | None = None


@dataclass(frozen=True)
class Photos:
    """The photos of one run. Its downloads take the turn and the day of
    *started_by*, None when nobody is known. *look_up* finds a photo of map
    tiles by its dataset's id: None for a dataset that is none, and
    :class:`Refused` for one the run cannot read."""

    started_by: Asker | None
    look_up: Callable[[str], InCatalog | None]

    def carried(self, turn: AbstractContextManager | None = None) -> Photos:
        """The same photos for a thread of its own, which has neither the app's
        context nor the hosted guest the request serves: both are taken now. A
        look-up reads the database, and *turn*, when given, is held around each,
        for threads that read it one at a time."""
        from utk_curio.backend.app.projects import visitor_copies

        held = turn if turn is not None else nullcontext()

        def look_up(dataset_id: str) -> InCatalog | None:
            with held:
                return self.look_up(dataset_id)

        return replace(self, look_up=job_registry.in_app_context(visitor_copies.carrying(look_up)))


@dataclass(frozen=True)
class Brought:
    """What came of a run's map tiles: the *tiles* its request holds, None for
    code that reads none, or, when the run goes no further, why (*refused*)."""

    tiles: dict | None = None
    refused: Refused | None = None


@dataclass(frozen=True)
class Looked:
    """What a look at the map tiles a run's code asks for found: why the run
    goes no further (*refused*), or the tiles of each call (*tiles_of*), by its
    dataset and its key, the photos they are of (*found*), by their dataset, and
    who they are downloaded for (*asker*). Code that asks for none has none."""

    refused: Refused | None = None
    tiles_of: Mapping[str, Mapping[str, list[Tile]]] = field(default_factory=dict)
    found: Mapping[str, InCatalog] = field(default_factory=dict)
    asker: Asker | None = None

    def bring(self, stopped: Callable[[], bool] = lambda: False) -> Brought:
        """Download them, each that is not here. *stopped* says whether the run
        was stopped, which is looked at before each question to the queue. A
        stopped run gets nothing more, and what came for it stays.

        How many tiles are here is told as a download on first use tells its
        bytes, so this is called in the same block
        (``left_out_files.downloading``)."""
        if self.refused is not None:
            return Brought(refused=self.refused)
        if not self.tiles_of or stopped():
            return Brought()
        try:
            return Brought(_downloaded(self.tiles_of, self.found, self.asker, stopped))
        except Refused as refused:
            return Brought(refused=refused)
        except _Stopped:
            return Brought()


def look(code: str, *, first_row: FirstRow, photos: Photos | None) -> Looked:
    """Look at the map tiles that *code*, a node's as the request holds it, asks
    for: every photo must be known, and every call within its limits. No service
    is asked for anything.

    *photos* are the run's; without them nobody is known to have started it."""
    calls = tile_calls.calls_in(code)
    if not calls:
        return Looked()
    photos = photos or photos_for(None, None, None)
    try:
        asked, found = _of_photos_of_tiles(calls, first_row, photos.look_up)
        if not asked:
            return Looked()
        tiles_of = tiles_for(asked)
        if photos.started_by is None:
            raise _refused(tile_words.NOBODY_KNOWN)
    except Refused as refused:
        return Looked(refused)
    return Looked(None, tiles_of, found, photos.started_by)


def mark_used(tiles: Mapping[str, dict] | None) -> None:
    """Mark the *tiles* a run's request holds (:attr:`Brought.tiles`) as used
    now, for a run that waited for its place since they came: the store takes
    out what nobody used for a while when it is full (``tile_store.sweep``)."""
    for photo in (tiles or {}).values():
        here = {tile_of_id(name) for asked in photo["calls"].values() for name, ext in asked if ext}
        tile_store.held(photo["store"], here)


class _Stopped(Exception):
    """The run was stopped while its tiles came."""


def _refused(words: str) -> Refused:
    """What no other code would put right."""
    return Refused(words, in_code=False)


# -- which photo a call is about ----------------------------------------------


def _of_photos_of_tiles(
    calls: Iterable[Call], first_row: FirstRow, look_up: Callable[[str], InCatalog | None],
) -> tuple[list[Asked], dict[str, InCatalog]]:
    """The *calls* that are about a photo of map tiles, and each such photo by
    its dataset. Any other call is the function's own to answer, whatever its
    arguments hold: it hands back a GeoTIFF or a table as it is, and says so of
    a photo that only the code can tell. An input is read, and a dataset looked
    up, once."""
    named: dict = {}
    found: dict[str, InCatalog | None] = {}
    asked = []
    for call in calls:
        photo = call.photo
        if photo is None:
            continue
        if photo not in named:
            named[photo] = photo.id if isinstance(photo, Dataset) else _dataset_of(first_row(photo.slot))
        dataset_id = named[photo]
        if dataset_id is None:
            continue
        if dataset_id not in found:
            found[dataset_id] = look_up(dataset_id)
        entry = found[dataset_id]
        if entry is not None:
            asked.append(Asked(dataset_id, entry.photo, call))
    return asked, {dataset_id: entry for dataset_id, entry in found.items() if entry is not None}


def _dataset_of(row: Mapping[str, Any] | None) -> str | None:
    """The dataset of a photo of map tiles whose one row *row* is, told as the
    function tells one (``sandbox/util/collections.photo_of_tiles``)."""
    if not row or row.get("ext") != TILES_EXT:
        return None
    dataset_id = row.get("dataset_id")
    return dataset_id if isinstance(dataset_id, str) and dataset_id else None


def stored_on(slot: int, file_path: Any, data_type: str, input_slots: Sequence[int] | None) -> str | None:
    """The name of the stored output that a run reads as ``input_<slot>``, from
    what its request says of its input, as the sandbox binds it
    (``sandbox/util/input_names.split_inputs``). None when nothing stored is
    there, or several outputs are."""
    if data_type == "outputs" and isinstance(file_path, (list, tuple)):
        slots = input_slots or range(len(file_path))
        if len(slots) == 1 or slots.count(slot) != 1 or slots.index(slot) >= len(file_path):
            return None
        ref = file_path[slots.index(slot)]
    else:
        ref = file_path if (input_slots or (0,))[0] == slot else None
    name = ref.get("path") if isinstance(ref, dict) else ref
    return name if isinstance(name, str) and name else None


def read_first_row(
    name: str, *, session_id: str | None, saved_path: str | None = None, account: str | None,
    owners: Iterable[str] = (),
) -> Mapping[str, Any] | None:
    """The first row of the stored table *name*, its cells by column, read under
    *session_id*, or from *saved_path*, for *account* and *owners*, as a run
    reads that input (``node_exec.read_artifact_value``). None for a raster, a
    list, an empty table, or anything else the sandbox gives no row of."""
    from utk_curio.backend.app.projects.output_reads import MatchRefused, OutputRead, OutputTooLarge, output_rows

    read = OutputRead(file_name=name, session=session_id, saved_path=saved_path, owners=list(owners))
    try:
        return output_rows(read, {"at": 0}, FIRST_ROW_MAX_BYTES, account=account).get("cells")
    except (MatchRefused, OutputTooLarge):
        return None


# -- the photo in the Data Catalog --------------------------------------------


def photos_for(user, dataflow_id: str | None, started_by: Asker | None) -> Photos:
    """The photos that a run for the account *user*, of the dataflow
    *dataflow_id*, reads, found where its collections are
    (``exec_collections.resolve_collections``)."""

    def look_up(dataset_id: str) -> InCatalog | None:
        return _in_the_catalog(user, dataflow_id, started_by, dataset_id)

    return Photos(started_by, look_up)


def _in_the_catalog(user, dataflow_id: str | None, started_by: Asker | None, dataset_id: str) -> InCatalog | None:
    """A photo of map tiles as :attr:`Photos.look_up` gives it."""
    from utk_curio.backend.app.discovery.service import DiscoveryService
    from utk_curio.backend.app.execution.node_exec import exec_user_key

    user_key = exec_user_key(user)
    if not user_key:
        raise _refused(tile_words.NOBODY_KNOWN)
    service = DiscoveryService(user_key, user=user, dataflow_id=dataflow_id)
    try:
        item = service.dataset(dataset_id)
    except ResourceNotFound:
        # The code may name another, as it may for any dataset it reads.
        raise Refused(tile_words.NOT_THERE, in_code=True) from None
    block = item.get("collection") or {}
    if not is_photo_of_tiles(block) or not block.get("sourceId"):
        return None
    try:
        source = service.source_of(item)
    except SourceNotFound:
        raise _refused(tile_words.source_gone(block.get("sourceName") or block["sourceId"])) from None
    photo = Photo.of(source, block.get("resource") or block.get("resourceId"))
    if photo is None:
        raise _refused(tile_words.no_longer_offered(source.name))
    # A dashboard's step runs for the dashboard's owner, whoever started it.
    keeps = started_by == Asker(ACCOUNT + user_key, False) and service.keeps_tiles(item)
    return InCatalog(dataset_id, photo, Path(item["path"]), user_key if keeps else None)


# -- the downloads ------------------------------------------------------------


def _downloaded(
    tiles_of: Mapping[str, Mapping[str, list[Tile]]], found: Mapping[str, InCatalog], asker: Asker,
    stopped: Callable[[], bool],
) -> dict:
    """Bring the tiles of each call, by its dataset and its key, and give them as
    the sandbox's request holds them. Several datasets of one photo download it
    as one."""
    downloads: dict[PhotoId, _Download] = {}
    for dataset_id, calls in tiles_of.items():
        entry = found[dataset_id]
        photo = _id_of(entry.photo)
        if photo not in downloads:
            downloads[photo] = _Download(entry.photo)
        downloads[photo].read_from(entry, [tile for tiles in calls.values() for tile in tiles])
    every = list(downloads.values())
    try:
        _load(every, asker, stopped)
        lost = [each for each in every if each.has_lost_a_tile()]
        if lost:
            # Taken out of the store since they came: asked for once more.
            _load(lost, asker, stopped)
            if any(each.has_lost_a_tile() for each in lost):
                raise _refused(tile_words.NOT_NOW)
    finally:
        for each in every:
            each.close()
    return {
        dataset_id: downloads[_id_of(found[dataset_id].photo)].as_request(calls)
        for dataset_id, calls in tiles_of.items()
    }


def _id_of(photo: Photo) -> PhotoId:
    return PhotoId(photo.source, photo.resource)


def _load(downloads: list[_Download], asker: Asker, stopped: Callable[[], bool]) -> None:
    """Bring every tile of *downloads* that is not here. All of them begin before
    any asks, so a photo that is refused stops the others with nothing asked for;
    then each asks in its turn, so that none is left for long."""
    for each in downloads:
        each.begin(asker)
    tell = _progress([each for each in downloads if each.is_going])
    tell()
    for each in downloads:
        each.keep(each.here)
    while going := [each for each in downloads if each.is_going]:
        for each in going:
            if stopped():
                raise _Stopped
            each.ask()
            tell()
    for each in downloads:
        each.check()


def _progress(coming: list[_Download]) -> Callable[[], None]:
    """What tells how many tiles are here of the photos *coming*, which have some
    to come. It tells nothing when there are none."""
    if not coming:
        return lambda: None
    names = " and ".join(dict.fromkeys(each.photo.name for each in coming))
    meter = left_out_files.tile_meter(names, sum(each.count.total for each in coming))
    return lambda: meter.at(sum(each.count.answered for each in coming))


@contextmanager
def _asking(photo: Photo):
    """A question to the queue about *photo*. One it does not take, or that does
    not reach the process it is in, ends the run."""
    try:
        yield
    except (DiscoveryError, OwnerCallFailed) as exc:
        log.warning("Could not ask for the map tiles of %s: %s", photo.source, exc)
        raise _refused(tile_words.NOT_NOW) from exc


class _Download:
    """The tiles a run reads of one *photo*: those that are *here*, those its
    service has no picture for (*none*), and those that did not come, with what
    was answered (*missing*)."""

    def __init__(self, photo: Photo) -> None:
        self.photo = photo
        self.here: dict[Tile, Held] = {}
        self.none: set[Tile] = set()
        self.missing: dict[Tile, str] = {}
        #: The folder of the store the tiles are in.
        self._digest = ""
        #: Every tile, once, in the order the code names them.
        self._tiles: dict[Tile, None] = {}
        #: The photo's datasets, each with the tiles its own calls name and, when
        #: it keeps them, its links.
        self._datasets: list[tuple[InCatalog, frozenset[Tile], Links | None]] = []
        #: The queue's run, the tiles it is yet to be asked for, and how many it
        #: was asked for and has not answered.
        self._run: str | None = None
        self._left: list[Tile] = []
        self._waiting = 0

    def read_from(self, entry: InCatalog, tiles: list[Tile]) -> None:
        """Add the *tiles* that the calls about the dataset *entry* name."""
        self._tiles.update(dict.fromkeys(tiles))
        links = Links(entry.keeper, entry.dataset, entry.index) if entry.keeper else None
        self._datasets.append((entry, frozenset(tiles), links))

    @property
    def count(self) -> Count:
        return Count(total=len(self._tiles), here=len(self.here), none=len(self.none))

    @property
    def is_going(self) -> bool:
        """Whether a tile is yet to be asked for, or to come."""
        return bool(self._left or self._waiting)

    def begin(self, asker: Asker) -> None:
        """Learn which tiles are here, and begin a run of the queue for the
        others."""
        self._end()
        with _asking(self.photo):
            begun = source_tiles.begin(_id_of(self.photo), asker, self._tiles)
        self._digest, self._run = begun.digest, begun.run
        self.here, self.none, self.missing = dict(begun.here), set(begun.none), {}
        if begun.refused is not None:
            raise _refused(tile_words.stopped(self.photo, begun.refused, self.count))
        self._left, self._waiting = list(begun.new), 0

    def ask(self) -> None:
        """Ask for as many more tiles as may wait at once, and take what came."""
        room = WAITING_OF_A_RUN - self._waiting
        more, self._left = self._left[:room], self._left[room:]
        with _asking(self.photo):
            came = source_tiles.ask(self._run, more)
        self._waiting += len(more) - len(came.here) - len(came.none) - len(came.missing)
        self.here.update(came.here)
        self.none.update(came.none)
        self.missing.update(came.missing)
        self.keep(came.here)
        if came.over is not None:
            raise _refused(tile_words.stopped(self.photo, came.over, self.count))

    def keep(self, tiles: Mapping[Tile, Held]) -> None:
        """Link *tiles*, which are here, into each dataset that keeps them. A
        dataset that was deleted meanwhile ends the run, whoever's it is."""
        for entry, named, links in self._datasets:
            try:
                if links is not None:
                    links.add(self._digest, {tile: held for tile, held in tiles.items() if tile in named})
                if not os.path.exists(entry.index):
                    raise PhotoDeleted
            except PhotoDeleted:
                raise _refused(tile_words.deleted(self.count)) from None

    def check(self) -> None:
        """See that every tile came that has a picture, and that one has."""
        if self.missing:
            words = Counter(self.missing.values()).most_common(1)[0][0]
            raise _refused(tile_words.not_every_tile(self.photo, self.count, words))
        if len(self.none) == len(self._tiles):
            raise _refused(tile_words.no_picture(self.photo, len(self._tiles)))

    def has_lost_a_tile(self) -> bool:
        """Mark every tile that is here as used now, so that it stays for the
        run, and say whether one is gone."""
        return len(tile_store.held(self._digest, self.here)) < len(self.here)

    def as_request(self, calls: Mapping[str, list[Tile]]) -> dict:
        """The tiles of a dataset's *calls* as the request holds them: each with
        its file's ending, or None where the service has no picture."""
        return {
            "store": self._digest,
            "calls": {
                key: [[tile.tile_id, self.here[tile].ext if tile in self.here else None] for tile in tiles]
                for key, tiles in calls.items()
            },
        }

    def close(self) -> None:
        """Let go of the datasets' folders, and end the run of the queue."""
        for _entry, _named, links in self._datasets:
            if links is not None:
                links.close()
        self._end()

    def _end(self) -> None:
        """End the run of the queue, over or not. One that cannot be told ends by
        itself (``tile_rules.LEFT_BEHIND_S``)."""
        run, self._run = self._run, None
        if run is None:
            return
        try:
            source_tiles.end(run)
        except (DiscoveryError, OwnerCallFailed) as exc:
            log.warning("Could not end a run of the map tiles of %s: %s", self.photo.source, exc)


__all__ = [
    "Brought", "FIRST_ROW_MAX_BYTES", "InCatalog", "Looked", "Photos", "look", "mark_used", "photos_for",
    "read_first_row", "stored_on",
]
