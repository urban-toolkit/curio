"""What the sandbox's routes answer of map tiles, and for whom, asked as the
backend asks them (``app/map_tiles.py``).

- An output is opened for its reader, and what was opened names the folder
  that is kept: one that is not there for its reader reaches none, readers of
  one file share theirs, which is read for no account, and a layer over other
  files has one for each account.
- Of a table of raster files, only their ids are read. Where the files are is
  the backend's to say, in a second call.
- A raster is ready as it is opened, a large one once its levels are made, for
  which no request waits.
- What is kept of a raster goes with its file, and no run of a node reaches it.

A test that takes ``sandbox`` runs twice: its reads made in this process, as
with isolation off, and each in a process of its own. ``test_map_tile_load.py``
has many requests at once, reads that fail and folders that are full. What this
change adds is imported by each test, so a checkout without it fails each on its
own.
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import threading
import time
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import pytest

from .test_isolation_accounts import (  # noqa: F401 - two_accounts is a fixture
    _answers,
    _run,
    _sandbox_of,
    _tries,
    two_accounts,
)
from .test_map_tile_collections import _collection, _scenes_in
from .test_map_tiles import CORNER, ZOOM, _flat, _naming, _placed, _write

#: How long a test waits for what must happen, in seconds.
LONG = 60

RED, GREEN, BLUE, YELLOW = (220, 30, 30), (30, 200, 30), (30, 30, 210), (240, 230, 20)

#: What an output that is not there for its reader is answered.
NOT_THERE = 404, {"error": "not-found", "message": "it is not there any more; run the node that makes it again"}


class Held:
    """The reads of a kind that a test holds as they begin: *began* counts
    them, and *go* lets them go. Each holds its place for longer than a test
    waits, so what must run beside it cannot run after it instead."""

    def __init__(self):
        self.began, self.go = threading.Semaphore(0), threading.Event()

    def __call__(self):
        self.began.release()
        assert self.go.wait(2 * LONG), "the test never let this read go"


class Reads:
    """``reads.read``, *real*, as the sandbox calls it. ``made`` lists each
    read's kind, the account it is made for and the owners whose files it reads
    too. ``before`` and ``after`` hold what is called as a read of a kind
    begins, in its place, and as it ends."""

    def __init__(self, real):
        self.real, self.made, self.before, self.after = real, [], {}, {}

    def __call__(self, kind, inputs, options=None, **how):
        self.made.append((kind, how.get("user_key"), how.get("library_keys")))
        self.before.get(kind, lambda: None)()
        result = self.real(kind, inputs, options, **how)
        self.after.get(kind, lambda: None)()
        return result

    def kinds(self):
        return [kind for kind, _account, _owners in self.made]

    def hold(self, kind) -> Held:
        """Hold the reads of *kind* from now on."""
        self.before[kind] = Held()
        return self.before[kind]

    def let_go(self):
        for each in self.before.values():
            if isinstance(each, Held):
                each.go.set()


class Sandbox:
    """The routes of a sandbox launched from *folder*, whose isolation is
    *config*, or off, and what a node of it stored. *reads* are its reads."""

    def __init__(self, folder, reads, config=None):
        self.folder, self.reads, self.config = Path(folder), reads, config

    # -- what is there --

    def stored(self, *values, session="mine"):
        """The output a Python node of *session* returned: a raster, by its
        path, or a table; several of them as a tuple."""
        import rasterio

        from utk_curio.sandbox.util.parsers import save_to_duckdb

        values = [rasterio.open(value) if isinstance(value, Path) else value for value in values]
        try:
            return save_to_duckdb(tuple(values) if len(values) > 1 else values[0], session_id=session)
        finally:
            for value in values:
                if hasattr(value, "close"):
                    value.close()

    @property
    def store(self):
        from utk_curio.sandbox.app import map_tiles

        return map_tiles.the_store()

    @property
    def places(self):
        from utk_curio.sandbox.isolation import runner

        return runner.map_tile_places(self.config)

    def sources(self):
        """The folders kept for map tiles, each named for its source's key."""
        folder = self.folder / "data" / "map-tiles"
        return sorted(os.listdir(folder)) if folder.is_dir() else []

    # -- what it answers --

    def ask(self, method, path, **request):
        """The answer of a route to *request*: its status, its body, as the
        value of its JSON or as it is, and its headers."""
        from utk_curio.sandbox.app import app

        with app.test_client().open(path, method=method, **request) as response:
            body = response.get_json() if response.mimetype == "application/json" else response.get_data()
            return response.status_code, body, response.headers

    def opening(self, name, *, session="mine", account=None, **body):
        """The status and the body of the opening of the output *name*."""
        headers = {"X-Curio-Session": session, **({"X-Curio-Account": account} if account else {})}
        status, answer, sent = self.ask(
            "POST", "/map-tiles/open", json={"fileName": name, "address": "here", **body}, headers=headers,
        )
        _holds_no_key(sent, answer.get("key"))
        return status, answer

    def ready(self, name, **asked):
        """The answer of the opening of the output *name*, once it is ready."""
        status, answer = self.opening(name, **asked)
        if status == 202:
            assert self.places.wait_for_builds(LONG), "its levels were never made"
            status, answer = self.opening(name, **asked)
        assert (status, answer.get("state")) == (200, "ready"), answer
        return answer

    def tile(self, key, z, x, y, *, address="here", visitor=False):
        """The status and the body of a tile of the source *key*."""
        headers = {"X-Curio-Map-Tiles": key, "X-Curio-Map-Tiles-Address": address}
        if visitor:
            headers["X-Curio-Map-Tiles-Visitor"] = "1"
        status, body, sent = self.ask("GET", f"/map-tiles/tile?z={z}&x={x}&y={y}", headers=headers)
        _holds_no_key(sent, key)
        assert sent["Content-Type"] == ("image/webp" if status == 200 else "application/json"), body
        return status, body

    def pixel(self, key, z, x, y, at=(40, 40), **asked):
        """The pixel *at* a column and a row of a tile: red, green, blue and
        alpha."""
        from PIL import Image

        status, body = self.tile(key, z, x, y, **asked)
        assert status == 200, body
        with Image.open(io.BytesIO(body)) as picture:
            return picture.convert("RGBA").getpixel(at)

    def color(self, key, z=ZOOM):
        """The pixel of zoom *z*, from three zooms up from :data:`ZOOM`, that is
        40 across and 40 down from the corner the tests' rasters start at."""
        return self.pixel(key, z, *(int(place * 2.0 ** (z - ZOOM)) for place in CORNER))

    def sweep(self):
        """What the store's sweep of a week answers."""
        week_ago = int(time.time() * 1000) - 7 * 24 * 3600 * 1000
        status, body, _sent = self.ask("POST", "/artifacts/sweep", json={"madeBefore": week_ago})
        assert status == 200, body
        return body


