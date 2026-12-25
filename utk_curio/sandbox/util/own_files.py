"""The files a stored output names, opened in the account a run is made for.

A copy of a dataflow comes with its original's stored outputs and datasets as
they are, and with the files they name, which go into the media folder of
whoever made the copy, each at the place it has in the original's
(``backend/app/datasets/install/carry.py``). So an output still names each
file where the original's account holds it: a row's ``path``, or a file a GDAL
virtual raster reads, as the one Mosaic Rasters returns does. A run on the
copy may not open that one, or finds it gone with the original. It opens the
same file of its own account, wherever that account holds it.

*accounts* are the storage keys of the accounts whose files a run or a read
opens (:func:`accounts_of`). A file of one of them is opened where it is
named, and so is one that none of them holds. Whether one is there is asked in
the process that runs the node's code or makes the read, as the account that
process runs as, never by the sandbox server for it. With isolation off, a
virtual raster is opened as it is stored: every run reads every account's
files there.

With isolation off a run also writes the files of its output in its result's
folder (``util/output_files.py``), and a dict or a table it returns may name
one. A copy of that result holds the file too, in a folder of its own, where it
is opened once the one named is gone (:func:`_in_a_result`).
"""
from __future__ import annotations

import contextlib
import functools
import glob
import os
import re
from xml.sax.saxutils import escape, unescape

#: A file of an account's media folder that node code opens by its path, one a
#: run wrote or one Curio downloaded of a collection: the folder that holds
#: the accounts', the account's key, and the file's place in its folder, in two
#: parts, between which one a hosted guest's run wrote has the guest's own
#: folder (``media_dirs.derived_root``), which no other account has.
_OF_AN_ACCOUNT = re.compile(
    r"^(.*[/\\]users[/\\])([A-Za-z0-9_-]+)([/\\]media[/\\])"
    r"(?:visitors[/\\][A-Za-z0-9_-]+[/\\])?((?:kept|objects)[/\\].+)$"
)

#: A file a run wrote in the folder of its result, in an account: the folder
#: that holds the accounts', the run's folder there, and the file's place in it.
_OF_A_RESULT = re.compile(
    r"^(.*[/\\]users[/\\])[A-Za-z0-9_-]+[/\\]results[/\\][0-9a-f]{32}[/\\]"
    r"(outputs[/\\][0-9]+_[0-9a-f]{8})[/\\](.+)$"
)

#: Where a text, a JSON one included, names a file of an account's media folder.
_NAMED = re.compile(r"users[/\\]+([A-Za-z0-9_-]+)[/\\]+media[/\\]")

#: What a GDAL virtual raster names each file it reads in, up to its end tag.
_SOURCE = re.compile(r"(<SourceFilename\b[^>]*>)([^<]+)")

#: What the name of a copy :func:`own_raster` writes adds to the file's own.
_OWN = "own-"

#: The values of a list or a dict that hold no path, most of a large one's.
_NO_PATH = (int, float, type(None))


def accounts_of(user_key, library_keys=None) -> list:
    """The accounts whose files a run or a read made for *user_key* opens:
    that one, then those the backend names beside it, such as the dataflow's
    owner's for an editor's run (``supervisor.library_keys``)."""
    from utk_curio.sandbox.isolation import supervisor

    return [str(user_key), *supervisor.library_keys(library_keys, user_key)] if user_key else []


def own_path(path: str, accounts) -> str:
    """Where a run that opens the files of *accounts* opens the file at
    *path*: for one in the media folder of another account, at the same place
    in that of the first of *accounts* that holds it; for one of a result,
    where :func:`_in_a_result` says; else where it is."""
    found = _OF_AN_ACCOUNT.match(path) if "media" in path else None
    if found is None:
        return _in_a_result(path, accounts) if "results" in path else path
    if found[2] in accounts:
        return path
    for account in accounts:
        own = f"{found[1]}{account}{found[3]}{found[4]}"
        if os.path.isfile(own):
            return own
    return path


def _in_a_result(path: str, accounts) -> str:
    """Where the file at *path*, one a run wrote in the folder of its result,
    is: there, or, once that result is gone, at the same place in the first of
    *accounts*' results that holds the run's files, as a copy of it does."""
    found = _OF_A_RESULT.match(path)
    if found is not None and not os.path.isfile(path):
        for account in accounts:
            results = f"{found[1]}{account}{os.sep}results"
            with contextlib.suppress(OSError):
                holding = _holding(results, found[2], os.stat(results).st_mtime_ns)
                if holding and os.path.isfile(own := os.path.join(holding, found[3])):
                    return own
    return path


