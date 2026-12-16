"""The module that reaches the folders node code writes
(``isolation/exec_folders.py``): each operation walks by descriptor from its
base and follows no link, opens only a regular file of the folder's account
or of one name, and never waits on a named pipe; where Python has no
descriptor-relative calls, each works by path."""

from __future__ import annotations

import contextlib
import errno
import io
import os
import re
import stat
import threading
import time

import pytest

from utk_curio.backend.tests._support.folder_links import (
    Pulled,
    cannot_list,
    cannot_look_up,
    cannot_open,
    cannot_remove,
    unreadable,
)
from utk_curio.sandbox.isolation import exec_folders

from .test_isolation_staging import _on_a_thread

#: A uid no account has.
NOBODY = 4242424

#: What every file of the test folder a link leads to holds.
CANARY = b"canary"

CANARY_FILE = ("canary", "a", "b", "f.txt")


def _snapshot(folder):
    """Every entry under *folder*, with its kind, mode, owner, names and
    bytes, read without following a link."""
    found = {}
    for root, dirs, files in os.walk(folder):
        for name in dirs + files:
            path = os.path.join(root, name)
            status = os.lstat(path)
            data = None
            if stat.S_ISREG(status.st_mode):
                with open(path, "rb") as handle:
                    data = handle.read()
            found[os.path.relpath(path, folder)] = (
                stat.S_IFMT(status.st_mode), stat.S_IMODE(status.st_mode), status.st_uid, status.st_nlink, data,
            )
    return found


def _bytes_under(folder):
    """What every regular file under *folder* holds, read without following
    a link."""
    return [entry[4] for entry in _snapshot(folder).values() if entry[4] is not None]


@pytest.fixture()
def tree(tmp_path):
    """A base holding ``a/b/f.txt``, a test folder holding the same with
    other bytes, a source folder holding one file, and a file in a folder
    of the server's own."""
    for root, data in (("base", "kept"), ("canary", CANARY.decode())):
        (tmp_path / root / "a" / "b").mkdir(parents=True)
        (tmp_path / root / "a" / "b" / "f.txt").write_text(data, encoding="utf-8")
    (tmp_path / "source").mkdir()
    (tmp_path / "source" / "s.txt").write_text("source", encoding="utf-8")
    (tmp_path / "server.txt").write_text("server", encoding="utf-8")
    return tmp_path


def _link(tree, where, to):
    """The entry *where* of *tree* made a link to *to*: a folder there is
    moved aside first, a file removed."""
    path, target = tree.joinpath(*where), tree.joinpath(*to)
    if path.is_dir() and not path.is_symlink():
        os.rename(path, tree / ("moved-" + "-".join(where)))
    elif os.path.lexists(path):
        os.unlink(path)
    os.symlink(target, path)


def _in_b(call):
    def run(tree):
        with exec_folders.open_base(tree / "base") as base, base.reach(["a", "b"]) as folder:
            call(folder, tree)
    return run


def _make_a_folder(tree):
    with exec_folders.open_base(tree / "base") as base, base.reach(["a", "b", "new"], create=True):
        pass


def _link_in(folder, tree):
    with exec_folders.open_base(tree / "source") as source:
        folder.link_in(source, "s.txt", "s.txt")


def _link_a_tree_in(folder, tree):
    with exec_folders.open_base(tree / "source") as source:
        folder.link_tree_in(source, "tree")


OPERATIONS = {
    "make-a-folder": _make_a_folder,
    "open-a-file": _in_b(lambda folder, _tree: os.close(folder.open_fd("f.txt"))),
    "create-a-file": _in_b(lambda folder, _tree: os.close(folder.create("g.txt"))),
    "copy-in": _in_b(lambda folder, _tree: folder.copy_in(io.BytesIO(b"copied"), "h.txt")),
    "link-in": _in_b(_link_in),
    "link-a-tree-in": _in_b(_link_a_tree_in),
    "move-in": _in_b(lambda folder, tree: folder.move_in(tree / "server.txt", "m.txt")),
}

#: Where each operation's own entry is made a link, what it leads to, and
#: what the operation raises: None where it replaces or leaves out the link.
ENTRY = {
    "make-a-folder": (("base", "a", "b", "new"), ("canary", "a"), exec_folders.LinkRefused),
    "open-a-file": (("base", "a", "b", "f.txt"), CANARY_FILE, exec_folders.NotARegularFile),
    "create-a-file": (("base", "a", "b", "g.txt"), CANARY_FILE, FileExistsError),
    "copy-in": (("base", "a", "b", "h.txt.part"), CANARY_FILE, None),
    "link-in": (("source", "s.txt"), CANARY_FILE, exec_folders.NotARegularFile),
    "link-a-tree-in": (("source", "inner"), ("canary", "a"), None),
    "move-in": (("server.txt",), CANARY_FILE, exec_folders.NotARegularFile),
}

#: The folders on every operation's way, made links, and what they lead to.
WAY = {"a": (("base", "a"), ("canary", "a")), "b": (("base", "a", "b"), ("canary", "a", "b"))}


@pytest.mark.parametrize("level", ["a", "b", "entry"])
@pytest.mark.parametrize("operation", list(OPERATIONS))
def test_every_operation_refuses_a_link_at_every_level(tree, operation, level):
    """A link at a folder on an operation's way is refused; a link where the
    entry it works on belongs is refused, or replaced or left out, never
    followed; and what a link leads to is left as it was."""
    if level == "entry":
        where, to, refused = ENTRY[operation]
    else:
        (where, to), refused = WAY[level], exec_folders.LinkRefused
    _link(tree, where, to)
    before = _snapshot(tree / "canary")

    if refused is None:
        OPERATIONS[operation](tree)
    else:
        with pytest.raises(refused):
            OPERATIONS[operation](tree)

    assert _snapshot(tree / "canary") == before
    assert CANARY not in _bytes_under(tree / "base")


@pytest.mark.parametrize("level", ["a", "b", "entry"])
@pytest.mark.parametrize("operation", ["remove", "take"])
def test_a_removal_or_a_take_of_a_link_leaves_what_it_leads_to(tree, operation, level):
    """Removing or taking a link, or a folder that holds one, takes the link
    away and leaves what it leads to as it was."""
    where, to = WAY[level] if level != "entry" else (("base", "a", "b", "f.txt"), CANARY_FILE)
    _link(tree, where, to)
    before = _snapshot(tree / "canary")

    with exec_folders.open_base(tree / "base") as base:
        getattr(base, operation)("a")

    assert _snapshot(tree / "canary") == before
    assert not os.path.lexists(tree.joinpath(*where))


def test_a_fifo_is_neither_opened_nor_waited_on(tree):
    """A named pipe where a file or a folder is asked for is refused at
    once, with nothing read from it or waited on, and a removal of the
    folder that holds one ends."""
    pipe = tree / "base" / "a" / "b" / "pipe"
    os.mkfifo(pipe)

    def ask():
        refused = []
        with exec_folders.open_base(tree / "base") as base, base.reach(["a", "b"]) as folder:
            calls = (
                lambda: folder.open_fd("pipe"),
                lambda: folder.open_file("pipe"),
                lambda: folder.child("pipe"),
                lambda: folder.link_in(folder, "pipe", "second"),
                lambda: folder.move_in(pipe, "moved"),
            )
            for call in calls:
                try:
                    call()
                except (exec_folders.NotARegularFile, exec_folders.LinkRefused) as error:
                    refused.append(type(error).__name__)
        return refused

    outcome, opened = _on_a_thread(ask, str(pipe), seconds=10.0)

    assert outcome == {"returned": ["NotARegularFile", "NotARegularFile", "LinkRefused", "NotARegularFile",
                                    "NotARegularFile"]}
    assert not opened

    def remove():
        with exec_folders.open_base(tree / "base") as base:
            base.remove("a")

    outcome, opened = _on_a_thread(remove, str(pipe), seconds=10.0)

    assert outcome == {"returned": None}
    assert not opened
    assert not os.path.lexists(tree / "base" / "a")