def _holds_no_key(sent, key):
    """Check the headers *sent*: none that the backend would pass on to the
    page (``X-Curio-``), and none that holds *key*."""
    told = [name for name, value in sent.items() if name.lower().startswith("x-curio-") or (key and key in value)]
    assert not told, told


def _refused(status, error, message):
    return status, {"error": error, "message": message}


def _near(pixel, color):
    """Whether *pixel* is *color* as a WebP keeps it, and solid."""
    return pixel[3] == 255 and max(abs(one - other) for one, other in zip(pixel, color)) <= 6


def _large(path, *color):
    """A new raster of *color* at *path*, long enough to need levels made."""
    return _write(path, np.stack([np.full((700, 2100), value, "uint8") for value in color]))


def _layer(path, cells):
    """*path*, a new VRT of one band over the raster at *cells*, whose folder
    it does not lie in."""
    placed = ", ".join(str(value) for value in _placed().to_gdal())
    path.write_text(
        f'<VRTDataset rasterXSize="256" rasterYSize="256"><SRS>EPSG:3857</SRS><GeoTransform>{placed}</GeoTransform>'
        '<VRTRasterBand dataType="Byte" band="1"><SimpleSource>'
        f'<SourceFilename relativeToVRT="0">{escape(str(cells))}</SourceFilename><SourceBand>1</SourceBand>'
        "</SimpleSource></VRTRasterBand></VRTDataset>",
        encoding="utf-8",
    )
    os.chmod(path, 0o644)
    return path


def _a_collection(sandbox, monkeypatch):
    """The rows of a collection of three files (``_scenes_in``) in the Data
    Catalog's folder, the files, and where the backend says they are."""
    from utk_curio.sandbox.app import api

    folder = sandbox.folder / "datasets" / "scenes"
    files = _scenes_in(folder)
    with monkeypatch.context() as added:
        # An add describes its files in processes of their own.
        added.setattr(api, "_isolation_state", False)
        table, index, entry = _collection(folder, files)
    return table, files, {
        "collections": {"scenes": entry}, "indexes": {"scenes": str(index)}, "opensAs": {"account": None, "owners": []},
    }


