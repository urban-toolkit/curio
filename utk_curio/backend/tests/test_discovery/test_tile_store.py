"""The one store of map tiles every account shares (``tile_store.py``): a tile
is whole or not here, one file however many use it, and here for the days after
it was fetched, however often it is used. One that comes with Curio is put here
when a run asks for it."""

from __future__ import annotations

import errno
import os
import stat
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from utk_curio.backend.app.discovery.infrastructure import tile_store
from utk_curio.backend.app.discovery.infrastructure.tile_store import Held
from utk_curio.backend.app.runs import kept
from utk_curio.backend.tests._support.tile_service import KEPT_S, SHIPPED, UNPACKED, picture_of, ship
from utk_curio.common.tile_grid import Tile
from utk_curio.sandbox.isolation import exec_folders

#: A request's digest, and another's.
PHOTO = "ab" * 32
OTHER = "cd" * 32

TILE = Tile(19, 134528, 194864)

HOUR = 60 * 60
DAY = 24 * HOUR


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    """The state folder of a Curio of this test's own."""
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    return tmp_path / "state"


@pytest.fixture()
def clock(monkeypatch):
    """The store's own clock, which stands still but for what a test adds to
    its *now*, a whole second."""
    at = SimpleNamespace(now=1_800_000_000)
    monkeypatch.setattr(tile_store, "time", SimpleNamespace(time=lambda: at.now))
    return at


def tile(number: int) -> Tile:
    """The tile *number* columns east of the first."""
    return Tile(19, 134528 + number, 194864)


def path_of(one: Tile, digest: str = PHOTO, ext: str = "jpg"):
    return tile_store.root() / digest / one.file_id[-2:] / f"{one.file_id}.{ext}"


def aged(path: Path, ago: float) -> None:
    """Make the file at *path* one that was written *ago* seconds ago."""
    then = tile_store.time.time() - ago
    os.utime(path, (then, then))


def fetched(number: int, *, ago: float = 0, size: int = 100, digest: str = PHOTO) -> Tile:
    """A tile of *size* bytes that was fetched *ago* seconds ago."""
    one = tile(number)
    tile_store.keep(digest, one, b"x" * size, "jpg")
    aged(path_of(one, digest), ago)
    return one


def on_disk(*tiles: Tile, digest: str = PHOTO) -> list[bool]:
    return [path_of(one, digest).exists() for one in tiles]


# -- a tile goes in whole -----------------------------------------------------


def test_a_tile_is_one_file_by_its_digest_that_every_account_may_read_in_a_folder_closed_to_them():
    mask = os.umask(0o077)
    try:
        assert tile_store.keep(PHOTO, TILE, b"a picture", "jpg") == Held("jpg", 9)
    finally:
        os.umask(mask)

    path = tile_store.root() / PHOTO / "30" / "130020d80002f930.jpg"
    assert path.read_bytes() == b"a picture"
    assert stat.S_IMODE(path.stat().st_mode) == exec_folders.FIXED_MODE
    assert stat.S_IMODE(tile_store.root().stat().st_mode) == 0o700
    assert tile_store.held(PHOTO, [TILE, tile(1)]) == {TILE: Held("jpg", 9)}
    assert tile_store.held(OTHER, [TILE]) == {}, "another request's picture was taken for this one's"
    assert tile_store.file_of(PHOTO, TILE) == path and picture_of(PHOTO, TILE) == (b"a picture", "jpg")
    assert tile_store.file_of(PHOTO, tile(1)) is None


def test_a_tile_interrupted_while_it_is_written_is_not_here(monkeypatch):
    """The write stops before its last step: the tile is not here, and is
    asked for and written again as one that never was."""
    def stopped(_fd):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(tile_store.os, "fsync", stopped)
        with pytest.raises(KeyboardInterrupt):
            tile_store.keep(PHOTO, TILE, b"half a picture", "jpg")
    assert tile_store.held(PHOTO, [TILE]) == {} and tile_store.file_of(PHOTO, TILE) is None

    # And what a process that was killed there leaves.
    left = path_of(TILE).with_name(f".{TILE.file_id}.jpg.0123abcd.part")
    left.write_bytes(b"half a pic")
    assert tile_store.held(PHOTO, [TILE]) == {} and tile_store.file_of(PHOTO, TILE) is None

    assert tile_store.keep(PHOTO, TILE, b"a whole picture", "jpg") == Held("jpg", 15)
    assert picture_of(PHOTO, TILE) == (b"a whole picture", "jpg")


