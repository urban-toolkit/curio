"""Map tiles, as the sandbox's routes answer them (``app/api.py``):
``/map-tiles/open`` opens a node's output as a source of map tiles
(:func:`opened`), ``/map-tiles/tile`` answers one tile of a source
(:func:`tile`), and ``/artifacts/sweep`` removes the sources that are done with
(:func:`sweep`).

An output is opened each time it is asked for, as the account the backend reads
it for, and what was opened names the source: its file, or its collections'
files. So readers of one file share a source, and a name that opens nothing
reaches none.

The reads are ``reads/map_tiles.py``'s, made in the places
``isolation/map_tile_places.py`` gives them. What each answers is taken as data:
checked (``util/map_tile_source.py``), then kept in the source's folder
(``util/map_tile_store.py``), which this module alone writes in. A source that
needs levels gets them in the background, and is answered as being prepared
until then.

Each refusal is a ``reads.ReadRefused`` whose words read after an input's name
and "cannot be drawn: ". ``test_map_tile_routes.py`` holds what each route
answers, and for whom, and ``test_map_tile_load.py`` what they answer while many
ask at once, when a read fails, and when the folders are full.
"""
from __future__ import annotations

import contextlib
import dataclasses
import errno
import json
import os
import sys
import threading
import time
import traceback

from utk_curio.common import map_tiles
from utk_curio.sandbox import reads
from utk_curio.sandbox.app.worker import chdir_locked
from utk_curio.sandbox.isolation import runner
from utk_curio.sandbox.isolation.map_tile_places import NoPlace
from utk_curio.sandbox.reads import ReadRefused
from utk_curio.sandbox.reads.map_tiles import OVERVIEWS_FILE
from utk_curio.sandbox.util import collections
from utk_curio.sandbox.util import map_tile_source as sources
from utk_curio.sandbox.util import map_tile_store as stores
from utk_curio.sandbox.util.db import connection_in_use

#: How long a source whose levels could not be made, or a block that timed out
#: twice, is not tried again, in seconds; and one that could not be read just
#: then.
TRY_AGAIN_SECONDS = 600
TRY_SOON_SECONDS = 60

#: The most bytes of one tile's picture.
MOST_TILE_BYTES = 512 * 1024

#: The most characters of a source's credit.
MOST_CREDIT_CHARS = 300

#: What a refusal calls each read.
_DOING = {
    "map_tiles.open": "opening it",
    "map_tiles.files": "opening its files",
    "map_tiles.overviews": "preparing it for the map",
    "map_tiles.block": "reading this part of it",
}

#: What it says of a read that failed for a reason only the log tells, of what
#: opens as no source, and of a source whose levels are being made.
_FAILED = "{} failed; the sandbox's log says why"
_NOT_OPENED = "it could not be opened; the sandbox's log says why"
_PREPARING = "it is being prepared for the map"

#: How a read's refusal starts whose raster GDAL could not read
#: (``reads.refusal_of``).
_NOT_READ = "This raster could not be read: "

_stores = {}
#: The blocks whose read timed out once, as their source's key and their place.
_slow_once = set()
_lock = threading.Lock()


def the_store() -> stores.MapTileStore:
    """The store of the sources' folders, beside the store's artifacts."""
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    folder = _shared_data_dir() / stores.FOLDER
    with _lock:
        return _stores.setdefault(folder, stores.MapTileStore(folder))


# -- opening --------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class _Asked:
    """What ``/map-tiles/open`` is asked: the output *name*, its *part*, and its
    saved output's file; where the files and the indexes of its collections are,
    once the backend looked them up, and the account that opens them, as
    ``(account, owners)``; and whether a visitor asks, from which address."""

    name: str
    part: int | None
    saved_path: str | None
    collections: dict | None
    indexes: dict
    opens_as: tuple | None
    visitor: bool
    address: str


