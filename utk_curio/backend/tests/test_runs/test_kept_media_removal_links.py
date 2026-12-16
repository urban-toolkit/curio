"""Removals in an account's media folder follow no link: a run's folder, a
dataset's media and the hosted guests' folders go from the account's own
media folder only, and a named pipe where a folder belongs holds up none.
Its runs' folders are listed, and a dataset's files removed from them, one
entry at a time; a run's folder is dated within a budget of entries, one
deeper than a walk goes counting as one that holds more, and sized from the
one folder its names lead to, 0 behind a link or on another filesystem,
which its removal leaves; its size is not known when a folder on the way or
in it cannot be opened or listed, or a file in it whose details cannot be
read, nor its last write when it, or a folder or a file in it, cannot be
read so, and the sweep then keeps it; the sweep goes on past the folder of
the accounts' folders, an account's media folder, or a folder in it that
holds runs' folders, a hosted guest's among them, that it cannot open or
list, keeping the runs' folders it did not list, and past a run's folder it
cannot look up to remove, keeping it; each removal goes on past a run's
folder it cannot remove whole, which it counts, and the removal of runs'
folders no output names any more past a hosted guest's it cannot read,
which keeps a folder an output kept on another dataflow names; a link where
a dataset's folder of
an account's store belongs keeps each of the account's runs' folders, and
the log names it once; so does each removal keep a run's folder an install
under way names; a gone run's
thumbnails are found by its name,
those of a run it cannot look up stay while the pass goes on to the next
account, and none goes while the account's folder is not its own yet."""

from __future__ import annotations

import errno
import json
import os
import time

import pytest

from utk_curio.backend.tests._support import folder_links, sandbox_reads
from utk_curio.backend.tests._support.folder_links import ELSEWHERE_BYTES, elsewhere, on_a_thread, snapshot

#: The account whose media folder the tests use.
KEY = "7"

#: The folder of a run of the account's (``media_dirs.kept_media_name``).
RUN = "k" + "0" * 31 + "2"

#: A collection.
COLLECTION = "imported.x0123456789ab"

#: Whether this process hands files to another account, read before the
#: ``confined`` fixture makes it think it does.
HANDS_OVER = hasattr(os, "geteuid") and os.geteuid() == 0


@pytest.fixture()
def confined(app, tmp_path, monkeypatch):
    """Node code confined as a hosted deployment runs it
    (``folder_links.confined``), the shared data folder the test's, and
    each read the backend asks the sandbox for answered by the sandbox's own
    route in this process (``sandbox_reads.answered_here``). Yields the
    execution account's uid."""
    shared = tmp_path / ".curio" / "data"
    shared.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CURIO_SHARED_DATA", str(shared))
    sandbox_reads.answered_here(monkeypatch)
    with folder_links.confined(monkeypatch) as uid:
        yield uid


def _media():
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    return media_dirs.media_work_root(KEY)


def _a_folder_holding(tmp_path, *names):
    """A folder of the test's own holding the folder *names*, one below the
    other, with a file in it."""
    folder = elsewhere(tmp_path)
    inside = folder.joinpath(*names)
    inside.mkdir(parents=True)
    (inside / "0.jpg").write_bytes(ELSEWHERE_BYTES)
    return folder


def _a_link_at(names, to):
    """The folder *names* of the account's work folder made a link to *to*;
    the folders above it made as a run leaves them."""
    place = _media().parent.joinpath(*names)
    place.parent.mkdir(parents=True, exist_ok=True)
    place.symlink_to(to, target_is_directory=True)


def test_removing_a_runs_folder_follows_no_link_on_the_way(confined, tmp_path):
    """A run's folder goes from the account's own folder of runs' folders
    only: where a link stands in place of that folder, the folder it leads
    to keeps the run's folder of the same name."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    folder = _a_folder_holding(tmp_path, RUN)
    _a_link_at(("media", "kept"), folder)
    before = snapshot(folder)

    media_dirs.forget_kept(KEY, [RUN])

    assert snapshot(folder) == before


def test_the_sweep_removes_no_folder_a_link_leads_to(confined, tmp_path):
    """The sweep of runs' folders nothing names removes none from a folder a
    link leads to, however old."""
    from utk_curio.backend.app.runs import kept

    folder = _a_folder_holding(tmp_path, RUN)
    _a_link_at(("media", "kept"), folder)
    before = snapshot(folder)

    kept.sweep_kept_media(now=time.time() + 10 * 365 * 24 * 3600)

    assert snapshot(folder) == before


def test_forgetting_a_datasets_media_follows_no_link(confined, tmp_path):
    """A deleted dataset's cached files go from the account's own media
    folder only: where a link stands in place of the folder of cached files,
    the folder it leads to keeps the dataset's."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    folder = _a_folder_holding(tmp_path, COLLECTION)
    _a_link_at(("media", "objects"), folder)
    before = snapshot(folder)

    media_dirs.forget_media(KEY, COLLECTION)

    assert snapshot(folder) == before


def test_dropping_the_visitors_folders_follows_no_link(confined, tmp_path):
    """The hosted guests' folders go from the account's own media folder
    only: where a link stands in place of the media folder, the folder it
    leads to keeps its guests' folders."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    folder = _a_folder_holding(tmp_path, "visitors", "v0123456789abcdef", "kept", RUN)
    _a_link_at(("media",), folder)
    before = snapshot(folder)

    media_dirs.forget_visitors(KEY)

    assert snapshot(folder) == before


def test_a_fifo_where_a_runs_folder_belongs_holds_up_no_removal(confined, tmp_path):
    """A named pipe where a run's folder belongs goes without being opened:
    the removal ends at once, never waiting on it."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    runs = _media() / "kept"
    runs.mkdir(parents=True)
    os.mkfifo(runs / RUN)

    outcome, opened = on_a_thread(lambda: media_dirs.forget_kept(KEY, [RUN]), str(runs / RUN))

    assert outcome == {"returned": None}
    assert not opened, "the removal waited on the named pipe until it was opened to write"
    assert not os.path.lexists(runs / RUN)