def _status(*, uid=0, gid=0, mode=0o755):
    return os.stat_result((stat.S_IFDIR | mode, 0, 0, 2, uid, gid, 0, 0, 0, 0))


@pytest.mark.parametrize("status,next_owner,closed", [
    (_status(), None, True),
    (_status(uid=NOBODY), None, False),
    (_status(gid=77, mode=0o775), None, False),
    (_status(gid=78, mode=0o775), None, True),
    (_status(mode=0o777), 0, False),
    (_status(mode=0o1777), 0, True),
    (_status(mode=0o1777), NOBODY, False),
    (_status(mode=0o1777), None, False),
], ids=["closed", "the-accounts", "its-groups", "another-group", "every-account", "sticky", "sticky-its-entry",
        "sticky-at-the-end"])
def test_the_anchor_and_its_way_must_be_closed_to_the_execution_account(status, next_owner, closed):
    """A folder is closed to the account when it is not the account's, no
    group of the account's may write it, and every account may write it only
    when it is sticky and the entry the way takes next in it is not the
    account's; the folder a way ends at may never be written by every
    account."""
    assert (exec_folders.why_open_to(status, NOBODY, {77}, next_owner=next_owner) is None) is closed


def test_a_walk_to_a_base_checks_every_folder_on_its_way(tmp_path, monkeypatch):
    """Walked for an execution account, a base opens when every folder on
    its way is closed to that account; one of the account's on the way is
    refused, the message naming it and why, and the sandbox's start finds
    it too. The system's ``fs.protected_hardlinks`` reads 1 here, so the
    start finds nothing else."""
    monkeypatch.setattr(exec_folders, "protected_hardlinks", lambda: 1, raising=False)
    mine = os.stat(tmp_path).st_uid
    previous = os.umask(0o022)
    try:
        with exec_folders.open_base(tmp_path, account=NOBODY):
            pass
        assert exec_folders.anchor_findings(tmp_path / "data", NOBODY) == []
        with pytest.raises(exec_folders.LinkRefused) as refused:
            exec_folders.open_base(tmp_path, account=mine)
        findings = exec_folders.anchor_findings(tmp_path / "data", mine)
    finally:
        os.umask(previous)

    named = re.match(r"the folder (/\S*) (is owned|can be written)", refused.value.strerror)
    assert named, refused.value.strerror
    assert "execution account" in refused.value.strerror
    way = os.path.realpath(tmp_path)
    assert way == named.group(1) or way.startswith(named.group(1).rstrip("/") + "/")
    assert len(findings) == 1 and named.group(1) in findings[0]


def test_isolated_runs_need_protected_hardlinks(tmp_path, monkeypatch):
    """The sandbox's start finds a system whose ``fs.protected_hardlinks``
    is 0, read through one function of the module, in words that say how
    to set it and keep it, and nothing where it is 1 or cannot be read. That
    function reads the setting's file."""
    read = getattr(exec_folders, "protected_hardlinks", None)
    found = {}
    previous = os.umask(0o022)
    try:
        for value in (1, None, 0):
            monkeypatch.setattr(exec_folders, "protected_hardlinks", lambda value=value: value, raising=False)
            found[value] = exec_folders.anchor_findings(tmp_path / "data", NOBODY)
    finally:
        os.umask(previous)

    assert len(found[0]) == 1 and "fs.protected_hardlinks" in found[0][0], found
    assert found[0] == [
        "fs.protected_hardlinks is 0 on this system: isolated runs need it at 1 (on the host: "
        "sysctl -w fs.protected_hardlinks=1, and a file in /etc/sysctl.d to keep it)."
    ], found
    assert (found[1], found[None]) == ([], []), found
    setting = tmp_path / "protected_hardlinks"
    setting.write_text("0\n", encoding="utf-8")
    monkeypatch.setattr(exec_folders, "PROTECTED_HARDLINKS", str(setting), raising=False)
    assert read is not None and read() == 0
    setting.write_text("1\n", encoding="utf-8")
    assert read() == 1


def test_a_walk_stays_on_the_anchors_filesystem(tree, monkeypatch):
    """A folder that is on another filesystem than its base is refused."""
    other = os.stat(tree / "base" / "a").st_ino
    real_fstat = os.fstat

    def another_device(fd):
        status = real_fstat(fd)
        if status.st_ino != other:
            return status
        fields = list(status)
        fields[stat.ST_DEV] = status.st_dev + 1
        return os.stat_result(fields)

    with exec_folders.open_base(tree / "base") as base:
        monkeypatch.setattr(exec_folders.os, "fstat", another_device)
        with pytest.raises(exec_folders.LinkRefused, match="another filesystem"):
            base.child("a")


def test_a_hard_link_to_a_file_the_account_does_not_own_is_refused(tree):
    """A file of several names opens only when it is the account's, or a
    fixed copy every account may read
    (:func:`test_a_fixed_copy_with_several_names_is_opened`): one that not
    every account may read is refused. A file of one name opens whoever's it
    is."""
    folder_path = tree / "base" / "a" / "b"
    os.chmod(tree / "source" / "s.txt", 0o600)
    os.link(tree / "source" / "s.txt", folder_path / "second.txt")
    with exec_folders.open_base(folder_path) as folder:
        folder.account = NOBODY
        with pytest.raises(exec_folders.NotARegularFile):
            os.close(folder.open_fd("second.txt"))
        os.close(folder.open_fd("f.txt"))
        folder.account = os.stat(folder_path / "second.txt").st_uid
        os.close(folder.open_fd("second.txt"))


def test_a_fixed_copy_with_several_names_is_opened(tree):
    """A file of several names that is this process's own, that every
    account may read and only this process may write, a fixed copy, opens
    for any account; one its group may write, or that not every account may
    read, does not."""
    second = tree / "base" / "a" / "b" / "second.txt"
    os.link(tree / "source" / "s.txt", second)
    found = {}
    for mode in (0o644, 0o664, 0o600):
        os.chmod(second, mode)
        with exec_folders.open_base(second.parent) as folder:
            folder.account = NOBODY
            try:
                with folder.open_file(second.name) as handle:
                    found[mode] = handle.read()
            except exec_folders.NotARegularFile:
                found[mode] = None

    assert found[0o644] == b"source", "a fixed copy of several names was not opened"
    assert (found[0o664], found[0o600]) == (None, None), found


def test_the_module_only_reads_a_fixed_copy_or_takes_a_name_of_it_away(tree):
    """Where a fixed copy has names in a folder of the account's, a take
    removes its name there, a copy or a new file in place of a name of it
    leaves it as it was, and a second name of it is the same file: no call
    of the module writes, truncates, chmods or chowns it. A file of several
    names its group may write, or that not every account may read, is not
    opened."""
    fixed = tree / "source" / "s.txt"
    os.chmod(fixed, 0o644)
    folder_path = tree / "base" / "a" / "b"
    for name in ("taken.txt", "copied.txt", "made.txt", "linked.txt"):
        os.link(fixed, folder_path / name)
    before = os.lstat(fixed)

    with exec_folders.open_base(folder_path) as folder:
        folder.account, folder.owner = NOBODY, NOBODY
        folder.take("taken.txt")
        folder.copy_in(io.BytesIO(b"copied"), "copied.txt")
        with pytest.raises(FileExistsError):
            os.close(folder.create("made.txt"))
        with contextlib.suppress(exec_folders.NotARegularFile):  # not opened: no second name made
            folder.link_in(folder, "linked.txt", "again.txt")

    after = os.lstat(fixed)
    assert fixed.read_bytes() == b"source"
    assert (after.st_uid, after.st_gid, stat.S_IMODE(after.st_mode)) == (before.st_uid, before.st_gid, 0o644)
    assert not os.path.lexists(folder_path / "taken.txt")
    assert (folder_path / "copied.txt").read_bytes() == b"copied"
    for mode in (0o664, 0o600):
        os.chmod(fixed, mode)
        with exec_folders.open_base(folder_path) as folder:
            folder.account = NOBODY
            with pytest.raises(exec_folders.NotARegularFile):
                os.close(folder.open_fd("made.txt"))