def _asked_in(body) -> _Asked:
    """What the request's *body* asks. Refuses one of another shape, 400."""
    if not isinstance(body, dict):
        raise _bad("a request to open map tiles is a JSON object")
    name, part, saved_path = body.get("fileName"), body.get("part"), body.get("savedPath")
    if not isinstance(name, str) or not name:
        raise _bad("fileName names the output")
    if part is not None and (not isinstance(part, int) or isinstance(part, bool) or part < 0):
        raise _bad("part is a whole number from 0")
    if saved_path is not None and not isinstance(saved_path, str):
        raise _bad("savedPath is a path")
    where, indexes, opens_as = body.get("collections"), body.get("indexes"), body.get("opensAs")
    if where is not None:
        if not isinstance(where, dict) or not isinstance(indexes, dict):
            raise _bad("collections and indexes are objects, by the collection's id")
        where = collections.shape_collections(where)
    if opens_as is not None:
        if not isinstance(opens_as, dict):
            raise _bad("opensAs is an object")
        account, owners = opens_as.get("account"), opens_as.get("owners") or []
        if not isinstance(account, (str, type(None))) or not isinstance(owners, list) or not all(
                isinstance(owner, str) for owner in owners):
            raise _bad("opensAs names an account, and its owners in a list")
        opens_as = account, owners
    return _Asked(
        name=name, part=part, saved_path=saved_path or None, collections=where, indexes=indexes or {},
        opens_as=opens_as, visitor=body.get("visitor") is True, address=str(body.get("address") or ""),
    )


def _bad(words) -> ReadRefused:
    return ReadRefused(400, "bad-request", words)


def opened(body, *, session_id, account, owners) -> tuple:
    """``(answer, status)`` of ``/map-tiles/open`` for its *body*, the output
    read under *session_id* for *account*, which reads *owners*' files too:

    - ``collections`` with their ids, for a table of raster files, until the
      backend says where those files are;
    - ``ready``, with the source's key and what a map needs to know of it, and
      whether it is a raster of one file alone (``oneFile``), whose tiles are
      the same for every account;
    - ``preparing``, with its key, at once, while its levels wait to be made or
      are made."""
    asked = _asked_in(body)
    isolation = _isolation()
    with contextlib.closing(_output(asked, isolation, session_id, account, owners)) as result:
        answer = _answer_of(result)
        ids, files = _files_named(answer) if "collections" in answer else ([], [])
        if not ids:
            key, record, source = _as_a_source(_raster, result, asked, isolation, account, owners)
    if ids:
        if asked.collections is None:
            return {"state": "collections", "collections": ids}, 200
        key, record, source = _as_a_source(_files, ids, files, asked, isolation, account, owners)
    store = the_store()
    record = store.keep(key, record, source)
    store.asked_for(key)
    if not _ready(store, key, record, isolation, asked.address, asked.visitor):
        return {"state": "preparing", "key": key}, 202
    return {
        "state": "ready", "key": key, "bounds": record["bounds"], "degrees": record["degrees"],
        "minZoom": 0, "maxZoom": record["maxZoom"], "tileSize": map_tiles.TILE_SIZE,
        "credit": record["credit"], "collections": ids, "oneFile": record["oneFile"],
    }, 200


def _output(asked, isolation, session_id, account, owners):
    """The read that opens the output *asked* names. Refuses one that is not
    there for the reader's session, or whose file is not, 404. The store's
    DuckDB is held for this read alone."""
    from utk_curio.sandbox.util.staging import StagingError

    output = reads.artifact(asked.name, session_id=session_id, saved_path=asked.saved_path, saved_first=True)
    try:
        with connection_in_use():
            return _read(
                "map_tiles.open", [output], {"part": asked.part, "name": asked.name}, isolation, account, owners,
                launched=True,
            )
    except (KeyError, StagingError):
        pass
    except ReadRefused as refused:
        # With isolation off GDAL opens the file, and names its error last.
        if refused.code != "unreadable" or not str(refused).endswith(os.strerror(errno.ENOENT)):
            raise
    raise ReadRefused(404, "not-found", "it is not there any more; run the node that makes it again")


