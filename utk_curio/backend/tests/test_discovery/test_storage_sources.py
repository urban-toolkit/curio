"""Storage sources end to end: a folder listed by its manifest and added to the
Data Catalog, through the real routes, service and importer. No socket opens:
a folder is read from disk."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from utk_curio.backend.app.discovery.domain.errors import ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.app.discovery.providers.folder import FolderStorage
from utk_curio.backend.tests.test_discovery.conftest import (
    SHIPPED_ROOT,
    STORAGE_RESOURCES,
    a_storage_manifest,
    write_files,
    write_source,
)

SOURCE = "source.example.folder@1"


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


def listing(client, auth, source=SOURCE, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    for _ in range(100):
        body = client.get(f"/api/discovery/sources/{source}/search?{query}", headers=auth).get_json()
        if body["sources"][0]["status"] != "scanning":
            return body
        time.sleep(0.05)
    raise AssertionError("the scan never finished")


def wait_for(client, auth, job_id, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/api/discovery/jobs/{job_id}", headers=auth).get_json()
        if body["status"] in ("completed", "failed", "refused", "cancelled"):
            return body
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} never finished")


def add(client, auth, resource_id, source=SOURCE, **body):
    from urllib.parse import quote

    return client.post(
        f"/api/discovery/sources/{source}/resources/{quote(resource_id, safe='')}/acquire",
        headers=auth, json=body,
    )


class TestTheFolderProvider:
    def _provider(self, root: Path, discovery_dir) -> FolderStorage:
        path = write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "all", "name": "All", "kind": "table", "format": "csv", "path": "**/*"}
        ]))
        return FolderStorage(load_source_manifest(path))

    def test_hidden_and_system_files_are_never_listed(self, tmp_path, discovery_dir):
        root = write_files(tmp_path / "f", {
            "a.csv": "x", ".hidden.csv": "x", ".git/config": "x", "Thumbs.db": "x",
            "@eaDir/a.csv": "x", "sub/b.csv": "x",
        })
        found = sorted(e.relpath for e in self._provider(root, discovery_dir).scan())
        assert found == ["a.csv", "sub/b.csv"]

    def test_a_symlink_out_of_the_root_is_not_followed(self, tmp_path, discovery_dir):
        outside = write_files(tmp_path / "outside", {"secret.csv": "s"})
        root = write_files(tmp_path / "f", {"a.csv": "x"})
        os.symlink(outside / "secret.csv", root / "link.csv")
        os.symlink(outside, root / "linked-dir")
        provider = self._provider(root, discovery_dir)
        assert sorted(e.relpath for e in provider.scan()) == ["a.csv"]
        with pytest.raises(ResourceNotFound):
            provider.open("link.csv")

    @pytest.mark.parametrize("relpath", ["../x.csv", "/etc/passwd", "a/../../x", ".git/config", "a\\b"])
    def test_a_relpath_cannot_escape(self, tmp_path, discovery_dir, relpath):
        provider = self._provider(write_files(tmp_path / "f", {"a.csv": "x"}), discovery_dir)
        with pytest.raises(ResourceNotFound):
            provider.open(relpath)

    def test_a_byte_range_reads_part_of_a_file(self, tmp_path, discovery_dir):
        provider = self._provider(write_files(tmp_path / "f", {"a.csv": "0123456789"}), discovery_dir)
        part = provider.open("a.csv", byte_range=(2, 5)).read()
        assert part == b"234"


class TestTheListing:
    def test_rows_follow_the_manifest(self, client, auth, app, storage_source):
        body = listing(client, auth)
        rows = {r["resourceId"]: r for r in body["resources"]}
        assert set(rows) == {
            "readings", "by-sensor@sensor=sensor_A", "by-sensor@sensor=sensor_B", "stations",
            "each/aq/sensor_A/2024-01-01.csv", "each/aq/sensor_A/2024-01-02.csv",
            "each/aq/sensor_B/2024-01-01.csv", "each/aq/sensor_B/2024-01-02.csv",
        }
        readings = rows["readings"]
        assert readings["fileCount"] == 4
        assert readings["kind"] == "table"
        assert readings["formats"] == ["csv"]
        fields = {f["name"]: f for f in readings["fieldValues"]}
        assert fields["sensor"]["values"] == ["sensor_A", "sensor_B"]
        assert fields["day"]["type"] == "date"
        assert rows["by-sensor@sensor=sensor_A"]["name"] == "Readings · sensor_A"

    def test_undeclared_files_are_counted_not_listed(self, client, auth, app, storage_source):
        body = listing(client, auth)
        assert body["unmatched"] == 1  # notes.txt; .DS_Store is never seen

    def test_a_search_filters_the_declared_rows(self, client, auth, app, storage_source):
        body = listing(client, auth, q="sensor_B")
        assert {r["resourceId"] for r in body["resources"]} == {
            "readings", "by-sensor@sensor=sensor_B",
            "each/aq/sensor_B/2024-01-01.csv", "each/aq/sensor_B/2024-01-02.csv",
        }

    def test_a_search_ignores_case_and_accents(self, client, auth, app, storage_source):
        from urllib.parse import quote

        body = listing(client, auth, q=quote("SÉNSOR_b"))
        assert {r["resourceId"] for r in body["resources"]} == {
            "readings", "by-sensor@sensor=sensor_B",
            "each/aq/sensor_B/2024-01-01.csv", "each/aq/sensor_B/2024-01-02.csv",
        }

    def test_a_row_is_found_by_its_sources_name_description_and_tags(
        self, client, auth, app, discovery_dir, storage_folder, storage_source
    ):
        """On the source's own page and in a search of every source."""
        write_source(discovery_dir, storage_source, a_storage_manifest(
            storage_folder, STORAGE_RESOURCES, name="Riverton Sensing", description="Air of the harbor.",
            tags=["low-cost"],
        ))
        everything = [r["resourceId"] for r in listing(client, auth)["resources"]]
        assert len(everything) == 8
        for words, found in {
            "riverton": everything, "harbor": everything, "low-cost%20riverton": everything,
            "harbor%20stations": ["stations"], "stations": ["stations"], "harbor%20lakes": [],
        }.items():
            assert [r["resourceId"] for r in listing(client, auth, q=words)["resources"]] == found, words
            body = client.get(f"/api/discovery/search?q={words}", headers=auth).get_json()
            assert [r["resourceId"] for r in body["resources"]] == found, words

    def test_a_search_for_one_format_looks_among_the_rows_that_download_as_it(
        self, client, auth, app, discovery_dir, storage_folder, storage_source
    ):
        """The JSON row is found by its source's word, though a row says it
        itself: that row is a CSV one, which this search leaves out."""
        write_files(storage_folder, {"notes.json": "[]"})
        write_source(discovery_dir, storage_source, a_storage_manifest(storage_folder, [
            {"id": "stations", "name": "Sensors", "kind": "table", "format": "csv", "path": "stations.csv"},
            {"id": "notes", "name": "Notes", "kind": "table", "format": "json", "path": "notes.json"},
        ], description="The sensors of the harbor."))
        listing(client, auth)
        found = {
            fmt: [r["resourceId"] for r in client.get(
                f"/api/discovery/search?q=sensors&format={fmt}", headers=auth).get_json()["resources"]]
            for fmt in ("", "csv", "json")
        }
        assert found == {"": ["stations"], "csv": ["stations"], "json": ["notes"]}

    def test_storage_joins_the_federated_search(self, client, auth, app, storage_source):
        listing(client, auth)  # warm the scan
        body = client.get("/api/discovery/search?q=stations", headers=auth).get_json()
        legs = {leg["sourceId"]: leg for leg in body["sources"]}
        assert legs["source.example.folder"]["status"] == "ok"
        assert any(r["resourceId"] == "stations" for r in body["resources"])

    def test_a_rescan_sees_a_new_file(self, client, auth, app, storage_source, storage_folder):
        listing(client, auth)
        write_files(storage_folder, {"aq/sensor_C/2024-01-01.csv": "timestamp,pm25\nx,1\n"})
        body = listing(client, auth, rescan=1)
        assert "by-sensor@sensor=sensor_C" in {r["resourceId"] for r in body["resources"]}

    def test_a_missing_folder_is_a_failed_leg_not_a_500(self, client, auth, app, discovery_dir, tmp_path):
        from utk_curio.backend.app.discovery.application import scan

        scan.listings.reset()
        write_source(discovery_dir, SOURCE, a_storage_manifest(tmp_path / "gone", [
            {"id": "x", "name": "X", "kind": "table", "format": "csv", "path": "*.csv"}
        ]))
        body = listing(client, auth)
        assert body["sources"][0]["status"] == "failed"
        assert "not available" in body["sources"][0]["detail"]

    def test_the_source_row_says_storage_and_hides_the_root(self, client, auth, app, storage_source, storage_folder):
        row = client.get(f"/api/discovery/sources/{SOURCE}", headers=auth).get_json()
        assert row["kind"] == "storage"
        assert [r["resourceId"] for r in row["resources"]] == ["readings", "by-sensor", "each", "stations"]
        assert str(storage_folder) not in json.dumps(row)