def test_a_fixed_copy_of_several_names_is_not_moved_in(tree):
    """A move hands what it moves to the folder's account first: a fixed
    copy of several names is refused, and its other name keeps its owner,
    its mode and its place."""
    moved = tree / "server.txt"
    os.chmod(moved, 0o644)
    other = tree / "source" / "other.txt"
    os.link(moved, other)
    before = os.lstat(other)
    refused = False

    with exec_folders.open_base(tree / "base") as base, base.reach(["a", "b"]) as folder:
        folder.owner = NOBODY
        try:
            folder.move_in(moved, "m.txt")
        except exec_folders.NotARegularFile:
            refused = True

    after = os.lstat(other)
    assert refused, "a fixed copy of several names was moved in"
    assert (after.st_uid, stat.S_IMODE(after.st_mode), after.st_nlink) == (before.st_uid, 0o644, 2)
    assert not os.path.lexists(tree / "base" / "a" / "b" / "m.txt")


@pytest.mark.parametrize("mode", [0o600, 0o664], ids=["read-by-none", "written-by-its-group"])
def test_a_file_of_several_names_is_not_moved_in(tree, mode):
    """A file of several names that is no fixed copy is refused by a move
    too, whoever's it is, and its other name keeps its owner, its mode and
    its place."""
    moved = tree / "server.txt"
    os.chmod(moved, mode)
    other = tree / "source" / "other.txt"
    os.link(moved, other)
    before = os.lstat(other)
    refused = False

    with exec_folders.open_base(tree / "base") as base, base.reach(["a", "b"]) as folder:
        folder.owner = NOBODY
        try:
            folder.move_in(moved, "m.txt")
        except exec_folders.NotARegularFile:
            refused = True

    after = os.lstat(other)
    assert refused, "a file of several names was moved in"
    assert (after.st_uid, stat.S_IMODE(after.st_mode), after.st_nlink) == (before.st_uid, mode, 2)
    assert not os.path.lexists(tree / "base" / "a" / "b" / "m.txt")


def test_a_base_made_with_the_folders_above_it_makes_each_0755(tmp_path):
    """A base made where the folders above it are not there yet makes each
    of them, and the base, readable by every account and written by this
    process alone, under the creation mask 000 too."""
    previous = os.umask(0)
    try:
        exec_folders.open_base(tmp_path / "a" / "b" / "c", create=True).close()
    finally:
        os.umask(previous)

    made = [tmp_path / "a", tmp_path / "a" / "b", tmp_path / "a" / "b" / "c"]
    assert [oct(stat.S_IMODE(os.lstat(folder).st_mode)) for folder in made] == [oct(0o755)] * 3


def test_isolation_off_runs_the_same_functions(tree, monkeypatch):
    """With node code not confined the same functions run, with no owner
    checked on the way, and refuse a link the same way."""
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    assert exec_folders.confined_uid() is None
    (tree / "base" / "a" / "c").symlink_to(tree / "canary" / "a")
    with exec_folders.open_base(tree / "base", account=exec_folders.confined_uid()) as base:
        with base.reach(["a", "b", "new"], create=True) as made:
            os.close(made.create("x.txt"))
        with pytest.raises(exec_folders.LinkRefused):
            base.reach(["a", "c", "b"])
    assert (tree / "base" / "a" / "b" / "new" / "x.txt").is_file()
    assert sorted(os.listdir(tree / "canary" / "a" / "b")) == ["f.txt"]


@pytest.mark.parametrize("mask", [0o000, 0o077], ids=["umask-000", "umask-077"])
def test_a_folder_made_with_no_mode_is_0755_whatever_the_creation_mask(tmp_path, mask):
    """A folder the module makes with no mode given, a base or a folder in
    one, is ``0755`` whatever the creation mask."""
    previous = os.umask(mask)
    try:
        with exec_folders.open_base(tmp_path / "made", create=True) as base, base.child("new", create=True):
            pass
    finally:
        os.umask(previous)

    assert stat.S_IMODE(os.stat(tmp_path / "made").st_mode) == 0o755
    assert stat.S_IMODE(os.stat(tmp_path / "made" / "new").st_mode) == 0o755


@pytest.mark.parametrize("mask", [0o000, 0o277], ids=["umask-000", "umask-277"])
def test_a_new_folder_for_a_run_is_0700_whatever_the_creation_mask(tmp_path, mask):
    """A new folder for a run, its scratch folder, Node's home or pip's
    folder, is ``0700`` whatever the creation mask, so the account it is
    made for can write in it."""
    previous = os.umask(mask)
    try:
        folder, path = exec_folders.new_folder(tmp_path / "base", "run-")
        folder.close()
    finally:
        os.umask(previous)

    assert stat.S_IMODE(os.stat(path).st_mode) == 0o700


def test_a_folder_made_for_an_account_gets_its_mode_before_it_is_handed_over(tmp_path, monkeypatch):
    """A folder the module makes and hands to an account is given its mode
    while it is still this process's, then handed over, so setting the mode
    needs no right over a folder this process does not own."""
    owners = {}
    real_fchmod = os.fchmod

    def hand_over(fd, uid, _gid):
        status = os.fstat(fd)
        owners[status.st_dev, status.st_ino] = uid

    def set_mode(fd, mode):
        status = os.fstat(fd)
        if owners.get((status.st_dev, status.st_ino), os.geteuid()) != os.geteuid():
            raise PermissionError(errno.EPERM, "Operation not permitted")
        real_fchmod(fd, mode)

    monkeypatch.setattr(os, "fchown", hand_over)
    monkeypatch.setattr(os, "fchmod", set_mode)
    with exec_folders.open_base(tmp_path) as base:
        base.account = NOBODY
        with base.child("work", create=True, mode=0o700, owner=NOBODY):
            pass

    made = os.stat(tmp_path / "work")
    assert stat.S_IMODE(made.st_mode) == 0o700
    assert owners == {(made.st_dev, made.st_ino): NOBODY}


def test_a_work_folder_at_its_mode_is_not_given_it_again(tmp_path, monkeypatch):
    """A run's work folder that is ``0700`` already is not given its mode
    again, which would need a right over a folder this process does not
    own; one at another mode that cannot be given it fails the run, naming
    the folder, where node code runs confined."""
    scratch = tmp_path / "exec-scratch"
    work = scratch / "users" / "7"
    work.mkdir(parents=True)
    for folder, mode in ((scratch, 0o711), (scratch / "users", 0o711), (work, 0o700)):
        os.chmod(folder, mode)

    def refused(_fd, _mode):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(exec_folders, "confined_uid", lambda: NOBODY)
    monkeypatch.setattr(os, "fchmod", refused)

    assert exec_folders.prepare_account(work) == str(work)
    os.chmod(work, 0o755)
    with pytest.raises(OSError, match=re.escape(f"cannot set the mode of {work}")):
        exec_folders.prepare_account(work)


@pytest.mark.parametrize("ends", ["it-returns", "it-raises"])
def test_a_preparation_keeps_no_lock_of_its_account_once_it_ends(tmp_path, monkeypatch, ends):
    """A run's preparation of an account's folders holds the account's lock
    while it lays them out, and once it ends, by its return or by a raise,
    the sandbox keeps nothing of that lock for the account."""
    scratch = exec_folders.prepare_holders(tmp_path / "curio" / "data")
    work = os.path.join(scratch, "users", "75")
    laid_out = exec_folders.users_folder
    held = []

    def users_folder(*args, **kwargs):
        held.append("75" in exec_folders._PREPARING)
        if ends == "it-raises":
            raise OSError(errno.EIO, "Input/output error")
        return laid_out(*args, **kwargs)

    monkeypatch.setattr(exec_folders, "users_folder", users_folder)

    if ends == "it-raises":
        with pytest.raises(OSError, match="Input/output error"):
            exec_folders.prepare_account(work)
    else:
        assert exec_folders.prepare_account(work) == work

    assert held == [True], "the preparation did not hold its account's lock while it laid out the folders"
    assert "75" not in exec_folders._PREPARING, "the account's lock is kept after its preparation ended"