def _as_a_source(opens, *args) -> tuple:
    """``(key, record, source)`` of what *opens* finds the output to be. An
    answer of a read that is no source is refused, 422."""
    try:
        return opens(*args)
    except sources.NotASource as exc:
        _log(f"an opening's answer was refused: {exc}")
        raise ReadRefused(422, "failed", _NOT_OPENED) from None


def _raster(result, asked, isolation, account, owners) -> tuple:
    """A raster as a source: the key of its file and its part, and of the
    account that opened it too for one that is no GeoTIFF, whose cells may lie
    in files that another account cannot open.

    Every account that opens a GeoTIFF shares what is kept of it, so its levels
    and its tiles are read with no account's rights (``accounts.NO_ACCOUNT``):
    what they hold does not depend on who asked for them first."""
    answer = _answer_of(result)
    source = sources.checked(answer.get("source"))
    if source["files"] is not None:
        raise sources.NotASource("one raster with several files")
    file = _file_opened(result, answer.get("file"), isolation)
    one_file = _is_a_geotiff(file["path"])
    if one_file:
        account, owners = None, []
    key = _raster_key(file, asked.part, None if one_file else [account, sorted(owners)])
    return key, _record(
        source, account, owners, raster=file, part=asked.part, one_file=one_file, credit=answer.get("credit"),
    ), source


def _raster_key(file, part, opens_as=None) -> str:
    """The key of a raster: its *file*, ``{path, size, mtimeNs}``, the *part* of
    its output it is, and the account that opens it, for one that is not the same
    to every account."""
    return stores.key_of("raster", file["path"], file["size"], file["mtimeNs"], part, opens_as)


def _file_opened(result, named, isolation) -> dict:
    """The file a raster was opened from, *named* by the read that opened it,
    as ``{path, size, mtimeNs}``. A read made in a child names the file staged
    for it: this server knows which one it staged, and looks at it itself. A
    file that is not now as the read saw it, or as it was staged, is refused,
    503."""
    if not isinstance(named, dict) or not isinstance(named.get("path"), str):
        raise sources.NotASource("a raster of no file")
    path, seen = named["path"], [(named.get("size"), named.get("mtimeNs"))]
    try:
        if isolation is not None:
            staged = os.path.basename(path)
            if staged not in result.names:
                raise sources.NotASource("a raster of a file that was not staged")
            there = os.lstat(os.path.join(result.folder, staged))
            seen.append((there.st_size, there.st_mtime_ns))
            path = os.path.abspath(os.path.join(reads._launch_folder(), result.names[staged]))
        found = os.stat(sources.plain_path(path))
    except OSError as exc:
        raise _not_now(exc) from exc
    if any(each != (found.st_size, found.st_mtime_ns) for each in seen):
        raise ReadRefused(503, "unavailable", "its file changed as it was opened; try again")
    return {"path": path, "size": found.st_size, "mtimeNs": found.st_mtime_ns}


def _is_a_geotiff(path) -> bool:
    from utk_curio.sandbox.util.parsers import _TIFF_SIGNATURES

    try:
        with open(path, "rb") as handle:
            return handle.read(4) in _TIFF_SIGNATURES
    except OSError as exc:
        raise _not_now(exc) from exc


def _files_named(answer) -> tuple:
    """``(ids, files)``: the collections a read says the rows of a table name,
    and each row's file, as its collection's place among them and its id."""
    ids, files = answer["collections"], answer.get("files")
    if not (
        isinstance(ids, list) and 0 < len(ids) <= sources.MOST_COLLECTIONS
        and all(isinstance(each, str) and collections._ID_RE.match(each) for each in ids)
        and isinstance(files, list) and 0 < len(files) <= sources.MOST_FILES
        and all(
            isinstance(file, list) and len(file) == 2 and file[0] in range(len(ids))
            and isinstance(file[1], str) and collections._FILE_ID_RE.match(file[1]) for file in files
        )
    ):
        _log("an opening's answer was refused: collections that are no list of files")
        raise ReadRefused(422, "failed", _NOT_OPENED)
    return ids, files