@contextlib.contextmanager
def _sandbox_in(folder, monkeypatch, config=None):
    """The :class:`Sandbox` launched from *folder*. Its builds end before its
    folder goes."""
    from utk_curio.sandbox import reads

    monkeypatch.delenv("CURIO_MAP_TILES_MAX_GB", raising=False)
    sandbox = Sandbox(folder, Reads(reads.read), config)
    monkeypatch.setattr(reads, "read", sandbox.reads)
    try:
        yield sandbox
    finally:
        sandbox.reads.let_go()
        sandbox.places.wait_for_builds(LONG)


@pytest.fixture
def here(workspace, monkeypatch):
    """A sandbox whose isolation is off: its reads are made in this process,
    which has the places of 4 read slots for them."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner

    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setattr(runner, "_places_here", None)
    monkeypatch.setenv("CURIO_READ_PARALLELISM", "4")
    with _sandbox_in(workspace, monkeypatch) as sandbox:
        yield sandbox


@pytest.fixture
def in_children(read_children, monkeypatch):
    """A sandbox whose isolation is on, of 4 read slots: each of its reads is
    made in a process of its own."""
    with _sandbox_in(read_children.folder, monkeypatch, read_children.config) as sandbox:
        yield sandbox


@pytest.fixture(params=["here", "in_children"])
def sandbox(request):
    return request.getfixturevalue(request.param)


# -- what an opening answers -----------------------------------------------------

def test_a_raster_is_ready_as_it_is_opened(sandbox):
    """Its answer says where it lies, on the web map and in degrees, how deep
    it is drawn, and whom its own tags credit."""
    from utk_curio.common import map_tiles

    path = _write(sandbox.folder / "roofs.tif", _flat(200, 100, 50), tags={"TIFFTAG_COPYRIGHT": "A city, 2024"})
    status, answer = sandbox.opening(sandbox.stored(path))

    assert status == 200, answer
    key, degrees = answer.pop("key"), answer.pop("degrees")
    assert re.fullmatch("[0-9a-f]{64}", key)
    assert answer == {
        "state": "ready", "bounds": pytest.approx(map_tiles.tile_box(ZOOM, *CORNER), abs=0.01), "minZoom": 0,
        "maxZoom": ZOOM + 1, "tileSize": 256, "credit": "A city, 2024", "collections": [], "oneFile": True,
    }
    corners = [*map_tiles.web_position(*degrees[:2]), *map_tiles.web_position(*degrees[2:])]
    assert corners == pytest.approx(answer["bounds"], abs=0.01)
    assert _near(sandbox.color(key), (200, 100, 50))


def test_a_tile_outside_a_source_is_see_through_with_no_read(here):
    from utk_curio.common.map_tiles import EMPTY_TILE

    key = here.ready(here.stored(_write(here.folder / "roofs.tif", _flat(90))))["key"]
    x, y = CORNER
    for tile in (
        (ZOOM, x - 2, y), (ZOOM, x, y + 2), (0, 0, 1), (3, 0, -1), (-1, 0, 0),
        # Deeper than its cells are drawn.
        (ZOOM + 2, 4 * x, 4 * y),
    ):
        assert here.tile(key, *tile) == (200, EMPTY_TILE), tile
    assert here.reads.kinds() == ["map_tiles.open"]


def test_a_large_raster_is_being_prepared_until_its_levels_are_made(sandbox):
    """No request waits for them, and nothing is written to its file or beside
    it. They are made once, whoever asks meanwhile."""
    folder = sandbox.folder / "made"
    folder.mkdir()
    path = _large(folder / "city.tif", 30, 60, 90)
    before = path.read_bytes(), path.stat().st_mtime_ns
    output = sandbox.stored(path)
    build = sandbox.reads.hold("map_tiles.overviews")

    status, preparing = sandbox.opening(output)

    key = preparing["key"]
    assert (status, preparing) == (202, {"state": "preparing", "key": key})
    assert build.began.acquire(timeout=LONG), "nothing made its levels"
    assert sandbox.opening(output) == (202, preparing)
    assert sandbox.tile(key, ZOOM, *CORNER) == _refused(503, "preparing", "it is being prepared for the map")
    build.go.set()
    assert sandbox.ready(output)["key"] == key
    assert _near(sandbox.color(key), (30, 60, 90)) and _near(sandbox.color(key, ZOOM - 3), (30, 60, 90))
    assert sandbox.reads.kinds().count("map_tiles.overviews") == 1
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert os.listdir(folder) == ["city.tif"]


def test_a_large_raster_with_smaller_copies_of_its_own_is_ready_as_it_is_opened(sandbox):
    """A COG has them, so no level is made for it."""
    import rasterio.shutil

    path = sandbox.folder / "cog.tif"
    rasterio.shutil.copy(str(_large(sandbox.folder / "plain.tif", *GREEN)), str(path), driver="COG")

    status, answer = sandbox.opening(sandbox.stored(path))

    assert (status, answer.get("state")) == (200, "ready"), answer
    assert _near(sandbox.color(answer["key"], ZOOM - 3), GREEN)
    assert sandbox.reads.kinds() == ["map_tiles.open", "map_tiles.block"]


def test_a_part_of_an_output_is_opened_by_its_place(sandbox):
    output = sandbox.stored(
        _write(sandbox.folder / "red.tif", _flat(*RED)), _write(sandbox.folder / "green.tif", _flat(*GREEN)),
    )
    red, green = (sandbox.color(sandbox.ready(output, part=part)["key"]) for part in (0, 1))

    assert _near(red, RED) and _near(green, GREEN)
    assert sandbox.opening(output, part=2) == _refused(404, "not-found", "it has no part 2")
    assert sandbox.opening(output) == _refused(
        422, "not-a-raster", "it is neither a raster nor the rows of a raster collection")


def test_a_saved_outputs_file_is_opened_first(sandbox):
    """Whatever the store holds by that name, and the store's when there is no
    such file."""
    saved = _write(sandbox.folder / "saved.tif", _flat(*GREEN))
    output = sandbox.stored(_write(sandbox.folder / "stored.tif", _flat(*RED)))

    of_the_file = sandbox.ready(output, savedPath=str(saved))
    assert _near(sandbox.color(of_the_file["key"]), GREEN)
    assert sandbox.ready("1700000000000_abcdef01", savedPath=str(saved)) == of_the_file
    saved.unlink()
    assert _near(sandbox.color(sandbox.ready(output, savedPath=str(saved))["key"]), RED)


def test_a_request_of_another_shape_is_refused(here):
    output = here.stored(_write(here.folder / "roofs.tif", _flat(90)))

    for body, words in (
        (None, "a request to open map tiles is a JSON object"), ([], "a request to open map tiles is a JSON object"),
        ({}, "fileName names the output"), ({"fileName": 7}, "fileName names the output"),
        ({"part": -1}, "part is a whole number from 0"), ({"part": True}, "part is a whole number from 0"),
        ({"part": "1"}, "part is a whole number from 0"), ({"savedPath": 7}, "savedPath is a path"),
        ({"collections": []}, "collections and indexes are objects, by the collection's id"),
        ({"collections": {}}, "collections and indexes are objects, by the collection's id"),
        ({"opensAs": "1"}, "opensAs is an object"),
        ({"opensAs": {"account": 1}}, "opensAs names an account, and its owners in a list"),
        ({"opensAs": {"account": "1", "owners": "2"}}, "opensAs names an account, and its owners in a list"),
    ):
        asked = {"fileName": output, **body} if body and "fileName" not in body else body
        assert here.ask("POST", "/map-tiles/open", json=asked)[:2] == _refused(400, "bad-request", words), body
    for query in ("", "z=1&x=2", "z=1&x=2&y=a", "z=1.5&x=2&y=3"):
        assert here.ask("GET", f"/map-tiles/tile?{query}")[:2] == _refused(
            400, "bad-request", "z, x and y are whole numbers"), query
    assert here.reads.made == []


# -- a table of raster files --------------------------------------------------------

def test_a_table_of_raster_files_is_opened_in_two_calls(sandbox, monkeypatch):
    """The first tells its collections and opens none of their files."""
    table, _files, where = _a_collection(sandbox, monkeypatch)
    output = sandbox.stored(table)

    assert sandbox.opening(output) == (200, {"state": "collections", "collections": ["scenes"]})
    assert (sandbox.reads.kinds(), sandbox.sources()) == (["map_tiles.open"], [])

    answer = sandbox.ready(output, **where)
    assert (answer["collections"], answer["credit"], answer["maxZoom"]) == (["scenes"], None, ZOOM + 1)
    assert answer["oneFile"] is False
    x, y = CORNER
    seen = [sandbox.pixel(answer["key"], ZOOM, *tile) for tile in (
        (x, y, (40, 40)), (x, y, (160, 40)), (x + 1, y, (80, 40)),
    )]
    assert _near(seen[0], RED) and _near(seen[1], GREEN) and _near(seen[2], BLUE), seen


def test_a_photo_that_comes_as_map_tiles_is_told_by_its_datasets_id(sandbox, monkeypatch):
    """Its one row, as ``curio_load_collection`` gives it, is a raster's with a
    file's id and no path. Nothing of the photo is opened."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.collections import make_collection_helpers

    from .test_collection_helpers import write_index
    from .test_source_tiles import NORTH_WEST, PHOTO

    row = {
        "file_id": NORTH_WEST.file_id, "relpath": "photo", "name": "A photo", "ext": "tiles", "kind": "raster",
        "zoom": NORTH_WEST.z,
    }
    index = write_index(sandbox.folder / "photo.parquet", [row], geo=True)
    helpers = make_collection_helpers(lambda _id: str(index), {PHOTO: {"kind": "rasters"}}, None)
    with monkeypatch.context() as in_a_node:
        # A node reads the index in a process of its own.
        in_a_node.setattr(api, "_isolation_state", False)
        photo = helpers["curio_load_collection"](PHOTO)
    assert photo[["kind", "ext", "path"]].values.tolist() == [["raster", "tiles", None]]

    assert sandbox.opening(sandbox.stored(photo)) == (200, {"state": "collections", "collections": [PHOTO]})
    assert (sandbox.reads.kinds(), sandbox.sources()) == (["map_tiles.open"], [])


