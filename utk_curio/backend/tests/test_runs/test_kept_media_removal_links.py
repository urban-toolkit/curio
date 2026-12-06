"""Removals in an account's media folder follow no link: a run's folder, a
dataset's media and the hosted guests' folders go from the account's own
media folder only, and a named pipe where a folder belongs holds up none."""

from __future__ import annotations

import os
import time

import pytest

from utk_curio.backend.tests._support import folder_links
from utk_curio.backend.tests._support.folder_links import ELSEWHERE_BYTES, elsewhere, on_a_thread, snapshot

#: The account whose media folder the tests use.
KEY = "7"

#: The folder of a run of the account's (``media_dirs.kept_media_name``).
RUN = "k" + "0" * 31 + "2"

#: A collection.
COLLECTION = "imported.x0123456789ab"


@pytest.fixture()
def confined(app, tmp_path, monkeypatch):
    shared = tmp_path / ".curio" / "data"
    shared.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CURIO_SHARED_DATA", str(shared))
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