def _files(ids, files, asked, isolation, account, owners) -> tuple:
    """The *files* of the collections *ids* as one source, opened where the
    backend says they are and as the account it names: its key is of that
    account, and of all that the read found of those files."""
    where = []
    for each in ids:
        entry, index = asked.collections.get(each), asked.indexes.get(each)
        if entry is None or not isinstance(index, str) or not index:
            raise ReadRefused(422, "not-available", (
                f"its collection '{each}' is not available in this environment; "
                "add it again if the Discovery Catalog still has it, then run the node that loads it"
            ))
        if entry.get("unavailable"):
            raise ReadRefused(503, "unavailable", (
                f"its collection '{each}' is read in place from its bucket, which cannot be read now: "
                f"{entry['unavailable']}"
            ))
        where.append({"id": each, "entry": entry})
    account, owners = asked.opens_as or (account, owners)
    named = [reads.bytes_file(json.dumps(files).encode("ascii"))]
    named += [_index(each, asked.indexes[each]) for each in ids]
    result = _read("map_tiles.files", named, {"collections": where}, isolation, account, owners, launched=True)
    with contextlib.closing(result):
        source = sources.checked(_answer_of(result).get("source"))
    if not source["files"]:
        raise sources.NotASource("a collection of no files")
    key = stores.key_of("files", account, sorted(owners), source)
    return key, _record(source, account, owners), source


def _index(dataset_id, path) -> dict:
    """The input of a read that the index of the collection *dataset_id* is, at
    the *path* the backend names, held to the folders its reads are made from
    (``reads.file_the_backend_names``)."""
    try:
        return reads.file_the_backend_names(path)
    except ReadRefused as refused:
        _log(f"the index of a collection was refused: {refused}")
        raise ReadRefused(422, "not-available", (
            f"the index of its collection '{dataset_id}' is not in a folder this sandbox reads from"
        )) from None


def _record(source, account, owners, *, raster=None, part=None, one_file=False, credit=None) -> dict:
    """The record of *source*, just opened: the *raster*'s file, when it is one,
    with the *part* of its output it is, and whether it is a raster of that
    *one_file* alone; the account its reads are made for, None for no account's;
    and what its opening answers."""
    needs = sources.needs_levels(source["width"], source["height"], source["own"])
    if source["built"] or (source["range"] is None and not needs):
        raise sources.NotASource("levels made as it opened" if source["built"] else "colors with no range")
    credit = "".join(filter(str.isprintable, " ".join(credit.split()))) if isinstance(credit, str) else ""
    return {
        "raster": raster, "part": part, "oneFile": one_file,
        "account": account, "owners": list(owners), "needsLevels": needs,
        "bounds": source["bounds"], "degrees": source["degrees"], "maxZoom": map_tiles.deepest_zoom(source["cell"]),
        "credit": credit[:MOST_CREDIT_CHARS] or None,
    }


# -- preparing --------------------------------------------------------------------

def _ready(store, key, record, isolation, address, visitor) -> bool:
    """Whether the source *key* can be read now. When it needs levels first, they
    are being made, or wait to be, once this returns False, unless the visitor's
    *address* waits for another source's. Refuses a source whose levels could not
    be made."""
    if store.is_ready(key, record):
        return True
    failed = store.failure(key)
    if failed is not None:
        status, words = failed
        raise ReadRefused(status, "not-prepared" if status == 422 else "unavailable", words)
    runner.map_tile_places(isolation).build(
        key, lambda: _prepare(store, key), address=address, visitor=visitor,
    )
    return False