def test_a_third_preparation_of_an_account_waits_while_the_second_lays_out_its_folders(tmp_path, monkeypatch):
    """Three preparations of one account's folders: the second waits while
    the first lays them out, and the third, which comes once the first has
    ended, waits while the second lays them out, so no two lay them out at
    once. The account's entry stays while one of them is under way, and goes
    once the last has ended."""
    scratch = exec_folders.prepare_holders(tmp_path / "curio" / "data")
    work = os.path.join(scratch, "users", "76")
    laid_out = exec_folders.users_folder
    names = ("first", "second", "third")
    inside = {name: threading.Event() for name in names}
    go_on = {name: threading.Event() for name in names}
    who = threading.local()
    ended = {}
    wait, pause = 15.0, 0.5

    def users_folder(*args, **kwargs):
        inside[who.name].set()
        go_on[who.name].wait(wait)
        return laid_out(*args, **kwargs)

    def prepare(name):
        who.name = name
        try:
            ended[name] = exec_folders.prepare_account(work)
        except Exception as error:  # noqa: BLE001 - the test reports it
            ended[name] = error

    def two_under_way():
        entry = exec_folders._PREPARING.get("76")
        return entry is not None and entry[1] == 2

    def until(check):
        end = time.monotonic() + wait
        while not check() and time.monotonic() < end:
            time.sleep(0.01)
        return check()

    monkeypatch.setattr(exec_folders, "users_folder", users_folder)
    threads = {name: threading.Thread(target=prepare, args=(name,), daemon=True) for name in names}
    try:
        threads["first"].start()
        assert inside["first"].wait(wait), f"the first preparation never laid out the folders: {ended}"
        threads["second"].start()
        assert until(two_under_way), "the second preparation never came to wait for the account's lock"
        assert not inside["second"].wait(pause), "the second preparation laid out the folders while the first did"

        go_on["first"].set()
        threads["first"].join(wait)
        assert not threads["first"].is_alive(), "the first preparation has not ended"
        assert inside["second"].wait(wait), f"the second preparation never laid out the folders: {ended}"
        threads["third"].start()
        assert until(lambda: two_under_way() or inside["third"].is_set()), (
            "the third preparation never came to the account's lock"
        )
        assert not inside["third"].wait(pause), "the third preparation laid out the folders while the second did"
        assert "76" in exec_folders._PREPARING, "the account's entry went while its second preparation was under way"

        go_on["second"].set()
        assert inside["third"].wait(wait), f"the third preparation never laid out the folders: {ended}"
        go_on["third"].set()
    finally:
        for name in names:
            go_on[name].set()
        for thread in threads.values():
            if thread.ident is not None:
                thread.join(wait)

    assert ended == {name: work for name in names}, ended
    assert "76" not in exec_folders._PREPARING, "the account's lock is kept after its last preparation ended"


def test_a_take_removes_a_file_of_several_names_whoever_its_owner(tree):
    """A take makes a file of one name this process's own, with no write
    for group or others, and removes a file of several names, this
    process's own too, leaving its other name as it was."""
    folder = tree / "base" / "a" / "b"
    other = tree / "source" / "other.txt"
    os.link(folder / "f.txt", other)
    (folder / "g.txt").write_text("one name", encoding="utf-8")
    os.chmod(folder / "g.txt", 0o666)
    before = os.lstat(other)

    with exec_folders.open_base(tree / "base") as base:
        base.take("a")

    assert sorted(os.listdir(folder)) == ["g.txt"]
    assert stat.S_IMODE(os.lstat(folder / "g.txt").st_mode) == 0o644
    after = os.lstat(other)
    assert (after.st_uid, stat.S_IMODE(after.st_mode), after.st_nlink) == (
        before.st_uid, stat.S_IMODE(before.st_mode), 1,
    )
    assert other.read_text(encoding="utf-8") == "kept"


def test_a_folder_on_the_way_that_cannot_be_opened_is_named_in_full(tmp_path, monkeypatch):
    """A folder on the way to a base that cannot be opened raises an error
    that names it by its whole path, which the sandbox's start then names."""
    real_open = os.open
    way = os.path.realpath(tmp_path)

    def refused(path, flags, *args, dir_fd=None, **kwargs):
        if dir_fd is not None and path == os.path.basename(way):
            raise PermissionError(errno.EACCES, "Permission denied", path)
        return real_open(path, flags, *args, dir_fd=dir_fd, **kwargs)

    monkeypatch.setattr(os, "open", refused)
    with pytest.raises(PermissionError) as raised:
        exec_folders.open_base(tmp_path, account=NOBODY)

    assert raised.value.filename == way


# -- where Python has no descriptor-relative calls ----------------------------


def _held(path) -> bool:
    """Whether this process holds a descriptor of the file *path*."""
    wanted = os.stat(path)
    listing = "/proc/self/fd" if os.path.isdir("/proc/self/fd") else "/dev/fd"
    for name in os.listdir(listing):
        try:
            status = os.fstat(int(name))
        except (OSError, ValueError):
            continue  # closed since it was listed
        if stat.S_ISREG(status.st_mode) and (status.st_dev, status.st_ino) == (wanted.st_dev, wanted.st_ino):
            return True
    return False


def _replace_as_windows(monkeypatch):
    """``os.replace`` by path as Windows does it: a file this process holds
    open is not renamed."""
    real = os.replace

    def replace(source, target, *args, **kwargs):
        if "src_dir_fd" not in kwargs and os.path.isfile(source) and _held(source):
            raise PermissionError(errno.EACCES, "the file is open in this process", os.fspath(source))
        return real(source, target, *args, **kwargs)

    monkeypatch.setattr(os, "replace", replace)


def _same_file(first, second) -> bool:
    one, other = os.stat(first), os.stat(second)
    return (one.st_dev, one.st_ino) == (other.st_dev, other.st_ino)


def _made_by_path(folder, tree):
    with folder.child("new", create=True) as made:
        assert made.fd is None
    assert (tree / "base" / "a" / "b" / "new").is_dir()


def _opened(folder, _tree):
    with folder.open_file("f.txt") as handle:
        assert handle.read() == b"kept"
    fd = folder.open_fd("f.txt")
    try:
        assert os.read(fd, 4) == b"kept"
    finally:
        os.close(fd)


def _created(folder, tree):
    with os.fdopen(folder.create("g.txt"), "wb") as handle:
        handle.write(b"made")
    assert folder.stat_entry("g.txt").st_size == 4
    assert folder.stat_entry("missing") is None
    folder.rename_entry("g.txt", folder, "g2.txt")
    assert (tree / "base" / "a" / "b" / "g2.txt").read_bytes() == b"made"
    assert [entry.name for entry in folder.entries()] == ["f.txt", "g2.txt"]


def _copied_in(folder, tree):
    folder.copy_in(io.BytesIO(b"copied"), "h.txt")
    assert (tree / "base" / "a" / "b" / "h.txt").read_bytes() == b"copied"
    assert not os.path.lexists(tree / "base" / "a" / "b" / "h.txt.part")


def _linked_in(folder, tree):
    with exec_folders.open_base(tree / "source") as source:
        folder.link_in(source, "s.txt", "s.txt")
        assert folder.link_tree_in(source, "tree")
    assert _same_file(tree / "base" / "a" / "b" / "s.txt", tree / "source" / "s.txt")
    assert _same_file(tree / "base" / "a" / "b" / "tree" / "s.txt", tree / "source" / "s.txt")


