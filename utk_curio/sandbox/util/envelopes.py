"""The JSON ``/get`` answers for a stored value, its envelope, written as the
page reads it: by the route when it reads the value itself, and by a read's
child (``reads/kinds.py``) when the value holds a raster."""
from __future__ import annotations

import json
import math
import os

from utk_curio.sandbox.util.codec import _json_safe_value
from utk_curio.sandbox.util.own_files import staged_as


def envelope_json(data) -> str:
    """*data*, the envelope ``/get`` answers, as JSON text that the page's
    ``JSON.parse`` reads, as the sandbox's Flask app writes JSON.

    Keys unsorted (jsonify sorts them): a table's columns, a feature's
    properties and a dict's keys reach a page in the order the code wrote
    them, which a table and a Data Pool show.

    ``parseOutput`` sends a table's NaN and infinities as ``None``, but a dict
    or a list it sends as it reads it, and one kept before its writer scrubbed
    it (``parsers._json_of``) holds a bare ``Infinity``. One such number
    makes the page refuse the whole body, so the dump refuses it, and the
    envelope goes again through :func:`finite_envelope`. That second pass
    walks the whole envelope, so it runs only when the first dump fails.
    """
    from flask.json.provider import DefaultJSONProvider

    def dumps(value):
        return json.dumps(
            value, default=DefaultJSONProvider.default, ensure_ascii=DefaultJSONProvider.ensure_ascii,
            sort_keys=False, separators=(",", ":"), allow_nan=False,
        )

    try:
        return dumps(data)
    except ValueError:
        return dumps(finite_envelope(data))


def without_rows(value):
    """*value* with each table that a dict holds left with no rows: what
    ``/get`` answers of a dict asked for a text or a list in it
    (``noRows``), as a menu's list is, however large the table beside it."""
    import pandas as pd

    if not isinstance(value, dict):
        return value
    return {key: held.iloc[:0] if isinstance(held, pd.DataFrame) else held for key, held in value.items()}


def finite_envelope(value):
    """*value* with each NaN and infinity as ``None``
    (``codec._json_safe_value``), and with each key that is a NaN or an
    infinity as the text ``json.dumps`` gives it.

    A table that pandas wrote to Parquet keeps a column label of ``NaN`` as
    a float, and ``json.dumps`` writes it as the key ``"NaN"``, which is
    valid JSON. ``allow_nan=False`` refuses that key too, so this pass keeps
    the key that the route sent before.

    The copy is made by recursion (:func:`_finite_copy`), in about the
    memory of the copy itself, for a value as deep as Python's recursion
    limit lets it go, about 1,000 levels. A value nested deeper is copied by
    a walk with no recursion instead (:func:`_finite_walk`), which takes one
    as deep as the first dump does, Python's compact writer, about 10,000
    levels: a value that holds such a number is served as deep as one that
    holds none. One that holds itself raises ``ValueError``, as that dump
    does."""
    try:
        return _finite_copy(value)
    except RecursionError:
        return _finite_walk(value)


def _finite_copy(value):
    """*value* as :func:`finite_envelope` copies it, by recursion:
    ``RecursionError`` for a value nested past Python's recursion limit."""
    if isinstance(value, dict):
        return {
            (json.dumps(key) if isinstance(key, float) and not math.isfinite(key) else key):
            _finite_copy(sub)
            for key, sub in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_finite_copy(sub) for sub in value]
    return _json_safe_value(value)


def _finite_walk(value):
    """*value* as :func:`finite_envelope` copies it, with no recursion, for a
    value nested deeper than :func:`_finite_copy` goes. It holds an entry
    for each item of a list or dict it copies, many times the memory of the
    copy on a wide value, so it runs only where the recursion cannot."""
    made = [None]
    # Each (item, where its copy goes, at which key or index); a list's or a
    # dict's own entry, (its id, None, None), comes back once all it holds
    # is copied, and ends the way down to it.
    pending = [(value, made, 0)]
    on_the_way = set()
    while pending:
        item, into, at = pending.pop()
        if into is None:
            on_the_way.discard(item)
            continue
        if not isinstance(item, (dict, list, tuple)):
            into[at] = _json_safe_value(item)
            continue
        if id(item) in on_the_way:
            raise ValueError("Circular reference detected")
        on_the_way.add(id(item))
        pending.append((id(item), None, None))
        if isinstance(item, dict):
            copied = into[at] = {}
            entries = []
            for key, sub in item.items():
                if isinstance(key, float) and not math.isfinite(key):
                    key = json.dumps(key)
                # Its place in the copy, as the dict's own order gives it.
                copied[key] = None
                entries.append((key, sub))
        else:
            copied = into[at] = [None] * len(item)
            entries = list(enumerate(item))
        # The last pushed first, so each is copied in its order, and of two
        # keys this pass writes alike the later one's value stays, as a dict
        # built key by key keeps it.
        pending.extend((sub, copied, key) for key, sub in reversed(entries))
    return made[0]


def stored_name(path, names, folder):
    """The name a read in the server gives the raster read from *path*, when
    *path* is a file staged for it in *folder*, or the copy opened in its
    place (``own_files.own_raster``): ``names[<that file's name>]``
    (``staging.stage_input``). None for any other path."""
    staged = os.path.basename(staged_as(path))
    if staged in names and os.path.dirname(os.path.realpath(path)) == os.path.realpath(folder):
        return names[staged]
    return None


def with_stored_names(envelope, names, folder) -> None:
    """Name each raster *envelope* holds by the file its output names, as a
    read in the server names it (:func:`stored_name`). The envelope's rasters
    are its own, a part's, or a value's of a dict of parts."""
    pending = [envelope]
    while pending:
        item = pending.pop()
        if not isinstance(item, dict):
            continue
        data = item.get("data")
        if item.get("dataType") == "raster" and isinstance(data, str):
            stored = stored_name(data, names, folder)
            if stored is not None:
                item["data"] = stored
        elif isinstance(data, list):
            pending.extend(data)
        elif isinstance(data, dict) and item.get("dataType") == "dict":
            pending.extend(data.values())
