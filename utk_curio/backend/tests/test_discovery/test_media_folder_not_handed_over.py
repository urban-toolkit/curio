"""A request that meets an account whose folder the server's start has not
handed to its system account yet answers in words that say so, reads none of
its files as none, and writes nothing there: a service's cached file's media,
the count of a collection's cached files, a cache of a collection's files and
an add of a service's images. A bucket's file is served from its bucket
meanwhile. The folder of a collection's cached files a run names is named,
never made, there: none of the account's runs runs until the start hands its
folder over. So is a folder of the server's own that holds anything while
the start's pass is not over, which the pass alone hands over; once it is
over, and before when the folder holds nothing, a request hands it over.
A cache or an add whose look at whether the folder was handed over cannot
be made now cannot tell: it refuses in words that say so, and hands
nothing over.

Node code runs confined here as a hosted deployment runs it
(``folder_links.confined``): each account's as a system account of its own,
the start's pass over but where a test says otherwise. Names main lacks are
looked up inside the tests, so the module imports there and each test fails
on its own.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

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

#: The system account of the account :data:`KEY` (``accounts.uid_of``).
ACCOUNT_7 = 2_000_007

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


def test_the_size_of_the_cached_files_of_an_account_not_handed_over_yet_answers_503(confined):
    """The size of an account's cached files, which the room of a cache or an
    add is decided on (``cache_collection.check_room``), read in the media
    folder of an account whose folder the server's start has not handed to
    its system account yet, answers 503 in words that say so, not 0 bytes;
    in an account with no folder, 0."""
    from utk_curio.backend.app.discovery.application import cache_collection

    _cached_file(KEY)
    _not_handed_over_yet(KEY, confined)

    assert _refusal(lambda: cache_collection.used_bytes(KEY)) == (
        "FolderBeingHandedOver", 503,
        f"The size of this account's cached files cannot be read now: {HANDED_OVER_AS_IT_STARTS}.",
    )
    assert cache_collection.used_bytes(OWN) == 0


@pytest.mark.parametrize("helper", ["media_file_status", "open_media_file", "kept_bytes"])
def test_a_cached_file_in_an_account_not_handed_over_yet_reads_as_not_there_to_the_media_folders_helpers(
    confined, helper,
):
    """A cached file in the media folder of an account whose folder the
    server's start has not handed to its system account yet reads as a file
    that is not there to the helpers that read that folder: its status is
    None (``media_dirs.media_file_status``), its open raises
    FileNotFoundError (``media_dirs.open_media_file``), and the bytes of the
    folder it is in are 0 (``media_dirs.kept_bytes``). The file stays."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    _cached_file(KEY)
    _not_handed_over_yet(KEY, confined)
    names = ("objects", COLLECTION, f"{FILE_ID}.jpg")

    if helper == "media_file_status":
        assert media_dirs.media_file_status(KEY, *names) is None
    elif helper == "open_media_file":
        with pytest.raises(FileNotFoundError):
            media_dirs.open_media_file(KEY, *names)
    else:
        assert media_dirs.kept_bytes(KEY, names[:-1]) == 0
    assert _media(KEY).joinpath(*names).read_bytes() == b"cached"


@pytest.mark.parametrize("account", ["not-handed-over-yet", "handed-over"])
def test_an_open_on_the_way_that_cannot_be_made_now_counts_0_cached_files_and_raises_for_a_runs_folder(
    confined, monkeypatch, account,
):
    """A collection's file cached in the media folder of an account, whether
    or not the server's start has handed its folder to its system account:
    a count of the collection's cached files whose open on the way to that
    folder cannot be made now, out of open files, is 0 files of 0 bytes
    (``cache_collection.cached_count``), and the folder of those files that
    a run names, made first, raises that error as it met it
    (``cache_collection.objects_dir``). In a folder handed over, a count
    whose opens are made counts the file."""
    import errno

    from utk_curio.backend.app.discovery.application import cache_collection
    from utk_curio.sandbox.isolation import exec_folders

    if account == "handed-over":
        _a_folder_of_the_servers_own()
        key = OWN
        _cached_file(key)
        assert cache_collection.cached_count(key, COLLECTION) == (1, len(b"cached"))
    else:
        key = KEY
        _cached_file(key)
        _not_handed_over_yet(key, confined)
    scratch = os.path.realpath(exec_folders.scratch_base(os.environ["CURIO_SHARED_DATA"]))
    failing, real_open_base = [], exec_folders.open_base

    def open_base(path, *args, **kwargs):
        if failing and os.path.realpath(path) == scratch:
            number = failing.pop()
            raise OSError(number, os.strerror(number), os.fspath(path))
        return real_open_base(path, *args, **kwargs)

    monkeypatch.setattr(exec_folders, "open_base", open_base)

    failing.append(errno.EMFILE)
    assert cache_collection.cached_count(key, COLLECTION) == (0, 0)
    assert failing == [], "the count met no open that cannot be made now"
    failing.append(errno.EMFILE)
    with pytest.raises(OSError) as raised:
        cache_collection.objects_dir(key, COLLECTION)
    assert failing == [], "the run's folder met no open that cannot be made now"
    assert raised.value.errno == errno.EMFILE, raised.value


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