def _moved_in(folder, tree):
    folder.move_in(tree / "server.txt", "m.txt")
    assert (tree / "base" / "a" / "b" / "m.txt").read_bytes() == b"server"
    assert not os.path.lexists(tree / "server.txt")


def _removed(folder, tree):
    folder.remove("f.txt")
    assert not os.path.lexists(tree / "base" / "a" / "b" / "f.txt")
    with exec_folders.open_base(tree / "base") as base:
        base.take("a")
        base.remove("a")
    assert not os.path.lexists(tree / "base" / "a")


def _bases(_folder, tree):
    scratch = exec_folders.prepare_holders(tree / "curio" / "data")
    assert os.path.isdir(scratch)
    assert os.path.isdir(exec_folders.prepare_account(os.path.join(scratch, "users", "7")))
    pips, path = exec_folders.new_folder(scratch, "pip-")
    with pips:
        with open(os.path.join(path, "lib.py"), "w", encoding="utf-8") as handle:
            handle.write("lib")
        assert exec_folders.take_tree(pips, tree / "libraries") == []
    assert (tree / "libraries" / "lib.py").read_text(encoding="utf-8") == "lib"


#: Each operation's plain case, in ``base/a/b`` opened by path.
BY_PATH = {
    "make-a-folder": _made_by_path,
    "open-a-file": _opened,
    "create-stat-rename-list": _created,
    "copy-in": _copied_in,
    "link-in": _linked_in,
    "move-in": _moved_in,
    "remove-and-take": _removed,
    "bases": _bases,
}


@pytest.mark.parametrize("operation", list(BY_PATH))
def test_every_operation_works_by_path_where_there_are_no_descriptor_calls(tree, monkeypatch, operation):
    """Where Python has no descriptor-relative calls, as on Windows, each
    operation works by path: a second name is made where the folders allow
    one, and a file is renamed with no descriptor of it open, as Windows
    does not rename a file this process holds open."""
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setattr(exec_folders, "BY_DESCRIPTOR", False)
    _replace_as_windows(monkeypatch)

    with exec_folders.open_base(tree / "base") as base, base.reach(["a", "b"]) as folder:
        assert (base.fd, folder.fd) == (None, None)
        BY_PATH[operation](folder, tree)


# -- what a folder holds, and the folders and paths made for runs -------------


def test_the_folders_in_a_folder_are_listed_and_a_link_is_not(tree):
    """The folders in a folder are listed by name: a link to a folder, a
    file and a named pipe are not, and nothing is opened or waited on. A
    folder that is not there, a file, and a folder whose way is open to the
    execution account asked for list none."""
    base = tree / "base"
    (base / "c").mkdir()
    (base / "to-folder").symlink_to(tree / "canary", target_is_directory=True)
    (base / "file.txt").write_text("file", encoding="utf-8")
    os.mkfifo(base / "pipe")

    outcome, opened = _on_a_thread(lambda: exec_folders.folders_in(base), str(base / "pipe"), seconds=10.0)

    assert outcome == {"returned": ["a", "c"]}
    assert not opened
    assert exec_folders.folders_in(tree / "not-there") == []
    assert exec_folders.folders_in(tree / "server.txt") == []
    assert exec_folders.folders_in(base, account=os.stat(base).st_uid) == []


def _walked(folder, **options):
    """``{names: kind}`` of what a walk of *folder* gives."""
    return {names: stat.S_IFMT(status.st_mode) for names, status in exec_folders.walk(folder, **options)}


def test_a_walk_gives_folders_and_regular_files_and_follows_no_link(tree):
    """A walk gives the folder itself, then each folder and regular file
    below it, read without following a link: a link to a folder or to a
    file and a named pipe are left out, with nothing of what a link leads
    to, and nothing is opened or waited on."""
    base = tree / "base"
    (base / "a" / "to-folder").symlink_to(tree / "canary", target_is_directory=True)
    (base / "a" / "to-file").symlink_to(tree.joinpath(*CANARY_FILE))
    os.mkfifo(base / "a" / "pipe")

    def walk():
        with exec_folders.open_base(base) as folder:
            return _walked(folder)

    outcome, opened = _on_a_thread(walk, str(base / "a" / "pipe"), seconds=10.0)

    assert outcome == {"returned": {
        (): stat.S_IFDIR, ("a",): stat.S_IFDIR, ("a", "b"): stat.S_IFDIR, ("a", "b", "f.txt"): stat.S_IFREG,
    }}
    assert not opened


def _replace_b_with_a_link(tree):
    """The folder ``base/a/b`` moved out of ``a`` and a link to the test
    folder's ``a/b`` put in its place, once."""
    if not os.path.islink(tree / "base" / "a" / "b"):
        os.rename(tree / "base" / "a" / "b", tree / "moved-b")
        os.symlink(tree / "canary" / "a" / "b", tree / "base" / "a" / "b", target_is_directory=True)


def test_a_walk_leaves_out_a_folder_replaced_by_a_link_after_it_was_listed(tree, monkeypatch):
    """A folder replaced by a link between the listing of the folder that
    holds it and the walk into it is left out, with what the link leads to."""
    listed = exec_folders.Folder.scan

    def scan(folder):
        for entry in listed(folder):
            if entry.name == "b":
                _replace_b_with_a_link(tree)
            yield entry

    monkeypatch.setattr(exec_folders.Folder, "scan", scan)
    with exec_folders.open_base(tree / "base") as folder:
        walked = _walked(folder)

    assert walked == {(): stat.S_IFDIR, ("a",): stat.S_IFDIR}


def test_a_walk_leaves_out_a_folder_replaced_by_a_link_after_its_status_was_read(tree, monkeypatch):
    """A folder replaced by a link between the read of its status, which
    says folder, and the walk's open of it is left out, with what the link
    leads to."""
    opened = exec_folders.Folder.child

    def child(folder, name, **options):
        if name == "b":
            _replace_b_with_a_link(tree)
        return opened(folder, name, **options)

    monkeypatch.setattr(exec_folders.Folder, "child", child)
    with exec_folders.open_base(tree / "base") as folder:
        walked = _walked(folder)

    assert walked == {(): stat.S_IFDIR, ("a",): stat.S_IFDIR}


def test_a_walk_gives_a_folders_status_as_it_opened_it(tree, monkeypatch):
    """A walk gives each folder's status from the folder it opened: a folder
    put in place of another between the listing and the open is given with
    its own status, never the one its name had when it was listed."""
    opened = exec_folders.Folder.child

    def child(folder, name, **options):
        if name == "b" and not os.path.lexists(tree / "moved-b"):
            os.rename(tree / "base" / "a" / "b", tree / "moved-b")
            (tree / "base" / "a" / "b").mkdir()
        return opened(folder, name, **options)

    monkeypatch.setattr(exec_folders.Folder, "child", child)
    with exec_folders.open_base(tree / "base") as folder:
        given = dict(exec_folders.walk(folder))
    put_in, moved = os.lstat(tree / "base" / "a" / "b"), os.lstat(tree / "moved-b")

    assert given[("a", "b")].st_ino == put_in.st_ino != moved.st_ino
    assert ("a", "b", "f.txt") not in given, "the walk read the folder it did not open"


def test_a_walk_ends_once_its_budget_is_spent(tree):
    """A walk counts each entry it looks at against its budget, which walks
    may share, and ends once the budget is spent."""
    budget = [2]
    with exec_folders.open_base(tree / "base") as folder:
        first = list(_walked(folder, budget=budget))
        second = list(_walked(folder, budget=budget))

    assert first == [(), ("a",), ("a", "b")]
    assert budget[0] < 0
    assert second == [()]


def _many_files(folder, count):
    """*folder* made, holding *count* empty files."""
    folder.mkdir()
    for index in range(count):
        (folder / f"f{index:04d}").write_bytes(b"")
    return folder