def _prepare(store, key) -> None:
    """Make the levels of the source *key* and keep them, or note why they could
    not be made, so that they are tried again after a while and not at each
    ask."""
    record = store.record(key)
    if record is None or store.is_ready(key, record):
        return
    try:
        _make_levels(store, key, record)
    except ReadRefused as refused:
        if refused.status == 404:  # its files went as they were read, or its folder did
            store.remove(key)
        elif refused.code == "unavailable":
            store.fail(key, str(refused), status=503, lapses=TRY_SOON_SECONDS)
        else:
            store.fail(key, str(refused), lapses=TRY_AGAIN_SECONDS)
    except Exception:  # noqa: BLE001 - nobody waits for this answer
        if store.record(key) is not None:  # else it went as they were made
            _log(f"preparing a source failed\n{traceback.format_exc()}")
            store.fail(key, _FAILED.format(_DOING["map_tiles.overviews"]), lapses=TRY_AGAIN_SECONDS)


def _make_levels(store, key, record) -> None:
    """Make the levels of the source *key* and keep them."""
    kind, started = "map_tiles.overviews", time.monotonic()
    advice = sources.FILTER if record["raster"] is None else sources.CROP
    source = store.source(key)
    inputs, _places = _inputs(store, key, record)
    result = _read(kind, inputs, {}, _isolation(), record["account"], record["owners"], advice=advice)
    with contextlib.closing(result):
        answer, made = _answer_of(result), _file_made(result, OVERVIEWS_FILE)
        try:
            built = sources.checked_sizes(answer.get("built"))
            found = sources.checked_range(answer.get("range"))
            if not built or made is None:
                raise sources.NotASource("no levels")
        except sources.NotASource as exc:
            _log(f"the levels of a source were refused: {exc}")
            raise ReadRefused(422, "failed", _FAILED.format(_DOING[kind])) from None
        with made:
            size, most = os.fstat(made.fileno()).st_size, stores.most_bytes()
            if size > most:
                raise ReadRefused(422, "no-room", (
                    f"the smaller copies of it that its map tiles are drawn from take {size / 1024 ** 3:.1f} GB, "
                    f"more than the {most / 1024 ** 3:g} GB this Curio keeps for map tiles (--map-tiles-max-gb); "
                    f"{advice}"
                ))
            _still_there(store, key, record)
            store.keep_levels(key, made, {**source, "own": [], "built": built, "range": found})
    store.keep_within(stores.most_bytes(), serving=key)
    _log(
        f"prepared a source of {source['width']:,} by {source['height']:,} cells in "
        f"{time.monotonic() - started:.1f} s, with {size / 1024 ** 2:,.0f} MB of levels"
    )


def prepare_copies(rasters) -> None:
    """Have the copies just made of rasters ready for a map when the rasters
    are, *rasters* being ``(from, to)``, the paths of each (``results.copy``): a
    source of the copy's own file, with the levels made for the other's, so
    either goes without the other. Its tiles are read as they are asked for. A
    copy left out is prepared at its first map, as any raster is."""
    copies, store, last = {os.path.realpath(source): copy for source, copy in rasters}, the_store(), None
    for key in store.keys() if copies else ():
        try:
            record = store.record(key)
            if record is None or record["raster"] is None or not (record["oneFile"] and record["needsLevels"]):
                continue
            copy, source = copies.get(os.path.realpath(record["raster"]["path"])), store.source(key)
            if copy is None or source is None or not store.is_ready(key, record) or _changed(record["raster"]):
                continue
            found, part = os.stat(copy), record.get("part")
            file = {"path": copy, "size": found.st_size, "mtimeNs": found.st_mtime_ns}
            store.keep(
                _raster_key(file, part), {**record, "raster": file, "part": part}, source,
                levels=store.at(key, stores.OVERVIEWS),
            )
            last = _raster_key(file, part)
        except OSError as exc:
            _log(f"a copied raster was not prepared as the one it was made from: {exc.strerror}")
    if last is not None:
        store.keep_within(stores.most_bytes(), serving=last)


