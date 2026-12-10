"""A request that meets an account whose folder the server's start has not
handed to its system account yet answers in words that say so, reads none of
its files as none, and writes nothing there: a service's cached file's media,
the count of a collection's cached files, a cache of a collection's files and
an add of a service's images. A bucket's file is served from its bucket
meanwhile. The folder of a collection's cached files a run names is named,
never made, there: none of the account's runs runs until the start hands its
folder over.

Node code runs confined here as a hosted deployment runs it
(``folder_links.confined``): each account's as a system account of its own.
Names main lacks are looked up inside the tests, so the module imports there
and each test fails on its own.
"""

from __future__ import annotations

import os

import pytest

from utk_curio.backend.tests._support import folder_links
from utk_curio.backend.tests.test_discovery.conftest import SHIPPED_ROOT

from .test_cache_collection import _Bucket, _index
from .test_mapillary import RECORDED, SOURCE

#: Whether this process hands files to another account, read before the
#: ``confined`` fixture makes it think it does.
HANDS_OVER = hasattr(os, "geteuid") and os.geteuid() == 0

#: The account whose folder the server's start has not handed over yet, and
#: one with no folder yet, which nothing waits for.
KEY, OWN = "7", "8"

#: A collection's id, and the id of one of its files.
COLLECTION = "imported.x0123456789ab"
FILE_ID = "0123456789abcdef"

#: Why a request that meets an account whose folder is not its system
#: account's yet is refused.
HANDED_OVER_AS_IT_STARTS = "an account's files are not ready yet. The server hands each account its files as it starts"


@pytest.fixture()
def confined(app, monkeypatch):
    with folder_links.confined(monkeypatch) as uid:
        yield uid


def _media(key):
    """The media folder of the account *key*, by path."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    return media_dirs.media_work_root(key)


def _not_handed_over_yet(key, uid):
    """The folder of the account *key* as an earlier start left it, before
    the server's start hands it to the account's system account: the
    execution account's, *uid*. Where this process hands no file over, the
    folder stays this process's, which ``confined`` makes an owner other
    than the server's too."""
    folder = _media(key).parent
    folder.mkdir(parents=True, exist_ok=True)
    if HANDS_OVER:
        os.chown(folder, uid, -1)
    return folder


def _cached_file(key):
    """A cached file of the collection in the media folder of *key*."""
    cached = _media(key) / "objects" / COLLECTION
    cached.mkdir(parents=True)
    (cached / f"{FILE_ID}.jpg").write_bytes(b"cached")


def _refusal(call):
    """What *call* raised, as a route reads it: the error's class, its status
    and its words; None when it raised nothing."""
    try:
        call()
    except Exception as error:  # noqa: BLE001 - the test reads what it raised
        return type(error).__name__, getattr(error, "status", None), str(error)
    return None


def test_a_cached_file_of_an_account_not_handed_over_yet_answers_503_in_words_that_say_so(confined):
    """A service's cached file, which no bucket serves, looked for in the
    media folder of an account whose folder the server's start has not
    handed to its system account yet, answers 503 in words that say an
    account's files are not ready yet, never that it is not on this machine;
    looked for in an account with no folder, a file that is not cached is
    not on this machine."""
    from utk_curio.backend.app.discovery.application import media

    _cached_file(KEY)
    _not_handed_over_yet(KEY, confined)
    row = media.IndexRow(file_id=FILE_ID, relpath="walks/a.jpg", ext="jpg", kind="image", bytes=6, mtime="0")

    assert _refusal(lambda: media._cached(KEY, COLLECTION, row, None)) == (
        "FolderBeingHandedOver", 503, f"This file cannot be read now: {HANDED_OVER_AS_IT_STARTS}.",
    )
    found = media._cached(OWN, COLLECTION, row, None)
    assert (found.held, found.local) == (None, None), found