def test_the_tiles_a_node_downloaded_of_a_photo_are_no_raster(sandbox):
    """Each row of the table ``curio_load_tiles`` gives is a picture's, though
    it names the photo's dataset too."""
    from .test_source_tiles import NORTH_EAST, NORTH_WEST, PHOTO, loader, named, photo_row

    tiles = loader(named(NORTH_WEST, NORTH_EAST), zoom=16)(photo_row(), zoom=16)
    assert tiles[["kind", "dataset_id"]].values.tolist() == [["image", PHOTO]] * 2

    assert sandbox.opening(sandbox.stored(tiles)) == _refused(
        422, "not-a-raster", "it is neither a raster nor the rows of a raster collection")
    assert (sandbox.reads.kinds(), sandbox.sources()) == (["map_tiles.open"], [])


def test_a_planted_path_or_no_data_value_opens_nothing(sandbox, monkeypatch):
    """A table with the path of another raster beside each id, and a no-data
    value, is answered as the ids alone are, by a key that is of every file and
    value its source was opened with."""
    table, _files, where = _a_collection(sandbox, monkeypatch)
    yellow = _write(sandbox.folder / "datasets" / "scenes" / "yellow.tif", _flat(*YELLOW, side=128), nodata=0)
    ids = table[["dataset_id", "file_id"]]
    planted = ids.assign(path=str(yellow), relpath="yellow.tif", nodata=30.0)

    plain, answer = (sandbox.ready(sandbox.stored(rows), **where) for rows in (ids, planted))

    assert answer == plain
    assert _near(sandbox.color(answer["key"]), RED)