def test_a_runs_last_write_reads_no_time_through_a_link(confined, tmp_path):
    """A run's folder goes once nothing in it has been written for the days a
    kept output lives: the time of a file a link in it leads to is not the
    folder's, and that file stays as it was."""
    from utk_curio.backend.app.runs import kept

    recent = tmp_path / "recent.txt"
    recent.write_bytes(ELSEWHERE_BYTES)
    run = _media() / "kept" / RUN
    run.mkdir(parents=True)
    (run / "frame.png").write_bytes(b"frame")
    (run / "latest").symlink_to(recent)
    old = time.time() - 30 * 24 * 3600
    os.utime(run / "latest", (old, old), follow_symlinks=False)
    os.utime(run / "frame.png", (old, old))
    os.utime(run, (old, old))

    kept.sweep_kept_media()

    assert not os.path.lexists(run), "the sweep kept a run's folder whose only recent time is a file a link leads to"
    assert recent.read_bytes() == ELSEWHERE_BYTES


#: A hosted guest's folder in the account's media folder.
VISITOR = "v0123456789abcdef"

#: A second account, whose media folder holds a run's folder of its own.
OTHER_KEY = "8"


@pytest.mark.parametrize("names", [
    ("media",), ("media", "kept"), ("media", "visitors"), ("media", "visitors", VISITOR),
], ids=["media", "runs", "visitors", "a-visitors"])
def test_the_runs_folders_listed_are_the_accounts_own(confined, tmp_path, names):
    """The sweep lists the runs' folders of each account's own media folder:
    where a link stands in place of the media folder, of its folder of runs'
    folders, or of the hosted guests' folders or one of them, none of the
    folders it leads to is listed, and the run's folder of a second account,
    with no link on its way, still is."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    below = {
        ("media",): ("kept", RUN),
        ("media", "kept"): (RUN,),
        ("media", "visitors"): (VISITOR, "kept", RUN),
        ("media", "visitors", VISITOR): ("kept", RUN),
    }[names]
    _a_link_at(names, _a_folder_holding(tmp_path, *below))
    (media_dirs.media_work_root(OTHER_KEY) / "kept" / RUN).mkdir(parents=True)

    assert [account for account, _folder in media_dirs.run_folders()] == [OTHER_KEY]


#: How many runs' folders, or hosted guests' folders, a folder holds in the
#: tests of how they are read.
MANY = 40

#: The files a run's folder holds in the tests of a read's budget, and the
#: budget those tests give it, in entries.
FILES = [f"{index:04d}.png" for index in range(30)]
BUDGET = 10


def _runs(count):
    """The names of *count* runs' folders (``media_dirs.kept_media_name``)."""
    return [f"k{index:032x}" for index in range(count)]


@pytest.mark.parametrize("home", ["runs", "visitors"])
def test_the_runs_folders_are_listed_one_at_a_time(confined, monkeypatch, home):
    """The sweep's list of runs' folders gives each one as it reads it: when
    it gives the first, it has read at most two entries of the folder of runs'
    folders, or of the hosted guests' folder, of the many it holds. It still
    gives every one."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    if home == "runs":
        names = _runs(MANY)
        for name in names:
            (_media() / "kept" / name).mkdir(parents=True)
    else:
        names = [f"v{index:016x}" for index in range(MANY)]
        for name in names:
            (_media() / "visitors" / name / "kept" / RUN).mkdir(parents=True)
    pulled = folder_links.Pulled(monkeypatch)
    listing = media_dirs.run_folders()

    next(listing)
    read = pulled.of(names)
    listing.close()

    assert read <= 2, f"the first run's folder was given once {read} of the {MANY} entries were read"
    assert len(list(media_dirs.run_folders())) == MANY


def test_a_datasets_files_go_from_each_run_as_its_folder_is_read(confined, monkeypatch):
    """A deleted dataset's files go from every run's folder, each as the
    folder of runs' folders is read: the first run's go once at most two of
    its many entries were read, and every run's go."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.collections import DERIVED_FOLDERS

    derived = sorted(set(DERIVED_FOLDERS.values()))[0]
    names = _runs(MANY)
    for name in names:
        folder = _media() / "kept" / name / derived / COLLECTION
        folder.mkdir(parents=True)
        (folder / "0.jpg").write_bytes(b"frame")
    pulled = folder_links.Pulled(monkeypatch)
    read_at = []
    real_remove = exec_folders.Folder.remove

    def remove(folder, *args, **kwargs):
        read_at.append(pulled.of(names))
        return real_remove(folder, *args, **kwargs)

    monkeypatch.setattr(exec_folders.Folder, "remove", remove)

    media_dirs.forget_media(KEY, COLLECTION)

    left = [name for name in names if os.path.lexists(_media() / "kept" / name / derived / COLLECTION)]
    assert not left, f"{len(left)} runs' folders kept the dataset's files"
    assert read_at and read_at[0] <= 2, (
        f"the first run's files went once {read_at[:1]} of the {MANY} entries were read"
    )


