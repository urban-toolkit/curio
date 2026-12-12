"""Adding a storage row, at its edges: the file limit, adding again, a
shapefile's parts and an add of one whose answer breaks off, how a CSV is
read, the columns a combined table adds, row
ids that carry odd names, frames, metadata tables, one file's failure, a
fetch that sends the bucket's key, for an add and for a sample's thumbnail,
a GeoPackage whose add leaves a layer out or fails, and a row its add would
refuse."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import pytest

from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge, ResourceNotFound
from utk_curio.backend.app.discovery.domain.manifest import ManifestError, load_source_manifest
from utk_curio.backend.app.discovery.providers.storage_base import FileEntry
from utk_curio.backend.tests.test_discovery.conftest import (
    a_storage_manifest,
    write_files,
    write_source,
)

REPO = Path(__file__).resolve().parents[4]
EXAMPLE_FILES = REPO / "docs" / "examples" / "data" / "storage"


def _plain_jpeg() -> bytes:
    """A small JPEG with no EXIF, so nothing in it says where it was taken."""
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (8, 8), (40, 80, 120)).save(out, format="JPEG")
    return out.getvalue()


JPEG = _plain_jpeg()
SOURCE = "source.example.folder@1"
EXAMPLE = "source.curio.example-storage@1"


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _fresh():
    from utk_curio.backend.app.discovery.application import scan

    scan.listings.reset()
    yield
    scan.listings.reset()


def listing(client, auth, source=SOURCE, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    for _ in range(200):
        body = client.get(f"/api/discovery/sources/{source}/search?{query}", headers=auth).get_json()
        if body["sources"][0]["status"] != "scanning":
            return body
        time.sleep(0.05)
    raise AssertionError("the scan never finished")


def start(client, auth, resource_id, source=SOURCE, **body):
    return client.post(
        f"/api/discovery/sources/{source}/resources/{quote(resource_id, safe='')}/acquire",
        headers=auth, json=body,
    )


def finish(client, auth, res, timeout=15.0):
    assert res.status_code in (200, 202), res.get_data(as_text=True)
    if res.status_code == 200:
        return res.get_json()
    job_id = res.get_json()["jobId"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/discovery/jobs/{job_id}", headers=auth).get_json()
        if job["status"] in ("completed", "failed", "refused", "cancelled"):
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} never finished")


def added(client, auth, resource_id, source=SOURCE, **body):
    job = finish(client, auth, start(client, auth, resource_id, source=source, **body))
    assert job.get("status", "completed") == "completed", job.get("error")
    return job["dataset"]


def a_source(discovery_dir, root, resources, **overrides):
    write_source(discovery_dir, SOURCE, a_storage_manifest(root, resources, **overrides))


def shapefile_parts(tmp_path, names=("Clark", "State")) -> dict[str, bytes]:
    """The parts of a two-point shapefile, by suffix."""
    import geopandas as gpd
    from shapely.geometry import Point

    folder = tmp_path / f"shp-{'-'.join(names)}"
    folder.mkdir()
    frame = gpd.GeoDataFrame(
        {"name": list(names)}, geometry=[Point(-87.63, 41.88), Point(-87.62, 41.89)], crs=4326
    )
    frame.to_file(folder / "roads.shp")
    return {p.suffix: p.read_bytes() for p in folder.iterdir()}


class MemoryBucket:
    """A remote source held in memory. Its names match exactly, as a bucket's do."""

    type = "s3"

    def __init__(self, files: dict[str, bytes]):
        self.files = dict(files)

    def scan(self, prefix=""):
        for relpath in sorted(self.files):
            if relpath.startswith(prefix):
                data = self.files[relpath]
                yield FileEntry(
                    relpath=relpath, size=len(data), mtime=1_700_000_000.0,
                    etag=hashlib.md5(data).hexdigest(),
                )

    def open(self, relpath, *, byte_range=None, **_kwargs):
        if relpath not in self.files:
            raise ResourceNotFound(f"{relpath}: the bucket answered 404")
        data = self.files[relpath]
        if byte_range is not None:
            data = data[byte_range[0]:byte_range[1]]
        return io.BytesIO(data)

    def stream(self, relpath, sink, *, max_bytes, ceiling=None, progress=None):
        """As a bucket's transport does: refused past the bound, written in chunks."""
        if relpath not in self.files:
            raise ResourceNotFound(f"{relpath}: the bucket answered 404")
        data = self.files[relpath]
        bound = min(max_bytes, ceiling or max_bytes)
        if len(data) > bound:
            raise DownloadTooLarge(f"the response declares {len(data)} bytes, over the {bound}-byte bound")
        for start in range(0, len(data), 4096):
            sink(data[start:start + 4096])

    def local_path(self, relpath):
        return None


def an_acquire(provider, installed: list):
    """The storage add path over *provider*, installing into *installed*."""
    import geopandas as gpd

    from utk_curio.backend.app.discovery.application.storage_acquire import StorageAcquire

    def install_path(path, filename, fmt, **kwargs):
        frame = gpd.read_parquet(path) if fmt == "parquet" else None
        installed.append({"filename": filename, "format": fmt, "frame": frame, **kwargs})
        return {"id": f"d{len(installed)}", "format": fmt, "discoverySource": kwargs.get("discovery_source")}

    return StorageAcquire(
        user_key="guest",
        storage_for=lambda _manifest: provider,
        install_path=install_path,
        import_layers=lambda *a, **k: {},
        find_held=lambda *a: None,
    )


class TestTheFileLimit:
    def test_more_files_than_the_limit_is_refused_rather_than_cut(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "f", {f"aq/2024-01-0{d}.csv": "v\n1\n" for d in range(1, 5)})
        a_source(discovery_dir, root, [
            {"id": "aq", "name": "Readings", "kind": "table", "format": "csv", "path": "aq/{day:date}.csv"}
        ], limits={"maxFiles": 3})
        job = finish(client, auth, start(client, auth, "aq"))
        assert job["status"] == "failed"
        assert "more than 3 files" in job["error"]

    def test_the_source_page_says_a_row_lists_up_to_the_limit(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "f", {f"aq/2024-01-0{d}.csv": "v\n1\n" for d in range(1, 5)})
        a_source(discovery_dir, root, [
            {"id": "aq", "name": "Readings", "kind": "table", "format": "csv", "path": "aq/{day:date}.csv"}
        ], limits={"maxFiles": 3})
        body = listing(client, auth)
        assert body["truncated"] is True
        assert body.get("cutShort") == (
            "This source holds more files than are listed here: a row lists up to 3 files."
        ), "the listing does not say which of its limits it met"

    def test_exactly_the_limit_is_all_of_it(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "f", {f"aq/2024-01-0{d}.csv": "v\n1\n" for d in range(1, 4)})
        a_source(discovery_dir, root, [
            {"id": "aq", "name": "Readings", "kind": "table", "format": "csv", "path": "aq/{day:date}.csv"}
        ], limits={"maxFiles": 3})
        assert listing(client, auth)["truncated"] is False
        assert added(client, auth, "aq")["rowCount"] == 3


#: The levels of folders a folder source reads below where a listing starts
#: (``MAX_DEPTH``).
LEVELS = 32


def nested(levels: int) -> str:
    """*levels* folders one inside the other: ``01/02/03`` and so on."""
    return "/".join(f"{level:02d}" for level in range(1, levels + 1))


