"""With isolation on, the backend asks the sandbox's ``/read`` for a dataset's
extent, for the zip of a bundle, of a node's live output of several parts or
of a layer group, for a Parquet file's preview, its Export, GeoJSON or CSV,
and its first rows, for a GeoJSON file's page and first rows, for the
GeoParquet of an imported GeoPackage,
OpenStreetMap extract or shapefile, for the table a Discovery source's geo
files combine into, for an area's box in a remote GeoParquet file's
coordinates, for the GeoJSON a Discovery add keeps of an OpenStreetMap
layer, for each table of a GTFS feed as Parquet, and for a collection's
index with its metadata table joined on, and answers what it answers with
isolation off.

An Export of GeoJSON, of CSV or of a zip, and a preview, whose folder, this
process's own, cannot be made, whose read cannot be made now or cannot write
what it makes in its own folder, or whose file the read made cannot be
opened now to be read back or sent, is answered as a read that cannot be
made now: 503, or a preview that shows the refusal's words. An error of
another reason keeps its answer.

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


def _trips(tmp_path):
    """A Parquet file of three trips, a table that is no geo table, in the
    Data Catalog's folder of the folder the servers started from: a count
    missing and one infinite, and a day missing."""
    import datetime

    import pandas as pd

    (tmp_path / "datasets").mkdir()
    path = tmp_path / "datasets" / "trips.parquet"
    pd.DataFrame({
        "borough": ["Bronx", "Queens", "Kings"], "riders": [12.0, float("nan"), float("inf")],
        "day": [datetime.date(2024, 1, 1), datetime.date(2024, 1, 2), None],
    }).to_parquet(path)
    return path


#: The kind of read each case below asks ``/read`` for.
PLAIN_PARQUET_READS = {"export": "geo.geojson", "preview": "geo.preview", "first-rows": "parquet.first_rows"}


@pytest.mark.parametrize("of", list(PLAIN_PARQUET_READS))
def test_a_plain_parquet_files_export_preview_and_first_rows_are_read_by_the_sandbox(
    tmp_path, monkeypatch, sandbox_calls, of,
):
    """A Parquet file that holds no geo table is read through ``/read`` for
    its Export, its CSV (``kinds.geo_geojson``), for a page of its preview,
    with the null counts its fields name (``kinds.geo_preview``), and for
    the first rows the agents read (``kinds.parquet_first_rows``), which
    reach the backend as JSON, a date as its text and an infinity as itself:
    each is what the backend reads with isolation off."""
    from utk_curio.backend.app.datasets.application.export import _serialize_parquet_for_export
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    path = _trips(tmp_path)

    def read():
        if of == "export":
            return _serialize_parquet_for_export(path)
        if of == "preview":
            return DatasetPreviewService().preview({"path": str(path), "format": "parquet"}, row_limit=2, offset=1)
        return DatasetPreviewService().first_rows(path, "parquet", limit=3, account=None)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = read()
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = read()

    if of == "export":
        assert made[1:] == (".csv", "text/csv")
        assert made[0].decode("utf-8").splitlines()[0] == "borough,riders,day"
    elif of == "preview":
        assert made.get("unsupported") is not True, made
        assert (made["totalRows"], [row["borough"] for row in made["rows"]]) == (3, ["Queens", "Kings"])
        assert [(field["name"], field.get("nullable")) for field in made["schema"]["fields"]] == [
            ("borough", False), ("riders", True), ("day", True),
        ]
    else:
        assert made == [
            {"borough": "Bronx", "riders": 12.0, "day": "2024-01-01"},
            {"borough": "Queens", "riders": None, "day": "2024-01-02"},
            {"borough": "Kings", "riders": float("inf"), "day": None},
        ]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", PLAIN_PARQUET_READS[of])]


def _stop_features(*names):
    """A GeoJSON FeatureCollection of one point named after each of *names*
    (``stop``), as text."""
    import json

    return json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"stop": name}, "geometry": {"type": "Point", "coordinates": [-87.63, 41.88]}}
        for name in names
    ]})


@pytest.mark.parametrize("of", ["a-dataset", "a-bundles-part", "first-rows"])
def test_a_geojson_files_page_and_first_rows_are_read_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls, of):
    """A page of a GeoJSON file, a dataset's or a bundle's part's, and the
    first rows the agents read of it, are read through ``/read``
    (``kinds.geojson_preview``), and are what the backend reads with
    isolation off: with isolation on, the backend's process parses the page
    the read wrote, not the file."""
    import json

    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    folder = tmp_path / "datasets" / "computed.stops@1"
    (folder / "data" / "parts").mkdir(parents=True)
    path = folder / "data" / "parts" / "00_geodataframe.geojson"
    path.write_text(_stop_features("alpha", "beta", "gamma"), encoding="utf-8")
    bundle = folder / "data" / "bundle.json"
    bundle.write_text(json.dumps({"version": 1, "parts": [
        {"index": 0, "label": "Stops", "kind": "geodataframe", "format": "geojson",
         "file": "data/parts/00_geodataframe.geojson"},
    ]}), encoding="utf-8")

    def read():
        if of == "a-dataset":
            return DatasetPreviewService().preview({"path": str(path), "format": "geojson"}, row_limit=2, offset=1)
        if of == "a-bundles-part":
            return DatasetPreviewService().preview(
                {"path": str(bundle), "format": "bundle"}, row_limit=2, offset=1, part_index=0,
            )
        return DatasetPreviewService().first_rows(path, "geojson", limit=3, account=None)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = read()
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = read()

    if of == "first-rows":
        assert made == [{"stop": name, "geometry": "Point"} for name in ("alpha", "beta", "gamma")]
    else:
        assert made.get("unsupported") is not True, made
        assert (made["totalRows"], [row["stop"] for row in made["rows"]]) == (3, ["beta", "gamma"])
        assert made["schema"]["geometryType"] == "Point"
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "geojson.preview")]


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
    made, left_out = convert_gpkg_layers(gpkg.read_bytes(), account=None)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = convert_gpkg_layers(gpkg.read_bytes(), account=None)

    assert [(layer.name, layer.feature_count, layer.has_geometry) for layer in made] == [
        ("stops", 2, True), ("lookup", 2, False),
    ]
    assert left_out == []
    assert through_the_sandbox == (made, left_out)
    assert _reads(sandbox_calls) == [("post", "/read", "import.gpkg")]


def test_an_osm_pbf_import_is_converted_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """An OpenStreetMap extract's layers are converted through ``/read``,
    each the GeoParquet the backend writes with isolation off."""
    from utk_curio.backend.app.datasets.install.osm_pbf import convert_osm_pbf_layers

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    pbf = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made, left_out = convert_osm_pbf_layers(pbf, account=None)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = convert_osm_pbf_layers(pbf, account=None)

    assert made and all(layer.feature_count > 0 for layer in made)
    assert through_the_sandbox == (made, left_out)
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
        features = archives.convert_shapefile(unpacked, work / "roads.parquet", account=None)
        return features, (work / "roads.parquet").read_bytes()

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = converted("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = converted("fork")

    assert made[0] > 0
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "import.shapefile")]


def _geo_files(folder):
    """Two GeoJSON files of a source, in Web Mercator, each named by a
    route, a day, a time and a number its template captures, each with a
    property named as one of those captures (``day``), as the Discovery
    Catalog finds them: ``(resource, files)``."""
    from datetime import date, datetime
    from types import SimpleNamespace

    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.backend.app.discovery.domain.manifest import ResourceSpec
    from utk_curio.backend.app.discovery.domain.templates import compile_template

    spec = ResourceSpec(
        id="stops", name="Stops", kind="table", format="geojson",
        template=compile_template("{route}/{day:date}/{hour:%H%M}-{n:int}.geojson"),
    )
    files = []
    for index, (route, day, hour, n) in enumerate((("red", date(2024, 1, 1), "0830", 7), ("blue", date(2024, 1, 2), "1715", 12))):
        relpath = f"{route}/{day.isoformat()}/{hour}-{n}.geojson"
        path = folder / relpath
        path.parent.mkdir(parents=True)
        gpd.GeoDataFrame(
            {"stop": [f"alpha-{index}", f"beta-{index}"], "day": ["monday", "tuesday"]},
            geometry=[Point(-9754000.0 - index, 5143000.0), Point(-9755000.0, 5144000.0 + index)], crs="EPSG:3857",
        ).to_file(path, driver="GeoJSON")
        values = {"route": route, "day": day, "hour": datetime.strptime(hour, "%H%M"), "n": n}
        files.append(SimpleNamespace(relpath=relpath, values=values, size=path.stat().st_size, path=path))
    return spec, files


def test_geo_files_are_combined_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A source's GeoJSON files are combined through ``/read`` into the
    GeoParquet table the backend writes with isolation off: in longitude and
    latitude, each row with its file's captures, typed as the template types
    them, and its file's path, a capture whose name a property takes kept
    under its own column."""
    import pyarrow.parquet as pq

    from utk_curio.backend.app.discovery.application import combine_tables

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    spec, files = _geo_files(tmp_path / "source")

    def combined(name):
        work = tmp_path / name
        work.mkdir()
        made = combine_tables.combine(
            spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
            account=None,
        )
        return made.rows, tuple(pq.read_schema(made.path).names), made.path.read_bytes()

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = combined("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = combined("fork")

    assert made[:2] == (4, ("stop", "day", "geometry", "route", "day_from_path", "hour", "n", "source_file"))
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.combine")]


def test_geo_files_in_two_coordinate_systems_are_refused_by_the_sandbox_in_its_words(tmp_path, monkeypatch, sandbox_calls):
    """Files of a source in two coordinate systems are refused through
    ``/read`` with the words the backend refuses them with, isolation off."""
    import geopandas as gpd

    from utk_curio.backend.app.discovery.application import combine_tables

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    spec, files = _geo_files(tmp_path / "source")
    gpd.read_file(files[1].path).to_crs(4326).to_file(files[1].path, driver="GeoJSON")

    def refused(name):
        work = tmp_path / name
        work.mkdir()
        with pytest.raises(combine_tables.CombineError) as caught:
            combine_tables.combine(
                spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
                account=None,
            )
        return str(caught.value)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    words = refused("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = refused("fork")

    assert words.startswith("Stops: blue/2024-01-02/1715-12.geojson is in EPSG:4326, the others in EPSG:3857;"), words
    assert through_the_sandbox == words
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.combine")]


def test_geo_files_that_cannot_be_read_fail_as_a_combine_in_words_that_name_no_folder(
    tmp_path, monkeypatch, sandbox_calls,
):
    """Files of a source the reader cannot read fail their combine as a
    combine of table files does, "<source>: the files could not be combined
    (<the reader's words>)", with no class name, the reader's words naming
    the file and none of the folders it was read from: the same words with
    isolation on and off."""
    import os

    from utk_curio.backend.app.discovery.application import combine_tables

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    spec, files = _geo_files(tmp_path / "source")
    files[1].path.write_text("this is not geojson\n", encoding="utf-8")

    def refused(name):
        work = tmp_path / name
        work.mkdir()
        with pytest.raises(combine_tables.CombineError) as caught:
            combine_tables.combine(
                spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
                account=None,
            )
        return str(caught.value)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    words = refused("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = refused("fork")

    assert words.startswith("Stops: the files could not be combined ("), words
    assert "1715-12.geojson" in words, words
    assert not any(folder in words for folder in (str(tmp_path), os.path.realpath(tmp_path), "read-inbox")), words
    assert through_the_sandbox == words
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.combine")]


def _remote(name, crs):
    """A remote GeoParquet file whose geometry column names the coordinate
    system *crs*, as its footer gives it, with one row group in any area."""
    from types import SimpleNamespace

    return SimpleNamespace(
        url=f"https://data.example/{name}.parquet", footer={},
        geo=lambda: {"primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "crs": crs}}},
        requests=[], row_groups_meeting=lambda box: [0], planned_bytes=lambda groups: 0,
    )


def test_an_area_is_placed_on_a_remote_file_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """An area in longitude and latitude is moved into the coordinates of
    remote GeoParquet files in Web Mercator through ``/read``, once for the
    files that share their coordinate system, the box the backend makes with
    isolation off; a file whose coordinate system does not read is refused
    in the same words."""
    from pyproj import CRS

    from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError
    from utk_curio.backend.app.discovery.infrastructure import parquet_area

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    mercator = CRS.from_epsg(3857).to_json_dict()
    area = (-87.64, 41.87, -87.62, 41.89)

    def placed():
        parts = parquet_area.plan(
            [_remote("a", mercator), _remote("b", mercator)], area, bound=1 << 20, what="stops", account=None,
        )
        with pytest.raises(UnsupportedFormatError) as caught:
            parquet_area.area_in(_remote("c", "not a coordinate system"), area)
        return [part.box for part in parts], str(caught.value)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = placed()
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = placed()

    assert made[0][0] == pytest.approx((-9756040.17, 5141525.92, -9753813.78, 5144516.19), abs=0.01)
    assert made[0][1] == made[0][0]
    assert made[1].startswith("c.parquet names a coordinate system Curio cannot read ("), made[1]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.area")] * 2


def _an_autark_layer(folder, text):
    """A layer file Autark's loader wrote for a Discovery add, holding
    *text*, as the add holds it (``autark_osm.LoadedLayer``)."""
    from types import SimpleNamespace

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "roads.geojson"
    path.write_text(text, encoding="utf-8")
    return SimpleNamespace(layer="roads", path=path, features=1)


def test_an_openstreetmap_layer_is_moved_to_longitude_and_latitude_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A road in the Autark workspace's World Mercator, its speed as text, is
    kept through ``/read`` as the GeoJSON the backend keeps with isolation
    off: its positions in longitude and latitude, its speed a number in
    km/h, and autk-db's own keys, the collection's ``bbox`` and the
    feature's ``id``, left out."""
    import json

    from utk_curio.backend.app.discovery.application.service_acquire import layer_geojson

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    road = {
        "type": "Feature", "id": "way/301", "properties": {"osm_id": 301, "highway": "primary", "maxspeed": "45 mph"},
        "geometry": {"type": "LineString", "coordinates": [[-9754000.0, 5113000.0], [-9755000.0, 5114000.0]]},
    }
    layer = _an_autark_layer(
        tmp_path / "work", json.dumps({"type": "FeatureCollection", "bbox": [1, 2, 3, 4], "features": [road]}),
    )

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = layer_geojson(layer, in_wgs84=False, what="OpenStreetMap", account=None)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = layer_geojson(layer, in_wgs84=False, what="OpenStreetMap", account=None)

    kept = json.loads(made)
    (feature,) = kept["features"]
    positions = [value for point in feature["geometry"]["coordinates"] for value in point]
    assert positions == pytest.approx([-87.6216728, 41.8700048, -87.630656, 41.8767188], abs=1e-7)
    assert feature["properties"] == {"osm_id": 301, "highway": "primary", "maxspeed": 72.42}
    assert sorted(kept) == ["features", "type"] and sorted(feature) == ["geometry", "properties", "type"]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.osm_layer")]


def test_an_openstreetmap_layer_that_does_not_parse_fails_its_add_in_the_reads_words(tmp_path, monkeypatch, sandbox_calls):
    """A layer file that is not JSON fails its add in words that name the
    source and the layer, then the parser's, the same with isolation on and
    off."""
    from utk_curio.backend.app.discovery.application.service_acquire import layer_geojson
    from utk_curio.backend.app.discovery.domain.errors import DiscoveryError

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    layer = _an_autark_layer(tmp_path / "work", "this is not json\n")

    def refused():
        with pytest.raises(DiscoveryError) as caught:
            layer_geojson(layer, in_wgs84=False, what="OpenStreetMap", account=None)
        return str(caught.value)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    words = refused()
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = refused()

    assert words == "OpenStreetMap: its roads layer could not be read (Expecting value: line 1 column 1 (char 0))"
    assert through_the_sandbox == words
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.osm_layer")]


#: A GTFS feed's tables: a stop with no coordinates, a shape of three points
#: out of sequence order and one of one point, and a route whose id has a
#: leading zero.
GTFS_FEED = {
    "stops": "stop_id,stop_name,stop_lat,stop_lon\n0042,One,41.885737,-87.630886\n0043,Two,41.8857,-87.629\n"
             "0100,Node,,\n",
    "shapes": "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\nS01,41.885737,-87.630886,2\n"
              "S01,41.88574,-87.627835,10\nS01,41.8857,-87.629,5\nS02,41.9,-87.6,1\n",
    "routes": "route_id,route_short_name,route_type\n007,7,3\n",
}


def _gtfs_tables(folder):
    """:data:`GTFS_FEED`'s tables as a download unpacks them: each name to
    its file."""
    folder.mkdir(parents=True)
    tables = {}
    for name, text in GTFS_FEED.items():
        tables[name] = folder / f"{name}.txt"
        tables[name].write_text(text, encoding="utf-8")
    return tables


def test_a_gtfs_feeds_tables_are_converted_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """Each table of a GTFS feed is converted through ``/read``, a read per
    table, into the layers the backend writes with isolation off, in the
    same order: stops as points with the stop that has no coordinates kept,
    shapes as lines with the shape of one point left out, and the routes as
    a table."""
    from utk_curio.backend.app.discovery.application import gtfs

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    tables = _gtfs_tables(tmp_path / "feed")

    def converted(name):
        work = tmp_path / name
        work.mkdir()
        return [
            (layer.name, layer.rows, layer.geometry, layer.path.read_bytes())
            for layer in gtfs.convert(tables, work, account=None)
        ]

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = converted("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = converted("fork")

    assert [layer[:3] for layer in made] == [("stops", 3, True), ("shapes", 1, True), ("routes", 1, False)]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.gtfs")] * 3


def test_a_gtfs_table_whose_rows_do_not_convert_fails_in_the_same_words_through_the_sandbox(
    tmp_path, monkeypatch, sandbox_calls,
):
    """A table of a feed whose rows DuckDB cannot convert, a line longer than
    it reads, fails the feed in words that name the table and none of the
    folders it was read from, the same with isolation on and off."""
    import os

    from utk_curio.backend.app.discovery.application import gtfs
    from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    tables = _gtfs_tables(tmp_path / "feed")
    tables["routes"].write_text("x,y\n" + "1,2\n" * 30000 + "3," + "9" * (2200 * 1024) + "\n", encoding="utf-8")

    def refused(name):
        work = tmp_path / name
        work.mkdir()
        with pytest.raises(UnsupportedFormatError) as caught:
            gtfs.convert(tables, work, account=None)
        return str(caught.value)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    words = refused("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = refused("fork")

    assert words.startswith("the GTFS feed's routes.txt could not be converted ("), words[:300]
    assert not any(folder in words for folder in (str(tmp_path), os.path.realpath(tmp_path), "read-inbox")), (
        words[:300]
    )
    assert through_the_sandbox == words
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.gtfs")] * 3


def test_a_gtfs_table_outside_the_reference_is_left_out_only_when_it_does_not_read_as_csv(
    tmp_path, monkeypatch, sandbox_calls,
):
    """A table of a feed that the GTFS reference does not define is left out
    of the feed's layers when DuckDB cannot read it as CSV, here a quote
    that never closes. One whose columns DuckDB does not describe for
    another error, here out of memory, fails the feed in words that name
    the table and say why, the same with isolation on and off."""
    import duckdb

    from utk_curio.backend.app.discovery.application import gtfs
    from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError
    from utk_curio.sandbox.reads import gtfs as table_reads

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    tables = _gtfs_tables(tmp_path / "feed")
    tables["scrawl"] = tmp_path / "feed" / "scrawl.txt"
    tables["scrawl"].write_text('a,b\n"1,2\n3,4\n', encoding="utf-8")
    notes = tmp_path / "feed" / "notes.txt"
    notes.write_text("note\nfirst\n", encoding="utf-8")
    said = "Out of Memory Error: failed to allocate data of size 256.0 KiB (32.0 MiB/32.0 MiB used)"
    described = table_reads._columns

    def columns(con, source):
        found = described(con, source)
        if list(found) == ["note"]:
            raise duckdb.OutOfMemoryException(said)
        return found

    monkeypatch.setattr(table_reads, "_columns", columns)

    def converted(work):
        work.mkdir()
        return [layer.name for layer in gtfs.convert(tables, work, account=None)]

    def refused(work):
        work.mkdir()
        with pytest.raises(UnsupportedFormatError) as caught:
            gtfs.convert({**tables, "notes": notes}, work, account=None)
        return str(caught.value)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    layers, words = converted(tmp_path / "off"), refused(tmp_path / "off-notes")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = converted(tmp_path / "fork"), refused(tmp_path / "fork-notes")

    assert layers == ["stops", "shapes", "routes"]
    assert words == f"the GTFS feed's notes.txt could not be read ({said})"
    assert through_the_sandbox == (layers, words)
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.gtfs")] * 7


#: A frames collection's metadata table: where each frame was, and its speed.
FRAMES_TABLE = b"file_name,lat,lon,speed\nf_1.jpg,41.88,-87.63,3\nf_2.jpg,41.89,-87.62,4\n"


def _frames_with_a_table(folder, relpath, table):
    """A source's collection of two frames whose metadata table, the bytes
    *table* a bucket holds at *relpath*, names each frame by its file: the
    source's manifest, the resource, the bucket, and the index before its
    join with its columns."""
    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
    from utk_curio.backend.tests.test_discovery.conftest import a_storage_manifest, write_source
    from utk_curio.backend.tests.test_discovery.test_storage_add_path import MemoryBucket

    source = write_source(folder / "discovery", "source.example.folder@1", a_storage_manifest(folder, [
        {"id": "f", "name": "Frames", "kind": "frames", "path": "clips/{sequence}/f_{frame:int}.jpg",
         "metadata": {"path": relpath}},
    ]))
    manifest = load_source_manifest(source)
    spec = manifest.resources[0]
    rows = [{
        "file_id": index_collection.file_id(f"clips/a/f_{number}.jpg"), "relpath": f"clips/a/f_{number}.jpg",
        "name": f"f_{number}.jpg", "ext": "jpg", "kind": "image", "sequence": "a", "frame": number, "t_s": None,
        "bytes": 3, "mtime": None,
    } for number in (1, 2)]
    frame, columns = index_collection.to_frame(spec, rows)
    return manifest, spec, MemoryBucket({relpath: table}), frame, columns


def test_a_collections_metadata_table_is_joined_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A collection's metadata table, fetched from a bucket, is joined onto
    its index through ``/read``, into the index and the summary of its rows
    the backend makes with isolation off: each frame where the table says it
    was, with the table's other columns."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import index_collection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    manifest, spec, bucket, frame, columns = _frames_with_a_table(tmp_path, "clips/telemetry.csv", FRAMES_TABLE)

    def joined(name):
        dest = tmp_path / name / "index.parquet"
        dest.parent.mkdir()
        gps, summary = index_collection.join_metadata(manifest, bucket, spec, frame, columns, dest, account=None)
        return gps, summary, dest.read_bytes()

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = joined("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = joined("fork")

    index = pd.read_parquet(io.BytesIO(made[2]))
    assert list(index["gps_lat"]) == [41.88, 41.89] and list(index["speed"]) == [3, 4]
    assert made[:2] == (True, {
        "counts": {"image": 2}, "probeErrors": 0, "sequences": 1, "bounds": [-87.63, 41.88, -87.62, 41.89],
    })
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.metadata")]


def test_a_metadata_table_that_does_not_read_fails_in_the_same_words_through_the_sandbox(
    tmp_path, monkeypatch, sandbox_calls,
):
    """A metadata table that does not read as its name says, a Parquet table
    whose bytes are a CSV's, fails the add in words that name the table and
    none of the folders it was read from, the same with isolation on and
    off."""
    import os

    from utk_curio.backend.app.discovery.application import index_collection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    manifest, spec, bucket, frame, columns = _frames_with_a_table(tmp_path, "clips/telemetry.parquet", FRAMES_TABLE)

    def refused(name):
        dest = tmp_path / name / "index.parquet"
        dest.parent.mkdir()
        with pytest.raises(index_collection.IndexError_) as caught:
            index_collection.join_metadata(manifest, bucket, spec, frame, columns, dest, account=None)
        return str(caught.value)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    words = refused("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = refused("fork")

    assert words.startswith("Frames: the metadata table clips/telemetry.parquet could not be read ("), words
    assert not any(folder in words for folder in (str(tmp_path), os.path.realpath(tmp_path), "read-inbox")), words
    assert through_the_sandbox == words
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.metadata")]


def test_the_coordinate_systems_a_metadata_table_names_are_cut_at_their_bound(tmp_path, monkeypatch, sandbox_calls):
    """The coordinate systems a collection's block names from its metadata
    table's ``crs`` column are cut at ``MAX_CRS_LABEL_CHARACTERS``: one as
    long as that is named whole, one past it cut there, the same with
    isolation on and off."""
    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.sandbox.reads.collection_index import MAX_CRS_LABEL_CHARACTERS

    at = "A" * MAX_CRS_LABEL_CHARACTERS
    past = "B" * (MAX_CRS_LABEL_CHARACTERS + 1)
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    manifest, spec, bucket, frame, columns = _frames_with_a_table(
        tmp_path, "clips/telemetry.csv", f"file_name,crs\nf_1.jpg,{at}\nf_2.jpg,{past}\n".encode(),
    )

    def named(name):
        dest = tmp_path / name / "index.parquet"
        dest.parent.mkdir()
        _gps, summary = index_collection.join_metadata(manifest, bucket, spec, frame, columns, dest, account=None)
        return summary.get("crs")

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = named("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = named("fork")

    assert made == [at, "B" * MAX_CRS_LABEL_CHARACTERS]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.metadata")]


@pytest.mark.parametrize("missing", ["none", "nan", "a-numpy-nan", "a-column-of-numpy-floats"])
def test_a_row_of_a_collections_index_whose_latitude_or_longitude_is_missing_has_no_position(tmp_path, missing):
    """The index of a collection's files gives a row its position, a point
    at its longitude and latitude, where it holds both
    (``collection_index.write_index``): a row whose latitude or longitude is
    None, NaN or a numpy NaN, in a column of objects or of numpy floats, has
    none, and the other rows keep theirs."""
    import geopandas as gpd
    import numpy as np
    import pandas as pd

    from utk_curio.sandbox.reads.collection_index import write_index

    if missing == "a-column-of-numpy-floats":
        lat, lon = pd.Series([41.88, np.nan, 41.89]), pd.Series([-87.63, -87.62, np.nan])
    else:
        gone = {"none": None, "nan": float("nan"), "a-numpy-nan": np.float64("nan")}[missing]
        lat = pd.Series([41.88, gone, 41.89], dtype=object)
        lon = pd.Series([-87.63, -87.62, gone], dtype=object)
    frame = pd.DataFrame({"file_name": ["a.jpg", "b.jpg", "c.jpg"], "gps_lat": lat, "gps_lon": lon})
    dest = tmp_path / "index.parquet"

    gps = write_index(frame, ["file_name", "gps_lat", "gps_lon"], dest)

    points = [None if point is None else (point.x, point.y) for point in gpd.read_parquet(dest).geometry]
    assert (gps, points) == (True, [(-87.63, 41.88), None, None])


def _table_files(folder, texts):
    """A source's CSV files, *texts* by relpath, read with a ``;`` between
    values, each named by a sensor and a day its template captures, as the
    Discovery Catalog finds them: ``(resource, files)``."""
    from datetime import date
    from types import SimpleNamespace

    from utk_curio.backend.app.discovery.domain.manifest import ResourceSpec
    from utk_curio.backend.app.discovery.domain.templates import compile_template

    spec = ResourceSpec(
        id="readings", name="Readings", kind="table", format="csv",
        template=compile_template("{sensor}/{day:date}.csv"), options={"delimiter": ";"},
    )
    files = []
    for relpath, text in texts.items():
        path = folder / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        sensor, day = relpath.removesuffix(".csv").split("/")
        values = {"sensor": sensor, "day": date.fromisoformat(day)}
        files.append(SimpleNamespace(relpath=relpath, values=values, size=path.stat().st_size, path=path))
    return spec, files


def test_a_sources_table_files_are_combined_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A source's CSV files are combined through ``/read`` into the table the
    backend writes with isolation off: their columns matched by name, a
    column a file lacks empty in its rows, each row with its file's captures
    and its file's path, a capture whose name a file's column takes kept
    under a column of its own, and the files in the order of their paths."""
    import pandas as pd
    import pyarrow.parquet as pq

    from utk_curio.backend.app.discovery.application import combine_tables

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    spec, files = _table_files(tmp_path / "source", {
        "north/2024-01-02.csv": "t;value;day\n1;0.5;tuesday\n2;0.75;tuesday\n",
        "east/2024-01-01.csv": "t;value;unit\n1;3;mm\n",
    })

    def combined(name):
        work = tmp_path / name
        work.mkdir()
        made = combine_tables.combine(
            spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
            account=None,
        )
        return made.rows, tuple(pq.read_schema(made.path).names), made.path.read_bytes()

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = combined("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = combined("fork")

    table = pd.read_parquet(io.BytesIO(made[2]))
    assert made[:2] == (3, ("t", "value", "day", "unit", "sensor", "day_from_path", "source_file"))
    assert list(table["source_file"]) == ["east/2024-01-01.csv", "north/2024-01-02.csv", "north/2024-01-02.csv"]
    assert table["unit"].isna().tolist() == [False, True, True]
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.combine")]


def test_table_files_that_do_not_read_fail_in_the_same_words_through_the_sandbox(
    tmp_path, monkeypatch, sandbox_calls,
):
    """Table files DuckDB cannot read as their format, a Parquet table whose
    bytes are a CSV's, fail the combine in words that name the resource and
    none of the folders they were read from, the same with isolation on and
    off."""
    import os
    from dataclasses import replace

    from utk_curio.backend.app.discovery.application import combine_tables

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    spec, files = _table_files(tmp_path / "source", {"north/2024-01-02.csv": "t;value\n1;0.5\n"})
    spec = replace(spec, format="parquet")

    def refused(name):
        work = tmp_path / name
        work.mkdir()
        with pytest.raises(combine_tables.CombineError) as caught:
            combine_tables.combine(
                spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
                account=None,
            )
        return str(caught.value)

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    words = refused("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = refused("fork")

    assert words.startswith("Readings: the files could not be read as parquet ("), words
    assert not any(folder in words for folder in (str(tmp_path), os.path.realpath(tmp_path), "read-inbox")), words
    assert through_the_sandbox == words
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.combine")]


def test_a_json_lines_files_rows_are_read_into_parts_by_the_sandbox(tmp_path, monkeypatch, sandbox_calls):
    """A JSON Lines file is read through ``/read``, a read for each part,
    into the Parquet parts the backend writes with isolation off, in line
    order, and the lines it skipped are counted the same, by the number of
    their line in the file: a line that is not JSON, and a line longer than
    a line may be."""
    from utk_curio.backend.app.discovery.application import json_lines

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setattr(json_lines, "ROWS_PER_PART", 2)
    monkeypatch.setattr(json_lines, "MAX_LINE_BYTES", 64)
    path = tmp_path / "source" / "log.jsonl"
    path.parent.mkdir()
    path.write_text(
        '{"n": 1}\n{"n": 2, "tag": "x"}\n{"n":\n{"n": "' + "y" * 80 + '"}\n{"n": 3.5}\n', encoding="utf-8",
    )

    def read(name):
        work = tmp_path / name
        work.mkdir()
        skipped = json_lines.Skipped()
        parts = json_lines.read(path, "logs/log.jsonl", {}, work, "part-000001", skipped, account=None)
        return [(part.name, part.read_bytes()) for part in parts], skipped.note(), skipped.rows

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    made = read("off")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    through_the_sandbox = read("fork")

    assert [name for name, _bytes in made[0]] == ["part-000001-00001.parquet", "part-000001-00002.parquet"]
    assert made[1:] == (
        "2 of 5 lines skipped: 1 not JSON (first at line 3 of logs/log.jsonl); "
        "1 longer than 64 bytes (first at line 4 of logs/log.jsonl)", 3,
    )
    assert through_the_sandbox == made
    assert _reads(sandbox_calls) == [("post", "/read", "discovery.json_lines")] * 2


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


def test_a_file_that_is_a_link_when_the_inbox_opens_it_is_refused_there(tmp_path, monkeypatch):
    """A file the read inbox copies that is a link when the copy opens it is
    refused there (403), not followed, though a look at it before the open
    did not see a link."""
    from utk_curio.backend.app import reads
    from utk_curio.sandbox.reads import ReadRefused

    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    elsewhere = tmp_path / "elsewhere.geojson"
    elsewhere.write_text('{"type": "FeatureCollection", "features": []}', encoding="utf-8")
    link = tmp_path / "source" / "stops.geojson"
    link.parent.mkdir()
    link.symlink_to(elsewhere)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)

    with pytest.raises(ReadRefused) as caught:
        reads.in_the_inbox([[link]])

    assert (caught.value.status, caught.value.code) == (403, "a-link")
    assert list((tmp_path / "state").rglob("stops.geojson")) == []


def test_with_isolation_off_a_combine_reads_its_files_where_they_are(tmp_path, monkeypatch, sandbox_calls):
    """With isolation off, a combine reads a source's files where they are:
    it copies none into the read inbox, which it does not make."""
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.app.discovery.application import combine_tables

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    spec, files = _geo_files(tmp_path / "source")
    work = tmp_path / "work"
    work.mkdir()

    made = combine_tables.combine(
        spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
        account=None,
    )

    assert made.rows == 4
    assert not (curio_root() / "read-inbox").exists()
    assert sandbox_calls == []


def test_what_a_read_left_in_the_inbox_is_gone_once_the_backend_starts(tmp_path, monkeypatch):
    """What a read left in the read inbox, as a stop in the middle of one
    leaves it, is gone once the process that does the startup work has
    started."""
    from utk_curio.backend.app import create_app
    from utk_curio.backend.app.common.user_storage import curio_root
    from utk_curio.backend.tests._unit_fixtures import TestConfig

    monkeypatch.setenv("CURIO_STATE_DIR", str(tmp_path / "state"))
    left = curio_root() / "read-inbox" / "tmpleft" / "000000"
    left.mkdir(parents=True)
    (left / "stops.geojson").write_text('{"type": "FeatureCollection", "features": []}', encoding="utf-8")

    create_app(TestConfig, startup_work=True)

    assert not (curio_root() / "read-inbox" / "tmpleft").exists()


def _one_layer_geopackage(path):
    """A GeoPackage of one layer of points, ``stops``, at *path*."""
    import geopandas as gpd
    from shapely.geometry import Point

    gpd.GeoDataFrame(
        {"name": ["alpha", "beta"]}, geometry=[Point(-87.62, 41.88), Point(-87.63, 41.89)], crs="EPSG:4326",
    ).to_file(path, layer="stops", driver="GPKG")
    return path


def _two_layer_geopackage(path):
    """A GeoPackage of two layers at *path*: ``stops``, of points, and
    ``lookup``, a table with no geometry."""
    import pandas as pd
    import pyogrio

    _one_layer_geopackage(path)
    pyogrio.write_dataframe(pd.DataFrame({"code": ["a", "b"]}), path, layer="lookup", driver="GPKG", append=True)
    return path


def _zipped_roads(path):
    """The example shapefile of roads, its parts zipped at *path*."""
    import zipfile

    with zipfile.ZipFile(path, "w") as packed:
        for part in sorted((EXAMPLE_DATA / "storage" / "city").glob("roads.*")):
            packed.write(part, part.name)
    return path


def _read_inbox_folders_made_with_no_room(patched, number) -> None:
    """Each new folder of the read inbox (``reads.inbox_folder``) meets the
    error *number* as it is made; every other folder is made as it was.
    *patched* takes this back."""
    import os
    import tempfile

    real_mkdtemp = tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        if Path(kwargs.get("dir") or ".").name == "read-inbox":
            raise OSError(number, os.strerror(number), str(kwargs["dir"]))
        return real_mkdtemp(*args, **kwargs)

    patched.setattr(tempfile, "mkdtemp", mkdtemp)


def _read_inbox_copies_not_made(patched, number, *, met_at) -> None:
    """Each copy of a file this process makes in a folder of its own of a
    read inbox folder (``reads.in_the_inbox``) meets the error *number*
    where *met_at* says: ``its-open`` or ``its-write``; every other file is
    opened as it was. *patched* takes this back."""
    import builtins
    import os

    from utk_curio.backend.app import reads as backend_reads

    class Unwritten(io.BytesIO):
        def write(self, _part):
            raise OSError(number, os.strerror(number))

    def opened(path, mode="r", *args, **kwargs):
        if Path(path).parent.parent.parent.name == "read-inbox":
            if met_at == "its-open":
                raise OSError(number, os.strerror(number), str(path))
            return Unwritten()
        return builtins.open(path, mode, *args, **kwargs)

    patched.setattr(backend_reads, "open", opened, raising=False)


UPLOAD_NOT_MADE = (
    ("gpkg", "its-folder"), ("gpkg", "its-copy"), ("gpkg", "its-converted-file"),
    ("osm.pbf", "its-folder"), ("osm.pbf", "its-copy"),
)


@pytest.mark.parametrize("suffix, failing", UPLOAD_NOT_MADE)
def test_an_import_whose_read_inbox_folder_or_copy_cannot_be_made_answers_503(
    client, user_and_token, tmp_path, monkeypatch, suffix, failing,
):
    """An import of a GeoPackage or an OpenStreetMap extract whose folder in
    the read inbox, or the copy of the upload written there, cannot be made,
    an ``OSError`` whatever its number, here out of room, answers 503 in
    words that say what
    could not be made and name no folder: both are the server's own
    (``reads.converted_layers``), so neither says anything of the file. So
    does one whose converted file, written there by its read, cannot be
    opened now to be read back, out of open files."""
    import builtins
    import errno
    import os

    from utk_curio.sandbox.reads import imports

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    if suffix == "gpkg":
        upload = _one_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    else:
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    if failing == "its-folder":
        _read_inbox_folders_made_with_no_room(monkeypatch, errno.ENOSPC)
        expected = f"Could not make a folder for this read: {os.strerror(errno.ENOSPC)}"
    elif failing == "its-copy":
        real_write_bytes = Path.write_bytes

        def write_bytes(self, data):
            if self.parent.parent.name == "read-inbox":
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(self))
            return real_write_bytes(self, data)

        monkeypatch.setattr(Path, "write_bytes", write_bytes)
        expected = f"Could not make a copy of input.{suffix} for this read: {os.strerror(errno.ENOSPC)}"
    else:
        def opened(path, mode="r", *args, **kwargs):
            if Path(path).name == "layers" and Path(path).parent.parent.name == "read-inbox":
                raise OSError(errno.EMFILE, os.strerror(errno.EMFILE), str(path))
            return builtins.open(path, mode, *args, **kwargs)

        monkeypatch.setattr(imports, "open", opened, raising=False)
        expected = f"What this read made could not be opened now: {os.strerror(errno.EMFILE)}"

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(upload), f"chicago.{suffix}")}, content_type="multipart/form-data",
    )

    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == expected


SHAPEFILE_NOT_COPIED = (
    ("its-folder", "ENOSPC"), ("its-copys-open", "EACCES"), ("its-copys-write", "ENOSPC"),
    ("its-files-open", "EMFILE"),
)


@pytest.mark.parametrize("failing, error", SHAPEFILE_NOT_COPIED)
def test_a_shapefile_import_whose_read_inbox_copy_cannot_be_made_answers_503(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, failing, error,
):
    """With isolation on, an import of a zipped shapefile whose folder in
    the read inbox, or the copy of one of its files there
    (``reads.in_the_inbox``), cannot be made or written, an ``OSError``
    whatever its number, answers 503 in words that say what could not be
    made and name no
    folder, and so does one whose file cannot be opened now to be copied,
    out of open files: none says anything of the shapefile, which no read
    is asked for."""
    import errno
    import os

    from utk_curio.sandbox.isolation import exec_folders

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    archive = _zipped_roads(tmp_path / "roads.zip")
    number = getattr(errno, error)
    if failing == "its-folder":
        _read_inbox_folders_made_with_no_room(monkeypatch, number)
        expected = f"Could not make a folder for this read: {os.strerror(number)}"
    elif failing == "its-files-open":
        real_open = exec_folders.open_regular_file

        def open_regular_file(path, *args, **kwargs):
            if Path(path).parent.name == "shapefile":
                raise OSError(number, os.strerror(number), str(path))
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr(exec_folders, "open_regular_file", open_regular_file)
        expected = f"data.shp could not be opened now: {os.strerror(number)}"
    else:
        met_at = "its-open" if failing == "its-copys-open" else "its-write"
        _read_inbox_copies_not_made(monkeypatch, number, met_at=met_at)
        expected = f"Could not make a copy of data.shp for this read: {os.strerror(number)}"

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(archive.read_bytes()), "roads.zip")}, content_type="multipart/form-data",
    )

    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == expected
    assert _reads(sandbox_calls) == []


def _a_layer_read_meets(patched, layer, number) -> None:
    """The read of the layer *layer* of an imported file
    (``geo_open.vector``) meets the error *number*; a read of another layer
    is made as it was. *patched* takes this back."""
    import os

    from utk_curio.sandbox.reads import geo_open

    real_vector = geo_open.vector

    def vector(path, **options):
        if options.get("layer") == layer:
            raise OSError(number, os.strerror(number))
        return real_vector(path, **options)

    patched.setattr(geo_open, "vector", vector)


def _catalog_ids(client, token) -> set:
    """The ids of the datasets the Data Catalog lists for the test's account."""
    listing = client.get("/api/datasets/catalog", headers=auth_headers(token))
    assert listing.status_code == 200, listing.get_data(as_text=True)
    return {item["id"] for item in listing.get_json()["items"]}


#: An import's file, the layer of it whose read fails, and the error that
#: read meets: out of the process's open files, of memory, or of the
#: system's open files.
LAYER_NOT_READ_NOW = (("gpkg", "lookup", "EMFILE"), ("gpkg", "stops", "ENOMEM"), ("osm.pbf", "lines", "ENFILE"))


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("suffix, layer, error", LAYER_NOT_READ_NOW)
def test_an_import_whose_layer_cannot_be_read_now_answers_503_and_imports_nothing(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation, suffix, layer, error,
):
    """An import of a GeoPackage or an OpenStreetMap extract whose read of
    one of its layers meets an open that cannot be made now, raised with its
    number, with isolation on or off, answers 503 in words that say so, and
    imports none of the file's layers, where an error of another reason
    leaves that layer out."""
    import errno
    import os

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    if suffix == "gpkg":
        upload = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    else:
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    number = getattr(errno, error)
    _a_layer_read_meets(monkeypatch, layer, number)
    before = _catalog_ids(client, token)
    sandbox_calls.clear()

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(upload), f"chicago.{suffix}")}, content_type="multipart/form-data",
    )
    asked = _reads(sandbox_calls)

    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == f"A file of this read could not be opened now: {os.strerror(number)}"
    assert _catalog_ids(client, token) == before
    assert asked == ([("post", "/read", "import." + suffix.replace(".", "_"))] if isolation == "on" else [])


def _a_layer_read_runs_out_of_memory(patched, layer, how="python") -> None:
    """The read of the layer *layer* of an imported file, or with None the
    read of a shapefile, which names no layer (``geo_open.vector``), runs
    out of memory as *how* says: ``python``, a ``MemoryError``, as an
    allocation past a read's memory budget raises;
    ``gdal``, GDAL's own ``CPLE_OutOfMemoryError``, which pyogrio raises an
    error of its own while handling, ``raise ... from None``. A read of
    another layer is made as it was. *patched* takes this back."""
    from utk_curio.sandbox.reads import geo_open

    real_vector = geo_open.vector

    def vector(path, **options):
        if options.get("layer") == layer:
            if how == "python":
                raise MemoryError()
            from pyogrio._err import CPLE_OutOfMemoryError
            from pyogrio.errors import DataLayerError

            try:
                raise CPLE_OutOfMemoryError(3, 2, "Out of memory allocating 1048576 bytes")
            except CPLE_OutOfMemoryError as gdals:
                raise DataLayerError(str(gdals)) from None
        return real_vector(path, **options)

    patched.setattr(geo_open, "vector", vector)


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("how", ["python", "gdal"])
@pytest.mark.parametrize("suffix, layer", [("gpkg", "lookup"), ("osm.pbf", "lines")])
def test_an_import_whose_layer_runs_out_of_memory_answers_503_and_imports_nothing(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation, how, suffix, layer,
):
    """An import of a GeoPackage or an OpenStreetMap extract whose read of
    one of its layers runs out of memory, Python's ``MemoryError`` or
    GDAL's own ``CPLE_OutOfMemoryError``, with isolation on or off, answers
    503 in words that say so, as a read that cannot be made now, and
    imports none of the file's layers."""
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    if suffix == "gpkg":
        upload = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    else:
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    _a_layer_read_runs_out_of_memory(monkeypatch, layer, how)
    before = _catalog_ids(client, token)
    sandbox_calls.clear()

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(upload), f"chicago.{suffix}")}, content_type="multipart/form-data",
    )
    asked = _reads(sandbox_calls)

    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == f"The layer {layer} could not be read now: out of memory"
    assert _catalog_ids(client, token) == before
    assert asked == ([("post", "/read", "import." + suffix.replace(".", "_"))] if isolation == "on" else [])


def _a_layer_runs_out_of_memory_as_it_is_imported(patched, layer, failing) -> None:
    """The layer *layer* of an imported file, or with None a shapefile, runs
    out of memory where *failing* says: ``its-reprojection``, as it is moved
    to longitude and latitude from the coordinate system it names, here
    another (``geo_open.in_crs``); ``its-declaration``, as it is declared in them
    when it names none, here none (``geo_open.with_crs``), each a
    ``MemoryError``; ``its-write``, as it is written as Parquet, an
    allocation Arrow could not make. Another layer is imported as it was.
    *patched* takes this back."""
    import geopandas as gpd
    import pyarrow

    from utk_curio.sandbox.reads import geo_open

    real_vector, real_in_crs, real_with_crs = geo_open.vector, geo_open.in_crs, geo_open.with_crs
    real_to_parquet = gpd.GeoDataFrame.to_parquet
    made = []

    def vector(path, **options):
        frame = real_vector(path, **options)
        if options.get("layer") != layer:
            return frame
        if failing == "its-reprojection":
            frame = frame.to_crs(3857)
        elif failing == "its-declaration":
            frame = gpd.GeoDataFrame(frame.drop(columns=frame.geometry.name), geometry=list(frame.geometry))
        made.append(frame)
        return frame

    def in_crs(gdf, crs):
        if failing == "its-reprojection" and any(gdf is frame for frame in made):
            raise MemoryError()
        return real_in_crs(gdf, crs)

    def with_crs(gdf, crs):
        if failing == "its-declaration" and any(gdf is frame for frame in made):
            raise MemoryError()
        return real_with_crs(gdf, crs)

    def to_parquet(frame, *args, **kwargs):
        if failing == "its-write" and any(frame is mine for mine in made):
            raise pyarrow.ArrowMemoryError("malloc of size 1048576 failed")
        return real_to_parquet(frame, *args, **kwargs)

    patched.setattr(geo_open, "vector", vector)
    patched.setattr(geo_open, "in_crs", in_crs)
    patched.setattr(geo_open, "with_crs", with_crs)
    patched.setattr(gpd.GeoDataFrame, "to_parquet", to_parquet)


#: An import's file, its layer that runs out of memory as it is imported,
#: and where (:func:`_a_layer_runs_out_of_memory_as_it_is_imported`).
LAYER_IMPORTED_OUT_OF_MEMORY = (
    ("gpkg", "stops", "its-reprojection"), ("gpkg", "stops", "its-declaration"), ("gpkg", "stops", "its-write"),
    ("osm.pbf", "lines", "its-declaration"), ("osm.pbf", "lines", "its-write"),
)


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("suffix, layer, failing", LAYER_IMPORTED_OUT_OF_MEMORY)
def test_an_import_whose_layer_runs_out_of_memory_as_it_is_imported_answers_503_and_imports_nothing(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation, suffix, layer, failing,
):
    """An import of a GeoPackage or an OpenStreetMap extract one of whose
    layers, read, runs out of memory as it is put in longitude and latitude
    or written as Parquet, with isolation on or off, answers 503 in words
    that say so, as a read that cannot be made now, and imports none of the
    file's layers."""
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    if suffix == "gpkg":
        upload = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    else:
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    _a_layer_runs_out_of_memory_as_it_is_imported(monkeypatch, layer, failing)
    before = _catalog_ids(client, token)
    sandbox_calls.clear()

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(upload), f"chicago.{suffix}")}, content_type="multipart/form-data",
    )
    asked = _reads(sandbox_calls)

    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == f"The layer {layer} could not be imported now: out of memory"
    assert _catalog_ids(client, token) == before
    assert asked == ([("post", "/read", "import." + suffix.replace(".", "_"))] if isolation == "on" else [])