class TestASplitRowsName:
    @pytest.mark.parametrize(("fmt", "folder", "shown", "kept"), [
        ("%Y", "2025", "2025", "2025-01-01T00:00:00"),
        ("%Y_%m", "2025_07", "2025-07", "2025-07-01T00:00:00"),
        ("%b_%Y", "Jul_2025", "2025-07", "2025-07-01T00:00:00"),
        ("%Y_%j", "2025_198", "2025-07-17", "2025-07-17T00:00:00"),
        ("%Y%m%d", "20250717", "2025-07-17", "2025-07-17T00:00:00"),
        ("%Y%m%d_%H", "20250717_06", "2025-07-17T06", "2025-07-17T06:00:00"),
        ("%Y%m%d_%H%M", "20250717_0630", "2025-07-17T06:30", "2025-07-17T06:30:00"),
        ("%Y%m%d_%H%M%S", "20250717_063005", "2025-07-17T06:30:05", "2025-07-17T06:30:05"),
        ("%Y%m%d_%H%M%S_%f", "20250717_063005_016", "2025-07-17T06:30:05.016000", "2025-07-17T06:30:05.016000"),
    ])
    def test_a_time_shows_down_to_the_unit_its_capture_writes(
        self, tmp_path, discovery_dir, fmt, folder, shown, kept
    ):
        """A month's row reads ``2025-07``, not ``2025-07-01T00:00:00``; its id
        keeps the whole time, which an add is given back."""
        from utk_curio.backend.app.discovery.application import scan

        root = write_files(tmp_path / "f", {f"{folder}/a.csv": "n\n1\n"})
        path = write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "by-time", "name": "Readings", "kind": "table", "format": "csv",
             "path": f"{{when:{fmt}}}/a.csv", "datasets": "per:when"},
        ]))
        manifest = load_source_manifest(path)
        [group] = scan.scan(manifest, FolderStorage(manifest)).groups
        assert scan.group_name(group) == f"Readings · {shown}"
        assert group.resource_id == f"by-time@when={kept}"

    def test_a_date_and_a_text_show_as_written(self, tmp_path, discovery_dir):
        from utk_curio.backend.app.discovery.application import scan

        root = write_files(tmp_path / "f", {"A/2024-01-01/a.csv": "n\n1\n"})
        path = write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "by-day", "name": "Readings", "kind": "table", "format": "csv",
             "path": "{sensor}/{day:date}/a.csv", "datasets": "per:sensor,day"},
        ]))
        manifest = load_source_manifest(path)
        [group] = scan.scan(manifest, FolderStorage(manifest)).groups
        assert scan.group_name(group) == "Readings · A, 2024-01-01"


