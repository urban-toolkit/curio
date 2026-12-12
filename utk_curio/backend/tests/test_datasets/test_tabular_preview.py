from __future__ import annotations

from pathlib import Path

import pandas as pd

from utk_curio.backend.app.datasets.service import DatasetPreviewService
from utk_curio.sandbox.util.parsers import parseOutput
from utk_curio.sandbox.util.tabular_preview import preview_parquet_file, rows_from_parse_output


def test_rows_from_parse_output_dataframe():
    parsed = parseOutput(pd.DataFrame({"zone": ["North", "South"], "pm25": [12.1, 9.8]}))
    rows = rows_from_parse_output(parsed)
    assert rows == [{"zone": "North", "pm25": 12.1}, {"zone": "South", "pm25": 9.8}]


def test_preview_parquet_file_paginates(tmp_path: Path):
    path = tmp_path / "metrics.parquet"
    pd.DataFrame(
        {"id": [1, 2, 3], "label": ["a", "b", "c"]},
    ).to_parquet(path, index=False)

    rows, total, _ = preview_parquet_file(path, row_limit=2, offset=1)
    assert total == 3
    assert rows == [{"id": 2, "label": "b"}, {"id": 3, "label": "c"}]


def test_preview_parquet_file_geometry_renders_as_wkt(tmp_path: Path):
    """GeoParquet geometry must render as readable WKT, not raw WKB bytes (#138)."""
    import geopandas as gpd
    from shapely.geometry import Point, Polygon

    path = tmp_path / "geo.parquet"
    gpd.GeoDataFrame(
        {
            "name": ["A", "B", "C"],
            "geometry": [
                Polygon([(0, 0), (1, 0), (1, 1), (0, 0)]),
                Point(2, 3),
                None,
            ],
        },
        crs="EPSG:4326",
    ).to_parquet(path)

    rows, total, _ = preview_parquet_file(path, row_limit=10, offset=0)

    assert total == 3
    assert rows[0] == {"name": "A", "geometry": "POLYGON ((0 0, 1 0, 1 1, 0 0))"}
    assert rows[1] == {"name": "B", "geometry": "POINT (2 3)"}
    assert rows[2]["name"] == "C"
    # No cell should contain raw WKB bytes / replacement characters.
    for row in rows:
        geom = row.get("geometry")
        assert geom is None or "\ufffd" not in str(geom)


def test_dataset_preview_service_parquet(tmp_path: Path):
    path = tmp_path / "output.parquet"
    pd.DataFrame({"gid": ["x1"], "name": ["Loop"]}).to_parquet(path, index=False)

    service = DatasetPreviewService()
    payload = service.preview(
        {
            "format": "parquet",
            "path": path.as_posix(),
            "schema": {"fields": []},
        },
        row_limit=10,
        offset=0,
    )

    assert payload.get("unsupported") is not True
    assert payload["rows"][0]["gid"] == "x1"
    assert payload["totalRows"] == 1


def _saved_trips(tmp_path: Path) -> dict:
    """The catalog's preview of a saved output: a trip table whose
    ``trip_time`` is dropoff minus pickup, in microseconds, with a NaT for the
    trip that has no dropoff, written as the store writes a node's table."""
    from utk_curio.sandbox.util.codec import _write_dataframe_parquet, spill_folder_beside

    pickup = pd.to_datetime(["2024-03-01 08:00:00", "2024-03-01 09:00:00", "2024-03-01 10:00:00"]).as_unit("us")
    dropoff = pd.to_datetime(["2024-03-01 08:25:30", "2024-03-01 10:01:00", None]).as_unit("us")
    path = tmp_path / "trips.parquet"
    _write_dataframe_parquet(
        pd.DataFrame({"trip": [1, 2, 3], "trip_time": dropoff - pickup}), path, spill_folder=spill_folder_beside(path),
    )
    return DatasetPreviewService().preview(
        {"format": "parquet", "path": path.as_posix(), "schema": {"fields": []}},
        row_limit=10,
        offset=0,
    )


def test_a_saved_outputs_preview_names_each_columns_dtype(tmp_path: Path):
    """The Data Catalog's preview of a saved output names each column's pandas
    dtype, as the envelope's ``schema`` names it: its table reads a duration
    column (``timedelta64[us]``) in words. The cells keep the counts of the
    column's unit that the next node and the charts read."""
    payload = _saved_trips(tmp_path)

    assert payload.get("dtypes") == {"trip": "int64", "trip_time": "timedelta64[us]"}
    assert [row["trip_time"] for row in payload["rows"]] == [1530000000, 3660000000, None]


