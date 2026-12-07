"""Publishing a dataset keeps a fixed copy of each file its rows name, which
the publisher's later runs leave as it was, and each copy of the dataset into
another account brings those files: an add links the fixed copy, and copies
a file that is not one yet, while Save a copy and an owner's Apply give the
account a copy of its own, and a copy that fails takes back what it put. At a
start, the files of each dataset published before are made fixed copies, once
for the account the server runs as, every file of a run's folder however many
it holds.

Node code runs confined as the execution account here, as a hosted deployment
runs it (``folder_links.confined``). The unit job runs these as the account
the CI image's server runs as, which hands files to the execution account;
where this process cannot, the checks of who owns a file and of a second add
are left out, and a start's tests run with isolation off. Names main lacks are
looked up inside the tests, so the module imports there and each test fails on
its own.
"""

from __future__ import annotations

import errno
import json
import os
import stat

import pytest

from utk_curio.backend.tests._support import folder_links

#: Whether this process hands files to another account, read before the
#: ``confined`` fixture makes it think it does.
HANDS_OVER = hasattr(os, "geteuid") and os.geteuid() == 0

#: The folder of a run (``media_dirs.kept_media_name``), a collection, and the
#: id of one of its files.
RUN = "k" + "0" * 31 + "1"
RUN2 = "k" + "0" * 31 + "2"
COLLECTION = "imported.x0123456789ab"
FILE_ID = "0123456789abcdef"

#: The dataset, as its folder is named in a store and in the shared catalog.
ENTRY = "computed.x0123456789ab@1"

#: What the run's frame holds.
FRAME = b"frame"

#: The accounts of the tests that make no account of the database.
FROM, TO, ALSO = "8", "9", "10"


@pytest.fixture()
def confined(app, monkeypatch):
    with folder_links.confined(monkeypatch) as uid:
        yield uid


@pytest.fixture()
def as_deployed(app, monkeypatch):
    """Node code confined as the execution account where this process hands
    files over, as a hosted deployment runs it; with isolation off anywhere
    else, where node code writes files of the server's own account. Yields
    the account node code runs as, None for the server's own."""
    if not HANDS_OVER:
        yield None
        return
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


def _rows(parent, name=ENTRY, *, publisher=None, runs=(RUN,)):
    """A dataset folder in *parent* whose rows name the frame of each run's
    folder of *runs*, one row each, recording *publisher* as the published
    ones do."""
    folder = parent / name
    (folder / "data").mkdir(parents=True)
    manifest = {
        "id": name.split("@", 1)[0], "name": "Rows", "version": "1.0.0", "format": "json",
        "dataFile": "data/rows.json", "compatibility": {"major": 1},
    }
    if publisher is not None:
        manifest["publisher"] = publisher
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    rows = [{"image_url": f"/api/datasets/{COLLECTION}/media/{FILE_ID}?variant=original&kept={run}"} for run in runs]
    (folder / "data" / "rows.json").write_text(json.dumps(rows), encoding="utf-8")
    return folder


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
    entry = _rows(tmp_path / "catalog")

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
    entry = _rows(tmp_path / "catalog")
    carry.publish(FROM, entry)

    for adder in (TO, ALSO):
        carry.from_catalog(entry.name, adder, _rows(tmp_path / adder))

    published = _published(entry.name)
    assert _inode(_frame(TO)) != _inode(frame), "the added file is the publisher's own file"
    assert _inode(_frame(TO)) == _inode(published), "the added file is not the published copy"
    assert _frame(TO).read_bytes() == FRAME
    if HANDS_OVER:
        assert _inode(_frame(ALSO)) == _inode(published), "a second add did not get the published copy"


