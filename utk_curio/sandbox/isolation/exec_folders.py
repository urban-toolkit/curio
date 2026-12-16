"""The folders node code writes, reached by descriptor, following no link.

Node code writes in folders of its own: an account's folder
(``exec-scratch/users/<key>/``) with its ``work`` and media folders, a run's
scratch folder, and the folder pip installs into. Where each account runs as
a system account of its own (``accounts.py``), each is that account's, at
the modes this module gives them (:data:`ACCOUNT_FOLDER_MODE`,
:data:`MEDIA_MODES`). The server makes, hands over, writes, links, copies,
moves, removes, reads and serves what is in them only through this module:

- a walk starts at a folder of the server's own, its base (:func:`open_base`),
  and goes one plain name at a time, each folder opened by descriptor from the
  one before it (:class:`Folder`), never through a link, on the base's
  filesystem, at most :data:`DEPTH` folders deep;
- a file there is opened only when it is a regular file of the account the
  folder is handed to, a file with one name, or a fixed copy, this process's
  own that every account may read and only it may write
  (:meth:`Folder.open_fd`, :func:`fixed_copy`), which the module only reads
  or takes a name of away;
- what the module makes there is made by descriptor, and handed to the
  folder's account before a byte is written in it.

Where node code runs confined (:func:`confined_uid`: fork isolation with an
execution account, each run as the system account of its account), each
folder on the way to a base, and the base, must be closed to the execution
account and to every account of the range: neither its own, nor writable by
a group it is in, nor by every account unless it is a sticky folder whose
entry on the way is not that account's; and the system must give a file a
second name only for an account that owns it, or may read and write it
(:func:`protected_hardlinks`).
Anywhere else the same functions run with no check of owners.
Windows has no descriptor-relative calls and never confines node code: there
the same functions work by path.

A file an isolated child leaves is also kept, stored or read only when it is
a regular file itself (:func:`regular_file`, :func:`open_regular_file`).

The sweep of old runs' folders, the removal of the runs' folders no output
names any more, the thumbnails of both, the reads of the saved outputs'
records that keep folders, that name the folders a kept output keeps, that
say which folders a delete removes and that find the folder an invited
editor's read goes to, the walks that size or date a run's folder, the count
and the size of an account's cached files, a cache's look at its
collection's folder, the opening of the runs' folders saved outputs record
to the editors each account invited, by a save and by the look that lists
the accounts' stores, looks whether each account's folder is its own and
reads those records, the take-back of what an install of a node's output
that failed wrote in its dataset's folder and the removal there of the
second names the old output's files kept, the start's removal of what past
runs left and its listing of the accounts' folders, its removal with
isolation off of the folders node code's DuckDB spilled in that processes
which ended left, and the storage tab's walk open, list, read the status of,
read, change and remove what they go through by a :class:`Sweep`, as does
each walk by :func:`walk`; the folder a request's walk starts from is opened
by the request, which answers for it
(``sandbox/tests/test_sweeps_guard.py``). A :class:`Sweep` answers what it
read, gone or not read, counts what it could not read or remove, and lets
the pass go on past it.
"""

from __future__ import annotations

import contextlib
import errno
import os
import stat
import tempfile
import threading
import uuid

#: The most folders a walk passes through below its base.
DEPTH = 64

#: Whether this platform has every descriptor-relative call the module makes.
BY_DESCRIPTOR = (
    hasattr(os, "O_NOFOLLOW")
    and hasattr(os, "O_DIRECTORY")
    and {os.open, os.mkdir, os.rename, os.unlink, os.rmdir, os.link, os.stat, os.symlink,
         os.readlink} <= os.supports_dir_fd
    and os.scandir in os.supports_fd
)

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_FOLDER = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _NOFOLLOW | _CLOEXEC | _NONBLOCK
_BASE = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | _CLOEXEC | _NONBLOCK
_OPEN = os.O_RDONLY | _BINARY | _NOFOLLOW | _CLOEXEC | _NONBLOCK
_CREATE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY | _NOFOLLOW | _CLOEXEC

#: What a copy reads and writes at a time.
_CHUNK = 1024 * 1024

#: The errors an open without following gives for a link, or for a name
#: that is not what was asked for.
_REFUSED = {errno.ELOOP, errno.ENOTDIR, errno.EMLINK, errno.ENXIO}


class LinkRefused(OSError):
    """A path the module does not take: a link, a name that is not a plain
    name, something that is not a folder where a folder is wanted, another
    filesystem, a walk deeper than :data:`DEPTH`, or a folder on the way to a
    base that node code could change (:func:`why_open_to`)."""


class NotHandedOver(LinkRefused):
    """An account's folder that is not its system account's yet, but another
    owner's, the execution account's among them, or the server's own holding
    anything while the start's pass is not over, until the server's start
    hands it over (``account_folders.hand_over_at_start``): what
    :func:`settle_account_folder` and :func:`_account_folder_in` raise. A
    request that meets it refuses what it was asked for, a dataset's delete
    among them, in words that say an account's files are not ready yet
    (``media_dirs.HANDING_OVER``), and never reads the folder as empty; a
    sweep and the backend's start leave the folder as it is, and so does the
    removal of a run's folder, which a later sweep makes."""


class NotARegularFile(OSError):
    """What :func:`open_regular_file` and :meth:`Folder.open_fd` raise for a
    path that is not a regular file, or not one the module opens."""


# -- a file an isolated child leaves --------------------------------------


def regular_file(path) -> os.stat_result | None:
    """The status of *path* itself (``os.lstat``) when it is a regular file,
    else None: a link, a folder, a named pipe or a device is not one, nor is
    a path where nothing is."""
    try:
        status = os.lstat(path)
    except OSError:
        return None
    return status if stat.S_ISREG(status.st_mode) else None


#: How :func:`open_regular_file` opens a file: to read, in binary on Windows,
#: without waiting, and not through a link.
_READ_FLAGS = (
    os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
)


def open_regular_file(path, mode="rb", **options):
    """*path* opened to read, as ``open`` opens it with *mode* and *options*,
    when it is a regular file itself: a link is not followed, and what was
    opened is checked before a byte is read. Anything else raises
    :class:`NotARegularFile`, an ``OSError``.

    It opens without waiting, so a named pipe with no writer does not block
    the open. On Linux that has no effect on a regular file's reads. A *mode*
    or an option ``open`` refuses leaves no descriptor open.
    """

    def regular_only(name, _flags):
        descriptor = os.open(name, _READ_FLAGS)
        kept = False
        try:
            if stat.S_ISREG(os.fstat(descriptor).st_mode):
                kept = True
                return descriptor
            raise NotARegularFile(f"not a regular file: {path}")
        finally:
            if not kept:
                os.close(descriptor)

    return open(path, mode, opener=regular_only, **options)


# -- who the folders are closed to ----------------------------------------


def account_uid() -> int | None:
    """The uid of the account ``CURIO_EXEC_USER`` names, when this process
    can hand files to it and the system has that account; else None."""
    user = (os.environ.get("CURIO_EXEC_USER") or "").strip()
    if not user or not hasattr(os, "geteuid") or os.geteuid() != 0:
        return None
    try:
        import pwd

        return pwd.getpwnam(user).pw_uid
    except (ImportError, KeyError):
        return None


def confined_uid() -> int | None:
    """The uid of the execution account, where node code runs confined: fork
    isolation (``CURIO_ISOLATION``) and an execution account
    (:func:`account_uid`), each run then as the system account of its
    account, with the execution account's group (``accounts.py``). The
    folders node code reaches are checked against it and against every
    account of the range (:func:`why_open_to`). None anywhere else: the
    module then checks no owner on the way to a base, and a file of several
    names is opened only when it is this process's own."""
    if (os.environ.get("CURIO_ISOLATION") or "").strip().lower() != "fork":
        return None
    return account_uid()


def _groups(uid) -> set:
    """The groups the account *uid* is in, by number; none for a uid this
    system names no account for."""
    try:
        import pwd

        entry = pwd.getpwuid(uid)
        return set(os.getgrouplist(entry.pw_name, entry.pw_gid))
    except (ImportError, KeyError, OSError):
        return set()


def why_open_to(status, account, groups, *, next_owner=None) -> str | None:
    """Why the folder whose status is *status* is open to the account
    *account*, in words, or None when it is closed to it. *next_owner* is the
    owner of the entry a walk takes next in it; a sticky folder every account
    may write is closed only when that entry is not the account's, and the
    end of a walk (no entry next) never may be written by every account.
    Where each account runs as a system account of its own, those of the
    accounts' range count as the execution account does (``accounts.py``)."""
    from utk_curio.sandbox.isolation.accounts import in_range

    if status.st_uid == account:
        return "is owned by the execution account"
    if in_range(status.st_uid):
        return "is owned by the system account of one of Curio's accounts"
    if status.st_mode & stat.S_IWGRP and (status.st_gid in groups or in_range(status.st_gid)):
        return "can be written by a group the execution account or one of Curio's accounts is in"
    if status.st_mode & stat.S_IWOTH:
        if next_owner is None or not status.st_mode & stat.S_ISVTX:
            return "can be written by every account"
        if next_owner == account or in_range(next_owner):
            return "can be written by every account, and the folder in it on the way is the execution account's"
    return None