def _a_folder_of_the_servers_own():
    """Fails, never skips, where this process makes no folder of the
    server's own, one of the system's first account: the unit job's image
    runs the backend so."""
    if not HANDS_OVER:
        pytest.fail("a folder of the server's own needs the system's first account, as in the CI image")


def _the_pass_not_over():
    """``exec-scratch`` with no mark of the start's pass
    (``account_folders.MARK``), which ``folder_links.confined`` writes: the
    pass is not over, as while a deployment's first start hands the
    accounts' folders over, or after a start that left an account."""
    from utk_curio.sandbox.isolation import account_folders, exec_folders

    (Path(exec_folders.scratch_base(os.environ["CURIO_SHARED_DATA"])) / account_folders.MARK).unlink(missing_ok=True)


def _owner_and_mode(path) -> tuple:
    status = os.lstat(path)
    return status.st_uid, status.st_gid, stat.S_IMODE(status.st_mode)


def _row():
    from utk_curio.backend.app.discovery.application import media

    return media.IndexRow(file_id=FILE_ID, relpath="walks/a.jpg", ext="jpg", kind="image", bytes=6, mtime="0")


def test_a_cached_file_in_a_folder_of_the_servers_own_before_the_pass_is_over_answers_503_in_words_that_say_so(
    confined,
):
    """While the start's pass is not over, the folder of an account that is
    the server's own and holds anything is the pass's alone to hand over: a
    service's cached file looked for there answers 503 in words that say an
    account's files are not ready yet, and the folder stays the server's, as
    it was."""
    from utk_curio.backend.app.discovery.application import media

    _a_folder_of_the_servers_own()
    _cached_file(KEY)
    _the_pass_not_over()
    folder = _media(KEY).parent
    was = _owner_and_mode(folder)

    assert _refusal(lambda: media._cached(KEY, COLLECTION, _row(), None)) == (
        "FolderBeingHandedOver", 503, f"This file cannot be read now: {HANDED_OVER_AS_IT_STARTS}.",
    )
    assert was == (0, 0, 0o755) and _owner_and_mode(folder) == was


@pytest.mark.parametrize("found", ["the-pass-over", "nothing-in-it", "no-accounts"])
def test_a_folder_of_the_servers_own_is_handed_over_or_read_where_nothing_waits_for_the_pass(
    confined, monkeypatch, found,
):
    """The folder of an account that is the server's own: once the start's
    pass is over, a request hands it to the account's system account and
    reads its cached file; before that, one that holds nothing is handed
    over all the same, nothing in it waiting for the pass. Where no account
    runs as a system account of its own, where no pass runs, a request reads
    the cached file and leaves the folder the server's."""
    from utk_curio.backend.app.discovery.application import media
    from utk_curio.backend.app.discovery.application.cache_collection import cached_name

    _a_folder_of_the_servers_own()
    folder = _media(KEY).parent
    if found == "nothing-in-it":
        folder.mkdir(parents=True)
    else:
        _cached_file(KEY)
    if found != "the-pass-over":
        _the_pass_not_over()
    if found == "no-accounts":
        monkeypatch.delenv("CURIO_EXEC_USER")

    located = media._cached(KEY, COLLECTION, _row(), None)

    names = ("objects", COLLECTION, cached_name(FILE_ID, "jpg"))
    assert located.held == (None if found == "nothing-in-it" else (KEY, names)), located
    if found == "no-accounts":
        assert _owner_and_mode(folder) == (0, 0, 0o755)
    else:
        assert _owner_and_mode(folder) == (ACCOUNT_7, ACCOUNT_7, 0o710)


