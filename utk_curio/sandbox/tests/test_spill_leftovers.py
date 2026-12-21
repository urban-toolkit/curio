"""The sandbox's start, with isolation off, removes the folders node code's
DuckDB spilled in that processes which ended left in ``exec-scratch``
(``account_folders.remove_spill_leftovers``): by descriptor where the
platform has descriptor-relative calls, and by path where it has none
(Windows). These tests run the removal by path on every platform, the
descriptor-relative calls turned off for it, and whether a process runs is
psutil's answer on every platform (``node_code_environment._running``), so
Linux runs the code Windows runs. The Windows job of
``.github/workflows/docker-compose.yml`` runs them on Windows too, with the
starts of ``test_duckdb_spill_folders.py`` that apply there.

Windows has junctions, which no other platform has: there a junction is
one, and elsewhere a stand-in that ``os.path.isjunction`` reads as one.
"""
from __future__ import annotations

import errno
import os
import subprocess
import sys
from pathlib import Path

import pytest

from utk_curio.common.node_code_environment import NODE_SPILL_FOLDER, _running
from utk_curio.sandbox.isolation import account_folders, exec_folders

#: The file a spill folder holds, as DuckDB names one.
SPILLED = "duckdb_temp_storage_S32K-0.tmp"


@pytest.fixture
def ended():
    """The id of a process that ended, its process held until the test
    ends: Windows gives an ended process's id to another soon, but not while
    a handle of it is open, and psutil reads such a process as ended."""
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    yield process.pid


@pytest.fixture
def by_path(monkeypatch):
    """The platform's descriptor-relative calls turned off for the removal,
    as Windows has none."""
    monkeypatch.setattr(exec_folders, "BY_DESCRIPTOR", False)


def _scratch(tmp_path):
    """The shared data folder ``tmp_path / "data"``, not made, and
    ``exec-scratch`` beside it, made."""
    data = str(tmp_path / "data")
    scratch = Path(exec_folders.scratch_base(data))
    scratch.mkdir()
    return data, scratch


def _spill_folder(scratch, pid, number="1"):
    """A folder node code's DuckDB spilled in, in *scratch*, that the
    process *pid* named, with a file spilled in it."""
    folder = scratch / f"{NODE_SPILL_FOLDER}{pid}-00000000-{number}"
    folder.mkdir()
    (folder / SPILLED).write_bytes(b"spilled")
    return folder


def _removed_line(scratch, count):
    return (f"removed {count} folder(s) node code's DuckDB spilled in, left by processes that ended, "
            f"from {scratch}")


def _read_as_junctions(monkeypatch, *paths):
    """``os.path.isjunction`` reads each of *paths* as a junction, as it
    reads one on Windows."""
    real = os.path.isjunction
    named = {os.fspath(path) for path in paths}
    monkeypatch.setattr(os.path, "isjunction", lambda path: os.fspath(path) in named or real(path))


def _a_junction(link, target, monkeypatch, *, elsewhere):
    """A junction at *link* that leads to the folder *target*. On Windows it
    is one (``_winapi.CreateJunction``). Elsewhere it stands in for one as
    *elsewhere* says, read as a junction: ``"folder"``, a folder of its own
    that holds a copy of *target*'s file, a real folder by every other
    status, or ``"link"``, a link to *target*, which a removal takes away as
    itself, as Windows removes a junction."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
        return
    if elsewhere == "folder":
        link.mkdir()
        for entry in target.iterdir():
            (link / entry.name).write_bytes(entry.read_bytes())
    else:
        os.symlink(target, link, target_is_directory=True)
    _read_as_junctions(monkeypatch, link)


def _outside(tmp_path):
    """A folder outside ``exec-scratch``, with a file in it, which no
    removal may reach."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_bytes(b"kept")
    return outside


def test_whether_a_process_runs_is_psutils_answer_on_every_platform(ended, monkeypatch):
    """Whether a process runs is asked of psutil on every platform: on
    Windows signal 0 would send CTRL_C_EVENT, and the start took every
    process there as running, so it removed nothing. A process this one may
    not signal, the id 0, and an id too large to be a process's are taken as
    running, as before."""
    parent = os.getppid()
    signal_it = os.kill

    def refused(pid, number):
        if pid == parent:
            raise PermissionError(errno.EPERM, "Operation not permitted")
        return signal_it(pid, number)

    monkeypatch.setattr(os, "kill", refused)

    answers = {
        "this process": _running(os.getpid()),
        "a process this one may not signal, its parent": _running(parent),
        "the id 0": _running(0),
        "an id too large to be a process's": _running(2 ** 64),
        "a process that ended": _running(ended),
    }

    assert answers == {
        "this process": True,
        "a process this one may not signal, its parent": True,
        "the id 0": True,
        "an id too large to be a process's": True,
        "a process that ended": False,
    }