#: The mode of a fixed copy (:func:`fixed_copy`), as publishing makes one
#: (``datasets/install/carry.py``).
FIXED_MODE = 0o644


def fixed_copy(status) -> bool:
    """Whether the file whose status is *status* is a fixed copy: a regular
    file of this process's own that every account may read and that neither
    its group nor any other account may write, as :data:`FIXED_MODE` is.
    :meth:`Folder.open_fd` opens one whatever its names, and no call of the
    module writes, truncates, chmods or chowns one of several names: a take
    removes such a name, and a move refuses any file of several names. A
    tree linked into another folder gives a second name only to a fixed copy
    (:meth:`Folder.link_tree_in`)."""
    owner = os.geteuid() if hasattr(os, "geteuid") else None
    return (
        stat.S_ISREG(status.st_mode)
        and status.st_uid == owner
        and bool(status.st_mode & stat.S_IROTH)
        and not status.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    )


#: Where Linux keeps ``fs.protected_hardlinks`` (:func:`protected_hardlinks`).
PROTECTED_HARDLINKS = "/proc/sys/fs/protected_hardlinks"


def protected_hardlinks() -> int | None:
    """The value of ``fs.protected_hardlinks``: 1 where an account may give a
    second name only to a file it owns, or may read and write; None where it
    cannot be read, as on a system that has no such setting."""
    try:
        with open_regular_file(PROTECTED_HARDLINKS, "r", encoding="ascii") as handle:
            return int(handle.read(16).strip())
    except (OSError, ValueError):
        return None


def plain_name(name) -> str:
    """*name* when it is one plain name of a folder's entry: not empty, not
    ``.`` or ``..``, with no separator. Anything else raises
    :class:`LinkRefused`."""
    if (not isinstance(name, str) or name in ("", ".", "..")
            or "/" in name or "\\" in name or "\x00" in name):
        raise LinkRefused(errno.EINVAL, f"not a plain name: {name!r}")
    return name


def _set_mode(fd, mode, path, *, strict) -> None:
    """Give the folder *fd* holds, *path*, the mode *mode*. With *strict*,
    where an execution account is set, a mode that cannot be set raises an
    ``OSError`` that names the folder; else the folder keeps the mode it has,
    as before."""
    try:
        os.fchmod(fd, mode)
    except OSError as error:
        if strict:
            raise OSError(error.errno, f"cannot set the mode of {path}: {error.strerror}") from None
        # No execution account: the folder keeps the mode it has.


# -- the folders ----------------------------------------------------------


_SAME = object()