#: What the look at whether an account's folder was handed over
#: (``exec_folders._left_to_the_pass``) opens: the folder's listing, and the
#: base it reads the start's pass's mark in.
THE_LOOKS_OPENS = ("its-listing", "the-passs-mark")


def _the_look_meets(patched, number, where):
    """Each look at whether an account's folder was handed over
    (``exec_folders._left_to_the_pass``) meets the error *number*, naming
    what it opened, as it opens what *where* names (:data:`THE_LOOKS_OPENS`):
    the folder's listing (``exec_folders.Folder.scan``), or the base it
    reads the pass's mark in (``exec_folders.open_base``); every other open
    is made as it was. *patched* takes this back."""
    import threading

    from utk_curio.sandbox.isolation import exec_folders

    looking = threading.local()
    real_look, real_scan, real_open_base = (
        exec_folders._left_to_the_pass, exec_folders.Folder.scan, exec_folders.open_base,
    )

    def meets(name, path):
        if where == name and getattr(looking, "now", False):
            raise OSError(number, os.strerror(number), os.fspath(path))

    def left_to_the_pass(*args, **kwargs):
        looking.now = True
        try:
            return real_look(*args, **kwargs)
        finally:
            looking.now = False

    def scan(self):
        meets("its-listing", self.path)
        return real_scan(self)

    def open_base(*args, **kwargs):
        meets("the-passs-mark", args[0])
        return real_open_base(*args, **kwargs)

    patched.setattr(exec_folders, "_left_to_the_pass", left_to_the_pass)
    patched.setattr(exec_folders.Folder, "scan", scan)
    patched.setattr(exec_folders, "open_base", open_base)


@pytest.mark.parametrize("where", THE_LOOKS_OPENS)
def test_a_cache_whose_look_at_the_hand_over_cannot_be_made_now_says_so_and_hands_nothing_over(
    confined, tmp_path, monkeypatch, where,
):
    """A cache of a bucket collection's files for an account whose folder is
    the server's own and holds a file, once the start's pass is over, whose
    look at whether that folder was handed over meets an open that cannot be
    made now, out of open files, as it lists the folder or opens the base it
    reads the pass's mark in, cannot tell: it fetches nothing, makes no
    folder there, leaves the folder the server's, as it was, and refuses
    with 503, in words that say it cannot be made now and name no folder,
    which its job gives."""
    import errno

    from utk_curio.backend.app.discovery.application import cache_collection

    _a_folder_of_the_servers_own()
    _cached_file(KEY)
    folder = _media(KEY).parent
    was = _owner_and_mode(folder)
    dataset = _index(tmp_path, ["walks/a.mp4"])
    fetched = []
    _the_look_meets(monkeypatch, errno.EMFILE, where)

    refused = _refusal(lambda: cache_collection.cache(KEY, dataset, _Bucket(before=fetched.append)))

    assert refused == (
        "FolderNotOpenedNow", 503, f"These files cannot be cached now: {os.strerror(errno.EMFILE)}",
    ), refused
    assert fetched == [], f"a refused cache fetched {fetched}"
    assert not (_media(KEY) / "objects" / dataset["id"]).exists(), "a refused cache made a folder"
    assert was == (0, 0, 0o755) and _owner_and_mode(folder) == was


@pytest.mark.parametrize("where", THE_LOOKS_OPENS)
def test_an_add_whose_look_at_the_hand_over_cannot_be_made_now_says_so_and_asks_nothing(confined, monkeypatch, where):
    """An add of a service's images for an account whose folder is the
    server's own and holds a file, once the start's pass is over, whose look
    at whether that folder was handed over meets an open that cannot be made
    now, out of open files, as it lists the folder or opens the base it
    reads the pass's mark in, cannot tell: it asks the service nothing, adds
    nothing, leaves the folder the server's, as it was, and refuses with
    503, in words that say it cannot be made now and name no folder, which
    its job gives."""
    import errno

    from utk_curio.backend.app.discovery.application.service_acquire import ServiceAcquire
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest

    _a_folder_of_the_servers_own()
    _cached_file(KEY)
    folder = _media(KEY).parent
    was = _owner_and_mode(folder)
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
    _the_look_meets(monkeypatch, errno.EMFILE, where)

    refused = _refusal(lambda: acquirer.acquire(manifest, "images", parameters=RECORDED))

    assert refused == (
        "FolderNotOpenedNow", 503, f"Street-level images cannot be added now: {os.strerror(errno.EMFILE)}",
    ), refused
    assert (asked, added) == ([], []), "a refused add asked the service or added a dataset"
    assert was == (0, 0, 0o755) and _owner_and_mode(folder) == was