def test_a_pictures_look_up_not_made_now_in_an_account_not_handed_over_yet_says_so_first(confined, monkeypatch):
    """A thumbnail's look-up of a cached file in the media folder of an
    account whose folder the server's start has not handed to its system
    account yet, and the look-up that finds that file for a picture, each
    meeting an open that cannot be made now, out of open files, as they
    start, answer 503 in words that say an account's files are not ready
    yet: the hand-over is told before an open that cannot be made now."""
    import errno
    from types import SimpleNamespace

    from utk_curio.backend.app.discovery.application import media
    from utk_curio.sandbox.isolation import exec_folders

    _cached_file(KEY)
    _not_handed_over_yet(KEY, confined)
    row = media.IndexRow(file_id=FILE_ID, relpath="walks/a.jpg", ext="jpg", kind="image", bytes=6, mtime="0")
    found = media.Located(
        dataset_id=COLLECTION, row=row, local=None, provider=None,
        held=(KEY, ("objects", COLLECTION, f"{FILE_ID}.jpg")),
    )
    failing, real_open_base = [], exec_folders.open_base

    def open_base(*args, **kwargs):
        if failing:
            number = failing.pop()
            raise OSError(number, os.strerror(number))
        return real_open_base(*args, **kwargs)

    monkeypatch.setattr(exec_folders, "open_base", open_base)
    said = ("FolderBeingHandedOver", 503, f"This file cannot be read now: {HANDED_OVER_AS_IT_STARTS}.")

    failing.append(errno.EMFILE)
    assert _refusal(lambda: media.thumbnail(SimpleNamespace(user_key=KEY), found)) == said
    failing.append(errno.EMFILE)
    assert _refusal(lambda: media._cached(KEY, COLLECTION, row, None, to_draw=True)) == said


@pytest.mark.parametrize("account", ["not-handed-over-yet", "with-no-folder"])
def test_a_files_look_up_or_open_not_made_now_answers_503_the_hand_over_told_first(confined, monkeypatch, account):
    """The look-up of a cached file for the file itself, not for a picture,
    and the open that serves it (``media.original``), each meeting an open
    that cannot be made now, out of open files, as they start, answer 503:
    in the media folder of an account whose folder the server's start has
    not handed to its system account yet, in words that say an account's
    files are not ready yet, the hand-over told first; in an account with no
    folder to hand over, in words that say the file cannot be opened now."""
    import errno

    from utk_curio.backend.app.discovery.application import media
    from utk_curio.sandbox.isolation import exec_folders

    key = KEY if account == "not-handed-over-yet" else OWN
    _cached_file(KEY)
    _not_handed_over_yet(KEY, confined)
    row = media.IndexRow(file_id=FILE_ID, relpath="walks/a.jpg", ext="jpg", kind="image", bytes=6, mtime="0")
    found = media.Located(
        dataset_id=COLLECTION, row=row, local=None, provider=None,
        held=(key, ("objects", COLLECTION, f"{FILE_ID}.jpg")),
    )
    failing, real_open_base = [], exec_folders.open_base

    def open_base(*args, **kwargs):
        if failing:
            number = failing.pop()
            raise OSError(number, os.strerror(number))
        return real_open_base(*args, **kwargs)

    monkeypatch.setattr(exec_folders, "open_base", open_base)
    if account == "not-handed-over-yet":
        said = ("FolderBeingHandedOver", 503, f"This file cannot be read now: {HANDED_OVER_AS_IT_STARTS}.")
    else:
        said = ("DrawingUnavailable", 503, f"This file cannot be opened now: {os.strerror(errno.EMFILE)}")

    failing.append(errno.EMFILE)
    assert _refusal(lambda: media._cached(key, COLLECTION, row, None)) == said
    failing.append(errno.EMFILE)
    assert _refusal(lambda: media.original(found)) == said


def test_a_bucket_file_of_an_account_not_handed_over_yet_is_served_from_its_bucket(confined):
    """A bucket collection's file, looked for in the media folder of an
    account whose folder the server's start has not handed to its system
    account yet, is served from its bucket, as a file not cached is: only a
    file nothing else serves is refused."""
    from utk_curio.backend.app.discovery.application import media

    _cached_file(KEY)
    _not_handed_over_yet(KEY, confined)
    row = media.IndexRow(file_id=FILE_ID, relpath="walks/a.jpg", ext="jpg", kind="image", bytes=6, mtime="0")
    bucket = object()

    found = media._cached(KEY, COLLECTION, row, bucket)

    assert (found.held, found.local, found.provider) == (None, None, bucket), found


