"""Publishing a dataset keeps a fixed copy of each file its rows name, which
the publisher's later runs leave as it was, and each copy of the dataset into
another account brings those files: an add links the fixed copy, and copies
a file that is not one yet, while Save a copy and an owner's Apply give the
account a copy of its own, and a copy that fails takes back what it put, the
collections it made among it, and says why. At a start, the files of each
dataset published before are made fixed copies, once for the account the
server runs as, every file of a run's folder however many it holds.

Node code runs confined here as a hosted deployment runs it, each account's
as a system account of its own (``folder_links.confined``). The unit job runs
these as the account the CI image's server runs as, which hands files to
those system accounts; where this process cannot, the checks of who owns a file and of a second add
are left out, and a start's tests run with isolation off. Names main lacks are
looked up inside the tests, so the module imports there and each test fails on
its own.

With isolation on, the reads of a dataset's rows that a copy or a publish
asks the sandbox for are answered by the sandbox's own route in this process
(``sandbox_reads.answered_here``), so the rows a test writes lie in a folder
those reads come from, the launch folder's ``datasets/``.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import stat

import pytest

from utk_curio.backend.tests._support import folder_links, sandbox_reads

#: Whether this process hands files to another account, read before the
#: ``confined`` fixture makes it think it does.
HANDS_OVER = hasattr(os, "geteuid") and os.geteuid() == 0

#: The folder of a run (``media_dirs.kept_media_name``), a collection, and the
#: id of one of its files.
RUN = "k" + "0" * 31 + "1"
RUN2 = "k" + "0" * 31 + "2"
COLLECTION = "imported.x0123456789ab"
COLLECTION2 = "imported.x0123456789cd"
FILE_ID = "0123456789abcdef"
#: A file of a collection that no row names.
OTHER_FILE = "fedcba9876543210"

#: The dataset, as its folder is named in a store and in the shared catalog.
ENTRY = "computed.x0123456789ab@1"

#: What the run's frame holds.
FRAME = b"frame"

#: The accounts of the tests that make no account of the database.
FROM, TO, ALSO = "8", "9", "10"

#: How the words of a copy whose files find no room end.
NO_ROOM = f" could not be copied: {os.strerror(errno.ENOSPC)}."

#: Why a request that meets an account whose folder is not its system
#: account's yet is refused, and how the words of such a copy end.
HANDED_OVER_AS_IT_STARTS = "an account's files are not ready yet. The server hands each account its files as it starts"
NOT_HANDED_OVER = f" could not be copied: {HANDED_OVER_AS_IT_STARTS}."


@pytest.fixture()
def confined(app, monkeypatch):
    """Node code confined as a hosted deployment runs it
    (``folder_links.confined``), the reads of a dataset's rows answered by
    the sandbox's own route in this process (``sandbox_reads.answered_here``).
    Yields the execution account's uid."""
    sandbox_reads.answered_here(monkeypatch)
    with folder_links.confined(monkeypatch) as uid:
        yield uid


@pytest.fixture()
def as_deployed(app, monkeypatch):
    """Node code confined where this process hands files over, as a hosted
    deployment runs it, each account's as a system account of its own, the
    reads of a dataset's rows answered as :func:`confined` answers them; with
    isolation off anywhere else, where node code writes files of the server's
    own account. Yields the execution account's uid, None for the server's
    own."""
    if not HANDS_OVER:
        yield None
        return
    sandbox_reads.answered_here(monkeypatch)
    with folder_links.confined(monkeypatch) as uid:
        yield uid


def _media(key):
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    return media_dirs.media_work_root(key)


def _frame(key):
    """The frame of the run's folder RUN in the media folder of *key*."""
    return _media(key) / "kept" / RUN / "frames" / COLLECTION / "0.jpg"


def _run(key, uid):
    """The run's folder RUN of *key* as a run leaves it, holding one frame,
    the execution account's where this process hands files over."""
    frame = _frame(key)
    frame.parent.mkdir(parents=True)
    frame.write_bytes(FRAME)
    if HANDS_OVER and uid is not None:
        os.chown(frame, uid, -1)
    return frame


def _rows(parent, name=ENTRY, *, publisher=None, runs=(RUN,), collections=(COLLECTION,)):
    """A dataset folder in *parent* whose rows name the frame of each run's
    folder of *runs*, one row for each of the *collections* it was derived
    from, recording *publisher* as the published ones do."""
    folder = parent / name
    (folder / "data").mkdir(parents=True)
    manifest = {
        "id": name.split("@", 1)[0], "name": "Rows", "version": "1.0.0", "format": "json",
        "dataFile": "data/rows.json", "compatibility": {"major": 1},
    }
    if publisher is not None:
        manifest["publisher"] = publisher
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    rows = [
        {"image_url": f"/api/datasets/{collection}/media/{FILE_ID}?variant=original&kept={run}"}
        for run in runs for collection in collections
    ]
    (folder / "data" / "rows.json").write_text(json.dumps(rows), encoding="utf-8")
    return folder


def _collection(key, name=COLLECTION, files=(FILE_ID,), *, index=None):
    """The collection *name* in the store of the account *key*, as an add of
    a resource from the Discovery Catalog keeps one: its manifest, and its
    index of the files *files*, or the bytes *index* in its place."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    folder = dataset_dir(key, f"{name}@1")
    (folder / "data").mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({
        "id": name, "name": "Survey", "version": "1.0.0", "format": "collection",
        "dataFile": "data/index.parquet", "compatibility": {"major": 1},
        "collection": {"kind": "image", "sourceId": "source.curio.example-storage@1", "resourceId": "survey",
                       "fileCount": len(files)},
    }), encoding="utf-8")
    if index is None:
        pq.write_table(pa.table({"file_id": list(files), "kind": ["image"] * len(files)}),
                       folder / "data" / "index.parquet")
    else:
        (folder / "data" / "index.parquet").write_bytes(index)
    return folder


def _refusal(call):
    """What *call* raised, as a route reads it: the error's class, its status
    and its words; None when it raised nothing."""
    try:
        call()
    except Exception as error:  # noqa: BLE001 - the test reads what it raised
        return type(error).__name__, getattr(error, "status", None), str(error)
    return None


@contextlib.contextmanager
def _holding(collections):
    """What a caller of carry holds while it copies: the install lock of each
    of the *collections* the copy brings into a store (``carry.to_hold``),
    giving their folders (``installer.install_locks``)."""
    from utk_curio.backend.app.datasets.install import installer

    with installer.install_locks(dict.fromkeys(collections, "Rows")) as held:
        yield held


def _into(source, key, folders):
    """``carry.into_account`` as its callers call it, holding what it brings
    into the store of *key* (:func:`_holding`)."""
    from utk_curio.backend.app.datasets.install import carry

    with _holding(carry.to_hold(source, key, folders)) as held:
        carry.into_account(source, key, folders, held=held)


def _from_catalog(entry_name, key, dest):
    """``carry.from_catalog`` as an add calls it, holding what it brings
    into the store of *key* (:func:`_holding`)."""
    from utk_curio.backend.app.datasets.install import carry

    with _holding(carry.to_hold_from_catalog(entry_name, key, dest)) as held:
        carry.from_catalog(entry_name, key, dest, held=held)


def _no_room_on_the_second(monkeypatch, module, name):
    """*module*'s function *name* where the disk has room for its first call
    alone: the paths each call that found room wrote."""
    real = getattr(module, name)
    written = []

    def room_for_one(path, *args, **kwargs):
        if written:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), os.fspath(path))
        written.append(path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(module, name, room_for_one)
    return written


def _runs_held(key):
    """The runs' folders the media folder of *key* holds."""
    runs = _media(key) / "kept"
    return sorted(path.name for path in runs.iterdir()) if runs.is_dir() else []