class Folder:
    """A folder reached by descriptor (*fd*), by path where the platform has
    no descriptor-relative calls (*fd* None).

    *path* names it in messages. *owner*, and *group*, are who what the
    module makes in it is handed to: None for this process's own. *account*
    is the uid its files are checked against (:meth:`open_fd`): the
    execution account's, or the system account a read is made for
    (``reads.open_held``); None where none confines node code. Where it is
    set, a folder made in it that cannot be given its mode raises. *dev* is
    its base's filesystem, *depth* how many folders below its base it is.
    *opened* is its status as :meth:`child` opened it by descriptor, None
    for a folder opened otherwise.
    """

    #: The modes, ``(folders, files)``, of what the module makes in this
    #: folder, and in each folder below it reached from it, when none is
    #: given (:meth:`child`, :meth:`create`); None for the defaults. Set on
    #: an account's folder where each account runs as a system account of its
    #: own (:func:`account_own_folder`).
    modes = None

    def __init__(self, fd, path, *, owner=None, group=None, account=None, dev=None, depth=0, opened=None):
        self.fd = fd
        self.path = os.fspath(path)
        self.owner = owner
        self.group = group
        self.account = account
        self.dev = dev
        self.depth = depth
        self.opened = opened

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def at(self, name) -> str:
        """The path of *name* in this folder, for messages and for a child's
        request; nothing is reached through it."""
        return os.path.join(self.path, name)

    def _hand_over(self, fd, owner, group) -> None:
        """Hand what *fd* holds to *owner* and *group*, when they are not this
        process's: a folder or file that cannot be handed over stays this
        process's, as before."""
        if owner is None and group is None:
            return
        if owner == os.geteuid() and group is None:
            return
        with contextlib.suppress(OSError):  # stays this process's
            os.fchown(fd, -1 if owner is None else owner, -1 if group is None else group)

    def _open_folder(self, name) -> tuple:
        """A descriptor of the folder *name* in this one, with its status
        read from that descriptor."""
        if self.depth >= DEPTH:
            raise LinkRefused(errno.ELOOP, f"more than {DEPTH} folders deep: {self.at(name)}")
        try:
            fd = os.open(name, _FOLDER, dir_fd=self.fd)
        except OSError as error:
            if error.errno in _REFUSED:
                raise LinkRefused(error.errno, f"not a folder: {self.at(name)}") from None
            raise
        kept = False
        try:
            status = os.fstat(fd)
            if not stat.S_ISDIR(status.st_mode):
                raise LinkRefused(errno.ENOTDIR, f"not a folder: {self.at(name)}")
            if self.dev is not None and status.st_dev != self.dev:
                raise LinkRefused(errno.EXDEV, f"on another filesystem: {self.at(name)}")
            kept = True
            return fd, status
        finally:
            if not kept:
                os.close(fd)

    def child(self, name, *, create=False, mode=None, owner=_SAME, group=_SAME) -> "Folder":
        """The folder *name* in this one. With *create*, made when it is not
        there, at *mode*, ``0755`` when none is given, whatever the creation
        mask where the platform has descriptor-relative calls, then handed to
        *owner* and *group* (this folder's by default). A link, anything that
        is not a folder, and a folder on another filesystem raise
        :class:`LinkRefused`."""
        name = plain_name(name)
        owner = self.owner if owner is _SAME else owner
        group = self.group if group is _SAME else group
        mode = (self.modes[0] if self.modes else 0o755) if mode is None else mode
        if self.fd is None:
            path = self.at(name)
            if create:
                os.makedirs(path, mode, exist_ok=True)
            if not os.path.isdir(path):
                raise LinkRefused(errno.ENOTDIR, f"not a folder: {path}")
            return Folder(None, path, owner=owner, group=group, account=self.account, depth=self.depth + 1)
        made = False
        if create:
            try:
                os.mkdir(name, 0o700, dir_fd=self.fd)
                made = True
            except FileExistsError:
                made = False  # there already: opened as it is
        fd, status = self._open_folder(name)
        if made:
            try:
                _set_mode(fd, mode, self.at(name), strict=self.account is not None)
                self._hand_over(fd, owner, group)
            except OSError:
                os.close(fd)
                raise
        reached = Folder(fd, self.at(name), owner=owner, group=group, account=self.account, dev=self.dev,
                         depth=self.depth + 1, opened=status)
        reached.modes = self.modes
        return reached

    def reach(self, names, *, create=False) -> "Folder":
        """The folder *names*, plain names one below the other, below this
        one, each reached by :meth:`child`; this folder itself stays open."""
        names = list(names)
        if not names:
            return _again(self)
        current = self
        done = False
        try:
            for name in names:
                following = current.child(name, create=create)
                if current is not self:
                    current.close()
                current = following
            done = True
            return current
        finally:
            if not done and current is not self:
                current.close()

    def open_fd(self, name) -> int:
        """A descriptor of the file *name* in this folder, to read: only a
        regular file, opened without following a link and without waiting on
        a named pipe, of the account the folder is checked against
        (:attr:`account`, this process where there is none), with one name,
        or a fixed copy (:func:`fixed_copy`). Anything else raises
        :class:`NotARegularFile`."""
        name = plain_name(name)
        if self.fd is None:
            try:
                with open_regular_file(self.at(name)) as handle:
                    return os.dup(handle.fileno())
            except OSError as error:
                if error.errno in _REFUSED:
                    raise NotARegularFile(error.errno, f"not a regular file: {self.at(name)}") from None
                raise
        try:
            fd = os.open(name, _OPEN, dir_fd=self.fd)
        except OSError as error:
            if error.errno in _REFUSED:
                raise NotARegularFile(error.errno, f"not a regular file: {self.at(name)}") from None
            raise
        kept = False
        try:
            status = os.fstat(fd)
            account = self.account if self.account is not None else os.geteuid()
            if not stat.S_ISREG(status.st_mode):
                raise NotARegularFile(errno.EINVAL, f"not a regular file: {self.at(name)}")
            if status.st_uid != account and status.st_nlink != 1 and not fixed_copy(status):
                raise NotARegularFile(errno.EPERM, f"a file of several names that is not the account's: {self.at(name)}")
            kept = True
            return fd
        finally:
            if not kept:
                os.close(fd)

    def open_file(self, name):
        """:meth:`open_fd`, as a binary file object to read."""
        return os.fdopen(self.open_fd(name), "rb")

    def create(self, name, mode=0o644, *, exact=False) -> int:
        """A descriptor of a new file *name* in this folder, to write: made
        here, never one that is there already, nor through a link, and handed
        to this folder's owner before a byte is written. It is made at *mode*
        less the creation mask, or with *exact* given *mode* itself before it
        is handed over."""
        name = plain_name(name)
        if self.fd is None:
            return os.open(self.at(name), os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, mode)
        fd = os.open(name, _CREATE, mode, dir_fd=self.fd)
        try:
            if exact:
                os.fchmod(fd, mode)
            elif self.modes:
                os.fchmod(fd, self.modes[1])
            self._hand_over(fd, self.owner, self.group)
        except OSError:
            os.close(fd)
            raise
        return fd

    def stat_entry(self, name) -> os.stat_result | None:
        """The status of *name* itself in this folder, a link's own for a
        link; None when nothing has that name."""
        name = plain_name(name)
        try:
            if self.fd is None:
                return os.lstat(self.at(name))
            return os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        except FileNotFoundError:
            return None

    def entries(self) -> list:
        """What this folder holds, as ``os.DirEntry`` items sorted by name;
        ask each with ``follow_symlinks=False``. Read whole, for what must
        see every entry while it removes or moves others (pip's take); a
        walk, a list, a removal, a link and a copy of a tree read it one
        entry at a time instead (:meth:`scan`)."""
        with os.scandir(self.path if self.fd is None else self.fd) as listing:
            return sorted(listing, key=lambda entry: entry.name)

    def scan(self):
        """What this folder holds, as ``os.DirEntry`` items in the order the
        filesystem lists them, read one at a time, so no folder is ever held
        whole: go through it while this folder is open, and ask each entry
        with ``follow_symlinks=False``."""
        with os.scandir(self.path if self.fd is None else self.fd) as listing:
            yield from listing

    def folders(self):
        """The names of the folders this folder holds, one at a time while it
        is open (:meth:`scan`): a link, and anything else that is not a
        folder, left out."""
        for entry in self.scan():
            if entry.is_dir(follow_symlinks=False):
                yield entry.name

    def rename_entry(self, name, into: "Folder", new_name) -> None:
        """Move *name* of this folder into the folder *into* as *new_name*,
        in place of what has that name there."""
        name, new_name = plain_name(name), plain_name(new_name)
        if self.fd is None or into.fd is None:
            os.replace(self.at(name), into.at(new_name))
            return
        os.replace(name, new_name, src_dir_fd=self.fd, dst_dir_fd=into.fd)

    def move_in(self, path, new_name) -> None:
        """The file *path*, in a folder only this process writes, moved into
        this folder as *new_name*: handed to this folder's owner first, then
        renamed in with no descriptor of it open; copied in where the two
        folders are on different filesystems. A file of several names, whoever's
        it is, raises :class:`NotARegularFile`, so none of its names changes
        owner."""
        folder, name = os.path.split(os.fspath(path))
        with open_base(folder) as source:
            fd = source.open_fd(name)
            try:
                if source.fd is not None:
                    status = os.fstat(fd)
                    if status.st_nlink != 1:
                        raise NotARegularFile(errno.EPERM, f"a file of several names: {source.at(name)}")
                self._hand_over(fd, self.owner, self.group)
            finally:
                os.close(fd)
            try:
                source.rename_entry(name, self, new_name)
                return
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
            with source.open_file(name) as handle:
                self.copy_in(handle, new_name)
            source.remove(name)

    def link_in(self, source: "Folder", name, new_name) -> None:
        """The file *name* of the folder *source* given the second name
        *new_name* in this one: exactly the file :meth:`open_fd` checked, or
        a copy of it where the two cannot share one. Raises
        :class:`NotARegularFile` for a file :meth:`open_fd` refuses."""
        name, new_name = plain_name(name), plain_name(new_name)
        fd = source.open_fd(name)
        try:
            checked = os.fstat(fd)
            linked = None
            try:
                if self.fd is None or source.fd is None:
                    os.link(source.at(name), self.at(new_name))
                else:
                    os.link(name, new_name, src_dir_fd=source.fd, dst_dir_fd=self.fd, follow_symlinks=False)
            except OSError as error:
                if error.errno == errno.EEXIST:
                    raise
                # No second name here (another filesystem, or none allowed): copied below.
            else:
                if self.fd is None:
                    linked = os.lstat(self.at(new_name))
                else:
                    linked = os.stat(new_name, dir_fd=self.fd, follow_symlinks=False)
            if linked is not None and (linked.st_dev, linked.st_ino) == (checked.st_dev, checked.st_ino):
                return
            if linked is not None:
                self._unlink(new_name)
            with os.fdopen(os.dup(fd), "rb") as handle:
                handle.seek(0)
                self.copy_in(handle, new_name)
        finally:
            os.close(fd)

    def copy_in(self, handle, new_name, *, mode=None) -> None:
        """What *handle* reads, from where it stands, written into this
        folder as *new_name*: first as ``<new_name>.part``, made anew
        (:meth:`create`), at *mode* itself when one is given, then renamed
        into place."""
        new_name = plain_name(new_name)
        part = plain_name(new_name + ".part")
        with contextlib.suppress(FileNotFoundError):
            self._unlink(part)
        fd = self.create(part) if mode is None else self.create(part, mode, exact=True)
        done = False
        try:
            with os.fdopen(fd, "wb") as target:
                while True:
                    chunk = handle.read(_CHUNK)
                    if not chunk:
                        break
                    target.write(chunk)
            self.rename_entry(part, self, new_name)
            done = True
        finally:
            if not done:
                with contextlib.suppress(OSError):  # what the copy left goes
                    self._unlink(part)

    def _unlink(self, name) -> None:
        if self.fd is None:
            os.unlink(self.at(name))
        else:
            os.unlink(name, dir_fd=self.fd)

    def _unlinked(self, name) -> bool:
        """Whether :meth:`_unlink` removed *name*: not when it was gone
        already, nor when it stays."""
        try:
            self._unlink(name)
        except OSError:
            return False  # gone already, or it stays
        return True

    def remove(self, name, *, each=None) -> bool:
        """Remove *name* from this folder, wherever it leads: a file or a
        link as it is, a folder with everything in it, walked by descriptor
        and read one entry at a time (:func:`_empty`). *each*, when given, is
        called with no argument before each entry of the folder goes, every
        level down. What cannot be removed stays, as
        ``shutil.rmtree(ignore_errors=True)`` leaves it. Whether this call
        removed *name*."""
        name = plain_name(name)
        status = self.stat_entry(name)
        if status is None:
            return False
        if not stat.S_ISDIR(status.st_mode):
            return self._unlinked(name)
        try:
            folder = self.child(name)
        except LinkRefused:
            return self._unlinked(name)  # no longer a folder: removed as it is now
        with folder:
            _empty(folder, each=each)
        try:
            if self.fd is None:
                os.rmdir(self.at(name))
            else:
                os.rmdir(name, dir_fd=self.fd)
        except OSError:
            return False  # not empty: what stays keeps it
        return True

    def link_tree_in(self, source: "Folder", new_name) -> bool:
        """The folder *source*'s regular files put into a new folder
        *new_name* of this one: each fixed copy (:func:`fixed_copy`) given a
        second name by :meth:`link_in`, any other file copied as a file of
        its own (:meth:`copy_in`), handed to this folder's owner
        (:func:`_link_fixed_copy`); its folders made anew and handed to this
        folder's owner, links and anything else left out. Built under a
        temporary name and then renamed, so a copy stopped partway leaves
        none. Whether it put one: not when *new_name* is there already."""
        return self._tree_in(source, new_name, _link_entries)

    def copy_tree_in(self, source: "Folder", new_name, *, mode=None) -> bool:
        """The folder *source*'s regular files copied into a new folder
        *new_name* of this one, each a file of its own (:meth:`copy_in`),
        handed to this folder's owner, at *mode* itself when one is given;
        its folders, and what it leaves out, as :meth:`link_tree_in` makes
        and leaves them. Whether it put one: not when *new_name* is there
        already."""
        return self._tree_in(source, new_name, lambda read, built: _copy_entries(read, built, mode))

    def _tree_in(self, source: "Folder", new_name, fill) -> bool:
        """A new folder *new_name* of this one, filled from *source* by
        *fill* under a temporary name and then renamed, as
        :meth:`link_tree_in` says."""
        new_name = plain_name(new_name)
        if self.stat_entry(new_name) is not None:
            return False
        staging = f".{new_name}.{uuid.uuid4().hex[:8]}.partial"
        done = False
        try:
            with self.child(staging, create=True) as built:
                fill(source, built)
            if self.stat_entry(new_name) is not None:
                return False
            self.rename_entry(staging, self, new_name)
            done = True
            return True
        finally:
            if not done:
                self.remove(staging)

    def take(self, name) -> None:
        """Make *name* of this folder, and everything in it, this process's
        own, with no write for group or others, by descriptor: a folder before
        it is listed, then what it holds. A link, anything that is neither a
        folder nor a regular file, a file :meth:`open_fd` refuses, and a file
        of several names, whoever's it is, are removed."""
        status = self.stat_entry(name)
        if status is None:
            return
        uid, gid = os.geteuid(), os.getegid()
        if stat.S_ISDIR(status.st_mode):
            try:
                folder = self.child(name)
            except LinkRefused:
                self.remove(name)
                return
            with folder:
                if folder.fd is not None:
                    os.fchown(folder.fd, uid, gid)
                    os.fchmod(folder.fd, stat.S_IMODE(os.fstat(folder.fd).st_mode) & ~0o022)
                for entry in folder.entries():
                    folder.take(entry.name)
            return
        if not stat.S_ISREG(status.st_mode):
            self.remove(name)
            return
        if self.fd is None:
            return
        try:
            fd = self.open_fd(name)
        except NotARegularFile:
            self.remove(name)
            return
        try:
            opened = os.fstat(fd)
            if opened.st_nlink != 1:
                self.remove(name)
                return
            os.fchown(fd, uid, gid)
            os.fchmod(fd, stat.S_IMODE(opened.st_mode) & ~0o022)
        finally:
            os.close(fd)