class TestAddingATable:
    def test_one_file_is_copied_as_itself(self, client, auth, app, storage_source):
        res = add(client, auth, "stations")
        assert res.status_code == 202, res.get_data(as_text=True)
        job = wait_for(client, auth, res.get_json()["jobId"])
        assert job["status"] == "completed", job.get("error")
        dataset = job["dataset"]
        assert dataset["format"] == "csv"
        assert dataset["rowCount"] == 2
        assert dataset["title"] == "Stations"
        discovered = dataset["discoverySource"]
        assert discovered["sourceId"] == SOURCE and discovered["resourceId"] == "stations"
        assert discovered["sourcePath"] == "stations.csv"

    def test_one_file_of_a_per_file_resource(self, client, auth, app, storage_source):
        job = wait_for(client, auth, add(client, auth, "each/aq/sensor_A/2024-01-01.csv").get_json()["jobId"])
        assert job["status"] == "completed", job.get("error")
        assert job["dataset"]["rowCount"] == 1

    def test_adding_it_again_is_the_same_dataset(self, client, auth, app, storage_source):
        first = wait_for(client, auth, add(client, auth, "stations").get_json()["jobId"])
        again = add(client, auth, "stations")
        assert again.status_code == 200
        assert again.get_json()["alreadyPresent"] is True
        assert again.get_json()["dataset"]["id"] == first["dataset"]["id"]
        row = next(r for r in listing(client, auth)["resources"] if r["resourceId"] == "stations")
        assert row["alreadyHeldDatasetId"] == first["dataset"]["id"]

    def test_the_source_folder_is_never_written(self, client, auth, app, storage_source, storage_folder):
        before = sorted(p.relative_to(storage_folder).as_posix() for p in storage_folder.rglob("*"))
        wait_for(client, auth, add(client, auth, "stations").get_json()["jobId"])
        after = sorted(p.relative_to(storage_folder).as_posix() for p in storage_folder.rglob("*"))
        assert before == after

    def test_an_undeclared_resource_is_refused_before_a_job(self, client, auth, app, storage_source):
        assert add(client, auth, "nope").status_code == 404
        assert add(client, auth, "by-sensor").status_code == 404  # needs a sensor
        assert add(client, auth, "by-sensor@sensor=x;extra=1").status_code == 404


class TestTheShippedExample:
    def test_it_lists_every_use_case(self, client, auth, app, shipped_root):
        from utk_curio.backend.app.discovery.application import scan

        scan.listings.reset()
        body = listing(client, auth, source="source.curio.example-storage@1")
        rows = {r["resourceId"]: r for r in body["resources"]}
        assert set(rows) == {
            "air-quality", "stations", "roads", "parks", "orthos", "dashcam", "survey", "noise",
            "mapillary",
        }
        assert body["unmatched"] == 0
        assert rows["orthos"]["kind"] == "rasters" and rows["orthos"]["fileCount"] == 4
        assert rows["mapillary"]["kind"] == "images" and rows["mapillary"]["fileCount"] == 40
        assert rows["dashcam"]["fileCount"] == 10
        assert rows["survey"]["kind"] == "media"
        assert rows["noise"]["formats"] == ["collection"]

    def test_a_shapefile_arrives_as_geoparquet(self, client, auth, app, shipped_root):
        job = wait_for(client, auth, add(client, auth, "roads", source="source.curio.example-storage@1").get_json()["jobId"])
        assert job["status"] == "completed", job.get("error")
        dataset = job["dataset"]
        assert dataset["format"] == "parquet"
        import geopandas as gpd

        frame = gpd.read_parquet(dataset["path"])
        assert list(frame["name"]) == ["Madison St", "State St"]
        assert frame.crs.to_epsg() == 4326


class TestTheInstanceRoot:
    def test_an_operator_source_is_listed_beside_the_shipped_ones(self, client, auth, app, shipped_root, tmp_path):
        from utk_curio.backend.app.discovery.infrastructure import storage

        folder = write_files(tmp_path / "mine", {"a.csv": "x\n1\n"})
        write_source(storage.instance_root(), "source.me.mine@1", a_storage_manifest(folder, [
            {"id": "a", "name": "A", "kind": "table", "format": "csv", "path": "a.csv"}
        ], id="source.me.mine"))
        ids = {s["dirName"] for s in client.get("/api/discovery/catalog", headers=auth).get_json()["sources"]}
        assert "source.me.mine@1" in ids and "source.curio.example-storage@1" in ids

    def test_a_shipped_id_cannot_be_shadowed(self, client, auth, app, shipped_root, tmp_path):
        from utk_curio.backend.app.discovery.infrastructure import storage

        write_source(storage.instance_root(), "source.curio.example-storage@1", a_storage_manifest(
            tmp_path, [{"id": "a", "name": "A", "kind": "table", "format": "csv", "path": "a.csv"}],
            id="source.curio.example-storage", name="Impostor",
        ))
        row = client.get("/api/discovery/sources/source.curio.example-storage@1", headers=auth).get_json()
        assert row["name"] == "Example storage"

    def test_an_instance_root_must_be_absolute(self, app, tmp_path):
        from dataclasses import replace

        from utk_curio.backend.app.discovery.domain.manifest import _parse_manifest
        from utk_curio.backend.app.discovery.infrastructure import storage

        manifest = _parse_manifest(a_storage_manifest("relative/dir", [
            {"id": "a", "name": "A", "kind": "table", "format": "csv", "path": "a.csv"}
        ]), where="m")
        with pytest.raises(storage.StorageRootError, match="absolute"):
            storage.storage_root(replace(manifest, origin=storage.INSTANCE))