def _published(entry_name=ENTRY):
    from utk_curio.backend.app.datasets.install import carry

    return carry.companion(entry_name) / "kept" / RUN / "frames" / COLLECTION / "0.jpg"


def _inode(path):
    """``(device, inode)`` of *path* itself; None where nothing is."""
    try:
        status = os.lstat(path)
    except FileNotFoundError:
        return None
    return status.st_dev, status.st_ino


def _account(db, username):
    from utk_curio.backend.app.users.models import User

    user = User(username=username, name=username.title(), email=f"{username}@test.com")
    db.session.add(user)
    db.session.commit()
    return user


def _published_before(db, tmp_path, monkeypatch, uid):
    """A dataset published and added before publishing kept fixed copies:
    its published frame a second name of the publisher's, and the adder's a
    third. The publisher's frame, and the adder's key."""
    from utk_curio.backend.app.projects.services import _user_dir_key

    publisher, adder = _account(db, "publisher"), _account(db, "adder")
    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    _rows(catalog, publisher=str(publisher))
    frame = _run(_user_dir_key(publisher), uid)
    for name in (_published(), _frame(_user_dir_key(adder))):
        name.parent.mkdir(parents=True)
        os.link(frame, name)
    return frame, _user_dir_key(adder)


def test_a_published_file_is_a_fixed_copy(confined, tmp_path):
    """Publishing keeps a copy of its own of each file the rows name, which
    every account may read and only the server's account may write, so the
    publisher's later writes to its file leave what was published as it
    was."""
    from utk_curio.backend.app.datasets.install import carry

    frame = _run(FROM, confined)
    entry = _rows(tmp_path / "datasets" / "catalog")

    carry.publish(FROM, entry)

    published = _published(entry.name)
    assert _inode(published) != _inode(frame), "the published file is the publisher's own file"
    kept = os.lstat(published)
    assert stat.S_IMODE(kept.st_mode) == 0o644, oct(kept.st_mode)
    if HANDS_OVER:
        assert kept.st_uid == os.geteuid(), kept.st_uid
    with open(frame, "ab") as handle:
        handle.write(b" drawn again")
    assert published.read_bytes() == FRAME


def test_an_added_entry_links_the_fixed_copy(as_deployed, tmp_path):
    """An account that adds a published dataset gets a second name of the
    fixed copy publishing kept, never of the publisher's own file, and so
    does a second account's add."""
    from utk_curio.backend.app.datasets.install import carry

    frame = _run(FROM, as_deployed)
    entry = _rows(tmp_path / "datasets" / "catalog")
    carry.publish(FROM, entry)

    for adder in (TO, ALSO):
        _from_catalog(entry.name, adder, _rows(tmp_path / "datasets" / adder))

    published = _published(entry.name)
    assert _inode(_frame(TO)) != _inode(frame), "the added file is the publisher's own file"
    assert _inode(_frame(TO)) == _inode(published), "the added file is not the published copy"
    assert _frame(TO).read_bytes() == FRAME
    if HANDS_OVER:
        assert _inode(_frame(ALSO)) == _inode(published), "a second add did not get the published copy"


def test_save_a_copy_into_another_account_copies_the_files(confined, tmp_path):
    """Save a copy into another account gives it a copy of its own of each
    file the rows name, with the same bytes, handed to the system account of
    the account that receives it as the other files of its media folder are,
    so the source's later writes leave it as it was."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.sandbox.isolation import accounts, exec_folders

    frame = _run(FROM, confined)
    rows = _rows(tmp_path / "datasets" / "copy")

    _into(carry.Account(FROM), TO, [rows])

    theirs = _frame(TO)
    assert _inode(theirs) != _inode(frame), "the copy's file is the source's own file"
    assert theirs.read_bytes() == FRAME
    _, file_mode = exec_folders.MEDIA_MODES
    assert stat.S_IMODE(os.lstat(theirs).st_mode) == file_mode, oct(os.lstat(theirs).st_mode)
    if HANDS_OVER:
        assert os.lstat(theirs).st_uid == accounts.uid_of(TO), os.lstat(theirs).st_uid
    with open(frame, "ab") as handle:
        handle.write(b" drawn again")
    assert theirs.read_bytes() == FRAME


def test_an_owners_apply_gives_her_a_copy_of_her_own(confined, tmp_path):
    """An owner's Apply of an invited editor's dataset gives her account a
    copy of its own of each file its rows name, her system account's."""
    from utk_curio.backend.app.datasets.application import editor_requests
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.sandbox.isolation import accounts, exec_folders

    frame = _run(FROM, confined)
    rows = _rows(user_datasets_dir(FROM))

    with _holding(carry.to_hold(carry.Account(FROM), TO, [rows])) as held:
        editor_requests._copy(FROM, TO, ENTRY, held=held)

    hers = _frame(TO)
    assert _inode(hers) != _inode(frame), "her file is the editor's own file"
    assert hers.read_bytes() == FRAME
    _, file_mode = exec_folders.MEDIA_MODES
    assert stat.S_IMODE(os.lstat(hers).st_mode) == file_mode, oct(os.lstat(hers).st_mode)
    if HANDS_OVER:
        assert os.lstat(hers).st_uid == accounts.uid_of(TO), os.lstat(hers).st_uid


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


def _an_owners_apply(dir_names, dataset_id, name, **request):
    """The owner's Apply, on her dataflow, of the request of the invited
    editor FROM that TO, the owner, add the folders *dir_names* of his store,
    the dataset *dataset_id* named *name* (the kind's Apply,
    ``datasets/application/editor_requests.apply``): what it raised, as a
    route reads it (:func:`_refusal`)."""
    from types import SimpleNamespace

    from utk_curio.backend.app.datasets.application import editor_requests

    flow = SimpleNamespace(owner_key=TO, user=None, project_id="flow")
    asked = {"store": FROM, "dirNames": list(dir_names), "datasetId": dataset_id, "datasetName": name, **request}
    return _refusal(lambda: editor_requests.apply(flow, asked))


def test_save_a_copy_from_an_account_not_handed_over_yet_says_so_and_puts_nothing(confined, tmp_path):
    """Save a copy of a dataflow of an account whose folder the server's
    start has not handed to its system account yet, into an account whose
    folder is its own, refuses with 409, in words that say an account's
    files are not ready yet: the runs' folders the rows name are never read
    as nothing to bring, so no row is pointed at a copy
    that was never made, and nothing is put in the account it copies into."""
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    _not_handed_over_yet(FROM, confined)
    rows = _rows(tmp_path / "datasets" / "copy")
    written = (rows / "data" / "rows.json").read_bytes()

    refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))

    assert refused == ("FilesNotCopied", 409, f"The files of Rows{NOT_HANDED_OVER}"), refused
    assert _runs_held(TO) == [], f"a refused copy left runs' folders: {_runs_held(TO)}"
    assert (rows / "data" / "rows.json").read_bytes() == written, "a refused copy pointed its rows at copies"