def _inputs(store, key, record, *, levels=False) -> tuple:
    """``(inputs, places)``: what a read of the source *key* is handed, its
    description first, and the place among them of its ``raster`` and, with
    *levels*, of the levels made for it (``overviews``)."""
    inputs, places = [reads.file(store.at(key, stores.SOURCE), alone=True)], {}
    if record["raster"] is not None:
        places["raster"] = len(inputs)
        inputs.append(reads.file(record["raster"]["path"], alone=True))
    if levels and record["needsLevels"]:
        places["overviews"] = len(inputs)
        inputs.append(reads.file(store.at(key, stores.OVERVIEWS), alone=True))
    return inputs, places


# -- a tile -------------------------------------------------------------------------

def tile(key, z, x, y, *, address, visitor) -> bytes:
    """The picture of the tile *z*/*x*/*y* of the source *key*, asked for from
    *address*, by a *visitor* or not. One outside the source, or with nothing in
    it, is ``map_tiles.EMPTY_TILE``. Refuses a source that is gone, 404; a block
    that cannot be read, 422; and one that cannot be read now, 503."""
    store = the_store()
    record = store.record(key)
    if record is None:
        raise ReadRefused(404, "not-found", "it is not open here any more; ask for its map tiles again")
    _still_there(store, key, record)
    if not map_tiles.on_the_grid(z, x, y) or z > record["maxZoom"] or not map_tiles.meets(record["bounds"], z, x, y):
        return map_tiles.EMPTY_TILE
    store.asked_for(key)
    block = z, *map_tiles.block_of(z, x, y)[:2]
    tiles = store.block(key, block)
    if tiles is None:
        tiles = _block(store, key, record, block, address, visitor)
    return tiles[(y - block[2]) * map_tiles.BLOCK + (x - block[1])] or map_tiles.EMPTY_TILE


def _block(store, key, record, block, address, visitor) -> list:
    """The tiles of the *block* of the source *key*, read by one of the requests
    that ask for it at once, in a place of the map tiles' own."""
    isolation = _isolation()
    if not _ready(store, key, record, isolation, address, visitor):
        raise ReadRefused(503, "preparing", _PREPARING)

    def read():
        # Another request's read may have ended as this one's place came.
        return store.block(key, block) or _read_block(store, key, record, block, isolation)

    _refuse_a_failed_block(store, key, block)
    try:
        return runner.map_tile_places(isolation).block((key, *block), read, address=address, visitor=visitor)
    except NoPlace:
        raise ReadRefused(503, "too-busy", "too many map tiles are being read now") from None


def _refuse_a_failed_block(store, key, block) -> None:
    failed = store.failure(key, block)
    if failed is not None:
        status, words = failed
        raise ReadRefused(status, "failed" if status == 422 else "too-slow", words)


def _read_block(store, key, record, block, isolation) -> list:
    """Read the *block* of the source *key*, and keep its tiles, or why it cannot
    be read."""
    _refuse_a_failed_block(store, key, block)
    z, x, y = block
    _x, _y, columns, rows = map_tiles.block_of(z, x, y)
    inputs, places = _inputs(store, key, record, levels=True)
    options = {"z": z, "x": x, "y": y, "columns": columns, "rows": rows, **places}
    try:
        with contextlib.closing(
            _read("map_tiles.block", inputs, options, isolation, record["account"], record["owners"]),
        ) as result:
            tiles = _tiles_in(result, x, y, columns, rows)
        _still_there(store, key, record)
    except ReadRefused as refused:
        raise _noted(store, key, record, block, refused) from None
    with _lock:
        _slow_once.discard((key, block))
    try:
        store.keep_block(key, block, tiles)
        store.keep_within(stores.most_bytes(), serving=key)
    except OSError as exc:
        _log(f"a block of map tiles was not kept: {exc.strerror or exc}")
    return tiles