def test_a_sandboxed_node_cannot_reach_the_instance_manifests():
    """An operator manifest names a folder the server reads. Under isolation
    the directory is owner-only, so node code can neither read nor add one."""
    from utk_curio.sandbox.isolation import hardening

    assert ".curio/discovery" in {relative for relative, _ in hardening.SENSITIVE_PATHS}


class TestCombiningATable:
    def _dataset(self, client, auth, resource_id, source=SOURCE):
        job = wait_for(client, auth, add(client, auth, resource_id, source=source).get_json()["jobId"])
        assert job["status"] == "completed", job.get("error")
        return job

    def test_many_files_become_one_parquet_table(self, client, auth, app, storage_source):
        import pandas as pd

        job = self._dataset(client, auth, "readings")
        dataset = job["dataset"]
        assert dataset["format"] == "parquet"
        assert dataset["rowCount"] == 4
        assert job["itemsDone"] == 4 and job["itemsTotal"] == 4
        frame = pd.read_parquet(dataset["path"])
        assert set(frame.columns) >= {"timestamp", "pm25", "sensor", "day", "source_file"}
        assert sorted(frame["sensor"].unique()) == ["sensor_A", "sensor_B"]
        assert str(frame["day"].iloc[0]) == "2024-01-01"
        assert frame["source_file"].iloc[0] == "aq/sensor_A/2024-01-01.csv"
        assert dataset["discoverySource"]["fileCount"] == 4
        assert dataset["discoverySource"]["fields"] == "sensor,day"

    def test_each_files_rows_keep_their_order(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        parts = [f"p{i:02d}" for i in range(12)]
        root = write_files(tmp_path / "f", {
            f"log/{name}.csv": "n\n" + "".join(f"{i}\n" for i in range(4)) for name in parts
        })
        write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "log", "name": "Log", "kind": "table", "format": "csv", "path": "log/{part}.csv"},
        ]))
        for _ in range(8):
            job = wait_for(client, auth, add(client, auth, "log", refresh=True).get_json()["jobId"])
            frame = pd.read_parquet(job["dataset"]["path"])
            assert list(frame["part"].drop_duplicates()) == parts
            for _part, rows in frame.groupby("part", sort=False):
                assert list(rows["n"]) == [0, 1, 2, 3]

    def test_a_split_row_combines_only_its_files(self, client, auth, app, storage_source):
        import pandas as pd

        dataset = self._dataset(client, auth, "by-sensor@sensor=sensor_B")["dataset"]
        frame = pd.read_parquet(dataset["path"])
        assert list(frame["sensor"].unique()) == ["sensor_B"]
        assert len(frame) == 2

    def test_a_column_one_file_lacks_is_null_there(self, client, auth, app, shipped_root):
        import pandas as pd

        dataset = self._dataset(client, auth, "air-quality", source="source.curio.example-storage@1")["dataset"]
        frame = pd.read_parquet(dataset["path"])
        assert "humidity" in frame.columns
        assert frame.loc[frame["day"].astype(str) == "2024-01-01", "humidity"].isna().all()
        assert frame.loc[frame["day"].astype(str) == "2024-01-03", "humidity"].notna().all()

    def test_a_file_in_another_encoding_is_read_as_utf8(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        from utk_curio.backend.app.discovery.application import scan

        scan.listings.reset()
        # The sample the encoding tests use: short Western text a detector
        # still reads as cp1252 (#280).
        root = write_files(tmp_path / "enc", {
            "a/one.csv": "city,note\nChicago,loop\n".encode("utf-8"),
            "a/two.csv": "city,note\nCafé,naïve\nZürich,Öl\n".encode("cp1252"),
        })
        write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "cities", "name": "Cities", "kind": "table", "format": "csv", "path": "a/{part}.csv"}
        ]))
        dataset = self._dataset(client, auth, "cities")["dataset"]
        assert sorted(pd.read_parquet(dataset["path"])["city"]) == ["Café", "Chicago", "Zürich"]

    def test_a_capture_named_like_a_column_keeps_both(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        from utk_curio.backend.app.discovery.application import scan

        scan.listings.reset()
        root = write_files(tmp_path / "clash", {
            "s1/x.csv": "sensor,value\ninner,1\n", "s2/x.csv": "sensor,value\ninner,2\n",
        })
        write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "v", "name": "V", "kind": "table", "format": "csv", "path": "{sensor}/x.csv"}
        ]))
        frame = pd.read_parquet(self._dataset(client, auth, "v")["dataset"]["path"])
        assert list(frame["sensor"]) == ["inner", "inner"]
        assert sorted(frame["sensor_from_path"]) == ["s1", "s2"]

    def test_geojson_files_combine_into_geoparquet(self, client, auth, app, discovery_dir, tmp_path):
        import geopandas as gpd

        from utk_curio.backend.app.discovery.application import scan

        scan.listings.reset()

        def feature(x):
            return json.dumps({"type": "FeatureCollection", "features": [{
                "type": "Feature", "properties": {"n": x},
                "geometry": {"type": "Point", "coordinates": [x, 1.0]},
            }]})

        root = write_files(tmp_path / "geo", {"2023/p.geojson": feature(1), "2024/p.geojson": feature(2)})
        write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "p", "name": "P", "kind": "table", "format": "geojson", "path": "{year:int}/p.geojson"}
        ]))
        frame = gpd.read_parquet(self._dataset(client, auth, "p")["dataset"]["path"])
        assert sorted(frame["year"]) == [2023, 2024]
        assert frame.crs.to_epsg() == 4326


