"""What Curio keeps of the runs that servers computed for it, in
``<state>/server-runs/`` (``common/server_runs.root``), once for all accounts.

``files/<2f>/<sha256>`` is a file of a run, which the sandbox links into each
run of a node that reads it (``common/server_runs.file_at``). Each run that
reads a file sets its time, and the sweep of the runs' outputs removes those no
run read for ``runs/kept.py``'s ``KEPT_DAYS``. Together they never have more than
:data:`MOST_HELD` bytes: a run takes the room of what it is to download first
(:func:`take_room`), which those unread the longest make.

``asked/<output>.json`` is a note of what a server last answered a run about: the
setup that run read from its input, the stored output of that name, with the
package whose node asked. Only a lookup of what the server has now reads it
(``run_servers.seen``), so as not to read the output again. The sweep removes a
note once no output has its name.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import stat
import time
from collections.abc import Callable, Collection, Iterator
from pathlib import Path

from utk_curio.backend.app.common import linked_files, owner_only_file, shared_budgets
from utk_curio.backend.app.datasets.domain.output_names import is_output_name
from utk_curio.common import server_runs

#: The most bytes of files here, those under way included.
MOST_HELD = 10 * 1024 ** 3
#: The bytes each run that downloads now took the room of, in all of this Curio's
#: processes. Held while one looks whether there is room.
_COMING = shared_budgets.State("server-runs-room")

#: How long what was just used stays, whatever else is true of it: a run that
#: found a file here has yet to link it, and another may still write one.
LATE_S = 60 * 60


def use(sha256: str, size: int) -> bool:
    """Whether the file *sha256*, of *size* bytes, is here for the run that asks,
    which reads it now."""
    path = server_runs.file_at(sha256)
    try:
        if path.stat().st_size != size:
            return False
        os.utime(path)
        return True
    except OSError:
        return False


class NoRoom(Exception):
    """What a run is to download does not fit here, whatever else may go."""


def take_room(size: int) -> Callable[[], None]:
    """Take the room of the files a run is to download, of *size* bytes
    together; what gives it back, once none of them is still written. Until then
    each that came counts twice, so there is never more here than is counted.
    Raises :class:`NoRoom`, and the system's ``OSError``."""
    own = secrets.token_hex(8)
    with _COMING.held() as coming:
        most = MOST_HELD - size - sum(coming.values())
        if most < 0 or _sweep_files(most)[1] > most:
            raise NoRoom
        coming[own] = size

    def give_back() -> None:
        with _COMING.held() as coming:
            coming.pop(own, None)
    return give_back


def keep(sha256: str, data: bytes) -> None:
    """Put a file here, whose room its run took. Raises the system's
    ``OSError``."""
    path = server_runs.file_at(sha256)
    linked_files.write_whole(server_runs.root(), path.parent, path.name, data)


def note(name: str, asked: dict) -> None:
    """Write down what a run *asked* about by its input, the output *name*."""
    if is_output_name(name) and noted(name) != asked:
        owner_only_file.ensure_private_dir(server_runs.root())
        owner_only_file.ensure_private_dir(_note_of(name).parent)
        owner_only_file.write_json(_note_of(name), asked, compact=True)


def noted(name: str | None) -> dict | None:
    """What a run asked about by its input *name*, or None when none did."""
    if not is_output_name(name):
        return None
    try:
        return json.loads(_note_of(name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def sweep(outputs: Callable[[], Collection[str]]) -> int:
    """Remove the files and the notes whose time is over; how many went. The
    names of the *outputs* there are, are asked only when there is a note."""
    now, (removed, _held) = time.time(), _sweep_files(MOST_HELD)
    notes = [path for path, status in _listed("asked/*") if now - status.st_mtime > LATE_S]
    there = outputs() if notes else ()
    return removed + sum(_removed(path) for path in notes if path.stem not in there)


def _sweep_files(most: int) -> tuple[int, int]:
    """Remove the files whose time is over and, while all have more than *most*
    bytes, those unread the longest, but none that a run asked for in the last
    hour (:data:`LATE_S`): how many went, and the bytes that stay."""
    from utk_curio.backend.app.runs.kept import KEPT_DAYS

    now, removed = time.time(), 0
    files = sorted((status.st_mtime, status.st_size, path) for path, status in _listed("files/*/*"))
    held = sum(size for _, size, _ in files)
    for used, size, path in files:
        over = held > most or path.name.endswith(linked_files.PART)
        if now - used > (LATE_S if over else KEPT_DAYS * 24 * 60 * 60) and _removed(path, used):
            held, removed = held - size, removed + 1
    return removed, held


def _note_of(name: str) -> Path:
    return server_runs.root() / "asked" / f"{name}.json"


def _listed(pattern: str) -> Iterator[tuple[Path, os.stat_result]]:
    for path in server_runs.root().glob(pattern):
        with contextlib.suppress(OSError):  # gone since it was listed
            status = path.lstat()
            if stat.S_ISREG(status.st_mode):
                yield path, status


def _removed(path: Path, used: float | None = None) -> bool:
    """Whether *path* went. A file that a run asked for since it was listed, with
    the time *used*, stays."""
    try:
        if used is not None and path.lstat().st_mtime != used:
            return False
        path.unlink()
        return True
    except OSError:  # gone already, or it stays until the next sweep
        return False
