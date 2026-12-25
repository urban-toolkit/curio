"""The results of an account's dataflows, each in a folder of its own.

A run of a saved dataflow by its owner or an editor keeps what it makes in a
folder of the account its session names (``common/kept_sessions.py``), and
nothing of it in the store every other output is in. The folder holds:

- the file of each output that has one, named after its id as the store names
  its own: ``<id>.parquet``, ``<id>.json.zlib``, ``<id>.tif``;
- ``outputs/<id>/``: the files the run wrote for its output
  (``util/output_files.py``), and second names of those of another output or a
  dataset it handed on (``parsers.ArtifactKeep.handed_on``);
- ``record.json``: what the store keeps in rows, each output by its id with its
  kind and its value, or its file by its name in the folder. It is written last,
  whole at once and synced to the disk: a folder without one holds no result.

The record does not say where the folder is, so a copy of a result is another
folder with the same files, each a second name of one (:func:`copy`), and either
goes without the other. Only this server writes there, and only it and the
backend read there: node code's accounts reach none of it
(``isolation/hardening.py``), and a run in a process of its own is handed a link
of a file (``util/staging.py``), so every account may read the files, and none
their folder.

``parsers.ArtifactKeep`` writes a result, ``parsers.stored_row`` reads an output
of one, and the ``/artifact-sessions`` routes tell, copy and remove them
(``app/api.py``). ``test_results_folders.py`` holds what each does.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import threading
from collections import OrderedDict
from pathlib import Path
from xml.sax.saxutils import escape

from utk_curio.common.kept_sessions import (
    PREFIX,
    RESULTS,
    account_of,
    accounts_folder,
    is_kept_session,
    results_folder,
)
from utk_curio.common.state_folder import state_folder

RECORD = "record.json"
#: The format of a record. One of another format is read as none.
FORMAT = 1

FOLDER_MODE, FILE_MODE = 0o700, 0o644

#: What of the records read last is held, at most, by the bytes of their files:
#: a list of many tables reads its record once for each.
HELD_BYTES = 32 * 1024 ** 2

_lock = threading.Lock()
#: The records held, by their path: what tells that one changed, and its rows.
_held: OrderedDict = OrderedDict()
#: What their files take.
_held_bytes = 0


# -- a result -------------------------------------------------------------------

def make(session) -> Path:
    """The folder of the result *session* names, made when it is not there."""
    folder = results_folder(session)
    folder.mkdir(parents=True, exist_ok=True)
    for closed in (folder.parent, folder):  # one a run's own file made is as open as its other folders
        os.chmod(closed, FOLDER_MODE)
    return folder


def row(art_id, session):
    """The output *art_id* of the result *session* names, as the store gives a
    row: ``(kind, value_int, value_float, value_str, value_json, blob)``, its
    file's path in *value_str*. None when that result has no such output, and
    for a session that names no account."""
    if account_of(session) is None:
        return None
    folder = results_folder(session)
    held = _rows_in(folder).get(art_id)
    if held is None:
        return None
    text = str(folder / held["file"]) if "file" in held else held.get("str")
    return held["kind"], held.get("int"), held.get("float"), text, held.get("json"), None


def session_of(path):
    """The session of the result whose folder holds the resolved *path*, any
    account's; None for a path in none."""
    try:
        account, results, folder, *inside = Path(path).relative_to(accounts_folder().resolve()).parts
    except ValueError:  # it is elsewhere, or not that deep
        return None
    session = f"{PREFIX}{folder}.{account}"
    return session if inside and results == RESULTS and is_kept_session(session) else None


def add(session, rows, files=()) -> None:
    """Add to the result *session* names the *rows* a keep made
    (``parsers.ArtifactKeep.row``), whose *files* are in its folder. The record
    is replaced whole, so one that cannot be written leaves the result as it
    was."""
    folder = make(session)
    held = dict(_rows_in(folder))
    for art_id, node_id, kind, _session, v_int, v_float, v_str, v_json in rows:
        held[art_id] = {"node": node_id, **_kept(kind, v_int, v_float, v_str, v_json, _name_in(folder, v_str))}
    for path in files:
        if os.lstat(path).st_nlink == 1:  # else it is a second name of a file that is not only this result's
            os.chmod(path, FILE_MODE)
    _write(folder, held)


