"""What the sandbox answers of map tiles while many ask at once, when a read
that makes them fails, and when their folders are full (``app/map_tiles.py``).

- Requests for one block share its read, and openings of one source its build.
- What cannot be read is not read at each ask. A damaged block of a GeoTIFF, or
  one past the memory of a read, is not read again. One of a collection or of a
  raster that reads other files, one that timed out twice, one whose read died,
  and levels that could not be made are not for ten minutes. A full disk, or
  levels that went as they were read, says nothing of a raster.
- A file that did not open, for a tile, for levels or for a node's code, is read
  once it opens. Its cells are never taken for cells with no data.
- No visitor and no busy address keeps another's map waiting, nor map tiles
  another read, by the fields and headers the backend tells who asks with. No
  request waits long for a place.
- A link that a read left in place of a file is not followed.
- Past ``--map-tiles-max-gb`` the levels asked for longest ago go. They are made
  again when they are asked for, as are those a restart cut short.

``test_map_tile_places.py`` and ``test_map_tile_store.py`` hold each limit by
itself. What this change adds is imported by each test, so a checkout without it
fails each on its own.
"""
from __future__ import annotations

import contextlib
import os
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pytest

from .test_map_tile_places import A_MOMENT, SOON, _is_idle, _until, _waiting
from .test_map_tile_routes import (  # noqa: F401 - here, in_children and sandbox are fixtures
    BLUE,
    GREEN,
    LONG,
    RED,
    YELLOW,
    _a_collection,
    _large,
    _layer,
    _near,
    _refused,
    here,
    in_children,
    sandbox,
)
from .test_map_tiles import (  # noqa: F401 - the last two are fixtures
    CORNER,
    ZOOM,
    _as,
    _flat,
    _write,
    gdal_remembers,
    gdals_own_threads,
)

PREPARING = _refused(503, "preparing", "it is being prepared for the map")
TOO_BUSY = _refused(503, "too-busy", "too many map tiles are being read now")


@pytest.fixture
def pool():
    """Threads to ask from at once. One a failed test left waiting ends once
    its sandbox lets its reads go."""
    threads = ThreadPoolExecutor(40)
    yield threads
    threads.shutdown(wait=False, cancel_futures=True)


def _of_three_blocks(sandbox):
    """The key of a raster whose tiles of the zoom past :data:`ZOOM` are in
    three blocks side by side, and a tile of each."""
    path = _write(sandbox.folder / "long.tif", np.full((1, 256, 1536), 90, "uint8"))
    key = sandbox.ready(sandbox.stored(path))["key"]
    return key, [(ZOOM + 1, 2 * CORNER[0] + 4 * place, 2 * CORNER[1]) for place in range(3)]


def _later(monkeypatch, seconds):
    """Have it be *seconds* from now for what is kept of each source."""
    from utk_curio.sandbox.util import map_tile_store

    monkeypatch.setattr(map_tile_store, "time", SimpleNamespace(time=lambda: time.time() + seconds))


def _dies(reason):
    """What ends a read as it begins, for *reason*, as
    ``supervisor.classify_child_death`` calls the end of its process."""
    from utk_curio.sandbox import reads

    def read():
        raise reads.ReadStopped("This read stopped.", reason)

    return read


@contextlib.contextmanager
def _unreadable(path):
    """While the raster at *path* cannot be opened, though by its size and its
    time it is the file it was, and is again after."""
    whole, seen = path.read_bytes(), path.stat()
    try:
        path.write_bytes(bytes(len(whole)))
        os.utime(path, ns=(seen.st_atime_ns, seen.st_mtime_ns))
        yield
    finally:
        path.write_bytes(whole)
        os.utime(path, ns=(seen.st_atime_ns, seen.st_mtime_ns))


def _in_a_nodes_code(sandbox, path):
    """The first band of the raster at *path* as a node's code reads it, by a
    VRT of its own: in this process, as with isolation off."""
    import rasterio

    with rasterio.open(_layer(sandbox.folder / "a-nodes.vrt", path)) as nodes:
        return nodes.read(1)


# -- one read for all who ask ------------------------------------------------------