def test_a_runs_folder_the_account_holds_is_asked_of_no_other_account(confined, tmp_path):
    """The owner's save of a result looks for the files its rows name among
    her editors' too (``bundle.install_node_output``). What her account holds
    already stays as it is, with nothing asked of an editor whose folder the
    server's start has not handed to his system account yet."""
    from utk_curio.backend.app.datasets.install import carry

    _run(ALSO, confined)
    rows = _rows(tmp_path / "datasets" / "copy")
    carry.bring([ALSO], TO, [rows], name="Rows")
    hers = _inode(_frame(TO))
    _run(FROM, confined)
    _not_handed_over_yet(FROM, confined)

    refused = _refusal(lambda: carry.bring([FROM], TO, [rows], name="Rows"))

    assert (refused, hers is not None, _inode(_frame(TO)) == hers) == (None, True, True), refused


def test_an_owners_apply_from_an_editor_not_handed_over_yet_says_so_and_keeps_nothing(confined, tmp_path):
    """An owner's Apply of a dataset of an invited editor whose folder the
    server's start has not handed to his system account yet refuses with
    409, in words that say so, and takes back the folder it copied into her
    store: she holds neither the dataset nor a run's folder of his."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir, user_datasets_dir

    _run(FROM, confined)
    _not_handed_over_yet(FROM, confined)
    _rows(user_datasets_dir(FROM))

    refused = _an_owners_apply([ENTRY], ENTRY.split("@", 1)[0], "Rows")

    assert refused == ("FilesNotCopied", 409, f"The files of Rows{NOT_HANDED_OVER}"), refused
    assert not dataset_dir(TO, ENTRY).exists(), "a refused Apply left the dataset in her store"
    assert _runs_held(TO) == [], f"a refused Apply left runs' folders: {_runs_held(TO)}"


def test_an_owners_apply_of_a_collection_from_an_editor_not_handed_over_yet_says_so_and_keeps_nothing(
    confined, tmp_path,
):
    """An owner's Apply of a collection of an invited editor whose folder the
    server's start has not handed to his system account yet refuses with
    409, in words that say so: his cached files are never read as none, and
    she holds neither the collection's folder nor a cached file of it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    cached = _media(FROM) / "objects" / COLLECTION
    cached.mkdir(parents=True)
    (cached / f"{FILE_ID}.jpg").write_bytes(FRAME)
    _not_handed_over_yet(FROM, confined)
    _collection(FROM)

    refused = _an_owners_apply([f"{COLLECTION}@1"], COLLECTION, "Survey", format="collection")

    assert refused == ("FilesNotCopied", 409, f"The files of Survey{NOT_HANDED_OVER}"), refused
    assert not dataset_dir(TO, f"{COLLECTION}@1").exists(), "a refused Apply left the collection in her store"
    assert not (_media(TO) / "objects" / COLLECTION).exists(), "a refused Apply left cached files in her store"


def test_an_owners_apply_of_a_collection_into_her_account_not_handed_over_yet_says_so_and_keeps_nothing(
    confined, monkeypatch,
):
    """An owner's Apply of a collection of an invited editor, into her
    account whose folder the server's start has not handed to her system
    account yet, refuses with 409, in words that say so: what her cache
    holds of it is never read as none, so no other check answers first, the
    room of her cache, which holds no more, among them, and she holds
    neither the collection's folder nor a cached file of it."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir

    cached = _media(FROM) / "objects" / COLLECTION
    cached.mkdir(parents=True)
    (cached / f"{FILE_ID}.jpg").write_bytes(FRAME)
    _collection(FROM)
    _not_handed_over_yet(TO, confined)
    monkeypatch.setenv("CURIO_MEDIA_CACHE_MAX_GB", "0")

    refused = _an_owners_apply([f"{COLLECTION}@1"], COLLECTION, "Survey", format="collection")

    assert refused == ("FilesNotCopied", 409, f"The files of Survey{NOT_HANDED_OVER}"), refused
    assert not dataset_dir(TO, f"{COLLECTION}@1").exists(), "a refused Apply left the collection in her store"
    assert not (_media(TO) / "objects" / COLLECTION).exists(), "a refused Apply left cached files in her store"


def test_an_add_into_an_account_not_handed_over_yet_says_so_and_puts_nothing(confined, tmp_path):
    """An add of a published dataset into an account whose folder the
    server's start has not handed to its system account yet refuses with
    409, in words that say an account's files are not ready yet, and puts no
    run's folder in it."""
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    entry = _rows(tmp_path / "datasets" / "catalog")
    carry.publish(FROM, entry)
    _not_handed_over_yet(TO, confined)

    refused = _refusal(lambda: _from_catalog(entry.name, TO, _rows(tmp_path / "datasets" / TO)))

    assert refused == ("FilesNotCopied", 409, f"The files of Rows{NOT_HANDED_OVER}"), refused
    assert _runs_held(TO) == [], f"a refused add left runs' folders: {_runs_held(TO)}"


def test_an_add_whose_open_on_the_way_cannot_be_made_now_answers_500_then_409_in_a_folder_not_handed_over(
    confined, tmp_path, monkeypatch,
):
    """An add of a published dataset into an account whose folder the
    server's start has not handed to its system account yet, whose open on
    the way to that folder cannot be made now, out of open files, answers
    500 in words that name that reason and puts no run's folder in it; the
    next add, whose opens are made, refuses with 409 in words that say an
    account's files are not ready yet."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.sandbox.isolation import exec_folders

    _run(FROM, confined)
    entry = _rows(tmp_path / "datasets" / "catalog")
    carry.publish(FROM, entry)
    _not_handed_over_yet(TO, confined)
    scratch = os.path.realpath(exec_folders.scratch_base(os.environ["CURIO_SHARED_DATA"]))
    failing, real_open_base = [errno.EMFILE], exec_folders.open_base

    def open_base(path, *args, **kwargs):
        # The folder a read of the rows makes for itself in exec-scratch is
        # the sandbox's, not one on the way to the account's folder.
        if failing and not sandbox_reads.answering_a_read() and os.path.realpath(path) == scratch:
            number = failing.pop()
            raise OSError(number, os.strerror(number), os.fspath(path))
        return real_open_base(path, *args, **kwargs)

    monkeypatch.setattr(exec_folders, "open_base", open_base)

    refused = _refusal(lambda: _from_catalog(entry.name, TO, _rows(tmp_path / "datasets" / TO)))

    assert failing == [], "no open on the way to the account's folder met an open that cannot be made now"
    assert refused == (
        "FilesNotCopied", 500, f"The files of Rows could not be copied: {os.strerror(errno.EMFILE)}.",
    ), refused
    assert _runs_held(TO) == [], f"a refused add left runs' folders: {_runs_held(TO)}"

    again = _refusal(lambda: _from_catalog(entry.name, TO, _rows(tmp_path / "datasets" / f"{TO}-again")))

    assert again == ("FilesNotCopied", 409, f"The files of Rows{NOT_HANDED_OVER}"), again


def test_a_publish_from_an_account_not_handed_over_yet_says_so_and_keeps_nothing(confined, tmp_path):
    """A publish of a dataset whose rows name a run's folder of an account
    whose folder the server's start has not handed to its system account yet
    refuses with 409, in words that say an account's files are not ready
    yet: the run's folder is never read as nothing to bring, and nothing is
    kept for the dataset."""
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    _not_handed_over_yet(FROM, confined)
    entry = _rows(tmp_path / "datasets" / "catalog")

    refused = _refusal(lambda: carry.publish(FROM, entry))

    assert refused == ("FilesNotCopied", 409, f"The files of Rows{NOT_HANDED_OVER}"), refused
    assert _held_whole(carry.companion(entry.name)) is None, "a refused publish kept files for the dataset"


def test_a_derived_file_of_an_account_not_handed_over_yet_answers_503_in_words_that_say_so(confined, tmp_path):
    """A file a run derived, looked for in the media folder of an account
    whose folder the server's start has not handed to its system account
    yet, answers 503 in words that say an account's files are not ready yet,
    never that the file has not been made; looked
    for in an account whose folder is its own, a file that is not there has
    not been made."""
    from types import SimpleNamespace

    from utk_curio.backend.app.discovery.application import media
    from utk_curio.sandbox.util.collections import derived_id, derived_type

    _run(FROM, confined)
    _not_handed_over_yet(FROM, confined)
    *_, suffix = derived_type("video")
    file_id = derived_id(FILE_ID, "1000", None, suffix)
    rows = {FILE_ID: media.IndexRow(file_id=FILE_ID, relpath="walk.mp4", ext="mp4", kind="video", bytes=4,
                                    mtime="0")}

    def looked_up(key):
        service = SimpleNamespace(user_key=key, dataflow_id=None, user=None)
        return _refusal(lambda: media._locate_derived(
            service, COLLECTION, rows, file_id, FILE_ID, "1000", None, None, kept=RUN,
        ))

    assert looked_up(FROM) == (
        "FolderBeingHandedOver", 503, f"This file cannot be read now: {HANDED_OVER_AS_IT_STARTS}.",
    ), looked_up(FROM)
    assert looked_up(TO) == (
        "ResourceNotFound", 404, "this file has not been made; run the node that makes it again",
    ), looked_up(TO)


def test_a_copy_another_backend_process_refused_for_an_account_not_handed_over_yet_keeps_its_words():
    """A copy another backend process of the start refused with 409, for an
    account whose folder the server's start has not handed to its system
    account yet, comes back as that process answered it, its words and its
    status alone (``owner_calls``): those words are said as the copy's, as
    an open's answer says them, never dropped."""
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.backend.app.datasets.install import carry

    words = f"The files of Rows{NOT_HANDED_OVER}"

    assert carry.not_copied_words(DatasetCatalogError(words, 409)) == words