def test_by_path_the_start_removes_the_spill_folders_processes_that_ended_left(tmp_path, by_path, ended):
    """By path, the start removes each folder node code's DuckDB spilled in
    that a process which ended named, with everything in it, every level
    down, and keeps the folder of a running process, a file of such a name,
    and every other name."""
    data, scratch = _scratch(tmp_path)
    gone = _spill_folder(scratch, ended)
    deep = gone / "a" / "b"
    deep.mkdir(parents=True)
    (deep / SPILLED).write_bytes(b"spilled")
    running = _spill_folder(scratch, os.getppid())
    not_a_folder = scratch / f"{NODE_SPILL_FOLDER}{ended}-00000000-2"
    not_a_folder.write_bytes(b"not a folder")
    for name in ("exec-0123abcd", "users"):
        (scratch / name).mkdir()
    said = []

    account_folders.remove_spill_leftovers(data, say=said.append)

    assert sorted(os.listdir(scratch)) == sorted([running.name, not_a_folder.name, "exec-0123abcd", "users"])
    assert os.listdir(running) == [SPILLED]
    assert said == [_removed_line(scratch, 1)]


def test_by_path_a_link_or_a_junction_of_a_spill_folders_name_stays_with_what_it_leads_to(
    tmp_path, by_path, ended, monkeypatch,
):
    """By path, a link or a junction named as a folder a process that ended
    spilled in is no folder to remove: it stays, and so does everything
    where it leads."""
    data, scratch = _scratch(tmp_path)
    outside = _outside(tmp_path)
    link = scratch / f"{NODE_SPILL_FOLDER}{ended}-00000000-1"
    os.symlink(outside, link, target_is_directory=True)
    junction = scratch / f"{NODE_SPILL_FOLDER}{ended}-00000000-2"
    _a_junction(junction, outside, monkeypatch, elsewhere="folder")
    said = []

    account_folders.remove_spill_leftovers(data, say=said.append)

    assert sorted(os.listdir(scratch)) == sorted([link.name, junction.name])
    assert (os.listdir(link), os.listdir(junction), os.listdir(outside)) == (["keep.txt"], ["keep.txt"], ["keep.txt"])
    assert said == []


def test_by_path_a_link_or_a_junction_in_a_spill_folder_goes_as_itself(tmp_path, by_path, ended, monkeypatch):
    """By path, the removal of a folder a process that ended spilled in
    follows no link and no junction in it: each goes as itself, a link to a
    folder, a link to a file and a junction, and what each leads to
    stays."""
    data, scratch = _scratch(tmp_path)
    outside = _outside(tmp_path)
    gone = _spill_folder(scratch, ended)
    os.symlink(outside, gone / "to-a-folder", target_is_directory=True)
    os.symlink(outside / "keep.txt", gone / "to-a-file")
    _a_junction(gone / "a-junction", outside, monkeypatch, elsewhere="link")
    said = []

    account_folders.remove_spill_leftovers(data, say=said.append)

    assert (os.listdir(scratch), os.listdir(outside)) == ([], ["keep.txt"])
    assert (outside / "keep.txt").read_bytes() == b"kept"
    assert said == [_removed_line(scratch, 1)]


def test_by_path_a_file_something_still_holds_stays_counted_and_the_start_goes_on(
    tmp_path, by_path, ended, monkeypatch,
):
    """By path, a file something still holds, which Windows refuses to
    remove (``PermissionError``), stays, and so does the folder that holds
    it, counted once among what could not be removed, for the next start;
    the start goes on and removes the other folders. Where an open file can
    be removed, its removal is refused as Windows refuses it."""
    data, scratch = _scratch(tmp_path)
    holding = _spill_folder(scratch, ended, "1")
    held = holding / SPILLED
    _spill_folder(scratch, ended, "2")
    said = []

    with open(held, "rb"):
        if os.name != "nt":
            remove = os.unlink

            def refused(path, *args, **kwargs):
                if os.fspath(path) == os.fspath(held):
                    raise PermissionError(errno.EACCES, "the file is held by another process", os.fspath(path))
                return remove(path, *args, **kwargs)

            monkeypatch.setattr(os, "unlink", refused)
        account_folders.remove_spill_leftovers(data, say=said.append)

    assert (os.listdir(scratch), os.listdir(holding)) == ([holding.name], [SPILLED])
    assert said == [
        _removed_line(scratch, 1),
        f"1 thing(s) in {scratch} could not be read or removed while the folders processes that ended left were "
        "removed; the next start tries again",
    ]
