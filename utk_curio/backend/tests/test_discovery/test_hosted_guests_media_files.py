"""A file in the hosted guests' folder of the shared guest account's media
folder is opened as theirs where each account runs as a system account of
its own (``media_dirs.media_folder``): a file of several names their runs
made there is served, and one of several names of another owner there is
not. A collection a hosted guest added goes at a start only with its files
cached in that account's media folder (``user_store.drop_uploads``), and
stays whole for a later start when their removal fails partway. Checked as
the CI image runs the backend, by the system's first account, with
``curio-exec`` as the execution account, in the test's own folder.
"""

import errno
import json
import os
import sys

import pytest

from utk_curio.backend.tests._support import folder_links

#: The execution account the CI image makes.
EXEC_USER = "curio-exec"

#: A hosted guest's folder, named as ``visitor_copies.visitor_of`` names it.
VISITOR = "v" + "0123456789abcdef" * 2

#: A run's folder (``media_dirs.kept_media_name``).
RUN = "k" + "fedcba9876543210" * 2

#: What a run derived.
FRAME = b"a frame a hosted guest's run derived"

#: A collection the hosted guest VISITOR added, as the shared guest
#: account's store names its folder (``visitor_copies.added_by``), and the
#: id of its one file.
UPLOAD = f"imported.{VISITOR}.x0123456789ab"
FILE_ID = "0123456789abcdef"

#: A second collection the hosted guest VISITOR added.
UPLOAD_2 = f"imported.{VISITOR}.x0123456789cd"


def _as_the_ci_image_runs():
    """Fails, never skips, where the backend cannot run as the CI image runs
    it, each account as a system account of its own: Linux, the system's
    first account and the execution account :data:`EXEC_USER`. The unit
    job's image runs it so."""
    import pwd

    if not sys.platform.startswith("linux") or os.getuid() != 0:
        pytest.fail("this needs Linux and the system's first account, as in the CI image")
    try:
        pwd.getpwnam(EXEC_USER)
    except KeyError:
        pytest.fail(f"the {EXEC_USER} account is not on this system; the CI image makes it")


def _hosted_guests_run(tmp_path, monkeypatch):
    """The folder of the run :data:`RUN` in the hosted guest :data:`VISITOR`'s
    own folder, every folder on the way as the start and their runs leave
    it, where each account runs as a system account of its own, in the
    test's own folder: its path. Fails, never skips, where the backend
    cannot run so (:func:`_as_the_ci_image_runs`)."""
    from utk_curio.sandbox.isolation import accounts, exec_folders

    _as_the_ci_image_runs()
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    users = tmp_path / exec_folders.SCRATCH_SUBDIR / exec_folders.USERS
    guest = users / accounts.GUEST_KEY
    run = guest / "media" / "visitors" / VISITOR / "kept" / RUN
    run.mkdir(parents=True)
    for folder in (users.parent, users):
        os.chmod(folder, 0o711)
    for folder, owner, mode in (
        (guest, accounts.BASE, exec_folders.ACCOUNT_FOLDER_MODE),
        (guest / "media", accounts.BASE, exec_folders.MEDIA_MODES[0]),
        (guest / "media" / "visitors", accounts.VISITORS, 0o700),
        (guest / "media" / "visitors" / VISITOR, accounts.VISITORS, 0o700),
        (guest / "media" / "visitors" / VISITOR / "kept", accounts.VISITORS, 0o700),
        (run, accounts.VISITORS, 0o700),
    ):
        os.chown(folder, owner, owner)
        os.chmod(folder, mode)
    return run


def _of_two_names(run, name, owner):
    """The file *name* of the run's folder *run*, *owner*'s, given a second
    name beside it."""
    path = run / name
    path.write_bytes(FRAME)
    os.chown(path, owner, owner)
    os.chmod(path, 0o600)
    os.link(path, run / f"again-{name}")


def test_a_file_of_several_names_the_hosted_guests_runs_made_in_their_folder_is_served(tmp_path, monkeypatch):
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts

    run = _hosted_guests_run(tmp_path, monkeypatch)
    _of_two_names(run, "frame.png", accounts.VISITORS)

    names = (*media_dirs.derived_names(VISITOR, kept=RUN), "frame.png")
    with media_dirs.open_media_file(accounts.GUEST_KEY, *names) as handle:
        assert handle.read() == FRAME


def test_a_file_of_several_names_of_another_owner_in_their_folder_is_not_served(tmp_path, monkeypatch):
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts

    run = _hosted_guests_run(tmp_path, monkeypatch)
    _of_two_names(run, "frame.png", accounts.BASE)

    names = (*media_dirs.derived_names(VISITOR, kept=RUN), "frame.png")
    with pytest.raises(FileNotFoundError):
        media_dirs.open_media_file(accounts.GUEST_KEY, *names)


def _given_to(folder, uid):
    """Give *folder* and everything in it to *uid* and its group, following
    no link."""
    os.lchown(folder, uid, uid)
    for here, folders, files in os.walk(folder):
        for name in folders + files:
            os.lchown(os.path.join(here, name), uid, uid)