def test_a_copy_another_backend_process_refused_as_its_read_could_not_be_made_now_keeps_its_words():
    """A copy another backend process of the start refused with 503, its read
    of the rows refused as one that cannot be made now, comes back as that
    process answered it, its words and its status alone (``owner_calls``):
    those words are said as the copy's, as an open's answer says them, never
    dropped."""
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.backend.app.datasets.install import carry

    words = "The files of Rows could not be copied: No read slot is free now."

    assert carry.not_copied_words(DatasetCatalogError(words, 503)) == words


def test_an_unpublish_that_copies_into_a_publisher_not_handed_over_yet_says_so_with_409(
    confined, db, tmp_path, monkeypatch,
):
    """An unpublish that copies the entry into the store of its publisher,
    whose folder the server's start has not handed to her system account
    yet, refuses with 409, as an add does, in words that say an account's
    files are not ready yet, and leaves the entry in the Data Catalog."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.projects.services import _user_dir_key

    publisher = _account(db, "publisher")
    key = _user_dir_key(publisher)
    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    _run(key, confined)
    entry = _rows(catalog, publisher=str(publisher))
    carry.publish(key, entry)
    _not_handed_over_yet(key, confined)

    refused = _refusal(lambda: DatasetCatalogService(publisher).unpublish_dataset(ENTRY.split("@", 1)[0]))

    assert refused == ("DatasetCatalogError", 409, f"The files of Rows{NOT_HANDED_OVER}"), refused
    assert (entry / "manifest.json").is_file(), "a refused unpublish took the entry out of the Data Catalog"


def test_an_unpublish_whose_read_of_the_rows_cannot_be_made_now_says_so_with_503(
    confined, db, tmp_path, monkeypatch,
):
    """An unpublish that copies the entry into the store of its publisher,
    whose read of the media URLs the rows hold (``media.refs``) is refused
    as a read that cannot be made now, 503, refuses with 503, as an add
    does, in words that give the read's reason, and leaves the entry in the
    Data Catalog."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.sandbox.reads import ReadRefused

    publisher = _account(db, "publisher")
    key = _user_dir_key(publisher)
    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    _run(key, confined)
    entry = _rows(catalog, publisher=str(publisher))
    carry.publish(key, entry)
    read = reads.read

    def not_now(kind, *args, **kwargs):
        if kind == "media.refs":
            raise ReadRefused(503, "runner-unavailable", "No read slot is free now.")
        return read(kind, *args, **kwargs)

    monkeypatch.setattr(reads, "read", not_now)

    refused = _refusal(lambda: DatasetCatalogService(publisher).unpublish_dataset(ENTRY.split("@", 1)[0]))

    assert refused == (
        "DatasetCatalogError", 503, "The files of Rows could not be copied: No read slot is free now.",
    ), refused
    assert (entry / "manifest.json").is_file(), "a refused unpublish took the entry out of the Data Catalog"


def test_an_unpublish_whose_copy_meets_a_manifest_past_its_cap_says_so_with_400(
    confined, db, tmp_path, monkeypatch,
):
    """An unpublish that copies the entry into the store of its publisher,
    bringing a collection its rows name from what publishing kept, whose
    manifest.json is a byte past ``manifest.MAX_DATASET_MANIFEST_BYTES``,
    refuses with 400 in the cap's words, as the copy refused it, not 500,
    leaves the entry in the Data Catalog and keeps no copy of it in her
    store."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.datasets.domain.manifest import MAX_DATASET_MANIFEST_BYTES
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.projects.services import _user_dir_key

    publisher = _account(db, "publisher")
    key = _user_dir_key(publisher)
    catalog = tmp_path / "catalog"
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(catalog))
    _run(key, confined)
    _collection(key)
    entry = _rows(catalog, publisher=str(publisher))
    carry.publish(key, entry)
    kept = carry.companion(ENTRY) / carry.COLLECTIONS / f"{COLLECTION}@1" / "manifest.json"
    held = json.loads(kept.read_text(encoding="utf-8"))
    bare = len(json.dumps({**held, "description": ""}).encode("utf-8"))
    kept.write_text(json.dumps({**held, "description": "x" * (MAX_DATASET_MANIFEST_BYTES + 1 - bare)}),
                    encoding="utf-8")
    assert kept.stat().st_size == MAX_DATASET_MANIFEST_BYTES + 1

    refused = _refusal(lambda: DatasetCatalogService(publisher).unpublish_dataset(ENTRY.split("@", 1)[0]))

    assert refused == (
        "DatasetCatalogError", 400,
        "The files of Rows could not be copied: manifest.json takes more than 32 MiB, more than Curio reads.",
    ), refused
    assert (entry / "manifest.json").is_file(), "a refused unpublish took the entry out of the Data Catalog"
    assert not dataset_dir(key, ENTRY).exists(), "a refused unpublish kept a copy of the entry in her store"


def test_a_delete_in_an_account_not_handed_over_yet_says_so_and_removes_nothing(
    confined, db, tmp_path, monkeypatch,
):
    """A delete of a collection of an account whose folder the server's
    start has not handed to its system account yet refuses with 409, in
    words that say so, before it removes anything: the collection stays in
    its store, and its cached file in its media folder, which no sweep
    would remove once the collection is gone."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.projects.services import _user_dir_key

    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(tmp_path / "catalog"))
    owner = _account(db, "owner")
    key = _user_dir_key(owner)
    cached = _media(key) / "objects" / COLLECTION / f"{FILE_ID}.jpg"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(FRAME)
    _not_handed_over_yet(key, confined)
    folder = _collection(key)

    refused = _refusal(lambda: DatasetCatalogService(owner).delete_dataset(COLLECTION))

    assert refused == (
        "DatasetCatalogError", 409, f"This dataset cannot be deleted now: {HANDED_OVER_AS_IT_STARTS}.",
    ), refused
    assert (folder / "manifest.json").is_file(), "a refused delete removed the collection"
    assert cached.read_bytes() == FRAME, "a refused delete removed its cached file"


