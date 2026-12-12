"""An Area on a remote GeoParquet file (#608): a Direct URL link or a bucket
row that points at one reads only the row groups that meet the Area.

The files are made up, written by ``remote_parquet_fixture.py``, and the
recorded corpus serves them one byte range at a time. No test opens a socket.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import pytest

from utk_curio.backend.app.discovery.domain import manifest as M
from utk_curio.backend.app.discovery.infrastructure.remote_parquet import RemoteParquet
from utk_curio.backend.tests.test_discovery import remote_parquet_fixture as F
from utk_curio.backend.tests.test_discovery.conftest import FIXTURES, a_manifest, write_source
from utk_curio.backend.tests.test_discovery.test_acquire import acquire, wait_for

DIRECT = "source.curio.direct-url@1"
AREA = {"box": F.TEST_BOX}
#: The box as a dataset made for it is named.
PLACE = "-87.6400, 41.8700 to -87.6200, 41.8900"

AREA_DECLARATION = {
    "id": "area", "type": "area", "label": "Area", "accepts": ["box"],
    "description": "Keep only the rows inside a box.",
}


@pytest.fixture()
def auth(user_and_token):
    _user, token = user_and_token
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def calls(monkeypatch):
    """Every request the backend sends, answered by the recorded corpus."""
    from utk_curio.backend.app.discovery.infrastructure import transport

    monkeypatch.setenv(transport.ENV_FIXTURES, str(FIXTURES))
    monkeypatch.setenv("CURIO_TESTING", "1")
    shared = transport.FixtureDiscoveryTransport(FIXTURES)
    monkeypatch.setattr(transport, "build_transport", lambda **_: shared)
    return shared.calls


@pytest.fixture()
def live(app, shipped_root, calls):
    return calls


def _link(name: str) -> str:
    return f"{F.PORTAL}/{name}"


def _add(client, auth, source: str, resource: str, **body) -> dict:
    res = acquire(client, auth, source, resource, **body)
    assert res.status_code == 202, res.get_data(as_text=True)
    return wait_for(client, auth, res.get_json()["jobId"], timeout=60)


def _ranges(calls: list[str], url: str) -> list[str]:
    """The ranges asked of *url*, in order."""
    return [call.split(" ", 1)[1] for call in calls if call.startswith(f"{url} bytes=")]


def _file(local: str) -> Path:
    return F.ROOT / "files" / local


def _reads(local: str) -> tuple[list[str], list[str]]:
    """What the reader asks of a file once it knows its size: its tail and
    footer, and the span of each of its row groups."""
    from utk_curio.backend.app.discovery.infrastructure import parquet_area

    path = _file(local)
    files = F._LocalFiles(path)
    remote = RemoteParquet(files, "x", path.stat().st_size, max_footer_bytes=1 << 20)
    parquet_area.read_footer(remote, account=None)
    groups = [remote.row_group_span(g).header for g in range(len(remote.footer["groups"]))]
    return [f"bytes={first}-{last}" for first, last in files.asked], groups


# ── a Direct URL link ──────────────────────────────────────────────────────


class TestALink:
    def test_a_parquet_link_takes_an_area_and_another_link_does_not(self, client, auth, live):
        source = client.get(f"/api/discovery/sources/{DIRECT}", headers=auth).get_json()
        assert [p["id"] for p in source["parameters"]] == ["area"], "#608: the link form draws this Area"

        def asks(link: str) -> list[str]:
            res = client.get(
                f"/api/discovery/sources/{DIRECT}/resources/{quote(link, safe='')}", headers=auth
            )
            assert res.status_code == 200, res.get_data(as_text=True)
            return [p["id"] for p in res.get_json()["parameters"]]

        assert asks(_link("blocks.parquet")) == ["area"]
        assert asks(_link("crimes.csv")) == []

    def test_it_keeps_the_rows_that_meet_the_area(self, client, auth, live):
        import geopandas as gpd
        import pyarrow.parquet as pq

        job = _add(client, auth, DIRECT, _link("blocks.parquet"), parameters={"area": AREA})
        assert job["status"] == "completed", job
        dataset = job["dataset"]
        assert dataset["format"] == "parquet"
        assert dataset["title"] == f"blocks.parquet, {PLACE}"
        frame = gpd.read_parquet(dataset["path"])
        assert sorted(frame["id"]) == F.INSIDE_BLOCKS
        assert dataset["featureCount"] == dataset["rowCount"] == len(F.INSIDE_BLOCKS)
        # Every column of the file, its box column too (which geopandas does not show).
        assert pq.read_schema(dataset["path"]).names == ["id", "name", "floors", "notes", "geometry", "bbox"]
        geo = json.loads(pq.read_metadata(dataset["path"]).metadata[b"geo"])
        west, south, east, north = geo["columns"]["geometry"]["bbox"]
        assert F.TEST_BOX[0] <= west < east <= F.TEST_BOX[2]
        assert F.TEST_BOX[1] <= south < north <= F.TEST_BOX[3]
        provenance = dataset["discoverySource"]
        assert provenance["parameters"] == {"area": AREA} and provenance["parametersHash"]

    def test_it_reads_only_the_row_groups_that_meet_the_area(self, client, auth, live):
        """#608: the file is asked for its size, its footer, and row groups 0
        and 1, the two whose box meets the area; never for groups 2 to 4."""
        job = _add(client, auth, DIRECT, _link("blocks.parquet"), parameters={"area": AREA})
        assert job["status"] == "completed", job
        footer, groups = _reads("blocks.parquet")
        assert _ranges(live, _link("blocks.parquet")) == ["bytes=0-0", *footer, groups[0], groups[1]]
        assert _link("blocks.parquet") not in live, "the whole file was downloaded"

    def test_the_same_link_and_area_again_asks_nothing_and_no_area_is_another_dataset(
        self, client, auth, live
    ):
        import pandas as pd

        first = _add(client, auth, DIRECT, _link("blocks.parquet"), parameters={"area": AREA})["dataset"]
        live.clear()
        again = acquire(client, auth, DIRECT, _link("blocks.parquet"), parameters={"area": AREA})
        assert again.status_code == 200, again.get_data(as_text=True)
        assert again.get_json()["dataset"]["id"] == first["id"]
        assert live == []
        whole = _add(client, auth, DIRECT, _link("blocks.parquet"), title="blocks.parquet")
        assert whole["status"] == "completed", whole
        assert whole["dataset"]["id"] != first["id"]
        assert len(pd.read_parquet(whole["dataset"]["path"])) == len(F.BLOCKS)

    def test_an_area_on_a_link_that_is_not_parquet_is_refused(self, client, auth, live):
        job = _add(client, auth, DIRECT, _link("crimes.csv"), parameters={"area": AREA})
        assert job["status"] == "failed"
        assert "GeoParquet" in job["error"], job["error"]
        assert not any(call.startswith(_link("crimes.csv")) for call in live), "the file was asked for"

    def test_a_server_that_does_not_send_parts_of_a_file_says_so(self, client, auth, live):
        job = _add(client, auth, DIRECT, _link(F.NO_RANGES), parameters={"area": AREA})
        assert job["status"] == "failed"
        assert "does not send parts of a file" in job["error"], job["error"]
        assert "without an Area" in job["error"]

    def test_a_file_with_no_box_column_is_read_and_kept_by_its_geometry(self, client, auth, live):
        import geopandas as gpd

        job = _add(client, auth, DIRECT, _link("plain.parquet"), parameters={"area": AREA})
        assert job["status"] == "completed", job
        assert sorted(gpd.read_parquet(job["dataset"]["path"])["id"]) == F.INSIDE_PLAIN
        _footer, groups = _reads("plain.parquet")
        assert _ranges(live, _link("plain.parquet"))[-3:] == groups, "every row group is read"

    def test_a_file_in_another_crs_is_read_in_it(self, client, auth, live):
        import geopandas as gpd

        job = _add(client, auth, DIRECT, _link("projected.parquet"), parameters={"area": AREA})
        assert job["status"] == "completed", job
        frame = gpd.read_parquet(job["dataset"]["path"])
        assert sorted(frame["id"]) == F.INSIDE_PROJECTED
        assert frame.crs.to_epsg() == 3857
        footer, groups = _reads("projected.parquet")
        assert _ranges(live, _link("projected.parquet")) == ["bytes=0-0", *footer, groups[0]]

    def test_a_parquet_file_with_no_geometry_is_refused(self, client, auth, live):
        job = _add(client, auth, DIRECT, _link("table.parquet"), parameters={"area": AREA})
        assert job["status"] == "failed"
        assert "not a GeoParquet file" in job["error"], job["error"]

    def test_an_area_with_nothing_in_it_says_so(self, client, auth, live):
        job = _add(client, auth, DIRECT, _link("blocks.parquet"),
                   parameters={"area": {"box": [0.0, 0.0, 0.1, 0.1]}})
        assert job["status"] == "failed"
        assert "has nothing in" in job["error"], job["error"]
        footer, _groups = _reads("blocks.parquet")
        assert _ranges(live, _link("blocks.parquet")) == ["bytes=0-0", *footer]


@pytest.fixture()
def small_links(app, discovery_dir, calls):
    """A link source whose download limit is under blocks.parquet's size, and
    over what its two row groups in the area and its footer take."""
    write_source(discovery_dir, "source.example.small-links@1", a_manifest(
        id="source.example.small-links", name="Small links",
        provider={"type": "direct", "baseUrl": ""},
        capabilities={"search": False, "formats": ["parquet"], "maxDownloadBytes": 100_000},
        parameters=[AREA_DECLARATION],
    ))
    return calls


class TestTheLimit:
    def test_an_area_needing_more_than_the_limit_is_refused_before_any_row_group(
        self, client, auth, small_links
    ):
        job = _add(client, auth, "source.example.small-links@1", _link("blocks.parquet"),
                   parameters={"area": AREA})
        assert job["status"] == "failed"
        assert "draw a smaller area" in job["error"], job["error"]
        footer, _groups = _reads("blocks.parquet")
        assert _ranges(small_links, _link("blocks.parquet")) == ["bytes=0-0", *footer]


# ── the reads of the bytes fetched ─────────────────────────────────────────


def _remote(local: str) -> RemoteParquet:
    path = _file(local)
    return RemoteParquet(F._LocalFiles(path), local, path.stat().st_size, max_footer_bytes=1 << 20)


class TestTheReads:
    def test_a_row_group_whose_bytes_were_not_fetched_is_refused_in_the_readers_words(self, tmp_path):
        """The rows of an area are read from the bytes fetched alone: a row
        group the reader needs bytes of that were not fetched is refused in
        its words, and nothing is asked again."""
        from utk_curio.backend.app.discovery.domain.errors import ProviderError
        from utk_curio.backend.app.discovery.infrastructure import parquet_area

        remote = _remote("blocks.parquet")
        parquet_area.read_footer(remote, account=None)
        start, stop = remote.footer["groups"][0]["span"]
        assert stop <= remote.tail_start, "the footer's bytes hold row group 0"
        remote.footer["groups"][0]["span"] = [start + 1, stop]
        asked = len(remote.transport.asked)
        part = parquet_area.Part(remote=remote, groups=(0,), box=tuple(F.TEST_BOX))
        with pytest.raises(ProviderError, match=r"^the Parquet reader asked for bytes \d+-\d+, which were not fetched$"):
            parquet_area.write([part], tmp_path / "rows.parquet", account=None)
        assert remote.transport.asked[asked:] == [(start + 1, stop - 1)], "the row group was asked for again"
        assert not (tmp_path / "rows.parquet").exists()

    def test_files_of_one_area_that_disagree_on_their_columns_are_refused(self, tmp_path):
        from utk_curio.backend.app.discovery.domain.errors import ProviderError
        from utk_curio.backend.app.discovery.infrastructure import parquet_area

        parts = parquet_area.plan(
            [_remote("blocks.parquet"), _remote("plain.parquet")], F.TEST_BOX, bound=1 << 30, what="blocks",
            account=None,
        )
        with pytest.raises(ProviderError, match="^the files read for this area disagree on their columns$"):
            parquet_area.write(parts, tmp_path / "rows.parquet", account=None)
        assert not (tmp_path / "rows.parquet").exists()

    def test_a_footer_that_does_not_read_is_refused_naming_the_file(self, tmp_path):
        """A file that ends as a Parquet file does, with a footer pyarrow
        cannot read, is refused in the read's words, naming the file."""
        import struct

        from utk_curio.backend.app.discovery.domain.errors import ProviderError
        from utk_curio.backend.app.discovery.infrastructure import parquet_area

        broken = tmp_path / "broken.parquet"
        broken.write_bytes(b"PAR1" + b"not a footer" * 4 + struct.pack("<I", 48) + b"PAR1")
        remote = RemoteParquet(F._LocalFiles(broken), "https://portal.test/broken.parquet", broken.stat().st_size,
                               max_footer_bytes=1 << 20)
        with pytest.raises(ProviderError, match=r"^broken\.parquet: its footer could not be read \("):
            parquet_area.read_footer(remote, account=None)
        assert remote.footer is None

    @pytest.mark.parametrize("geo", [
        pytest.param({"primary_column": "geometry", "columns": [{"encoding": "WKB"}]}, id="columns-a-list"),
        pytest.param(
            {"primary_column": ["geometry"], "columns": {"geometry": {"encoding": "WKB"}}},
            id="primary-column-a-list",
        ),
        pytest.param({"primary_column": "geometry", "columns": {"geometry": "WKB"}}, id="its-column-a-string"),
        pytest.param(
            {"primary_column": "geometry", "columns": {"geometry": {"encoding": "WKB", "covering": ["bbox"]}}},
            id="its-covering-a-list",
        ),
    ])
    def test_a_file_whose_geo_metadata_has_another_shape_is_refused_naming_it(self, tmp_path, geo):
        """A file whose footer's ``geo`` metadata gives a part Curio reads
        another shape than GeoParquet does, its ``columns`` or its geometry
        column's entry or that entry's ``covering`` not an object, or its
        ``primary_column`` not a string, is read as a file with no such
        metadata: an area on it is refused in words that name the file."""
        import pyarrow as pa
        import pyarrow.parquet as pq
        import shapely

        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError
        from utk_curio.backend.app.discovery.infrastructure import parquet_area

        path = tmp_path / "shaped.parquet"
        table = pa.table({"name": ["one"], "geometry": [shapely.to_wkb(shapely.Point(-87.63, 41.88))]})
        pq.write_table(table.replace_schema_metadata({b"geo": json.dumps(geo).encode("utf-8")}), path)
        remote = RemoteParquet(F._LocalFiles(path), "https://portal.test/shaped.parquet", path.stat().st_size,
                               max_footer_bytes=1 << 20)

        with pytest.raises(UnsupportedFormatError) as refused:
            parquet_area.plan([remote], F.TEST_BOX, bound=1 << 30, what="shaped", account=None)

        assert str(refused.value) == (
            "shaped.parquet is not a GeoParquet file: it has no geometry to place an area on; "
            "download it without an Area"
        )

    @pytest.mark.parametrize("boxes", [False, True], ids=["no-box-columns", "box-columns"])
    def test_a_file_whose_geo_metadata_names_a_primary_column_it_lacks_is_refused_naming_it(self, tmp_path, boxes):
        """A file whose footer's ``geo`` metadata names a ``primary_column``
        the file does not hold is read as a file with no such metadata: an
        area on it is refused in words that name the file, and no file is
        written, with box columns or without. Without them its rows would be
        kept by that column's geometries; with them the file written would
        name a geometry column it does not hold."""
        import pyarrow as pa
        import pyarrow.parquet as pq
        import shapely

        from utk_curio.backend.app.discovery.domain.errors import UnsupportedFormatError
        from utk_curio.backend.app.discovery.infrastructure import parquet_area

        column = {"encoding": "WKB"}
        columns = {"name": ["one"], "geometry": [shapely.to_wkb(shapely.Point(-87.63, 41.88))]}
        if boxes:
            column["covering"] = {"bbox": {key: ["bbox", key] for key in ("xmin", "ymin", "xmax", "ymax")}}
            columns["bbox"] = [{"xmin": -87.63, "ymin": 41.88, "xmax": -87.63, "ymax": 41.88}]
        geo = {"version": "1.1.0", "primary_column": "geom", "columns": {"geom": column}}
        path = tmp_path / "unnamed.parquet"
        pq.write_table(pa.table(columns).replace_schema_metadata({b"geo": json.dumps(geo).encode("utf-8")}), path)
        remote = RemoteParquet(F._LocalFiles(path), "https://portal.test/unnamed.parquet", path.stat().st_size,
                               max_footer_bytes=1 << 20)

        with pytest.raises(UnsupportedFormatError) as refused:
            parts = parquet_area.plan([remote], F.TEST_BOX, bound=1 << 30, what="unnamed", account=None)
            parquet_area.write(parts, tmp_path / "rows.parquet", account=None)

        assert str(refused.value) == (
            "unnamed.parquet is not a GeoParquet file: it has no geometry to place an area on; "
            "download it without an Area"
        )
        assert not (tmp_path / "rows.parquet").exists()

    def test_a_footer_read_that_cannot_be_made_now_says_so(self, monkeypatch):
        """A read inbox folder the backend cannot make now is refused as a
        read that cannot be made now, 503, since it says nothing of the
        file."""
        import errno

        from utk_curio.backend.app import reads
        from utk_curio.backend.app.discovery.infrastructure import parquet_area
        from utk_curio.sandbox.reads import ReadRefused

        def full():
            raise OSError(errno.ENOSPC, "No space left on device")

        monkeypatch.setattr(reads, "inbox_folder", full)
        remote = _remote("blocks.parquet")
        with pytest.raises(ReadRefused) as refused:
            parquet_area.read_footer(remote, account=None)
        assert (refused.value.status, refused.value.code) == (503, "runner-unavailable")
        assert str(refused.value) == "Could not make a folder for this read: No space left on device"