def _kept(kind, v_int, v_float, v_str, v_json, file) -> dict:
    """An output as the record holds it: *file*, its file's name in the folder,
    in place of its text *v_str*, when it has one."""
    held = {"kind": kind, "int": v_int, "float": v_float, "json": v_json}
    held.update({"str": v_str} if file is None else {"file": file})
    return {name: value for name, value in held.items() if value is not None}


def _name_in(folder, text):
    """The name in *folder* of the file whose path is *text*; None for any other
    text."""
    start = f"{folder}{os.sep}"
    if not isinstance(text, str) or not text.startswith(start) or os.path.normpath(text) != text:
        return None
    return text[len(start):]


def _rows_in(folder) -> dict:
    """The rows of the record in *folder*, by their output's id; none when it
    has no record. They are shared: a caller changes a copy."""
    global _held_bytes
    path = str(folder / RECORD)
    try:
        with open(path, "rb") as handle:
            status = os.fstat(handle.fileno())
            mark = status.st_ino, status.st_mtime_ns, status.st_size
            with _lock:
                if path in _held and _held[path][0] == mark:
                    _held.move_to_end(path)
                    return _held[path][1]
            text = handle.read()
    except (FileNotFoundError, NotADirectoryError):
        return {}
    try:
        record = json.loads(text)
        rows = record["rows"] if record["format"] == FORMAT else {}
    except (ValueError, KeyError, TypeError):
        return {}
    with _lock:
        before = _held.pop(path, None)
        _held_bytes += mark[2] - (before[0][2] if before is not None else 0)
        _held[path] = mark, rows
        while _held_bytes > HELD_BYTES:
            _held_bytes -= _held.popitem(last=False)[1][0][2]
    return rows