def _noted(store, key, record, block, refused) -> ReadRefused:
    """What a request for a tile of *block* is refused with, whose read was
    *refused*, once that is noted:

    - a source goes with its raster, or with a file of its collection, and one
      whose levels went, to make room, as they were read is prepared again:
      neither says anything of the block;
    - a second time-out keeps the block from being read for a while;
    - a block of a GeoTIFF that cannot be read, or not in the memory a read may
      use, is not read again: one that is repaired is another source. One of a
      collection, or of a raster that may read other files, is, after a while,
      since a bucket's file may read later, and so is one whose read *failed*
      for a reason only the log tells."""
    if refused.code == "gone":
        store.remove(key)
    elif refused.code == "too-slow":
        with _lock:
            twice = (key, block) in _slow_once
            if len(_slow_once) > 10_000:
                _slow_once.clear()
            (_slow_once.discard if twice else _slow_once.add)((key, block))
        if twice:
            store.fail(key, str(refused), status=503, block=block, lapses=TRY_AGAIN_SECONDS)
    elif refused.code == "not-found" or refused.status == 422:
        _still_there(store, key, record)
        if refused.code == "not-found" or not store.is_ready(key, record):
            return ReadRefused(503, "preparing", _PREPARING)
        raster = record["raster"]
        for_good = refused.code != "failed" and raster is not None and _is_a_geotiff(raster["path"])
        store.fail(key, str(refused), block=block, lapses=None if for_good else TRY_AGAIN_SECONDS)
        return ReadRefused(422, "failed", str(refused))
    return refused


def _tiles_in(result, x, y, columns, rows) -> list:
    """The tiles a block's read made, row by row, as ``MapTileStore.block`` gives
    them. Refuses, 422, a file of the read's that is no picture, or no file of its
    own."""
    made, tiles = set(result.files), []
    for place in range(map_tiles.BLOCK ** 2):
        row, column = divmod(place, map_tiles.BLOCK)
        name = f"{x + column}-{y + row}.webp"
        if row >= rows or column >= columns or name not in made:
            tiles.append(b"")
            continue
        with _file_made(result, name) or contextlib.nullcontext() as handle:
            picture = b"" if handle is None else handle.read(MOST_TILE_BYTES + 1)
        if len(picture) > MOST_TILE_BYTES or picture[:4] != b"RIFF" or picture[8:12] != b"WEBP":
            raise ReadRefused(422, "failed", "reading this part of it made no picture")
        tiles.append(picture)
    return tiles


# -- what every read shares ------------------------------------------------------------

def _isolation():
    """The isolation this server makes its reads with (``reads.own_isolation``),
    None for its own process."""
    try:
        return reads.own_isolation()
    except ReadRefused as refused:
        raise _cannot_now(refused) from None


def _answer_of(result) -> dict:
    """The answer of the read *result*, whatever it answered, as an object."""
    return result.json if isinstance(result.json, dict) else {}


def _file_made(result, name):
    """The file *name* the read *result* made, opened, following no link; None
    when it made no file of its own by that name."""
    try:
        return result.open(name)
    except reads.ReadFailed:
        return None
    except OSError as exc:
        if exc.errno in reads.CANNOT_OPEN_NOW:
            raise _not_now(exc) from exc
        return None


