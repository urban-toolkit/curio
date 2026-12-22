"""The map tiles a photo keeps (``discovery/application/photo_links.py``).

alice has a photo of map tiles in her Data Catalog, and the server holds a few
of its tiles, each file once for every account. A run of hers links those it
uses into her photo: they stay there until she deletes it, and count in her
cached files at their full size. What cannot be linked ends no run, and a
photo that is deleted leaves no folder behind, whichever comes first.
"""

from __future__ import annotations

import errno
import logging
import os
import threading

import pytest

from utk_curio.backend.app.datasets.service import DatasetCatalogService
from utk_curio.backend.app.discovery.application import cache_collection, photo_links
from utk_curio.backend.app.discovery.application.photo_links import Links, PhotoDeleted
from utk_curio.backend.app.discovery.domain.errors import StorageUnavailable
from utk_curio.backend.app.discovery.infrastructure import media_dirs, tile_store
from utk_curio.backend.tests._support import tile_runs, tile_sources
from utk_curio.common.tile_grid import tiles_of_ids
from utk_curio.sandbox.isolation import exec_folders

#: Four tiles of the photo, side by side, and what the server's file of each holds.
TILES = list(tiles_of_ids([f"18/{column}/97432" for column in range(67264, 67268)], 18).listed(4))
PICTURES = {tile: b"a picture of " + tile.tile_id.encode() for tile in TILES}
NAMES = [f"{tile.file_id}.jpg" for tile in TILES]


@pytest.fixture()
def source(app, tmp_path, monkeypatch) -> str:
    [name] = tile_runs.a_catalog(monkeypatch, tmp_path / "discovery", tile_sources.photo_source())
    return name


@pytest.fixture()
def alice(user_and_token):
    return user_and_token[0]


@pytest.fixture()
def bob(db):
    from utk_curio.backend.app.users.models import User

    user = User(username="bob", name="Bob", email="bob@test.com")
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def photo(alice, source) -> dict:
    return tile_runs.add_photo(alice, source)


@pytest.fixture()
def digest(source) -> str:
    return tile_runs.digest_of(source)


@pytest.fixture()
def held(digest) -> dict:
    """The tiles, as the server holds them."""
    return {tile: tile_store.keep(digest, tile, PICTURES[tile], "jpg") for tile in TILES}


@pytest.fixture()
def links_of(request):
    """What a run links into a photo of an account's, closed as the test ends."""
    def made(user, photo: dict) -> Links:
        links = Links(tile_runs.key_of(user), photo["id"], photo["path"])
        request.addfinalizer(links.close)
        return links

    return made


def only(held: dict, *numbers: int) -> dict:
    return {TILES[number]: held[TILES[number]] for number in numbers}


def file_of(user, photo: dict, number: int):
    return cache_collection.objects_dir(tile_runs.key_of(user), photo["id"], create=False) / NAMES[number]


def server_file(digest: str, number: int):
    return tile_store.root() / digest / TILES[number].file_id[-2:] / NAMES[number]


def said(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == photo_links.__name__]


# ── a tile in the dataset ──────────────────────────────────────────────────


def test_a_tile_is_the_servers_one_file_and_counts_at_its_full_size(alice, photo, digest, held, links_of):
    links_of(alice, photo).add(digest, held)

    assert tile_runs.linked(alice, photo["id"]) == sorted(NAMES)
    for number, tile in enumerate(TILES):
        assert file_of(alice, photo, number).samefile(server_file(digest, number))
        assert file_of(alice, photo, number).read_bytes() == PICTURES[tile]
    assert cache_collection.used_bytes(tile_runs.key_of(alice)) == sum(map(len, PICTURES.values()))


def test_a_tile_the_photo_has_already_stays_as_it_is(alice, photo, digest, held, links_of, monkeypatch):
    links_of(alice, photo).add(digest, held)
    changes = []
    monkeypatch.setattr(exec_folders.Folder, "link_in", lambda *args: changes.append(args[2:]))
    monkeypatch.setattr(cache_collection, "room_left", lambda *_args: changes.append("the size of the cached files"))

    links_of(alice, photo).add(digest, held)

    assert changes == []


def test_another_file_of_that_name_gives_its_place(alice, photo, digest, held, links_of):
    """Such as a copy of an earlier file of the tile. It is replaced by a
    rename, so a run that reads it meets one of the two, and only what the
    tile takes more counts."""
    old = file_of(alice, photo, 0)
    cache_collection.objects_dir(tile_runs.key_of(alice), photo["id"])
    old.write_bytes(b"old")

    links_of(alice, photo).add(digest, only(held, 0))

    assert old.samefile(server_file(digest, 0))
    assert tile_runs.linked(alice, photo["id"]) == [NAMES[0]], "a file was left beside it"