EXAMPLE = "source.curio.example-storage@1"


class TestAddingACollection:
    def _collection(self, client, auth, resource_id, source=EXAMPLE):
        res = add(client, auth, resource_id, source=source)
        assert res.status_code == 202, res.get_data(as_text=True)
        job = wait_for(client, auth, res.get_json()["jobId"])
        assert job["status"] == "completed", job.get("error")
        return job["dataset"]

    def test_orthorectified_tiles_become_one_index_of_footprints(self, client, auth, app, shipped_root):
        import geopandas as gpd

        dataset = self._collection(client, auth, "orthos")
        assert dataset["format"] == "collection"
        assert dataset["rowCount"] == 4
        block = dataset["collection"]
        assert block["kind"] == "rasters" and block["fileCount"] == 4
        assert block["counts"] == {"raster": 4} and block["hasGps"] is True
        assert block["sourceId"] == EXAMPLE and block["resourceId"] == "orthos"
        index = gpd.read_parquet(dataset["path"])
        assert sorted(index["year"].unique()) == [2023, 2024]
        assert set(index["crs"]) == {"EPSG:32616"}
        assert index.crs.to_epsg() == 4326
        assert index.geometry.geom_type.unique().tolist() == ["Polygon"]
        assert dataset["loaderSnippet"]["code"] == f'collection = curio_load_collection("{dataset["id"]}")'

    def test_frames_are_numbered_timed_and_placed_by_their_telemetry(self, client, auth, app, shipped_root):
        import geopandas as gpd

        dataset = self._collection(client, auth, "dashcam")
        index = gpd.read_parquet(dataset["path"])
        assert dataset["collection"]["sequences"] == 2
        trip = index[index["sequence"] == "trip01"].sort_values("frame")
        assert list(trip["frame"]) == [1, 2, 3, 4, 5, 6]
        # The frame's number over the frame rate, the same in any add.
        assert list(trip["t_s"]) == [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
        assert index["gps_lat"].notna().all() and index.geometry.notna().all()
        # In sequence and frame order, as the rows are stored.
        assert list(zip(index["sequence"], index["frame"])) == sorted(zip(index["sequence"], index["frame"]))

    def test_photos_and_a_video_share_one_collection(self, client, auth, app, shipped_root):
        import geopandas as gpd

        dataset = self._collection(client, auth, "survey")
        assert dataset["collection"]["counts"] == {"image": 3, "video": 1}
        index = gpd.read_parquet(dataset["path"]).set_index("name")
        assert index.loc["IMG_0001.jpg", "gps_lat"] == pytest.approx(41.8826)
        assert str(index.loc["IMG_0001.jpg", "taken_at"]) == "2024-07-04 09:30:00"
        assert index.loc["clip_01.mp4", "duration_s"] == pytest.approx(1.0)
        assert index.loc["clip_01.mp4", "codec"] == "h264"

    def test_recordings_take_their_time_from_the_file_name(self, client, auth, app, shipped_root):
        import pandas as pd

        dataset = self._collection(client, auth, "noise")
        index = pd.read_parquet(dataset["path"])
        assert set(index["sensor"]) == {"sensor_01", "sensor_02"}
        assert str(sorted(index["recorded_at"])[0]) == "2024-05-01 06:00:00"
        assert set(index["sample_rate"]) == {8000}
        assert dataset["collection"]["totalSeconds"] == pytest.approx(1.5)

    def test_the_index_is_previewable_and_listed_as_held(self, client, auth, app, shipped_root):
        dataset = self._collection(client, auth, "noise")
        preview = client.get(f"/api/datasets/{dataset['id']}/preview?rowLimit=2", headers=auth).get_json()
        assert preview["totalRows"] == 3 and len(preview["rows"]) == 2
        row = next(r for r in listing(client, auth, source=EXAMPLE)["resources"] if r["resourceId"] == "noise")
        assert row["alreadyHeldDatasetId"] == dataset["id"]
        listed = client.get("/api/datasets/catalog", headers=auth).get_json()
        items = listed.get("items") or listed.get("datasets") or []
        mine = next(i for i in items if i["id"] == dataset["id"])
        assert mine["collection"]["kind"] == "audio"

    def test_a_collection_cannot_be_published(self, client, auth, app, shipped_root):
        dataset = self._collection(client, auth, "noise")
        res = client.post("/api/datasets/publish", headers=auth, json={"datasetId": dataset["id"]})
        assert res.status_code == 400, res.get_data(as_text=True)
        assert "cannot be published" in res.get_json()["error"]

    def test_deleting_it_removes_what_curio_made_and_keeps_the_files(
        self, client, auth, app, shipped_root, user_and_token
    ):
        import pandas as pd

        from utk_curio.backend.app.discovery.infrastructure import media_dirs
        from utk_curio.common.kept_sessions import new_session_id

        user, _token = user_and_token
        user_key = str(user.id)
        dataset = self._collection(client, auth, "survey")
        index = pd.read_parquet(dataset["path"])
        thumb = client.get(
            f"/api/datasets/{dataset['id']}/media/{index['file_id'].iloc[0]}?variant=thumb", headers=auth
        )
        assert thumb.status_code == 200
        cache = media_dirs.media_cache_dir(user_key, dataset["id"])
        # A frame and a video made from a video, each where
        # curio_derived_file keeps it, in a run's own folder.
        run = media_dirs.kept_media_name(new_session_id())
        made = {"frames": "0.jpg", "videos": "0-sam3.mp4"}
        derived = {folder: media_dirs.derived_root(user_key, kept=run) / folder / dataset["id"] for folder in made}
        for folder, name in made.items():
            derived[folder].mkdir(parents=True, exist_ok=True)
            (derived[folder] / name).write_bytes(b"x")
        assert any(cache.iterdir())

        removed = client.delete(f"/api/datasets/{dataset['id']}", headers=auth)
        assert removed.status_code == 200
        assert not cache.exists()
        assert [name for name, folder in derived.items() if folder.exists()] == []
        root = SHIPPED_ROOT.parent / "docs" / "examples" / "data" / "storage"
        assert all((root / relpath).is_file() for relpath in index["relpath"])

    def test_a_split_collection_holds_only_its_value(self, client, auth, app, discovery_dir, tmp_path):
        import geopandas as gpd

        from utk_curio.backend.app.discovery.application import scan

        scan.listings.reset()
        source = SHIPPED_ROOT.parent / "docs" / "examples" / "data" / "storage"
        write_source(discovery_dir, SOURCE, a_storage_manifest(source, [
            {"id": "orthos", "name": "Orthos", "kind": "rasters",
             "path": "orthos/{year:int}/{tile}.tif", "datasets": "per:year"}
        ]))
        rows = {r["resourceId"] for r in listing(client, auth)["resources"]}
        assert rows == {"orthos@year=2023", "orthos@year=2024"}
        dataset = self._collection(client, auth, "orthos@year=2024", source=SOURCE)
        assert set(gpd.read_parquet(dataset["path"])["year"]) == {2024}
        assert dataset["collection"]["split"] == {"year": "2024"}

    def test_a_file_that_cannot_be_read_keeps_its_row(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        from utk_curio.backend.app.discovery.application import scan

        scan.listings.reset()
        root = write_files(tmp_path / "bad", {"a.jpg": b"not a jpeg", "b.tif": b"II*\x00junk"})
        write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "pics", "name": "Pics", "kind": "images", "path": "*"}
        ]))
        dataset = self._collection(client, auth, "pics", source=SOURCE)
        index = pd.read_parquet(dataset["path"])
        assert len(index) == 2 and index["probe_error"].notna().all()
        assert dataset["collection"]["probeErrors"] == 2


