"""The one store of map tiles every account shares (``tile_store.py``): a tile
is whole or not here, one file however many use it, and what nobody holds makes
room for newer ones."""

from __future__ import annotations

import errno
import os
import stat

import pytest

from utk_curio.backend.app.discovery.infrastructure import tile_store
from utk_curio.backend.app.discovery.infrastructure.tile_store import Held
from utk_curio.backend.tests._support.tile_service import picture_of
from utk_curio.common.tile_grid import Tile
from utk_curio.sandbox.isolation import exec_folders

#: A request's digest, and another's.
PHOTO = "ab" * 32
OTHER = "cd" * 32

#: A time to count a tile's uses from.
NOON = 1_800_000_000.0

TILE = Tile(19, 134528, 194864)


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    """The state folder of a Curio of this test's own."""
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    return tmp_path / "state"


def tile(number: int) -> Tile:
    """The tile *number* columns east of the first."""
    return Tile(19, 134528 + number, 194864)


def path_of(one: Tile, digest: str = PHOTO, ext: str = "jpg"):
    return tile_store.root() / digest / one.file_id[-2:] / f"{one.file_id}.{ext}"


def used(one: Tile, digest: str = PHOTO) -> float:
    return path_of(one, digest).stat().st_mtime


def kept(number: int, *, size: int = 100, ago: float = 3600, digest: str = PHOTO) -> Tile:
    """A tile of *size* bytes, last used *ago* seconds before noon."""
    one = tile(number)
    tile_store.keep(digest, one, b"x" * size, "jpg")
    os.utime(path_of(one, digest), (NOON - ago, NOON - ago))
    return one


def here(*tiles: Tile, digest: str = PHOTO) -> list[bool]:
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


# -- when a tile was last used ------------------------------------------------


def test_each_look_that_finds_a_tile_marks_it_used_at_most_once_a_minute():
    kept(0, ago=3600)

    tile_store.held(PHOTO, [TILE], now=NOON)
    assert used(TILE) == NOON
    tile_store.held(PHOTO, [TILE], now=NOON + 59)
    tile_store.file_of(PHOTO, TILE, now=NOON + 59)
    assert used(TILE) == NOON, "written again within the minute"
    tile_store.file_of(PHOTO, TILE, now=NOON + 60)
    assert used(TILE) == NOON + 60


# -- what goes ----------------------------------------------------------------


def nobody(_digest: str, _file_id: str) -> bool:
    return False


def test_the_least_recently_used_go_until_the_rest_fit():
    oldest, older, old, newest = (kept(number, ago=ago) for number, ago in enumerate((9000, 8000, 7000, 6000)))
    another = kept(0, ago=8500, digest=OTHER)

    assert tile_store.sweep(nobody, limit=300, now=NOON) == 2

    assert here(oldest, older, old, newest) == [False, True, True, True]
    assert here(another, digest=OTHER) == [False]
    assert tile_store.sweep(nobody, limit=300, now=NOON) == 0, "what fits was swept"


def test_a_tile_someone_holds_never_goes_and_takes_no_room(tmp_path):
    """Its file has a second name in a collection's folder, which part of the
    room it takes is not."""
    linked, loose = kept(0, ago=9000), kept(1, ago=8000)
    collection = tmp_path / "collection"
    collection.mkdir()
    name = tile_store.file_name(linked, "jpg")
    with tile_store.folder(PHOTO, linked) as source, exec_folders.open_base(collection) as target:
        target.link_in(source, name, name)
    assert (collection / name).stat().st_ino == path_of(linked).stat().st_ino

    assert tile_store.sweep(nobody, limit=100, now=NOON) == 0, "a tile that is held took room"
    assert tile_store.sweep(nobody, limit=0, now=NOON) == 1
    assert here(linked, loose) == [True, False]

    (collection / name).unlink()
    assert tile_store.sweep(nobody, limit=0, now=NOON) == 1
    assert here(linked) == [False]


def test_a_tile_a_run_in_progress_names_stays_and_so_does_one_used_a_moment_ago():
    named, just_used, other = kept(0, ago=9000), kept(1, ago=599), kept(2, ago=600)
    asked = []

    def in_use(digest: str, file_id: str) -> bool:
        asked.append((digest, file_id))
        return (digest, file_id) == (PHOTO, named.file_id)

    assert tile_store.sweep(in_use, limit=0, now=NOON) == 1

    assert here(named, just_used, other) == [True, True, False]
    assert (PHOTO, just_used.file_id) not in asked


def test_a_tile_used_while_the_sweep_looks_stays():
    """The sweep looks at each tile again before it removes it."""
    first, second = kept(0, ago=9000), kept(1, ago=8000)
    looks = []

    def in_use(digest: str, file_id: str) -> bool:
        looks.append(file_id)
        if looks == [first.file_id, second.file_id] or looks == [second.file_id, first.file_id]:
            tile_store.held(digest, [first], now=NOON)
        return False

    assert tile_store.sweep(in_use, limit=0, now=NOON) == 1
    assert here(first, second) == [True, False]


def test_what_a_write_left_behind_goes_after_an_hour_and_nothing_else_does():
    kept(0)
    place = path_of(TILE).parent
    old, new, note = (place / name for name in (".a.jpg.1.part", ".b.jpg.2.part", "a-note.txt"))
    for path, ago in ((old, 3600), (new, 3599), (note, 90_000)):
        path.write_bytes(b"x" * 500)
        os.utime(path, (NOON - ago, NOON - ago))

    assert tile_store.sweep(nobody, limit=100, now=NOON) == 0
    assert [path.exists() for path in (path_of(TILE), old, new, note)] == [True, False, True, True]


def test_a_sweep_of_a_curio_that_fetched_no_tile_does_nothing():
    assert tile_store.sweep(nobody, limit=0) == 0
    assert not tile_store.root().exists()


@pytest.mark.parametrize("given, gigabytes", [(None, 2), ("0.5", 0.5), ("0", 0), ("40", 40), ("-1", 0), ("lots", 2)])
def test_how_much_room_there_is_is_the_starts_setting(monkeypatch, given, gigabytes):
    monkeypatch.delenv("CURIO_SOURCE_TILES_MAX_GB", raising=False)
    if given is not None:
        monkeypatch.setenv("CURIO_SOURCE_TILES_MAX_GB", given)

    assert tile_store.cap_bytes() == int(gigabytes * 1024**3)

    kept(0)
    assert tile_store.sweep(nobody, now=NOON) == (1 if gigabytes == 0 else 0)