def test_a_saved_outputs_schema_names_a_duration_column_by_its_unit(tmp_path: Path):
    """The Schema tab of a saved output names a duration column's type
    ``duration[<unit>]``, the unit its counts are of, where its sample alone,
    a count, would make it a number."""
    fields = _fields_by_name(_saved_trips(tmp_path))

    assert fields["trip_time"]["type"] == "duration[us]"
    assert fields["trip_time"]["nullable"] is True
    assert fields["trip"]["type"] == "integer"


def test_rows_from_parse_output_renders_secondary_geometry_as_wkt():
    """A secondary geometry column previews as WKT, matching the parquet path (C6).

    ``gdf['centroid'] = gdf.centroid`` used to crash ``parseOutput`` outright.
    Now that it serializes, the cell arrives as a GeoJSON dict and would render
    as ``{'type': 'Point', 'coordinates': [...]}`` in a table -- which is not a
    good resting state either. The parquet preview already renders geometry as
    WKT, so both paths must agree or the catalog browser and the Data Pool table
    show the same dataset differently.
    """
    import geopandas as gpd
    from shapely.geometry import Polygon

    gdf = gpd.GeoDataFrame(
        {"name": ["A"]},
        geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 0)])],
        crs="EPSG:4326",
    )
    gdf["centroid"] = gdf.geometry.representative_point()

    rows = rows_from_parse_output(parseOutput(gdf))

    assert rows[0]["name"] == "A"
    assert rows[0]["centroid"].startswith("POINT (")


def test_parse_output_and_parquet_previews_agree_on_geometry(tmp_path: Path):
    """The two preview paths render the same geometry the same way."""
    import geopandas as gpd
    from shapely.geometry import Polygon

    polygon = Polygon([(0, 0), (1, 0), (1, 1), (0, 0)])
    gdf = gpd.GeoDataFrame({"name": ["A"]}, geometry=[polygon], crs="EPSG:4326")

    path = tmp_path / "agree.parquet"
    gdf.to_parquet(path)
    parquet_rows, _, _ = preview_parquet_file(path, row_limit=10, offset=0)

    # Same geometry, but reached through the parseOutput path as a secondary
    # column, where it arrives as a GeoJSON dict rather than a geometry dtype.
    as_secondary = gpd.GeoDataFrame(
        {"name": ["A"]}, geometry=[polygon], crs="EPSG:4326"
    )
    as_secondary["other"] = [polygon]
    parsed_rows = rows_from_parse_output(parseOutput(as_secondary))

    assert parsed_rows[0]["other"] == parquet_rows[0]["geometry"]


def _fields_by_name(payload: dict) -> dict:
    return {field["name"]: field for field in payload["schema"]["fields"]}


def test_parquet_nullability_comes_from_the_file_statistics(tmp_path: Path):
    """#444: a Parquet column is nullable only when the file holds a null in it.

    The null sits past the preview's sample, so only the file's own
    statistics can know about it.
    """
    path = tmp_path / "output.parquet"
    pd.DataFrame(
        {"gid": ["a", "b", "c", "d"], "score": [1.0, 2.0, 3.0, None]}
    ).to_parquet(path, index=False)

    payload = DatasetPreviewService().preview(
        {"format": "parquet", "path": path.as_posix(), "schema": {"fields": []}},
        row_limit=2,
        offset=0,
    )

    fields = _fields_by_name(payload)
    assert fields["gid"]["nullable"] is False
    assert fields["score"]["nullable"] is True


def test_csv_nullability_is_true_only_where_the_sample_has_an_empty_cell(tmp_path: Path):
    """#444: a CSV has no schema, so a column the sample shows no gap in is
    left unknown rather than marked nullable."""
    path = tmp_path / "rows.csv"
    path.write_text("gid,name\nx1,Loop\nx2,\n", encoding="utf-8")

    payload = DatasetPreviewService().preview(
        {"format": "csv", "path": path.as_posix(), "schema": {"fields": []}},
        row_limit=10,
        offset=0,
    )

    fields = _fields_by_name(payload)
    assert fields["name"]["nullable"] is True
    assert "nullable" not in fields["gid"]