def _again(folder: Folder) -> Folder:
    """A second descriptor of *folder*, for a walk of no names."""
    if folder.fd is None:
        return Folder(None, folder.path, owner=folder.owner, group=folder.group, account=folder.account,
                      depth=folder.depth)
    again = Folder(os.dup(folder.fd), folder.path, owner=folder.owner, group=folder.group,
                   account=folder.account, dev=folder.dev, depth=folder.depth)
    again.modes = folder.modes
    return again


def _empty(folder: Folder, *, each=None) -> None:
    """Remove what *folder* holds, each entry as it is read
    (:meth:`Folder.scan`): a folder with everything in it
    (:meth:`Folder.remove`, with *each*), anything else as it is. *each*,
    when given, is called with no argument before each entry goes. Read
    again once read through, until a reading removes nothing: an entry a
    filesystem's reading skips while others go is found by the next, and
    what cannot be removed ends it."""
    removed = True
    while removed:
        removed = False
        with contextlib.closing(folder.scan()) as listing:
            for entry in listing:
                if each is not None:
                    each()
                with contextlib.suppress(OSError):  # it stays, as the rest is removed
                    if entry.is_dir(follow_symlinks=False):
                        removed = folder.remove(entry.name, each=each) or removed
                    else:
                        removed = folder._unlinked(entry.name) or removed


def _link_entries(source: Folder, target: Folder) -> None:
    """Each regular file of *source* put into *target*, a second name of a
    fixed copy and a copy of any other file (:func:`_link_fixed_copy`), each
    folder made there and filled the same way, as *source* is read, one
    entry at a time (:meth:`Folder.scan`); links, anything else, and files
    :meth:`Folder.open_fd` refuses left out."""
    with contextlib.closing(source.scan()) as listing:
        for entry in listing:
            if entry.is_dir(follow_symlinks=False):
                try:
                    inner = source.child(entry.name)
                except LinkRefused:
                    continue  # no longer a folder: left out
                with inner, target.child(entry.name, create=True) as made:
                    _link_entries(inner, made)
            elif entry.is_file(follow_symlinks=False):
                with contextlib.suppress(NotARegularFile):  # left out
                    _link_fixed_copy(source, target, entry.name)


def _link_fixed_copy(source: Folder, target: Folder, name) -> None:
    """The file *name* of *source* put into *target* under the same name: a
    second name of it (:meth:`Folder.link_in`) when the file
    :meth:`Folder.open_fd` opened is a fixed copy (:func:`fixed_copy`) on
    *target*'s filesystem and the name made is of that file, else a copy of
    its own of what that descriptor reads (:meth:`Folder.copy_in`), made
    once. A file :meth:`Folder.open_fd` refuses raises
    :class:`NotARegularFile`."""
    with source.open_file(name) as handle:
        checked = os.fstat(handle.fileno())
        if fixed_copy(checked) and (target.dev is None or target.dev == checked.st_dev):
            target.link_in(source, name, name)
            linked = target.stat_entry(name)
            if linked is not None and (linked.st_dev, linked.st_ino) == (checked.st_dev, checked.st_ino):
                return
            target.remove(name)  # not the file checked: copied in its place
        target.copy_in(handle, name)


def _copy_entries(source: Folder, target: Folder, mode) -> None:
    """Each regular file of *source* copied into *target* as a file of its
    own (:meth:`Folder.copy_in`), at *mode* itself when one is given, each
    folder made there and filled the same way, as *source* is read, one
    entry at a time (:meth:`Folder.scan`); links, anything else, and files
    :meth:`Folder.open_fd` refuses left out."""
    with contextlib.closing(source.scan()) as listing:
        for entry in listing:
            if entry.is_dir(follow_symlinks=False):
                try:
                    inner = source.child(entry.name)
                except LinkRefused:
                    continue  # no longer a folder: left out
                with inner, target.child(entry.name, create=True) as made:
                    _copy_entries(inner, made, mode)
            elif entry.is_file(follow_symlinks=False):
                with contextlib.suppress(NotARegularFile):  # left out
                    with source.open_file(entry.name) as handle:
                        target.copy_in(handle, entry.name, mode=mode)


# -- the bases ------------------------------------------------------------


def open_base(path, *, account=None, create=False, owner=None, group=None) -> Folder:
    """The folder *path*, of this process's own, where a walk starts.

    With *account*, the execution account's uid where node code runs confined
    (:func:`confined_uid`), its real path is walked from the top folder by
    descriptor, following no link, and each folder on the way, and the folder
    itself, must be closed to that account and to every account of the range
    (:func:`why_open_to`): else :class:`LinkRefused` says which folder and
    why. Without one it is opened as it is named. With *create* it is made
    first when it is not there, with each folder above it that is not there
    either, each ``0755`` whatever the creation mask (:func:`_make_base`).
    *owner* and *group* are who what is made below it is handed to.
    """
    path = os.fspath(path)
    if create:
        _make_base(path, account=account)
    return _opened_base(path, account=account, owner=owner, group=group)


def _make_base(path, *, account) -> None:
    """Make the folder *path* when it is not there, and each folder above it
    that is not there either, this process's own, ``0755`` whatever the
    creation mask: the nearest folder above that is there opened as
    :func:`open_base` opens one with no account, then each made in the one
    above it by descriptor (:meth:`Folder.child`). With the execution account
    *account*, a mode that cannot be set raises an ``OSError`` that names the
    folder; without one the folder keeps the mode it was made with."""
    if not BY_DESCRIPTOR:
        os.makedirs(path, 0o755, exist_ok=True)
        return
    missing = []
    above = os.path.abspath(path)
    folder = None
    while folder is None:
        try:
            folder = _opened_base(above, account=None, owner=None, group=None)
        except FileNotFoundError:
            top = os.path.dirname(above)
            if top == above:
                raise
            missing.append(os.path.basename(above))
            above = top
    folder.account = account
    with contextlib.ExitStack() as made:
        made.enter_context(folder)
        for name in reversed(missing):
            folder = made.enter_context(folder.child(name, create=True, owner=None, group=None))


def _opened_base(path, *, account, owner, group) -> Folder:
    """The folder *path*, there already, opened as :func:`open_base` says."""
    if not BY_DESCRIPTOR:
        if not os.path.isdir(path):
            raise FileNotFoundError(errno.ENOENT, f"no folder {path}")
        return Folder(None, path, owner=owner, group=group, account=account)
    if account is None:
        fd = os.open(path, _BASE)
        return Folder(fd, path, owner=owner, group=group, dev=os.fstat(fd).st_dev)
    groups = _groups(account)
    real = os.path.realpath(path)
    fd = os.open(os.sep, _FOLDER)
    where = os.sep
    kept = False
    try:
        status = os.fstat(fd)
        for name in [part for part in real.split(os.sep) if part]:
            try:
                following = os.open(name, _FOLDER, dir_fd=fd)
            except OSError as error:
                if error.errno in _REFUSED:
                    raise LinkRefused(error.errno, f"not a folder: {os.path.join(where, name)}") from None
                raise OSError(error.errno, error.strerror, os.path.join(where, name)) from None
            following_status = os.fstat(following)
            reason = why_open_to(status, account, groups, next_owner=following_status.st_uid)
            os.close(fd)
            fd = following
            if reason:
                raise LinkRefused(errno.EPERM, f"the folder {where} {reason}")
            status, where = following_status, os.path.join(where, name)
        reason = why_open_to(status, account, groups)
        if reason:
            raise LinkRefused(errno.EPERM, f"the folder {where} {reason}")
        kept = True
        return Folder(fd, path, owner=owner, group=group, account=account, dev=status.st_dev)
    finally:
        if not kept:
            os.close(fd)