#: Where an import of a zipped shapefile runs out of memory, and how: as it
#: is read, Python's ``MemoryError`` or GDAL's own
#: (:func:`_a_layer_read_runs_out_of_memory`), or as it is moved to longitude
#: and latitude or written as Parquet
#: (:func:`_a_layer_runs_out_of_memory_as_it_is_imported`).
SHAPEFILE_OUT_OF_MEMORY = (
    ("its-read", "python"), ("its-read", "gdal"), ("its-reprojection", None), ("its-write", None),
)


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("failing, how", SHAPEFILE_OUT_OF_MEMORY)
def test_a_shapefile_import_that_runs_out_of_memory_answers_503_and_imports_nothing(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation, failing, how,
):
    """An import of a zipped shapefile that runs out of memory as it is
    read, Python's ``MemoryError`` or GDAL's own ``CPLE_OutOfMemoryError``,
    or as it is put in longitude and latitude or written as Parquet, with
    isolation on or off, answers 503 in words that say so, as a GeoPackage's
    layer does, and imports nothing."""
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    upload = _zipped_roads(tmp_path / "roads.zip").read_bytes()
    if failing == "its-read":
        _a_layer_read_runs_out_of_memory(monkeypatch, None, how)
    else:
        _a_layer_runs_out_of_memory_as_it_is_imported(monkeypatch, None, failing)
    before = _catalog_ids(client, token)
    sandbox_calls.clear()

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(upload), "roads.zip")}, content_type="multipart/form-data",
    )
    asked = _reads(sandbox_calls)

    doing = "read" if failing == "its-read" else "imported"
    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == f"The shapefile could not be {doing} now: out of memory"
    assert _catalog_ids(client, token) == before
    assert asked == ([("post", "/read", "import.shapefile")] if isolation == "on" else [])


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("suffix, layer", [("gpkg", "lookup"), ("osm.pbf", "lines")])
def test_an_import_that_leaves_a_layer_out_names_it_and_a_later_import_reads_the_file_again(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation, suffix, layer,
):
    """An import of a GeoPackage or an OpenStreetMap extract that names the
    file's source and leaves out a layer whose read fails, here an input or
    output error, with isolation on or off, names that layer in its answer,
    its ``layersLeftOut`` and its ``note``, and records no
    ``contentSha256`` of the file but how many layers it left out: an
    import of the same file from the same source reads it again, where one
    of a file imported whole answers that it is already present
    (``test_a_file_imported_whole_is_already_present_until_its_datasets_are_deleted``)."""
    import errno
    import json

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    if suffix == "gpkg":
        upload = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    else:
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    source = json.dumps({
        "sourceId": "source.example.portal@1", "resourceId": "chicago",
        "resourceUrl": "https://data.example.org/chicago",
    })
    _a_layer_read_meets(monkeypatch, layer, errno.EIO)
    sandbox_calls.clear()

    def imported():
        return client.post(
            "/api/datasets/import", headers=auth_headers(token),
            data={"file": (io.BytesIO(upload), f"chicago.{suffix}"), "discoverySource": source},
            content_type="multipart/form-data",
        )

    first = imported()
    again = imported()
    asked = _reads(sandbox_calls)

    assert first.status_code == 201, first.get_data(as_text=True)
    said = first.get_json()
    assert said.get("layersLeftOut") == [layer], said
    assert said.get("note") == f"the layer {layer} could not be read and was left out"
    assert said["discoverySource"].get("layersLeftOut") == 1
    assert "contentSha256" not in said["discoverySource"]
    assert again.status_code == 201, again.get_data(as_text=True)
    assert again.get_json()["id"] != said["id"]
    assert again.get_json().get("layersLeftOut") == [layer]
    assert asked == ([("post", "/read", "import." + suffix.replace(".", "_"))] * 2 if isolation == "on" else [])


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("suffix", ["gpkg", "osm.pbf"])
def test_a_file_imported_whole_is_already_present_until_its_datasets_are_deleted(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation, suffix,
):
    """An import of a GeoPackage or an OpenStreetMap extract that names the
    file's source and reads each of its layers, with isolation on or off,
    records the file's ``contentSha256`` and no ``layersLeftOut``: a second
    import of the same file from the same source answers 200, that the file
    is already present, with one of the datasets the first made, and makes
    no read. Once each of those datasets is deleted, an import of the file
    reads it again and makes datasets of its own."""
    import json

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    if suffix == "gpkg":
        upload = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    else:
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    source = json.dumps({
        "sourceId": "source.example.portal@1", "resourceId": "chicago",
        "resourceUrl": "https://data.example.org/chicago",
    })
    read = [("post", "/read", "import." + suffix.replace(".", "_"))] if isolation == "on" else []
    before = _catalog_ids(client, token)

    def imported():
        return client.post(
            "/api/datasets/import", headers=auth_headers(token),
            data={"file": (io.BytesIO(upload), f"chicago.{suffix}"), "discoverySource": source},
            content_type="multipart/form-data",
        )

    sandbox_calls.clear()
    first = imported()
    again = imported()
    asked = _reads(sandbox_calls)
    made = _catalog_ids(client, token) - before

    assert first.status_code == 201, first.get_data(as_text=True)
    said = first.get_json()
    assert "layersLeftOut" not in said and "note" not in said, said
    assert said["discoverySource"].get("contentSha256")
    assert "layersLeftOut" not in said["discoverySource"]
    assert len(made) == said["importedDatasetCount"] > 1
    assert again.status_code == 200, again.get_data(as_text=True)
    assert again.get_json().get("alreadyPresent") is True
    assert again.get_json()["id"] in made
    assert asked == read

    for dataset_id in sorted(made):
        deleted = client.delete(f"/api/datasets/{dataset_id}", headers=auth_headers(token))
        assert deleted.status_code == 200, deleted.get_data(as_text=True)
    assert _catalog_ids(client, token) == before
    sandbox_calls.clear()
    after = imported()
    asked = _reads(sandbox_calls)
    remade = _catalog_ids(client, token) - before

    assert after.status_code == 201, after.get_data(as_text=True)
    assert after.get_json()["id"] in remade
    assert len(remade) == said["importedDatasetCount"]
    assert not remade & made
    assert asked == read