def test_the_count_of_a_collections_cached_files_in_an_account_not_handed_over_yet_answers_503(confined):
    """A collection's details count its cached files: in the media folder of
    an account whose folder the server's start has not handed to its system
    account yet, the count answers 503 in words that say so, never 0 files;
    in an account with no folder, 0."""
    from utk_curio.backend.app.discovery.application import cache_collection

    _cached_file(KEY)
    _not_handed_over_yet(KEY, confined)

    assert _refusal(lambda: cache_collection.cached_count(KEY, COLLECTION)) == (
        "FolderBeingHandedOver", 503,
        f"This collection's files cannot be read now: {HANDED_OVER_AS_IT_STARTS}.",
    )
    assert cache_collection.cached_count(OWN, COLLECTION) == (0, 0)


def test_a_cache_for_an_account_not_handed_over_yet_fetches_nothing_and_says_so(confined, tmp_path):
    """A cache of a bucket collection's files for an account whose folder
    the server's start has not handed to its system account yet fetches none
    of them and refuses with 503, in words that say so, which its job gives,
    and makes no folder there."""
    from utk_curio.backend.app.discovery.application import cache_collection

    dataset = _index(tmp_path, ["walks/a.mp4"])
    _not_handed_over_yet(KEY, confined)
    fetched = []

    refused = _refusal(lambda: cache_collection.cache(KEY, dataset, _Bucket(before=fetched.append)))

    assert refused == (
        "FolderBeingHandedOver", 503, f"These files cannot be cached now: {HANDED_OVER_AS_IT_STARTS}.",
    ), refused
    assert fetched == [], f"a refused cache fetched {fetched}"
    assert not (_media(KEY) / "objects").exists(), "a refused cache made a folder"


def test_an_add_of_a_services_images_for_an_account_not_handed_over_yet_asks_nothing_and_says_so(confined):
    """An add of a service's images for an account whose folder the server's
    start has not handed to its system account yet asks the service nothing
    and adds nothing, and refuses with 503, in words that say an account's
    files are not ready yet, which its job gives."""
    from utk_curio.backend.app.discovery.application.service_acquire import ServiceAcquire
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest

    _not_handed_over_yet(KEY, confined)
    asked, added = [], []

    def ask(manifest):
        asked.append(manifest.dir_name)
        raise AssertionError(f"{manifest.dir_name} was asked")

    acquirer = ServiceAcquire(
        user_key=KEY, service_for=ask, find_held=lambda *_names: None,
        install_bytes=lambda *args, **_kwargs: added.append(args),
        install_path=lambda *args, **_kwargs: added.append(args),
    )
    manifest = load_source_manifest(SHIPPED_ROOT / SOURCE)

    refused = _refusal(lambda: acquirer.acquire(manifest, "images", parameters=RECORDED))

    assert refused == (
        "FolderBeingHandedOver", 503, f"Street-level images cannot be added now: {HANDED_OVER_AS_IT_STARTS}.",
    ), refused
    assert (asked, added) == ([], []), "a refused add asked the service or added a dataset"


def test_a_runs_collection_folder_is_named_and_not_made_in_an_account_not_handed_over_yet(confined):
    """The folder of a collection's cached files that a run of the account
    names is not made in the folder of an account the server's start has
    not handed to its system account yet, and naming it raises nothing: none
    of the account's runs runs until the start hands its folder over."""
    from utk_curio.backend.app.discovery.application import cache_collection

    _not_handed_over_yet(KEY, confined)

    assert _refusal(lambda: cache_collection.objects_dir(KEY, COLLECTION)) is None
    assert cache_collection.objects_dir(KEY, COLLECTION) == _media(KEY) / "objects" / COLLECTION
    assert not (_media(KEY) / "objects").exists(), "a folder was made in a folder not handed over yet"