def test_save_a_copy_into_another_account_copies_the_files(confined, tmp_path):
    """Save a copy into another account gives it a copy of its own of each
    file the rows name, with the same bytes, handed to the execution account
    as the other files of its media folder are, so the source's later writes
    leave it as it was."""
    from utk_curio.backend.app.datasets.install import carry

    frame = _run(FROM, confined)
    rows = _rows(tmp_path / "copy")

    carry.into_account(carry.Account(FROM), TO, [rows])

    theirs = _frame(TO)
    assert _inode(theirs) != _inode(frame), "the copy's file is the source's own file"
    assert theirs.read_bytes() == FRAME
    assert stat.S_IMODE(os.lstat(theirs).st_mode) == 0o644, oct(os.lstat(theirs).st_mode)
    if HANDS_OVER:
        assert os.lstat(theirs).st_uid == confined, os.lstat(theirs).st_uid
    with open(frame, "ab") as handle:
        handle.write(b" drawn again")
    assert theirs.read_bytes() == FRAME


def test_an_owners_apply_gives_her_a_copy_of_her_own(confined, tmp_path):
    """An owner's Apply of an invited editor's dataset gives her account a
    copy of its own of each file its rows name."""
    from utk_curio.backend.app.datasets.application import editor_requests
    from utk_curio.backend.app.datasets.infrastructure.storage import user_datasets_dir

    frame = _run(FROM, confined)
    _rows(user_datasets_dir(FROM))

    editor_requests._copy(FROM, TO, ENTRY)

    hers = _frame(TO)
    assert _inode(hers) != _inode(frame), "her file is the editor's own file"
    assert hers.read_bytes() == FRAME
    assert stat.S_IMODE(os.lstat(hers).st_mode) == 0o644, oct(os.lstat(hers).st_mode)
    if HANDS_OVER:
        assert os.lstat(hers).st_uid == confined, os.lstat(hers).st_uid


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
    from utk_curio.backend.app.datasets.install import carry

    frame = _published_before(db, tmp_path, monkeypatch, as_deployed)[0]
    if not HANDS_OVER:
        os.chmod(frame, 0o666)  # no other account here: node code's file is told apart by its mode
    fixed = _published().with_name("1.jpg")
    fixed.write_bytes(FRAME)
    os.chmod(fixed, 0o644)

    carry.from_catalog(ENTRY, TO, _rows(tmp_path / TO))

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
    own and its folder of runs' folders readable by every account and
    written by the server's alone, under the creation mask 000 too."""
    from utk_curio.backend.app.datasets.install import carry

    _run(FROM, confined)
    entry = _rows(tmp_path / "catalog")
    previous = os.umask(0)
    try:
        carry.publish(FROM, entry)
    finally:
        os.umask(previous)

    kept = carry.companion(entry.name)
    modes = [oct(stat.S_IMODE(os.lstat(folder).st_mode)) for folder in (kept.parent, kept, kept / "kept")]
    assert modes == [oct(0o755)] * 3, modes


def test_a_copy_stopped_partway_takes_back_the_runs_folders_it_put(confined, tmp_path, monkeypatch):
    """A copy into another account whose second run's folder finds no room
    raises, and takes back the first, so the account holds neither."""
    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.sandbox.isolation import exec_folders

    _run(FROM, confined)
    second = _media(FROM) / "kept" / RUN2 / "frames" / COLLECTION / "0.jpg"
    second.parent.mkdir(parents=True)
    second.write_bytes(FRAME)
    if HANDS_OVER:
        os.chown(second, confined, -1)
    rows = _rows(tmp_path / "copy", runs=(RUN, RUN2))
    copy_in = exec_folders.Folder.copy_in
    copied = []

    def room_for_one(self, handle, new_name, *, mode=None):
        if copied:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        copied.append(new_name)
        return copy_in(self, handle, new_name, mode=mode)

    monkeypatch.setattr(exec_folders.Folder, "copy_in", room_for_one)

    with pytest.raises(OSError):
        carry.into_account(carry.Account(FROM), TO, [rows])

    assert copied, "nothing was copied before the disk was full"
    runs = _media(TO) / "kept"
    held = sorted(path.name for path in runs.iterdir()) if runs.is_dir() else []
    assert held == [], f"a copy that failed left runs' folders: {held}"