def _files_sent_time_out(patched) -> None:
    """Each file the sandbox's ``/read`` sends, as the stand-in a test put
    in place of the backend's client answers it (:func:`sandbox_calls`),
    sends its first 8 bytes, then nothing for longer than the read waits:
    reading on raises what ``requests`` raises for that, a
    ``ConnectionError`` around urllib3's ``ReadTimeoutError``. Other
    answers are as they were. *patched* takes this back."""
    from urllib3.exceptions import ReadTimeoutError

    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.backend.app.execution import sandbox_client

    answered = sandbox_client.sandbox_request

    def answer(method, path, **kwargs):
        response = answered(method, path, **kwargs)
        if path == "/read" and backend_reads.ANSWER_HEADER in response.headers:
            sent = response.content

            def timed_out(chunk_size=1, decode_unicode=False):
                yield sent[:8]
                raise requests.exceptions.ConnectionError(ReadTimeoutError(None, path, "Read timed out."))

            response.iter_content = timed_out
        return response

    patched.setattr(sandbox_client, "sandbox_request", answer)


def test_a_reads_answer_that_times_out_on_its_way_raises_the_sandboxs_timeout(tmp_path, monkeypatch, sandbox_calls):
    """With isolation on, a read whose file sends nothing for longer than
    the read waits on its way from the sandbox raises
    ``sandbox_client.SandboxTransportError`` as the sandbox's client raises
    a timeout: 504 ``sandbox_timeout`` with the time the read waits, in
    words that say it timed out."""
    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    upload = _one_layer_geopackage(tmp_path / "stops.gpkg").read_bytes()
    _files_sent_time_out(monkeypatch)

    with pytest.raises(SandboxTransportError) as raised:
        backend_reads.converted_layers("import.gpkg", upload, "input.gpkg", account=None)

    assert raised.value.status == 504
    assert raised.value.payload == {
        "error": "sandbox_timeout",
        "message": (
            f"The sandbox's answer to this read timed out: it sent nothing for {backend_reads.TIMEOUT_SECONDS}s."
        ),
        "path": "/read",
        "timeout_seconds": backend_reads.TIMEOUT_SECONDS,
    }
    assert _reads(sandbox_calls) == [("post", "/read", "import.gpkg")]


