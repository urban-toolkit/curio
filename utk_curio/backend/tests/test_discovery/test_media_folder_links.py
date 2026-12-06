"""A link in an account's media folder, or where it belongs, is not
followed: the server makes and fills the folders in it, and hands what it
puts there to the execution account, without following one."""

from __future__ import annotations

import os

import pytest

from utk_curio.backend.tests._support import folder_links
from utk_curio.backend.tests._support.folder_links import Reached, elsewhere, refused_or_done, snapshot

from .test_cache_collection import _Bucket, _index

#: The account whose media folder the tests use.
KEY = "7"


@pytest.fixture()
def confined(app, monkeypatch):
    with folder_links.confined(monkeypatch) as uid:
        yield uid


def _media():
    """The account's media folder, by path."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    return media_dirs.media_work_root(KEY)


#: A collection's id.
COLLECTION = "imported.x0123456789ab"


def _a_link_at(names, to):
    """The folder *names* of the account's work folder, one below the
    other, made a link to the folder *to*; the folders above it made as a
    run leaves them."""
    place = _media().parent.joinpath(*names)
    place.parent.mkdir(parents=True, exist_ok=True)
    place.symlink_to(to, target_is_directory=True)


def test_a_link_where_the_media_folder_belongs_is_not_followed(confined, tmp_path, monkeypatch):
    """The folder of a collection's cached files is made in the account's
    media folder only: where a link stands in place of the media folder,
    the folder it leads to gets no folder and keeps its owner."""
    from utk_curio.backend.app.discovery.application import cache_collection

    folder = elsewhere(tmp_path)
    _a_link_at(("media",), folder)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    refused_or_done(lambda: cache_collection.objects_dir(KEY, COLLECTION))

    assert snapshot(folder) == before
    assert not reached.into(folder)


@pytest.mark.parametrize("names", [("media", "objects"), ("media", "objects", COLLECTION)],
                         ids=["objects", "collection"])
def test_a_link_inside_the_media_folder_is_not_followed(confined, tmp_path, monkeypatch, names):
    """The same where a link stands in place of a folder in the media
    folder, the cached files' or a collection's own: the folder it leads to
    gets nothing and keeps its owner."""
    from utk_curio.backend.app.discovery.application import cache_collection

    folder = elsewhere(tmp_path)
    _a_link_at(names, folder)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    refused_or_done(lambda: cache_collection.objects_dir(KEY, COLLECTION))

    assert snapshot(folder) == before
    assert not reached.into(folder)


def test_a_cached_file_lands_only_in_its_collections_folder(confined, tmp_path, monkeypatch):
    """A cache of a bucket collection writes its files in the collection's
    own folder only: where a link stands in place of that folder, nothing
    lands in the folder it leads to."""
    from utk_curio.backend.app.discovery.application import cache_collection

    dataset = _index(tmp_path, ["walks/a.mp4"])
    folder = elsewhere(tmp_path)
    _a_link_at(("media", "objects", dataset["id"]), folder)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    refused_or_done(lambda: cache_collection.cache(KEY, dataset, _Bucket()))

    assert snapshot(folder) == before
    assert not reached.into(folder)


def test_a_cached_file_is_handed_over_before_it_lands(confined, tmp_path, monkeypatch):
    """A cached file is the execution account's before it is in place, and
    nothing changes its owner once it lands: a link that takes its name
    right after leads to a file that keeps its owner."""
    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.backend.app.discovery.application.index_collection import file_id

    dataset = _index(tmp_path, ["walks/a.mp4"])
    name = cache_collection.cached_name(file_id("walks/a.mp4"), "mp4")
    folder = elsewhere(tmp_path)
    swapped = []
    real_replace = os.replace

    def replace_then_swap(source, target, *args, **kwargs):
        real_replace(source, target, *args, **kwargs)
        if os.path.basename(os.fspath(target)) == name and not swapped:
            os.unlink(target, dir_fd=kwargs.get("dst_dir_fd"))
            os.symlink(folder / "file", target, dir_fd=kwargs.get("dst_dir_fd"))
            swapped.append(name)

    monkeypatch.setattr(os, "replace", replace_then_swap)
    before = snapshot(folder)
    reached = Reached(monkeypatch)

    cache_collection.cache(KEY, dataset, _Bucket())

    assert swapped, "the cached file never landed"
    assert snapshot(folder) == before
    assert not reached.into(folder)
