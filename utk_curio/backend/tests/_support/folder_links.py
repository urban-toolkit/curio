"""Links in the folders node code writes, for the tests that check the
server follows none of them: node code confined as a hosted deployment runs
it, each account's as a system account of its own, the owner changes and
second names the server makes, recorded by the file or folder they reached,
and what a folder holds, read without following a link. Folders that cannot
be opened or listed, entries whose kind or details cannot be read, a folder
or a file that cannot be read whichever way it is reached, and a file that
cannot be removed, for the tests of what a walk does not read or a removal
does not remove."""

from __future__ import annotations

import contextlib
import errno
import os
import pwd
import stat

#: The execution account of these tests, with which each account's node code
#: runs as a system account of its own.
EXEC_USER = "curio-exec"

#: Its uid where this system has no such account.
MADE_UP_UID = 4242424

#: The errors a refusal of a link raises with.
REFUSALS = (errno.ELOOP, errno.ENOTDIR, errno.EMLINK)

#: What every file of a test's folder that a link leads to holds.
ELSEWHERE_BYTES = b"elsewhere"


@contextlib.contextmanager
def confined(monkeypatch):
    """Node code confined under fork isolation with the execution account
    :data:`EXEC_USER`, as a hosted deployment runs it, each account's as a
    system account of its own, with the shared data folder the test's
    (``CURIO_SHARED_DATA``); yields the execution account's uid. Folders are made with
    the umask ``022`` meanwhile, and the folders above the shared data
    folder that the test made written by no account but their owner. The
    start's pass is over, as on a deployment once its first start handed
    every account's folder over (:func:`_the_pass_over`), so a request hands
    over a folder of the server's own that a test made, as it finds it.

    Where this process cannot hand files to another account, it is made to
    think it can, so it still tries and :class:`Reached` records each try."""
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setenv("CURIO_EXEC_USER", EXEC_USER)
    real = pwd.getpwnam
    try:
        uid = real(EXEC_USER).pw_uid
    except KeyError:
        uid = MADE_UP_UID
        entry = pwd.struct_passwd((EXEC_USER, "x", uid, uid, "", "/nonexistent", "/usr/sbin/nologin"))
        monkeypatch.setattr(pwd, "getpwnam", lambda name: entry if name == EXEC_USER else real(name))
    for name in ("getuid", "geteuid"):
        if getattr(os, name)() != 0:
            monkeypatch.setattr(os, name, lambda: 0)
    previous = os.umask(0o022)
    written = None
    try:
        shared = os.environ["CURIO_SHARED_DATA"]
        for folder in (shared, os.path.dirname(shared)):
            mode = stat.S_IMODE(os.lstat(folder).st_mode)
            os.chmod(folder, mode & ~0o022)
        written = _the_pass_over(shared)
        yield uid
    finally:
        os.umask(previous)
        if written is not None:
            with contextlib.suppress(FileNotFoundError):  # the test took it away
                os.unlink(written)


def _the_pass_over(shared):
    """The mark of the start's pass (``account_folders.MARK``) in
    ``exec-scratch``, beside the shared data folder *shared*, written when
    it is not there: its path when this wrote it, None when it was there."""
    from utk_curio.sandbox.isolation import account_folders, exec_folders

    scratch = exec_folders.scratch_base(shared)
    os.makedirs(scratch, exist_ok=True)
    mark = os.path.join(scratch, account_folders.MARK)
    try:
        with open(mark, "x", encoding="utf-8") as handle:
            handle.write("{}\n")
    except FileExistsError:
        return None
    return mark


def elsewhere(root, name="elsewhere"):
    """A folder of the test's own, *root*/*name*, holding a file and a
    folder with a file, each :data:`ELSEWHERE_BYTES`: where the tests' links
    lead."""
    folder = root / name
    (folder / "inner").mkdir(parents=True)
    (folder / "file").write_bytes(ELSEWHERE_BYTES)
    (folder / "inner" / "file").write_bytes(ELSEWHERE_BYTES)
    return folder


def _described(path):
    status = os.lstat(path)
    data = None
    if stat.S_ISREG(status.st_mode):
        with open(path, "rb") as handle:
            data = handle.read()
    return stat.S_IFMT(status.st_mode), stat.S_IMODE(status.st_mode), status.st_uid, status.st_nlink, data