def test_a_read_whose_answer_sends_no_headers_in_time_raises_the_reads_timeout(tmp_path, monkeypatch):
    """With isolation on, a read whose answer sends nothing, its headers
    included, for longer than the read waits raises
    ``sandbox_client.SandboxTransportError`` as a read whose file timed out
    on its way does: 504 ``sandbox_timeout`` with the time the read waits,
    in the words written for a read, which the sandbox's client asked with
    that time (``reads._timed_out``)."""
    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.backend.app.execution import sandbox_client

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    upload = _one_layer_geopackage(tmp_path / "stops.gpkg").read_bytes()
    asked = []

    def post(url, **kwargs):
        asked.append((url.rsplit("/", 1)[-1], kwargs.get("timeout")))
        raise requests.exceptions.ReadTimeout("Read timed out.")

    monkeypatch.setattr(sandbox_client._sandbox_session, "post", post)

    with pytest.raises(sandbox_client.SandboxTransportError) as raised:
        backend_reads.converted_layers("import.gpkg", upload, "input.gpkg", account=None)

    assert raised.value.status == 504
    assert raised.value.payload == {
        "error": "sandbox_timeout",
        "message": (
            f"The sandbox's answer to this read timed out: it sent nothing for {backend_reads.TIMEOUT_SECONDS}s."
        ),
        "path": "/read",
        "timeout_seconds": backend_reads.TIMEOUT_SECONDS,
    }
    assert asked == [("read", backend_reads.TIMEOUT_SECONDS)]