def test_the_sweep_removes_an_old_runs_folder_once_its_budget_is_read_and_keeps_a_fresh_one(
    confined, monkeypatch,
):
    """The sweep reads a run's folder within a budget of entries: of a folder
    holding more, once it read the budget's entries and one more, it dates
    the folder by the newest time it read, the folder's own change time
    among them. A fresh one stays, though its files' and its own write times
    were set back; an old one goes, its removal started with no more of it
    read."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept
    from utk_curio.sandbox.isolation import exec_folders

    run = _media() / "kept" / RUN
    run.mkdir(parents=True)
    old = time.time() - 30 * 24 * 3600
    for name in FILES:
        (run / name).write_bytes(b"frame")
        os.utime(run / name, (old, old))
    os.utime(run, (old, old))
    monkeypatch.setattr(media_dirs, "RUN_FOLDER_ENTRIES", BUDGET)
    pulled = folder_links.Pulled(monkeypatch)
    read_at_removal = []
    real_remove = exec_folders.Folder.remove

    def remove(folder, *args, **kwargs):
        read_at_removal.append(pulled.of(FILES))
        return real_remove(folder, *args, **kwargs)

    monkeypatch.setattr(exec_folders.Folder, "remove", remove)

    kept.sweep_kept_media()

    read = pulled.of(FILES)
    assert read <= BUDGET + 1, f"the sweep read {read} of the {len(FILES)} files of a fresh run's folder"
    assert run.is_dir(), "the sweep removed a fresh run's folder whose write times were set back"

    pulled.names.clear()
    read_at_removal.clear()
    kept.sweep_kept_media(now=time.time() + kept.KEPT_MEDIA_GRACE_SECONDS + 60)

    assert not os.path.lexists(run), "the sweep kept an old run's folder it read only in part"
    assert read_at_removal and read_at_removal[0] <= BUDGET + 1, (
        f"the old run's folder's removal started once {read_at_removal[:1]} of its {len(FILES)} files were read"
    )


#: How many folders down a file lies in the test of a run's folder deeper
#: than a walk goes (``exec_folders.DEPTH``).
LEVELS = 66


def test_a_runs_folder_deeper_than_a_walk_goes_counts_as_one_that_holds_more(confined):
    """A run's folder whose file lies 66 folders down, deeper than a walk
    goes, counts as one that holds more than its budget of entries: its size
    is not known, and its last write is dated by the folder's own change
    time too, though every time below it was set back."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    run = _media() / "kept" / RUN
    deepest = run.joinpath(*["d"] * LEVELS)
    deepest.mkdir(parents=True)
    (deepest / "0.png").write_bytes(b"frame")
    old = time.time() - 30 * 24 * 3600
    os.utime(deepest / "0.png", (old, old))
    for level in range(LEVELS, -1, -1):
        os.utime(run.joinpath(*["d"] * level), (old, old))
    changed = os.stat(run).st_ctime
    names = media_dirs.derived_names(kept=RUN)

    assert media_dirs.kept_bytes(KEY, names) is None, "a run's folder deeper than a walk goes was given a size"
    written = media_dirs.last_written(KEY, names)
    assert written is not None and written >= changed, (
        "a run's folder deeper than a walk goes was dated by the times read alone"
    )


def test_a_runs_size_counts_the_folder_its_names_lead_to_only(confined):
    """A run's size counts the files of the one folder its names lead to:
    the account's run's folder counts nothing of a hosted guest's of the
    same name, nor the guest's of the account's."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    own = _media() / "kept" / RUN
    own.mkdir(parents=True)
    (own / "0.png").write_bytes(b"own")
    guests = _media() / "visitors" / VISITOR / "kept" / RUN
    guests.mkdir(parents=True)
    (guests / "0.png").write_bytes(b"the guest's")

    assert media_dirs.kept_bytes(KEY, media_dirs.derived_names(kept=RUN)) == len(b"own")
    assert media_dirs.kept_bytes(KEY, media_dirs.derived_names(VISITOR, kept=RUN)) == len(b"the guest's")


@pytest.mark.parametrize("where, number", [
    pytest.param("its-open", errno.EMFILE, id="the-runs-folder-out-of-open-files"),
    pytest.param("its-open", errno.EACCES, id="the-runs-folder-refused"),
    pytest.param("a-folders-open", errno.EMFILE, id="a-folder-in-it-out-of-open-files"),
    pytest.param("a-folders-listing", errno.EACCES, id="a-folder-in-it-refused-its-listing"),
])
def test_a_runs_size_is_not_known_when_a_folder_cannot_be_opened_or_listed(confined, monkeypatch, where, number):
    """A run's folder holding a file, and a folder with a file, is sized
    whole. Read again while a folder on the way cannot be opened, the run's
    folder or the one in it, out of open files or refused, or while the
    folder in it cannot be listed, its size is not known (None): neither 0
    nor the bytes of the file read."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders

    run = _media() / "kept" / RUN
    (run / "frames").mkdir(parents=True)
    (run / "0.png").write_bytes(b"overlay")
    (run / "frames" / "0.jpg").write_bytes(b"frame")
    names = media_dirs.derived_names(kept=RUN)
    assert media_dirs.kept_bytes(KEY, names) == len(b"overlay") + len(b"frame")
    opening, listing, met = exec_folders.Folder.child, exec_folders.Folder.scan, []

    def child(folder, name, **options):
        if (where, name) in (("its-open", RUN), ("a-folders-open", "frames")):
            met.append(name)
            raise OSError(number, os.strerror(number), folder.at(name))
        return opening(folder, name, **options)

    def scan(folder):
        if where == "a-folders-listing" and os.path.basename(folder.path) == "frames":
            met.append(folder.path)
            raise OSError(number, os.strerror(number), folder.path)
        yield from listing(folder)

    monkeypatch.setattr(exec_folders.Folder, "child", child)
    monkeypatch.setattr(exec_folders.Folder, "scan", scan)

    assert media_dirs.kept_bytes(KEY, names) is None, "a run's folder read in part was given a size"
    assert met, "the read met no folder it could not open or list"


def _a_run_with_a_frame():
    """A run's folder holding a file, and a folder ``frames`` with the file
    ``0.jpg``; its names below the media folder."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    run = _media() / "kept" / RUN
    (run / "frames").mkdir(parents=True)
    (run / "0.png").write_bytes(b"overlay")
    (run / "frames" / "0.jpg").write_bytes(b"frame")
    return run, media_dirs.derived_names(kept=RUN)


@pytest.mark.parametrize("number", [errno.EACCES, errno.ENOENT], ids=["refused", "gone"])
def test_a_runs_size_is_not_known_when_a_files_details_cannot_be_read(confined, monkeypatch, number):
    """A run's folder holding a file, and a folder with a file, is sized
    whole. Read again while the details of the file in the folder in it are
    refused, its size is not known (None): neither 0 nor the bytes of the
    file read. A file gone since its folder was listed is left out of the
    size."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    _run, names = _a_run_with_a_frame()
    assert media_dirs.kept_bytes(KEY, names) == len(b"overlay") + len(b"frame")
    met = folder_links.unreadable(monkeypatch, "0.jpg", number=number)

    sized = media_dirs.kept_bytes(KEY, names)

    assert met == ["0.jpg"], "the read met no file whose details it could not read"
    assert sized == (None if number == errno.EACCES else len(b"overlay")), sized