def test_a_collection_whose_files_cannot_be_read_is_refused(here, monkeypatch):
    """When the backend has no place for it, when its bucket is down, when its
    index is in no folder a read is made from, and when a file is missing.
    Nothing is kept of it."""
    table, files, where = _a_collection(here, monkeypatch)
    output, entry = here.stored(table), where["collections"]["scenes"]
    elsewhere = here.folder / "scenes.parquet"
    elsewhere.write_bytes(Path(where["indexes"]["scenes"]).read_bytes())

    for given, refused in (
        ({"collections": {}, "indexes": {}}, _refused(422, "not-available", (
            "its collection 'scenes' is not available in this environment; "
            "add it again if the Discovery Catalog still has it, then run the node that loads it"))),
        ({"collections": {"scenes": {**entry, "unavailable": "the mount is down"}}}, _refused(503, "unavailable", (
            "its collection 'scenes' is read in place from its bucket, which cannot be read now: the mount is down"))),
        ({"indexes": {"scenes": str(elsewhere)}}, _refused(422, "not-available", (
            "the index of its collection 'scenes' is not in a folder this sandbox reads from"))),
    ):
        assert here.opening(output, **{**where, **given}) == refused
    files[2].unlink()
    assert here.opening(output, **where) == _refused(422, "files-missing", (
        "1 of its 3 files is not on this machine yet: blue.tif; cache the collection's files first"))
    assert here.sources() == []