#: The base of the folders node code writes, beside the shared data folder.
SCRATCH_SUBDIR = "exec-scratch"


def scratch_base(shared_data_dir) -> str:
    """``exec-scratch``, beside the shared data folder: the base of every
    account's work folder, of runs' scratch folders and of pip's where node
    code runs confined."""
    return os.path.join(os.path.dirname(os.path.abspath(shared_data_dir)), SCRATCH_SUBDIR)


#: The folder of the base :func:`scratch_base` that holds every account's
#: work folder.
USERS = "users"


def prepare_holders(shared_data_dir, *, account=None, take=False) -> str:
    """Make the folders that hold every account's work folder and node
    libraries, beside the shared data folder: ``exec-scratch`` and its
    ``users`` (``0711``), and ``exec-overlays`` and its ``users`` (``0755``),
    at those modes whatever the creation mask, and, with *take*, this
    process's own. The folder that holds the shared data folder is reached
    first, as :func:`open_base` walks to it for the execution account
    *account*; each of these is then made or opened in it by descriptor,
    following no link, and a link or anything else that is not a folder
    raises :class:`LinkRefused`. With *account*, a mode or an owner that
    cannot be set raises an ``OSError`` that names the folder; without one
    the folder keeps the one it has. Returns the path of ``exec-scratch``."""
    from utk_curio.sandbox.isolation.supervisor import OVERLAY_SUBDIR

    scratch = scratch_base(shared_data_dir)
    if not BY_DESCRIPTOR:
        os.makedirs(scratch, exist_ok=True)
        return scratch
    holders = ((SCRATCH_SUBDIR, USERS, 0o711), (OVERLAY_SUBDIR, "users", 0o755))
    with open_base(os.path.dirname(scratch), account=account, create=True) as curio:
        for name, inner, mode in holders:
            with curio.child(name, create=True, mode=mode, owner=None, group=None) as holder:
                _settle(holder, mode, take=take)
                with holder.child(inner, create=True, mode=mode, owner=None, group=None) as held:
                    _settle(held, mode, take=take)
    return scratch


def _settle(folder: Folder, mode, *, take) -> None:
    """Give *folder* the mode *mode* and, with *take*, make it this process's
    own, as :func:`prepare_holders` says."""
    strict = folder.account is not None
    _set_mode(folder.fd, mode, folder.path, strict=strict)
    if not take:
        return
    try:
        os.fchown(folder.fd, 0, -1)
    except OSError as error:
        if strict:
            raise OSError(error.errno, f"cannot make {folder.path} the server's own: {error.strerror}") from None
        # No execution account: the folder keeps the owner it has.


def users_folder(base_path, *, account=_SAME) -> Folder:
    """``users/`` in the base *base_path* (``exec-scratch``), which holds
    every account's work folder: made ``0711`` when it is not there, and, with
    an execution account, closed to it as the base is."""
    account = confined_uid() if account is _SAME else account
    with open_base(base_path, account=account, create=True) as base:
        users = base.child(USERS, create=True, mode=0o711, owner=None, group=None)
    if account is not None and users.fd is not None:
        reason = why_open_to(os.fstat(users.fd), account, _groups(account))
        if reason:
            users.close()
            raise LinkRefused(errno.EPERM, f"the folder {users.path} {reason}")
    return users


def account_folder(shared_data_dir, key, *, owner=None, create=False, account=_SAME) -> Folder:
    """The work folder of the account *key*, ``exec-scratch/users/<key>/``,
    handed to *owner*; with *create* made ``0700`` when it is not there."""
    with users_folder(scratch_base(shared_data_dir), account=account) as users:
        return users.child(plain_name(key), create=create, mode=0o700 if create else None, owner=owner,
                           group=None)


#: For each account whose folders a run's preparation lays out, by its
#: storage key: the lock its preparations take in turn, and how many of them
#: are under way. An account's entry is here only while one is
#: (:func:`_preparing`).
_PREPARING: dict = {}
_PREPARING_GUARD = threading.Lock()


@contextlib.contextmanager
def _preparing(key):
    """Held while the folders of a run of the account *key* are laid out
    (:func:`prepare_account`, :func:`prepare_account_work`, and
    :func:`prepare_visitors_work`, whose folder is the shared guest
    account's): one preparation at a time for each account, so none removes
    a folder that another has just made for its run, on a check made before
    that folder was there. The sandbox prepares every run's folders, in its
    one process. The last of an account's preparations to end, as it
    returns or raises, takes the account's entry out of
    :data:`_PREPARING`."""
    with _PREPARING_GUARD:
        entry = _PREPARING.get(key)
        if entry is None:
            entry = _PREPARING[key] = [threading.Lock(), 0]
        entry[1] += 1
    try:
        with entry[0]:
            yield
    finally:
        with _PREPARING_GUARD:
            entry[1] -= 1
            if not entry[1]:
                del _PREPARING[key]


def prepare_account(path, *, owner=None, docs=None) -> str:
    """Make the work folder *path* (``exec-scratch/users/<key>``) ready for a
    run: made when it is not there, ``0700``, handed to *owner*, and holding a
    ``docs`` link to *docs*, all by descriptor. A link, or anything else that
    is not a folder, where the folder belongs is removed and a folder made in
    its place, one preparation of the account's folders at a time
    (:func:`_preparing`). A ``docs`` of the account's own that is not a link
    is left as it is. The folder is given its mode only when it has another:
    where an execution account is set, a mode that cannot be set then raises
    an ``OSError`` that names the folder. Returns *path*."""
    path = os.fspath(path)
    users_path, key = os.path.split(os.path.abspath(path))
    if os.path.basename(users_path) != USERS:
        raise ValueError(f"not an account's work folder: {path}")
    with _preparing(key), users_folder(os.path.dirname(users_path)) as users:
        try:
            work = users.child(key, create=True, mode=0o700, owner=owner)
        except LinkRefused:
            users.remove(key)
            work = users.child(key, create=True, mode=0o700, owner=owner)
        with work:
            if work.fd is not None:
                if stat.S_IMODE(os.fstat(work.fd).st_mode) != 0o700:
                    _set_mode(work.fd, 0o700, work.path, strict=users.account is not None)
                if owner is not None and owner != os.geteuid():
                    with contextlib.suppress(OSError):  # stays the server's
                        os.fchown(work.fd, owner, -1)
            if docs is not None:
                _link_docs(work, os.fspath(docs))
    return path


def _link_docs(work: Folder, target) -> None:
    """A ``docs`` link to *target* in *work*, unless something that is not a
    link holds the name. A link to elsewhere is replaced in one rename, so a
    run reading through it never finds it missing."""
    status = work.stat_entry("docs")
    if status is not None and not stat.S_ISLNK(status.st_mode):
        return
    if work.fd is None:
        link = work.at("docs")
        with contextlib.suppress(OSError):
            if status is None:
                os.symlink(target, link)
            elif os.readlink(link) != target:
                os.remove(link)
                os.symlink(target, link)
        return
    with contextlib.suppress(OSError):  # the run reads without it
        if status is None:
            os.symlink(target, "docs", dir_fd=work.fd)
            return
        if os.readlink("docs", dir_fd=work.fd) == target:
            return
        temporary = f"docs.{uuid.uuid4().hex}"
        try:
            os.symlink(target, temporary, dir_fd=work.fd)
            os.replace(temporary, "docs", src_dir_fd=work.fd, dst_dir_fd=work.fd)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=work.fd)


# -- each account's system account ----------------------------------------


#: The mode of an account's folder, ``users/<key>/``, where each account runs
#: as a system account of its own (``accounts.py``): its own, and its group,
#: which the runs of the editors it invited carry, passes through it to its
#: ``media`` folder by name and never lists it.
ACCOUNT_FOLDER_MODE = 0o710

#: The folder of an account's folder its runs work in, its own alone, ``0700``.
WORK = "work"

#: The modes, ``(folders, files)``, of what the server makes in an account's
#: folder there, its media folder's folders and files: its own, which its
#: group passes through and reads by name, and writes nothing in.
MEDIA_MODES = (0o710, 0o640)


def account_own_folder(shared_data_dir, key, uid, *, create=False) -> Folder:
    """The folder of the account *key*, ``exec-scratch/users/<key>/``, where
    each account runs as a system account of its own, *uid*: the account's,
    at :data:`ACCOUNT_FOLDER_MODE` (:func:`_account_folder_in`), made with
    *create* when it is not there. What is made in it, and in each folder
    below it reached from it, is handed to *uid* and its group at
    :data:`MEDIA_MODES`, and a file there is opened as one of *uid*'s
    (:meth:`Folder.open_fd`)."""
    scratch = scratch_base(shared_data_dir)
    with users_folder(scratch) as users:
        folder = _account_folder_in(users, key, uid, create=create, scratch=scratch)
    folder.owner = folder.group = folder.account = uid
    folder.modes = MEDIA_MODES
    return folder