def test_a_delete_whose_look_cannot_be_made_now_answers_409_for_a_folder_not_handed_over(
    confined, db, tmp_path, monkeypatch,
):
    """A delete of a collection of an account whose folder the server's
    start has not handed to its system account yet, whose look at whether
    the folder was handed over meets an open that cannot be made now, out of
    open files, refuses with 409 once its removal of what Curio made from
    the collection's files opens the media folder, in words that say an
    account's files are not ready yet: the collection stays in its store,
    its thumbnail in its media cache, and its cached file in its media
    folder."""
    from utk_curio.backend.app.datasets.application.catalog_service import DatasetCatalogService
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.projects.services import _user_dir_key
    from utk_curio.sandbox.isolation import exec_folders

    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(tmp_path / "catalog"))
    owner = _account(db, "owner")
    key = _user_dir_key(owner)
    cached = _media(key) / "objects" / COLLECTION / f"{FILE_ID}.jpg"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(FRAME)
    thumbnail = media_dirs.media_cache_dir(key, COLLECTION) / f"{FILE_ID}-thumb.jpg"
    thumbnail.write_bytes(FRAME)
    _not_handed_over_yet(key, confined)
    folder = _collection(key)
    scratch = os.path.realpath(exec_folders.scratch_base(os.environ["CURIO_SHARED_DATA"]))
    failing, real_open_base = [errno.EMFILE], exec_folders.open_base

    def open_base(path, *args, **kwargs):
        if failing and os.path.realpath(path) == scratch:
            number = failing.pop()
            raise OSError(number, os.strerror(number), os.fspath(path))
        return real_open_base(path, *args, **kwargs)

    monkeypatch.setattr(exec_folders, "open_base", open_base)

    refused = _refusal(lambda: DatasetCatalogService(owner).delete_dataset(COLLECTION))

    assert failing == [], "the look at whether the folder was handed over met no open that cannot be made now"
    assert refused == (
        "DatasetCatalogError", 409, f"This dataset cannot be deleted now: {HANDED_OVER_AS_IT_STARTS}.",
    ), refused
    assert (folder / "manifest.json").is_file(), "a refused delete removed the collection"
    assert cached.read_bytes() == FRAME, "a refused delete removed its cached file"
    assert thumbnail.read_bytes() == FRAME, "a refused delete removed its thumbnail"


def test_boot_makes_each_published_file_a_fixed_copy(as_deployed, db, tmp_path, monkeypatch):
    """A dataset published and added before publishing kept fixed copies: at
    a start its published file is made a fixed copy and the adder's name is
    pointed at it, while the publisher keeps its own file. The next start
    changes none of them."""
    from utk_curio.backend.app.datasets.install import carry

    start = getattr(carry, "fixed_copies_at_start", None)
    frame, adder = _published_before(db, tmp_path, monkeypatch, as_deployed)
    own = _inode(frame)

    assert start is not None, "no start makes the published files fixed copies"
    line = start()

    published = _published()
    assert _inode(published) != own, "the published file is still the publisher's own file"
    assert _inode(_frame(adder)) == _inode(published), "the adder's file is not the published copy"
    assert _inode(frame) == own, "the publisher's own file was replaced"
    assert published.read_bytes() == FRAME
    assert stat.S_IMODE(os.lstat(published).st_mode) == 0o644, oct(os.lstat(published).st_mode)
    if HANDS_OVER:
        assert os.lstat(published).st_uid == os.geteuid(), os.lstat(published).st_uid
    assert line, "the start said nothing of what it did"
    held = (_inode(published), _inode(_frame(adder)), _inode(frame))
    again = start()
    assert again is None, again
    assert (_inode(published), _inode(_frame(adder)), _inode(frame)) == held


def test_a_second_start_changes_nothing_and_writes_no_file(as_deployed, db, tmp_path, monkeypatch):
    """A start with nothing published writes nothing. Once a start made the
    published files fixed copies, the next start reads that it did, and
    changes and writes nothing in the published datasets' folders or the
    accounts' media folders."""
    from utk_curio.backend.app.datasets.install import carry

    start = getattr(carry, "fixed_copies_at_start", None)
    published = carry.companion(ENTRY).parent
    assert start is not None, "no start makes the published files fixed copies"

    nothing = start()
    assert nothing is None, nothing
    assert not os.path.lexists(published), "a start with nothing published wrote a file"

    frame = _published_before(db, tmp_path, monkeypatch, as_deployed)[0]
    media = _media("0").parent.parent
    start()
    before = (folder_links.snapshot(published), folder_links.snapshot(media))

    again = start()
    assert again is None, again
    assert (folder_links.snapshot(published), folder_links.snapshot(media)) == before
    assert frame.read_bytes() == FRAME


def _mark():
    """Where a start writes that the published files are fixed copies."""
    from utk_curio.backend.app.datasets.install import carry

    return carry.companion(ENTRY).parent / ".fixed-copies"


def test_one_start_makes_every_file_of_a_large_run_folder_a_fixed_copy(as_deployed, db, tmp_path, monkeypatch):
    """A published run's folder that holds more files than a listing of a
    run's folder reads: one start makes each of them a fixed copy and points
    the adder's names at them, the publisher keeps its own files, and the
    start writes that it is done."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    frame, adder = _published_before(db, tmp_path, monkeypatch, as_deployed)
    frames = [frame]
    for number in range(1, 6):
        more = frame.with_name(f"{number}.jpg")
        more.write_bytes(FRAME)
        if HANDS_OVER and as_deployed is not None:
            os.chown(more, as_deployed, -1)
        for name in (_published().with_name(more.name), _frame(adder).with_name(more.name)):
            os.link(more, name)
        frames.append(more)
    own = {path.name: _inode(path) for path in frames}
    monkeypatch.setattr(media_dirs, "RUN_FOLDER_ENTRIES", 3)

    carry.fixed_copies_at_start()

    for path in frames:
        published = _published().with_name(path.name)
        assert _inode(published) != own[path.name], f"the published {path.name} is still the publisher's own file"
        assert stat.S_IMODE(os.lstat(published).st_mode) == 0o644, (path.name, oct(os.lstat(published).st_mode))
        assert _inode(_frame(adder).with_name(path.name)) == _inode(published), (
            f"the adder's {path.name} is not the published copy"
        )
        assert _inode(path) == own[path.name], f"the publisher's own {path.name} was replaced"
    assert _mark().is_file(), "the start did not write that it is done"


def test_an_add_copies_a_published_file_that_is_no_fixed_copy(as_deployed, db, tmp_path, monkeypatch):
    """Before a start makes them fixed copies, a published dataset's file
    may be a second name of its publisher's: an add gives the adder a copy of
    its own of such a file, neither the publisher's file nor the published
    one, and a second name of a fixed copy beside it."""
    frame = _published_before(db, tmp_path, monkeypatch, as_deployed)[0]
    if not HANDS_OVER:
        os.chmod(frame, 0o666)  # no other account here: node code's file is told apart by its mode
    fixed = _published().with_name("1.jpg")
    fixed.write_bytes(FRAME)
    os.chmod(fixed, 0o644)

    _from_catalog(ENTRY, TO, _rows(tmp_path / "datasets" / TO))

    theirs = _frame(TO)
    assert theirs.read_bytes() == FRAME
    assert _inode(theirs) not in (_inode(frame), _inode(_published())), "the add linked a file that is no fixed copy"
    assert _inode(theirs.with_name("1.jpg")) == _inode(fixed), "the add did not link the fixed copy"


def test_a_start_that_cannot_read_a_published_manifest_tries_again_at_the_next(
    as_deployed, db, tmp_path, monkeypatch,
):
    """A start that cannot read a published dataset's manifest leaves its
    files for the next start and writes no mark that it is done; the next
    start makes them fixed copies and points the adder's names at them."""
    from utk_curio.backend.app.datasets.domain import manifest
    from utk_curio.backend.app.datasets.install import carry

    frame, adder = _published_before(db, tmp_path, monkeypatch, as_deployed)
    own = _inode(frame)
    read = manifest.load_dataset_manifest_from_dir

    def unreadable(_folder):
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(manifest, "load_dataset_manifest_from_dir", unreadable)
    carry.fixed_copies_at_start()
    written = _mark().exists()
    monkeypatch.setattr(manifest, "load_dataset_manifest_from_dir", read)
    carry.fixed_copies_at_start()

    assert not written, "a start that could not read a manifest wrote that it is done"
    published = _published()
    assert _inode(published) != own, "the published file is still the publisher's own file"
    assert _inode(_frame(adder)) == _inode(published), "the adder's file is not the published copy"
    assert _mark().is_file(), "the next start did not write that it is done"