def _a_collection_a_hosted_guest_added(name) -> tuple:
    """The collection *name*, as the store names its folder (``<id>@1``,
    :data:`UPLOAD` its id in most tests), that a hosted guest added to the
    shared guest account's store, with its index row, its one file's
    thumbnail in the store and that file cached in the account's media
    folder: ``(collection, thumbnail, cached)``, their paths."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts

    dataset_id = name.split("@", 1)[0]
    collection = dataset_dir(accounts.GUEST_KEY, name)
    (collection / "data").mkdir(parents=True)
    (collection / "manifest.json").write_text(json.dumps({
        "id": dataset_id, "name": "Survey", "version": "1.0.0", "format": "collection",
        "dataFile": "data/index.parquet", "compatibility": {"major": 1},
        "collection": {"kind": "image", "sourceId": "source.curio.example-storage@1", "resourceId": "survey",
                       "fileCount": 1},
    }), encoding="utf-8")
    pq.write_table(pa.table({"file_id": [FILE_ID], "kind": ["image"]}), collection / "data" / "index.parquet")
    assert index_repo.upsert_from_dir(accounts.GUEST_KEY, collection) is not None
    thumbnail = media_dirs.media_cache_dir(accounts.GUEST_KEY, dataset_id) / f"{FILE_ID}.webp"
    thumbnail.write_bytes(b"a thumbnail")
    cached = media_dirs.media_work_root(accounts.GUEST_KEY) / "objects" / dataset_id / f"{FILE_ID}.jpg"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"a cached file")
    return collection, thumbnail, cached


def test_a_collection_a_hosted_guest_added_goes_at_a_start_only_with_its_cached_files(app, monkeypatch):
    """A collection a hosted guest added to the shared guest account's store,
    its files cached in that account's media folder and its thumbnails in the
    store, is kept whole by a start's drop while the account's folder is the
    execution account's, as an earlier start left it: its folder, its index
    row, its cached files and its thumbnails stay, and the drop names it
    among those it left. Once the folder is handed over, a drop deletes it
    with its cached files and its thumbnails."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.datasets.repositories import user_store
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts, exec_folders

    _as_the_ci_image_runs()
    name = f"{UPLOAD}@1"
    with folder_links.confined(monkeypatch) as exec_uid:
        collection, thumbnail, cached = _a_collection_a_hosted_guest_added(name)
        media = media_dirs.media_work_root(accounts.GUEST_KEY)
        _given_to(media.parent, exec_uid)

        assert user_store.drop_uploads(accounts.GUEST_KEY) == [name]
        assert collection.is_dir(), "the collection went while its cached files could not"
        assert index_repo.get_by_dir(accounts.GUEST_KEY, name) is not None, "its index row went"
        assert cached.is_file(), "its cached file went"
        assert thumbnail.is_file(), "its thumbnail went"

        _given_to(media.parent, accounts.BASE)
        os.chmod(media.parent, exec_folders.ACCOUNT_FOLDER_MODE)

        assert user_store.drop_uploads(accounts.GUEST_KEY) == []
        assert not collection.exists(), "the collection stayed once its folder was handed over"
        assert index_repo.get_by_dir(accounts.GUEST_KEY, name) is None, "its index row stayed"
        assert not cached.parent.exists(), "its cached files stayed"
        assert not thumbnail.exists(), "its thumbnail stayed"