def prepare_account_work(path, uid, *, docs=None) -> str:
    """Make the folder of an account, *path* (``exec-scratch/users/<key>``),
    ready for a run of its system account *uid*: the account's, at
    :data:`ACCOUNT_FOLDER_MODE` (:func:`_account_folder_in`), holding its
    :data:`MEDIA` folder, settled as the account's before the run, whoever
    made it (:func:`_account_media`), so the runs of the editors it invited
    pass through it to what the server keeps there, and its :data:`WORK`
    folder, its own alone at ``0700``, with a ``docs`` link to *docs* as
    :func:`prepare_account` lays one, all by descriptor. A link, or anything
    else that is not a folder, where ``media`` or ``work`` belongs is removed
    and a folder made in its place, one preparation of the account's folders
    at a time (:func:`_preparing`), so a folder another run of the account
    has just made is not removed; a ``media`` or ``work`` folder of another
    owner stops the run (:class:`LinkRefused`). Returns the path of ``work``,
    where the run works."""
    path = os.fspath(path)
    users_path, key = os.path.split(os.path.abspath(path))
    if os.path.basename(users_path) != USERS:
        raise ValueError(f"not an account's folder: {path}")
    scratch = os.path.dirname(users_path)
    with _preparing(key), users_folder(scratch) as users, \
            _account_folder_in(users, key, uid, create=True, scratch=scratch) as account:
        with _account_media(account, uid):
            pass
        try:
            work = account.child(WORK, create=True, mode=0o700, owner=uid, group=uid)
        except LinkRefused:
            account.remove(WORK)
            work = account.child(WORK, create=True, mode=0o700, owner=uid, group=uid)
        with work:
            settle_account_folder(work, uid, 0o700)
            if docs is not None:
                _link_docs(work, os.fspath(docs))
    return os.path.join(path, WORK)


def _account_folder_in(users: Folder, key, uid, *, create, scratch) -> Folder:
    """``<key>/`` in *users*, the folder of the account whose system account
    is *uid*, in the base *scratch* (``exec-scratch``): with *create*, made
    when it is not there, and a link or anything else that is not a folder
    there removed and a folder made in its place; then settled as the
    account's (:func:`settle_account_folder`). One of this process's own
    that holds anything, while the start's pass is not over, raises
    :class:`NotHandedOver` (:func:`_left_to_the_pass`): the pass alone hands
    it over, once it has walked it."""
    name = plain_name(key)
    try:
        folder = users.child(name, create=create, mode=ACCOUNT_FOLDER_MODE, owner=uid, group=uid)
    except LinkRefused:
        if not create:
            raise
        users.remove(name)
        folder = users.child(name, create=True, mode=ACCOUNT_FOLDER_MODE, owner=uid, group=uid)
    try:
        if _left_to_the_pass(folder, uid, scratch):
            raise NotHandedOver(
                errno.EPERM,
                f"the folder {folder.path} is the server's own and holds what the server's start has not "
                "handed to its account's system account yet; the server hands it over as it starts",
            )
        settle_account_folder(folder, uid, ACCOUNT_FOLDER_MODE)
    except OSError:
        folder.close()
        raise
    return folder


def _left_to_the_pass(folder: Folder, uid, scratch) -> bool:
    """Whether *folder*, the folder of the account whose system account is
    *uid*, is the start's pass's alone to hand over
    (``account_folders.hand_over_at_start``): this process's own, not the
    account's, holding anything, while the pass's mark
    (``account_folders.MARK``) is not in the base *scratch*, reached as
    *folder* was. One that holds nothing is not: the pass has nothing in it
    to walk. Its owner is read again once it is found to hold anything, for
    a run's preparation or a request that has just made the folder hands it
    to the account before it makes anything in it."""
    from utk_curio.sandbox.isolation import account_folders

    if folder.fd is None:
        return False
    owner = os.fstat(folder.fd).st_uid
    if owner == uid or owner != os.geteuid():
        return False
    with contextlib.closing(folder.scan()) as listing:
        if next(listing, None) is None:
            return False
    owner = os.fstat(folder.fd).st_uid
    if owner == uid or owner != os.geteuid():
        return False
    with open_base(scratch, account=folder.account) as base:
        return base.stat_entry(account_folders.MARK) is None


#: The folder of an account's folder that holds what the server keeps for
#: it, at :data:`MEDIA_MODES` (``media_dirs``).
MEDIA = "media"


def _account_media(account: Folder, uid) -> Folder:
    """:data:`MEDIA` in *account*, the folder of the account whose system
    account is *uid*, settled as the account's at ``MEDIA_MODES[0]``
    (:func:`_settled_folder`), whoever made it, the server or a run of the
    account under its own mask, so that its group passes through it by
    name. One of another owner raises :class:`LinkRefused`."""
    return _settled_folder(account, MEDIA, uid, MEDIA_MODES[0])


def _settled_folder(parent: Folder, name, uid, mode) -> Folder:
    """The folder *name* in *parent*: made when it is not there, a link or
    anything else that is not a folder there removed and a folder made in
    its place, and settled as the account *uid*'s at *mode*
    (:func:`settle_account_folder`), whoever made it. One of another owner
    raises :class:`LinkRefused`, and is left closed."""
    try:
        folder = parent.child(name, create=True, mode=mode, owner=uid, group=uid)
    except LinkRefused:
        parent.remove(name)
        folder = parent.child(name, create=True, mode=mode, owner=uid, group=uid)
    try:
        settle_account_folder(folder, uid, mode)
    except OSError:
        folder.close()
        raise
    return folder


def settle_account_folder(folder: Folder, uid, mode) -> None:
    """Make *folder* the account *uid*'s, its group *uid*'s, at *mode*, by
    descriptor: one of this process's own is handed over, and one of any
    other owner raises :class:`NotHandedOver`, so nothing of the account's
    is made, run or read there until the server's start hands it over."""
    if folder.fd is None:
        return
    status = os.fstat(folder.fd)
    if status.st_uid not in (uid, os.geteuid()):
        raise NotHandedOver(
            errno.EPERM,
            f"the folder {folder.path} belongs to uid {status.st_uid}, not to its account's system "
            "account; the server hands it over as it starts",
        )
    if (status.st_uid, status.st_gid) != (uid, uid):
        os.fchown(folder.fd, uid, uid)
    if stat.S_IMODE(status.st_mode) != mode:
        os.fchmod(folder.fd, mode)


#: The folder of the shared guest account's media folder that every hosted
#: guest's run works in, and that holds each hosted guest's own folder
#: (``media_dirs.VISITORS``, ``media_dirs.derived_names``).
VISITORS = "visitors"


def prepare_visitors_work(shared_data_dir, uid, *, docs=None) -> str:
    """Make the hosted guests' folder ready for a run of their system
    account *uid* (``accounts.VISITORS``): :data:`VISITORS` in the shared
    guest account's media folder, ``users/guest/media/``, which is settled
    first as the account's (:func:`_account_media`), so their account passes
    through it by the account's group, whoever made it; the hosted guests'
    account's alone at ``0700`` (:func:`_settled_folder`), with a ``docs``
    link to *docs* as :func:`prepare_account` lays one, all by descriptor.
    A link, anything else that is not a folder, or a folder of another
    owner, such as one a run of the shared guest account made, where it
    belongs is removed with what it holds, and a folder made in its place
    and settled as theirs; one of another owner there still raises
    :class:`LinkRefused`, so their run stops. One preparation of the shared
    guest account's folders at a time (:func:`_preparing`), so the folder
    one hosted guest's run has just made is never removed for another's.
    Returns its path, where the run works and makes its run's folder."""
    from utk_curio.sandbox.isolation import accounts

    with _preparing(accounts.GUEST_KEY), \
            account_own_folder(shared_data_dir, accounts.GUEST_KEY, accounts.BASE, create=True) as guest, \
            _account_media(guest, accounts.BASE) as media:
        try:
            work = _settled_folder(media, VISITORS, uid, 0o700)
        except LinkRefused:
            media.remove(VISITORS)
            work = _settled_folder(media, VISITORS, uid, 0o700)
        with work:
            if docs is not None:
                _link_docs(work, os.fspath(docs))
            return work.path


def new_folder(base_path, prefix, *, owner=None, group=None) -> tuple[Folder, str]:
    """A new folder of a random name starting with *prefix* in the base
    *base_path*, made ``0700`` whatever the creation mask where the platform
    has descriptor-relative calls, then handed to *owner* and *group*, as
    :meth:`Folder.child` makes one: open, and its path, for a process of
    that account."""
    with open_base(base_path, account=confined_uid(), create=True) as base:
        for _attempt in range(100):
            name = f"{prefix}{uuid.uuid4().hex[:8]}"
            try:
                if base.fd is None:
                    os.mkdir(base.at(name), 0o700)
                else:
                    os.mkdir(name, 0o700, dir_fd=base.fd)
            except FileExistsError:
                continue
            folder = base.child(name)
            folder.owner, folder.group = owner, group
            if folder.fd is not None:
                try:
                    _set_mode(folder.fd, 0o700, folder.path, strict=folder.account is not None)
                    folder._hand_over(folder.fd, owner, group)
                except OSError:
                    folder.close()
                    raise
            return folder, folder.path
    raise FileExistsError(errno.EEXIST, f"no new folder in {base_path}")