def snapshot(folder) -> dict:
    """What *folder* holds, itself among it: each entry's kind, mode, owner,
    number of names and bytes, read without following a link."""
    found = {".": _described(folder)}
    for root, dirs, files in os.walk(folder):
        for name in dirs + files:
            path = os.path.join(root, name)
            found[os.path.relpath(path, folder)] = _described(path)
    return found


def inodes(folder) -> set:
    """``(device, inode)`` of *folder* and of everything in it, read without
    following a link."""
    status = os.lstat(folder)
    found = {(status.st_dev, status.st_ino)}
    for root, dirs, files in os.walk(folder):
        for name in dirs + files:
            entry = os.lstat(os.path.join(root, name))
            found.add((entry.st_dev, entry.st_ino))
    return found


def holds(folder, data) -> bool:
    """Whether a regular file in *folder*, every level down, holds *data*,
    read without following a link."""
    return any(entry[4] == data for entry in snapshot(folder).values())


def on_a_thread(call, pipe, *, seconds=10.0):
    """What *call* returned or raised, run on a thread of its own, and
    whether the named pipe *pipe* had to be opened to write before it ended:
    a call that waits on the pipe is let go so, and no test hangs. The
    sandbox suite's ``test_isolation_staging._on_a_thread``, for the
    backend's tests."""
    import threading
    import time

    outcome = {}

    def run():
        try:
            outcome["returned"] = call()
        except Exception as error:  # noqa: BLE001 - the test reads what it raised
            outcome["raised"] = error

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(seconds)
    opened = False
    until = time.monotonic() + seconds
    while worker.is_alive() and time.monotonic() < until:
        with contextlib.suppress(OSError):
            os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW))
            opened = True
        worker.join(0.1)
    return outcome, opened


def refused_or_done(call):
    """What *call* returned, or the error it raised refusing a link
    (:data:`REFUSALS`), itself or as the reason of the words a copy says
    it with (``carry.FilesNotCopied``); any other error is raised."""
    try:
        return call()
    except OSError as error:
        if error.errno not in REFUSALS:
            raise
        return error
    except Exception as error:  # a copy's words: what refused is their reason
        reason = error.__cause__
        if not isinstance(reason, OSError) or reason.errno not in REFUSALS:
            raise
        return reason


class Reached:
    """Every owner change (``os.chown``, ``os.fchown``, ``os.lchown``) and
    second name (``os.link``) made while it records, with the files and
    folders each reached, read as the call resolves them, just before it;
    each call then made as it was asked."""

    def __init__(self, monkeypatch):
        self.calls = []
        for name in ("chown", "fchown", "lchown", "link"):
            monkeypatch.setattr(os, name, self._recording(name, getattr(os, name)))

    def _recording(self, name, real):
        def call(*args, **kwargs):
            self.calls.append((name, args, _reaches(name, args, kwargs)))
            return real(*args, **kwargs)

        return call

    def into(self, *folders) -> list:
        """The calls that reached any of *folders* or anything in them: an
        owner change of one, or a second name of one or made in one."""
        inside = set()
        for folder in folders:
            inside |= inodes(folder)
        return [(name, args) for name, args, reached in self.calls if inside & reached]


class Pulled:
    """The names of the entries every listing of a folder hands out while it
    records: ``os.scandir``'s one at a time, as each is read, and
    ``os.listdir``'s all at once, as it returns them. Each listing is then
    made as it was asked."""

    def __init__(self, monkeypatch):
        self.names = []
        real_scandir, real_listdir = os.scandir, os.listdir

        def scandir(*args, **kwargs):
            return _Counted(real_scandir(*args, **kwargs), self.names)

        def listdir(*args, **kwargs):
            listed = real_listdir(*args, **kwargs)
            self.names.extend(os.fsdecode(name) for name in listed)
            return listed

        monkeypatch.setattr(os, "scandir", scandir)
        monkeypatch.setattr(os, "listdir", listdir)

    def of(self, names) -> int:
        """How many of the entries handed out so far are named one of *names*."""
        wanted = set(names)
        return sum(1 for name in self.names if name in wanted)


