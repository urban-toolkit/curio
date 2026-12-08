"""With isolation on, the backend asks the sandbox's ``/read`` for a dataset's
extent, for the zip of a bundle, of a node's live output of several parts or
of a layer group, for a GeoParquet file's preview and GeoJSON, and for the
GeoParquet of an imported GeoPackage, OpenStreetMap extract or shapefile, and
answers what it answers with isolation off.

The sandbox here is this process's: a recording client stands in for the
backend's HTTP client and answers each call with the sandbox's own route, run
with the sandbox's isolation off, as a sandbox whose zygote this process does
not see.
"""
from __future__ import annotations

import io
import shutil
from pathlib import Path

import pytest
import requests

from utk_curio import shipped
from utk_curio.backend.tests.test_datasets.computed_test_helpers import auth_headers

CHICAGO = "data.curio.chicago-loop-layers"
CHICAGO_BUNDLE = shipped.path(f"datasets/{CHICAGO}@1/data/bundle.json")
#: The repository's example data: an OpenStreetMap extract and a shapefile.
EXAMPLE_DATA = Path(__file__).resolve().parents[4] / "docs" / "examples" / "data"


@pytest.fixture
def sandbox_calls(monkeypatch):
    """Each call the backend makes of the sandbox, ``(method, path, kind)``,
    answered by the sandbox's own routes in this process."""
    from utk_curio.backend.app.execution import sandbox_auth, sandbox_client
    from utk_curio.sandbox.app import api

    calls = []

    def answer(method, path, *, label=None, timeout=None, **kwargs):
        body = kwargs.get("json")
        calls.append((method.lower(), path, body.get("kind") if isinstance(body, dict) else None))
        with monkeypatch.context() as inside:
            inside.setenv("CURIO_ISOLATION", "off")
            inside.setattr(api, "_isolation_state", False)
            response = api.app.test_client().open(
                path, method=method.upper(), json=body, query_string=kwargs.get("params"),
                headers=sandbox_auth.sandbox_headers(kwargs.get("headers")),
            )
            try:
                answered = requests.models.Response()
                answered.status_code = response.status_code
                answered.headers.update(dict(response.headers))
                answered._content = response.get_data()
                answered._content_consumed = True
                answered.url = path
            finally:
                response.close()
        return answered

    monkeypatch.setattr(sandbox_client, "sandbox_request", answer)
    return calls


def _reads(calls):
    return [call for call in calls if call[1] == "/read"]


def test_a_datasets_extent_is_read_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A GeoTIFF's extent, in the Data Catalog's folder of the folder the
    servers started from, is read through ``/read`` and is the box it was."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_bounds

    from utk_curio.backend.app.datasets.application.extent import dataset_extent

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    (tmp_path / "datasets").mkdir()
    path = tmp_path / "datasets" / "heights.tif"
    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=4, count=1, dtype="float32",
        crs="EPSG:4326", transform=from_bounds(-87.64, 41.875, -87.62, 41.89, 4, 4),
    ) as target:
        target.write(np.ones((1, 4, 4), dtype="float32"))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")

    assert dataset_extent(path, "geotiff") == pytest.approx([-87.64, 41.875, -87.62, 41.89], abs=1e-6)
    assert _reads(sandbox_calls) == [("post", "/read", "dataset.extent")]


def test_a_saved_bundles_zip_is_written_by_the_sandbox(monkeypatch, sandbox_calls):
    """A saved bundle's zip is written through ``/read``, byte for byte the
    zip the backend writes with isolation off."""
    from utk_curio.backend.app.datasets.application.bundle_export import saved_bundle_zip

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = saved_bundle_zip("Chicago Loop Layers", str(CHICAGO_BUNDLE))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = saved_bundle_zip("Chicago Loop Layers", str(CHICAGO_BUNDLE))
    try:
        assert through_the_sandbox["download_name"] == made["download_name"]
        assert through_the_sandbox["mimetype"] == made["mimetype"] == "application/zip"
        assert Path(through_the_sandbox["path"]).read_bytes() == Path(made["path"]).read_bytes()
    finally:
        shutil.rmtree(made["cleanup"], ignore_errors=True)
        shutil.rmtree(through_the_sandbox["cleanup"], ignore_errors=True)
    assert _reads(sandbox_calls) == [("post", "/read", "bundle.zip")]


