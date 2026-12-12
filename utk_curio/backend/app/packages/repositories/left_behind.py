"""What a take-back left, kept for a later one to take back.

A take-back of a removal's libraries (``libraries.take_back_after_a_removal``)
or of a package's dependency overlay (``backend_runtime.take_back_overlay``)
that cannot take its lock, or cannot finish, writes what it left into this one
record, and the next start (``libraries.take_back_what_was_left``) and the
next take-back at the same place take it back.

The record names, by account:

- the libraries a removal's take-back left where node code imports from: the
  account's own tree under per-user node environments (``trees``), or this
  interpreter without them (``interpreter``, one place that every account's
  entry names);
- the dependency overlays of packages whose removal left them (``overlays``).

Each entry carries the number of the note that wrote it. A take-back forgets
the entries it read, each only while it still carries that number, so a note
written while it worked stays for the next.

It is one file in a folder of its own that only Curio's account may enter
(``.curio/left-behind/record.json``, ``0700``), since a process may lock any
file it can open, written whole: a temporary file in the same folder, then
moved over it, so a reader finds all of it or the one before. It is changed
holding its lock's file beside it, a leaf of the locks' order: no other lock
is taken under it. With nothing in it there is no record file, and reading
it takes no lock and makes nothing.

A lock's own file is not recorded, since another process may wait on it.
Instead, a take-back of the libraries of an account that has no tree of its
own, under per-user node environments, takes no lock, and so makes no lock's
file (``libraries._no_libraries_there``), and neither does a removal of a
package's dependency overlay where neither the overlay nor its lock's file
is there (``backend_runtime._no_overlay_to_hold``).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import uuid
from pathlib import Path
from typing import Iterable

from utk_curio.backend.app.common.file_locks import exclusive_lock
from utk_curio.backend.app.common.user_storage import curio_root, user_key_segment
from utk_curio.backend.app.packages.domain.package_id import PACKAGE_DIR_RE

log = logging.getLogger(__name__)

#: The record's folder under ``.curio``, its file and its lock's file.
FOLDER = "left-behind"
_RECORD = "record.json"
_LOCK = "record.lock"
_VERSION = 1

#: The three parts of the record.
TREES = "trees"
INTERPRETER = "interpreter"
OVERLAYS = "overlays"
_PARTS = (TREES, INTERPRETER, OVERLAYS)

#: A library's name as the record keeps it (PEP 508).
_LIBRARY = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?$")

#: What is left in one part: ``(account, name)`` to the number of its note.
Left = dict[tuple[str, str], int]


def folder() -> Path:
    """The record's folder, ``.curio/left-behind``."""
    return curio_root() / FOLDER


def _account(user_key) -> str | None:
    try:
        return user_key_segment(str(user_key))
    except ValueError:
        return None


def _kept(part: str, name) -> bool:
    if not isinstance(name, str):
        return False
    return bool(PACKAGE_DIR_RE.match(name) if part == OVERLAYS else _LIBRARY.match(name))


def _empty() -> dict:
    return {"next": 1, **{part: {} for part in _PARTS}}


def _read() -> dict:
    """The record, each entry checked: an account that names no account's
    folder, or a name that is no library's or package's, is left out. Empty
    when there is none, and when it does not parse, as one that is not UTF-8,
    which is logged. Raises ``OSError`` when it is there and cannot be read."""
    path = folder() / _RECORD
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _empty()
    except ValueError:
        log.warning("%s does not parse, and is read as empty", path)
        return _empty()
    record = _empty()
    if not isinstance(raw, dict):
        return record
    number = raw.get("next")
    record["next"] = number if isinstance(number, int) and number > 0 else 1
    for part in _PARTS:
        accounts = raw.get(part)
        if not isinstance(accounts, dict):
            continue
        for key, names in accounts.items():
            account = _account(key)
            if account is None or not isinstance(names, dict):
                continue
            kept = {name: seq for name, seq in names.items() if _kept(part, name) and isinstance(seq, int)}
            if kept:
                record[part][account] = kept
    return record