def test_a_walk_reads_at_most_one_entry_past_its_budget(tmp_path, monkeypatch):
    """A walk reads a folder one entry at a time and ends once its budget is
    spent: of a folder of many more files than its budget, it reads the
    entries its budget counts and one more, never the whole folder."""
    many = _many_files(tmp_path / "many", 200)
    read = Pulled(monkeypatch).names
    budget = [10]

    with exec_folders.open_base(many) as folder:
        walked = list(_walked(folder, budget=budget))

    assert len(read) <= 11, f"a walk with a budget of 10 read {len(read)} entries"
    assert len(walked) == 11, "the walk gives the folder and the ten files its budget counts"
    assert budget[0] < 0


def test_a_walk_with_a_spent_budget_lists_nothing(tmp_path, monkeypatch):
    """A walk whose budget is spent before it starts gives the folder
    itself and reads no entry of it."""
    many = _many_files(tmp_path / "many", 50)
    read = Pulled(monkeypatch).names

    with exec_folders.open_base(many) as folder:
        walked = list(_walked(folder, budget=[-1]))

    assert walked == [()]
    assert read == [], f"a walk with a spent budget read {len(read)} entries"


def test_a_folder_deeper_than_a_walk_goes_spends_the_budget_only_when_asked(tmp_path):
    """A walk opens no folder more than ``DEPTH`` folders below its base:
    such a folder is left out, with what is in it, and the walk's budget,
    which walks may share, is spent only by the entries read. Asked to
    (``too_deep_spends``), the walk spends its budget at the first such
    folder and ends, so its caller knows it did not read the whole."""
    base = tmp_path / "base"
    deepest = base.joinpath(*["d"] * (exec_folders.DEPTH + 2))
    deepest.mkdir(parents=True)
    (deepest / "f.txt").write_bytes(b"far")
    shared, spent = [1000], [1000]

    with exec_folders.open_base(base) as folder:
        left_out = _walked(folder, budget=shared)
        _walked(folder, budget=spent, too_deep_spends=True)

    assert max(len(names) for names in left_out) == exec_folders.DEPTH
    assert shared[0] >= 0, "a folder deeper than a walk goes spent a budget walks may share"
    assert spent[0] < 0, "a folder deeper than a walk goes left unspent a budget the walk was asked to spend"


#: What a walk of the test's base gives whole, by names and kind.
WALKED_WHOLE = {
    (): stat.S_IFDIR, ("a",): stat.S_IFDIR, ("a", "b"): stat.S_IFDIR, ("a", "b", "f.txt"): stat.S_IFREG,
}

#: Each entry a walk cannot read: its name, the call of it that raises and
#: its error, and, by descriptor and by path, the names the walk then leaves
#: out, what it counts unread, and whether it makes that call.
UNREADABLE = {
    "a-files-details-refused": ("f.txt", "stat", errno.EACCES, {
        "descriptor": ({("a", "b", "f.txt")}, 1, True), "path": ({("a", "b", "f.txt")}, 1, True),
    }),
    "a-files-kind-refused": ("f.txt", "is_file", errno.EACCES, {
        "descriptor": ({("a", "b", "f.txt")}, 1, True), "path": ({("a", "b", "f.txt")}, 1, True),
    }),
    "a-file-gone": ("f.txt", "stat", errno.ENOENT, {
        "descriptor": ({("a", "b", "f.txt")}, 0, True), "path": ({("a", "b", "f.txt")}, 0, True),
    }),
    "a-folders-details-refused": ("b", "stat", errno.EACCES, {
        "descriptor": (set(), 0, False), "path": ({("a", "b"), ("a", "b", "f.txt")}, 1, True),
    }),
}


@pytest.mark.parametrize("by", ["descriptor", "path"])
@pytest.mark.parametrize("case", list(UNREADABLE))
def test_a_walk_counts_an_entry_whose_details_it_cannot_read_as_unread(tree, monkeypatch, case, by):
    """A file of a folder a walk lists whose details or kind it cannot read,
    refused, is left out and counts one unread, by descriptor and by path;
    so does a folder whose details it cannot read, with what is in it, by
    path, as a walk by descriptor reads a folder's details from the folder
    it opened instead. A file gone since its folder was listed is left out
    and not counted unread."""
    name, refused, number, outcomes = UNREADABLE[case]
    if by == "path":
        monkeypatch.setenv("CURIO_ISOLATION", "off")
        monkeypatch.setattr(exec_folders, "BY_DESCRIPTOR", False)
    met = unreadable(monkeypatch, name, refused=refused, number=number)
    unread = [0]

    with exec_folders.open_base(tree / "base") as folder:
        assert (folder.fd is None) == (by == "path")
        walked = _walked(folder, unread=unread)

    left_out, counted, called = outcomes[by]
    assert (walked, unread, met) == (
        {names: kind for names, kind in WALKED_WHOLE.items() if names not in left_out}, [counted],
        [name] if called else [],
    )


def test_a_sweep_answers_gone_or_not_read_and_counts_what_it_could_not_read(tree, monkeypatch):
    """A sweep answers an open or a look-up of a name nothing has, and an
    open of a name no folder can have, as gone, and counts neither; an open
    of a link as not read, uncounted, as no walk takes one. Both answers
    read as false. A removal of an entry it cannot look up, refused, answers
    False, counted one, and leaves the entry; a listing refused as it starts
    gives nothing, counted one; an open out of open files answers not read,
    counted one; a walk of a folder whose own status it cannot read gives
    nothing, counted one."""
    base = tree / "base"
    (base / "a" / "to-folder").symlink_to(tree / "canary", target_is_directory=True)

    def no_folder_has_that_name():
        raise ValueError("no folder can have that name")

    sweep = exec_folders.Sweep()
    with exec_folders.open_base(base) as folder:
        gone = [
            sweep.opened(exec_folders.open_base, tree / "gone"),
            sweep.opened(no_folder_has_that_name),
            sweep.reached(folder, ["a", "gone"]),
            sweep.status(folder, "gone"),
        ]
        link = sweep.reached(folder, ["a", "to-folder"])
        assert (gone, link, sweep.unread) == ([exec_folders.GONE] * 4, exec_folders.NOT_READ, [0])
        assert not exec_folders.GONE and not exec_folders.NOT_READ

        cannot_look_up(monkeypatch, "f.txt")
        cannot_list(monkeypatch, "b", errno.EACCES)
        with folder.reach(["a", "b"]) as inner:
            removed = sweep.removed(inner, "f.txt")
            listed = list(sweep.listed(inner))
        assert (removed, listed, sweep.unread) == (False, [], [2])
        assert (base / "a" / "b" / "f.txt").read_text(encoding="utf-8") == "kept"

        cannot_open(monkeypatch, "b", errno.EMFILE)
        assert (sweep.reached(folder, ["a", "b"]), sweep.unread) == (exec_folders.NOT_READ, [3])

        real_fstat, held = os.fstat, folder.fd

        def fstat(fd):
            if fd == held:
                raise OSError(errno.EACCES, os.strerror(errno.EACCES))
            return real_fstat(fd)

        with monkeypatch.context() as patched:
            patched.setattr(os, "fstat", fstat)
            walked = list(sweep.walked(folder))
    assert (walked, sweep.unread) == ([], [4])


