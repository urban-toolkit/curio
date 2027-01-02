"""Files of the server's own that runs read through names of theirs: the sandbox
links each into a run's folder (``exec_folders.Folder.link_in``). So anyone may
read the file, and its folder is what is closed to all but the servers
(``hardening.HARDLINK_SOURCES``)."""

from __future__ import annotations

import contextlib
import os
import uuid
from pathlib import Path

from utk_curio.backend.app.common.owner_only_file import ensure_private_dir
from utk_curio.sandbox.isolation import exec_folders

#: How the name of an unfinished file ends.
PART = ".part"


def write_whole(root: Path, folder: Path, name: str, data: bytes) -> None:
    """Write *data* as the file *name* of *folder*, in *root*, the folder that is
    closed. It is there whole or not at all: written beside its place, flushed to
    disk and renamed into it. Raises the system's ``OSError``, and leaves
    nothing."""
    part = f".{name}.{uuid.uuid4().hex}{PART}"
    ensure_private_dir(root)
    with exec_folders.open_base(folder, create=True) as place:
        try:
            fd = place.create(part, exec_folders.FIXED_MODE, exact=True)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            place.rename_entry(part, place, name)
        except BaseException:
            with contextlib.suppress(OSError):
                place.remove(part)
            raise