# -- whose it is ------------------------------------------------------------------

def test_an_output_that_is_not_there_for_its_reader_reaches_nothing(sandbox):
    """Another session's, one nobody made, a file's path, one that was
    forgotten, and one whose file is gone."""
    from utk_curio.common.kept_sessions import new_session_id

    path, gone = (_write(sandbox.folder / name, _flat(90)) for name in ("roofs.tif", "gone.tif"))
    output, no_more, session = sandbox.stored(path), sandbox.stored(gone), new_session_id()
    gone.unlink()
    forgotten = sandbox.stored(path, session=session)
    assert sandbox.ask("POST", "/artifact-sessions/forget", json={"sessionIds": [session]})[1] == {"forgotten": 1}

    for name, reader in (
        (output, "another"), ("1700000000000_abcdef01", "mine"), (str(path), "mine"), (f"../{path.name}", "mine"),
        (forgotten, session), (no_more, "mine"),
    ):
        assert sandbox.opening(name, session=reader) == NOT_THERE, name
    assert sandbox.sources() == []


def test_readers_of_one_file_share_what_is_kept_of_it(here):
    """Of two sessions and two accounts, and of an output saved with it."""
    path = _write(here.folder / "roofs.tif", _flat(90))
    mine, hers = here.stored(path), here.stored(path, session="hers")

    keys = [
        here.ready(mine, account="1")["key"], here.ready(hers, session="hers", account="2")["key"],
        here.ready("1700000000000_abcdef01", savedPath=str(path))["key"],
    ]

    assert len(set(keys)) == 1 and here.sources() == keys[:1]


def _half_as_large(path, *color):
    """A new raster of *color* at *path*, of half as many cells on a side as
    :func:`_large`'s, with smaller copies of its own: GDAL takes it for the
    smaller copies of that one, once that one's tags name it."""
    return _write(path, np.stack([np.full((350, 1050), value, "uint8") for value in color]), levels=(2, 4))


def _drawn_from_its_own_file(sandbox, output, order):
    """Check that *output*, a green raster of :func:`_large`'s, is drawn green
    for each account of *order*, one after the other: at its deepest zoom, and
    at those that are read from its levels. What is kept of it names no account,
    and is read for none."""
    for account in order:
        answer = sandbox.ready(output, account=account)
        seen = {z: sandbox.color(answer["key"], z) for z in range(ZOOM - 3, answer["maxZoom"] + 1)}
        assert all(_near(pixel, GREEN) for pixel in seen.values()), (account, seen)
    [key] = sandbox.sources()
    record = sandbox.store.record(key)
    assert (record["account"], record["owners"]) == (None, [])
    made = {(kind, account, *owners) for kind, account, owners in sandbox.reads.made if kind != "map_tiles.open"}
    assert made == {("map_tiles.overviews", None), ("map_tiles.block", None)}


@pytest.mark.parametrize("item", ["OVERVIEW_FILE", "overview_file"])
@pytest.mark.parametrize("order", [["1", "2"], ["2", "1"]], ids="-then-".join)
def test_a_geotiff_whose_tags_name_another_file_is_drawn_from_its_own(sandbox, order, item):
    """The other, a red one, is named as the file its smaller copies are in."""
    red = _half_as_large(sandbox.folder / "red.tif", *RED)
    path = _naming(_large(sandbox.folder / "city.tif", *GREEN), red, item)

    _drawn_from_its_own_file(sandbox, sandbox.stored(path), order)


@pytest.mark.parametrize("order", [["1", "2"], ["2", "1"]], ids="-then-".join)
def test_what_is_kept_of_a_layer_over_other_files_is_one_accounts(here, order):
    """A VRT may read files that one account can open and another cannot, so
    each account that opens it has a folder of its own, whoever is first, and
    its tiles are read for that account again."""
    cells = _write(here.folder / "cells.tif", _flat(90))
    output = here.stored(_layer(here.folder / "layer.vrt", cells))

    answers = [here.ready(output, account=account) for account in (*order, "2,1")]

    keys = [answer["key"] for answer in answers]
    assert not any(answer["oneFile"] for answer in answers)
    assert len(set(keys)) == 3 and here.sources() == sorted(keys)
    here.reads.made.clear()
    assert all(_near(here.color(key), (90, 90, 90)) for key in keys)
    # The last is account 2's, reading account 1's files too.
    assert here.reads.made == [("map_tiles.block", *who) for who in ((order[0], []), (order[1], []), ("2", ["1"]))]