def _read(kind, inputs, options, isolation, account, owners, *, launched=False, advice=None):
    """The read *kind* (``reads.read``) for *account*, which reads *owners*' files
    too: in a child under *isolation*, else in this process, where a read that is
    *launched* is made in the launch folder, as one that names files from there is.
    Raises ``ReadRefused`` in the words of map tiles, with *advice* after those of
    a read that takes too much, and ``KeyError`` for an output that is not there."""
    here = chdir_locked(os.environ.get("CURIO_LAUNCH_CWD")) if launched and isolation is None \
        else contextlib.nullcontext()
    try:
        with here:
            return reads.read(
                kind, inputs, options, isolation=isolation, user_key=account, library_keys=owners,
            )
    except (ReadRefused, reads.ReadFailed) as exc:
        raise _in_words(exc, kind, isolation, f"; {advice}" if advice else "") from exc


def _in_words(exc, kind, isolation, advice) -> ReadRefused:
    """The refusal of map tiles for *exc*, which ended a read of the kind
    *kind*: ``too-slow`` past its time, ``too-large`` past its memory, the
    read's own refusal, or ``failed`` for a reason only the log tells."""
    doing, reason = _DOING[kind], getattr(exc, "reason", None)
    if reason in ("timeout", "cpu"):
        seconds = runner.read_timeout(isolation, kind)
        return ReadRefused(503, "too-slow", f"{doing} takes longer than {seconds:g} s{advice}")
    if reason == "oom" or (getattr(exc, "meta", None) or {}).get(reads.OUT_OF_MEMORY):
        # With isolation off a read has no limit: this machine had no more then.
        code = "failed" if isolation is None else "too-large"
        return ReadRefused(422, code, f"{doing} needs more memory than map tiles may use{advice}")
    if isinstance(exc, ReadRefused):
        if exc.status == 503 and exc.code != "unavailable":
            return _cannot_now(exc)
        if exc.status in (404, 422, 503):
            words = stores.without_keys(str(exc))
            if words.startswith(_NOT_READ):
                words = f"it cannot be read: {words[len(_NOT_READ):]}"
            return ReadRefused(exc.status, exc.code, words if ". " in words else words.removesuffix("."))
    _log(f"{doing} failed: {exc}")
    return ReadRefused(422, "failed", _FAILED.format(doing))


def _cannot_now(refused) -> ReadRefused:
    """The refusal of map tiles for *refused*, a read that this server could not
    make then, whose words are for its log."""
    _log(f"a read could not be made: {refused}")
    return ReadRefused(503, "unavailable", "the sandbox cannot read it now; try again in a moment")


def _still_there(store, key, record) -> None:
    """Refuse the source *key*, 404 ``gone``, and remove it, when its raster's file
    is gone or is another than the one it was opened from. A collection's files
    are looked at as they are read."""
    if record["raster"] is None:
        return
    try:
        changed = _changed(record["raster"])
    except OSError as exc:
        raise _not_now(exc) from exc
    if changed:
        store.remove(key)
        raise ReadRefused(404, "gone", "its file is gone, or has changed since the map opened it")


def _changed(file) -> bool:
    """Whether *file*, ``{path, size, mtimeNs}``, is gone, or another file than the
    one it was."""
    try:
        found = os.stat(file["path"])
    except (FileNotFoundError, NotADirectoryError):
        return True
    return (found.st_size, found.st_mtime_ns) != (file["size"], file["mtimeNs"])


def _not_now(exc) -> ReadRefused:
    return ReadRefused(503, "unavailable", f"it cannot be read now: {exc.strerror or type(exc).__name__}")


def _log(words) -> None:
    """A line of the sandbox's log, with no source's key in it."""
    print(f"[sandbox /map-tiles] {stores.without_keys(words)}", file=sys.__stderr__, flush=True)


# -- the sweep ----------------------------------------------------------------------

def sweep() -> int:
    """Remove each source whose raster, or one of whose files, is gone or changed,
    and each nobody asked for in ``map_tile_store.UNUSED_DAYS``. Returns how
    many went."""
    store = the_store()

    def gone(key, record):
        if record["raster"] is not None:
            return _changed(record["raster"])
        source = store.source(key)
        return source is None or any(map(_changed, source["files"]))

    return store.sweep(gone)
