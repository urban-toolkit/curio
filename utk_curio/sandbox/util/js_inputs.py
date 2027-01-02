"""A JavaScript node's inputs as the JSON its run hands Node
(``worker.run_js_script``): made by the sandbox when it reads the inputs
itself, and by a read's child (``reads/kinds.py``, ``js.inputs``) when they
hold what it reads only in a process of its own, the same functions either
way. The JSON a read's child made reaches Node only when it holds JSON's
parts alone (:func:`inert_json`), and is not parsed on its way.
"""
from __future__ import annotations

import json
import re

#: A JSON string, as a pattern: its characters and its backslash sequences.
#: Each repeat in these patterns is possessive, so a check reads its text
#: once, holding nothing more than the text.
JSON_STRING = r'"(?:[^"\\\x00-\x1f]++|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*+"'
#: A JSON number, as a pattern.
JSON_NUMBER = r'-?+(?:0|[1-9][0-9]*+)(?:\.[0-9]++)?+(?:[eE][+-]?+[0-9]++)?+'
#: JSON's words, as a pattern, with the NaN, Infinity and -Infinity
#: ``json.dumps`` writes.
JSON_WORDS = r'true|false|null|NaN|-?+Infinity'
#: A character of JSON's white space, as a pattern.
JSON_SPACE = r'[ \t\n\r]'

#: JSON's parts as ``json.dumps`` writes them: strings, numbers (NaN,
#: Infinity and -Infinity among them), true, false and null, brackets,
#: braces, commas and colons, and the white space between them, any number
#: of each, in any order, a word or a number never running into a letter,
#: a digit, ``_`` or ``$`` after it.
_JSON_PARTS = re.compile(
    rf'(?:{JSON_SPACE}++|[\[\]{{}},:]|{JSON_STRING}|(?:{JSON_NUMBER}|{JSON_WORDS})(?![0-9A-Za-z_$]))*+'
)


def inert_json(text: str) -> bool:
    """Whether *text* holds JSON's parts alone (:data:`_JSON_PARTS`), told
    without parsing it: text in which Node finds no call, assignment or
    code, so it can at most fail the run, as :func:`inputs_json` writes it
    and a read's child hands it back."""
    return _JSON_PARTS.fullmatch(text) is not None


def to_js_value(obj, names=None, folder=None):
    """Convert a Python value to a JSON-serializable form for JS consumption.

    DataFrames → list of row dicts, GeoDataFrames → GeoJSON FeatureCollection -
    matching what the old JS loadFromDuckdb returned to user code. A frame's
    times, dates and durations go as the JSON route sends them, ISO text and
    counts of a unit (``parsers.temporal_columns_for_json``): ``json.dumps``
    and ``to_json()`` refuse a Timestamp, a Timedelta and a date. A table's
    index levels go as its first columns, as the page shows them
    (``codec.index_as_columns``): a row dict has no index. A period or an
    interval goes as its text, and a missing one as None, as both routes
    send it (``codec.periods_and_intervals_as_text``).

    Anything else goes as its text, a raster's naming its file. A raster
    read from a file staged for it in *folder* is named by the file its
    output names, ``names[<the staged file's name>]``, as the sandbox names
    it when it reads the input itself (``envelopes.stored_name``).
    """
    import geopandas as gpd
    import pandas as pd

    from utk_curio.sandbox.util.codec import (
        MAP_EDITOR, geojson_crs, index_as_columns, map_editor_note, periods_and_intervals_as_text,
    )
    from utk_curio.sandbox.util.parsers import temporal_columns_for_json

    if obj is None:
        return None
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (int, float, str)):
        return obj
    if isinstance(obj, gpd.GeoDataFrame):
        fc = json.loads(temporal_columns_for_json(periods_and_intervals_as_text(obj)).to_json())
        # to_json names no system of another authority than EPSG and OGC, nor
        # one with no code: each is named as the JSON route names it. Degrees
        # (EPSG:4326) stay unnamed, as GeoJSON means a table with no name.
        crs = None if 'crs' in fc else geojson_crs(obj.crs)
        if crs is not None and crs['properties']['name'] != 'urn:ogc:def:crs:EPSG::4326':
            fc['crs'] = crs
        # A frame's layer name rides as the FeatureCollection's own `name`, so
        # a layer chip finds it (curio_layer in util/js_wrapper.mjs), and so do
        # the workspace its table is in and its layer type, as a layer record
        # names them: a chip finds a table of another workspace by its key, and
        # an Autark node's data section loads it there (autkDataCompile.ts
        # inputTablesFrom).
        meta = obj.__dict__.get('metadata')
        if isinstance(meta, dict):
            for key in ('name', 'workspace', 'layerType'):
                if isinstance(meta.get(key), str) and meta[key]:
                    fc[key] = meta[key]
        # That a Map Editor drew it rides where the page reads it (frameOf in
        # utils/grammarInput.ts): a data section reads the one table beside
        # such layers by its input's name.
        if map_editor_note(obj.__dict__).get('made') is True:
            fc['metadata'] = {MAP_EDITOR: {'made': True}}
        return fc
    if isinstance(obj, pd.DataFrame):
        table = periods_and_intervals_as_text(index_as_columns(obj))
        if table.shape[1] == 0:
            # A table with no columns: one empty record per row, where
            # to_dict gives none, so input_0.length counts its rows.
            return [{} for _ in range(len(table))]
        return temporal_columns_for_json(table).to_dict(orient='records')
    if isinstance(obj, (list, tuple)):
        return [to_js_value(item, names, folder) for item in obj]
    if isinstance(obj, dict):
        return {k: to_js_value(v, names, folder) for k, v in obj.items()}
    return _text_of(obj, names, folder)


def _text_of(obj, names, folder) -> str:
    """*obj* as its text: a raster staged in *folder* named by the file its
    output names (:func:`to_js_value`)."""
    from utk_curio.sandbox.util.envelopes import stored_name
    from utk_curio.sandbox.util.rasters import is_dataset

    text = str(obj)
    if names and folder is not None and is_dataset(obj) and isinstance(obj.name, str):
        stored = stored_name(obj.name, names, folder)
        if stored is not None:
            return text.replace(obj.name, stored)
    return text


def js_cell(value):
    """A cell that ``json.dumps`` refuses, as the JSON route sends it: bytes
    as their UTF-8 text (``codec._make_serializable``), a ``Decimal``, a
    period or an interval as its text, and a missing period as None. A
    JavaScript node's input goes through ``json.dumps``, and a table of
    such a type stopped the node before Node started."""
    import decimal

    import pandas as pd

    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    if isinstance(value, (decimal.Decimal, pd.Period, pd.Interval)):
        return str(value)
    if value is pd.NaT:
        return None
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def inputs_json(inputs, *, names=None, folder=None) -> str:
    """*inputs*, ``{"input_k": value}``, as the JSON text a JavaScript node's
    run hands Node: each value as :func:`to_js_value` makes it, each cell
    JSON refuses as :func:`js_cell` writes it."""
    return json.dumps({name: to_js_value(value, names, folder) for name, value in inputs.items()}, default=js_cell)