# ── a bucket row ───────────────────────────────────────────────────────────

BUCKET_SOURCE = "source.example.parquet-bucket@1"

#: Under blocks/loop.parquet's size, and over what an add of the area reads.
BUCKET_LIMIT = 200_000


@pytest.fixture()
def bucket(app, discovery_dir, calls):
    from utk_curio.backend.app.discovery.application import scan

    scan.listings.reset()
    write_source(discovery_dir, BUCKET_SOURCE, {
        "id": "source.example.parquet-bucket", "name": "Parquet bucket", "version": "1.0.0",
        "compatibility": {"major": 1}, "description": "GeoParquet files.", "publisher": "Example",
        "provider": {"type": "s3", "baseUrl": F.BUCKET, "options": {}},
        "auth": {"mode": "public"},
        "capabilities": {"maxDownloadBytes": BUCKET_LIMIT},
        "parameters": [AREA_DECLARATION],
        "resources": [
            {"id": "blocks", "name": "Blocks", "kind": "table", "format": "parquet",
             "path": "blocks/loop.parquet"},
            {"id": "parts", "name": "Parts", "kind": "table", "format": "parquet",
             "path": "parts/{part}.parquet"},
        ],
    })
    yield calls
    scan.listings.reset()


def _rows(client, auth) -> dict[str, dict]:
    import time

    for _ in range(100):
        body = client.get(f"/api/discovery/sources/{BUCKET_SOURCE}/search", headers=auth).get_json()
        assert "sources" in body, body
        if body["sources"][0]["status"] != "scanning":
            assert body["sources"][0]["status"] == "ok", body["sources"]
            return {row["resourceId"]: row for row in body["resources"]}
        time.sleep(0.05)
    raise AssertionError("the scan never finished")