def test_a_sweeps_read_gives_a_files_bytes_and_counts_what_it_could_not_read(tree, monkeypatch):
    """A sweep's read of a regular file gives its bytes, read by descriptor;
    of a name nothing has, gone, uncounted. A link to a file, a named pipe,
    which it does not wait on, and a file whose open is refused each answer
    not read and count one, and no read gives the bytes a link leads to."""
    inner = tree / "base" / "a" / "b"
    (inner / "to-file").symlink_to(tree.joinpath(*CANARY_FILE))
    os.mkfifo(inner / "pipe")
    (inner / "refused.txt").write_text("refused", encoding="utf-8")
    real_open, met = os.open, []

    def refusing(path, flags, *args, **kwargs):
        if path == "refused.txt":
            met.append(path)
            raise OSError(errno.EACCES, os.strerror(errno.EACCES), path)
        return real_open(path, flags, *args, **kwargs)

    sweep = exec_folders.Sweep()
    with exec_folders.open_base(tree / "base") as folder, folder.reach(["a", "b"]) as found:
        kept, gone = sweep.read(found, "f.txt"), sweep.read(found, "gone")
        assert (kept, gone, sweep.unread) == (b"kept", exec_folders.GONE, [0])
        link, pipe = sweep.read(found, "to-file"), sweep.read(found, "pipe")
        assert (link, pipe, sweep.unread) == (exec_folders.NOT_READ, exec_folders.NOT_READ, [2])
        monkeypatch.setattr(os, "open", refusing)
        refused = sweep.read(found, "refused.txt")
    assert (refused, met, sweep.unread) == (exec_folders.NOT_READ, ["refused.txt"], [3])


def test_a_sweep_holds_a_file_and_gives_it_the_accounts_group_and_mode_counting_what_it_could_not(tree, monkeypatch):
    """A sweep holds a regular file open by descriptor; for a name nothing
    has it answers gone, uncounted, and for a link to a file or a named
    pipe, which it does not wait on, not read, counted one each. On the
    descriptor it holds, it leaves a file of another owner as it is,
    answering False, uncounted; gives a file of the account's the account's
    group and the mode asked, answering True; and answers False for a change
    refused, counted one, the file's mode as it was."""
    inner = tree / "base" / "a" / "b"
    (inner / "to-file").symlink_to(tree.joinpath(*CANARY_FILE))
    os.mkfifo(inner / "pipe")
    os.chmod(inner / "f.txt", 0o600)
    given = []
    monkeypatch.setattr(os, "fchown", lambda fd, owner, group: given.append((owner, group)))
    account = os.geteuid()

    def mode():
        return stat.S_IMODE(os.lstat(inner / "f.txt").st_mode)

    def refused(fd, wanted):
        raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))

    sweep = exec_folders.Sweep()
    with exec_folders.open_base(tree / "base") as folder, folder.reach(["a", "b"]) as found:
        gone, link, pipe = sweep.held(found, "gone"), sweep.held(found, "to-file"), sweep.held(found, "pipe")
        assert (gone, link, pipe, sweep.unread) == (
            exec_folders.GONE, exec_folders.NOT_READ, exec_folders.NOT_READ, [2],
        )
        with sweep.held(found, "f.txt") as held:
            assert held.read() == b"kept"
            assert (sweep.grouped(held.fileno(), NOBODY, 0o640), mode(), sweep.unread) == (False, 0o600, [2])
            assert (sweep.grouped(held.fileno(), account, 0o640), mode(), sweep.unread) == (True, 0o640, [2])
            assert set(given) <= {(-1, account)}, given
            monkeypatch.setattr(os, "fchmod", refused)
            assert sweep.grouped(held.fileno(), account, 0o600) is False
    assert (mode(), sweep.unread) == (0o640, [3])


def test_a_sweeps_removal_counts_what_stays_once_removed_or_names_it_in_stays(tree, monkeypatch):
    """A sweep's removal of a folder that holds a file it cannot remove,
    refused, removes the rest and leaves the folder holding that file: it
    answers False and counts one, as what it could not remove; given
    *stays*, a list, it puts the folder's name there instead and counts
    nothing. Once the file can be removed, the removal answers True and
    counts nothing."""
    (tree / "base" / "a" / "b" / "g.txt").write_text("goes", encoding="utf-8")
    sweep, stays = exec_folders.Sweep(), []

    with exec_folders.open_base(tree / "base") as folder:
        with monkeypatch.context() as refusing:
            met = cannot_remove(refusing, "f.txt")
            counted = sweep.removed(folder, "a")
            left = sorted(_snapshot(tree / "base"))
            named = sweep.removed(folder, "a", stays=stays)
        gone = sweep.removed(folder, "a")

    assert met, "the removal met no file it could not remove"
    assert (counted, left) == (False, ["a", os.path.join("a", "b"), os.path.join("a", "b", "f.txt")])
    assert (named, stays, gone, sweep.unread) == (False, ["a"], True, [1])
    assert os.listdir(tree / "base") == []


def test_a_folder_is_removed_one_entry_at_a_time_as_it_is_read(tmp_path, monkeypatch):
    """A folder's removal reads it one entry at a time and removes each entry
    as it reads it: the first goes once at most two of the many entries it
    holds were read, and every one goes, with the folder."""
    (tmp_path / "base").mkdir()
    many = _many_files(tmp_path / "base" / "many", 40)
    read = Pulled(monkeypatch).names
    read_at_first_unlink = []
    real_unlink = os.unlink

    def unlink(*args, **kwargs):
        if not read_at_first_unlink:
            read_at_first_unlink.append(len(read))
        return real_unlink(*args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    with exec_folders.open_base(tmp_path / "base") as base:
        base.remove("many")

    assert not os.path.lexists(many), "the removal left the folder"
    assert read_at_first_unlink and read_at_first_unlink[0] <= 2, (
        f"the first entry went once {read_at_first_unlink[:1]} of the 40 entries were read"
    )


def test_a_removal_reads_the_folder_again_for_an_entry_a_reading_skipped(tmp_path, monkeypatch):
    """A folder's removal reads it again once it is read through, until a
    reading removes nothing: an entry the first reading skips while the
    others go is removed by the next, and the folder goes."""
    (tmp_path / "base").mkdir()
    many = _many_files(tmp_path / "base" / "many", 10)
    listed = exec_folders.Folder.scan
    readings = []

    def scan(folder):
        readings.append(folder.path)
        for entry in listed(folder):
            if len(readings) == 1 and entry.name == "f0003":
                continue  # the first reading skips it
            yield entry

    monkeypatch.setattr(exec_folders.Folder, "scan", scan)
    with exec_folders.open_base(tmp_path / "base") as base:
        base.remove("many")

    assert not os.path.lexists(many), "the removal left an entry its first reading skipped"
    assert len(readings) >= 2


def test_a_removal_ends_once_a_reading_removes_nothing(tmp_path, monkeypatch):
    """What cannot be removed stays, with the folder that holds it, and the
    removal ends once a reading of that folder removes nothing: everything
    else goes."""
    (tmp_path / "base").mkdir()
    many = _many_files(tmp_path / "base" / "many", 5)
    real_unlink = os.unlink

    def unlink(path, *args, **kwargs):
        if os.fspath(path) == "f0002":
            raise PermissionError(errno.EPERM, "it stays")
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)

    def remove():
        with exec_folders.open_base(tmp_path / "base") as base:
            return base.remove("many")

    outcome = _on_a_thread(remove, str(tmp_path / "no-pipe"), seconds=10.0)[0]

    assert outcome == {"returned": False}, "the removal did not end, or said it removed the folder"
    assert sorted(os.listdir(many)) == ["f0002"]


def test_a_tree_is_linked_in_as_its_source_is_read(tmp_path, monkeypatch):
    """A tree's files are given their second names as its source folder is
    read, one entry at a time: the first is linked once at most two of the
    many entries the source holds were read, and every one is."""
    (tmp_path / "base").mkdir()
    source = _many_files(tmp_path / "source", 40)
    names = sorted(os.listdir(source))
    pulled = Pulled(monkeypatch)
    read_at_first_link = []
    real_link_in = exec_folders.Folder.link_in

    def link_in(folder, *args, **kwargs):
        if not read_at_first_link:
            read_at_first_link.append(pulled.of(names))
        return real_link_in(folder, *args, **kwargs)

    monkeypatch.setattr(exec_folders.Folder, "link_in", link_in)
    with exec_folders.open_base(tmp_path / "base") as base, exec_folders.open_base(source) as files:
        linked = base.link_tree_in(files, "tree")

    assert linked
    assert sorted(os.listdir(tmp_path / "base" / "tree")) == names
    assert read_at_first_link and read_at_first_link[0] <= 2, (
        f"the first file was linked once {read_at_first_link[:1]} of the 40 entries were read"
    )