def test_a_start_removes_what_a_stopped_start_left_in_an_adders_folder(as_deployed, db, tmp_path, monkeypatch):
    """A start stopped between naming the copy in an adder's run's folder
    and renaming that name over the file leaves a temporary name there: the
    next start removes it."""
    from utk_curio.backend.app.datasets.install import carry

    adder = _published_before(db, tmp_path, monkeypatch, as_deployed)[1]
    left = _frame(adder).with_name(".fixed." + "0" * 32)
    left.write_bytes(FRAME)

    carry.fixed_copies_at_start()

    assert not os.path.lexists(left), "a stopped start's temporary name stays in an adder's folder"
    assert _inode(_frame(adder)) == _inode(_published()), "the adder's file is not the published copy"


def test_a_start_as_another_account_than_the_marks_makes_the_fixed_copies_again(
    as_deployed, db, tmp_path, monkeypatch,
):
    """The mark that the published files are fixed copies says whose they
    are: a start as another account makes them fixed copies of its own,
    points the adder's names at them, and writes its own mark."""
    from utk_curio.backend.app.datasets.install import carry

    frame, adder = _published_before(db, tmp_path, monkeypatch, as_deployed)
    own = _inode(frame)
    _mark().write_text(f"{os.geteuid() + 1}\n", encoding="utf-8")

    line = carry.fixed_copies_at_start()

    assert line is not None, "a start as another account than the mark's did nothing"
    published = _published()
    assert _inode(published) != own, "the published file is still the publisher's own file"
    assert _inode(_frame(adder)) == _inode(published), "the adder's file is not the published copy"
    assert _mark().read_text(encoding="utf-8").strip() == str(os.geteuid())


def test_publishing_makes_its_folders_0755_whatever_the_creation_mask(confined, tmp_path):
    """Publishing makes the folder of the published datasets, the dataset's
    own, its folder of runs' folders and the collection its rows name, with
    the folders in it, readable by every account and written by the
    server's alone, and the collection's files 0644, under the creation mask
    000 too."""
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    _collection(FROM)
    entry = _rows(tmp_path / "datasets" / "catalog")
    previous = os.umask(0)
    try:
        carry.publish(FROM, entry)
    finally:
        os.umask(previous)

    kept = carry.companion(entry.name)
    collection = kept / "collections" / f"{COLLECTION}@1"
    folders = (kept.parent, kept, kept / "kept", kept / "collections", collection, collection / "data")
    modes = [oct(stat.S_IMODE(os.lstat(folder).st_mode)) for folder in folders]
    assert modes == [oct(0o755)] * 6, modes
    files = (collection / "manifest.json", collection / "data" / "index.parquet")
    modes = [oct(stat.S_IMODE(os.lstat(file).st_mode)) for file in files]
    assert modes == [oct(0o644)] * 2, modes


def test_a_copy_stopped_partway_takes_back_the_runs_folders_it_put(confined, tmp_path, monkeypatch):
    """A copy into another account whose second run's folder finds no room
    says so, naming the dataset, and takes back the first, so the account
    holds neither."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.sandbox.isolation import exec_folders

    _run(FROM, confined)
    second = _media(FROM) / "kept" / RUN2 / "frames" / COLLECTION / "0.jpg"
    second.parent.mkdir(parents=True)
    second.write_bytes(FRAME)
    if HANDS_OVER:
        os.chown(second, confined, -1)
    rows = _rows(tmp_path / "datasets" / "copy", runs=(RUN, RUN2))
    copy_in = exec_folders.Folder.copy_in
    copied = []

    def room_for_one(self, handle, new_name, *, mode=None):
        if copied:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        copied.append(new_name)
        return copy_in(self, handle, new_name, mode=mode)

    monkeypatch.setattr(exec_folders.Folder, "copy_in", room_for_one)

    refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))

    assert copied, "nothing was copied before the disk was full"
    held = _runs_held(TO)
    assert held == [], f"a copy that failed left runs' folders: {held}"
    assert refused == ("FilesNotCopied", 503, f"The files of Rows{NO_ROOM}"), refused


def test_a_copy_stopped_partway_takes_back_the_collections_it_made(confined, tmp_path, monkeypatch):
    """A copy into another account whose second collection finds no room
    says so, and takes back the first collection it made, with its row in
    the account's index, and the runs' folders it put. A copy into an
    account with room makes and indexes both."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    _run(FROM, confined)
    for name in (COLLECTION, COLLECTION2):
        _collection(FROM, name)
    rows = _rows(tmp_path / "datasets" / "copy", collections=(COLLECTION, COLLECTION2))
    _into(carry.Account(FROM), ALSO, [rows])
    indexed = [name for name in (COLLECTION, COLLECTION2) if index_repo.get_by_dir(ALSO, f"{name}@1") is not None]
    assert indexed == [COLLECTION, COLLECTION2], f"a copy with room indexed {indexed}"
    written = _no_room_on_the_second(monkeypatch, carry, "_write_over")

    refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))

    assert written, "nothing was written before the disk was full"
    left = [name for name in (COLLECTION, COLLECTION2) if dataset_dir(TO, f"{name}@1").exists()]
    assert left == [], f"a copy that failed left the collections it made: {left}"
    assert index_repo.get_by_dir(TO, f"{COLLECTION}@1") is None, "a copy that failed left its collection indexed"
    assert _runs_held(TO) == [], f"a copy that failed left runs' folders: {_runs_held(TO)}"
    assert refused == ("FilesNotCopied", 503, f"The files of Rows{NO_ROOM}"), refused