def test_two_accounts_have_one_file_and_a_delete_takes_one_name_of_it(alice, bob, source, photo, digest, held, links_of):
    his = tile_runs.add_photo(bob, source)
    for user, dataset in ((alice, photo), (bob, his)):
        links_of(user, dataset).add(digest, held)
    assert file_of(alice, photo, 0).samefile(file_of(bob, his, 0))

    DatasetCatalogService(alice).delete_dataset(photo["id"])

    assert tile_runs.linked(alice, photo["id"]) == []
    assert file_of(bob, his, 0).read_bytes() == PICTURES[TILES[0]]
    assert server_file(digest, 0).read_bytes() == PICTURES[TILES[0]]


def test_a_tile_the_server_no_longer_holds_is_left_out(alice, photo, digest, held, links_of, caplog):
    server_file(digest, 1).unlink()

    links_of(alice, photo).add(digest, held)

    assert tile_runs.linked(alice, photo["id"]) == sorted([NAMES[0], NAMES[2], NAMES[3]])
    assert said(caplog) == []


def test_a_run_with_no_tile_makes_no_folder(alice, photo, digest, links_of):
    links_of(alice, photo).add(digest, {})

    assert not file_of(alice, photo, 0).parent.exists()


# ── the room of the account's cached files ─────────────────────────────────


@pytest.fixture()
def room_for(monkeypatch):
    def tiles(count: int) -> None:
        monkeypatch.setenv(cache_collection.ENV_CAP, repr(count * len(PICTURES[TILES[0]]) / 1024**3))

    return tiles


def test_once_the_cached_files_take_their_room_no_more_is_linked(alice, photo, digest, held, links_of, room_for, caplog):
    """The run goes on from the server's own files, so this raises nothing:
    one line in the log says so, however many tiles come after."""
    room_for(2)
    links = links_of(alice, photo)
    with caplog.at_level(logging.WARNING):
        links.add(digest, only(held, 0))
        links.add(digest, only(held, 1, 2))
        links.add(digest, only(held, 3))

    assert tile_runs.linked(alice, photo["id"]) == sorted(NAMES[:2])
    assert said(caplog) == [
        f"A run links no more map tiles into {photo['id']}: the account's cached files take all the room they may",
    ]


def test_what_its_running_caches_still_bring_is_no_room(alice, photo, digest, held, links_of, room_for):
    room_for(4)
    key = tile_runs.key_of(alice)
    with cache_collection.room_for(key, 3 * len(PICTURES[TILES[0]])):
        links_of(alice, photo).add(digest, held)

    assert tile_runs.linked(alice, photo["id"]) == [NAMES[0]]


@pytest.mark.parametrize("size", [None, StorageUnavailable("not now")], ids=["too many files", "not read now"])
def test_nothing_is_linked_when_the_size_of_the_cached_files_is_not_known(
    alice, photo, digest, held, links_of, monkeypatch, caplog, size,
):
    def used_bytes(_user_key):
        if isinstance(size, Exception):
            raise size
        return size

    monkeypatch.setattr(cache_collection, "used_bytes", used_bytes)
    with caplog.at_level(logging.WARNING):
        links_of(alice, photo).add(digest, held)

    assert tile_runs.linked(alice, photo["id"]) == []
    assert said(caplog) == [
        f"A run links no more map tiles into {photo['id']}: "
        "the size of the account's cached files cannot be read now",
    ]


def test_a_disk_with_no_room_for_a_name_ends_the_links_and_nothing_else(
    alice, photo, digest, held, links_of, monkeypatch, caplog,
):
    def full(*_args):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), "/a/path/of/the/server")

    monkeypatch.setattr(exec_folders.Folder, "link_in", full)
    links = links_of(alice, photo)
    with caplog.at_level(logging.WARNING):
        links.add(digest, held)
        links.add(digest, held)

    assert said(caplog) == [
        f"A run links no more map tiles into {photo['id']}: {os.strerror(errno.ENOSPC)}",
    ]


# ── a photo that is deleted ────────────────────────────────────────────────


def test_a_photo_deleted_before_its_first_tile_gets_no_folder(alice, photo, digest, held, links_of):
    links = links_of(alice, photo)
    DatasetCatalogService(alice).delete_dataset(photo["id"])

    with pytest.raises(PhotoDeleted):
        links.add(digest, held)

    assert not file_of(alice, photo, 0).parent.exists()