@pytest.mark.parametrize("where", ["at-the-runs-folder", "on-the-way", "another-filesystem"])
def test_a_runs_folder_behind_a_link_or_on_another_filesystem_sizes_0_as_its_removal_frees_none_of_it(
    confined, tmp_path, monkeypatch, where,
):
    """A run's size counts none of the bytes of a folder behind a link,
    where the run's folder belongs or on the way to it, nor of a run's
    folder on another filesystem: 0, as the removal of the run's output
    frees none of those bytes. It takes away the link where the run's folder belongs, alone,
    and leaves the folder that link leads to, the folder behind a link on
    the way, and the run's folder on another filesystem as they were."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.isolation import exec_folders

    names = media_dirs.derived_names(kept=RUN)
    if where == "at-the-runs-folder":
        left = elsewhere(tmp_path)
        _a_link_at(("media", "kept", RUN), left)
    elif where == "on-the-way":
        left = _a_folder_holding(tmp_path, RUN)
        _a_link_at(("media", "kept"), left)
    else:
        left, _names = _a_run_with_a_frame()
        opening = exec_folders.Folder.child

        def child(folder, name, **options):
            if name == RUN:
                raise exec_folders.LinkRefused(errno.EXDEV, f"on another filesystem: {folder.at(name)}")
            return opening(folder, name, **options)

        monkeypatch.setattr(exec_folders.Folder, "child", child)
    before = snapshot(left)

    sized = media_dirs.kept_bytes(KEY, names)
    media_dirs.forget_kept(KEY, [RUN])

    assert sized == 0, f"a run's folder its removal leaves was sized {sized}"
    assert snapshot(left) == before, "the removal of the run's output changed what it does not free"
    assert os.path.lexists(_media() / "kept" / RUN) is (where != "at-the-runs-folder")


@pytest.mark.parametrize("where, number", [
    pytest.param("its-open", errno.EMFILE, id="the-runs-folder-out-of-open-files"),
    pytest.param("its-open", errno.EACCES, id="the-runs-folder-refused"),
    pytest.param("a-folders-open", errno.EMFILE, id="a-folder-in-it-out-of-open-files"),
    pytest.param("a-folders-listing", errno.EACCES, id="a-folder-in-it-refused-its-listing"),
    pytest.param("a-files-details", errno.EACCES, id="a-files-details-refused"),
])
def test_the_sweep_keeps_a_runs_folder_whose_last_write_it_cannot_read(confined, monkeypatch, where, number):
    """A run's folder that no output names, whose files and folders were
    written 30 days ago but for a file in a folder in it, has its last
    write read as that file's. Read while the run's folder cannot be
    opened, out of open files or refused, while the folder in it cannot be
    opened, out of open files, or listed, refused, or while that file's
    details are refused, its last write is not known (None), and the sweep
    keeps the folder whole rather than date it by the old times it read."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    run, names = _a_run_with_a_frame()
    old = time.time() - 30 * 24 * 3600
    for path in (run / "0.png", run / "frames", run):
        os.utime(path, (old, old))
    assert media_dirs.last_written(KEY, names) == os.stat(run / "frames" / "0.jpg").st_mtime
    before = snapshot(run)
    if where == "its-open":
        met = folder_links.cannot_open(monkeypatch, RUN, number)
    elif where == "a-folders-open":
        met = folder_links.cannot_open(monkeypatch, "frames", number)
    elif where == "a-folders-listing":
        met = folder_links.cannot_list(monkeypatch, "frames", number)
    else:
        met = folder_links.unreadable(monkeypatch, "0.jpg", number=number)
    removed, forget = [], media_dirs.forget_run_folder

    def forget_run_folder(account, folder_names, **options):
        removed.append((account, tuple(folder_names)))
        return forget(account, folder_names, **options)

    monkeypatch.setattr(media_dirs, "forget_run_folder", forget_run_folder)

    kept.sweep_kept_media()

    assert met, "the sweep met no folder or file it could not read"
    assert removed == [], f"the sweep removed a run's folder whose last write it could not read: {removed}"
    assert snapshot(run) == before
    assert media_dirs.last_written(KEY, names) is None


#: An old run's folder of the second account (:data:`OTHER_KEY`), and one of
#: a hosted guest's of the first, in the test of a sweep past an account it
#: cannot read.
OTHERS_RUN = "k" + "0" * 31 + "5"
GUESTS_RUN = "k" + "0" * 31 + "6"

#: A run whose folder is gone, and one whose folder the sweep cannot look
#: up, in the tests of a sweep that goes on past what it cannot read.
GONE_RUN = "k" + "0" * 31 + "4"
UNSEEN_RUN = "k" + "0" * 31 + "3"

#: A second hosted guest of the first account, listed after :data:`VISITOR`
#: by name, and an old run's folder of that guest's.
LATER_VISITOR = "v0123456789abcdf0"
LATER_GUESTS_RUN = "k" + "0" * 31 + "7"


def _an_old_run(media, *names):
    """The run's folder *names* below the media folder *media*, holding a
    file, the folder and its file written 30 days ago; its path."""
    run = media.joinpath(*names)
    run.mkdir(parents=True)
    (run / "0.png").write_bytes(b"overlay")
    old = time.time() - 30 * 24 * 3600
    for path in (run / "0.png", run):
        os.utime(path, (old, old))
    return run