@pytest.mark.parametrize("path", ["a-thumbnail", "a-cache", "an-add"])
def test_a_folder_the_pass_alone_hands_over_is_told_before_an_open_that_cannot_be_made_now(
    confined, tmp_path, monkeypatch, path,
):
    """While the start's pass is not over, the folder of an account that is
    the server's own and holds anything is the pass's alone to hand over: a
    thumbnail's look-ups, a cache of a bucket collection's files and an add
    of a service's images, each meeting an open that cannot be made now, out
    of open files, as the walk to that folder starts, answer 503 in words
    that say an account's files are not ready yet, the hand-over told before
    that open. The cache fetches nothing, the add asks the service nothing,
    and the folder stays the server's, as it was."""
    import errno
    from types import SimpleNamespace

    from utk_curio.backend.app.discovery.application import cache_collection, media
    from utk_curio.backend.app.discovery.application.service_acquire import ServiceAcquire
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
    from utk_curio.sandbox.isolation import exec_folders

    _a_folder_of_the_servers_own()
    _cached_file(KEY)
    _the_pass_not_over()
    folder = _media(KEY).parent
    was = _owner_and_mode(folder)
    failing, met, real_open_base = [], [], exec_folders.open_base

    def open_base(*args, **kwargs):
        if failing:
            number = failing.pop()
            met.append(os.fspath(args[0]))
            raise OSError(number, os.strerror(number), os.fspath(args[0]))
        return real_open_base(*args, **kwargs)

    monkeypatch.setattr(exec_folders, "open_base", open_base)
    done = []

    def refused(call):
        failing.append(errno.EMFILE)
        return _refusal(call)

    if path == "a-thumbnail":
        found = media.Located(
            dataset_id=COLLECTION, row=_row(), local=None, provider=None,
            held=(KEY, ("objects", COLLECTION, f"{FILE_ID}.jpg")),
        )
        said = ("FolderBeingHandedOver", 503, f"This file cannot be read now: {HANDED_OVER_AS_IT_STARTS}.")
        assert refused(lambda: media._cached(KEY, COLLECTION, _row(), None, to_draw=True)) == said
        assert refused(lambda: media.thumbnail(SimpleNamespace(user_key=KEY), found)) == said
    elif path == "a-cache":
        dataset = _index(tmp_path, ["walks/a.mp4"])
        said = ("FolderBeingHandedOver", 503, f"These files cannot be cached now: {HANDED_OVER_AS_IT_STARTS}.")
        assert refused(lambda: cache_collection.cache(KEY, dataset, _Bucket(before=done.append))) == said
    else:
        def ask(manifest):
            done.append(manifest.dir_name)
            raise AssertionError(f"{manifest.dir_name} was asked")

        acquirer = ServiceAcquire(
            user_key=KEY, service_for=ask, find_held=lambda *_names: None,
            install_bytes=lambda *args, **_kwargs: done.append(args),
            install_path=lambda *args, **_kwargs: done.append(args),
        )
        manifest = load_source_manifest(SHIPPED_ROOT / SOURCE)
        said = ("FolderBeingHandedOver", 503, f"Street-level images cannot be added now: {HANDED_OVER_AS_IT_STARTS}.")
        assert refused(lambda: acquirer.acquire(manifest, "images", parameters=RECORDED)) == said
    scratch = os.path.realpath(exec_folders.scratch_base(os.environ["CURIO_SHARED_DATA"]))
    assert met and {os.path.realpath(at) for at in met} == {scratch}, (
        f"the open that cannot be made now was met at {met}, not at {scratch}"
    )
    assert done == [], f"a refused {path} fetched, asked or added {done}"
    assert was == (0, 0, 0o755) and _owner_and_mode(folder) == was