@pytest.mark.parametrize("how", ["breaks-off", "times-out"])
@pytest.mark.parametrize("suffix", ["gpkg", "osm.pbf", "zip"])
def test_an_import_whose_sandbox_answer_breaks_off_or_times_out_answers_so_and_imports_nothing(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, suffix, how,
):
    """With isolation on, an import of a GeoPackage, an OpenStreetMap
    extract or a zipped shapefile whose converted file breaks off on its way
    from the sandbox, as a stream cut short does, answers 502, and one
    whose file sends nothing for longer than the read waits answers 504,
    each in the words of what happened and words that say nothing was
    imported and to try again, and imports none of the file."""
    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.backend.tests._support import sandbox_reads

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    if suffix == "gpkg":
        upload = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    elif suffix == "osm.pbf":
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    else:
        upload = _zipped_roads(tmp_path / "roads.zip").read_bytes()
    if how == "breaks-off":
        sandbox_reads.files_sent_break_off(monkeypatch)
        status, words = 502, "The sandbox's answer to this read broke off. Check that the sandbox process is running."
    else:
        _files_sent_time_out(monkeypatch)
        status = 504
        words = f"The sandbox's answer to this read timed out: it sent nothing for {backend_reads.TIMEOUT_SECONDS}s."
    before = _catalog_ids(client, token)
    sandbox_calls.clear()

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(upload), f"chicago.{suffix}")}, content_type="multipart/form-data",
    )
    asked = _reads(sandbox_calls)

    assert res.status_code == status, res.get_data(as_text=True)
    assert res.get_json()["error"] == f"{words} Nothing was imported: try again."
    assert _catalog_ids(client, token) == before
    kind = {"gpkg": "import.gpkg", "osm.pbf": "import.osm_pbf", "zip": "import.shapefile"}[suffix]
    assert asked == [("post", "/read", kind)]