def _a_file_of_41(two_accounts, write):
    """The raster *write* writes at the path it is handed, made account 41's:
    a read made for that account opens it."""
    folder = two_accounts.drop / "sources-41"
    folder.mkdir()
    cells = write(folder / "cells.tif")
    for path, mode in ((cells, 0o640), (folder, 0o710)):
        os.chown(path, 2_000_041, 2_000_041)
        os.chmod(path, mode)
    return cells


@pytest.mark.parametrize("order", [["41", "42"], ["42", "41"]], ids="-then-".join)
def test_a_geotiff_whose_tags_name_a_file_of_41_is_drawn_from_its_own_for_each_account(
    two_accounts, monkeypatch, order,
):
    """Whichever opens it first. Each read runs as the system account of whom it
    is for."""
    _sandbox_of(two_accounts, monkeypatch)
    red = _a_file_of_41(two_accounts, lambda path: _half_as_large(path, *RED))
    path = _naming(_large(two_accounts.base / "city.tif", *GREEN), red)
    os.chmod(path, 0o644)
    with _sandbox_in(two_accounts.base, monkeypatch, two_accounts.config) as sandbox:
        _drawn_from_its_own_file(sandbox, sandbox.stored(path), order)


@pytest.mark.parametrize("order", [["41", "42"], ["42", "41"]], ids="-then-".join)
def test_a_layer_over_an_accounts_private_file_is_drawn_for_that_account_alone(two_accounts, monkeypatch, order):
    """And for an editor she invited, who reads her files. Each read runs as
    the system account of its account."""
    _sandbox_of(two_accounts, monkeypatch)
    cells = _a_file_of_41(two_accounts, lambda path: _write(path, _flat(90)))
    with _sandbox_in(two_accounts.base, monkeypatch, two_accounts.config) as sandbox:
        output = sandbox.stored(_layer(two_accounts.base / "layer.vrt", cells))

        answers = {account: sandbox.opening(output, account=account) for account in order}

        assert answers["42"] == _refused(422, "unreadable", (
            "it reads cells.tif, which cannot be opened for this account"))
        key = answers["41"][1]["key"]
        assert sandbox.sources() == [key] and _near(sandbox.color(key), (90, 90, 90))
        editors = sandbox.ready(output, account="42,41")["key"]
        assert editors != key and _near(sandbox.color(editors), (90, 90, 90))


def test_a_run_of_a_node_reaches_nothing_that_is_kept_for_map_tiles(two_accounts, monkeypatch):
    """Not even of its own account's raster, which the reads made for that
    account are handed."""
    _sandbox_of(two_accounts, monkeypatch)
    with _sandbox_in(two_accounts.base, monkeypatch, two_accounts.config) as sandbox:
        path = _large(two_accounts.base / "city.tif", 30, 60, 90)
        os.chmod(path, 0o644)
        key = sandbox.ready(sandbox.stored(path), account="41")["key"]
        assert _near(sandbox.color(key), (30, 60, 90))
        folder = sandbox.store.folder
        [tiles] = os.listdir(folder / key / "tiles")
        files = {name: folder / key / name for name in ("record.json", "source.json", "overviews.tif")}
        files["tiles"] = folder / key / "tiles" / tiles
        assert all(path.is_file() for path in files.values())

        answers = _answers(_run(two_accounts, "41", _tries(
            sources=f"os.listdir({str(folder)!r})", source=f"os.listdir({str(folder / key)!r})",
            **{re.sub(r"\W", "_", name): f"open({str(path)!r}, 'rb').read()" for name, path in files.items()},
            written=f"open({str(folder / key / 'record.json')!r}, 'a')",
        )))

        assert answers == dict.fromkeys(
            ("sources", "source", "record_json", "source_json", "overviews_tif", "tiles", "written"), "refused")


# -- a source goes with its file ---------------------------------------------------