@functools.lru_cache(maxsize=256)
def _holding(results: str, run: str, _as_of: int):
    """The folder *run* of the first result in *results* that has it, as the
    results there were at *_as_of*, when one last came or went; None for none."""
    return next(glob.iglob(os.path.join(glob.escape(results), "*", run)), None)


def for_node(inputs_json: str, user_key, library_keys=None) -> dict:
    """What the wrapper of a JavaScript node (``util/js_wrapper.mjs``) needs to
    do as :func:`owned` does, in the process its code runs in: the accounts of
    its run (:func:`accounts_of`), none where *inputs_json*, what it is given,
    names no file of another, and what the path of one is."""
    accounts = accounts_of(user_key, library_keys)
    others = any(found[1] not in accounts for found in _NAMED.finditer(inputs_json))
    return {"accounts": accounts if others else [], "path": _OF_AN_ACCOUNT.pattern}


def owned(value, accounts):
    """*value*, the inputs of a run by their names or what a dataset its code
    loads holds, with each path in it where :func:`own_path` says: a text that
    is one, those of a table's ``path`` column, and each text of a list, a
    tuple or a dict. Tables, lists and dicts are changed in place, since each
    was read for this run. Values nested deeper than Python calls go are left
    as they came."""
    if accounts:
        with contextlib.suppress(RecursionError):
            return _owned(value, accounts)
    return value


def _owned(value, accounts):
    """:func:`owned`, by recursion."""
    if isinstance(value, str):
        return own_path(value, accounts)
    if isinstance(value, dict):
        for name, held in value.items():
            if not isinstance(held, _NO_PATH):
                value[name] = _owned(held, accounts)
    elif isinstance(value, (list, tuple)):
        held = [each if isinstance(each, _NO_PATH) else _owned(each, accounts) for each in value]
        if isinstance(value, tuple):
            return tuple(held)
        value[:] = held
    elif hasattr(value, "columns") and hasattr(value, "iloc") and "path" in value.columns:
        _own_rows(value, accounts)
    return value


def _own_rows(table, accounts) -> None:
    """The paths of *table*'s rows, its ``path`` column, where
    :func:`own_path` says."""
    import pandas as pd

    column = table["path"]
    if column.ndim != 1:
        return  # several columns of that name
    paths = {path for path in column if isinstance(path, str) and ("media" in path or "results" in path)}
    # The rows of a large collection are the run's own: told first, by less.
    for account in accounts:
        folder = f"/users/{account}/media/"
        paths = {path for path in paths if folder not in path}
    moved = {path: own for path in paths if (own := own_path(path, accounts)) != path}
    if moved:
        kind = object if isinstance(column.dtype, pd.CategoricalDtype) else column.dtype
        values = [moved.get(path, path) if isinstance(path, str) else path for path in column]
        table["path"] = pd.Series(values, index=column.index, dtype=kind)


def _is_virtual(path: str) -> bool:
    """Whether the raster at *path* is a GDAL virtual one, by how it starts:
    the parts of a saved output are all named ``.tif``."""
    try:
        with open(path, "rb") as handle:
            return handle.read(64).lstrip().startswith(b"<VRTDataset")
    except OSError:
        return False  # its open says why


def own_raster(path: str, accounts, folder: str) -> str:
    """Where a run or a read that opens the files of *accounts* opens the
    raster staged for it at *path*: there, or, for a virtual raster that reads
    files of another account which they hold, at a copy of it written in
    *folder*, which reads theirs."""
    if not accounts or not _is_virtual(path):
        return path

    def own(source):
        named = unescape(source[2])
        there = own_path(named, accounts)
        return source[0] if there == named else source[1] + escape(there)

    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as handle:
        text = handle.read()
    read = _SOURCE.sub(own, text)
    if read == text:
        return path
    copy = os.path.join(folder, _OWN + os.path.basename(path))
    with open(copy, "w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
        handle.write(read)
    return copy


def staged_as(path: str) -> str:
    """The file staged for a read that the raster open at *path* was opened
    from: *path*, or the one it is a copy of (:func:`own_raster`), beside it."""
    folder, name = os.path.split(path)
    return os.path.join(folder, name.removeprefix(_OWN))