@pytest.mark.parametrize("suffix", ["gpkg", "osm.pbf", "zip"])
def test_an_import_whose_read_the_sandbox_answers_401_answers_502_in_the_clients_words(
    client, user_and_token, tmp_path, monkeypatch, suffix,
):
    """With isolation on, an import of a GeoPackage, an OpenStreetMap
    extract or a zipped shapefile whose read the sandbox answers 401 answers
    502 in the words the sandbox's client raises for that,
    ``sandbox_unauthorized``, alone: no words ask to try again, which would
    not help. It imports none of the file."""
    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.backend.app.execution import sandbox_client

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    if suffix == "gpkg":
        upload = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    elif suffix == "osm.pbf":
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    else:
        upload = _zipped_roads(tmp_path / "roads.zip").read_bytes()
    posted = []

    def post(url, **kwargs):
        posted.append(url.rsplit("/", 1)[-1])
        refused = requests.models.Response()
        refused.status_code = 401
        refused.raw = io.BytesIO(b"{}")
        return refused

    before = _catalog_ids(client, token)
    monkeypatch.setattr(sandbox_client._sandbox_session, "post", post)

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(upload), f"chicago.{suffix}")}, content_type="multipart/form-data",
    )
    with pytest.raises(sandbox_client.SandboxTransportError) as refused:
        sandbox_client.sandbox_request("post", "/read", label="read", timeout=backend_reads.TIMEOUT_SECONDS)
    asked = list(posted)

    assert (refused.value.status, refused.value.payload["error"]) == (502, "sandbox_unauthorized")
    assert res.status_code == 502, res.get_data(as_text=True)
    assert res.get_json()["error"] == str(refused.value)
    assert asked == ["read", "read"]
    assert _catalog_ids(client, token) == before


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("suffix, layer", [("gpkg", "lookup"), ("osm.pbf", "lines")])
def test_an_import_whose_layer_does_not_read_for_another_reason_leaves_it_out(
    tmp_path, monkeypatch, sandbox_calls, caplog, isolation, suffix, layer,
):
    """A layer of a GeoPackage or an OpenStreetMap extract whose read fails
    for a reason that may be its own, here an input or output error, is left
    out of the import, with isolation on or off, the log names it and the
    read names it among those it left out; the file's other layers are
    imported."""
    import errno
    import logging

    from utk_curio.backend.app.datasets.install.gpkg import convert_gpkg_layers
    from utk_curio.backend.app.datasets.install.osm_pbf import convert_osm_pbf_layers

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    caplog.set_level(logging.DEBUG, logger="utk_curio.sandbox.reads.imports")
    if suffix == "gpkg":
        upload, convert = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes(), convert_gpkg_layers
    else:
        upload, convert = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes(), convert_osm_pbf_layers
    read_whole, none_left_out = convert(upload, account=None)
    whole = [found.name for found in read_whole]
    _a_layer_read_meets(monkeypatch, layer, errno.EIO)

    read, left_out = convert(upload, account=None)
    made = [found.name for found in read]

    assert layer in whole and none_left_out == []
    assert made == [name for name in whole if name != layer]
    assert left_out == [layer]
    assert any(f"layer {layer}" in record.getMessage() for record in caplog.records)


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("suffix, words", [
    ("gpkg", "Could not read the GeoPackage file - it may be corrupt or not a valid .gpkg."),
    ("osm.pbf", "Could not read the OSM PBF file - it may be corrupt or not a valid OpenStreetMap PBF extract."),
])
def test_an_import_whose_layers_cannot_be_listed_is_refused_in_its_words(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation, suffix, words,
):
    """An import of a GeoPackage or an OpenStreetMap extract whose file's
    layers cannot be listed, here a file that is neither, is refused by its
    read, 422, and answers 400 in that refusal's words, with isolation on or
    off, and imports none of it."""
    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    before = _catalog_ids(client, token)
    sandbox_calls.clear()

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(b"neither a GeoPackage nor an extract"), f"chicago.{suffix}")},
        content_type="multipart/form-data",
    )

    assert res.status_code == 400, res.get_data(as_text=True)
    assert res.get_json()["error"] == words
    assert _catalog_ids(client, token) == before
    assert _reads(sandbox_calls) == ([("post", "/read", "import." + suffix.replace(".", "_"))] if isolation == "on" else [])


def _each_layer_read_meets(patched, number) -> list:
    """Each read of a layer of an imported file (``geo_open.vector`` with a
    ``layer``) meets the error *number*; returns the layers whose read
    failed, in the order they were read. *patched* takes this back."""
    import os

    from utk_curio.sandbox.reads import geo_open

    real_vector = geo_open.vector
    failed = []

    def vector(path, **options):
        if options.get("layer") is not None:
            failed.append(options["layer"])
            raise OSError(number, os.strerror(number))
        return real_vector(path, **options)

    patched.setattr(geo_open, "vector", vector)
    return failed


@pytest.mark.parametrize("isolation", ["off", "on"])
@pytest.mark.parametrize("suffix, said", [
    ("gpkg", "The GeoPackage contains no importable layers"),
    ("osm.pbf", "The OSM PBF extract contains no importable features"),
])
def test_an_import_none_of_whose_layers_can_be_read_is_refused_in_words_that_name_them(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation, suffix, said,
):
    """An import of a GeoPackage or an OpenStreetMap extract none of whose
    layers can be read, here each read meeting an input or output error,
    with isolation on or off, is refused by its read, 422
    ``not-importable``, in words that name the layers it left out
    (``imports.left_out_named``), and answers 400 in those words, importing
    none of the file."""
    import errno

    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.sandbox.reads import ReadRefused

    _, token = user_and_token
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork" if isolation == "on" else "off")
    if suffix == "gpkg":
        upload = _two_layer_geopackage(tmp_path / "chicago.gpkg").read_bytes()
    else:
        upload = (EXAMPLE_DATA / "back_bay.osm.pbf").read_bytes()
    failed = _each_layer_read_meets(monkeypatch, errno.EIO)
    kind = "import." + suffix.replace(".", "_")

    with pytest.raises(ReadRefused) as refused:
        backend_reads.converted_layers(kind, upload, f"input.{suffix}", account=None)
    named = list(failed)
    failed.clear()
    before = _catalog_ids(client, token)
    sandbox_calls.clear()

    res = client.post(
        "/api/datasets/import", headers=auth_headers(token),
        data={"file": (io.BytesIO(upload), f"chicago.{suffix}")}, content_type="multipart/form-data",
    )

    words = f"{said}: the layers {', '.join(named)} could not be read."
    assert len(named) > 1 and failed == named
    assert (refused.value.status, refused.value.code, str(refused.value)) == (422, "not-importable", words)
    assert res.status_code == 400, res.get_data(as_text=True)
    assert res.get_json()["error"] == words
    assert _catalog_ids(client, token) == before
    assert _reads(sandbox_calls) == ([("post", "/read", kind)] if isolation == "on" else [])


def test_the_words_that_name_the_layers_left_out_name_ten_and_count_the_others():
    """The words that name the layers an import left out
    (``imports.left_out_named``), which its refusal and its note say, name
    one layer as the layer, several as the layers, and of more than ten the
    first ten and how many more."""
    from utk_curio.sandbox.reads.imports import NAMED_LAYERS, left_out_named

    twelve = [f"layer_{number}" for number in range(12)]

    assert NAMED_LAYERS == 10
    assert left_out_named(["lots"]) == "the layer lots"
    assert left_out_named(["lots", "roads"]) == "the layers lots, roads"
    assert left_out_named(twelve[:10]) == "the layers " + ", ".join(twelve[:10])
    assert left_out_named(twelve) == "the layers " + ", ".join(twelve[:10]) + " and 2 more"


def test_a_combine_whose_read_inbox_copy_cannot_be_written_is_a_read_that_cannot_be_made_now(
    tmp_path, monkeypatch, sandbox_calls,
):
    """With isolation on, a combine of a source's geo files whose copy in
    the read inbox (``reads.in_the_inbox``) cannot be written, here out of
    room, is refused as a read that cannot be made now, 503
    ``runner-unavailable``, in words that say what could not be made and
    name no folder, not as a combine of files that failed: it says nothing
    of the files, which no read is asked for."""
    import errno
    import os

    from utk_curio.backend.app.discovery.application import combine_tables
    from utk_curio.sandbox.reads import ReadRefused

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    spec, files = _geo_files(tmp_path / "source")
    work = tmp_path / "work"
    work.mkdir()
    _read_inbox_copies_not_made(monkeypatch, errno.ENOSPC, met_at="its-write")

    with pytest.raises(ReadRefused) as caught:
        combine_tables.combine(
            spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
            account=None,
        )

    assert (caught.value.status, caught.value.code) == (503, "runner-unavailable")
    assert str(caught.value) in {
        f"Could not make a copy of {Path(found.relpath).name} for this read: {os.strerror(errno.ENOSPC)}"
        for found in files
    }, str(caught.value)
    assert _reads(sandbox_calls) == []


