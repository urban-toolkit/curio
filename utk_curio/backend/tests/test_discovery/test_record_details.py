"""The details read from a collection's files, added to its index: the index
keeps what its file says of its geometry, as written."""

from __future__ import annotations

import json


def test_record_details_keeps_the_index_geo_metadata_as_written(tmp_path):
    """The index's ``geo`` key is the bytes it was once the details are in,
    a member of its own among them, and its rows hold the details, with its
    geometry and its columns' order as they were."""
    import geopandas as gpd
    import pyarrow.parquet as pq
    from shapely.geometry import Point

    from utk_curio.backend.app.discovery.application import cache_collection

    path = tmp_path / "index.parquet"
    gpd.GeoDataFrame(
        {
            "file_id": ["a" * 16, "b" * 16], "name": ["a.mp4", "b.mp4"], "ext": ["mp4", "mp4"],
            "kind": ["video", "video"], "bytes": [1, 2],
        },
        geometry=[Point(-87.62, 41.88), Point(-87.63, 41.87)], crs=4326,
    ).to_parquet(path)
    table = pq.read_table(path)
    geo = json.loads(table.schema.metadata[b"geo"])
    geo["creator"] = {"library": "the survey's indexer", "version": "2"}
    written = json.dumps(geo).encode("utf-8")
    pq.write_table(table.replace_schema_metadata({**table.schema.metadata, b"geo": written}), path)

    cache_collection.record_details(str(path), {"a" * 16: {"duration_s": 2.5}, "b" * 16: {"duration_s": 1.0}})

    assert pq.read_schema(path).metadata[b"geo"] == written
    frame = gpd.read_parquet(path)
    assert list(frame["duration_s"]) == [2.5, 1.0]
    assert list(frame.columns) == ["file_id", "name", "ext", "kind", "duration_s", "bytes", "geometry"]
    assert frame.crs.to_epsg() == 4326
    assert [(point.x, point.y) for point in frame.geometry] == [(-87.62, 41.88), (-87.63, 41.87)]