class TestABucketRow:
    def test_a_parquet_row_takes_an_area(self, client, auth, bucket):
        rows = _rows(client, auth)
        assert [p["id"] for p in rows["blocks"]["parameters"]] == ["area"]
        assert [p["id"] for p in rows["parts"]["parameters"]] == ["area"]

    def test_a_row_over_the_limit_stays_addable_for_an_area_and_is_refused_whole(self, client, auth, bucket):
        assert _file("blocks.parquet").stat().st_size > BUCKET_LIMIT
        row = _rows(client, auth)["blocks"]
        assert row["acquirable"] is True and not row.get("unavailableReason"), row
        whole = _add(client, auth, BUCKET_SOURCE, "blocks")
        assert whole["status"] == "failed"
        assert "the limit here is" in whole["error"], whole["error"]

    def test_an_area_reads_only_the_row_groups_that_meet_it(self, client, auth, bucket):
        import geopandas as gpd

        _rows(client, auth)
        job = _add(client, auth, BUCKET_SOURCE, "blocks", parameters={"area": AREA})
        assert job["status"] == "completed", job
        dataset = job["dataset"]
        assert sorted(gpd.read_parquet(dataset["path"])["id"]) == F.INSIDE_BLOCKS
        assert dataset["featureCount"] == len(F.INSIDE_BLOCKS)
        assert dataset["discoverySource"]["parameters"] == {"area": AREA}
        footer, groups = _reads("blocks.parquet")
        # The listing gave the file's size: it is never probed.
        assert _ranges(bucket, f"{F.BUCKET}/blocks/loop.parquet") == [*footer, groups[0], groups[1]]

    def test_the_same_row_and_area_again_asks_nothing(self, client, auth, bucket):
        _rows(client, auth)
        first = _add(client, auth, BUCKET_SOURCE, "blocks", parameters={"area": AREA})["dataset"]
        bucket.clear()
        again = acquire(client, auth, BUCKET_SOURCE, "blocks", parameters={"area": AREA})
        assert again.status_code == 200, again.get_data(as_text=True)
        assert again.get_json()["dataset"]["id"] == first["id"]
        assert bucket == []

    def test_several_files_are_read_for_the_area_and_combined_as_geoparquet_with_their_fields(
        self, client, auth, bucket
    ):
        import geopandas as gpd

        _rows(client, auth)
        job = _add(client, auth, BUCKET_SOURCE, "parts", parameters={"area": AREA})
        assert job["status"] == "completed", job
        frame = gpd.read_parquet(job["dataset"]["path"])
        assert sorted(frame["id"]) == sorted(F.INSIDE_BLOCKS + F.INSIDE_PLAIN)
        assert job["dataset"]["featureCount"] == len(F.INSIDE_BLOCKS + F.INSIDE_PLAIN)
        assert dict(zip(frame["id"], frame["part"])) == {
            **{i: "a" for i in F.INSIDE_BLOCKS}, **{i: "b" for i in F.INSIDE_PLAIN},
        }
        assert frame.crs.equals("OGC:CRS84", ignore_axis_order=True)
        assert set(frame.geometry.geom_type) == {"Polygon"}
        west, south, east, north = frame.total_bounds
        assert F.TEST_BOX[0] <= west < east <= F.TEST_BOX[2]
        assert F.TEST_BOX[1] <= south < north <= F.TEST_BOX[3]