class TestFoldersBelowTheLevelsRead:
    """A folder source reads 32 levels of folders below where a listing
    starts. It says how many folders it skipped below them, and where: on
    the source's page, and in a refused add of a row that may have files
    there."""

    SURVEY = [{"id": "survey", "name": "Field survey", "kind": "files", "path": "survey/**/*"}]
    #: The deepest folder a listing of the survey reads.
    DEEPEST = f"survey/{nested(LEVELS)}"

    def test_the_source_page_says_how_many_folders_it_skipped_and_where(
        self, client, auth, app, discovery_dir, tmp_path
    ):
        root = write_files(tmp_path / "f", {
            f"{self.DEEPEST}/kept.txt": "x",
            f"{self.DEEPEST}/33a/deep.txt": "x",
            f"{self.DEEPEST}/33b/more/deeper.txt": "x",
        })
        a_source(discovery_dir, root, self.SURVEY)
        body = listing(client, auth)

        assert [row["fileCount"] for row in body["resources"]] == [1]
        assert body["truncated"] is True, (
            "the listing skipped two folders below the 32 levels it reads, and did not say so"
        )
        assert body.get("cutShort") == (
            "This source holds more files than are listed here: a listing skipped 2 folders, "
            f"{self.DEEPEST}/33a first, below the 32 levels of folders it reads."
        )

    def test_folders_as_deep_as_the_levels_read_are_listed_whole(self, client, auth, app, discovery_dir, tmp_path):
        # A hidden folder is read at no depth, so one below them is not skipped for its depth.
        root = write_files(tmp_path / "f", {f"{self.DEEPEST}/kept.txt": "x", f"{self.DEEPEST}/.cache/x.txt": "x"})
        a_source(discovery_dir, root, self.SURVEY)
        body = listing(client, auth)

        assert body["truncated"] is False and body.get("cutShort") is None
        assert [row["fileCount"] for row in body["resources"]] == [1]
        assert added(client, auth, "survey")["rowCount"] == 1

    def test_an_add_of_a_row_that_may_have_files_there_is_refused_and_says_where(
        self, client, auth, app, discovery_dir, tmp_path
    ):
        root = write_files(tmp_path / "f", {f"{self.DEEPEST}/kept.txt": "x", f"{self.DEEPEST}/33/deep.txt": "x"})
        a_source(discovery_dir, root, self.SURVEY)
        job = finish(client, auth, start(client, auth, "survey"))

        assert job["status"] == "failed", (
            "the add left out the files of a folder below the 32 levels it reads, and did not say so"
        )
        assert job["error"] == (
            f"Field survey has 1 folder, {self.DEEPEST}/33, below the 32 levels of folders "
            "Example Folder reads; add part of it"
        )

    def test_the_files_a_listing_read_are_added_by_picking_them(self, client, auth, app, discovery_dir, tmp_path):
        """Part of such a row is added: the picked files are all found."""
        root = write_files(tmp_path / "f", {f"{self.DEEPEST}/kept.txt": "x", f"{self.DEEPEST}/33/deep.txt": "x"})
        a_source(discovery_dir, root, self.SURVEY)

        assert added(client, auth, "survey", files=[f"{self.DEEPEST}/kept.txt"])["rowCount"] == 1

    def test_a_row_whose_files_cannot_be_that_deep_is_added_whole(self, client, auth, app, discovery_dir, tmp_path):
        """Its template names no folder below ``survey/``, so no file of it
        is in a folder the listing skipped."""
        root = write_files(tmp_path / "f", {
            "survey/2024-01-01.csv": "v\n1\n", f"{self.DEEPEST}/33/deep.txt": "x",
        })
        a_source(discovery_dir, root, [
            {"id": "days", "name": "Days", "kind": "table", "format": "csv", "path": "survey/{day:date}.csv"}
        ])

        assert added(client, auth, "days")["rowCount"] == 1


class TestAddingAgain:
    def test_a_table_whose_files_did_not_change_is_the_dataset_already_held(
        self, client, auth, app, storage_source
    ):
        first = added(client, auth, "readings")
        job = finish(client, auth, start(client, auth, "readings", refresh=True))
        assert job["status"] == "completed", job.get("error")
        assert job["unchanged"] is True and job["dataset"]["id"] == first["id"]

    def test_a_collection_whose_files_did_not_change_is_the_dataset_already_held(
        self, client, auth, app, shipped_root
    ):
        first = added(client, auth, "orthos", source=EXAMPLE)
        job = finish(client, auth, start(client, auth, "orthos", source=EXAMPLE, refresh=True))
        assert job["unchanged"] is True and job["dataset"]["id"] == first["id"]

    def test_new_files_make_a_new_dataset_and_the_row_holds_it(
        self, client, auth, app, storage_source, storage_folder
    ):
        first = added(client, auth, "readings")
        write_files(storage_folder, {"aq/sensor_C/2024-01-01.csv": "timestamp,pm25\nx,1\n"})
        second = added(client, auth, "readings", refresh=True)
        assert second["id"] != first["id"]
        assert second["rowCount"] == first["rowCount"] + 1
        rows = listing(client, auth, rescan=1)["resources"]
        row = next(r for r in rows if r["resourceId"] == "readings")
        assert row["alreadyHeldDatasetId"] == second["id"]