def _thumbnails(key, run):
    """The thumbnails of the run *run* in the media cache of the account
    whose storage key is *key*, among :data:`COLLECTION`'s; their folder."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    folder = media_dirs.media_cache_dir(key, COLLECTION) / run
    folder.mkdir()
    (folder / "0.jpg").write_bytes(b"thumbnail")
    return folder


def _listed_by_name(monkeypatch, folder):
    """From now on a listing of the folder *folder*
    (``exec_folders.Folder.scan``) hands its entries out sorted by name, so
    the test knows which comes first; each other listing is as it was."""
    from utk_curio.sandbox.isolation import exec_folders

    listing = exec_folders.Folder.scan

    def scan(opened):
        if os.path.realpath(opened.path) != os.path.realpath(folder):
            yield from listing(opened)
            return
        yield from sorted(listing(opened), key=lambda entry: entry.name)

    monkeypatch.setattr(exec_folders.Folder, "scan", scan)


#: Whether the sweep removes the first account's own old run's folder and its
#: hosted guest's, by the folder of that account it cannot read: its media
#: folder keeps both; its folder of runs' folders keeps its own, and the
#: guest's goes; its hosted guests' folder keeps the guest's, and its own,
#: listed before, goes.
GONE_PAST = {
    "its-media-folders-open": (False, False),
    "its-runs-folders-open": (False, True),
    "its-runs-folders-listing": (False, True),
    "its-guests-listing": (True, False),
}


@pytest.mark.parametrize("where, number", [
    pytest.param("its-media-folders-open", errno.EMFILE, id="its-media-folder-out-of-open-files"),
    pytest.param("its-runs-folders-open", errno.EACCES, id="its-runs-folders-folder-refused"),
    pytest.param("its-runs-folders-listing", errno.EACCES, id="its-runs-folders-folder-refused-its-listing"),
    pytest.param("its-guests-listing", errno.EACCES, id="its-guests-folder-refused-its-listing"),
])
def test_the_sweep_goes_on_past_an_account_whose_runs_folders_it_cannot_read(confined, monkeypatch, where, number):
    """Two accounts each hold an old run's folder that no output names, and
    the first a hosted guest's too. Swept while the first account's media
    folder cannot be opened, out of open files, while its folder of runs'
    folders cannot be opened or listed, or while its hosted guests' folder
    cannot be listed, each refused, the sweep keeps each run's folder of the
    first account it could not list, removes each it could
    (:data:`GONE_PAST`): the guest's past a folder of runs' folders it could
    not read, the account's own, listed before the guests', past their
    folder. It goes on to the second account, whose run's folder it removes,
    and its log says it could not read one folder."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    own = _an_old_run(_media(), "kept", RUN)
    guests = _an_old_run(_media(), "visitors", VISITOR, "kept", GUESTS_RUN)
    others = _an_old_run(media_dirs.media_work_root(OTHER_KEY), "kept", OTHERS_RUN)
    before = {run: snapshot(run) for run in (own, guests)}
    if where == "its-media-folders-open":
        met = folder_links.cannot_open(monkeypatch, "media", number, within=_media().parent)
    elif where == "its-runs-folders-open":
        met = folder_links.cannot_open(monkeypatch, "kept", number, within=_media())
    elif where == "its-runs-folders-listing":
        met = folder_links.cannot_list(monkeypatch, "kept", number, within=_media())
    else:
        met = folder_links.cannot_list(monkeypatch, "visitors", number, within=_media())
    own_goes, guests_goes = GONE_PAST[where]
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    gone = kept.sweep_kept_media()

    assert met, "the sweep met no folder it could not open or list"
    assert warned == [(1,)], f"the sweep's log did not say it could not read one folder: {warned}"
    assert not os.path.lexists(others), "the sweep stopped before the next account's run's folder"
    for run, goes in ((own, own_goes), (guests, guests_goes)):
        if goes:
            assert not os.path.lexists(run), f"the sweep kept a run's folder it could read: {run}"
        else:
            assert snapshot(run) == before[run], f"the sweep removed a run's folder it could not list: {run}"
    assert gone == 1 + own_goes + guests_goes, gone


def test_the_sweep_goes_on_past_a_hosted_guest_whose_runs_folders_it_cannot_read(confined, monkeypatch):
    """Two hosted guests of an account each hold an old run's folder that no
    output names, the first listed before the second. Swept while the first
    guest's folder of runs' folders cannot be opened, refused, the sweep
    keeps that guest's run's folder and goes on to the second guest, whose
    run's folder it removes; its log says it could not read one folder."""
    from utk_curio.backend.app.runs import kept

    first = _an_old_run(_media(), "visitors", VISITOR, "kept", GUESTS_RUN)
    later = _an_old_run(_media(), "visitors", LATER_VISITOR, "kept", LATER_GUESTS_RUN)
    before = snapshot(first)
    _listed_by_name(monkeypatch, _media() / "visitors")
    met = folder_links.cannot_open(monkeypatch, "kept", errno.EACCES, within=_media() / "visitors" / VISITOR)
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    gone = kept.sweep_kept_media()

    assert met, "the sweep met no guest's folder it could not open"
    assert snapshot(first) == before, "the sweep changed a run's folder it could not list"
    assert not os.path.lexists(later), "the sweep stopped before the next guest's run's folder"
    assert warned == [(1,)], f"the sweep's log did not say it could not read one folder: {warned}"
    assert gone == 1, gone


@pytest.mark.parametrize("where", [
    pytest.param("its-runs-folders-open", id="its-folder-of-runs-folders-refused"),
    pytest.param("its-runs-folders-look-up", id="its-runs-folder-refused-its-look-up"),
])
def test_the_removal_of_runs_folders_goes_on_past_a_hosted_guest_it_cannot_read(confined, monkeypatch, where):
    """Two hosted guests of an account each hold a run's folder that no
    output names any more, the first listed before the second, and the
    account holds the thumbnails of both runs. Removed as the kept outputs
    that named them go, while the first guest's folder of runs' folders
    cannot be opened, or its run's folder cannot be looked up by its name,
    which its removal asks first, each refused: the first guest's run's
    folder stays as it was, and the removal goes on to the second guest,
    whose run's folder goes, and to the thumbnails, which go for both runs.
    Its log says once that it could not read one folder."""
    from utk_curio.backend.app.runs import kept

    first = _an_old_run(_media(), "visitors", VISITOR, "kept", GUESTS_RUN)
    later = _an_old_run(_media(), "visitors", LATER_VISITOR, "kept", LATER_GUESTS_RUN)
    thumbnails = [_thumbnails(KEY, run) for run in (GUESTS_RUN, LATER_GUESTS_RUN)]
    before = snapshot(first)
    _listed_by_name(monkeypatch, _media() / "visitors")
    if where == "its-runs-folders-open":
        met = folder_links.cannot_open(monkeypatch, "kept", errno.EACCES, within=first.parents[1])
    else:
        met = folder_links.cannot_look_up(monkeypatch, GUESTS_RUN, within=first.parent)
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    kept.forget_kept_media([("a-dataflow", KEY, {GUESTS_RUN, LATER_GUESTS_RUN})])

    assert met, "the removal met no guest's folder it could not read"
    assert not os.path.lexists(later), "the removal stopped before the next guest's run's folder"
    assert snapshot(first) == before, "the removal changed a run's folder it could not read"
    assert [os.path.lexists(folder) for folder in thumbnails] == [False, False], "a run's thumbnails stayed"
    assert warned == [(1,)], f"the removal's log did not say once that it could not read one folder: {warned}"


