"""A dataset's rows, counted from its file by the read ``dataset.count``
(``kinds.dataset_count``), which the backend asks for the row count of a
CSV, JSON or GeoJSON dataset (``file_meta.count_file``): in a process of its
own when isolation is on, else in the server's process, the same function
either way."""
from __future__ import annotations

import csv

from utk_curio.common import json_bytes, json_zlib
from utk_curio.common import json_text


def counted(path, fmt, most) -> tuple:
    """``(rows, features)`` of the dataset file at *path* of the format
    *fmt*: a CSV file's rows, its header left out; a JSON file's rows
    (:func:`_json_rows`); a GeoJSON file's features (:func:`_features`).
    *most* is the most bytes of JSON read of a JSON or GeoJSON file. Another
    format is ``(None, None)``."""
    path = str(path)
    if fmt == "csv":
        with open(path, encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            next(reader, None)
            return sum(1 for _ in reader), None
    if fmt == "json":
        return _json_rows(path, most), None
    if fmt == "geojson":
        return None, _features(path, most)
    return None, None


def _json_rows(path, most):
    """How many rows the JSON file at *path* holds, as its bytes tell them
    (``json_bytes.json_items``), none of it parsed: a dict or list output's
    ``.json.zlib`` decompressed up to *most* bytes (``json_zlib.decompressed``,
    which raises ``json_zlib.JsonTooLarge`` past them), another file read up
    to *most* bytes. None for a file past *most*, or one whose bytes are no
    JSON."""
    if path.endswith(".json.zlib"):
        return json_bytes.json_items(json_zlib.decompressed(path, most))
    with open(path, "rb") as handle:
        text = handle.read(most + 1)
    return None if len(text) > most else json_bytes.json_items(text)


def _features(path, most):
    """How many features the GeoJSON file at *path* holds: the length of its
    ``features``, parsed whole as UTF-8 once it is known to hold at most
    *most* bytes, after the mark a parse of JSON in the sandbox asks first
    (``geo_open.require``). None for a file past *most*."""
    from utk_curio.sandbox.reads import geo_open

    with open(path, "rb") as handle:
        raw = handle.read(most + 1)
    if len(raw) > most:
        return None
    geo_open.require("json")
    data = json_text.loads(raw.decode("utf-8"))
    features = data.get("features", []) if isinstance(data, dict) else []
    return len(features)