@pytest.mark.parametrize("change", ["written-again", "gone"])
def test_what_is_kept_of_a_raster_goes_once_its_file_is_another(here, change):
    """The map is told that it is gone, so it opens the output again."""
    path = _write(here.folder / "roofs.tif", _flat(*RED))
    output = here.stored(path)
    key = here.ready(output)["key"]
    assert _near(here.color(key), RED)
    if change == "gone":
        path.unlink()
    else:
        _write(path, _flat(*GREEN))

    assert here.tile(key, ZOOM, *CORNER) == _refused(
        404, "gone", "its file is gone, or has changed since the map opened it")
    assert here.sources() == []
    assert here.tile(key, ZOOM, *CORNER) == _refused(
        404, "not-found", "it is not open here any more; ask for its map tiles again")
    if change == "gone":
        assert here.opening(output) == NOT_THERE
    else:
        again = here.ready(output)["key"]
        assert again != key and _near(here.color(again), GREEN)


def test_what_is_kept_of_a_collection_goes_once_a_file_of_it_is_another(here, monkeypatch):
    """Found as a tile over that file is read."""
    table, files, where = _a_collection(here, monkeypatch)
    key = here.ready(here.stored(table), **where)["key"]
    _write(files[2], _flat(*YELLOW, side=64))

    assert here.tile(key, ZOOM, CORNER[0] + 1, CORNER[1]) == _refused(
        404, "gone", "blue.tif has changed since the map opened it")
    assert here.sources() == []


def test_a_raster_whose_file_changes_as_it_is_opened_is_refused_for_now(sandbox):
    """What was read of it is not kept as the file's that is there now."""
    path = _write(sandbox.folder / "roofs.tif", _flat(*RED))
    output, other = sandbox.stored(path), _write(sandbox.folder / "other.tif", _flat(*GREEN)).read_bytes()
    # Its cells are read by then, and the file is the one it was, written over.
    sandbox.reads.after["map_tiles.open"] = lambda: path.write_bytes(other)

    assert sandbox.opening(output) == _refused(503, "unavailable", "its file changed as it was opened; try again")
    assert sandbox.sources() == []

    sandbox.reads.after.clear()
    assert _near(sandbox.color(sandbox.ready(output)["key"]), GREEN)


def test_the_sweep_takes_what_is_kept_of_a_viewers_private_raster(here):
    """A kept run's raster lies in the store. Its file goes with its row once
    the run is forgotten, and the sweep takes its map tiles, and no others."""
    from utk_curio.common.kept_sessions import new_session_id
    from utk_curio.sandbox.util import staging

    keys, sessions = {}, {name: new_session_id() for name in ("hers", "another's")}
    for name, session in sessions.items():
        made = _write(here.folder / "made.tif", _flat(*RED))
        output = staging.persist_output({"kind": "raster", "path": str(made)}, session_id=session)
        keys[name] = here.ready(output, session=session)["key"]
        assert _near(here.color(keys[name]), RED)

    forgotten = here.ask("POST", "/artifact-sessions/forget", json={"sessionIds": [sessions["hers"]]})
    assert forgotten[:2] == (200, {"forgotten": 1})

    assert here.sweep() == {"forgotten": 0, "mapTiles": 1}
    assert here.sources() == [keys["another's"]]
    assert here.tile(keys["hers"], ZOOM, *CORNER)[0] == 404
    assert _near(here.color(keys["another's"]), RED)


def test_what_is_kept_of_a_saved_output_outlasts_the_stores_week(here, monkeypatch):
    """The store's row goes, and the file it is saved in is the Data
    Catalog's: its map tiles stay while that file is there."""
    from utk_curio.sandbox.util import parsers

    saved = _write(here.folder / "saved.tif", _flat(*GREEN))
    eight_days_ago = int(time.time() * 1000) - 8 * 24 * 3600 * 1000
    with monkeypatch.context() as then:
        then.setattr(parsers, "_make_id", lambda: f"{eight_days_ago}_abcdef01")
        output = here.stored(_write(here.folder / "stored.tif", _flat(*GREEN)))
    key = here.ready(output, savedPath=str(saved))["key"]

    assert here.sweep() == {"forgotten": 1, "mapTiles": 0}
    assert here.opening(output) == NOT_THERE
    assert here.ready(output, savedPath=str(saved))["key"] == key
    assert _near(here.color(key), GREEN)

    saved.unlink()
    assert here.sweep() == {"forgotten": 0, "mapTiles": 1}
    assert here.sources() == []