def test_a_live_outputs_zip_is_written_by_the_sandbox(client, user_and_token, monkeypatch, sandbox_calls):
    """A node's live output of a table, a geo table and a number exports
    through ``/read``, the zip it gives with isolation off."""
    import base64
    import json

    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import create_project
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    _, token = user_and_token
    project_id = create_project(client, token, name="Several outputs")
    stations = gpd.GeoDataFrame(
        {"name": ["Clark/Lake", "Grand"]},
        geometry=[Point(447000, 4637000), Point(447500, 4637800)], crs="EPSG:32616",
    )
    trees = pd.DataFrame({"tree": ["oak", "elm"], "height": [10, 12]})
    live = save_to_duckdb((trees, stations, 3), node_id="live", session_id=token)
    entry = {"node_id": "live", "filename": live, "data_type": "outputs"}
    params = {
        "dataflowId": project_id,
        "liveOutputs": base64.b64encode(json.dumps([entry]).encode()).decode(),
    }
    download = f"/api/datasets/{computed_dataset_id('live', project_id)}/download"

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = client.get(download, headers=auth_headers(token), query_string=params)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = client.get(download, headers=auth_headers(token), query_string=params)

    assert made.status_code == 200, made.get_data(as_text=True)
    assert through_the_sandbox.status_code == 200, through_the_sandbox.get_data(as_text=True)
    assert through_the_sandbox.mimetype == "application/zip"
    assert through_the_sandbox.data == made.data
    assert _reads(sandbox_calls) == [("post", "/read", "bundle.zip")]


def _stops(tmp_path):
    """A GeoParquet file of three stops, each a file of a collection too, in
    the Data Catalog's folder of the folder the servers started from."""
    import geopandas as gpd
    from shapely.geometry import Point

    (tmp_path / "datasets").mkdir()
    path = tmp_path / "datasets" / "stops.parquet"
    gpd.GeoDataFrame(
        {
            "file_id": ["f1", "f2", "f3"], "relpath": ["walk/a.jpg", "walk/b.jpg", "walk/c.jpg"],
            "ext": ["jpg", "jpg", "jpg"], "kind": ["image", "image", "image"],
            "name": ["Clark/Lake", "Grand", "Lake"], "riders": [1200.5, float("nan"), 830.0],
        },
        geometry=[Point(-87.631, 41.886), Point(-87.628, 41.891), Point(-87.627, 41.885)], crs="EPSG:4326",
    ).to_parquet(path)
    return path


@pytest.mark.parametrize("of", ["a-geo-table", "a-collections-index"])
def test_a_geoparquet_preview_is_read_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls, of):
    """A page of a GeoParquet file's rows, and of a collection's index of
    GeoParquet with its rows as node code gets them, is read through
    ``/read`` and is the page the backend reads with isolation off."""
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    path = _stops(tmp_path)
    item, collection = {"path": str(path), "format": "parquet"}, None
    if of == "a-collections-index":
        objects = tmp_path / "objects"
        objects.mkdir()
        (objects / "f2.jpg").write_bytes(b"\xff\xd8\xff")
        item = {**item, "format": "collection", "id": "imported.xwalk@1"}
        collection = {"objects": str(objects), "kind": "image"}

    def page():
        return DatasetPreviewService().preview(item, row_limit=2, offset=1, collection=collection)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = page()
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = page()

    assert made.get("unsupported") is not True, made
    assert [row["geometry"] for row in made["rows"]] == ["POINT (-87.628 41.891)", "POINT (-87.627 41.885)"]
    assert made["totalRows"] == 3
    if of == "a-collections-index":
        assert [row["path"] for row in made["rows"]] == [str(objects / "f2.jpg"), None]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "geo.preview")]