def _write(folder, rows) -> None:
    """Write the record of *rows* in *folder*, whole at once."""
    part = folder / f".{RECORD}"
    try:
        with open(part, "w", encoding="utf-8") as handle:
            json.dump({"format": FORMAT, "rows": rows}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(part, FILE_MODE)
        os.replace(part, folder / RECORD)
    finally:
        part.unlink(missing_ok=True)


# -- what they take, and what goes ------------------------------------------------

def describe(session) -> dict:
    """``{"bytes", "ids"}`` of the result *session* names: what its files take,
    its record among them, and the ids of its outputs."""
    folder = results_folder(session)
    rows = _rows_in(folder)
    return {"bytes": _bytes_of(folder) if rows else 0, "ids": list(rows)}


def _bytes_of(folder) -> int:
    total = 0
    for path in _files_in(folder):
        with contextlib.suppress(OSError):
            total += path.stat().st_size
    return total


def _files_in(folder):
    """Each file in *folder*, every level down. A link is no file."""
    for root, _folders, names in os.walk(folder):
        for name in names:
            path = Path(root, name)
            if path.is_file() and not path.is_symlink():
                yield path


def forget(session) -> int:
    """Remove the result *session* names, and return how many outputs it had.
    One that cannot be removed is said in the log and left to a later sweep: it
    is in the way of no other."""
    folder = results_folder(session)
    try:
        rows = _rows_in(folder)
        with contextlib.suppress(FileNotFoundError, NotADirectoryError):
            (folder / RECORD).unlink()  # what a removal that stops leaves is no result
    except OSError as error:
        print(f"[results] a result of the account {account_of(session)} could not be removed yet: {error.strerror}",
              file=sys.__stderr__, flush=True)
        return 0
    shutil.rmtree(folder, ignore_errors=True)
    return len(rows)


def forget_unfinished(session) -> None:
    """Remove the folder *session* names when it has no record: a keep that
    failed leaves nothing."""
    folder = results_folder(session)
    if not (folder / RECORD).is_file():
        shutil.rmtree(folder, ignore_errors=True)


def forget_older(cutoff_ms, keep=()) -> int:
    """Remove each result, every account's, whose folder nothing changed since
    *cutoff_ms*, but those of the sessions *keep*, and return how many outputs
    went. A copy is as old as its folder, whatever its outputs' ids say. What a
    server that stopped left with no record goes as late. A folder of another
    name is left."""
    from utk_curio.sandbox.util.parsers import _older_than

    held, went = set(keep), 0
    for account in _folders(accounts_folder()):
        for folder in _folders(account / RESULTS):
            session = f"{PREFIX}{folder.name}.{account.name}"
            if is_kept_session(session) and session not in held and _older_than(folder, cutoff_ms):
                went += forget(session)
    return went


def _folders(parent) -> list:
    """The folders in *parent*, no link followed; none when it is not there, or
    cannot be listed, which the log says: the other accounts' are swept."""
    if parent.is_symlink() or not parent.is_dir():
        return []
    try:
        return [entry for entry in parent.iterdir() if entry.is_dir() and not entry.is_symlink()]
    except OSError as error:
        print(f"[results] {parent.parent.name}/{parent.name} could not be swept: {error.strerror}",
              file=sys.__stderr__, flush=True)
        return []


# -- a copy -----------------------------------------------------------------------

def copy(art_ids, session, to) -> tuple:
    """Keep the outputs *art_ids*, and those they hold, as the result *to*
    names, another account's or the same one's: as a read under *session* finds
    them, a kept run's or a sign-in's, by the same ids. ``(told, rasters)``:
    what :func:`describe` tells of the copy, and of each raster with a file in
    it the paths ``(from, to)``.

    Each file is a second name of the one copied, or a copy of its bytes where
    no link can be made (:func:`second_name`). The folder is there whole or not
    at all. Raises ``KeyError`` for an output that is not there for *session*,
    or goes as it is copied, ``FileExistsError`` where *to* names a result
    already, and the error that stopped it."""
    from utk_curio.sandbox.util.parsers import _CONTAINER_KINDS, _parts_of, stored_row

    rows, files, waiting = {}, {}, [str(art_id) for art_id in art_ids]
    while waiting:
        art_id = waiting.pop(0)
        if art_id in rows:
            continue
        rows[art_id], named = _to_copy(art_id, session)
        files.update(named)
        if rows[art_id]["kind"] in _CONTAINER_KINDS:
            waiting += _parts_of(rows[art_id].get("json"))
    if results_folder(to).exists():
        raise FileExistsError("a result is there already")
    folder = make(to)
    try:
        for name, source in files.items():
            second_name(source, folder / name)
        for art_id in rows:  # an output goes before its files do: with it here still, none was missed
            stored_row(art_id, session)
        _write(folder, rows)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    rasters = [
        (str(files[held["file"]]), str(folder / held["file"])) for held in rows.values()
        if held["kind"] == "raster" and "file" in held
    ]
    return {"ids": list(rows), "bytes": _bytes_of(folder)}, rasters


def _to_copy(art_id, session) -> tuple:
    """The output *art_id*, read under *session*, as a copy's record holds it,
    and each file the copy needs of it, by its name in the copy's folder."""
    from utk_curio.sandbox.util import output_files

    folder = results_folder(session) if account_of(session) is not None else None
    held = _rows_in(folder).get(art_id) if folder is not None else None
    if held is None:
        return _from_the_store(art_id, session)
    files = _run_files(output_files.run_output_dir(art_id, session), art_id)
    if "file" in held and held["kind"] != "str":  # a text may name a file nobody wrote
        files[held["file"]] = folder / held["file"]
    return held, files


def _from_the_store(art_id, session) -> tuple:
    """:func:`_to_copy` of an output in the store that is no account's."""
    from utk_curio.sandbox.util import output_files, parsers

    kind, v_int, v_float, v_str, v_json, blob = parsers.stored_row(art_id, session)
    if blob is not None:
        raise KeyError(f"No file with the table {art_id}")
    files = _run_files(output_files.run_output_dir(art_id), art_id)
    of_a_run = _name_in(output_files.outputs_root(), v_str)
    if of_a_run is not None:
        source, name = Path(v_str), os.path.join(output_files.OUTPUTS_DIRNAME, of_a_run)
    else:
        source = parsers._kept_raster_file(art_id, v_str) if kind == "raster" else parsers._stored_file(kind, v_str)
        name = source.name if source is not None else None
    if source is not None and kind != "str":
        files[name] = source
    return _kept(kind, v_int, v_float, v_str, v_json, name), files


def _run_files(folder, art_id) -> dict:
    """The files the run that made *art_id* wrote in its *folder*, by the names
    they have in a result's."""
    from utk_curio.sandbox.util.output_files import OUTPUTS_DIRNAME

    return {os.path.join(OUTPUTS_DIRNAME, art_id, path.relative_to(folder)): path for path in _files_in(folder)}


# -- a file of another place --------------------------------------------------------

def second_name(source, target) -> None:
    """Give the file *source* the second name *target*, its folder made, in
    place of any file of that name (``staging._link_or_copy``). A virtual raster
    that names files beside it by their whole paths is written there anew,
    naming those beside *target*: the first ones go with *source*. With
    isolation on none does, as no node code learns the path of its result, and
    this server reads no file of theirs whole."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.own_files import _is_virtual
    from utk_curio.sandbox.util.staging import _link_or_copy

    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    if not geo_open.in_a_child_only("raster") and _is_virtual(source):
        first, second = (os.fsencode(escape(f"{path.parent}{os.sep}")) for path in (source, target))
        if first in (held := source.read_bytes()):
            target.write_bytes(held.replace(first, second))
            return
    _link_or_copy(source, target)


def read_with(path, *, raster) -> list:
    """The file *path*, then those beside it or below that are read with it: the
    ones GDAL lists of a *raster*, and of each virtual one, which can read
    another, and those named after each
    (``catalog_helpers.files_read_beside``)."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.catalog_helpers import files_read_beside
    from utk_curio.sandbox.util.own_files import _is_virtual

    found = [path]
    for each in found:
        if (raster and each == path) or _is_virtual(each):
            with contextlib.suppress(Exception), geo_open.raster(each) as layer:
                files = {Path(os.path.normpath(file)) for file in geo_open.files_of(layer)}.difference(found)
                found += [file for file in files if file.is_relative_to(path.parent) and file.is_file()]
    return list(dict.fromkeys([*found, *(named for each in found for named in files_read_beside(each))]))


def _curios_folders() -> tuple:
    """Curio's own folders a raster can be in: the state folder, the accounts'
    among what it holds, the store's, and the one node code writes in."""
    from utk_curio.sandbox.isolation import exec_folders
    from utk_curio.sandbox.util.parsers import _shared_data_dir

    data = _shared_data_dir()
    return state_folder(), data, exec_folders.scratch_base(data)


def of_curios(name, *, raster):
    """The file at *name*, from which a run in this process opened a *raster*,
    or whose path is a text it returned, when the output that keeps it needs a
    name of its own for it: a raster's in a folder of Curio's, an account's, the
    store's or node code's, whose dataset, result or run may go before the
    output does, or a text's that a run wrote or a result holds. None for any
    other: a file of a person's own is never linked or copied, whatever its
    size. None with isolation on, where a text is the word of code that may not
    open the file it names."""
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util.output_files import folder_of

    if geo_open.in_a_child_only("raster") or not (raster or os.path.isabs(name)):
        return None
    path = os.path.join(os.environ.get("CURIO_LAUNCH_CWD", os.getcwd()), name)
    if not os.path.isfile(path):
        return None
    there = Path(path).resolve()
    if raster:
        held = any(there.is_relative_to(os.path.realpath(each)) for each in _curios_folders())
    else:
        held = folder_of(path) is not None or session_of(there) is not None
    if not held:
        return None
    return there if os.path.islink(path) else Path(os.path.abspath(path))  # a link is kept as the file it leads to