def test_tiles_of_one_block_asked_for_at_once_are_one_read(sandbox, pool):
    """Each address gets its own tile of it, and none is read again."""
    colors = [RED, GREEN, BLUE, YELLOW]
    path = _write(sandbox.folder / "four.tif", np.concatenate([_flat(*color) for color in colors], axis=2))
    key, (x, y) = sandbox.ready(sandbox.stored(path))["key"], CORNER
    block = sandbox.reads.hold("map_tiles.block")

    asked = [pool.submit(sandbox.pixel, key, ZOOM, x + place, y, address=str(place)) for place in range(4)]

    assert _until(lambda: _waiting(sandbox.places) == 3), "one block had several reads"
    block.go.set()
    seen = [each.result(LONG) for each in asked]
    assert all(map(_near, seen, colors)), seen
    assert [sandbox.pixel(key, ZOOM, x + place, y) for place in range(4)] == seen
    assert sandbox.reads.kinds() == ["map_tiles.open", "map_tiles.block"]


def test_openings_of_one_raster_at_once_make_one_folder_and_one_build(here, pool):
    output = here.stored(_large(here.folder / "city.tif", *RED))
    build = here.reads.hold("map_tiles.overviews")

    asked = [pool.submit(here.opening, output, address=str(place)) for place in range(6)]

    answers = [each.result(LONG) for each in asked]
    key = answers[0][1]["key"]
    assert answers == [(202, {"state": "preparing", "key": key})] * 6
    assert here.sources() == [key]
    build.go.set()
    here.ready(output)
    assert here.reads.kinds().count("map_tiles.overviews") == 1


# -- a read that fails --------------------------------------------------------------