def test_a_fixed_copy_put_on_another_filesystem_is_copied_once(tmp_path, monkeypatch):
    """A fixed copy put into a folder on another filesystem than its own is
    copied there once, as a file of its own, with no second name tried
    first."""
    (tmp_path / "source").mkdir()
    (tmp_path / "target").mkdir()
    fixed = tmp_path / "source" / "f.txt"
    fixed.write_bytes(b"fixed")
    os.chmod(fixed, 0o644)
    calls = []
    real_link_in, real_copy_in = exec_folders.Folder.link_in, exec_folders.Folder.copy_in

    def link_in(folder, *args, **kwargs):
        calls.append("link")
        return real_link_in(folder, *args, **kwargs)

    def copy_in(folder, *args, **kwargs):
        calls.append("copy")
        return real_copy_in(folder, *args, **kwargs)

    monkeypatch.setattr(exec_folders.Folder, "link_in", link_in)
    monkeypatch.setattr(exec_folders.Folder, "copy_in", copy_in)
    with exec_folders.open_base(tmp_path / "source") as source, exec_folders.open_base(tmp_path / "target") as target:
        target.dev = os.lstat(fixed).st_dev + 1  # the target's filesystem is another than the file's
        exec_folders._link_fixed_copy(source, target, "f.txt")

    copied = tmp_path / "target" / "f.txt"
    assert calls == ["copy"], f"put on another filesystem by {calls}"
    assert copied.read_bytes() == b"fixed"
    assert os.lstat(copied).st_ino != os.lstat(fixed).st_ino, "the copy is a second name of the fixed copy"


def test_a_folder_copied_to_another_filesystem_is_copied_as_it_is_read(tmp_path, monkeypatch):
    """A folder that cannot move to the target's filesystem is copied as it
    is read, one entry at a time: its first file is copied once at most two
    of the many entries it holds were read, and every one is."""
    (tmp_path / "pip").mkdir()
    package = _many_files(tmp_path / "pip" / "package", 40)
    names = sorted(os.listdir(package))
    pulled = Pulled(monkeypatch)
    read_at_first_copy = []
    real_copy_in = exec_folders.Folder.copy_in
    real_rename_entry = exec_folders.Folder.rename_entry

    def copy_in(folder, *args, **kwargs):
        if not read_at_first_copy:
            read_at_first_copy.append(pulled.of(names))
        return real_copy_in(folder, *args, **kwargs)

    def rename_entry(folder, name, into, new_name):
        if into is not folder:
            raise OSError(errno.EXDEV, "on another filesystem")
        return real_rename_entry(folder, name, into, new_name)

    monkeypatch.setattr(exec_folders.Folder, "copy_in", copy_in)
    monkeypatch.setattr(exec_folders.Folder, "rename_entry", rename_entry)
    with exec_folders.open_base(tmp_path / "pip") as source:
        left = exec_folders.take_tree(source, tmp_path / "target")

    assert left == []
    assert sorted(os.listdir(tmp_path / "target" / "package")) == names
    assert read_at_first_copy and read_at_first_copy[0] <= 2, (
        f"the first file was copied once {read_at_first_copy[:1]} of the 40 entries were read"
    )


def test_a_link_is_made_in_the_folder_asked_for_in_place_of_nothing(tree):
    """A link is made in the folder it is asked for, under a plain name,
    never in place of what has that name, and leads where it was asked to."""
    target = str(tree / "source" / "s.txt")
    with exec_folders.open_base(tree / "base") as base, base.reach(["a", "b"]) as folder:
        exec_folders.make_link(folder, "s.txt", target)
        with pytest.raises(FileExistsError):
            exec_folders.make_link(folder, "f.txt", target)
        with pytest.raises(exec_folders.LinkRefused):
            exec_folders.make_link(folder, "../s.txt", target)

    assert os.readlink(tree / "base" / "a" / "b" / "s.txt") == target
    assert (tree / "base" / "a" / "b" / "f.txt").read_text(encoding="utf-8") == "kept"
    assert not os.path.lexists(tree / "base" / "a" / "s.txt")


def test_a_runs_scratch_folder_is_a_new_closed_folder_beside_the_work_folders(tmp_path):
    """Each run's scratch folder is a new, empty folder beside the accounts'
    work folders, 0700, never one that was there."""
    from utk_curio.sandbox.isolation import supervisor

    shared = tmp_path / ".curio" / "data"
    shared.mkdir(parents=True)

    first = supervisor.make_scratch_dir(str(shared))
    second = supervisor.make_scratch_dir(str(shared))

    assert first != second
    for folder in (first, second):
        assert os.path.realpath(os.path.dirname(folder)) == os.path.realpath(tmp_path / ".curio" / "exec-scratch")
        assert stat.S_IMODE(os.lstat(folder).st_mode) == 0o700
        assert os.listdir(folder) == []


def test_nodes_home_holds_a_link_to_each_extension_in_folders_of_the_account(tmp_path, monkeypatch):
    """Node's HOME is a new folder of the account's, 0700, beside the work
    folders; it holds a link to each of Curio's DuckDB extensions where
    duckdb-wasm looks, in folders of the account's, 0700, and it goes once
    the run is over."""
    from utk_curio.sandbox.app import worker
    from utk_curio.sandbox.isolation import supervisor
    from utk_curio.sandbox.util import node_runtime

    extensions = tmp_path / "extensions"
    (extensions / "v1.4.0" / "linux_amd64").mkdir(parents=True)
    wasm = extensions / "v1.4.0" / "linux_amd64" / "spatial.duckdb_extension.wasm"
    wasm.write_bytes(b"wasm")
    shared = tmp_path / ".curio" / "data"
    shared.mkdir(parents=True)
    monkeypatch.setenv("CURIO_SHARED_DATA", str(shared))
    monkeypatch.setattr(node_runtime, "duckdb_extensions_dir", lambda: extensions)
    # This process's own account, in the shape worker._node_account gives.
    account = {
        "uid": os.getuid(), "gid": os.getgid(), "groups": [os.getgid()], "nproc": supervisor.DEFAULT_LIMITS["nproc"],
    }

    parts = (".duckdb", "extensions", "extensions.duckdb.org", "v1.4.0", "linux_amd64")
    with worker._node_home(account) as home:
        folders = [os.path.join(home, *parts[:depth]) for depth in range(len(parts) + 1)]
        held = [(stat.S_IMODE(os.lstat(folder).st_mode), os.lstat(folder).st_uid) for folder in folders]
        link = os.path.join(folders[-1], wasm.name)
        led_to = os.readlink(link)

    assert os.path.realpath(os.path.dirname(home)) == os.path.realpath(tmp_path / ".curio" / "exec-scratch")
    assert held == [(0o700, account["uid"])] * len(folders)
    assert led_to == os.path.abspath(wasm)
    assert not os.path.lexists(home)


def test_a_path_named_for_a_run_joins_plain_names_only(tmp_path):
    """A path named for a run's process is its folder's path and plain
    names, named with nothing made; a name that is not one plain name is
    refused."""
    folder = tmp_path / "not-there"

    named = exec_folders.path_for_child(folder, "kept", "k1", "0.jpg")

    assert named == os.path.join(str(folder), "kept", "k1", "0.jpg")
    assert not os.path.lexists(folder)
    for name in ["", ".", "..", "a/b", "a\\b", "a\x00b"]:
        with pytest.raises(exec_folders.LinkRefused):
            exec_folders.path_for_child(folder, "kept", name)