# ── the manifest ───────────────────────────────────────────────────────────


def test_a_link_or_bucket_source_may_declare_an_area_and_a_folder_may_not(tmp_path):
    """#608: the Direct URL, S3 and Hugging Face providers read an area; a
    folder's files are read whole."""
    resources = [{"id": "blocks", "name": "Blocks", "kind": "table", "format": "parquet",
                  "path": "blocks/{part}.parquet"}]
    common = {"id": "source.example.x", "name": "X", "version": "1.0.0", "compatibility": {"major": 1},
              "description": "X.", "publisher": "X", "auth": {"mode": "public"},
              "parameters": [AREA_DECLARATION]}
    link = a_manifest(provider={"type": "direct", "baseUrl": ""}, parameters=[AREA_DECLARATION],
                      capabilities={"search": False, "formats": ["parquet"]})
    s3 = {**common, "provider": {"type": "s3", "baseUrl": F.BUCKET, "options": {}}, "resources": resources}
    hf = {**common, "provider": {"type": "huggingface", "baseUrl": "https://huggingface.co",
                                 "options": {"repo": "example/blocks"}}, "resources": resources}
    for raw in (link, s3, hf):
        manifest = M._parse_manifest(raw, where="manifest.json")
        assert [p.id for p in manifest.parameters] == ["area"]
    folder = {**common, "provider": {"type": "folder", "root": str(tmp_path)}, "resources": resources}
    with pytest.raises(M.ManifestError, match="reads no parameter named area"):
        M._parse_manifest(folder, where="manifest.json")


def test_the_corpus_is_written_from_its_module():
    """The ranges, the listings and their entries are what
    ``remote_parquet_fixture.py`` writes from the GeoParquet files committed."""
    index = json.loads(F.INDEX.read_text(encoding="utf-8"))
    for key, (name, body, entry) in F.documents().items():
        assert index.get(key) == entry, key
        assert (F.ROOT / name).read_bytes() == body, name