@pytest.mark.parametrize("read", ["a-geopackages-import", "a-shapefiles-import", "a-combine", "a-copy-that-failed"])
def test_a_read_inbox_folder_that_cannot_be_removed_stays_and_the_log_names_it(
    tmp_path, monkeypatch, sandbox_calls, caplog, read,
):
    """A read inbox folder of an import or a combine (``reads.converted_layers``,
    ``reads.in_the_inbox``) that cannot be removed once its read is done, or
    once a copy into it failed, stays, and the log names it once: the next
    start empties the inbox (``reads.empty_the_inbox``). The read ends as it
    would have."""
    import errno
    import logging
    import os

    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.backend.app.datasets.install.gpkg import convert_gpkg_layers
    from utk_curio.backend.app.discovery.application import archives, combine_tables
    from utk_curio.sandbox.reads import ReadRefused

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", "off" if read == "a-geopackages-import" else "fork")
    gpkg = _one_layer_geopackage(tmp_path / "chicago.gpkg")
    archive = _zipped_roads(tmp_path / "roads.zip")
    spec, files = _geo_files(tmp_path / "source")
    work = tmp_path / "work"
    work.mkdir()
    refused, real_rmdir = [], os.rmdir

    def rmdir(path, *args, **kwargs):
        # shutil.rmtree removes a folder's top by its whole path, what it holds by names.
        named = os.fspath(path)
        if os.path.isabs(named) and os.path.basename(os.path.dirname(named)) == "read-inbox":
            refused.append(named)
            raise OSError(errno.EBUSY, os.strerror(errno.EBUSY), named)
        return real_rmdir(path, *args, **kwargs)

    monkeypatch.setattr(os, "rmdir", rmdir)
    caplog.set_level(logging.WARNING, logger=backend_reads.__name__)

    if read == "a-geopackages-import":
        assert [layer.name for layer in convert_gpkg_layers(gpkg.read_bytes(), account=None)[0]] == ["stops"]
    elif read == "a-shapefiles-import":
        unpacked = archives.unpack("zip", archive, name="roads.zip", work=work)
        assert archives.convert_shapefile(unpacked, work / "roads.parquet", account=None) > 0
    elif read == "a-combine":
        made = combine_tables.combine(
            spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
            account=None,
        )
        assert made.rows == 4
    else:
        _read_inbox_copies_not_made(monkeypatch, errno.ENOSPC, met_at="its-write")
        with pytest.raises(ReadRefused) as caught:
            backend_reads.in_the_inbox([[files[0].path]])
        assert caught.value.status == 503

    assert len(refused) == 1, refused
    assert Path(refused[0]).is_dir()
    logged = [record.getMessage() for record in caplog.records if record.name == backend_reads.__name__]
    assert sum(refused[0] in line for line in logged) == 1, (refused, logged)


def _folders_named_made_with_no_room(patched, named, number) -> None:
    """Each new folder ``tempfile.mkdtemp`` makes whose name starts with
    *named* meets the error *number* as it is made; every other folder is
    made as it was. *patched* takes this back."""
    import os
    import tempfile

    real_mkdtemp = tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        prefix = kwargs.get("prefix", args[1] if len(args) > 1 else None)
        if isinstance(prefix, str) and prefix.startswith(named):
            raise OSError(number, os.strerror(number))
        return real_mkdtemp(*args, **kwargs)

    patched.setattr(tempfile, "mkdtemp", mkdtemp)


def _the_reads_file_unwritten(patched, name, number) -> None:
    """The file *name* a read writes in its own folder (``kinds.py``) meets
    the error *number* as its bytes are written; every other file is opened
    as it was. *patched* takes this back."""
    import builtins
    import os

    from utk_curio.sandbox.reads import kinds

    class Unwritten(io.BytesIO):
        def write(self, _data):
            raise OSError(number, os.strerror(number))

    def opened(path, mode="r", *args, **kwargs):
        if isinstance(path, (str, os.PathLike)) and Path(path).name == name and "w" in mode:
            return Unwritten()
        return builtins.open(path, mode, *args, **kwargs)

    # The module's own name is looked up before the builtin.
    patched.setattr(kinds, "open", opened, raising=False)


#: The download of the live output :func:`_a_geo_table_kept_live` keeps.
GEO_TABLES_DOWNLOAD = "/api/datasets/computed.stops/download"


def _a_geo_table_kept_live(token) -> dict:
    """A node's live output of two stops, a geo table, whose Export is its
    GeoJSON: the query its download (:data:`GEO_TABLES_DOWNLOAD`) names it
    in."""
    import base64
    import json

    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    stops = gpd.GeoDataFrame(
        {"name": ["Clark/Lake", "Grand"]}, geometry=[Point(-87.631, 41.886), Point(-87.628, 41.891)],
        crs="EPSG:4326",
    )
    art_id = save_to_duckdb(stops, node_id="stops", session_id=token)
    entry = {"node_id": "stops", "filename": art_id, "data_type": "geodataframe"}
    return {"liveOutputs": base64.b64encode(json.dumps([entry]).encode()).decode()}


def _geojson_export_meets(patched, failing, number) -> None:
    """A GeoParquet dataset's Export (``export._export_of``) meets the
    error *number* where *failing* says: ``its-folder``, as the folder its
    GeoJSON is written to is made; ``its-file``, as its read opens the
    dataset's file (``geo_open.geoframe``); ``its-write``, as its read
    writes the GeoJSON in its own folder; ``its-read-back``, as the GeoJSON
    the read wrote is opened to be read back. *patched* takes this back."""
    import os

    from utk_curio.sandbox.reads import geo_open

    if failing == "its-folder":
        _folders_named_made_with_no_room(patched, "curio-export-", number)
    elif failing == "its-file":
        def geoframe(*_args, **_kwargs):
            raise OSError(number, os.strerror(number))

        patched.setattr(geo_open, "geoframe", geoframe)
    elif failing == "its-write":
        _the_reads_file_unwritten(patched, "export.geojson", number)
    else:
        real_read_bytes = Path.read_bytes

        def read_bytes(self):
            if self.name == "export" and self.parent.name.startswith("curio-export-"):
                raise OSError(number, os.strerror(number), str(self))
            return real_read_bytes(self)

        patched.setattr(Path, "read_bytes", read_bytes)


#: Where an Export of a GeoParquet dataset fails, the error it meets there,
#: and what its answer, 503, says first.
GEOJSON_NOT_MADE_NOW = {
    "its-folder": ("ENOSPC", "Could not make a folder for this read"),
    "its-file": ("EMFILE", "A file of this read could not be opened now"),
    "its-write": ("ENOSPC", "What this read made could not be written now"),
    "its-read-back": ("EMFILE", "What this read made could not be opened now"),
}


@pytest.mark.parametrize("isolation", ["off", "fork"])
@pytest.mark.parametrize("failing", list(GEOJSON_NOT_MADE_NOW))
def test_a_geojson_export_whose_read_cannot_be_made_now_answers_503(
    client, user_and_token, monkeypatch, sandbox_calls, failing, isolation,
):
    """With isolation on and off, a GeoParquet dataset's Export whose read
    cannot be made now answers 503 in words that say why and name no
    folder, and sends no CSV: when the folder this process writes its
    GeoJSON to cannot be made, an ``OSError`` whatever its number, here out
    of room, which asks
    no read; when the read's open of the dataset's file cannot be made now,
    out of open files; when the read cannot write the GeoJSON in its own
    folder, here out of room; and when the GeoJSON the read wrote cannot be
    opened now to be read back. None says anything of the dataset."""
    import errno
    import os

    _, token = user_and_token
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    query = _a_geo_table_kept_live(token)
    error, said = GEOJSON_NOT_MADE_NOW[failing]
    number = getattr(errno, error)
    _geojson_export_meets(monkeypatch, failing, number)

    res = client.get(GEO_TABLES_DOWNLOAD, headers=auth_headers(token), query_string=query)

    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == f"{said}: {os.strerror(number)}"
    if failing == "its-folder":
        assert _reads(sandbox_calls) == []


@pytest.mark.parametrize("isolation", ["off", "fork"])
@pytest.mark.parametrize("failing", ["its-read-back", "a-refusal-of-its-own"])
def test_a_geojson_export_that_fails_for_a_reason_of_its_own_keeps_its_500(
    client, user_and_token, monkeypatch, sandbox_calls, failing, isolation,
):
    """With isolation on and off, a GeoParquet dataset's Export whose
    GeoJSON cannot be read back for a reason of its own, an input or output
    error, or whose read is refused with another status than 503, keeps its
    answer: 500, in words that say the dataset could not be exported. Only a
    read that cannot be made now answers 503."""
    import errno
    import os

    import geopandas as gpd

    _, token = user_and_token
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    query = _a_geo_table_kept_live(token)
    if failing == "its-read-back":
        _geojson_export_meets(monkeypatch, failing, errno.EIO)
        said = f"[Errno {errno.EIO}] {os.strerror(errno.EIO)}"
    else:
        def to_json(self, *_args, **_kwargs):
            raise ValueError("these stops hold no GeoJSON")

        monkeypatch.setattr(gpd.GeoDataFrame, "to_json", to_json)
        said = "these stops hold no GeoJSON"

    res = client.get(GEO_TABLES_DOWNLOAD, headers=auth_headers(token), query_string=query)

    assert res.status_code == 500, res.get_data(as_text=True)
    assert res.get_json()["error"].startswith(f"Could not serialize parquet dataset for export: {said}"), (
        res.get_json()
    )


#: The download of the live output :func:`_a_table_kept_live` keeps.
TABLES_DOWNLOAD = "/api/datasets/computed.trips/download"


def _a_table_kept_live(token) -> dict:
    """A node's live output of two trips, a table that is no geo table, whose
    Export is its CSV: the query its download (:data:`TABLES_DOWNLOAD`) names
    it in."""
    import base64
    import json

    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    trips = pd.DataFrame({"borough": ["Bronx", "Queens"], "riders": [12, 7]})
    art_id = save_to_duckdb(trips, node_id="trips", session_id=token)
    entry = {"node_id": "trips", "filename": art_id, "data_type": "dataframe"}
    return {"liveOutputs": base64.b64encode(json.dumps([entry]).encode()).decode()}


def _csv_export_meets(patched, failing, number) -> None:
    """The Export of a Parquet dataset that holds no geo table, its CSV
    (``kinds._csv_of``), meets the error *number* where *failing* says, as a
    GeoParquet dataset's does (:func:`_geojson_export_meets`): ``its-file``,
    as its read opens the dataset's file with pandas; ``its-write``, as its
    read writes the CSV in its own folder. *patched* takes this back."""
    import os

    import pandas as pd

    if failing == "its-file":
        def read_parquet(*_args, **_kwargs):
            raise OSError(number, os.strerror(number))

        patched.setattr(pd, "read_parquet", read_parquet)
    elif failing == "its-write":
        _the_reads_file_unwritten(patched, "export.csv", number)
    else:
        _geojson_export_meets(patched, failing, number)