def test_a_copy_stopped_partway_puts_back_the_index_it_added_rows_to(confined, tmp_path, monkeypatch):
    """A collection the account held already, whose index a copy added rows
    to before the next collection found no room, keeps its folder and its
    row in the account's index, and its index is put back as it was."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    _run(FROM, confined)
    for name in (COLLECTION, COLLECTION2):
        _collection(FROM, name)
    theirs = _collection(TO, COLLECTION, files=(OTHER_FILE,))
    index_repo.safe_upsert_from_dir(TO, theirs)
    index = theirs / "data" / "index.parquet"
    before = index.read_bytes()
    rows = _rows(tmp_path / "datasets" / "copy", collections=(COLLECTION, COLLECTION2))
    written = _no_room_on_the_second(monkeypatch, carry, "_write_over")

    refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))

    assert written == [index], f"the copy wrote {written} before the disk was full"
    assert index.read_bytes() == before, "the index a copy that failed added rows to was not put back"
    assert (theirs / "manifest.json").is_file(), "a copy that failed removed a collection the account held"
    assert index_repo.get_by_dir(TO, f"{COLLECTION}@1") is not None, "a copy that failed forgot the account's own"
    assert refused == ("FilesNotCopied", 503, f"The files of Rows{NO_ROOM}"), refused


def test_a_copy_stopped_by_an_index_it_cannot_read_takes_back_what_it_put(confined, tmp_path):
    """A copy whose second collection's index cannot be read, which pyarrow
    raises as no OSError, takes back the first collection it made and the
    runs' folders it put, as a copy that finds no room does, and says that
    the files could not be copied, giving no reason."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.datasets.repositories import index as index_repo

    _run(FROM, confined)
    _collection(FROM, COLLECTION)
    _collection(FROM, COLLECTION2, index=b"not a parquet file")
    rows = _rows(tmp_path / "datasets" / "copy", collections=(COLLECTION, COLLECTION2))

    refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))

    assert not dataset_dir(TO, f"{COLLECTION}@1").exists(), "a copy that failed left the collection it made"
    assert index_repo.get_by_dir(TO, f"{COLLECTION}@1") is None, "a copy that failed left its collection indexed"
    assert _runs_held(TO) == [], f"a copy that failed left runs' folders: {_runs_held(TO)}"
    assert refused == ("FilesNotCopied", 500, "The files of Rows could not be copied."), refused


@pytest.mark.parametrize("block, words", [
    pytest.param("schema", "manifest.json would be nested too deep to write", id="kept-whole-then-written"),
    pytest.param("collection", "manifest.json is nested too deep to read", id="walked-as-it-is-read"),
])
def test_a_copy_of_a_collection_whose_manifest_nests_too_deep_is_refused_400_in_words_and_puts_nothing(
    confined, tmp_path, block, words,
):
    """Save a copy into another account whose rows name a collection whose
    manifest.json holds a list nested 5,000 levels deep, which Python's
    parser reads but Curio neither walks nor writes that deep, in the block
    its read keeps whole (written again in the copy) or in the one its read
    walks, is refused as a manifest past its cap is: 400, in words that say
    so, taking back the runs' folders it put and making no collection."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    folder = _collection(FROM)
    deep: list = []
    for _ in range(5_000 - 1):
        deep = [deep]
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    manifest[block] = {**manifest.get(block, {}), "deep": deep}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    rows = _rows(tmp_path / "datasets" / "copy")

    refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))

    assert not dataset_dir(TO, f"{COLLECTION}@1").exists(), "a copy that was refused made the collection"
    assert _runs_held(TO) == [], f"a copy that was refused left runs' folders: {_runs_held(TO)}"
    assert refused == ("FilesNotCopied", 400, f"The files of Rows could not be copied: {words}."), refused


def test_a_copy_whose_store_cannot_be_locked_says_why(confined, tmp_path, monkeypatch):
    """A copy into another account that finds no room for its store's lock,
    before it puts anything, says so, naming the dataset."""
    from utk_curio.backend.app.common import file_locks
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    rows = _rows(tmp_path / "datasets" / "copy")

    def no_room(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(tmp_path))

    monkeypatch.setattr(file_locks, "exclusive_lock", no_room)

    refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))

    assert refused == ("FilesNotCopied", 503, f"The files of Rows{NO_ROOM}"), refused
    assert _runs_held(TO) == [], f"a copy that could not lock its store put runs' folders: {_runs_held(TO)}"


def test_a_publish_stopped_by_an_index_it_cannot_read_says_so_and_keeps_nothing(confined, tmp_path):
    """A publish whose collection's index cannot be read, which pyarrow
    raises as no OSError, keeps nothing for the dataset and says that its
    files could not be copied, giving no reason."""
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    _collection(FROM, COLLECTION, index=b"not a parquet file")
    entry = _rows(tmp_path / "datasets" / "catalog")

    refused = _refusal(lambda: carry.publish(FROM, entry))

    assert refused == ("FilesNotCopied", 500, "The files of Rows could not be copied."), refused
    assert _held_whole(carry.companion(entry.name)) is None, "a publish that failed kept files for the dataset"


@pytest.mark.parametrize(
    "failure", ["refused-as-not-made-now", "ended-without-a-result", "the-sandbox-could-not-be-asked"],
)
@pytest.mark.parametrize("copy", ["into-another-account", "a-publish"])
def test_a_copy_whose_read_of_the_rows_fails_says_why_in_the_reads_words_and_keeps_nothing(
    confined, tmp_path, monkeypatch, copy, failure,
):
    """A copy into another account, or a publish, whose read of the media
    URLs its rows hold (``media.refs``) is refused as a read that cannot be
    made now, 503, ends without a result, or cannot be asked of the sandbox,
    says that the files could not be copied, with the words of the read, or
    of the error that says the sandbox could not be asked, as the reason,
    with status 503 where the read could not be made now or the sandbox
    could not be asked, as a count takes both (``file_meta.counted``), and
    500 where it ended without a result, and keeps nothing of the copy."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    unreachable = "Could not reach the sandbox on /read. Check that the sandbox process is running"
    raised, words, status = {
        "refused-as-not-made-now": (
            ReadRefused(503, "runner-unavailable", "No read slot is free now."), "No read slot is free now", 503,
        ),
        "ended-without-a-result": (
            ReadFailed("This read ended without a result."), "This read ended without a result", 500,
        ),
        "the-sandbox-could-not-be-asked": (
            SandboxTransportError(
                {"error": "sandbox_unreachable", "message": f"{unreachable}.", "path": "/read"}, 502,
            ),
            unreachable,
            503,
        ),
    }[failure]
    read = reads.read

    def failing(kind, *args, **kwargs):
        if kind == "media.refs":
            raise raised
        return read(kind, *args, **kwargs)

    _run(FROM, confined)
    monkeypatch.setattr(reads, "read", failing)
    if copy == "into-another-account":
        rows = _rows(tmp_path / "datasets" / "copy")
        refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))
        assert _runs_held(TO) == [], f"a copy that failed put runs' folders: {_runs_held(TO)}"
    else:
        entry = _rows(tmp_path / "datasets" / "catalog")
        refused = _refusal(lambda: carry.publish(FROM, entry))
        assert _held_whole(carry.companion(entry.name)) is None, "a publish that failed kept files for the dataset"
    assert refused == ("FilesNotCopied", status, f"The files of Rows could not be copied: {words}."), refused