def test_a_runs_folder_an_output_kept_on_another_dataflow_names_stays(confined):
    """An old run's folder of the account is named by the outputs kept on one
    dataflow and by one kept on another, as a hosted guest's play keeps on
    its own copy of a dataflow an output that names the folders the saved
    outputs of that dataflow record. Removed as the first dataflow's kept
    outputs go, the folder stays as it was: the other's output still names
    it."""
    from utk_curio.backend.app.runs import kept
    from utk_curio.backend.app.runs.models import KeptStepOutput
    from utk_curio.backend.extensions import db
    from utk_curio.common.kept_sessions import new_session_id

    run = _an_old_run(_media(), "kept", RUN)
    before = snapshot(run)
    db.session.add(KeptStepOutput(
        project_id="another-dataflow", node_id="after", step_key="key-after", session_id=new_session_id(),
        output=json.dumps({"path": "art-after"}), output_path="art-after", artifact_ids=json.dumps(["art-after"]),
        made_by=kept.MADE_BY_OWNER, media_folders=json.dumps([RUN]),
    ))
    db.session.commit()

    kept.forget_kept_media([("a-dataflow", KEY, {RUN})])

    assert os.path.lexists(run), "the removal took a run's folder an output kept on another dataflow names"
    assert snapshot(run) == before


def _a_saved_output_naming(key, run):
    """A saved output in the store of the account whose storage key is
    *key*, whose data file's record names the run's folder *run*, as an
    install writes it (``media_records.write_record``); the record's path."""
    from utk_curio.backend.app.common.user_storage import users_base

    record = users_base() / key / "datasets" / "computed.flow.node@1" / "data" / "data.json.media.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"folders": [run]}), encoding="utf-8")
    return record


@pytest.mark.parametrize("where", [
    pytest.param("its-datasets-listing", id="its-folder-of-datasets-refused-its-listing"),
    pytest.param("a-record", id="a-record-refused"),
])
def test_the_sweep_goes_on_past_an_account_whose_saved_outputs_records_it_cannot_read(confined, monkeypatch, where):
    """Two accounts each hold an old run's folder that no kept output names,
    and the first a second one, which a record of a saved output of its
    names. Swept while the first account's folder of datasets cannot be
    listed, or that record cannot be read, each refused whether it is read
    by descriptor or by its path: which of the first account's runs'
    folders its saved outputs keep is not known, so both stay as they were,
    and the sweep goes on to the second account, whose run's folder it
    removes. Its log says it could not read one thing."""
    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    named = _an_old_run(_media(), "kept", RUN)
    unnamed = _an_old_run(_media(), "kept", UNSEEN_RUN)
    others = _an_old_run(media_dirs.media_work_root(OTHER_KEY), "kept", OTHERS_RUN)
    record = _a_saved_output_naming(KEY, RUN)
    before = {run: snapshot(run) for run in (named, unnamed)}
    met = folder_links.refused_at(monkeypatch, users_base() / KEY / "datasets" if where != "a-record" else record)
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    gone = kept.sweep_kept_media()

    assert met, "the sweep met no folder or record it could not read"
    assert [os.path.lexists(run) for run in (named, unnamed)] == [True, True], (
        "the sweep removed a run's folder of an account whose saved outputs' records it could not read"
    )
    assert {run: snapshot(run) for run in (named, unnamed)} == before
    assert not os.path.lexists(others), "the sweep stopped before the next account's run's folder"
    assert warned == [(1,)], f"the sweep's log did not say it could not read one thing: {warned}"
    assert gone == 1, gone


def test_a_deleted_outputs_runs_folders_stay_while_the_accounts_records_cannot_be_read(confined, monkeypatch):
    """A deleted saved output recorded an old run's folder that no kept
    output names, and another saved output of the account has a record of
    its own. Removed while that other record cannot be read, refused whether
    it is read by descriptor or by its path, the run's folder stays as it
    was, since the record it could not read may name it: the removal sets
    out to remove none, and its log says it could not read one thing."""
    from utk_curio.backend.app.runs import kept

    run = _an_old_run(_media(), "kept", RUN)
    record = _a_saved_output_naming(KEY, UNSEEN_RUN)
    before = snapshot(run)
    met = folder_links.refused_at(monkeypatch, record)
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    going = kept.forget_unnamed_media(KEY, [RUN])

    assert met, "the removal met no record it could not read"
    assert os.path.lexists(run), "the removal removed a run's folder while the account's records were not read"
    assert snapshot(run) == before
    assert (going, warned) == ([], [(1,)]), (going, warned)


@pytest.mark.parametrize("removal", ["sweep", "forget-kept", "forget-unnamed"])
def test_a_link_in_an_accounts_store_keeps_its_runs_folders_and_is_named_once(confined, tmp_path, caplog, removal):
    """An account holds an old run's folder that no output names, and a link
    where a dataset's folder of its store belongs, to a folder elsewhere
    whose record names that run's folder; a second account holds an old
    run's folder too. Removed twice, by the sweep of old runs' folders, as
    the kept outputs that named both go, or as a deleted saved output that
    recorded the first asks: the first account's run's folder stays as it
    was, as the record the link hides could name it, the folder elsewhere
    too, the removal goes on to the second account, and the log names the
    link once, in words that say the removal keeps every run's folder of
    the account while it is there."""
    import logging

    from utk_curio.backend.app.common.user_storage import users_base
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    run = _an_old_run(_media(), "kept", RUN)
    others = _an_old_run(media_dirs.media_work_root(OTHER_KEY), "kept", OTHERS_RUN)
    hidden = elsewhere(tmp_path)
    (hidden / "data").mkdir()
    (hidden / "data" / "data.json.media.json").write_text(json.dumps({"folders": [RUN]}), encoding="utf-8")
    before = {path: snapshot(path) for path in (run, hidden)}
    link = users_base() / KEY / "datasets" / "computed.flow.other@1"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(hidden, target_is_directory=True)
    remove = {
        "sweep": kept.sweep_kept_media,
        "forget-kept": lambda: kept.forget_kept_media(
            [("a-dataflow", KEY, {RUN}), ("b-dataflow", OTHER_KEY, {OTHERS_RUN})],
        ),
        "forget-unnamed": lambda: kept.forget_unnamed_media(KEY, [RUN]),
    }[removal]

    with caplog.at_level(logging.WARNING, logger=media_records.__name__):
        remove()
        remove()

    assert os.path.lexists(run), "a removal took a run's folder while a link was where a record belongs"
    assert {path: snapshot(path) for path in (run, hidden)} == before
    assert os.path.lexists(others) == (removal == "forget-unnamed"), "the removal stopped before the next account"
    assert caplog.text.count(str(link)) == 1, caplog.text
    assert f"The store of the account {KEY} holds 1 link(s)" in caplog.text, caplog.text
    assert kept.LINKS_KEEP_EVERY_FOLDER in caplog.text, caplog.text