class TestShapefiles:
    def test_its_parts_are_found_in_the_case_the_bucket_names_them(self, app, discovery_dir, tmp_path):
        from utk_curio.backend.app.discovery.application import scan

        parts = shapefile_parts(tmp_path)
        bucket = MemoryBucket({f"city/ROADS{suffix.upper()}": data for suffix, data in parts.items()})
        a_source(discovery_dir, tmp_path, [
            {"id": "roads", "name": "Roads", "kind": "table", "format": "shp", "path": "city/ROADS.SHP"}
        ])
        manifest = load_source_manifest(discovery_dir / SOURCE)
        installed: list = []
        result = an_acquire(bucket, installed).acquire(manifest, "roads")
        assert result["dataset"]["format"] == "parquet"
        assert list(installed[0]["frame"]["name"]) == ["Clark", "State"]
        scan.listings.reset()

    def test_a_changed_dbf_is_a_change(self, client, auth, app, discovery_dir, tmp_path):
        folder = tmp_path / "f"
        write_files(folder, {f"city/roads{suffix}": data for suffix, data in shapefile_parts(tmp_path).items()})
        a_source(discovery_dir, folder, [
            {"id": "roads", "name": "Roads", "kind": "table", "format": "shp", "path": "city/roads.shp"}
        ])
        first = added(client, auth, "roads")
        renamed = shapefile_parts(tmp_path, names=("Lake", "Wacker"))
        dbf = folder / "city" / "roads.dbf"
        dbf.write_bytes(renamed[".dbf"])
        later = time.time() + 10
        os.utime(dbf, (later, later))
        second = added(client, auth, "roads", refresh=True)
        assert second["id"] != first["id"]

    def test_an_add_whose_answer_breaks_off_fails_in_the_breaks_words(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        """With isolation on, a shapefile row whose add's read answer breaks
        off on its way from the sandbox, as a stream cut short does, fails in
        the break's words and words that say nothing was imported and to try
        again, which name no class (``shapefile.shapefile_to_parquet``,
        ``service._failure_text``)."""
        from utk_curio.backend.tests._support import sandbox_reads

        folder = tmp_path / "f"
        write_files(folder, {f"city/roads{suffix}": data for suffix, data in shapefile_parts(tmp_path).items()})
        a_source(discovery_dir, folder, [
            {"id": "roads", "name": "Roads", "kind": "table", "format": "shp", "path": "city/roads.shp"}
        ])
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        asked = sandbox_reads.answered_here(monkeypatch)
        sandbox_reads.files_sent_break_off(monkeypatch)

        job = finish(client, auth, start(client, auth, "roads"))

        assert job["status"] == "failed"
        assert job["error"] == (
            "The sandbox's answer to this read broke off. Check that the sandbox process is running. "
            "Nothing was imported: try again."
        )
        assert "import.shapefile" in asked

    def test_a_long_or_foreign_name_keeps_its_extension(self):
        from utk_curio.backend.app.discovery.application.storage_acquire import _filename

        long_name = _filename("folder/" + "x" * 300 + ".csv")
        assert long_name.endswith(".csv") and len(long_name) <= 120
        assert _filename("日本.csv") == "data.csv"


class TestHowACsvIsRead:
    def test_a_csv_with_a_declared_delimiter_is_read_by_it(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        root = write_files(tmp_path / "f", {"sites.csv": "site;count\nClark;3\nState;5\n"})
        a_source(discovery_dir, root, [
            {"id": "sites", "name": "Sites", "kind": "table", "format": "csv", "path": "sites.csv",
             "options": {"delimiter": ";"}}
        ])
        dataset = added(client, auth, "sites")
        assert dataset["format"] == "parquet"
        frame = pd.read_parquet(dataset["path"])
        assert list(frame["site"]) == ["Clark", "State"] and list(frame["count"]) == [3, 5]


class TestTheColumnsACombinedTableAdds:
    def test_a_files_own_columns_are_never_lost(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        header = "filename,source_file,Sensor,value\n"
        root = write_files(tmp_path / "f", {
            "aq/s1/2024-01-01.csv": header + "a.jpg,camera,S-1,1\n",
            "aq/s2/2024-01-01.csv": header + "b.jpg,camera,S-2,2\n",
        })
        a_source(discovery_dir, root, [
            {"id": "aq", "name": "Readings", "kind": "table", "format": "csv",
             "path": "aq/{sensor}/{day:date}.csv"}
        ])
        frame = pd.read_parquet(added(client, auth, "aq")["path"])
        assert list(frame.columns) == [
            "filename", "source_file", "Sensor", "value", "sensor_from_path", "day",
            "source_file_from_path",
        ]
        assert list(frame["filename"]) == ["a.jpg", "b.jpg"]
        assert list(frame["sensor_from_path"]) == ["s1", "s2"]
        assert list(frame["source_file_from_path"]) == ["aq/s1/2024-01-01.csv", "aq/s2/2024-01-01.csv"]


class TestRowIdsWithOddNames:
    def test_split_values_with_a_semicolon_or_a_percent_are_added(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "f", {
            "aq/a;b/2024-01-01.csv": "v\n1\n",
            "aq/c%20d/2024-01-01.csv": "v\n2\n",
        })
        a_source(discovery_dir, root, [
            {"id": "by", "name": "By sensor", "kind": "table", "format": "csv",
             "path": "aq/{sensor}/{day:date}.csv", "datasets": "per:sensor"}
        ])
        ids = sorted(r["resourceId"] for r in listing(client, auth)["resources"])
        assert ids == ["by@sensor=a%3Bb", "by@sensor=c%2520d"]
        for resource_id in ids:
            assert added(client, auth, resource_id)["rowCount"] == 1

    def test_a_file_name_with_a_percent_is_listed_and_added(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "f", {"t/x%41.csv": "v\n1\n"})
        a_source(discovery_dir, root, [
            {"id": "each", "name": "Each", "kind": "table", "format": "csv", "path": "t/{name}.csv",
             "datasets": "per-file"}
        ])
        listing(client, auth)
        resource_id = "each/t/x%41.csv"
        res = client.get(
            f"/api/discovery/sources/{SOURCE}/resources/{quote(resource_id, safe='')}", headers=auth
        )
        assert res.status_code == 200, res.get_data(as_text=True)
        assert added(client, auth, resource_id)["rowCount"] == 1


class TestFrames:
    def test_a_frame_number_must_be_captured_as_a_number(self, discovery_dir, tmp_path):
        write_source(discovery_dir, SOURCE, a_storage_manifest(tmp_path, [
            {"id": "f", "name": "Frames", "kind": "frames", "path": "{sequence}/{frame}.jpg"}
        ]))
        with pytest.raises(ManifestError, match=r"\{frame:int\}"):
            load_source_manifest(discovery_dir / SOURCE)

    def test_frames_are_in_number_order_and_timed_by_their_number(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        root = write_files(tmp_path / "f", {f"clips/a/f_{n}.jpg": JPEG for n in (1, 2, 10)})
        a_source(discovery_dir, root, [
            {"id": "f", "name": "Frames", "kind": "frames", "path": "clips/{sequence}/f_{frame:int}.jpg",
             "fps": 2}
        ])
        index = pd.read_parquet(added(client, auth, "f")["path"])
        assert list(index["frame"]) == [1, 2, 10]
        assert list(index["t_s"]) == [0.5, 1.0, 5.0]


class TestMetadataTables:
    def test_a_parquet_table_is_joined(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        root = write_files(tmp_path / "f", {f"clips/a/f_{n}.jpg": JPEG for n in (1, 2)})
        pd.DataFrame({"frame": [1, 2], "lat": [41.88, 41.89], "lon": [-87.63, -87.62]}).to_parquet(
            root / "clips" / "telemetry.parquet"
        )
        a_source(discovery_dir, root, [
            {"id": "f", "name": "Frames", "kind": "frames", "path": "clips/{sequence}/f_{frame:int}.jpg",
             "metadata": {"path": "clips/telemetry.parquet", "on": "frame"}}
        ])
        dataset = added(client, auth, "f")
        index = pd.read_parquet(dataset["path"])
        assert list(index["gps_lat"]) == [41.88, 41.89]
        assert dataset["collection"]["hasGps"] is True

    def test_a_table_in_a_bucket_is_joined(self, app, discovery_dir, tmp_path):
        import pandas as pd

        from utk_curio.backend.app.discovery.application import index_collection

        bucket = MemoryBucket({"clips/telemetry.csv": b"file_name,lat,lon\nf_1.jpg,41.88,-87.63\n"})
        a_source(discovery_dir, tmp_path, [
            {"id": "f", "name": "Frames", "kind": "frames", "path": "clips/{sequence}/f_{frame:int}.jpg",
             "metadata": {"path": "clips/telemetry.csv"}}
        ])
        manifest = load_source_manifest(discovery_dir / SOURCE)
        frame = pd.DataFrame({
            "name": ["f_1.jpg"], "kind": ["image"], "sequence": ["a"], "frame": [1], "probe_error": [None],
        })
        dest = tmp_path / "work" / "index.parquet"
        dest.parent.mkdir()
        joined = index_collection.join_metadata(
            manifest, bucket, manifest.resources[0], frame, list(frame.columns), dest, account=None,
        )
        assert joined is not None and joined[0] is True
        assert list(pd.read_parquet(dest)["gps_lat"]) == [41.88]

    def test_a_table_listed_past_its_bound_is_refused_before_it_is_read(
        self, app, discovery_dir, tmp_path, monkeypatch,
    ):
        """A metadata table its listing gives more bytes than
        ``MAX_METADATA_BYTES`` refuses the add in words that say so, and no
        read is asked for; one of that many bytes is joined."""
        import pandas as pd

        from utk_curio.backend.app.discovery.application import index_collection

        table = b"file_name,lat,lon\nf_1.jpg,41.88,-87.63\n"
        bucket = MemoryBucket({"clips/telemetry.csv": table})
        a_source(discovery_dir, tmp_path, [
            {"id": "f", "name": "Frames", "kind": "frames", "path": "clips/{sequence}/f_{frame:int}.jpg",
             "metadata": {"path": "clips/telemetry.csv"}}
        ])
        manifest = load_source_manifest(discovery_dir / SOURCE)
        frame = pd.DataFrame({
            "name": ["f_1.jpg"], "kind": ["image"], "sequence": ["a"], "frame": [1], "probe_error": [None],
        })
        asked = []
        real = index_collection.reads.read

        def recording(kind, *args, **kwargs):
            asked.append(kind)
            return real(kind, *args, **kwargs)

        monkeypatch.setattr(index_collection.reads, "read", recording)

        def joined(bound, name):
            monkeypatch.setattr(index_collection, "MAX_METADATA_BYTES", bound)
            dest = tmp_path / name / "index.parquet"
            dest.parent.mkdir()
            return index_collection.join_metadata(
                manifest, bucket, manifest.resources[0], frame, list(frame.columns), dest, account=None,
            )

        with pytest.raises(index_collection.IndexError_) as refused:
            joined(len(table) - 1, "past")
        assert str(refused.value) == (
            f"Frames: the metadata table clips/telemetry.csv is {len(table):,} bytes; "
            f"one is joined only up to {len(table) - 1:,}"
        )
        assert asked == []
        assert joined(len(table), "at")[0] is True
        assert asked == ["discovery.metadata"]

    def test_a_table_on_this_machine_past_its_bound_where_it_is_read_is_refused(
        self, app, discovery_dir, tmp_path, monkeypatch,
    ):
        """A metadata table on this machine that holds more bytes than
        ``MAX_METADATA_BYTES`` where the read reads it, as one that grew
        after its listing gave its size, refuses the add in words that say
        so, though its listing gave it no more bytes than that."""
        import pandas as pd

        from utk_curio.backend.app.discovery.application import index_collection

        listed = b"file_name,lat,lon\nf_1.jpg,41.88,-87.63\n"
        table = tmp_path / "f" / "clips" / "telemetry.csv"
        table.parent.mkdir(parents=True)
        table.write_bytes(listed + b"f_2.jpg,41.89,-87.62\n")

        class Folder(MemoryBucket):
            """A folder on this machine, listed when its table held *listed*."""

            def local_path(self, relpath):
                return str(tmp_path / "f" / relpath)

        a_source(discovery_dir, tmp_path / "f", [
            {"id": "f", "name": "Frames", "kind": "frames", "path": "clips/{sequence}/f_{frame:int}.jpg",
             "metadata": {"path": "clips/telemetry.csv"}}
        ])
        manifest = load_source_manifest(discovery_dir / SOURCE)
        frame = pd.DataFrame({
            "name": ["f_1.jpg"], "kind": ["image"], "sequence": ["a"], "frame": [1], "probe_error": [None],
        })
        monkeypatch.setattr(index_collection, "MAX_METADATA_BYTES", len(listed))
        dest = tmp_path / "work" / "index.parquet"
        dest.parent.mkdir()

        with pytest.raises(index_collection.IndexError_) as refused:
            index_collection.join_metadata(
                manifest, Folder({"clips/telemetry.csv": listed}), manifest.resources[0], frame,
                list(frame.columns), dest, account=None,
            )

        assert str(refused.value) == (
            f"Frames: the metadata table clips/telemetry.csv holds more than {len(listed):,} bytes; "
            f"one is joined only up to {len(listed):,}"
        )

    def test_a_tables_copy_for_its_read_holds_its_bound_and_one_byte_at_most_with_isolation_on(
        self, app, discovery_dir, tmp_path, monkeypatch,
    ):
        """With isolation on, the copy in the read inbox that a metadata
        table on this machine is read from (``reads.in_the_inbox``) holds
        ``MAX_METADATA_BYTES`` and one byte at most: a table that grew past
        that after its listing gave its size is copied only that far, its
        first bytes, which the read refuses by its size in words that say
        so, and a table of that many bytes is copied whole and joined."""
        import pandas as pd

        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.tests._support import sandbox_reads

        listed = b"file_name,lat,lon\nf_1.jpg,41.88,-87.63\n"
        table = tmp_path / "f" / "clips" / "telemetry.csv"
        table.parent.mkdir(parents=True)

        class Folder(MemoryBucket):
            """A folder on this machine, listed when its table held *listed*."""

            def local_path(self, relpath):
                return str(tmp_path / "f" / relpath)

        a_source(discovery_dir, tmp_path / "f", [
            {"id": "f", "name": "Frames", "kind": "frames", "path": "clips/{sequence}/f_{frame:int}.jpg",
             "metadata": {"path": "clips/telemetry.csv"}}
        ])
        manifest = load_source_manifest(discovery_dir / SOURCE)
        frame = pd.DataFrame({
            "name": ["f_1.jpg"], "kind": ["image"], "sequence": ["a"], "frame": [1], "probe_error": [None],
        })
        monkeypatch.setattr(index_collection, "MAX_METADATA_BYTES", len(listed))
        monkeypatch.setenv("CURIO_ISOLATION", "fork")
        asked = sandbox_reads.answered_here(monkeypatch)
        copied = []
        real = index_collection.reads.read

        def recording(kind, paths, *args, **kwargs):
            copied.extend(Path(path).read_bytes() for path in paths[1:])
            return real(kind, paths, *args, **kwargs)

        monkeypatch.setattr(index_collection.reads, "read", recording)

        def joined(held, name):
            table.write_bytes(held)
            dest = tmp_path / name / "index.parquet"
            dest.parent.mkdir()
            return index_collection.join_metadata(
                manifest, Folder({"clips/telemetry.csv": listed}), manifest.resources[0], frame,
                list(frame.columns), dest, account=None,
            )

        grown = listed + b"f_2.jpg,41.89,-87.62\n" * 1000
        with pytest.raises(index_collection.IndexError_) as refused:
            joined(grown, "grown")
        assert str(refused.value) == (
            f"Frames: the metadata table clips/telemetry.csv holds more than {len(listed):,} bytes; "
            f"one is joined only up to {len(listed):,}"
        )
        assert copied == [grown[:len(listed) + 1]]
        assert joined(listed, "at")[0] is True
        assert copied[1:] == [listed]
        assert asked == ["discovery.metadata", "discovery.metadata"]


#: A public bucket, read over HTTP: an image's first bytes are one ranged
#: download.
BUCKET_SOURCE = "source.example.bucket@1"


def a_bucket(discovery_dir):
    """The manifest of :data:`BUCKET_SOURCE`, whose one resource is its
    images."""
    write_source(discovery_dir, BUCKET_SOURCE, {
        "id": "source.example.bucket", "name": "Bucket", "version": "1.0.0", "compatibility": {"major": 1},
        "provider": {"type": "s3", "baseUrl": "https://bucket.example", "options": {}},
        "auth": {"mode": "public"},
        "resources": [{"id": "p", "name": "Pictures", "kind": "images", "path": "*"}],
    })
    return load_source_manifest(discovery_dir / BUCKET_SOURCE)


#: A key of the bucket's, with characters a URL percent-encodes, and how the
#: service binds it to the bucket's transport (``CredentialedTransport``):
#: sent in a header, or as a query key, which the URL a request asks holds.
KEY_VALUE = "k3y+value/0123=="
SOURCE_KEYS = {"header-key": f"X-App-Key:{KEY_VALUE}", "query-key": f"?key={KEY_VALUE}"}


def _holds_the_key(text: str) -> bool:
    """Whether *text* holds :data:`KEY_VALUE`, as written or as a URL
    percent-encodes it."""
    return KEY_VALUE in text or quote(KEY_VALUE, safe="") in text


def _a_bucket_looked_up_by(manifest, resolver, key, monkeypatch):
    """A provider of *manifest*'s bucket over the network transport
    (``S3Storage`` over ``HttpDiscoveryTransport``), whose host the address
    check looks up with *resolver* (the policy's own lookup), sending the
    bucket's key as *key* names it, ``header-key`` or ``query-key``
    (:data:`SOURCE_KEYS`), else none."""
    from utk_curio.backend.app.common import egress_policy
    from utk_curio.backend.app.discovery.infrastructure.transport import CredentialedTransport, HttpDiscoveryTransport
    from utk_curio.backend.app.discovery.providers.s3 import S3Storage

    monkeypatch.setattr(egress_policy, "_default_resolver", resolver)
    transport = HttpDiscoveryTransport()
    if key in SOURCE_KEYS:
        transport = CredentialedTransport.for_source(transport, SOURCE_KEYS[key], manifest)
    return S3Storage(manifest, transport)


def _a_lookup_that_answers(answer):
    """The lookup of a host that answers as *answer* says:
    ``a-name-error``, a name that does not resolve, as Python raises it
    (``socket.gaierror``); ``a-non-public-address``, a private address."""
    import socket

    def looked_up(_host):
        if answer == "a-name-error":
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return ["10.0.0.5"]

    return looked_up


def _fetching(manifest, met, number, monkeypatch):
    """A provider of *manifest*'s bucket, which holds ``a.jpg``, whose fetch
    of a file's first bytes meets the error *number* where *met* says:
    ``in-its-lookup``, the lookup of the bucket's host, raised as Python
    raises a lookup's error of the system, through the address check, the
    bucket's transport and the bucket (``S3Storage`` over
    ``HttpDiscoveryTransport``), and ``in-its-lookup-with-a-header-key`` and
    ``in-its-lookup-with-a-query-key``, of a fetch that sends the bucket's
    key (:data:`SOURCE_KEYS`); ``in-its-connection``, a connection that
    cannot be made, raised as requests raises it, and from it as the
    bucket's transport and the bucket raise theirs;
    ``in-its-dial-with-a-header-key`` and ``in-its-dial-with-a-query-key``,
    the dial of a connection of a fetch that sends the bucket's key, its
    host's lookup answering a public address, raised as urllib3 and
    requests raise it, the URL asked in its words; ``in-its-read``, a read
    of the file in place, as in a bucket's mount; ``in-its-copy-here``, the
    file its bytes are written to for the read."""
    import requests

    from utk_curio.backend.app.agents.infrastructure import egress
    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.backend.app.discovery.infrastructure.transport import HttpDiscoveryTransport
    from utk_curio.backend.app.discovery.providers.s3 import S3Storage

    unopened = OSError(number, os.strerror(number))
    if met.startswith("in-its-lookup"):
        def unlooked(_host):
            # As Python raises a lookup's error of the system: the error's own number.
            raise OSError(number, os.strerror(number))

        return _a_bucket_looked_up_by(manifest, unlooked, met.partition("-with-a-")[2], monkeypatch)
    if met in ("in-its-dial-with-a-header-key", "in-its-dial-with-a-query-key"):
        from urllib3.exceptions import MaxRetryError, NewConnectionError

        from utk_curio.backend.app.common import egress_policy
        from utk_curio.backend.app.discovery.infrastructure.transport import CredentialedTransport

        def undialled(method, url, **_kwargs):
            try:
                raise unopened
            except OSError as dialled:
                try:
                    raise NewConnectionError(None, f"Failed to establish a new connection: {dialled}") from dialled
                except NewConnectionError as failed:
                    try:
                        raise MaxRetryError(None, url, failed) from failed
                    except MaxRetryError as retried:
                        raise requests.exceptions.ConnectionError(retried)

        monkeypatch.setattr(egress_policy, "_default_resolver", lambda host: ["93.184.216.34"])
        monkeypatch.setattr(egress, "_session_request", undialled)
        key = SOURCE_KEYS[met.rsplit("-with-a-", 1)[1]]
        return S3Storage(manifest, CredentialedTransport.for_source(HttpDiscoveryTransport(), key, manifest))
    if met == "in-its-connection":
        def unreached(url, **_kwargs):
            try:
                raise unopened
            except OSError as dialled:
                # As requests raises it: while handling the error, which it carries.
                raise requests.exceptions.ConnectionError(dialled)

        monkeypatch.setattr(egress, "download", unreached)
        return S3Storage(manifest, HttpDiscoveryTransport())
    if met == "in-its-read":
        class Unread(MemoryBucket):
            def open(self, relpath, *, byte_range=None, **_kwargs):
                raise unopened

        return Unread({"a.jpg": JPEG})

    def unwritten(_folder, _head):
        raise unopened

    monkeypatch.setattr(index_collection, "_written", unwritten)
    return MemoryBucket({"a.jpg": JPEG})


class TestIndexingOneFileAtATime:
    @pytest.mark.parametrize("error", ["EMFILE", "ENFILE", "ENOMEM", "ENOTCONN"])
    @pytest.mark.parametrize("met", [
        "in-its-lookup", "in-its-lookup-with-a-header-key", "in-its-lookup-with-a-query-key",
        "in-its-connection", "in-its-dial-with-a-header-key", "in-its-dial-with-a-query-key", "in-its-read",
        "in-its-copy-here",
    ])
    def test_an_add_whose_files_first_bytes_cannot_be_fetched_now_fails(
        self, app, discovery_dir, monkeypatch, met, error,
    ):
        """An add of a bucket's image whose first bytes this process cannot
        fetch now, out of open files or memory, or a bucket's mount gone,
        met in the lookup of the bucket's host or in the fetch's connection,
        a fetch that sends the bucket's key in a header or as a query key
        among them, in a read of the file in place, or in the copy of those
        bytes written for the read, fails as an add whose read cannot be
        made now does, 503 ``runner-unavailable``, and writes no row: that
        says nothing of the file, and adding again reads it."""
        import errno

        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile
        from utk_curio.sandbox.reads import ReadRefused

        number = getattr(errno, error)
        manifest = a_bucket(discovery_dir)
        provider = _fetching(manifest, met, number, monkeypatch)
        files = [MatchedFile(relpath="a.jpg", size=len(JPEG), mtime=1.0, values={})]

        with pytest.raises(ReadRefused) as refused:
            index_collection.build_rows(manifest, provider, manifest.resources[0], files, account=None)

        assert (refused.value.status, refused.value.code) == (503, "runner-unavailable"), str(refused.value)
        assert str(refused.value) == f"a.jpg could not be opened now: {os.strerror(number)}"

    @pytest.mark.parametrize("error", ["ENOSPC", "EDQUOT", "EIO"])
    def test_an_add_whose_copy_of_a_files_first_bytes_cannot_be_written_fails(
        self, app, discovery_dir, monkeypatch, error,
    ):
        """An add of a bucket's image whose first bytes were fetched, and
        whose copy of them for the read cannot be written, an ``OSError``
        whatever its number, out of room or of its quota or an input or
        output error, fails as an
        add whose read cannot be made now does, 503 ``runner-unavailable``,
        and writes no row: that copy is this process's own, and its failure
        says nothing of the file."""
        import errno

        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile
        from utk_curio.sandbox.reads import ReadRefused

        number = getattr(errno, error)
        manifest = a_bucket(discovery_dir)
        provider = _fetching(manifest, "in-its-copy-here", number, monkeypatch)
        files = [MatchedFile(relpath="a.jpg", size=len(JPEG), mtime=1.0, values={})]

        with pytest.raises(ReadRefused) as refused:
            index_collection.build_rows(manifest, provider, manifest.resources[0], files, account=None)

        assert (refused.value.status, refused.value.code) == (503, "runner-unavailable"), str(refused.value)
        assert str(refused.value) == f"Could not make a copy of a.jpg for this read: {os.strerror(number)}"

    @pytest.mark.parametrize("met, error", [
        ("in-its-connection", "ECONNREFUSED"), ("in-its-read", "EACCES"), ("in-its-read", "EIO"),
    ])
    def test_any_other_failure_to_fetch_a_files_first_bytes_is_its_probe_error(
        self, app, discovery_dir, monkeypatch, met, error,
    ):
        """Any other failure of the fetch of a file's first bytes, a refused
        connection, a permission or an input or output error, is that file's
        ``probe_error``, and the add goes on: one file must not stop the
        rest."""
        import errno

        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile

        number = getattr(errno, error)
        manifest = a_bucket(discovery_dir)
        provider = _fetching(manifest, met, number, monkeypatch)
        files = [MatchedFile(relpath="a.jpg", size=len(JPEG), mtime=1.0, values={})]

        rows = index_collection.build_rows(manifest, provider, manifest.resources[0], files, account=None)

        assert len(rows) == 1 and os.strerror(number) in rows[0]["probe_error"], rows

    @pytest.mark.parametrize("met", ["in-its-dial-with-a-header-key", "in-its-dial-with-a-query-key"])
    def test_a_refused_connection_of_a_fetch_with_the_buckets_key_is_its_probe_error(
        self, app, discovery_dir, monkeypatch, met,
    ):
        """A fetch of a file's first bytes that sends the bucket's key, in a
        header or as a query key, and whose connection is refused, is that
        file's ``probe_error``, the transport's failure in words that do not
        hold the key, and the add goes on: only an open that cannot be made
        now fails it."""
        import errno

        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile

        manifest = a_bucket(discovery_dir)
        provider = _fetching(manifest, met, errno.ECONNREFUSED, monkeypatch)
        files = [MatchedFile(relpath="a.jpg", size=len(JPEG), mtime=1.0, values={})]

        rows = index_collection.build_rows(manifest, provider, manifest.resources[0], files, account=None)

        assert len(rows) == 1, rows
        error = rows[0]["probe_error"]
        assert error.startswith("a.jpg: could not download from bucket.example: "), error
        assert not _holds_the_key(error), error

    @pytest.mark.parametrize("answer", ["a-name-error", "a-non-public-address"])
    @pytest.mark.parametrize("key", ["no-key", "header-key", "query-key"])
    def test_a_buckets_host_that_does_not_resolve_or_is_not_public_is_the_files_probe_error(
        self, app, discovery_dir, monkeypatch, key, answer,
    ):
        """A fetch of a file's first bytes, sending the bucket's key or not,
        whose lookup of the bucket's host answers, a name that does not
        resolve or an address that is not public, is that file's
        ``probe_error``, the address check's refusal in its own words, and
        the add goes on: only a lookup that cannot be made now fails it."""
        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile

        manifest = a_bucket(discovery_dir)
        provider = _a_bucket_looked_up_by(manifest, _a_lookup_that_answers(answer), key, monkeypatch)
        files = [MatchedFile(relpath="a.jpg", size=len(JPEG), mtime=1.0, values={})]

        rows = index_collection.build_rows(manifest, provider, manifest.resources[0], files, account=None)

        assert len(rows) == 1, rows
        error = rows[0]["probe_error"]
        if answer == "a-name-error":
            assert error.startswith("the host does not resolve: "), error
        else:
            assert error == "host 'bucket.example' resolves to a non-public address - refused", error
        assert not _holds_the_key(error), error

    def test_a_file_gone_before_it_is_read_keeps_its_row(self, app, discovery_dir, tmp_path):
        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile

        class Vanishing(MemoryBucket):
            def local_path(self, relpath):
                raise ResourceNotFound(f"{relpath} is not a file of this source")

        a_source(discovery_dir, tmp_path, [{"id": "p", "name": "Pictures", "kind": "images", "path": "*"}])
        manifest = load_source_manifest(discovery_dir / SOURCE)
        files = [MatchedFile(relpath="gone.jpg", size=10, mtime=1.0, values={})]
        rows = index_collection.build_rows(manifest, Vanishing({}), manifest.resources[0], files, account=None)
        assert len(rows) == 1 and "not a file" in rows[0]["probe_error"]

    def test_a_video_in_a_bucket_is_listed_not_counted_unreadable(self, app, discovery_dir, tmp_path):
        from utk_curio.backend.app.discovery.application import index_collection
        from utk_curio.backend.app.discovery.application.scan import MatchedFile

        a_source(discovery_dir, tmp_path, [{"id": "v", "name": "Clips", "kind": "videos", "path": "*"}])
        manifest = load_source_manifest(discovery_dir / SOURCE)
        files = [MatchedFile(relpath="c.mp4", size=10, mtime=1.0, values={})]
        rows = index_collection.build_rows(
            manifest, MemoryBucket({"c.mp4": b"x" * 10}), manifest.resources[0], files, account=None,
        )
        assert rows[0].get("probe_error") is None


class TestAThumbnailFetchedWithTheBucketsKey:
    @pytest.mark.parametrize("error", ["EMFILE", "ENFILE", "ENOMEM", "ENOTCONN"])
    @pytest.mark.parametrize("met", [
        "in-its-lookup-with-a-header-key", "in-its-lookup-with-a-query-key",
        "in-its-dial-with-a-header-key", "in-its-dial-with-a-query-key",
    ])
    def test_one_whose_fetch_cannot_be_made_now_answers_503(self, app, discovery_dir, monkeypatch, met, error):
        """A sample's thumbnail of a bucket whose fetch sends the bucket's
        key, in a header or as a query key, and meets in the lookup of the
        bucket's host or in its connection an open this process cannot make
        now, out of open files or memory or a bucket's mount gone, answers
        503, as a thumbnail that cannot be drawn now, and does not hold the
        key: what the fetch met outlasts the key taken out of its failure."""
        import errno
        from types import SimpleNamespace

        from utk_curio.backend.app.discovery.application import media
        from utk_curio.backend.app.discovery.domain.errors import DiscoveryError

        number = getattr(errno, error)
        manifest = a_bucket(discovery_dir)
        provider = _fetching(manifest, met, number, monkeypatch)
        sample = SimpleNamespace(relpath="a.jpg", kind="image", bytes=len(JPEG), mtime=1.0, etag="e1")

        with pytest.raises(DiscoveryError) as raised:
            media.sample_thumbnail(manifest, provider, sample)

        words = str(raised.value)
        assert raised.value.status == 503, words
        assert "cannot be drawn now" in words and os.strerror(number) in words, words
        assert not _holds_the_key(words), words

    @pytest.mark.parametrize("met", ["in-its-dial-with-a-header-key", "in-its-dial-with-a-query-key"])
    def test_one_whose_connection_is_refused_answers_404(self, app, discovery_dir, monkeypatch, met):
        """A sample's thumbnail of a bucket whose fetch sends the bucket's
        key and whose connection is refused answers 404, as a file its
        bucket did not serve, in words that do not hold the key: only an open
        that cannot be made now answers 503."""
        import errno
        from types import SimpleNamespace

        from utk_curio.backend.app.discovery.application import media
        from utk_curio.backend.app.discovery.domain.errors import DiscoveryError

        manifest = a_bucket(discovery_dir)
        provider = _fetching(manifest, met, errno.ECONNREFUSED, monkeypatch)
        sample = SimpleNamespace(relpath="a.jpg", kind="image", bytes=len(JPEG), mtime=1.0, etag="e1")

        with pytest.raises(DiscoveryError) as raised:
            media.sample_thumbnail(manifest, provider, sample)

        words = str(raised.value)
        assert raised.value.status == 404, words
        assert os.strerror(errno.ECONNREFUSED) in words and not _holds_the_key(words), words

    @pytest.mark.parametrize("answer", ["a-name-error", "a-non-public-address"])
    @pytest.mark.parametrize("key", ["header-key", "query-key"])
    def test_one_whose_buckets_host_does_not_resolve_or_is_not_public_is_refused_in_the_checks_words(
        self, app, discovery_dir, monkeypatch, key, answer,
    ):
        """A sample's thumbnail of a bucket whose fetch sends the bucket's
        key and whose lookup of the bucket's host answers, a name that does
        not resolve or an address that is not public, is refused in the
        address check's words, which its route answers 502, and which do not
        hold the key: only a lookup that cannot be made now answers 503."""
        from types import SimpleNamespace

        from utk_curio.backend.app.common.egress_policy import EgressRefused
        from utk_curio.backend.app.discovery.application import media

        manifest = a_bucket(discovery_dir)
        provider = _a_bucket_looked_up_by(manifest, _a_lookup_that_answers(answer), key, monkeypatch)
        sample = SimpleNamespace(relpath="a.jpg", kind="image", bytes=len(JPEG), mtime=1.0, etag="e1")

        with pytest.raises(EgressRefused) as raised:
            media.sample_thumbnail(manifest, provider, sample)

        words = str(raised.value)
        if answer == "a-name-error":
            assert words.startswith("the host does not resolve: "), words
        else:
            assert words == "host 'bucket.example' resolves to a non-public address - refused", words
        assert getattr(raised.value, "not_opened_now", None) is None and not _holds_the_key(words), words


class TestTheCollectionBlock:
    def test_it_names_the_resource_and_says_what_its_files_cover(self, client, auth, app, shipped_root):
        block = added(client, auth, "orthos", source=EXAMPLE)["collection"]
        assert block["resourceName"] == "Drone orthoimagery"
        assert [f["name"] for f in block["fieldValues"]] == ["year", "tile"]
        assert block["fieldValues"][0]["values"] == ["2023", "2024"]
        assert block["crs"] == ["EPSG:32616"]
        west, south, east, north = block["bounds"]
        assert west < east and south < north and -90 <= south <= 90


class TestRowProfiles:
    def test_a_row_counts_its_files_by_what_they_are(self, client, auth, app, shipped_root):
        rows = {r["resourceId"]: r["description"] for r in listing(client, auth, source=EXAMPLE)["resources"]}
        assert "3 images, 1 video" in rows["survey"]
        assert re.search(r"2 sequences · \d+ frames", rows["dashcam"])
        assert re.search(r"\d+ recordings", rows["noise"])
        assert re.search(r"\d+ files", rows["orthos"])


class TestUnknownTimes:
    def test_a_time_of_zero_is_no_time(self):
        from utk_curio.backend.app.discovery.application import index_collection, scan

        assert scan._iso(0) is None and scan._iso(0.0) is None
        assert index_collection._utc(0.0) is None

    def test_an_object_tag_is_part_of_the_fingerprint(self):
        from utk_curio.backend.app.discovery.application.index_collection import fingerprint
        from utk_curio.backend.app.discovery.application.scan import MatchedFile

        before = MatchedFile(relpath="a.jpg", size=1, mtime=0.0, values={}, etag="one")
        after = MatchedFile(relpath="a.jpg", size=1, mtime=0.0, values={}, etag="two")
        assert fingerprint([before]) != fingerprint([after])


class TestWhatUsersAreTold:
    def test_a_missing_folder_is_reported_without_its_path(self, client, auth, app, discovery_dir, tmp_path):
        gone = tmp_path / "gone"
        a_source(discovery_dir, gone, [{"id": "x", "name": "X", "kind": "table", "format": "csv", "path": "*.csv"}])
        body = listing(client, auth)
        assert body["sources"][0]["status"] == "failed"
        assert str(gone) not in json.dumps(body)

    def test_a_manifest_that_does_not_parse_is_logged_once(self, client, auth, app, discovery_dir, caplog):
        write_source(discovery_dir, "source.example.broken@1", {"id": "source.example.broken"})
        with caplog.at_level("WARNING"):
            client.get("/api/discovery/catalog", headers=auth)
            client.get("/api/discovery/catalog", headers=auth)
        said = [r.getMessage() for r in caplog.records if "source.example.broken@1" in r.getMessage()]
        assert len(said) == 1 and "is not listed" in said[0]

    def test_the_audit_names_the_folder_in_the_way(self, tmp_path):
        from utk_curio.backend.app.discovery.infrastructure.storage import unreadable_part

        closed = tmp_path / "closed"
        shared = closed / "shared"
        shared.mkdir(parents=True)
        assert unreadable_part(shared, os.getuid(), set()) is None
        os.chmod(closed, 0o600)  # its owner can list it, not pass through it
        try:
            assert unreadable_part(shared, os.getuid(), set()) == closed.resolve()
        finally:
            os.chmod(closed, 0o755)


class TestJobsAlwaysEnd:
    def test_a_worker_that_cannot_start_ends_its_job_and_frees_its_slot(
        self, client, auth, app, storage_source, monkeypatch
    ):
        from utk_curio.backend.app.discovery import service as service_module

        def broken(_user_id):
            raise RuntimeError("the database is gone")

        monkeypatch.setattr(service_module, "_user_by_id", broken)
        # More than one user's download slots, so a leaked slot would refuse.
        for _ in range(3):
            job = finish(client, auth, start(client, auth, "stations"), timeout=5.0)
            assert job["status"] == "failed" and "database is gone" in job["error"]


class TestTheLinkKey:
    def test_workers_making_the_key_at_once_all_get_the_whole_key(self, app, monkeypatch):
        from utk_curio.backend.app.discovery.application import media

        real_fdopen = os.fdopen

        def slow_fdopen(*args, **kwargs):
            # Holds a key's file open, unwritten, the way a busy host might.
            handle = real_fdopen(*args, **kwargs)
            time.sleep(0.05)
            return handle

        monkeypatch.setattr(os, "fdopen", slow_fdopen)
        racers = 8
        barrier = threading.Barrier(racers)
        keys: list[bytes] = []

        def run():
            barrier.wait(timeout=10)
            keys.append(media._link_secret())

        threads = [threading.Thread(target=run) for _ in range(racers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert len(keys) == racers
        assert {len(key) for key in keys} == {32}
        assert len(set(keys)) == 1


class TestDifferentFilesInOneFolder:
    """Case F: a resource per file, whatever each file is."""

    def test_a_geopackage_adds_one_dataset_per_layer(self, client, auth, app, discovery_dir, tmp_path):
        import geopandas as gpd
        from shapely.geometry import Point

        folder = tmp_path / "f" / "city"
        folder.mkdir(parents=True)
        path = folder / "parcels.gpkg"
        gpd.GeoDataFrame({"n": [1]}, geometry=[Point(0, 0)], crs=4326).to_file(path, layer="parcels", driver="GPKG")
        gpd.GeoDataFrame({"n": [2, 3]}, geometry=[Point(1, 1), Point(2, 2)], crs=4326).to_file(
            path, layer="lots", driver="GPKG"
        )
        a_source(discovery_dir, tmp_path / "f", [
            {"id": "parcels", "name": "Parcels", "kind": "table", "format": "gpkg", "path": "city/parcels.gpkg"}
        ])
        dataset = added(client, auth, "parcels")
        assert dataset["format"] == "parquet"
        assert dataset["importedDatasetCount"] == 2

    def test_one_raster_is_a_collection_of_one(self, client, auth, app, discovery_dir, tmp_path):
        import numpy as np
        import rasterio
        from rasterio.transform import from_origin

        folder = tmp_path / "f" / "dem"
        folder.mkdir(parents=True)
        with rasterio.open(
            folder / "dem.tif", "w", driver="GTiff", width=4, height=4, count=1, dtype="uint8",
            crs="EPSG:32616", transform=from_origin(447000.0, 4641000.0, 1.0, 1.0),
        ) as dst:
            dst.write(np.ones((4, 4), dtype=np.uint8), 1)
        a_source(discovery_dir, tmp_path / "f", [
            {"id": "dem", "name": "Elevation", "kind": "rasters", "path": "dem/{tile}.tif", "datasets": "per-file"}
        ])
        assert [r["resourceId"] for r in listing(client, auth)["resources"]] == ["dem/dem/dem.tif"]
        dataset = added(client, auth, "dem/dem/dem.tif")
        assert dataset["format"] == "collection" and dataset["rowCount"] == 1
        assert dataset["collection"]["crs"] == ["EPSG:32616"]


class TestAGeoPackageNotReadWhole:
    """A GeoPackage row whose add leaves a layer out, or fails, says so; one
    added whole is held until each dataset it made is deleted."""

    @staticmethod
    def geopackage_source(discovery_dir, tmp_path, contents: bytes | None = None) -> None:
        """A source whose row ``parcels`` is ``city/parcels.gpkg``: a
        GeoPackage of two layers, ``parcels`` and ``lots``, or *contents*."""
        import geopandas as gpd
        from shapely.geometry import Point

        folder = tmp_path / "f" / "city"
        folder.mkdir(parents=True)
        path = folder / "parcels.gpkg"
        if contents is None:
            gpd.GeoDataFrame({"n": [1]}, geometry=[Point(0, 0)], crs=4326).to_file(
                path, layer="parcels", driver="GPKG"
            )
            gpd.GeoDataFrame({"n": [2, 3]}, geometry=[Point(1, 1), Point(2, 2)], crs=4326).to_file(
                path, layer="lots", driver="GPKG"
            )
        else:
            path.write_bytes(contents)
        a_source(discovery_dir, tmp_path / "f", [
            {"id": "parcels", "name": "Parcels", "kind": "table", "format": "gpkg", "path": "city/parcels.gpkg"}
        ])

    @staticmethod
    def lots_do_not_read(monkeypatch, error: BaseException) -> None:
        """The read of the layer ``lots`` (``geo_open.vector``) raises
        *error*; a read of another layer is made as it was."""
        from utk_curio.sandbox.reads import geo_open

        real_vector = geo_open.vector

        def vector(path, **options):
            if options.get("layer") == "lots":
                raise error
            return real_vector(path, **options)

        monkeypatch.setattr(geo_open, "vector", vector)

    def test_a_layer_that_cannot_be_read_is_named_and_adding_the_row_again_reads_the_file_again(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        """A GeoPackage row whose add leaves out a layer whose read fails,
        here an input or output error, names it in the job's note and
        records neither the file's fingerprint nor its ``contentSha256``,
        but how many layers it left out: the row holds no dataset, and
        adding it again reads the file again, in a job of its own, where a
        row added whole is held (``TestAddingAgain``)."""
        import errno

        monkeypatch.delenv("CURIO_ISOLATION", raising=False)
        self.geopackage_source(discovery_dir, tmp_path)
        self.lots_do_not_read(monkeypatch, OSError(errno.EIO, os.strerror(errno.EIO)))

        first = finish(client, auth, start(client, auth, "parcels"))

        assert first["status"] == "completed", first.get("error")
        assert first["note"] == "the layer lots could not be read and was left out"
        assert first["dataset"]["layersLeftOut"] == ["lots"]
        recorded = first["dataset"]["discoverySource"]
        assert recorded["layersLeftOut"] == 1
        assert "fingerprint" not in recorded and "contentSha256" not in recorded
        rows = listing(client, auth, rescan=1)["resources"]
        assert next(r for r in rows if r["resourceId"] == "parcels").get("alreadyHeldDatasetId") is None
        again = start(client, auth, "parcels")
        assert again.status_code == 202, again.get_data(as_text=True)
        second = finish(client, auth, again)
        assert second["status"] == "completed" and second["alreadyPresent"] is False
        assert second["dataset"]["id"] != first["dataset"]["id"]

    def test_a_geopackage_added_whole_is_held_until_each_dataset_it_made_is_deleted(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        """A GeoPackage row added whole is held, even with one of its two
        layers' datasets deleted: adding it again answers 200 with a dataset
        the first add made that is still there, and starts no job. Once each
        dataset that add made is deleted, each by its own id as the Data
        Catalog drawer's Delete on their card deletes them, adding the row
        again reads the file again, in a job of its own, and makes datasets
        of its own."""
        monkeypatch.delenv("CURIO_ISOLATION", raising=False)
        self.geopackage_source(discovery_dir, tmp_path)

        def catalog_ids() -> set:
            listed = client.get("/api/datasets/catalog", headers=auth)
            assert listed.status_code == 200, listed.get_data(as_text=True)
            return {item["id"] for item in listed.get_json()["items"]}

        before = catalog_ids()
        first = added(client, auth, "parcels")
        made = catalog_ids() - before
        again = start(client, auth, "parcels")

        assert first["importedDatasetCount"] == len(made) == 2
        assert again.status_code == 200, again.get_data(as_text=True)
        assert again.get_json()["alreadyPresent"] is True
        assert again.get_json()["dataset"]["id"] in made

        one, other = sorted(made)
        deleted = client.delete(f"/api/datasets/{one}", headers=auth)
        assert deleted.status_code == 200, deleted.get_data(as_text=True)
        still = start(client, auth, "parcels")
        assert still.status_code == 200, still.get_data(as_text=True)
        assert still.get_json()["alreadyPresent"] is True
        assert still.get_json()["dataset"]["id"] == other

        deleted = client.delete(f"/api/datasets/{other}", headers=auth)
        assert deleted.status_code == 200, deleted.get_data(as_text=True)
        assert catalog_ids() == before
        after = start(client, auth, "parcels")
        assert after.status_code == 202, after.get_data(as_text=True)
        remade = finish(client, auth, after)

        assert remade["status"] == "completed" and remade["alreadyPresent"] is False, remade.get("error")
        assert remade["dataset"]["id"] not in made
        assert len(catalog_ids() - before) == 2

    @pytest.mark.parametrize("failing, words", [
        ("its-layer-runs-out-of-memory", "The layer lots could not be read now: out of memory"),
        ("it-is-no-geopackage", "Could not read the GeoPackage file - it may be corrupt or not a valid .gpkg."),
        ("its-answer-breaks-off", (
            "The sandbox's answer to this read broke off. Check that the sandbox process is running. "
            "Nothing was imported: try again."
        )),
    ])
    def test_a_geopackage_add_that_fails_says_why_in_its_own_words(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch, failing, words
    ):
        """A GeoPackage row whose add fails says why in the words of what
        refused it, which name no class: a read refused 503, a layer that
        ran out of memory; the Data Catalog's refusal of a file that is no
        GeoPackage, whose read is refused 422; and, with isolation on, a
        read whose answer broke off on its way from the sandbox, in words
        that say nothing was imported."""
        from utk_curio.backend.tests._support import sandbox_reads

        self.geopackage_source(discovery_dir, tmp_path, b"no GeoPackage" if failing == "it-is-no-geopackage" else None)
        if failing == "its-answer-breaks-off":
            monkeypatch.setenv("CURIO_ISOLATION", "fork")
            sandbox_reads.answered_here(monkeypatch)
            sandbox_reads.files_sent_break_off(monkeypatch)
        else:
            monkeypatch.delenv("CURIO_ISOLATION", raising=False)
        if failing == "its-layer-runs-out-of-memory":
            self.lots_do_not_read(monkeypatch, MemoryError())

        job = finish(client, auth, start(client, auth, "parcels"))

        assert job["status"] == "failed"
        assert job["error"] == words


class TestTextInCombinedTables:
    def test_a_file_in_another_encoding_is_read_as_an_import_reads_it(self, client, auth, app, discovery_dir, tmp_path):
        """Combining transcodes each file the way a single import does."""
        import pandas as pd

        from utk_curio.backend.app.datasets.infrastructure.text_encoding import to_utf8

        cp1252 = "city,note\nCafé,naïve\nZürich,Öl\n".encode("cp1252")
        expected = pd.read_csv(io.BytesIO(to_utf8(cp1252)[0]))
        root = write_files(tmp_path / "f", {
            "aq/s1/2024-01-01.csv": "city,note\nChicago,loop\n",
            "aq/s2/2024-01-01.csv": cp1252,
        })
        a_source(discovery_dir, root, [
            {"id": "aq", "name": "Readings", "kind": "table", "format": "csv", "path": "aq/{sensor}/{day:date}.csv"}
        ])
        frame = pd.read_parquet(added(client, auth, "aq")["path"])
        assert list(frame["city"]) == ["Chicago"] + list(expected["city"]) == ["Chicago", "Café", "Zürich"]
        assert list(frame["note"])[1:] == list(expected["note"])

    def test_utf8_text_with_a_byte_that_is_not_is_refused(self, client, auth, app, discovery_dir, tmp_path):
        good = "name,v\n" + "São Paulo,1\n" * 3000
        root = write_files(tmp_path / "f", {
            "aq/s1/2024-01-01.csv": good,
            "aq/s2/2024-01-01.csv": good.encode("utf-8") + b"Rio\xff,2\n",
        })
        a_source(discovery_dir, root, [
            {"id": "aq", "name": "Readings", "kind": "table", "format": "csv", "path": "aq/{sensor}/{day:date}.csv"}
        ])
        job = finish(client, auth, start(client, auth, "aq"))
        assert job["status"] == "failed"
        assert "is UTF-8 up to byte" in job["error"]

    def test_a_short_cp1252_file_is_read_in_it(self, client, auth, app, discovery_dir, tmp_path):
        import pandas as pd

        root = write_files(tmp_path / "f", {
            "aq/s1/2024-01-01.csv": "name,v\nCuritiba,1\n",
            "aq/s2/2024-01-01.csv": "name,v\nSão Paulo,2\n".encode("cp1252"),
        })
        a_source(discovery_dir, root, [
            {"id": "aq", "name": "Readings", "kind": "table", "format": "csv", "path": "aq/{sensor}/{day:date}.csv"}
        ])
        frame = pd.read_parquet(added(client, auth, "aq")["path"])
        assert list(frame["name"]) == ["Curitiba", "São Paulo"]


def a_geopackage(path: Path) -> int:
    """Write a one-layer GeoPackage at *path*. Returns its size in bytes."""
    import geopandas as gpd
    from shapely.geometry import Point

    path.parent.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame({"n": [1]}, geometry=[Point(0, 0)], crs=4326).to_file(path, layer="lots", driver="GPKG")
    return path.stat().st_size


def row_of(client, auth, resource_id, source=SOURCE):
    return next(r for r in listing(client, auth, source=source)["resources"] if r["resourceId"] == resource_id)


class TestARowItsAddWouldRefuse:
    """A row whose add would fail at once says so where it is listed, in the
    words the add fails with, and offers no add (#607). The limits are known
    when the folder is scanned: each row carries its files' sizes."""

    GPKG_ROW = "layers/SP/Edificacoes/morphology.gpkg"

    def a_geopackage_source(self, discovery_dir, tmp_path) -> int:
        size = a_geopackage(tmp_path / "f" / "SP" / "Edificacoes" / "morphology.gpkg")
        a_source(discovery_dir, tmp_path / "f", [
            {"id": "layers", "name": "Layers", "kind": "table", "format": "gpkg",
             "path": "SP/{theme}/{file}.gpkg", "datasets": "per-file"}
        ])
        return size

    def test_a_geopackage_over_the_conversion_limit_says_why_in_the_words_its_add_fails_with(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        from utk_curio.backend.app.discovery.application import storage_acquire

        size = self.a_geopackage_source(discovery_dir, tmp_path)
        monkeypatch.setattr(storage_acquire, "MAX_CONVERTED_FILE_BYTES", size - 1)
        row = row_of(client, auth, self.GPKG_ROW)
        assert row["acquirable"] is False
        assert row["unavailableReason"] == (
            f"SP/Edificacoes/morphology.gpkg is {size:,} bytes; the limit here is {size - 1:,}"
        )
        job = finish(client, auth, start(client, auth, self.GPKG_ROW))
        assert job["status"] == "failed"
        assert job["error"] == row["unavailableReason"]

    def test_the_reason_is_the_same_wherever_the_row_is_shown(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        from utk_curio.backend.app.discovery.application import storage_acquire

        size = self.a_geopackage_source(discovery_dir, tmp_path)
        monkeypatch.setattr(storage_acquire, "MAX_CONVERTED_FILE_BYTES", size - 1)
        listed = row_of(client, auth, self.GPKG_ROW)
        searched = client.get("/api/discovery/search?q=morphology", headers=auth).get_json()
        found = next(r for r in searched["resources"] if r["resourceId"] == self.GPKG_ROW)
        detail = client.get(
            f"/api/discovery/sources/{SOURCE}/resources/{quote(self.GPKG_ROW, safe='')}", headers=auth
        ).get_json()
        for row in (found, detail):
            assert row["acquirable"] is False
            assert row["unavailableReason"] == listed["unavailableReason"]

    def test_a_file_at_exactly_the_limit_is_offered_and_adds(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        from utk_curio.backend.app.discovery.application import storage_acquire

        size = self.a_geopackage_source(discovery_dir, tmp_path)
        monkeypatch.setattr(storage_acquire, "MAX_CONVERTED_FILE_BYTES", size)
        row = row_of(client, auth, self.GPKG_ROW)
        assert row["acquirable"] is True and row["unavailableReason"] is None
        # One layer lands as one ordinary Parquet dataset.
        dataset = added(client, auth, self.GPKG_ROW)
        assert dataset["format"] == "parquet"
        assert dataset["discoverySource"]["sourcePath"] == "SP/Edificacoes/morphology.gpkg"

    def test_a_file_over_the_folder_limit_says_why(
        self, client, auth, app, storage_source, storage_folder, monkeypatch
    ):
        from utk_curio.backend.app.discovery.application import storage_acquire

        size = (storage_folder / "stations.csv").stat().st_size
        monkeypatch.setattr(storage_acquire, "MAX_LOCAL_FILE_BYTES", size - 1)
        row = row_of(client, auth, "stations")
        assert row["acquirable"] is False
        assert row["unavailableReason"] == f"stations.csv is {size:,} bytes; the limit here is {size - 1:,}"
        job = finish(client, auth, start(client, auth, "stations"))
        assert job["status"] == "failed" and job["error"] == row["unavailableReason"]

    def test_a_shapefile_without_its_dbf_says_why(self, client, auth, app, discovery_dir, tmp_path):
        parts = shapefile_parts(tmp_path)
        del parts[".dbf"]
        folder = write_files(tmp_path / "f", {f"city/roads{suffix}": data for suffix, data in parts.items()})
        a_source(discovery_dir, folder, [
            {"id": "roads", "name": "Roads", "kind": "table", "format": "shp", "path": "city/roads.shp"}
        ])
        row = row_of(client, auth, "roads")
        assert row["acquirable"] is False
        assert row["unavailableReason"] == "city/roads.shp needs its .dbf beside it"
        job = finish(client, auth, start(client, auth, "roads"))
        assert job["status"] == "failed" and job["error"] == row["unavailableReason"]

    def test_a_shapefile_is_bounded_file_by_file_not_by_its_parts_together(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        """The add copies the .shp and each part under the limit one at a
        time, so parts that together pass the limit do not refuse the row."""
        from utk_curio.backend.app.discovery.application import storage_acquire

        parts = shapefile_parts(tmp_path)
        bound = max(len(data) for data in parts.values())
        assert sum(len(data) for data in parts.values()) > bound
        folder = write_files(tmp_path / "f", {f"city/roads{suffix}": data for suffix, data in parts.items()})
        a_source(discovery_dir, folder, [
            {"id": "roads", "name": "Roads", "kind": "table", "format": "shp", "path": "city/roads.shp"}
        ])
        monkeypatch.setattr(storage_acquire, "MAX_LOCAL_FILE_BYTES", bound)
        row = row_of(client, auth, "roads")
        assert row["acquirable"] is True and row["unavailableReason"] is None
        assert added(client, auth, "roads")["format"] == "parquet"

    def test_a_shapefile_part_over_the_limit_says_why(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        from utk_curio.backend.app.discovery.application import storage_acquire

        parts = shapefile_parts(tmp_path)
        bound = len(parts[".shp"])
        parts[".dbf"] = parts[".dbf"] + b"\x00" * (bound + 1)
        folder = write_files(tmp_path / "f", {f"city/roads{suffix}": data for suffix, data in parts.items()})
        a_source(discovery_dir, folder, [
            {"id": "roads", "name": "Roads", "kind": "table", "format": "shp", "path": "city/roads.shp"}
        ])
        monkeypatch.setattr(storage_acquire, "MAX_LOCAL_FILE_BYTES", bound)
        row = row_of(client, auth, "roads")
        assert row["acquirable"] is False
        assert row["unavailableReason"] == (
            f"city/roads.dbf is {len(parts['.dbf']):,} bytes; the limit here is {bound:,}"
        )
        job = finish(client, auth, start(client, auth, "roads"))
        assert job["status"] == "failed" and job["error"] == row["unavailableReason"]

    def test_geopackages_declared_as_one_table_say_why_and_still_add_one_by_one(
        self, client, auth, app, discovery_dir, tmp_path
    ):
        for name in ("a", "b"):
            a_geopackage(tmp_path / "f" / "layers" / f"{name}.gpkg")
        a_source(discovery_dir, tmp_path / "f", [
            {"id": "layers", "name": "Layers", "kind": "table", "format": "gpkg", "path": "layers/{name}.gpkg"}
        ])
        row = row_of(client, auth, "layers")
        assert row["acquirable"] is False
        assert row["unavailableReason"] == (
            "Layers: gpkg files hold layers of their own and are added one at a time; "
            "declare the resource with datasets: per-file"
        )
        job = finish(client, auth, start(client, auth, "layers"))
        assert job["status"] == "failed" and job["error"] == row["unavailableReason"]
        # Picked under Files, one of them is one file, which adds.
        part = added(client, auth, "layers", files=["layers/a.gpkg"])
        assert part["format"] == "parquet"
        assert part["discoverySource"]["sourcePath"] == "layers/a.gpkg"

    def test_files_over_the_combined_limit_say_why_and_still_add_in_part(
        self, client, auth, app, storage_source, storage_folder, monkeypatch
    ):
        from utk_curio.backend.app.discovery.application import combine_tables

        total = sum(p.stat().st_size for p in (storage_folder / "aq").rglob("*.csv"))
        monkeypatch.setattr(combine_tables, "MAX_COMBINED_LOCAL_BYTES", total - 1)
        row = row_of(client, auth, "readings")
        assert row["acquirable"] is False
        assert row["unavailableReason"] == (
            f"these files total {total:,} bytes; one combined table is limited to {total - 1:,}"
        )
        job = finish(client, auth, start(client, auth, "readings"))
        assert job["status"] == "failed" and job["error"] == row["unavailableReason"]
        part = added(client, auth, "readings", files=["aq/sensor_A/2024-01-01.csv"])
        assert part["rowCount"] == 1