@pytest.mark.parametrize("copy", ["into-another-account", "a-publish"])
def test_a_copy_whose_read_of_the_rows_times_out_says_so_in_the_reads_words_with_503(
    app, tmp_path, monkeypatch, copy,
):
    """A copy into another account, or a publish, whose read of the media
    URLs its rows hold gets nothing back from the sandbox in the read's time
    (``reads.TIMEOUT_SECONDS``) says that the files could not be copied,
    with the words of a read's timeout as the reason (``reads._timed_out``),
    which say nothing of a node, as a node's run says
    (``sandbox_client.timeout_words``), with status 503, as for a read whose
    sandbox could not be asked, and keeps nothing of the copy. Each read is
    asked of the sandbox's ``/read`` with isolation on, through the
    backend's own client, which times out."""
    import requests

    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.execution import sandbox_client

    asked = []

    def post(url, **kwargs):
        asked.append((url.rsplit("/", 1)[-1], kwargs.get("timeout")))
        raise requests.exceptions.ReadTimeout("Read timed out.")

    with folder_links.confined(monkeypatch) as uid:
        _run(FROM, uid)
        monkeypatch.setattr(sandbox_client._sandbox_session, "post", post)
        if copy == "into-another-account":
            rows = _rows(tmp_path / "datasets" / "copy")
            refused = _refusal(lambda: _into(carry.Account(FROM), TO, [rows]))
            assert _runs_held(TO) == [], f"a copy that failed put runs' folders: {_runs_held(TO)}"
        else:
            entry = _rows(tmp_path / "datasets" / "catalog")
            refused = _refusal(lambda: carry.publish(FROM, entry))
            assert _held_whole(carry.companion(entry.name)) is None, "a publish that failed kept files for the dataset"
    timed_out = f"The sandbox's answer to this read timed out: it sent nothing for {reads.TIMEOUT_SECONDS}s"
    assert refused == ("FilesNotCopied", 503, f"The files of Rows could not be copied: {timed_out}."), refused
    assert asked and set(asked) == {("read", reads.TIMEOUT_SECONDS)}, asked


def test_a_folder_copy_a_full_disk_stops_takes_back_what_it_made_and_says_why(app, tmp_path, monkeypatch):
    """The one copy of a dataset's folder (``carry.copy_folder``), where the
    disk has no room for its files, which ``shutil.copytree`` raises as a
    ``shutil.Error`` with no reason, says why, naming the dataset, and leaves
    no part of the copy. With room, it copies the folder whole."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.tests._support.full_disk import NoRoom

    source = _rows(tmp_path / "source")
    full = NoRoom(monkeypatch).fill(tmp_path / "store")
    target = tmp_path / "store" / ENTRY
    target.parent.mkdir()

    refused = _refusal(lambda: carry.copy_folder(source, target, "Rows"))

    assert refused == ("FilesNotCopied", 503, f"The files of Rows{NO_ROOM}"), refused
    assert full.failed, "the copy wrote nothing where the disk had no room"
    assert not os.path.lexists(target), f"a copy that failed left {sorted(os.listdir(target))}"
    full.empty()
    carry.copy_folder(source, target, "Rows")
    copied = [(target / name).read_bytes() == (source / name).read_bytes() for name in ("manifest.json", "data/rows.json")]
    assert copied == [True, True], copied


def test_a_folder_copy_whose_subfolder_finds_no_room_says_why(tmp_path, monkeypatch):
    """The folder copy, where the disk has no room for a folder in it, which
    ``shutil.copytree`` gathers into its ``shutil.Error`` with no file copy
    failing, says why all the same, naming the dataset, and leaves no part of
    the copy."""
    from utk_curio.backend.app.datasets.install import carry

    source = _rows(tmp_path / "source")
    target = tmp_path / "store" / ENTRY
    target.parent.mkdir()
    real_makedirs = os.makedirs
    refused_folders = []

    def no_room_for_data(name, *args, **kwargs):
        path = os.fspath(name)
        if path.startswith(str(target)) and os.path.basename(path) == "data":
            refused_folders.append(path)
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path)
        return real_makedirs(name, *args, **kwargs)

    monkeypatch.setattr(os, "makedirs", no_room_for_data)

    refused = _refusal(lambda: carry.copy_folder(source, target, "Rows"))

    assert refused_folders, "the copy made no folder where the disk had no room"
    assert refused == ("FilesNotCopied", 503, f"The files of Rows{NO_ROOM}"), refused
    assert not os.path.lexists(target), f"a copy that failed left {sorted(os.listdir(target))}"


def test_a_file_copy_a_full_disk_stops_leaves_the_file_as_it_was_and_says_why(tmp_path, monkeypatch):
    """The one copy of a dataset's file (``carry.copy_file``), where the disk
    has no room, says why, naming the dataset, and leaves the file it would
    replace as it was, with nothing beside it. With room, it replaces it."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.tests._support.full_disk import NoRoom

    source = tmp_path / "source" / "rows.json"
    source.parent.mkdir()
    source.write_bytes(b"[1, 2]")
    target = tmp_path / "store" / "rows.json"
    target.parent.mkdir()
    target.write_bytes(b"[1]")
    full = NoRoom(monkeypatch).fill(target.parent)

    refused = _refusal(lambda: carry.copy_file(source, target, "Rows"))

    assert full.failed, "the copy wrote nothing where the disk had no room"
    assert refused == ("FilesNotCopied", 503, f"The files of Rows{NO_ROOM}"), refused
    assert target.read_bytes() == b"[1]"
    assert sorted(os.listdir(target.parent)) == ["rows.json"]
    full.empty()
    carry.copy_file(source, target, "Rows")
    assert target.read_bytes() == b"[1, 2]"
    assert sorted(os.listdir(target.parent)) == ["rows.json"]


def _held_whole(folder):
    """What *folder* holds (``folder_links.snapshot``); None where it is not
    there."""
    return folder_links.snapshot(folder) if os.path.lexists(folder) else None


def test_a_publish_that_cannot_put_its_companion_in_place_keeps_the_last_one(confined, tmp_path, monkeypatch):
    """A publish again whose new companion cannot be put in place of the last
    publish's says so, naming the dataset, and keeps the last one whole."""
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    entry = _rows(tmp_path / "datasets" / "catalog")
    carry.publish(FROM, entry)
    kept = carry.companion(entry.name)
    before = _held_whole(kept)
    replace = os.replace

    def no_room_in_place(source, target, *args, **kwargs):
        if os.fspath(target) == os.fspath(kept) and os.fspath(source).endswith(".partial"):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), os.fspath(target))
        return replace(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", no_room_in_place)
    refused = _refusal(lambda: carry.publish(FROM, entry))
    monkeypatch.setattr(os, "replace", replace)

    assert before is not None, "the first publish kept no companion"
    assert _held_whole(kept) == before, "a publish that failed changed the last publish's companion"
    assert refused == ("FilesNotCopied", 503, f"The files of Rows{NO_ROOM}"), refused


def test_a_start_that_cannot_list_a_folder_tries_again_at_the_next(as_deployed, db, tmp_path, monkeypatch):
    """A start that cannot list a folder of a published run's folder leaves
    what it holds for the next start and writes no mark that it is done;
    the next start makes its files fixed copies and points the adder's names
    at them."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.sandbox.isolation import exec_folders

    frame, adder = _published_before(db, tmp_path, monkeypatch, as_deployed)
    own = _inode(frame)
    frames = os.path.join(ENTRY, "kept", RUN, "frames")
    scan = exec_folders.Folder.scan

    def unlisted(folder):
        if folder.path.endswith(frames):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        yield from scan(folder)

    monkeypatch.setattr(exec_folders.Folder, "scan", unlisted)
    carry.fixed_copies_at_start()
    written = _mark().exists()
    unfixed = _inode(_published()) == own
    monkeypatch.setattr(exec_folders.Folder, "scan", scan)
    carry.fixed_copies_at_start()

    assert unfixed, "a start made a file of a folder it could not list a fixed copy"
    assert not written, "a start that could not list a folder wrote that it is done"
    published = _published()
    assert _inode(published) != own, "the published file is still the publisher's own file"
    assert _inode(_frame(adder)) == _inode(published), "the adder's file is not the published copy"
    assert _mark().is_file(), "the next start did not write that it is done"