@pytest.mark.parametrize("removal", ["sweep", "forget-kept", "forget-unnamed"])
def test_a_runs_folder_an_install_under_way_names_stays_through_each_removal(confined, monkeypatch, removal):
    """An account holds an old run's folder that no kept output names, and
    an install of an output of its, whose rows name that folder, has
    written its data file and its record, which no look reads until the
    install puts it in place, when the folder is removed: by the sweep of old
    runs' folders, as the kept outputs that named it go, or as a deleted
    saved output that recorded it asks. The removal reads all it goes
    through, and the run's folder stays as it was, since the install may yet
    put that record in place. Then the install fails, a full disk as its
    manifest is written, and the same removal removes the folder, which
    nothing names any more."""
    from utk_curio.backend.app.datasets.install import installer
    from utk_curio.backend.app.runs import kept

    run = _an_old_run(_media(), "kept", RUN)
    before = snapshot(run)
    rows = json.dumps([{"frame": f"/api/datasets/ds-1/media/0123456789abcdef@1000?variant=original&kept={RUN}"}])
    remove = {
        "sweep": kept.sweep_kept_media,
        "forget-kept": lambda: kept.forget_kept_media([("a-dataflow", KEY, {RUN})]),
        "forget-unnamed": lambda: kept.forget_unnamed_media(KEY, [RUN]),
    }[removal]
    removed, warned = [], []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    def remove_then_full_disk(*_args, **_kwargs):
        removed.append(remove())
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    with monkeypatch.context() as failing:
        failing.setattr(installer, "replace_manifest", remove_then_full_disk)
        with pytest.raises(OSError):
            installer.install_computed_file_for_node(
                KEY, rows.encode(), "data.json", "json", node_id="later", dataflow_id="flow",
            )

    assert removed, "no removal ran while the install was under way"
    assert os.path.lexists(run), "a removal took a run's folder an install under way names"
    assert snapshot(run) == before
    assert warned == [], f"a removal could not read all it went through: {warned}"

    remove()

    assert not os.path.lexists(run), "the run's folder stayed once the failed install named it no more"


def test_the_sweep_goes_on_when_the_folder_of_the_accounts_cannot_be_listed(confined, monkeypatch):
    """An account holds an old run's folder that no output names, and the
    thumbnails of a run whose folder is gone. Swept while the folder of the
    accounts' work folders cannot be listed, refused, the sweep keeps the
    run's folder it could not list and goes on to the thumbnails, which it
    finds from the accounts' stores: the gone run's go. Its log says it
    could not read one folder."""
    from utk_curio.backend.app.runs import kept

    run = _an_old_run(_media(), "kept", RUN)
    thumbnails = _thumbnails(KEY, GONE_RUN)
    before = snapshot(run)
    met = folder_links.cannot_list(monkeypatch, "users", errno.EACCES, within=_media().parents[2])
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    gone = kept.sweep_kept_media()

    assert met, "the sweep met no folder of the accounts it could not list"
    assert snapshot(run) == before, "the sweep changed a run's folder it could not list"
    assert not os.path.lexists(thumbnails), "the sweep stopped before the thumbnails of a gone run"
    assert warned == [(1,)], f"the sweep's log did not say it could not read one folder: {warned}"
    assert gone == 0, gone


def test_the_sweep_goes_on_past_a_runs_folder_it_cannot_look_up_to_remove(confined, monkeypatch):
    """Two accounts each hold an old run's folder that no output names, and
    the second the thumbnails of a run whose folder is gone. Swept while the
    first account's run's folder cannot be looked up by its name, refused,
    which its removal asks first, the sweep keeps that folder as it was and
    goes on to the second account, whose run's folder it removes, then to
    the thumbnails: the gone run's go. Its log says it could not read or
    remove one folder."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    own = _an_old_run(_media(), "kept", RUN)
    others = _an_old_run(media_dirs.media_work_root(OTHER_KEY), "kept", OTHERS_RUN)
    thumbnails = _thumbnails(OTHER_KEY, GONE_RUN)
    before = snapshot(own)
    met = folder_links.cannot_look_up(monkeypatch, RUN, within=_media() / "kept")
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    gone = kept.sweep_kept_media()

    assert met, "the sweep met no run's folder it could not look up"
    assert snapshot(own) == before, "the sweep changed a run's folder it could not look up"
    assert not os.path.lexists(others), "the sweep stopped before the next account's run's folder"
    assert not os.path.lexists(thumbnails), "the sweep stopped before the thumbnails of a gone run"
    assert warned == [(1,)], f"the sweep's log did not say it could not read one folder: {warned}"
    assert gone == 1, gone


#: A file in a folder of a run's folder that the removals cannot remove, in
#: the test of the removals that go on past a run's folder they cannot
#: remove whole.
STUCK = "stuck.bin"


@pytest.mark.parametrize("removal", ["sweep", "forget-kept", "forget-unnamed"])
def test_each_removal_counts_a_runs_folder_it_cannot_remove_whole_and_goes_on(confined, monkeypatch, removal):
    """Two accounts each hold an old run's folder that no output names, the
    first's holding a folder with a file in it that cannot be removed,
    refused. Removed by the sweep of old runs' folders, as the kept outputs
    that named both go, or as a deleted saved output that recorded the
    first asks: the first account's run's folder stays as the removal left
    it, holding that file alone, the removal goes on to the second account,
    whose run's folder goes, and its log says once that it could not read
    or remove one thing."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    own = _an_old_run(_media(), "kept", RUN)
    others = _an_old_run(media_dirs.media_work_root(OTHER_KEY), "kept", OTHERS_RUN)
    (own / "frames").mkdir()
    (own / "frames" / STUCK).write_bytes(b"stays")
    old = time.time() - 30 * 24 * 3600
    for path in (own / "frames" / STUCK, own / "frames", own):
        os.utime(path, (old, old))
    met = folder_links.cannot_remove(monkeypatch, STUCK, within=own / "frames")
    remove = {
        "sweep": kept.sweep_kept_media,
        "forget-kept": lambda: kept.forget_kept_media(
            [("a-dataflow", KEY, {RUN}), ("b-dataflow", OTHER_KEY, {OTHERS_RUN})],
        ),
        "forget-unnamed": lambda: kept.forget_unnamed_media(KEY, [RUN]),
    }[removal]
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(args))

    remove()

    assert met, "the removal met no file it could not remove"
    assert set(snapshot(own)) == {".", "frames", os.path.join("frames", STUCK)}, snapshot(own)
    assert os.path.lexists(others) == (removal == "forget-unnamed"), "the removal stopped before the next account"
    assert warned == [(1,)], f"the removal's log did not say once that it could not remove one thing: {warned}"


