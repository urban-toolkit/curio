"""A disk with no room left in some folders, for the tests of what each copy
of a dataset's files says when it finds none.

The fault is ENOSPC at the lowest write a copy makes, or the number a test
gives in its place (:class:`NoRoom`'s *number*: EDQUOT for no room within a
quota, EIO for an input or output error), and only for a file in the folders
given, the receiving store:

- ``shutil.copyfile``, which ``shutil.copy2`` looks up each time it runs, and
  so every ``shutil.copytree``: the target is made, as the real copy makes it
  before its first write, then ``OSError(ENOSPC)`` naming both files, as the
  real copy raises it. ``shutil.copytree`` gathers that into the
  ``shutil.Error`` a full disk gives it, with no errno.
- the raw write of a file opened by descriptor there and written through
  ``os.fdopen`` (``exec_folders.Folder.copy_in``, an Apply's copy of a
  collection's cached files): ``OSError(ENOSPC)`` with no name, as a file's
  write raises it on a full disk, at the write or when the file is closed.

Every other read and write goes on as it would.
"""
from __future__ import annotations

import errno
import io
import os
import shutil
import sys


def fd_path(fd) -> str | None:
    """The path the open file *fd* has, where the system says it; else None."""
    try:
        if sys.platform.startswith("linux"):
            return os.readlink(f"/proc/self/fd/{fd}")
        import fcntl

        named = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))
        return os.fsdecode(named.split(b"\0", 1)[0])
    except (OSError, AttributeError, ImportError):
        return None


class NoRoom:
    """No room left in *folders*, once :meth:`fill` is called, until
    :meth:`empty` is: each write there fails with *number*, ENOSPC unless a
    test gives another. ``failed`` lists each write it failed, by its kind and
    file name."""

    def __init__(self, monkeypatch, number: int = errno.ENOSPC):
        self.number = number
        self.folders: list[str] = []
        self.failed: list[tuple[str, str]] = []
        self._copyfile = shutil.copyfile
        self._fdopen = os.fdopen
        monkeypatch.setattr(shutil, "copyfile", self._no_room_to_copy)
        monkeypatch.setattr(os, "fdopen", self._no_room_to_write)

    def fill(self, *folders) -> NoRoom:
        """No room left in each of *folders* from now on."""
        self.folders = [os.path.realpath(folder) for folder in folders]
        return self

    def empty(self) -> None:
        """Room again everywhere."""
        self.folders = []

    def holds(self, path) -> bool:
        """Whether *path* lies in a folder with no room left."""
        if path is None:
            return False
        path = os.path.realpath(path)
        return any(path == folder or path.startswith(folder + os.sep) for folder in self.folders)

    def _no_room_to_copy(self, source, target, *args, **kwargs):
        target_path = os.fspath(target)
        if not self.holds(os.path.dirname(os.path.abspath(target_path))):
            return self._copyfile(source, target, *args, **kwargs)
        with open(target_path, "wb"):
            pass  # made, as the real copy makes its target before its first write
        self.failed.append(("copyfile", os.path.basename(target_path)))
        raise OSError(self.number, os.strerror(self.number), os.fspath(source), None, target_path)

    def _no_room_to_write(self, fd, mode="r", *args, **kwargs):
        if not any(flag in mode for flag in "wax+") or not self.holds(fd_path(fd)):
            return self._fdopen(fd, mode, *args, **kwargs)
        full = self

        class _Full(io.FileIO):
            def write(self, data):
                full.failed.append(("write", os.path.basename(fd_path(self.fileno()) or "")))
                raise OSError(full.number, os.strerror(full.number))

        raw = _Full(fd, "w", closefd=True)
        buffered = io.BufferedWriter(raw, buffer_size=raw._blksize if raw._blksize > 1 else io.DEFAULT_BUFFER_SIZE)
        if "b" in mode:
            return buffered
        return io.TextIOWrapper(buffered, encoding=kwargs.get("encoding") or "utf-8")