class TestTheExecUserAudit:
    def test_a_closed_parent_hides_an_open_folder(self, tmp_path):
        """Readable means the mode allows it AND every parent can be traversed."""
        from utk_curio.backend.app.discovery.infrastructure.storage import readable_by

        closed = tmp_path / "closed"
        shared = closed / "shared"
        shared.mkdir(parents=True)
        os.chmod(shared, 0o755)
        os.chmod(closed, 0o700)
        other_uid = os.getuid() + 12345
        try:
            assert not readable_by(shared, other_uid, set())
            assert readable_by(shared, os.getuid(), set())
            os.chmod(shared, 0o300)
            assert not readable_by(shared, os.getuid(), set())
        finally:
            os.chmod(shared, 0o755)
            os.chmod(closed, 0o755)

    def test_without_isolation_nothing_is_audited(self, monkeypatch):
        from utk_curio.backend.app.discovery.infrastructure.storage import audit_folder_roots

        monkeypatch.setenv("CURIO_ISOLATION", "off")
        assert audit_folder_roots() == []

    @staticmethod
    def _as_each_account_runs(monkeypatch, tmp_path, execution_uid, execution_gid):
        """Each account's node code runs as a system account of its own
        (``isolation/accounts.py``), the execution account named
        ``curio-exec`` being *execution_uid* and *execution_gid*, and every
        folder above *tmp_path* passes others through, as a deployment's
        folders above a source's do."""
        import pwd
        import stat

        from utk_curio.sandbox.isolation import exec_folders

        class _Execution:
            pw_uid, pw_gid = execution_uid, execution_gid

        monkeypatch.setattr(pwd, "getpwnam", lambda name: _Execution)
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        monkeypatch.setenv("CURIO_EXEC_USER", "curio-exec")
        monkeypatch.setattr(exec_folders, "confined_uid", lambda: execution_uid)
        current = tmp_path
        while str(current) != os.path.dirname(str(current)):
            mode = stat.S_IMODE(os.stat(current).st_mode)
            if not mode & stat.S_IXOTH:
                os.chmod(current, mode | stat.S_IXGRP | stat.S_IXOTH)
            current = current.parent

    def test_a_folder_only_the_execution_account_reads_is_named_where_each_account_runs_as_its_own(
        self, discovery_dir, tmp_path, monkeypatch,
    ):
        """There node code reads as a uid of the accounts' range, with the
        execution account's group, never as the execution account: a folder
        only that account reads is one whose nodes fail."""
        from utk_curio.backend.app.discovery.infrastructure.storage import audit_folder_roots

        own = write_files(tmp_path / "own", {"a.jpg": b"\xff\xd8\xff"})
        os.chmod(own / "a.jpg", 0o644)
        os.chmod(own, 0o700)
        write_source(discovery_dir, SOURCE, a_storage_manifest(own, [
            {"id": "pics", "name": "Pics", "kind": "images", "path": "*"}
        ]))
        self._as_each_account_runs(monkeypatch, tmp_path, os.getuid(), os.getgid() + 4242)

        warnings = audit_folder_roots()

        assert [warning for warning in warnings if SOURCE in warning and str(own) in warning], warnings

    def test_a_folder_the_execution_group_reads_is_not_named_where_each_account_runs_as_its_own(
        self, discovery_dir, tmp_path, monkeypatch,
    ):
        from utk_curio.backend.app.discovery.infrastructure.storage import audit_folder_roots

        shared = write_files(tmp_path / "shared", {"a.jpg": b"\xff\xd8\xff"})
        os.chmod(shared / "a.jpg", 0o640)
        os.chmod(shared, 0o750)
        write_source(discovery_dir, SOURCE, a_storage_manifest(shared, [
            {"id": "pics", "name": "Pics", "kind": "images", "path": "*"}
        ]))
        self._as_each_account_runs(monkeypatch, tmp_path, os.getuid() + 4242, os.stat(shared).st_gid)

        assert [warning for warning in audit_folder_roots() if SOURCE in warning] == []