def test_a_collection_whose_files_a_drop_could_not_all_remove_stays_whole_for_the_next_drop(app, monkeypatch):
    """Once the shared guest account's folder is handed over, a start's drop
    whose removal of what Curio made from a hosted guest's collection's
    files fails partway, here its cached files after its thumbnails, keeps
    the collection whole, its folder and its index row, with what of those
    files stays, and names it among those it left. The next drop deletes it
    with all of them, what went already taken as removed."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.datasets.repositories import user_store
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts, exec_folders

    _as_the_ci_image_runs()
    name = f"{UPLOAD}@1"
    with folder_links.confined(monkeypatch):
        collection, thumbnail, cached = _a_collection_a_hosted_guest_added(name)
        media = media_dirs.media_work_root(accounts.GUEST_KEY)
        derived = media / "kept" / RUN / "frames" / UPLOAD / "0.jpg"
        derived.parent.mkdir(parents=True)
        derived.write_bytes(FRAME)
        _given_to(media.parent, accounts.BASE)
        os.chmod(media.parent, exec_folders.ACCOUNT_FOLDER_MODE)
        removing = exec_folders.Folder.remove
        failed = []

        def failing_once(folder, entry, *args, **kwargs):
            if entry == UPLOAD and not failed:
                failed.append(entry)
                raise OSError(errno.EIO, "Input/output error")
            return removing(folder, entry, *args, **kwargs)

        monkeypatch.setattr(exec_folders.Folder, "remove", failing_once)

        assert user_store.drop_uploads(accounts.GUEST_KEY) == [name]
        assert failed == [UPLOAD], "the removal of the collection's cached files was not made"
        assert collection.is_dir(), "the collection went while its cached files stayed"
        assert index_repo.get_by_dir(accounts.GUEST_KEY, name) is not None, "its index row went"
        assert cached.is_file(), "its cached file went"
        assert derived.is_file(), "a file a run derived from it went"
        assert not thumbnail.exists(), "its thumbnail, removed before the removal failed, stayed"

        assert user_store.drop_uploads(accounts.GUEST_KEY) == []
        assert not collection.exists(), "the collection stayed"
        assert index_repo.get_by_dir(accounts.GUEST_KEY, name) is None, "its index row stayed"
        assert not cached.parent.exists(), "its cached files stayed"
        assert not derived.parent.exists(), "the files a run derived from it stayed"


def test_a_collection_whose_frame_a_drop_leaves_in_place_stays_whole_for_the_next_drop(app, monkeypatch):
    """Once the shared guest account's folder is handed over, a start's drop
    whose removal of what Curio made from a hosted guest's collection's
    files leaves a frame a run derived from it in place without raising,
    its unlink leaving it, keeps the collection whole, its folder and its
    index row, with that frame, and names it among those it left. Once the
    frame can go, the next drop deletes the collection with it."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.datasets.repositories import user_store
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts, exec_folders

    _as_the_ci_image_runs()
    name = f"{UPLOAD}@1"
    with folder_links.confined(monkeypatch):
        collection, _thumbnail, cached = _a_collection_a_hosted_guest_added(name)
        media = media_dirs.media_work_root(accounts.GUEST_KEY)
        derived = media / "kept" / RUN / "frames" / UPLOAD / "0.jpg"
        derived.parent.mkdir(parents=True)
        derived.write_bytes(FRAME)
        _given_to(media.parent, accounts.BASE)
        os.chmod(media.parent, exec_folders.ACCOUNT_FOLDER_MODE)
        unlinking = exec_folders.Folder._unlinked
        holding, held = [True], []

        def unlinked(folder, entry):
            if holding and entry == derived.name:
                held.append(entry)
                return False  # it stays, as a file its unlink cannot take does
            return unlinking(folder, entry)

        monkeypatch.setattr(exec_folders.Folder, "_unlinked", unlinked)

        assert user_store.drop_uploads(accounts.GUEST_KEY) == [name]
        assert held == [derived.name], "the frame's unlink was not made"
        assert collection.is_dir(), "the collection went while a frame derived from it stayed"
        assert index_repo.get_by_dir(accounts.GUEST_KEY, name) is not None, "its index row went"
        assert derived.read_bytes() == FRAME, "the frame went"

        holding.clear()

        assert user_store.drop_uploads(accounts.GUEST_KEY) == []
        assert not collection.exists(), "the collection stayed"
        assert index_repo.get_by_dir(accounts.GUEST_KEY, name) is None, "its index row stayed"
        assert not cached.parent.exists(), "its cached files stayed"
        assert not derived.parent.exists(), "the frame a run derived from it stayed"


def test_a_drop_whose_look_cannot_be_made_now_keeps_each_upload_of_a_folder_not_handed_over(app, monkeypatch):
    """A start's drop in the shared guest account while its folder is the
    execution account's, as an earlier start left it, whose look at whether
    the folder was handed over meets an open that cannot be made now, out
    of open files, keeps whole the collection a hosted guest added and the
    one after it: their folders, index rows, cached files and thumbnails
    stay, and the drop names both among those it left, each one's removal
    finding the folder not handed over as it opens it."""
    from utk_curio.backend.app.datasets.repositories import index as index_repo
    from utk_curio.backend.app.datasets.repositories import user_store
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import accounts, exec_folders

    _as_the_ci_image_runs()
    names = [f"{UPLOAD}@1", f"{UPLOAD_2}@1"]
    with folder_links.confined(monkeypatch) as exec_uid:
        added = {name: _a_collection_a_hosted_guest_added(name) for name in names}
        _given_to(media_dirs.media_work_root(accounts.GUEST_KEY).parent, exec_uid)
        scratch = os.path.realpath(exec_folders.scratch_base(os.environ["CURIO_SHARED_DATA"]))
        failing, real_open_base = [errno.EMFILE], exec_folders.open_base

        def open_base(path, *args, **kwargs):
            if failing and os.path.realpath(path) == scratch:
                number = failing.pop()
                raise OSError(number, os.strerror(number), os.fspath(path))
            return real_open_base(path, *args, **kwargs)

        monkeypatch.setattr(exec_folders, "open_base", open_base)

        left = user_store.drop_uploads(accounts.GUEST_KEY)

        assert failing == [], "the look at whether the folder was handed over met no open that cannot be made now"
        assert sorted(left) == names, left
        for name, (collection, thumbnail, cached) in added.items():
            assert collection.is_dir(), f"{name} went while its cached files could not"
            assert index_repo.get_by_dir(accounts.GUEST_KEY, name) is not None, f"the index row of {name} went"
            assert cached.is_file(), f"the cached file of {name} went"
            assert thumbnail.is_file(), f"the thumbnail of {name} went"