def pip_folder(shared_data_dir, *, owner=None, group=None) -> tuple[Folder, str]:
    """A new folder for pip to install into as *owner* and *group*
    (:func:`new_folder`): in ``exec-scratch``, beside the shared data folder
    and on the filesystem of the trees pip installs for, where node code
    runs confined (:func:`confined_uid`); in the system's temporary folder
    anywhere else."""
    if confined_uid() is not None:
        return new_folder(scratch_base(shared_data_dir), "pip-", owner=owner, group=group)
    return new_folder(tempfile.gettempdir(), "curio-pip-target-", owner=owner, group=group)


def take_tree(source: Folder, target_path) -> list:
    """Move each entry of *source*, a folder pip wrote as the account it ran
    as (:func:`pip_folder`), into the folder *target_path*, which only this
    process writes, by
    descriptor, and make what moved this process's own with no write for
    group or others (:meth:`Folder.take`): a file of several names is
    removed. An entry the target holds already stays as it is, and the one
    from *source* is left there. Returns the names left."""
    left = []
    with open_base(target_path, create=True) as target:
        for entry in source.entries():
            if target.stat_entry(entry.name) is not None:
                left.append(entry.name)
                continue
            try:
                source.rename_entry(entry.name, target, entry.name)
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
                _copy_entry(source, target, entry.name)
            target.take(entry.name)
    return left


def _copy_entry(source: Folder, target: Folder, name) -> None:
    """*name* of *source* copied into *target*, where the two are on
    different filesystems: folders made and copied as they are read, one
    entry at a time (:meth:`Folder.scan`), regular files copied, anything
    else left out."""
    status = source.stat_entry(name)
    if status is None:
        return
    if stat.S_ISDIR(status.st_mode):
        try:
            inner = source.child(name)
        except LinkRefused:
            return
        with inner, target.child(name, create=True, owner=None, group=None) as made:
            with contextlib.closing(inner.scan()) as listing:
                for entry in listing:
                    _copy_entry(inner, made, entry.name)
    elif stat.S_ISREG(status.st_mode):
        with contextlib.suppress(NotARegularFile):  # left out
            with source.open_file(name) as handle:
                target.copy_in(handle, name)


def anchor_findings(shared_data_dir, account) -> list:
    """What keeps the folders node code writes from being reached safely,
    in words, for the sandbox's start: each folder on the way to
    ``exec-scratch`` and ``exec-scratch/users`` must be closed to the
    execution account *account*, and ``fs.protected_hardlinks`` may not be
    0 (:func:`protected_hardlinks`). Empty when both hold, or with no
    account."""
    if account is None or not BY_DESCRIPTOR:
        return []
    findings = []
    try:
        users_folder(scratch_base(shared_data_dir), account=account).close()
    except LinkRefused as refused:
        findings.append(
            f"{refused.strerror or refused}. Curio starts only when no folder on the way to "
            f"{scratch_base(shared_data_dir)}, and no folder in it that holds the accounts' work "
            "folders, is the execution account's or can be written by it."
        )
    if protected_hardlinks() == 0:
        findings.append(
            "fs.protected_hardlinks is 0 on this system: isolated runs need it at 1 "
            "(on the host: sysctl -w fs.protected_hardlinks=1, and a file in /etc/sysctl.d to keep it)."
        )
    return findings


# -- what a folder holds --------------------------------------------------


def folders_in(path, *, account=None) -> list[str]:
    """The names of the folders in the folder *path*, sorted, listed by
    descriptor while it is open (:meth:`Folder.folders`): a link, and
    anything else that is not a folder, is left out. *path* is opened as
    :func:`open_base` opens it for *account*; none when it is not there or
    is not a folder, or when :func:`open_base` refuses it
    (:class:`LinkRefused`)."""
    try:
        with open_base(path, account=account) as folder:
            return sorted(folder.folders())
    except (FileNotFoundError, NotADirectoryError, LinkRefused):
        return []


class _Answer:
    """An answer of a sweep's for what it did not read (:class:`Sweep`),
    false as a test, so ``if not found`` meets both answers."""

    def __init__(self, name):
        self.name = name

    def __bool__(self):
        return False

    def __repr__(self):
        return self.name


#: A sweep's answer for what is not there: nothing has the name, or a name
#: on the way is not a folder (:class:`Sweep`).
GONE = _Answer("GONE")

#: A sweep's answer for what it could not read (:class:`Sweep`).
NOT_READ = _Answer("NOT_READ")


class NotReadWhole(OSError):
    """What a listing raises once it is over when its caller gave it no
    sweep and its own could not read all it went through
    (``media_dirs.run_folders``): the caller then knows the listing gave
    less than there is."""