def test_a_tile_that_is_here_is_never_written_again():
    tile_store.keep(PHOTO, TILE, b"the first", "jpg")
    first = path_of(TILE).stat()

    assert tile_store.keep(PHOTO, TILE, b"another, longer", "png") == Held("jpg", 9)

    assert path_of(TILE).stat().st_ino == first.st_ino
    assert picture_of(PHOTO, TILE) == (b"the first", "jpg")
    assert not path_of(TILE, ext="png").exists()


def test_a_name_of_no_bytes_is_no_tile():
    path_of(TILE).parent.mkdir(parents=True)
    path_of(TILE).touch()

    assert tile_store.held(PHOTO, [TILE]) == {} and tile_store.file_of(PHOTO, TILE) is None
    assert tile_store.keep(PHOTO, TILE, b"a picture", "jpg") == Held("jpg", 9)
    assert picture_of(PHOTO, TILE) == (b"a picture", "jpg")


def test_a_tile_that_cannot_be_written_says_so_in_the_systems_words_and_leaves_nothing(monkeypatch):
    def full(_fd):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), "/srv/curio/.curio/source-tiles")

    monkeypatch.setattr(tile_store.os, "fsync", full)
    with pytest.raises(tile_store.TileNotKept) as refused:
        tile_store.keep(PHOTO, TILE, b"a picture", "jpg")

    assert refused.value.words == os.strerror(errno.ENOSPC) == "No space left on device"
    assert list(path_of(TILE).parent.iterdir()) == []


def test_only_a_requests_digest_names_a_folder():
    for named in ("", "..", "AB" * 32, "ab" * 31, "ab" * 32 + "/.."):
        with pytest.raises(ValueError):
            tile_store.held(named, [TILE])
        with pytest.raises(ValueError):
            tile_store.count(named)


# -- the tiles that come with Curio -------------------------------------------


def test_those_asked_for_are_taken_out_of_their_zip_and_no_other(tmp_path):
    zipped = ship(tmp_path, PHOTO, map(tile, range(4)))

    came = tile_store.unpack(PHOTO, zipped, [tile(0), tile(3), tile(9)])

    assert came == {tile(0): UNPACKED, tile(3): UNPACKED}
    assert tile_store.held(PHOTO, map(tile, range(10))) == came
    assert picture_of(PHOTO, tile(3)) == (SHIPPED.data, "png")


def test_one_that_is_here_already_stays_as_it_is(tmp_path):
    tile_store.keep(PHOTO, TILE, b"a picture", "jpg")

    assert tile_store.unpack(PHOTO, ship(tmp_path, PHOTO, [TILE]), [TILE]) == {TILE: Held("jpg", 9)}

    assert picture_of(PHOTO, TILE) == (b"a picture", "jpg")
    assert not path_of(TILE, ext="png").exists()


def test_a_disk_that_fills_up_keeps_those_written_so_far(tmp_path, monkeypatch):
    zipped, room, fsync = ship(tmp_path, PHOTO, map(tile, range(4))), [1, 2], os.fsync

    def fills_up(fd):
        if not room:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        room.pop()
        fsync(fd)

    monkeypatch.setattr(tile_store.os, "fsync", fills_up)

    came = tile_store.unpack(PHOTO, zipped, map(tile, range(4)))

    assert came == dict.fromkeys([tile(0), tile(1)], UNPACKED) == tile_store.held(PHOTO, map(tile, range(4)))


@pytest.mark.parametrize("harmed", [
    lambda data: data[:40], lambda data: data.replace(SHIPPED.data, SHIPPED.data.upper()),
], ids=["cut short", "with another picture in a tile's place"])
def test_a_zip_that_cannot_be_read_holds_none_and_the_log_says_so(tmp_path, caplog, harmed):
    zipped = ship(tmp_path, PHOTO, [TILE])
    zipped.write_bytes(harmed(zipped.read_bytes()))

    assert tile_store.unpack(PHOTO, zipped, [TILE]) == {} == tile_store.held(PHOTO, [TILE])

    assert [record.getMessage() for record in caplog.records] == [f"could not read the map tiles in {zipped}"]


def test_a_photo_of_which_none_comes_with_curio_is_no_news(tmp_path, caplog):
    assert tile_store.unpack(PHOTO, tile_store.shipped_zip(tmp_path, PHOTO), [TILE]) == {}
    assert caplog.records == []


# -- how long a tile is here --------------------------------------------------