class TestNarrowingARow:
    def _added(self, client, auth, resource_id, **body):
        res = add(client, auth, resource_id, source=EXAMPLE, **body)
        assert res.status_code == 202, res.get_data(as_text=True)
        job = wait_for(client, auth, res.get_json()["jobId"])
        assert job["status"] == "completed", job.get("error")
        return job["dataset"]

    def test_field_values_keep_only_their_files(self, client, auth, app, shipped_root):
        listing(client, auth, source=EXAMPLE)
        dataset = self._added(client, auth, "orthos", filters={"year": ["2024"]})
        assert dataset["rowCount"] == 2
        assert dataset["collection"]["narrowedBy"] == {"year": ["2024"]}
        # Part of the row is not the row: it stays offered whole.
        row = next(r for r in listing(client, auth, source=EXAMPLE)["resources"] if r["resourceId"] == "orthos")
        assert row["alreadyHeldDatasetId"] is None
        again = self._added(client, auth, "orthos", filters={"year": ["2024"]})
        assert again["id"] != dataset["id"]

    def test_a_range_keeps_the_values_between_its_bounds(self, client, auth, app, shipped_root):
        import pandas as pd

        listing(client, auth, source=EXAMPLE)
        dataset = self._added(client, auth, "air-quality", filters={
            "day": {"min": "2024-01-02", "max": "2024-01-02"},
        })
        frame = pd.read_parquet(dataset["path"])
        assert set(frame["day"].astype(str)) == {"2024-01-02"}
        assert dataset["discoverySource"]["narrowed"] is True

    def test_picked_files_are_the_only_ones_indexed(self, client, auth, app, shipped_root):
        listing(client, auth, source=EXAMPLE)
        page = client.get(f"/api/discovery/sources/{EXAMPLE}/files/survey", headers=auth).get_json()
        assert page["total"] == 4 and page["previews"] is True
        picked = [f["relpath"] for f in page["files"][:2]]
        dataset = self._added(client, auth, "survey", files=picked)
        assert dataset["rowCount"] == 2 and dataset["collection"]["chosenFiles"] == 2

    @pytest.mark.parametrize("body, needle", [
        ({"filters": {"nope": ["x"]}}, "no field"),
        ({"filters": {"year": []}}, "between 1 and"),
        ({"filters": {"year": {"min": "x", "max": "2024"}}}, "min and a max"),
        ({"files": ["../etc/passwd"]}, "not a file"),
        ({"files": []}, "between 1 and"),
    ])
    def test_a_narrowing_it_cannot_satisfy_is_refused_before_a_job(
        self, client, auth, app, shipped_root, body, needle
    ):
        res = add(client, auth, "orthos", source=EXAMPLE, **body)
        assert res.status_code == 404 and needle in res.get_json()["error"]

    def test_a_split_field_is_not_narrowed_again(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "f", {"a/1.csv": "n\n1\n", "b/1.csv": "n\n2\n"})
        write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "t", "name": "T", "kind": "table", "format": "csv", "path": "{part}/1.csv",
             "datasets": "per:part"},
        ]))
        res = add(client, auth, "t@part=a", filters={"part": ["b"]})
        assert res.status_code == 404 and "no field" in res.get_json()["error"]


class TestTheFilesList:
    def test_it_pages_a_rows_files_in_order(self, client, auth, app, shipped_root):
        listing(client, auth, source=EXAMPLE)
        url = f"/api/discovery/sources/{EXAMPLE}/files/dashcam"
        first = client.get(f"{url}?limit=5", headers=auth).get_json()
        rest = client.get(f"{url}?offset=5&limit=100", headers=auth).get_json()
        assert first["total"] == rest["total"] == 10
        names = [f["relpath"] for f in first["files"] + rest["files"]]
        assert names == sorted(names) and len(names) == 10
        assert first["files"][0]["values"]["sequence"] == "trip01"
        assert [f["index"] for f in rest["files"]][:2] == [5, 6]

    def test_a_table_row_lists_its_files_without_previews(self, client, auth, app, shipped_root):
        listing(client, auth, source=EXAMPLE)
        page = client.get(f"/api/discovery/sources/{EXAMPLE}/files/air-quality", headers=auth).get_json()
        assert page["previews"] is False and page["total"] > 1
        assert client.get(
            f"/api/discovery/sources/{EXAMPLE}/thumbnails/0/air-quality", headers=auth
        ).status_code == 404

    def test_a_portal_has_no_files(self, client, auth, app, shipped_root):
        res = client.get("/api/discovery/sources/source.chicago.data-portal@1/files/x", headers=auth)
        assert res.status_code in (400, 404, 422)

    def test_it_needs_a_sign_in(self, client, app, shipped_root):
        assert client.get(f"/api/discovery/sources/{EXAMPLE}/files/orthos").status_code == 401