class Sweep:
    """One pass over the folders node code writes that goes on past what it
    cannot read. Each open, listing, status, read, change and removal of the
    pass is made through it, by descriptor (:class:`Folder`), and it meets
    each error itself, answering:

    - what it read, as it is: a folder open by descriptor, an entry, a
      status, a file's bytes or a file held open;
    - :data:`GONE` when nothing has the name, or a name on the way is not a
      folder (``FileNotFoundError``, ``NotADirectoryError``);
    - :data:`NOT_READ` for any other error: a link, and anything else the
      module does not take (:class:`LinkRefused`), a folder not handed over
      yet among them, and an error it does not expect, refused or out of
      open files among them.

    Each :data:`NOT_READ` but a :class:`LinkRefused` counts one in
    :attr:`unread`, so a caller tells a pass that read all it went through
    from one that did not; a link is not counted, as no walk takes one. A
    listing and a walk leave out what they cannot read, with what is in it,
    and count it the same way, and a removal counts what stays once removed
    (:meth:`removed`). The callers go on to the next entry and the next
    account, and remove only what the sweep read."""

    def __init__(self, unread=None):
        #: How many things the sweep could not read, or could not remove
        #: (:meth:`removed`), as a list of one number, which a caller may
        #: give to count several sweeps together.
        self.unread = [0] if unread is None else unread

    def _not_read(self, error):
        """The answer for *error*, counted as :class:`Sweep` says."""
        if isinstance(error, (FileNotFoundError, NotADirectoryError)):
            return GONE
        if not isinstance(error, LinkRefused):
            self.unread[0] += 1
        return NOT_READ

    def opened(self, opener, *args, **kwargs):
        """The folder *opener*, a function that opens one
        (:func:`open_base`, ``media_dirs.media_folder``), opens with *args*
        and *kwargs*; :data:`GONE` too for a name that names no folder there
        can be (``ValueError``: a key that names no account)."""
        try:
            return opener(*args, **kwargs)
        except ValueError:
            return GONE  # no folder of that name can be there
        except OSError as error:
            return self._not_read(error)

    def reached(self, folder, names):
        """The folder *names*, one below the other, below *folder*
        (:meth:`Folder.reach`)."""
        try:
            return folder.reach(names)
        except OSError as error:
            return self._not_read(error)

    def status(self, folder, name):
        """The status of *name* in *folder*, a link's own for a link
        (:meth:`Folder.stat_entry`)."""
        try:
            found = folder.stat_entry(name)
        except OSError as error:
            return self._not_read(error)
        return GONE if found is None else found

    def listed(self, folder, *, budget=None):
        """The entries of *folder*, as ``os.DirEntry`` items, one at a time
        while it is open (:meth:`Folder.scan`), so no folder is held whole:
        ask each with ``follow_symlinks=False``. *budget*, a list of one
        number, counts the entries read, so listings and walks may share it:
        it is looked at before each entry is read, so a spent one, below
        zero, lists nothing, and the listing ends once it is spent. A folder
        that cannot be listed gives what it gave until then."""
        listing = folder.scan()
        try:
            while budget is None or budget[0] >= 0:
                try:
                    entry = next(listing)
                except StopIteration:
                    return
                except OSError as error:
                    self._not_read(error)
                    return  # a folder that cannot be listed gives what it gave
                if budget is not None:
                    budget[0] -= 1
                    if budget[0] < 0:
                        return
                yield entry
        finally:
            listing.close()

    def folder_names(self, folder):
        """The names of the folders *folder* holds, one at a time while it
        is open (:meth:`listed`): a link, and anything else that is not a
        folder, left out, and an entry whose kind cannot be read left out
        and counted."""
        with contextlib.closing(self.listed(folder)) as listing:
            for entry in listing:
                try:
                    if not entry.is_dir(follow_symlinks=False):
                        continue  # a link, or anything else that is not a folder
                except OSError as error:
                    self._not_read(error)
                    continue  # its kind cannot be read
                yield entry.name

    def statuses(self, folder, *, budget=None):
        """Each entry of *folder* whose status can be read when it is read,
        as ``(name, status)``, its status read without following a link and
        without opening it, one entry at a time (:meth:`listed`, which takes
        *budget*): an entry gone since it was listed is left out, and one
        whose status cannot be read for another reason is left out and
        counted."""
        with contextlib.closing(self.listed(folder, budget=budget)) as listing:
            for entry in listing:
                try:
                    status = entry.stat(follow_symlinks=False)
                except OSError as error:
                    self._not_read(error)
                    continue  # gone since it was listed, or its status cannot be read: left out
                yield entry.name, status

    def read(self, folder, name):
        """The bytes of the regular file *name* in *folder*, read whole by
        descriptor (:meth:`Folder.open_file`): for the small files the
        server writes beside a saved output's data, its record of the runs'
        folders its rows name (``media_records.account_folders``). Anything
        it does not open as a regular file, a link or a named pipe among it
        (:class:`NotARegularFile`), answers :data:`NOT_READ` and counts, as
        an error does."""
        try:
            with folder.open_file(name) as handle:
                return handle.read()
        except OSError as error:
            return self._not_read(error)

    def held(self, folder, name):
        """The regular file *name* in *folder*, open by descriptor to read
        (:meth:`Folder.open_file`), as a file object its caller closes: for
        a change of its group and mode on that descriptor (:meth:`grouped`).
        Anything it does not open as a regular file, a link or a named pipe
        among it (:class:`NotARegularFile`), answers :data:`NOT_READ` and
        counts, as an error does."""
        try:
            return folder.open_file(name)
        except OSError as error:
            return self._not_read(error)

    def grouped(self, fd, uid, mode) -> bool:
        """Whether what the descriptor *fd* holds, a folder the sweep opened
        or a file it holds (:meth:`held`), was given the group *uid* and the
        mode *mode*, on that descriptor, as a run's folder a saved output
        records is opened to the group of the account whose system account
        is *uid* (``account_folders.open_run_folders``): only when it is that
        account's. False when it is another owner's, when it has both
        already, and when a change meets an error, which counts as
        :class:`Sweep` says."""
        try:
            status = os.fstat(fd)
            if status.st_uid != uid:
                return False
            changed = False
            if status.st_gid != uid:
                os.fchown(fd, -1, uid)
                changed = True
            if stat.S_IMODE(status.st_mode) != mode:
                os.fchmod(fd, mode)
                changed = True
        except OSError as error:
            self._not_read(error)
            return False
        return changed

    def removed(self, folder, name, *, each=None, stays=None) -> bool:
        """Whether *name* of *folder* is gone once removed with everything
        in it, wherever it leads (:meth:`Folder.remove`, which calls *each*,
        when given, before each entry in it goes), looked up again
        (:meth:`status`): False while it stays, and when the removal or the
        look-up meets an error, which counts as :class:`Sweep` says. A
        removal leaves what it cannot remove without raising, an entry in
        the folder among it, so what stays once removed, as the removal
        left it, counts one in :attr:`unread` too, as what the sweep could
        not remove; or, with *stays*, a list, *name* goes there instead, for
        a caller that says itself why each stays
        (``account_folders._remove_entries_of``)."""
        try:
            folder.remove(name, each=each)
        except FileNotFoundError:
            pass  # gone already, or while it was removed
        except OSError as error:
            self._not_read(error)
            return False
        found = self.status(folder, name)
        if found is GONE:
            return True
        if found is not NOT_READ:  # it stays: a look-up that failed is counted already
            if stays is None:
                self.unread[0] += 1
            else:
                stays.append(name)
        return False

    def walked(self, folder, *, budget=None, too_deep_spends=False):
        """*folder* and each folder and regular file below it, every level
        down, as ``(names, status)``: its names below *folder*, ``()`` for
        *folder* itself, which comes first, and its status, read without
        following a link and without opening a file: a folder's from the
        descriptor it was opened by (:attr:`Folder.opened`), a file's from
        its entry.

        Each folder is opened by descriptor from the one above it
        (:meth:`Folder.child`), so a link, anything that is neither a folder
        nor a regular file, a folder on another filesystem or more than
        :data:`DEPTH` folders deep, a folder that cannot be opened or
        listed, and an entry whose kind or details cannot be read are left
        out, with what is in them. Each is read one entry at a time while it
        is open (:meth:`listed`), never whole, so a walk holds two
        descriptors for each level it is down. *budget*, a list of one
        number, counts the entries read, so walks may share it: once it is
        spent, below zero, the walk ends, and a walk with a spent one lists
        nothing. With *too_deep_spends*, for a budget of one walk's own, the
        first folder more than :data:`DEPTH` folders deep spends the budget
        instead, so the walk ends as one that read more than its budget;
        never for a budget walks share, which one deep tree would spend for
        every walk after it. Each folder it cannot open or list for another
        reason than that it is gone or is not one a walk takes (a link,
        another filesystem), and each entry of a folder it lists whose kind
        or details it cannot read for another reason than that it is gone,
        counts one in :attr:`unread`, so a caller knows the walk did not
        read all
        (``test_a_walk_counts_an_entry_whose_details_it_cannot_read_as_unread``);
        so does *folder*'s own status when it cannot be read, and the walk
        then gives nothing."""
        try:
            if folder.fd is None:
                own = os.stat(folder.path)
            else:
                own = os.fstat(folder.fd)
        except OSError as error:
            self._not_read(error)
            return  # its own status cannot be read: nothing of it is given
        yield (), own
        yield from self._walk_below(folder, (), budget, too_deep_spends)

    def _walk_below(self, folder: Folder, names, budget, too_deep_spends):
        """:meth:`walked` below *folder*, whose names are *names*: anything
        that is neither a folder nor a regular file is left out by its
        entry's type alone, unread."""
        with contextlib.closing(self.listed(folder, budget=budget)) as listing:
            for entry in listing:
                found = (*names, entry.name)
                try:
                    if entry.is_file(follow_symlinks=False):
                        status = entry.stat(follow_symlinks=False)
                    elif entry.is_dir(follow_symlinks=False):
                        status = None
                    else:
                        continue  # neither a folder nor a regular file
                except OSError as error:
                    self._not_read(error)
                    continue  # gone since it was listed, or its kind or details cannot be read: left out
                if status is not None:
                    if stat.S_ISREG(status.st_mode):
                        yield found, status
                    continue
                if folder.depth >= DEPTH:
                    if too_deep_spends and budget is not None:
                        budget[0] = -1  # the walk ends as one that read more than its budget
                        return
                    continue  # more than DEPTH folders deep: left out, with what is in it
                inner = self.reached(folder, [entry.name])
                if not inner:
                    continue  # no longer a folder there, not one a walk takes, or one it cannot open
                with inner:
                    status = inner.opened
                    if status is None:
                        try:
                            status = entry.stat(follow_symlinks=False)  # a folder opened by path
                        except OSError as error:
                            self._not_read(error)
                            continue  # gone since it was listed, or its details cannot be read
                    yield found, status
                    yield from self._walk_below(inner, found, budget, too_deep_spends)


def statuses(folder: Folder, *, budget=None):
    """Each entry of *folder* whose status can be read when it is read, as
    ``(name, status)`` (:meth:`Sweep.statuses`, through a sweep of its own):
    an entry gone since it was listed, and one whose status cannot be read
    for another reason, refused among them, are left out. *budget* is as
    :meth:`Sweep.listed` takes it. A folder that cannot be listed gives what
    it gave until then."""
    return Sweep().statuses(folder, budget=budget)


def walk(folder: Folder, *, budget=None, too_deep_spends=False, unread=None):
    """*folder* and each folder and regular file below it, every level down,
    as ``(names, status)`` (:meth:`Sweep.walked`, *budget* and
    *too_deep_spends* as it takes them), through a sweep of its own. With
    *unread*, a list of one number, that sweep counts there what it could
    not read (:attr:`Sweep.unread`), so a caller knows the walk did not read
    all
    (``test_a_walk_counts_an_entry_whose_details_it_cannot_read_as_unread``)."""
    return Sweep(unread).walked(folder, budget=budget, too_deep_spends=too_deep_spends)


def make_link(folder: Folder, name, target) -> None:
    """A link *name* in *folder* to *target*, made by descriptor, in place
    of nothing: a name that is there already raises ``FileExistsError``, and
    one that is not a plain name :class:`LinkRefused`. The link is this
    process's; what it leads to is not reached."""
    name = plain_name(name)
    if folder.fd is None:
        os.symlink(target, folder.at(name))
        return
    os.symlink(target, name, dir_fd=folder.fd)


# -- paths named for a run -------------------------------------------------


def path_for_child(folder, *names) -> str:
    """The path of *names*, one below the other, in the folder *folder*, for
    a process that runs node code to open: a string named with no filesystem
    call. Each of *names* is one plain name (:func:`plain_name`); anything
    else raises :class:`LinkRefused`."""
    return os.path.join(os.fspath(folder), *(plain_name(name) for name in names))