def test_a_tile_is_here_for_its_days_from_when_it_was_fetched_however_often_it_is_used(clock):
    one = fetched(0)
    came = path_of(one).stat().st_mtime

    for passed in (0, DAY, KEPT_S):
        clock.now = came + passed
        assert tile_store.held(PHOTO, [one]) == {one: Held("jpg", 100)}
        assert tile_store.file_of(PHOTO, one) == path_of(one)
        assert tile_store.keep(PHOTO, one, b"another", "jpg") == Held("jpg", 100)
        assert tile_store.count(PHOTO) == (1, 100)
    assert path_of(one).stat().st_mtime == came, "a use made it younger"

    clock.now = came + KEPT_S + 1
    assert tile_store.held(PHOTO, [one]) == {} and tile_store.file_of(PHOTO, one) is None
    assert tile_store.count(PHOTO) == (0, 0)


def test_its_days_are_those_of_the_runs_outputs(clock, monkeypatch):
    one = fetched(0, ago=3 * DAY)
    assert tile_store.held(PHOTO, [one]) == {one: Held("jpg", 100)}

    monkeypatch.setattr(kept, "KEPT_DAYS", 2)

    assert tile_store.held(PHOTO, [one]) == {}


@pytest.mark.parametrize("ext", ["jpg", "png"])
def test_a_tile_whose_days_are_over_is_written_again_before_any_sweep(ext):
    """In the format its service sends it in now."""
    one = fetched(0, ago=KEPT_S + 60)

    assert tile_store.keep(PHOTO, one, b"a newer picture", ext) == Held(ext, 15)

    assert picture_of(PHOTO, one) == (b"a newer picture", ext)
    assert tile_store.count(PHOTO) == (1, 15)
    assert path_of(one, ext=ext).stat().st_mtime > time.time() - 60


def test_a_count_is_of_the_tiles_of_one_photo_that_are_here(clock):
    fetched(0)
    fetched(1, size=50, ago=KEPT_S)
    fetched(2, ago=KEPT_S + 1)
    fetched(0, size=70, digest=OTHER)
    place = path_of(TILE).parent
    no_tiles = {path_of(tile(3)): 0, place / f".{TILE.file_id}.jpg.0123abcd.part": 500, place / "a-note.txt": 500}
    for path, size in no_tiles.items():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x" * size)
        aged(path, 0)

    assert (tile_store.count(PHOTO), tile_store.count(OTHER)) == ((2, 150), (1, 70))
    assert tile_store.count("ef" * 32) == (0, 0)


# -- what the sweep removes ---------------------------------------------------


def test_the_sweep_removes_the_tiles_of_every_photo_an_hour_after_their_days(clock):
    """A run that found a tile here just before its time has that hour to give
    it to its node."""
    over, late, last = (fetched(number, ago=ago) for number, ago in enumerate(
        (KEPT_S + HOUR + 1, KEPT_S + HOUR, KEPT_S),
    ))
    another = fetched(0, ago=KEPT_S + HOUR + 1, digest=OTHER)

    assert tile_store.sweep() == 2

    assert on_disk(over, late, last) == [False, True, True] and on_disk(another, digest=OTHER) == [False]
    assert tile_store.held(PHOTO, [over, late, last]) == {last: Held("jpg", 100)}
    assert tile_store.sweep() == 0


def test_what_a_write_left_behind_goes_after_an_hour_and_nothing_else_does(clock):
    fetched(0)
    place = path_of(TILE).parent
    old, new, note = (place / name for name in (".a.jpg.1.part", ".b.jpg.2.part", "a-note.txt"))
    for path, ago in ((old, HOUR + 1), (new, HOUR), (note, 90 * DAY)):
        path.write_bytes(b"x" * 500)
        aged(path, ago)

    assert tile_store.sweep() == 0, "an unfinished file was counted as a tile"
    assert [path.exists() for path in (path_of(TILE), old, new, note)] == [True, False, True, True]


def test_a_tile_that_cannot_be_removed_keeps_no_other(clock, monkeypatch):
    stays, goes = (fetched(number, ago=KEPT_S + DAY) for number in range(2))
    unlink = Path.unlink

    def refused(path, *args, **named):
        if path == path_of(stays):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
        return unlink(path, *args, **named)

    monkeypatch.setattr(Path, "unlink", refused)

    assert tile_store.sweep() == 1
    assert on_disk(stays, goes) == [True, False]


def test_a_sweep_of_a_curio_that_fetched_no_tile_does_nothing():
    assert tile_store.sweep() == 0
    assert not tile_store.root().exists()
