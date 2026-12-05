"""Regression tests for review finding B6 — preview/export must honor the
parquet object-column decode sidecar (<file>.decode.json), not show/emit raw JSON.
"""
from __future__ import annotations

import pandas as pd

from utk_curio.sandbox.util import parsers


def _write_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    df = pd.DataFrame({"name": ["a", "b"], "tags": [{"k": "v"}, ["x", "y"]]})
    filename = parsers.save_dataset_parquet(df, "dataframe")
    assert filename is not None
    return tmp_path / filename


def test_preview_decodes_object_columns(tmp_path, monkeypatch):
    from utk_curio.sandbox.util.tabular_preview import load_parquet_frame

    path = _write_dataset(tmp_path, monkeypatch)
    frame, total = load_parquet_frame(path)
    assert total == 2
    assert frame["tags"].tolist()[0] == {"k": "v"}
    assert frame["tags"].tolist()[1] == ["x", "y"]


def test_export_csv_decodes_object_columns(tmp_path, monkeypatch):
    from utk_curio.backend.app.datasets.application.listing import (
        _serialize_parquet_for_export,
    )

    path = _write_dataset(tmp_path, monkeypatch)
    payload, ext, _mime = _serialize_parquet_for_export(path)
    assert ext == ".csv"
    text = payload.decode("utf-8")
    # The dict cell must not appear double-quoted/JSON-escaped as "{""k"":""v""}".
    assert '""' not in text
    assert "{'k': 'v'}" in text or '{"k": "v"}' in text


def test_export_geojson_sends_an_infinity_as_null(tmp_path, monkeypatch):
    """A GeoJSON download holds valid JSON, as the preview does: an infinite
    property, in a cell and in a list a cell holds, goes as null, and a
    geometry with an infinite coordinate goes as a null geometry. The text
    "Infinity" stays text."""
    import json

    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.application.listing import (
        _serialize_parquet_for_export,
    )

    monkeypatch.setattr(parsers, "_shared_data_dir", lambda: tmp_path)
    frame = gpd.GeoDataFrame({
        "density": [float("inf"), 1.0],
        "ratios": [[1.0, float("-inf")], [2.0]],
        "note": ["Infinity", "plain"],
        "geometry": [Point(0, 0), Point(float("inf"), 1)],
    }, crs="EPSG:4326")
    filename = parsers.save_dataset_parquet(frame, "geodataframe")
    assert filename is not None

    payload, ext, _mime = _serialize_parquet_for_export(tmp_path / filename)

    assert ext == ".geojson"

    def refuse(token):
        raise ValueError(f"{token} is not JSON")

    features = json.loads(payload.decode("utf-8"), parse_constant=refuse)["features"]
    assert [feature["properties"] for feature in features] == [
        {"density": None, "ratios": [1.0, None], "note": "Infinity"},
        {"density": 1.0, "ratios": [2.0], "note": "plain"},
    ]
    assert [feature["geometry"] for feature in features] == [
        {"type": "Point", "coordinates": [0.0, 0.0]}, None,
    ]