def cannot_open(monkeypatch, name, number, *, within=None) -> list:
    """From now on each folder named *name* cannot be opened
    (``exec_folders.Folder.child``): its open raises ``OSError`` *number*;
    with *within*, a folder's path, only the one in that folder
    (:func:`_is_folder`). The paths of the folders whose open was refused, a
    list that grows as they are."""
    from utk_curio.sandbox.isolation import exec_folders

    opening, met = exec_folders.Folder.child, []

    def child(folder, child_name, **options):
        if child_name == name and _is_folder(folder.path, within):
            met.append(folder.at(child_name))
            raise OSError(number, os.strerror(number), folder.at(child_name))
        return opening(folder, child_name, **options)

    monkeypatch.setattr(exec_folders.Folder, "child", child)
    return met


def cannot_list(monkeypatch, name, number, *, within=None, after=0) -> list:
    """From now on each folder named *name* cannot be listed
    (``exec_folders.Folder.scan``): its listing raises ``OSError`` *number*
    as it starts, or, with *after*, once it handed out that many of its
    entries, the first by name; with *within*, a folder's path, only the
    one in that folder (:func:`_is_folder`). The paths of the folders whose
    listing was refused, a list that grows as they are."""
    from utk_curio.sandbox.isolation import exec_folders

    listing, met = exec_folders.Folder.scan, []

    def scan(folder):
        if os.path.basename(folder.path) == name and _is_folder(os.path.dirname(folder.path), within):
            if after:
                yield from sorted(listing(folder), key=lambda entry: entry.name)[:after]
            met.append(folder.path)
            raise OSError(number, os.strerror(number), folder.path)
        yield from listing(folder)

    monkeypatch.setattr(exec_folders.Folder, "scan", scan)
    return met


def cannot_look_up(monkeypatch, name, number=errno.EACCES, *, within=None) -> list:
    """From now on the status of each entry named *name* cannot be looked up
    by its name (``exec_folders.Folder.stat_entry``, which a removal asks
    first): the look-up raises ``OSError`` *number*; with *within*, a
    folder's path, only in that folder (:func:`_is_folder`). A listing still
    hands the entry out, and its details still read. The paths of the
    entries whose look-up was refused, a list that grows as they are."""
    from utk_curio.sandbox.isolation import exec_folders

    looking, met = exec_folders.Folder.stat_entry, []

    def stat_entry(folder, entry_name):
        if entry_name == name and _is_folder(folder.path, within):
            met.append(folder.at(entry_name))
            raise OSError(number, os.strerror(number), folder.at(entry_name))
        return looking(folder, entry_name)

    monkeypatch.setattr(exec_folders.Folder, "stat_entry", stat_entry)
    return met


def cannot_remove(monkeypatch, name, number=errno.EACCES, *, within=None) -> list:
    """From now on each file named *name* cannot be removed by its name
    (``exec_folders.Folder._unlink``, by which a removal takes a file away):
    the removal raises ``OSError`` *number*, which a removal of the folder
    that holds it meets and goes on past, leaving the file and the folder;
    with *within*, a folder's path, only in that folder (:func:`_is_folder`).
    The paths of the files whose removal was refused, a list that grows as
    they are."""
    from utk_curio.sandbox.isolation import exec_folders

    unlinking, met = exec_folders.Folder._unlink, []

    def _unlink(folder, entry_name):
        if entry_name == name and _is_folder(folder.path, within):
            met.append(folder.at(entry_name))
            raise OSError(number, os.strerror(number), folder.at(entry_name))
        return unlinking(folder, entry_name)

    monkeypatch.setattr(exec_folders.Folder, "_unlink", _unlink)
    return met