def test_a_runs_folder_removed_with_a_sweep_of_its_own_logs_what_it_could_not_remove(confined, monkeypatch):
    """A run's folder that no output names, holding a folder with a file in
    it that cannot be removed, refused, removed as a failed run's own folder
    goes, by a removal that makes its own sweep (``node_exec``,
    ``runs/viewer.py``): the folder stays as the removal left it, holding
    that file alone, and the log says once that it could not read or remove
    one thing."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    own = _an_old_run(_media(), "kept", RUN)
    (own / "frames").mkdir()
    (own / "frames" / STUCK).write_bytes(b"stays")
    met = folder_links.cannot_remove(monkeypatch, STUCK, within=own / "frames")
    warned = []
    monkeypatch.setattr(media_dirs.log, "warning", lambda message, *args: warned.append(args))

    media_dirs.forget_kept(KEY, [RUN])

    assert met, "the removal met no file it could not remove"
    assert set(snapshot(own)) == {".", "frames", os.path.join("frames", STUCK)}, snapshot(own)
    assert warned == [(1,)], f"the removal's log did not say once that it could not remove one thing: {warned}"


def test_the_thumbnails_sweep_goes_on_past_a_run_it_cannot_look_up(confined, monkeypatch):
    """Two accounts hold the thumbnails of a run whose folder is gone, the
    first listed before the second. Swept while the first account's run
    cannot be looked up by its name in its folder of runs' folders, refused,
    that run's thumbnails stay, as the sweep cannot tell that its folder is
    gone, and the pass goes on to the second account, whose gone run's
    thumbnails go; its log says the thumbnails' pass could not read one
    thing, and the runs' folders' pass says nothing."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.backend.app.runs import kept

    for key in (KEY, OTHER_KEY):
        (media_dirs.media_work_root(key) / "kept").mkdir(parents=True)
    unseen, gone_ones = _thumbnails(KEY, UNSEEN_RUN), _thumbnails(OTHER_KEY, GONE_RUN)
    before = snapshot(unseen)
    _listed_by_name(monkeypatch, media_dirs.users_base())
    met = folder_links.cannot_look_up(monkeypatch, UNSEEN_RUN, within=_media() / "kept")
    warned = []
    monkeypatch.setattr(kept.log, "warning", lambda message, *args: warned.append(("thumbnails" in message, args)))

    gone = kept.sweep_kept_media()

    assert met, "the sweep met no run it could not look up"
    assert snapshot(unseen) == before, "the thumbnails of a run the sweep could not look up changed"
    assert not os.path.lexists(gone_ones), "the sweep stopped before the next account's thumbnails of a gone run"
    assert warned == [(True, (1,))], f"the sweep's log did not say its thumbnails' pass could not read one: {warned}"
    assert gone == 0, gone


def test_the_thumbnails_of_gone_runs_go_and_no_runs_folder_is_listed(confined, monkeypatch):
    """The thumbnails of a run's folder that is gone go, and those of a
    run's folder still there, the account's own or a hosted guest's, stay:
    each run is looked up by its name, and none of the many runs' folders
    of the account is listed."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    others = [f"k{index:031x}f" for index in range(MANY)]
    for name in others:
        (_media() / "kept" / name).mkdir(parents=True)
    guests, gone = "k" + "0" * 31 + "3", "k" + "0" * 31 + "4"
    (_media() / "kept" / RUN).mkdir(parents=True)
    (_media() / "visitors" / VISITOR / "kept" / guests).mkdir(parents=True)
    cache = media_dirs.media_cache_dir(KEY, COLLECTION)
    for name in (RUN, guests, gone):
        (cache / name).mkdir()
        (cache / name / "0.jpg").write_bytes(b"thumbnail")
    pulled = folder_links.Pulled(monkeypatch)

    media_dirs.forget_gone_runs_thumbnails()

    assert not os.path.lexists(cache / gone), "the thumbnails of a gone run's folder stayed"
    assert (cache / RUN).is_dir() and (cache / guests).is_dir(), "the thumbnails of a run's folder still there went"
    read = pulled.of(others)
    assert read == 0, f"the cleanup listed {read} of the {MANY} runs' folders"


def test_every_thumbnail_stays_while_the_accounts_folder_is_not_its_own_yet(confined):
    """The thumbnails of the runs of an account whose folder the server's
    start has not handed to its system account yet all stay, those of a run
    whose folder is gone among them: its runs' folders are not read as gone
    while its media folder is refused."""
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    gone = "k" + "0" * 31 + "4"
    (_media() / "kept" / RUN).mkdir(parents=True)
    cache = media_dirs.media_cache_dir(KEY, COLLECTION)
    for name in (RUN, gone):
        (cache / name).mkdir()
        (cache / name / "0.jpg").write_bytes(b"thumbnail")
    if HANDS_OVER:
        # The execution account's, as an earlier start left it; elsewhere it
        # stays this process's, which ``confined`` makes another owner too.
        os.chown(_media().parent, confined, -1)

    media_dirs.forget_gone_runs_thumbnails()

    kept = sorted(name for name in (RUN, gone) if (cache / name / "0.jpg").is_file())
    assert kept == sorted([RUN, gone]), f"the thumbnails left of an account not handed over yet: {kept}"