def _write(record: dict) -> None:
    """Write *record* whole, or remove the file when nothing is left in it."""
    path = folder() / _RECORD
    if not any(record[part] for part in _PARTS):
        path.unlink(missing_ok=True)
        return
    partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}.part")
    try:
        partial.write_text(json.dumps({"version": _VERSION, **record}, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


@contextlib.contextmanager
def _changing():
    """The record, held under its lock, written whole when the block changed
    it. Raises ``OSError`` when it cannot be read, locked or written."""
    where = folder()
    where.mkdir(mode=0o700, parents=True, exist_ok=True)
    with exclusive_lock(where / _LOCK, namespace="left-behind", key="record"):
        record = _read()
        before = json.dumps(record, sort_keys=True)
        yield record
        if json.dumps(record, sort_keys=True) != before:
            _write(record)


def _left(part: str, accounts=None, *, strict: bool = False) -> Left:
    """What *part* holds, of *accounts* or of every account; empty when the
    record cannot be read, which is logged, or with *strict* an ``OSError``
    then."""
    try:
        record = _read()
    except OSError as exc:
        if strict:
            raise
        log.warning("The record of what take-backs left could not be read: %s", exc)
        return {}
    return {
        (account, name): seq
        for account, names in record[part].items()
        if accounts is None or account in accounts
        for name, seq in names.items()
    }


def _note(part: str, user_key, names: Iterable[str]) -> None:
    account = _account(user_key)
    names = sorted({name for name in names if _kept(part, name)})
    if account is None:
        log.warning("%s left by %r are not recorded: it names no account's folder", names, user_key)
        return
    if not names:
        return
    with _changing() as record:
        entry = record[part].setdefault(account, {})
        for name in names:
            entry[name] = record["next"]
            record["next"] += 1


def _forget(part: str, left: Left) -> None:
    if not left:
        return
    with _changing() as record:
        for (account, name), seq in left.items():
            entry = record[part].get(account)
            if entry is not None and entry.get(name) == seq:
                del entry[name]
                if not entry:
                    del record[part][account]


def _part(in_tree: bool) -> str:
    return TREES if in_tree else INTERPRETER


def libraries_left(user_key, *, in_tree: bool) -> Left:
    """The libraries a take-back left at the place *user_key*'s node code
    imports from: with *in_tree*, the account's own tree; without, this
    interpreter, which every account's entry names."""
    if in_tree:
        account = _account(user_key)
        return _left(TREES, {account}) if account is not None else {}
    return _left(INTERPRETER)


def accounts_with_libraries_left(*, in_tree: bool) -> list[str]:
    """The accounts with an entry of libraries left, in their trees with
    *in_tree*, else in this interpreter, sorted."""
    return sorted({account for account, _name in _left(_part(in_tree))})


def note_libraries(user_key, names: Iterable[str], *, in_tree: bool) -> None:
    """Record *names*, the libraries a take-back of *user_key*'s left, in
    the account's tree with *in_tree*, else in this interpreter. Raises
    ``OSError`` when the record cannot be written."""
    _note(_part(in_tree), user_key, names)


def forget_libraries(left: Left, *, in_tree: bool) -> None:
    """Take out of the record each entry of *left*, as
    :func:`libraries_left` read it, that still carries the number it was
    read with. Raises ``OSError`` when the record cannot be written."""
    _forget(_part(in_tree), left)


def overlays_left() -> Left:
    """Each package's dependency overlay a take-back left: ``(account,
    dirName)`` to the number of its note."""
    return _left(OVERLAYS)


def overlay_left(user_key, dir_name: str, *, strict: bool = False) -> Left:
    """The entry of the dependency overlay of *user_key*'s package
    *dir_name*, when a take-back left it: empty when none did, and when the
    record cannot be read, which is logged. With *strict* that raises
    ``OSError`` instead, as a build of the overlay asks
    (``backend_runtime._build_overlay``)."""
    account = _account(user_key)
    if account is None:
        return {}
    return {key: seq for key, seq in _left(OVERLAYS, {account}, strict=strict).items() if key[1] == dir_name}


def note_overlay(user_key, dir_name: str) -> None:
    """Record the dependency overlay of *user_key*'s package *dir_name*,
    which a take-back left. Raises ``OSError`` when the record cannot be
    written."""
    _note(OVERLAYS, user_key, [dir_name])


def forget_overlay(left: Left) -> None:
    """Take out of the record each entry of *left*, as
    :func:`overlay_left` read it, that still carries the number it was read
    with. Raises ``OSError`` when the record cannot be written."""
    _forget(OVERLAYS, left)