@pytest.mark.parametrize("isolation", ["off", "fork"])
@pytest.mark.parametrize("failing", list(GEOJSON_NOT_MADE_NOW))
def test_a_csv_export_whose_read_cannot_be_made_now_answers_503(
    client, user_and_token, monkeypatch, sandbox_calls, failing, isolation,
):
    """With isolation on and off, the Export of a Parquet dataset that holds
    no geo table, which the read ``geo.geojson`` writes as CSV, answers 503
    where a GeoParquet dataset's does, in the same words
    (:func:`test_a_geojson_export_whose_read_cannot_be_made_now_answers_503`):
    the folder this process writes the CSV to is made with no room, the
    read's open of the dataset's file meets too many open files, the read
    writes the CSV with no room, or the CSV is read back with too many open
    files."""
    import errno
    import os

    _, token = user_and_token
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    query = _a_table_kept_live(token)
    error, said = GEOJSON_NOT_MADE_NOW[failing]
    number = getattr(errno, error)
    _csv_export_meets(monkeypatch, failing, number)

    res = client.get(TABLES_DOWNLOAD, headers=auth_headers(token), query_string=query)

    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == f"{said}: {os.strerror(number)}"
    if failing == "its-folder":
        assert _reads(sandbox_calls) == []


def _a_bundle_kept_live(client, token) -> tuple[str, dict]:
    """A node's live output of a table, a geo table and a number, whose
    Export is a zip of its parts: its download's route and query."""
    import base64
    import json

    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    from utk_curio.backend.app.datasets.install.installer import computed_dataset_id
    from utk_curio.backend.tests.test_datasets.computed_test_helpers import create_project
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    project_id = create_project(client, token, name="Several outputs")
    stations = gpd.GeoDataFrame(
        {"name": ["Clark/Lake", "Grand"]},
        geometry=[Point(447000, 4637000), Point(447500, 4637800)], crs="EPSG:32616",
    )
    trees = pd.DataFrame({"tree": ["oak", "elm"], "height": [10, 12]})
    live = save_to_duckdb((trees, stations, 3), node_id="live", session_id=token)
    entry = {"node_id": "live", "filename": live, "data_type": "outputs"}
    return f"/api/datasets/{computed_dataset_id('live', project_id)}/download", {
        "dataflowId": project_id,
        "liveOutputs": base64.b64encode(json.dumps([entry]).encode()).decode(),
    }


def _zip_export_meets(patched, failing, number) -> None:
    """A zip's Export (``bundle_export._zip_target``) meets the error
    *number* where *failing* says: ``its-folder``, as the folder the zip is
    written to is made; ``its-write``, as its read makes the folder it
    writes the zip's parts in, in its own folder; ``its-send``, as the
    download opens the zip to send it. *patched* takes this back."""
    import os

    from utk_curio.backend.app.datasets import routes

    if failing == "its-folder":
        _folders_named_made_with_no_room(patched, "curio-export-", number)
        return
    if failing == "its-write":
        _folders_named_made_with_no_room(patched, ".bundle-", number)
        return
    real_send_file = routes.send_file

    def send_file(path_or_file, *args, **kwargs):
        if isinstance(path_or_file, str) and Path(path_or_file).name == "export.zip":
            raise OSError(number, os.strerror(number), path_or_file)
        return real_send_file(path_or_file, *args, **kwargs)

    # The route sends with the name it imported.
    patched.setattr(routes, "send_file", send_file)


#: Where a zip's Export fails, the error it meets there, and what its
#: answer, 503, says first.
ZIP_NOT_MADE_NOW = {
    "its-folder": ("ENOSPC", "Could not make a folder for this read"),
    "its-write": ("ENOSPC", "What this read made could not be written now"),
    "its-send": ("EMFILE", "What this read made could not be opened now"),
}


@pytest.mark.parametrize("isolation", ["off", "fork"])
@pytest.mark.parametrize("failing", list(ZIP_NOT_MADE_NOW))
def test_a_zip_export_whose_read_cannot_be_made_now_answers_503_and_leaves_nothing(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, failing, isolation,
):
    """With isolation on and off, the Export of a node's live output of
    several parts, a zip, answers 503 in words that say why and name no
    folder when the folder this process writes the zip to cannot be made,
    an ``OSError`` whatever its number, here out of room, which asks no
    read, when the read
    cannot make the folder it writes the zip's parts in, here out of room,
    and when the download cannot open the zip now to send it, out of open
    files; and no folder of the zip is left."""
    import errno
    import os
    import tempfile

    _, token = user_and_token
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    download, query = _a_bundle_kept_live(client, token)
    error, said = ZIP_NOT_MADE_NOW[failing]
    number = getattr(errno, error)
    _zip_export_meets(monkeypatch, failing, number)

    res = client.get(download, headers=auth_headers(token), query_string=query)

    assert res.status_code == 503, res.get_data(as_text=True)
    assert res.get_json()["error"] == f"{said}: {os.strerror(number)}"
    assert sorted(path.name for path in temp.glob("curio-export-*")) == []
    if failing == "its-folder":
        assert _reads(sandbox_calls) == []


@pytest.mark.parametrize("isolation", ["off", "fork"])
def test_a_zip_export_the_download_cannot_open_for_a_reason_of_its_own_keeps_its_500(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation,
):
    """With isolation on and off, a zip's Export whose download cannot open
    the zip for a reason of its own, a file it may not open, keeps its
    answer, 500 with the error, and no folder of the zip is left: only an
    open that cannot be made now answers 503, and an input or output error,
    in the words of the app's last handler
    (:func:`test_a_zip_export_the_download_cannot_open_for_an_input_or_output_error_answers_503`)."""
    import errno
    import os
    import tempfile

    _, token = user_and_token
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    download, query = _a_bundle_kept_live(client, token)
    _zip_export_meets(monkeypatch, "its-send", errno.EACCES)

    res = client.get(download, headers=auth_headers(token), query_string=query)

    assert res.status_code == 500, res.get_data(as_text=True)
    assert res.get_json()["error"].startswith(f"[Errno {errno.EACCES}] {os.strerror(errno.EACCES)}"), res.get_json()
    assert sorted(path.name for path in temp.glob("curio-export-*")) == []


@pytest.mark.parametrize("isolation", ["off", "fork"])
def test_a_zip_export_the_download_cannot_open_for_an_input_or_output_error_answers_503(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls, isolation,
):
    """With isolation on and off, a zip's Export whose download cannot open
    the zip for an input or output error, which no route answers in words
    of its own, answers 503 in the words of the app's last handler, which
    say Curio could not finish this now and why, naming no folder, and no
    folder of the zip is left."""
    import errno
    import os
    import tempfile

    _, bearer = user_and_token
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    download, query = _a_bundle_kept_live(client, bearer)
    _zip_export_meets(monkeypatch, "its-send", errno.EIO)

    res = client.get(download, headers=auth_headers(bearer), query_string=query)

    assert (res.status_code, res.get_json()) == (
        503, {"error": f"Curio could not finish this now: {os.strerror(errno.EIO)}."},
    ), res.get_data(as_text=True)
    assert sorted(path.name for path in temp.glob("curio-export-*")) == []


def test_a_zip_export_whose_stream_breaks_off_answers_500_in_its_words(
    client, user_and_token, tmp_path, monkeypatch, sandbox_calls,
):
    """With isolation on, the Export of a node's live output of several
    parts, a zip, whose file breaks off on its way from the sandbox, as a
    stream cut short does, answers 500 in words that say the dataset could
    not be exported because the sandbox's answer broke off, as an Export the
    sandbox cannot be asked for does, and no folder of the zip is left."""
    import tempfile

    from utk_curio.backend.tests._support import sandbox_reads

    _, token = user_and_token
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    download, query = _a_bundle_kept_live(client, token)
    sandbox_reads.files_sent_break_off(monkeypatch)

    res = client.get(download, headers=auth_headers(token), query_string=query)

    assert res.status_code == 500, res.get_data(as_text=True)
    assert res.get_json()["error"] == (
        "This dataset could not be exported: The sandbox's answer to this read broke off. "
        "Check that the sandbox process is running."
    ), res.get_json()
    assert sorted(path.name for path in temp.glob("curio-export-*")) == []
    assert _reads(sandbox_calls) == [("post", "/read", "bundle.zip")]


def _preview_meets(patched, failing, number) -> None:
    """A dataset's preview made by a read (``preview._json_page``, a JSON
    or GeoJSON file's, ``preview._geo_page``) meets the error *number* where *failing* says:
    ``its-folder``, as the folder its page is written to is made;
    ``its-write``, as its read writes the page in its own folder;
    ``its-read-back``, as that page is opened to be read back. *patched*
    takes this back."""
    import builtins
    import os

    from utk_curio.backend.app.datasets.application import preview

    if failing == "its-folder":
        _folders_named_made_with_no_room(patched, "curio-preview-", number)
        return
    if failing == "its-write":
        _the_reads_file_unwritten(patched, "preview.json", number)
        return

    def opened(path, mode="r", *args, **kwargs):
        if Path(path).name == "preview.json" and Path(path).parent.name.startswith("curio-preview-"):
            raise OSError(number, os.strerror(number), str(path))
        return builtins.open(path, mode, *args, **kwargs)

    patched.setattr(preview, "open", opened, raising=False)


#: Where a preview made by a read fails, the error it meets there, and what
#: the refusal it shows says first.
PREVIEW_NOT_MADE_NOW = {
    "its-folder": ("ENOSPC", "Could not make a folder for this read"),
    "its-write": ("ENOSPC", "What this read made could not be written now"),
    "its-read-back": ("EMFILE", "What this read made could not be opened now"),
}


@pytest.mark.parametrize("isolation", ["off", "fork"])
@pytest.mark.parametrize("of", ["a-geo-table", "a-json-dataset", "a-geojson-dataset"])
@pytest.mark.parametrize("failing", list(PREVIEW_NOT_MADE_NOW))
def test_a_preview_whose_read_cannot_be_made_now_shows_its_refusals_words(
    tmp_path, monkeypatch, sandbox_calls, failing, of, isolation,
):
    """With isolation on and off, the preview of a GeoParquet file, of a
    JSON dataset or of a GeoJSON dataset whose folder, this process's own,
    cannot be made, an ``OSError`` whatever its number, here out of room,
    which asks no read, whose read cannot write
    its page in its own folder, here out of room, or whose page cannot be
    opened now to be read back, out of open files, shows no rows and the
    refusal's words, which say why and name no folder."""
    import errno
    import os

    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_ISOLATION", isolation)
    if of == "a-geo-table":
        item, shown = {"path": str(_stops(tmp_path)), "format": "parquet"}, "Could not read parquet preview"
    elif of == "a-geojson-dataset":
        (tmp_path / "datasets").mkdir()
        stops = tmp_path / "datasets" / "stops.geojson"
        stops.write_text(_stop_features("alpha", "beta"), encoding="utf-8")
        item, shown = {"path": str(stops), "format": "geojson"}, "Could not read GeoJSON preview"
    else:
        (tmp_path / "datasets").mkdir()
        rows = tmp_path / "datasets" / "rows.json"
        rows.write_text('[{"stop": "alpha"}, {"stop": "beta"}]', encoding="utf-8")
        item, shown = {"path": str(rows), "format": "json"}, "Could not read JSON preview"
    error, said = PREVIEW_NOT_MADE_NOW[failing]
    number = getattr(errno, error)
    _preview_meets(monkeypatch, failing, number)

    page = DatasetPreviewService().preview(item, row_limit=2)

    assert (page.get("unsupported"), page["rows"]) == (True, []), page
    assert page["message"] == f"{shown}: {said}: {os.strerror(number)}"
    if failing == "its-folder":
        assert _reads(sandbox_calls) == []