def test_a_geojson_export_is_written_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A GeoParquet file's Export is written through ``/read``, byte for byte
    the GeoJSON the backend writes with isolation off."""
    import json

    from utk_curio.backend.app.datasets.application.export import _serialize_parquet_for_export

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    path = _stops(tmp_path)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = _serialize_parquet_for_export(path)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = _serialize_parquet_for_export(path)

    assert made[1:] == (".geojson", "application/geo+json")
    assert [feature["properties"]["riders"] for feature in json.loads(made[0])["features"]] == [1200.5, None, 830.0]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "geo.geojson")]


def test_a_geopackage_import_is_converted_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A GeoPackage's layers, one in another coordinate system and one with
    no geometry, are converted through ``/read``, each the Parquet the
    backend writes with isolation off."""
    import geopandas as gpd
    import pandas as pd
    import pyogrio
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.install.gpkg import convert_gpkg_layers

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    gpkg = tmp_path / "chicago.gpkg"
    gpd.GeoDataFrame(
        {"name": ["alpha", "beta"]}, geometry=[Point(-9754000, 5143000), Point(-9755000, 5144000)], crs="EPSG:3857",
    ).to_file(gpkg, layer="stops", driver="GPKG")
    pyogrio.write_dataframe(pd.DataFrame({"code": ["a", "b"]}), gpkg, layer="lookup", driver="GPKG", append=True)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = convert_gpkg_layers(gpkg.read_bytes())
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = convert_gpkg_layers(gpkg.read_bytes())

    assert [(layer.name, layer.feature_count, layer.has_geometry) for layer in made] == [
        ("stops", 2, True), ("lookup", 2, False),
    ]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "import.gpkg")]


def test_an_osm_pbf_import_is_converted_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """An OpenStreetMap extract's layers are converted through ``/read``,
    each the GeoParquet the backend writes with isolation off."""
    from utk_curio.backend.app.datasets.install.osm_pbf import convert_osm_pbf_layers

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    pbf = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = convert_osm_pbf_layers(pbf)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = convert_osm_pbf_layers(pbf)

    assert made and all(layer.feature_count > 0 for layer in made)
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "import.osm_pbf")]


def test_a_shapefile_archive_is_converted_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A zipped shapefile, unpacked as an import unpacks it, is converted
    through ``/read``, the GeoParquet the backend writes with isolation off."""
    import zipfile

    from utk_curio.backend.app.discovery.application import archives

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    archive = tmp_path / "roads.zip"
    with zipfile.ZipFile(archive, "w") as packed:
        for part in sorted((EXAMPLE_DATA / "storage" / "city").glob("roads.*")):
            packed.write(part, part.name)

    def converted(name):
        work = tmp_path / name
        work.mkdir()
        unpacked = archives.unpack("zip", archive, name="roads.zip", work=work)
        features = archives.convert_shapefile(unpacked, work / "roads.parquet")
        return features, (work / "roads.parquet").read_bytes()

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = converted("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = converted("fork")

    assert made[0] > 0
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "import.shapefile")]


def test_a_layer_groups_zip_is_written_by_the_sandbox(client, user_and_token, tmp_path, monkeypatch, sandbox_calls):
    """A layer group's Export is written through ``/read``, the zip it gives
    with isolation off."""
    import geopandas as gpd
    import pandas as pd
    import pyogrio
    from shapely.geometry import Point

    _, token = user_and_token
    gpkg = tmp_path / "chicago.gpkg"
    gpd.GeoDataFrame(
        {"name": ["alpha", "beta"]}, geometry=[Point(-87.62, 41.88), Point(-87.63, 41.89)], crs="EPSG:4326",
    ).to_file(gpkg, layer="stops", driver="GPKG")
    pyogrio.write_dataframe(
        pd.DataFrame({"code": ["a", "b"], "label": ["Alpha", "Beta"]}), gpkg, layer="lookup", driver="GPKG", append=True,
    )
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    imported = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(gpkg.read_bytes()), "chicago.gpkg")}, content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_data(as_text=True)
    group = imported.get_json()["groupId"]

    made = client.get(f"/api/datasets/{group}/download", headers=auth_headers(token))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = client.get(f"/api/datasets/{group}/download", headers=auth_headers(token))

    assert made.status_code == 200, made.get_data(as_text=True)
    assert through_the_sandbox.status_code == 200, through_the_sandbox.get_data(as_text=True)
    assert through_the_sandbox.mimetype == "application/zip"
    assert through_the_sandbox.data == made.data
    assert _reads(sandbox_calls) == [("post", "/read", "bundle.zip")]