class TestTheListingCache:
    """What a storage listing serves while it is being refreshed, and whose it is."""

    def test_a_refresh_keeps_serving_the_last_scan(self, client, auth, app, shipped_root, monkeypatch):
        import threading

        from utk_curio.backend.app.discovery.application import scan

        listing(client, auth, source=EXAMPLE)
        release = threading.Event()
        real_scan = scan.scan

        def slow_scan(*args, **kwargs):
            release.wait(10)
            return real_scan(*args, **kwargs)

        monkeypatch.setattr(scan, "scan", slow_scan)
        try:
            body = client.get(f"/api/discovery/sources/{EXAMPLE}/search?rescan=1", headers=auth).get_json()
            assert body["sources"][0]["status"] == "scanning"
            # The last scan's rows, Files and thumbnails, while the new walk runs.
            assert {r["resourceId"] for r in body["resources"]} >= {"orthos", "air-quality"}
            files = client.get(f"/api/discovery/sources/{EXAMPLE}/files/orthos", headers=auth)
            assert files.status_code == 200 and files.get_json()["total"] == 4
            thumb = client.get(f"/api/discovery/sources/{EXAMPLE}/thumbnails/0/orthos", headers=auth)
            assert thumb.status_code == 200
        finally:
            release.set()
        assert listing(client, auth, source=EXAMPLE)["sources"][0]["status"] == "ok"

    def _token_source(self, discovery_dir, tmp_path, mode):
        root = write_files(tmp_path / "f", {"pics/a.jpg": b"\xff\xd8\xff\xe0 not really"})
        write_source(discovery_dir, SOURCE, a_storage_manifest(root, [
            {"id": "pics", "name": "Pictures", "kind": "images", "path": "pics/*"},
        ], auth={
            "mode": mode, "secretId": "huggingface.token", "headerName": "Authorization",
            "valuePrefix": "Bearer ",
        }))

    def test_a_source_that_sends_a_token_is_listed_per_user(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        from utk_curio.backend.app.discovery.application import scan
        from utk_curio.backend.app.discovery.service import DiscoveryService

        self._token_source(discovery_dir, tmp_path, "optional-token")
        monkeypatch.setattr(DiscoveryService, "_credential_for", lambda self, m: "Authorization:Bearer t")
        assert listing(client, auth)["sources"][0]["status"] == "ok"
        scopes = {scope for (dir_name, scope) in scan.listings._states if dir_name == SOURCE}
        assert scopes and all(scope.startswith("user:") for scope in scopes)

    def test_a_public_source_is_listed_once_for_everyone(self, client, auth, app, shipped_root):
        from utk_curio.backend.app.discovery.application import scan

        listing(client, auth, source=EXAMPLE)
        assert (EXAMPLE, "shared") in scan.listings._states

    def test_a_source_that_needs_a_token_is_not_listed_without_one(
        self, client, auth, app, discovery_dir, tmp_path
    ):
        from utk_curio.backend.app.discovery.application import scan

        scan.listings.reset()
        self._token_source(discovery_dir, tmp_path, "required-token")
        body = client.get(f"/api/discovery/sources/{SOURCE}/search", headers=auth).get_json()
        assert body["sources"][0]["status"] == "needs-token"
        assert body["resources"] == []
        assert not [key for key in scan.listings._states if key[0] == SOURCE]


class TestFederatedStorageRows:
    """The shipped roster, with its buckets answered by the recorded corpus."""

    @pytest.fixture()
    def full_portals(self, client, auth, app, shipped_root, fixture_corpus, monkeypatch):
        """Every portal answers with a page as long as it may be."""
        from utk_curio.backend.app.discovery.application.browse import DiscoveryBrowse
        from utk_curio.backend.app.discovery.domain.resource import DiscoveryResource, SearchPage

        listing(client, auth, source=EXAMPLE)

        def full_page(self, manifest, query):
            rows = tuple(
                DiscoveryResource(source_id=manifest.id, resource_id=f"r{i}", name=f"Noise report {i}")
                for i in range(query.limit)
            )
            return {"status": "ok", "count": len(rows)}, SearchPage(resources=rows)

        monkeypatch.setattr(DiscoveryBrowse, "_leg", full_page)
        monkeypatch.setattr(DiscoveryBrowse, "_why_not_searchable", lambda self, m: None)

    def test_rows_only_their_sources_words_find_take_no_place_of_the_others(
        self, client, auth, full_portals, monkeypatch
    ):
        """Every aerial photo's source says "imagery", and no photo says it
        itself: the photos come after the 20 rows the search finds without
        their sources' words, which keep their places."""
        from utk_curio.backend.app.discovery.domain import text_match

        def found():
            body = client.get("/api/discovery/search?q=imagery", headers=auth).get_json()
            return [(r["sourceId"], r["resourceId"]) for r in body["resources"]]

        rows = found()
        with monkeypatch.context() as patch:
            patch.setattr(text_match, "begins_word", lambda *_args: False)
            by_their_own_words = found()
        assert len(by_their_own_words) == 20
        assert rows[:20] == by_their_own_words
        sources = client.get("/api/discovery/catalog", headers=auth).get_json()["sources"]
        photos = {(s["sourceId"], r["resourceId"]) for s in sources for r in s["resources"] if r["returns"]}
        assert photos and photos <= set(rows[20:])
        assert len(rows) == len(set(rows))

    def test_storage_matches_are_kept_when_the_portals_fill_the_page(self, client, auth, full_portals):
        body = client.get("/api/discovery/search?q=noise", headers=auth).get_json()
        assert len(body["resources"]) == 20
        assert any(r["sourceId"] == "source.curio.example-storage" for r in body["resources"])