def refused_at(monkeypatch, path, number=errno.EACCES) -> list:
    """From now on the folder or the file *path* cannot be read, whichever
    way it is reached: a listing of it, by descriptor
    (``exec_folders.Folder.scan``) or by its path (``os.listdir``,
    ``os.scandir``), and an open of it to read, by descriptor
    (``exec_folders.Folder.open_fd``) or by its path (``Path.open``), raise
    ``OSError`` *number*. Its status still reads. The paths of the listings
    and opens refused, a list that grows as they are."""
    import pathlib

    from utk_curio.sandbox.isolation import exec_folders

    real, met = os.path.realpath(path), []
    listing, opening = exec_folders.Folder.scan, exec_folders.Folder.open_fd
    real_listdir, real_scandir, real_open = os.listdir, os.scandir, pathlib.Path.open

    def at(candidate) -> bool:
        if not isinstance(candidate, (str, bytes, os.PathLike)):
            return False  # a descriptor: a listing by descriptor is refused by its folder
        return os.path.realpath(os.fsdecode(candidate)) == real

    def refuse(where):
        met.append(os.fsdecode(where))
        raise OSError(number, os.strerror(number), os.fsdecode(where))

    def scan(folder):
        if at(folder.path):
            refuse(folder.path)
        yield from listing(folder)

    def open_fd(folder, name):
        if at(folder.at(name)):
            refuse(folder.at(name))
        return opening(folder, name)

    def listdir(*args, **kwargs):
        if args and at(args[0]):
            refuse(args[0])
        return real_listdir(*args, **kwargs)

    def scandir(*args, **kwargs):
        if args and at(args[0]):
            refuse(args[0])
        return real_scandir(*args, **kwargs)

    def path_open(self, *args, **kwargs):
        if at(self):
            refuse(self)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(exec_folders.Folder, "scan", scan)
    monkeypatch.setattr(exec_folders.Folder, "open_fd", open_fd)
    monkeypatch.setattr(os, "listdir", listdir)
    monkeypatch.setattr(os, "scandir", scandir)
    monkeypatch.setattr(pathlib.Path, "open", path_open)
    return met


def _is_folder(path, within) -> bool:
    """Whether the folder *path* is the folder *within*, both paths read to
    their real paths; True when *within* is None."""
    return within is None or os.path.realpath(path) == os.path.realpath(within)


class Unreadable:
    """A folder's entry as its listing hands it out (``os.DirEntry``), whose
    call *refused*, ``stat`` for its details or ``is_file`` for its kind,
    raises ``OSError`` *number* and adds the entry's name to *met*; its
    other calls and its name are the entry's own (``__getattr__``)."""

    def __init__(self, entry, refused, number, met):
        self._entry, self._refused, self._number, self._met = entry, refused, number, met

    def __getattr__(self, name):
        if name != self._refused:
            return getattr(self._entry, name)

        def refused(*_args, **_kwargs):
            self._met.append(self._entry.name)
            raise OSError(self._number, os.strerror(self._number), self._entry.name)

        return refused


def unreadable(monkeypatch, name, *, refused="stat", number=errno.EACCES) -> list:
    """From now on each entry named *name* that a folder's listing hands out
    (``exec_folders.Folder.scan``) is :class:`Unreadable`: its call
    *refused* raises ``OSError`` *number*. The names of the entries whose
    call was refused, a list that grows as they are."""
    from utk_curio.sandbox.isolation import exec_folders

    listed, met = exec_folders.Folder.scan, []

    def scan(folder):
        listing = listed(folder)
        try:
            for entry in listing:
                yield Unreadable(entry, refused, number, met) if entry.name == name else entry
        finally:
            listing.close()

    monkeypatch.setattr(exec_folders.Folder, "scan", scan)
    return met


class _Counted:
    """A listing of ``os.scandir``'s that records the name of each entry as
    it hands it out."""

    def __init__(self, listing, names):
        self._listing, self._names = listing, names

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self._listing.close()

    def __iter__(self):
        return self

    def __next__(self):
        entry = next(self._listing)
        self._names.append(os.fsdecode(entry.name))
        return entry

    def close(self):
        self._listing.close()


def _reaches(name, args, kwargs) -> set:
    try:
        if name == "fchown":
            found = [os.fstat(args[0])]
        elif name == "lchown":
            found = [os.lstat(args[0])]
        elif name == "chown":
            found = [os.stat(args[0], dir_fd=kwargs.get("dir_fd"),
                             follow_symlinks=kwargs.get("follow_symlinks", True))]
        else:
            source, target = args[0], args[1]
            found = [
                os.stat(source, dir_fd=kwargs.get("src_dir_fd"), follow_symlinks=kwargs.get("follow_symlinks", True)),
                os.stat(os.path.dirname(os.fspath(target)) or ".", dir_fd=kwargs.get("dst_dir_fd")),
            ]
    except OSError:  # nothing there to reach: the call fails as it would
        return set()
    return {(status.st_dev, status.st_ino) for status in found}