def test_a_block_that_cannot_be_read_is_not_read_again(sandbox, monkeypatch):
    """Half of its file is missing: each of its tiles is refused, in the same
    words, however long after."""
    cells = np.random.default_rng(1).integers(0, 255, (3, 1200, 1200), "uint8")
    path = _write(sandbox.folder / "cut.tif", cells, compress="deflate")
    output = sandbox.stored(path)
    os.truncate(path, path.stat().st_size // 2)
    key, (x, y) = sandbox.ready(output)["key"], CORNER

    refused = [sandbox.tile(key, ZOOM, *tile) for tile in ((x, y), (x, y), (x + 1, y + 1))]
    _later(monkeypatch, 24 * 3600)
    refused.append(sandbox.tile(key, ZOOM, x, y))

    assert refused == [_refused(422, "failed", (
        "some of the cells of its file cannot be read; the file may be damaged or cut short"))] * 4
    assert sandbox.reads.kinds() == ["map_tiles.open", "map_tiles.block"]


def test_a_block_of_a_jpeg_2000_cut_short_is_refused_and_not_see_through(gdals_own_threads, sandbox):
    """What is see-through has no data."""
    cells = np.random.default_rng(1).integers(0, 255, (3, 1200, 1200), "uint8")
    path = _as("jp2", _write(sandbox.folder / "cut.tif", cells))
    output = sandbox.stored(path)
    os.truncate(path, path.stat().st_size // 2)
    key = sandbox.ready(output)["key"]

    assert sandbox.tile(key, ZOOM, *CORNER) == _refused(422, "failed", (
        "some of the cells of its file cannot be read; the file may be damaged or cut short"))


def test_a_collections_block_that_cannot_be_read_is_read_again_after_ten_minutes(here, monkeypatch):
    """Its files may lie in a bucket, where one may read later: this one does,
    by its size and its time the file it was."""
    table, files, where = _a_collection(here, monkeypatch)
    key = here.ready(here.stored(table), **where)["key"]
    whole, seen = files[0].read_bytes(), files[0].stat()

    def holds(data):
        files[0].write_bytes(data)
        os.utime(files[0], ns=(seen.st_atime_ns, seen.st_mtime_ns))

    refused = _refused(422, "failed", (
        "some of the cells of red.tif cannot be read; the file may be damaged or cut short"))
    holds(bytes(len(whole)))
    assert here.tile(key, ZOOM, *CORNER) == refused
    holds(whole)
    _later(monkeypatch, 590)
    assert here.tile(key, ZOOM, *CORNER) == refused
    assert here.reads.kinds().count("map_tiles.block") == 1

    _later(monkeypatch, 601)
    assert _near(here.color(key), RED)


def test_a_collections_block_is_drawn_though_gdal_remembers_its_file(here, gdal_remembers, monkeypatch):
    """As one that could not be opened."""
    test_a_collections_block_that_cannot_be_read_is_read_again_after_ten_minutes(here, monkeypatch)


def test_a_file_a_nodes_code_could_not_open_is_drawn_once_it_opens(here, gdal_remembers, monkeypatch):
    from rasterio.errors import RasterioIOError

    table, files, where = _a_collection(here, monkeypatch)
    key = here.ready(here.stored(table), **where)["key"]
    with _unreadable(files[0]), pytest.raises(RasterioIOError):
        _in_a_nodes_code(here, files[0])

    assert _near(here.color(key), RED)


def test_a_file_that_could_not_be_drawn_reads_in_a_nodes_code_once_it_opens(here, gdal_remembers, monkeypatch):
    """Which would find no data in it, and no error, while GDAL remembers."""
    table, files, where = _a_collection(here, monkeypatch)
    key = here.ready(here.stored(table), **where)["key"]
    with _unreadable(files[0]):
        assert here.tile(key, ZOOM, *CORNER)[0] == 422

    assert _in_a_nodes_code(here, files[0]).max() == RED[0]


def test_a_layer_is_drawn_once_the_file_it_reads_opens_again(here, gdal_remembers, monkeypatch):
    """GDAL opens that file for the layer, which is as it was all along. A
    block no one asked for before is drawn at once, and the one that was
    refused after ten minutes."""
    cells = _write(here.folder / "cells.tif", _flat(90))
    key = here.ready(here.stored(_layer(here.folder / "layer.vrt", cells)))["key"]
    refused = _refused(422, "failed", (
        "some of the cells of its file cannot be read; the file may be damaged or cut short"))
    with _unreadable(cells):
        assert here.tile(key, ZOOM, *CORNER) == refused

    assert _near(here.color(key, ZOOM - 1), (90, 90, 90))
    _later(monkeypatch, 590)
    assert here.tile(key, ZOOM, *CORNER) == refused
    _later(monkeypatch, 601)
    assert _near(here.color(key), (90, 90, 90))


def test_a_block_there_is_no_room_to_draw_is_not_held_against_its_raster(here, monkeypatch):
    """A read copies a block's cells to a file of its own. A disk that is full
    is no fault of theirs, nor is one that was as GDAL wrote and is not as
    Curio looks: GDAL's error says no more than that it could not write."""
    import errno

    import rasterio.shutil
    from rasterio.errors import RasterioIOError

    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import codec

    key = here.ready(here.stored(_write(here.folder / "roofs.tif", _flat(*RED))))["key"]
    copy, failed = rasterio.shutil.copy, []

    def full(*_args, **_options):
        raise codec.TableNotWritten(errno.ENOSPC, os.strerror(errno.ENOSPC))

    def full_for_a_moment(*args, **options):
        if not failed:
            failed.append(args)
            raise RasterioIOError("TIFFAppendToStrip:Write error at scanline 0")
        return copy(*args, **options)

    with monkeypatch.context() as disk:
        disk.setattr(geo_open, "copy_raster", full)
        assert here.tile(key, ZOOM, *CORNER) == _refused(
            503, "unavailable", "the sandbox cannot read it now; try again in a moment")
    monkeypatch.setattr(rasterio.shutil, "copy", full_for_a_moment)

    assert _near(here.color(key), RED) and failed


def test_a_block_that_timed_out_twice_is_left_alone_for_ten_minutes(in_children, monkeypatch):
    from utk_curio.sandbox.isolation import runner

    key = in_children.ready(in_children.stored(_write(in_children.folder / "slow.tif", _flat(*RED))))["key"]

    def ask():
        return in_children.tile(key, ZOOM, *CORNER)

    def reads():
        return in_children.reads.kinds().count("map_tiles.block")

    too_slow = _refused(503, "too-slow", "reading this part of it takes longer than 0.001 s")
    with monkeypatch.context() as slow:
        slow.setitem(runner.READ_BUDGETS, "map_tiles.block", (512, 0.001))
        assert (ask(), reads()) == (too_slow, 1)
        assert (ask(), reads()) == (too_slow, 2)
        assert (ask(), reads()) == (too_slow, 2)

    # A read of it would end in time from here on.
    assert (ask(), reads()) == (too_slow, 2)
    _later(monkeypatch, 590)
    assert (ask(), reads()) == (too_slow, 2)
    _later(monkeypatch, 601)
    assert _near(in_children.color(key), RED) and reads() == 3


def test_a_block_that_needs_more_memory_than_it_may_have_is_refused(in_children, read_children, monkeypatch):
    """Its read, held to 128 MB here, is stopped: a block of a raster whose
    cells are one strip of 100 MB takes about 300. A small raster's is drawn."""
    from utk_curio.sandbox.isolation import node_cgroups, runner

    if read_children.memory_limit != node_cgroups.CGROUP:
        pytest.fail("the zygote's children have no cgroup here; CI's containers give them one")
    monkeypatch.setitem(runner.READ_BUDGETS, "map_tiles.block", (128, 60))
    small = _write(in_children.folder / "small.tif", _flat(*RED))
    strip = _write(
        in_children.folder / "strip.tif", np.full((3, 2048, 2048), 90, "float64"), tiled=False, blockysize=2048,
        interleave="pixel", compress="deflate",
    )

    drawn, refused = (in_children.ready(in_children.stored(path))["key"] for path in (small, strip))

    assert _near(in_children.color(drawn), RED)
    assert in_children.tile(refused, ZOOM, *CORNER) == _refused(
        422, "failed", "reading this part of it needs more memory than map tiles may use")


@pytest.mark.parametrize("reason, words, read_again", [
    ("signal", "failed; the sandbox's log says why", True),
    ("oom", "needs more memory than map tiles may use", False),
], ids=["killed", "out-of-memory"])
def test_a_block_whose_read_died_is_left_alone(in_children, monkeypatch, reason, words, read_again):
    """For ten minutes when only the log tells why, which may be nothing of the
    block's, and while its raster is there when it was past its memory."""
    key = in_children.ready(in_children.stored(_write(in_children.folder / "roofs.tif", _flat(*RED))))["key"]
    in_children.reads.before["map_tiles.block"] = _dies(reason)

    refused = _refused(422, "failed", f"reading this part of it {words}")
    assert in_children.tile(key, ZOOM, *CORNER) == refused
    in_children.reads.before.clear()
    _later(monkeypatch, 590)
    assert in_children.tile(key, ZOOM, *CORNER) == refused
    assert in_children.reads.kinds().count("map_tiles.block") == 1

    _later(monkeypatch, 601)
    if read_again:
        assert _near(in_children.color(key), RED)
    else:
        assert in_children.tile(key, ZOOM, *CORNER) == refused


def test_a_block_there_was_no_memory_for_is_read_again_after_ten_minutes(here, monkeypatch):
    """With isolation off a read has no limit of its own: what the machine had
    left then says nothing of the block."""
    from utk_curio.sandbox.reads import kinds

    def out_of_memory(_values, _options, _folder):
        raise MemoryError

    key = here.ready(here.stored(_write(here.folder / "roofs.tif", _flat(*RED))))["key"]
    refused = _refused(422, "failed", "reading this part of it needs more memory than map tiles may use")
    with monkeypatch.context() as full:
        full.setitem(kinds.KINDS, "map_tiles.block", out_of_memory)
        assert here.tile(key, ZOOM, *CORNER) == refused

    _later(monkeypatch, 590)
    assert here.tile(key, ZOOM, *CORNER) == refused
    _later(monkeypatch, 601)
    assert _near(here.color(key), RED)


@pytest.mark.parametrize("reason, words", [
    ("signal", "failed; the sandbox's log says why"),
    ("oom", (
        "needs more memory than map tiles may use; crop the raster in the node that makes it, before the map")),
], ids=["killed", "out-of-memory"])
def test_levels_whose_read_died_are_not_tried_again_for_ten_minutes(here, monkeypatch, reason, words):
    """And are then, whatever it died of."""
    output = here.stored(_large(here.folder / "city.tif", *RED))
    here.reads.before["map_tiles.overviews"] = _dies(reason)
    assert here.opening(output)[0] == 202 and here.places.wait_for_builds(LONG)
    here.reads.before.clear()

    refused = _refused(422, "not-prepared", f"preparing it for the map {words}")
    assert here.opening(output) == refused
    _later(monkeypatch, 590)
    assert here.opening(output) == refused
    assert here.reads.kinds().count("map_tiles.overviews") == 1

    _later(monkeypatch, 601)
    assert _near(here.color(here.ready(output)["key"]), RED)


def test_levels_are_made_though_gdal_remembers_their_file(here, gdal_remembers):
    """As one a node's code could not open. They are made at the first try,
    since the next is ten minutes later."""
    from rasterio.errors import RasterioIOError

    path = _large(here.folder / "city.tif", *RED)
    with _unreadable(path), pytest.raises(RasterioIOError):
        _in_a_nodes_code(here, path)

    assert _near(here.color(here.ready(here.stored(path))["key"], ZOOM - 3), RED)


def test_levels_there_is_no_room_to_write_are_tried_again_in_a_minute(here, monkeypatch):
    """GDAL's error says no more than that it could not write, and the raster is
    not refused for it."""
    from rasterio.errors import RasterioIOError

    from utk_curio.sandbox.reads import geo_open

    def no_room(*_args, **_options):
        raise RasterioIOError("TIFFAppendToStrip:Write error at scanline 4294967295")

    output = here.stored(_large(here.folder / "city.tif", *RED))
    with monkeypatch.context() as full:
        full.setattr(geo_open, "copy_with_levels", no_room)
        assert here.opening(output)[0] == 202 and here.places.wait_for_builds(LONG)

    assert here.opening(output) == _refused(503, "unavailable", "the sandbox cannot read it now; try again in a moment")
    _later(monkeypatch, 61)
    assert _near(here.color(here.ready(output)["key"]), RED)


def test_levels_that_took_too_long_are_not_tried_again_for_ten_minutes(in_children, monkeypatch):
    """The map is told what to do instead, as it opens the raster and as it
    asks for a tile."""
    from utk_curio.sandbox.isolation import runner

    output = in_children.stored(_large(in_children.folder / "city.tif", *RED))
    with monkeypatch.context() as slow:
        slow.setitem(runner.READ_BUDGETS, "map_tiles.overviews", (1024, 0.001))
        status, answer = in_children.opening(output)
        assert status == 202 and in_children.places.wait_for_builds(LONG)

    refused = _refused(422, "not-prepared", (
        "preparing it for the map takes longer than 0.001 s; "
        "crop the raster in the node that makes it, before the map"))
    assert in_children.opening(output) == refused
    assert in_children.tile(answer["key"], ZOOM, *CORNER) == refused
    assert in_children.reads.kinds().count("map_tiles.overviews") == 1

    _later(monkeypatch, 601)
    assert in_children.ready(output)["key"] == answer["key"]
    assert _near(in_children.color(answer["key"]), RED)


def test_an_opening_that_takes_too_long_is_refused_for_now(in_children, monkeypatch):
    output = in_children.stored(_write(in_children.folder / "slow.tif", _flat(*RED)))
    with monkeypatch.context() as slow:
        slow.setattr(in_children.config, "wall_timeout", 0.001)
        assert in_children.opening(output) == _refused(503, "too-slow", "opening it takes longer than 0.001 s")
        assert in_children.sources() == []

    assert _near(in_children.color(in_children.ready(output)["key"]), RED)


def test_a_sandbox_that_can_make_no_read_now_says_so(here, monkeypatch):
    """Nothing of it is held against the raster."""
    from utk_curio.sandbox.app import api

    output = here.stored(_write(here.folder / "roofs.tif", _flat(*RED)))
    key = here.ready(output)["key"]

    def no_runner():
        raise api.RunnerUnavailable("its runner could not start")

    refused = _refused(503, "unavailable", "the sandbox cannot read it now; try again in a moment")
    with monkeypatch.context() as down:
        down.setattr(api, "_isolated_runner", no_runner)
        assert [here.opening(output), here.tile(key, ZOOM, *CORNER)] == [refused, refused]

    assert here.ready(output)["key"] == key and _near(here.color(key), RED)


def test_an_error_of_curios_own_is_answered_for_now_and_logged_without_the_key(here, capfd):
    """The place it had is free again."""
    key = here.ready(here.stored(_write(here.folder / "roofs.tif", _flat(*RED))))["key"]

    def broken():
        raise ValueError(f"no such column for {key}")

    here.reads.before["map_tiles.block"] = broken
    assert here.tile(key, ZOOM, *CORNER) == _refused(
        503, "unavailable", "it cannot be read now; try again in a moment")

    logged = capfd.readouterr().err
    assert "ValueError: no such column for <a source>" in logged and key not in logged
    assert _is_idle(here.places)
    here.reads.before.clear()
    assert _near(here.color(key), RED)


@pytest.mark.parametrize("kind, refused", [
    ("map_tiles.overviews", _refused(422, "not-prepared", (
        "preparing it for the map failed; the sandbox's log says why"))),
    ("map_tiles.block", _refused(422, "failed", "reading this part of it made no picture")),
], ids=["levels", "a-tile"])
def test_a_link_a_read_left_in_place_of_a_file_is_not_followed(here, monkeypatch, kind, refused):
    """Though it leads to the very file the read made."""
    from utk_curio.sandbox.reads import kinds

    real, moved = kinds.KINDS[kind], []

    def planted(values, options, folder):
        answer, files = real(values, options, folder)
        for name, _type in files:
            made, outside = os.path.join(folder, name), here.folder / f"moved-{name}"
            os.replace(made, outside)
            os.symlink(outside, made)
            moved.append(outside)
        return answer, files

    monkeypatch.setitem(kinds.KINDS, kind, planted)
    output = here.stored(_large(here.folder / "city.tif", *RED))
    status, answer = here.opening(output)
    assert status == 202 and here.places.wait_for_builds(LONG)

    assert here.tile(answer["key"], ZOOM, *CORNER) == refused
    assert moved and all(path.is_file() for path in moved)


# -- who waits for whom ---------------------------------------------------------------

def test_a_tile_whose_read_cannot_start_in_time_is_refused(here, pool, monkeypatch):
    """Both of the sandbox's places are taken, by other addresses."""
    from utk_curio.sandbox.isolation import map_tile_places

    key, tiles = _of_three_blocks(here)
    monkeypatch.setattr(map_tile_places, "SLOT_WAIT_SECONDS", 0.3)
    block = here.reads.hold("map_tiles.block")
    held = [pool.submit(here.tile, key, *tile, address=str(place)) for place, tile in enumerate(tiles[:2])]
    assert block.began.acquire(timeout=LONG) and block.began.acquire(timeout=LONG)

    begun = time.monotonic()
    assert here.tile(key, *tiles[2], address="late") == TOO_BUSY
    assert 0.25 < time.monotonic() - begun < SOON

    block.go.set()
    assert [each.result(LONG)[0] for each in held] == [200, 200]
    assert here.tile(key, *tiles[2], address="late")[0] == 200


def test_the_33rd_waiting_request_of_an_address_is_refused_at_once(here, pool, monkeypatch):
    """Another address's is not, and each of the 32 is answered."""
    from utk_curio.sandbox.isolation import map_tile_places

    key, tiles = _of_three_blocks(here)
    monkeypatch.setattr(map_tile_places, "SLOT_WAIT_SECONDS", LONG)
    block = here.reads.hold("map_tiles.block")
    first = pool.submit(here.tile, key, *tiles[0], address="busy")
    assert block.began.acquire(timeout=LONG)
    waiting = [pool.submit(here.tile, key, *tiles[0], address="busy") for _ in range(32)]
    assert _until(lambda: _waiting(here.places, "busy") == 32)

    begun = time.monotonic()
    assert here.tile(key, *tiles[0], address="busy") == TOO_BUSY
    assert time.monotonic() - begun < SOON, "it waited before it was refused"
    another = pool.submit(here.tile, key, *tiles[1], address="another")
    assert block.began.acquire(timeout=LONG), "another address's was refused too"

    block.go.set()
    assert [each.result(LONG)[0] for each in (first, another, *waiting)] == [200] * 34


def test_a_visitors_levels_leave_the_accounts_place_free(here):
    """An opening says that it is a visitor's, and from which address: two
    visitors' are made one after the other, and an account's meanwhile. An
    address that waits for one gets no other."""
    outputs = [here.stored(_large(here.folder / f"{place}.tif", *RED)) for place in range(4)]
    build = here.reads.hold("map_tiles.overviews")

    def opened(output, **who):
        status, answer = here.opening(output, **who)
        assert status == 202, answer
        return answer["key"]

    opened(outputs[0], visitor=True, address="one")
    assert build.began.acquire(timeout=LONG)
    waits = opened(outputs[1], visitor=True, address="two")
    not_taken = opened(outputs[2], visitor=True, address="one")
    assert not build.began.acquire(timeout=A_MOMENT), "two visitors' levels were made at once"
    assert here.places.building(waits) and not here.places.building(not_taken)
    opened(outputs[3], address="an account")
    assert build.began.acquire(timeout=LONG), "an account's levels waited for a visitor's"

    build.go.set()
    assert [here.ready(output, visitor=True, address="one")["state"] for output in outputs] == ["ready"] * 4


def test_a_visitors_tiles_leave_a_place_to_an_accounts(here, pool, monkeypatch):
    """A tile's header says that a visitor asks: of the two places, visitors
    have one."""
    from utk_curio.sandbox.isolation import map_tile_places

    key, tiles = _of_three_blocks(here)
    monkeypatch.setattr(map_tile_places, "SLOT_WAIT_SECONDS", LONG)
    block = here.reads.hold("map_tiles.block")
    visitors = [
        pool.submit(here.tile, key, *tile, address=str(place), visitor=True) for place, tile in enumerate(tiles[:2])
    ]
    assert block.began.acquire(timeout=LONG)
    assert not block.began.acquire(timeout=A_MOMENT), "visitors took both places"
    accounts = pool.submit(here.tile, key, *tiles[2], address="an account")
    assert block.began.acquire(timeout=LONG), "an account's tile waited for a visitor's"

    block.go.set()
    assert [each.result(LONG)[0] for each in (*visitors, accounts)] == [200] * 3


def test_another_read_is_served_while_map_tiles_and_an_add_have_what_they_may(in_children, pool, monkeypatch):
    """Of two read slots, a block of tiles has the one that adds take from, so
    the read of a collection's files waits for it, and a raster's ``/raster``
    is served."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner

    config = in_children.config
    in_children.config = runner.IsolationConfig(
        socket_path=config.socket_path, limits=config.limits, wall_timeout=config.wall_timeout,
        exec_uid=config.exec_uid, parallelism=config.parallelism, read_parallelism=2,
    )
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, in_children.config))
    path = _write(in_children.folder / "roofs.tif", _flat(*RED))
    output = in_children.stored(path)
    key = in_children.ready(output)["key"]
    block = in_children.reads.hold("map_tiles.block")
    drawn = pool.submit(in_children.tile, key, ZOOM, *CORNER)
    assert block.began.acquire(timeout=LONG)
    described = pool.submit(in_children.ask, "POST", "/read", json={
        "kind": "collection.probe", "files": [{"path": str(path), "beneath": str(in_children.folder)}],
        "options": {"kinds": ["raster"]},
    })
    assert _until(lambda: "collection.probe" in in_children.reads.kinds())
    time.sleep(A_MOMENT)

    raster = pool.submit(
        in_children.ask, "GET", "/raster", query_string={"fileName": output}, headers={"X-Curio-Session": "mine"},
    )

    assert raster.result(LONG)[0] == 200
    assert not drawn.done() and not described.done()
    block.go.set()
    assert [drawn.result(LONG)[0], described.result(LONG)[0]] == [200, 200]


# -- the disk -----------------------------------------------------------------------

def _noisy(sandbox, name):
    """The output of a new raster that needs levels made, whose cells do not
    compress, so they take some room."""
    cells = np.random.default_rng(1).integers(0, 255, (1, 700, 2100), "uint8")
    return sandbox.stored(_write(sandbox.folder / f"{name}.tif", cells))


def _levels(sandbox, key):
    return sandbox.store.at(key, "overviews.tif")


def test_a_source_whose_levels_went_to_make_room_is_prepared_again(here, monkeypatch):
    """The levels asked for longest ago go when another source's are kept, and
    their tiles answer that they are being prepared until they are made
    again. What is kept never takes more than it may."""
    first, second = (_noisy(here, name) for name in ("first", "second"))
    key = here.ready(first)["key"]
    most = int(1.5 * _levels(here, key).stat().st_size)
    monkeypatch.setenv("CURIO_MAP_TILES_MAX_GB", repr(most / 1024 ** 3))

    def kept():
        files = [path for path in here.store.folder.rglob("*") if path.is_file()]
        return sum(path.stat().st_size for path in files if path.name == "overviews.tif" or path.parent.name == "tiles")

    other = here.ready(second)["key"]
    assert not _levels(here, key).exists() and _levels(here, other).is_file() and kept() <= most

    assert here.tile(key, ZOOM, *CORNER) == PREPARING
    assert here.places.wait_for_builds(LONG)
    assert here.color(key, ZOOM - 3)[3] == 255
    assert not _levels(here, other).exists() and kept() <= most
    assert here.sources() == sorted([key, other])


def test_levels_that_go_as_a_tile_is_read_from_them_are_made_again(here, monkeypatch, capfd):
    """With isolation off a read has no link of its own to them, and another
    source's may need their room meanwhile. It says nothing of the block, and
    the log's line of it does not name the source."""
    from utk_curio.sandbox.reads import map_tiles

    key = here.ready(here.stored(_large(here.folder / "city.tif", *RED)))["key"]
    tile, real = (ZOOM - 3, *(place >> 3 for place in CORNER)), map_tiles._write

    def written(path, text):
        real(path, text)
        if os.path.basename(path) == "block.vrt":
            _levels(here, key).unlink()

    with monkeypatch.context() as meanwhile:
        meanwhile.setattr(map_tiles, "_write", written)
        assert here.tile(key, *tile) == PREPARING
    logged = capfd.readouterr().err
    assert "cells of map tiles that could not be read" in logged and key not in logged

    assert here.tile(key, *tile) == PREPARING and here.places.wait_for_builds(LONG)
    assert _near(here.color(key, ZOOM - 3), RED)


def test_levels_made_again_are_drawn_though_gdal_remembers_they_went(here, gdal_remembers, monkeypatch, capfd):
    test_levels_that_go_as_a_tile_is_read_from_them_are_made_again(here, monkeypatch, capfd)


def test_levels_larger_than_all_that_may_be_kept_are_refused_with_the_flag(here, monkeypatch):
    size = _levels(here, here.ready(_noisy(here, "first"))["key"]).stat().st_size
    monkeypatch.setenv("CURIO_MAP_TILES_MAX_GB", repr(size / 2 / 1024 ** 3))

    output = _noisy(here, "second")
    assert here.opening(output)[0] == 202 and here.places.wait_for_builds(LONG)

    status, refused = here.opening(output)
    assert (status, refused["error"]) == (422, "not-prepared")
    assert refused["message"].startswith("the smaller copies of it that its map tiles are drawn from take ")
    assert refused["message"].endswith(
        " GB this Curio keeps for map tiles (--map-tiles-max-gb); "
        "crop the raster in the node that makes it, before the map")


def test_levels_a_restart_cut_short_are_made_again(here, monkeypatch):
    """The folder of a source whose build a stopped server left has no levels
    and nothing that makes them: the next opening has them made."""
    from utk_curio.sandbox.app import map_tiles
    from utk_curio.sandbox.isolation import runner

    output = here.stored(_large(here.folder / "city.tif", *RED))
    with monkeypatch.context() as stopped:
        stopped.setattr(map_tiles, "_prepare", lambda store, key: None)
        preparing = here.opening(output)
        assert here.places.wait_for_builds(LONG)
    half_made = here.store.at(preparing[1]["key"], ".overviews.tif")
    half_made.write_bytes(b"half of them")
    monkeypatch.setattr(map_tiles, "_stores", {})
    monkeypatch.setattr(runner, "_places_here", None)
    assert here.reads.kinds() == ["map_tiles.open"]

    assert here.opening(output) == preparing == (202, {"state": "preparing", "key": preparing[1]["key"]})
    assert _near(here.color(here.ready(output)["key"], ZOOM - 3), RED)
    assert not half_made.exists()