def test_tiles_linked_while_the_photo_is_deleted_go_with_it(alice, photo, digest, held, links_of, monkeypatch):
    """A tile comes once the delete removed the photo's files and before it
    removes the photo: the delete succeeds and leaves no folder, and the run
    is told at its next tile."""
    links = links_of(alice, photo)
    links.add(digest, only(held, 0))
    forget, seen = media_dirs.forget_media, []

    def between(user_key, dataset_id):
        forget(user_key, dataset_id)
        if not seen:
            another = links_of(alice, photo)
            another.add(digest, only(held, 1))
            seen.append(tile_runs.linked(alice, photo["id"]))

    monkeypatch.setattr(media_dirs, "forget_media", between)
    DatasetCatalogService(alice).delete_dataset(photo["id"])

    assert seen == [[NAMES[1]]]
    assert not file_of(alice, photo, 0).parent.exists()
    with pytest.raises(PhotoDeleted):
        links.add(digest, only(held, 2))
    assert not file_of(alice, photo, 0).parent.exists()


def test_a_run_never_makes_the_folder_it_opened_again(alice, photo, digest, held, links_of):
    """The photo's files are gone, and the photo is not yet: the run links
    into the folder it opened, which is no longer there, and makes no other."""
    links = links_of(alice, photo)
    links.add(digest, only(held, 0))
    media_dirs.forget_media(tile_runs.key_of(alice), photo["id"])

    with pytest.raises(PhotoDeleted):
        links.add(digest, only(held, 1))

    assert not file_of(alice, photo, 0).parent.exists()


def test_a_delete_waits_for_the_tiles_on_their_way_in_and_takes_them(
    alice, photo, digest, held, links_of, monkeypatch,
):
    on_their_way, go_on, put = threading.Event(), threading.Event(), photo_links._put

    def held_up(*args, **kwargs):
        on_their_way.set()
        assert go_on.wait(30), "the test never let the links go on"
        return put(*args, **kwargs)

    monkeypatch.setattr(photo_links, "_put", held_up)
    links = links_of(alice, photo)
    run = threading.Thread(target=links.add, args=(digest, held))
    delete = threading.Thread(target=media_dirs.forget_media, args=(tile_runs.key_of(alice), photo["id"]))
    run.start()
    assert on_their_way.wait(30)
    delete.start()
    delete.join(0.2)
    waited = delete.is_alive()
    go_on.set()
    run.join(30)
    delete.join(30)

    assert waited, "the files were removed while a tile was on its way in"
    assert not file_of(alice, photo, 0).parent.exists()


def test_the_tiles_wait_for_a_delete_that_is_under_way(alice, photo, digest, held, links_of, monkeypatch):
    links = links_of(alice, photo)
    links.add(digest, only(held, 0))
    under_way, go_on, removed_in = threading.Event(), threading.Event(), media_dirs._removed_in

    def held_up(media, names, entries):
        if names == ["objects"]:
            under_way.set()
            assert go_on.wait(30), "the test never let the delete go on"
        removed_in(media, names, entries)

    monkeypatch.setattr(media_dirs, "_removed_in", held_up)
    told = []

    def link():
        try:
            links.add(digest, only(held, 1))
        except PhotoDeleted:
            told.append("deleted")

    delete = threading.Thread(target=media_dirs.forget_media, args=(tile_runs.key_of(alice), photo["id"]))
    run = threading.Thread(target=link)
    delete.start()
    assert under_way.wait(30)
    run.start()
    run.join(0.2)
    waited = run.is_alive()
    go_on.set()
    delete.join(30)
    run.join(30)

    assert (waited, told) == (True, ["deleted"])
    assert not file_of(alice, photo, 0).parent.exists()


def test_a_dataset_with_no_cached_files_is_forgotten_with_nothing_made_for_it(alice, photo):
    key = tile_runs.key_of(alice)
    media_dirs.media_folder(key, create=True).close()
    before = sorted(str(path) for path in media_dirs.users_base().rglob("*"))

    media_dirs.forget_media(key, photo["id"])

    assert sorted(str(path) for path in media_dirs.users_base().rglob("*")) == before


def test_a_full_disk_stops_no_delete(alice, photo, digest, held, links_of, monkeypatch):
    """Nothing can be written, the lock's file included, and the files go all
    the same, which makes room."""
    links_of(alice, photo).add(digest, held)

    def full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(media_dirs, "exclusive_lock", full)
    media_dirs.forget_media(tile_runs.key_of(alice), photo["id"])

    assert not file_of(alice, photo, 0).parent.exists()
