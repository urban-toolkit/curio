"""The folders and files outside Curio that a Python node names, as
``curio_data_path("<path>")``, and what is there.

Something else writes there: a simulation, sensors, a nightly export. Curio
looks at each as the dataflow opens (``runs/reopen.py``) and in a run at the
node's own turn, right before its code starts (``node_exec.py``, ``runner.py``).
A node's result is kept under what its run saw (``runs/kept.py``), so the node
is out of date once a file there is new, gone, or has another size or time.

Where Curio runs each account's code apart, as ``--deploy`` does, files come
through the Data Catalog instead: no such path is looked at, and none is given
to a node. Every look starts from :func:`in_code`, which asks that first.
"""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Iterable, Iterator
from itertools import islice

from utk_curio.backend.app.datasets.domain.code_refs import local_paths_in_code
from utk_curio.backend.app.datasets.infrastructure import left_out_files
from utk_curio.backend.app.discovery.infrastructure import media_dirs

#: The most files a folder that a node names may hold.
MOST_FILES = 10_000
#: How long a disk has to answer, in seconds, before a run says that it waits
#: for it and an open goes on without it.
ANSWERS_WITHIN_S = 2.0


def in_code(code: object) -> list[str]:
    """The paths *code* names (``code_refs.local_paths_in_code``), and none
    where Curio runs each account's code apart."""
    return [] if media_dirs.isolation_on() else local_paths_in_code(code)


def look(paths: Iterable[str], *, waits: bool = True) -> dict[str, list | str | None]:
    """``{path: what is there now}`` for each of *paths* (:func:`_seen_at`), a
    text for one its node cannot read (:func:`problems`).

    A disk that does not answer holds whoever asks it, so each path is asked on
    a thread of its own. A run waits for them all, and says so on its node
    (``left_out_files.say``) until the ``left_out_files.downloading`` block it
    looks in ends. Without *waits*, as a dataflow opens, a path that has not
    answered in :data:`ANSWERS_WITHIN_S` is given None."""
    paths, seen = list(paths), {}

    def ask(path: str) -> None:
        seen[path] = _seen_at(path, counts=waits)

    asking = [threading.Thread(target=ask, args=(path,), name="named-path", daemon=True) for path in paths]
    for thread in asking:
        thread.start()
    until = time.monotonic() + ANSWERS_WITHIN_S
    for thread in asking:
        thread.join(max(until - time.monotonic(), 0))
    late = [path for path, thread in zip(paths, asking) if thread.is_alive()]
    if late and waits:
        left_out_files.say(f"Waiting for the disk to answer: {', '.join(late)}")
        for thread in asking:
            thread.join()
    return {path: seen.get(path) for path in paths}


def problems(seen: dict) -> list[str]:
    """Why a node cannot read what it names, a sentence for each such path of a
    :func:`look`: the node stops before its code runs."""
    return [found for found in seen.values() if isinstance(found, str)]


def _seen_at(path: str, *, counts: bool) -> list | str | None:
    """What is at *path*: a file's size and time, or, of a folder, those of
    each of its files (:func:`_files_in`), beside its name. A text for a path
    its node cannot read: nothing is there, the disk refuses it, or it holds
    more than :data:`MOST_FILES` files, and how many. Without *counts* those
    are not counted to the end, and None stands for them."""
    try:
        if not os.path.isdir(path):
            its = os.stat(path)
            return [its.st_size, its.st_mtime_ns]
        files = _files_in(path)
        first = list(islice(files, MOST_FILES))
        if next(files, None) is not None:
            return (
                f"{path} holds {MOST_FILES + 1 + sum(1 for _ in files):,} files, and a node can name a folder of at "
                f"most {MOST_FILES:,}. Name a folder inside it."
            ) if counts else None
        seen = []
        for name, file in first:
            with contextlib.suppress(FileNotFoundError):  # gone since its folder was read
                its = os.lstat(file)
                seen.append([name, its.st_size, its.st_mtime_ns])
        return sorted(seen)
    except (FileNotFoundError, NotADirectoryError):
        return f"There is no folder or file at {path} on the computer Curio runs on."
    except (OSError, ValueError) as problem:
        where, why = getattr(problem, "filename", None) or path, getattr(problem, "strerror", None) or problem
        return f"Curio cannot read {where}: {why}."


def _files_in(path: str) -> Iterator[tuple[str, str]]:
    """Each file in the folder *path* and in the folders inside it: its name
    from *path*, and where it is. A link inside is one, and is not followed. So
    is a folder inside that Curio may not open, whose files the node's code
    cannot read either."""
    folders = [("", path)]
    while folders:
        inside, folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                        folders.append((f"{inside}{entry.name}/", entry.path))
                    else:
                        yield f"{inside}{entry.name}", entry.path
        except PermissionError:
            if not inside:
                raise
            yield inside, folder
        except (FileNotFoundError, NotADirectoryError):
            if not inside:
                raise
            # Gone since the folder it was in was read.
