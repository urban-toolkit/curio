"""The reads of a Discovery job (``runner.DISCOVERY_READS``): each has a node
run's memory budget, and together with the other reads adds make they take
at most every read slot but one, so a view's read is served while they run.
With isolation on, each is made in a child of its own, what it makes with
isolation off, and the backend's process parses none of the files it reads.

The first two tests need no zygote; the others take a sandbox whose isolation
is on (``read_children`` in conftest.py).
"""
from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest

#: Every kind of read a Discovery job asks the sandbox for.
DISCOVERY_KINDS = (
    "discovery.area", "discovery.combine", "discovery.gtfs", "discovery.json_lines", "discovery.metadata",
    "discovery.osm_layer", "discovery.parquet_footer", "discovery.parquet_rows",
)


def test_every_discovery_read_has_a_node_runs_budget():
    """Each kind of read a Discovery job makes, every kind named
    ``discovery.``, runs with a node run's limits, its memory budget
    ``--exec-memory-mb``, as ``json.wrapper`` does, while a view's read keeps
    the budget of a read (``runner.READ_MEMORY_MB``)."""
    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.reads.kinds import KINDS

    config = SimpleNamespace(limits={"memory_mb": 8192, "cpu_seconds": 600, "nproc": 256})

    assert sorted(kind for kind in KINDS if kind.startswith("discovery.")) == list(DISCOVERY_KINDS)
    assert {kind: runner.read_limits(config, kind) for kind in DISCOVERY_KINDS} == {
        kind: config.limits for kind in DISCOVERY_KINDS
    }
    assert runner.read_limits(config, "geo.preview") == {**config.limits, "memory_mb": runner.READ_MEMORY_MB}


def test_duckdb_takes_half_a_discovery_reads_budget_up_to_a_gigabyte():
    """DuckDB's memory in a read of a Discovery job's files is half the
    read's budget, a node run's (``CURIO_EXEC_MEMORY_MB``), at most 1024 MB
    and at least 32 MB, and 1024 MB where no budget is set."""
    from utk_curio.sandbox.reads import combine

    budgets = ("256", "4096", "40", "")

    assert (combine.DUCKDB_MEMORY_MB, combine.DUCKDB_MEMORY_FLOOR_MB) == (1024, 32)
    assert [combine.duckdb_memory_mb({"CURIO_EXEC_MEMORY_MB": mb}) for mb in budgets] == [128, 1024, 32, 1024]


def test_a_views_read_is_served_while_discovery_reads_hold_the_slots_they_may_take(read_children, monkeypatch):
    """With two read slots, a Discovery job's reads take at most one of them
    however many there are: a raster's ``/raster`` is served while two reads
    of an area's box (``discovery.area``), each held before its child
    starts, wait."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner, supervisor
    from utk_curio.sandbox.tests.test_confined_reads import _cells_tif, _raster, _stored

    config = read_children.config
    two_slots = runner.IsolationConfig(
        socket_path=config.socket_path, limits=config.limits, wall_timeout=config.wall_timeout,
        exec_uid=config.exec_uid, parallelism=config.parallelism, read_parallelism=2,
    )
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, two_slots))
    art_id = _stored(_cells_tif(read_children.folder / "cells.tif"))
    entered, release = threading.Semaphore(0), threading.Event()
    real_run = supervisor.ZygoteClient.run

    def run(self, request, *args, **kwargs):
        if (request.get("read") or {}).get("kind") == "discovery.area":
            entered.release()
            release.wait(60)
        return real_run(self, request, *args, **kwargs)

    monkeypatch.setattr(supervisor.ZygoteClient, "run", run)
    answers = {}

    def area(index):
        response = api.app.test_client().post("/read", json={
            "kind": "discovery.area", "files": [],
            "options": {"crs": "EPSG:3857", "area": [-87.64, 41.87, -87.62, 41.89]},
        })
        try:
            answers[f"area {index}"] = response.status_code
        finally:
            response.close()

    def view():
        answers["view"] = _raster(art_id)[0]

    areas = [threading.Thread(target=area, args=(index,), daemon=True) for index in range(2)]
    viewing = threading.Thread(target=view, daemon=True)
    try:
        for thread in areas:
            thread.start()
        assert entered.acquire(timeout=60), "no read of a Discovery job reached its child"
        # The second, where the slots let it start.
        second_started = entered.acquire(timeout=2)
        viewing.start()
        viewing.join(timeout=30)
        served_while_held = answers.get("view")
    finally:
        release.set()
        for thread in (*areas, viewing):
            if thread.ident is not None:
                thread.join(timeout=60)

    assert served_while_held == 200, f"the view was not served while the Discovery reads waited: {answers}"
    assert not second_started, "both reads of a Discovery job took one of the two read slots"
    assert (answers.get("area 0"), answers.get("area 1")) == (200, 200), answers


def _made_with_isolation_off(monkeypatch, make):
    """What *make* returns with the backend's and the sandbox's isolation
    off, made in this process."""
    from utk_curio.sandbox.app import api

    with monkeypatch.context() as off:
        off.setenv("CURIO_ISOLATION", "off")
        off.setattr(api, "_isolation_state", False)
        return make()


def test_an_openstreetmap_layer_is_parsed_in_a_readers_process(read_children, monkeypatch):
    """With isolation on, the GeoJSON a Discovery add keeps of an
    OpenStreetMap layer Autark's loader wrote is made in one child, the
    bytes it makes with isolation off: this process parses none of the
    layer."""
    from utk_curio.backend.app.discovery.application.service_acquire import layer_geojson
    from utk_curio.sandbox.tests.test_confined_reads import _parses_of, _the_backend_asks_this_sandbox

    collection = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"osm_id": index, "highway": "primary", "maxspeed": "45 mph"},
        "geometry": {"type": "LineString", "coordinates": [[-9754000.0 - index, 5113000.0], [-9755000.0, 5114000.0]]},
    } for index in range(100)]}
    folder = read_children.folder / "discovery"
    folder.mkdir()
    path = folder / "roads.geojson"
    path.write_text(json.dumps(collection), encoding="utf-8")
    layer = SimpleNamespace(layer="roads", path=path, features=100)

    def kept():
        return layer_geojson(layer, in_wgs84=False, what="OpenStreetMap", account=None)

    made_here = _made_with_isolation_off(monkeypatch, kept)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = _the_backend_asks_this_sandbox(monkeypatch)
    parsed = _parses_of(collection, monkeypatch)

    made = kept()

    assert parsed == [], "this process parsed the layer"
    assert made == made_here
    assert json.loads(made)["features"][0]["properties"]["maxspeed"] == 72.42
    assert asked == ["discovery.osm_layer"], f"the backend asked the sandbox for {asked}"
    assert read_children.reads() == ["discovery.osm_layer"], "no child made the layer's GeoJSON"


def _calls_of(module, name, monkeypatch):
    """The calls this process makes from now on of the function *name* of
    *module*, in a list that grows as it makes one."""
    real = getattr(module, name)
    calls = []

    def called(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, called)
    return calls


def test_a_gtfs_feeds_tables_are_converted_in_readers_processes(read_children, monkeypatch):
    """With isolation on, each table of a GTFS feed is converted in a child
    of its own, into the layers made with isolation off: this process
    converts none of them."""
    from utk_curio.backend.app.discovery.application import gtfs
    from utk_curio.sandbox.reads import gtfs as gtfs_read
    from utk_curio.sandbox.tests.test_confined_reads import _the_backend_asks_this_sandbox

    feed = read_children.folder / "feed"
    feed.mkdir()
    tables = {
        "stops": feed / "stops.txt",
        "routes": feed / "routes.txt",
    }
    tables["stops"].write_text("stop_id,stop_lat,stop_lon\n0042,41.885737,-87.630886\n0100,,\n", encoding="utf-8")
    tables["routes"].write_text("route_id,route_type\n007,3\n", encoding="utf-8")

    def converted(name):
        work = read_children.folder / name
        work.mkdir()
        return [
            (layer.name, layer.rows, layer.geometry, layer.path.read_bytes())
            for layer in gtfs.convert(tables, work, account=None)
        ]

    made_here = _made_with_isolation_off(monkeypatch, lambda: converted("off"))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = _the_backend_asks_this_sandbox(monkeypatch)
    converted_here = _calls_of(gtfs_read, "table", monkeypatch)

    made = converted("on")

    assert converted_here == [], "this process converted a table of the feed"
    assert [layer[:3] for layer in made] == [("stops", 2, True), ("routes", 1, False)]
    assert made == made_here
    assert asked == ["discovery.gtfs"] * 2, f"the backend asked the sandbox for {asked}"
    assert read_children.reads() == ["discovery.gtfs"] * 2, "each table was not converted in a child of its own"


def test_a_collections_metadata_table_is_read_in_a_readers_process(read_children, monkeypatch):
    """With isolation on, a collection's metadata table is read and joined
    onto its index in one child, into the index made with isolation off:
    this process reads none of the table."""
    import pandas as pd

    from utk_curio.backend.app.discovery.application import index_collection
    from utk_curio.backend.tests.test_datasets.test_reads_in_the_sandbox import FRAMES_TABLE, _frames_with_a_table
    from utk_curio.sandbox.tests.test_confined_reads import _the_backend_asks_this_sandbox

    manifest, spec, bucket, frame, columns = _frames_with_a_table(
        read_children.folder, "clips/telemetry.csv", FRAMES_TABLE,
    )

    def joined(name):
        dest = read_children.folder / name / "index.parquet"
        dest.parent.mkdir()
        gps, summary = index_collection.join_metadata(manifest, bucket, spec, frame, columns, dest, account=None)
        return gps, summary, dest.read_bytes()

    made_here = _made_with_isolation_off(monkeypatch, lambda: joined("off"))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = _the_backend_asks_this_sandbox(monkeypatch)
    read_here = _calls_of(pd, "read_csv", monkeypatch)

    made = joined("on")

    assert read_here == [], "this process read the metadata table"
    assert made[0] is True
    assert made == made_here
    assert asked == ["discovery.metadata"], f"the backend asked the sandbox for {asked}"
    assert read_children.reads() == ["discovery.metadata"], "no child joined the table"


def test_a_sources_table_files_are_combined_in_a_readers_process(read_children, monkeypatch):
    """With isolation on, a source's CSV files are read and combined in one
    child, into the table made with isolation off: this process reads none
    of the files."""
    from utk_curio.backend.app.discovery.application import combine_tables
    from utk_curio.backend.tests.test_datasets.test_reads_in_the_sandbox import _table_files
    from utk_curio.sandbox.reads import combine
    from utk_curio.sandbox.tests.test_confined_reads import _the_backend_asks_this_sandbox

    spec, files = _table_files(read_children.folder / "source", {
        "north/2024-01-02.csv": "t;value\n1;0.5\n2;0.75\n",
        "east/2024-01-01.csv": "t;value;unit\n1;3;mm\n",
    })

    def combined(name):
        import pyarrow.parquet as pq

        work = read_children.folder / name
        work.mkdir()
        made = combine_tables.combine(
            spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
            account=None,
        )
        return made.rows, tuple(pq.read_schema(made.path).names), made.path.read_bytes()

    made_here = _made_with_isolation_off(monkeypatch, lambda: combined("off"))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = _the_backend_asks_this_sandbox(monkeypatch)
    combined_here = _calls_of(combine, "combine_tables", monkeypatch)

    made = combined("on")

    assert combined_here == [], "this process combined the files"
    assert made[:2] == (3, ("t", "value", "unit", "sensor", "day", "source_file"))
    assert made == made_here
    assert asked == ["discovery.combine"], f"the backend asked the sandbox for {asked}"
    assert read_children.reads() == ["discovery.combine"], "no child combined the files"


#: The most bytes one line of an answer's headers holds when the backend
#: reads the answer (``http.client``'s limit).
HEADER_LINE_BYTES = 65_536


def _wide_files(folder, fmt):
    """Two files of a source in *fmt*, ``csv`` or ``geojson``, each of one
    row of 320 columns whose names run to 244 characters, as the Discovery
    Catalog finds them: ``(resource, files, the column names)``."""
    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.backend.app.discovery.domain.manifest import ResourceSpec
    from utk_curio.backend.app.discovery.domain.templates import compile_template

    names = [f"{'a_column_whose_name_runs_long_' * 8}{index:04d}" for index in range(320)]
    spec = ResourceSpec(
        id="wide", name="Wide", kind="table", format=fmt, template=compile_template(f"{{part}}.{fmt}"),
        options={"delimiter": ","} if fmt == "csv" else {},
    )
    files = []
    for part in ("east", "north"):
        path = folder / f"{part}.{fmt}"
        if fmt == "csv":
            path.write_text(",".join(names) + "\n" + ",".join("1" for _name in names) + "\n", encoding="utf-8")
        else:
            gpd.GeoDataFrame(
                {name: [1] for name in names}, geometry=[Point(-87.63, 41.88)], crs="EPSG:4326",
            ).to_file(path, driver="GeoJSON")
        files.append(SimpleNamespace(relpath=path.name, values={"part": part}, size=path.stat().st_size, path=path))
    return spec, files, names


@pytest.mark.parametrize("fmt", ["csv", "geojson"])
def test_a_combine_whose_column_names_run_past_a_header_line_is_answered(read_children, monkeypatch, fmt):
    """With isolation on, files whose column names together run past one
    line of an answer's headers (:data:`HEADER_LINE_BYTES`) are combined in
    a child, asked over the sandbox's own HTTP: the answer that travels in a
    header beside the file the read made holds the rows alone, and the table
    names each column."""
    import pyarrow.parquet as pq
    from werkzeug.serving import make_server

    from utk_curio.backend.app.discovery.application import combine_tables
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.app import api

    spec, files, names = _wide_files(read_children.folder, fmt)
    assert len(json.dumps(names)) > HEADER_LINE_BYTES
    work = read_children.folder / "work"
    work.mkdir()
    server = make_server("127.0.0.1", 0, api.app, threaded=True)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    monkeypatch.setattr(sandbox_client, "api_address", "http://127.0.0.1")
    monkeypatch.setattr(sandbox_client, "api_port", server.server_port)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    try:
        made = combine_tables.combine(
            spec, files, stage=lambda found, _into, _index: found.path, tmp=work, dest=work / "combined.parquet",
            account=None,
        )
    finally:
        server.shutdown()
        serving.join(timeout=30)

    assert made.rows == 2
    assert tuple(pq.read_schema(made.path).names)[:len(names)] == tuple(names)
    assert read_children.reads() == ["discovery.combine"], "no child combined the files"


def test_a_json_lines_part_whose_columns_run_to_their_bounds_is_answered(read_children, monkeypatch):
    """With isolation on, a JSON Lines file read as options that type as
    many columns as a row keeps, each named as long as a name may be, whose
    values leave every column empty for both of its reasons, is read in a
    child, asked over the sandbox's own HTTP: the answer that travels in a
    header beside the part names each column by its place, and the add says
    each by its name."""
    from werkzeug.serving import make_server

    from utk_curio.backend.app.discovery.application import json_lines
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import json_rows

    names = [f"{'n' * (json_rows.MAX_NAME_CHARS - 4)}{index:04d}" for index in range(json_rows.MAX_COLUMNS)]
    reasons = ("not a whole number", "a whole number past 64 bits")
    assert len(json.dumps([[name, reason, 1, 1] for name in names for reason in reasons])) > HEADER_LINE_BYTES
    folder = read_children.folder / "source"
    folder.mkdir()
    path = folder / "wide.jsonl"
    path.write_text(
        json.dumps({name: "x" for name in names}) + "\n" + json.dumps({name: "9" * 20 for name in names}) + "\n",
        encoding="utf-8",
    )
    work = read_children.folder / "work"
    work.mkdir()
    skipped = json_lines.Skipped()
    server = make_server("127.0.0.1", 0, api.app, threaded=True)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    monkeypatch.setattr(sandbox_client, "api_address", "http://127.0.0.1")
    monkeypatch.setattr(sandbox_client, "api_port", server.server_port)
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    try:
        parts = json_lines.read(
            path, "wide.jsonl", {"columns": {name: {"path": name, "type": "int"} for name in names}}, work, "part",
            skipped, account=None,
        )
    finally:
        server.shutdown()
        serving.join(timeout=30)

    assert [part.name for part in parts] == ["part-00001.parquet"]
    assert skipped.rows == 2
    assert skipped.note() == f"{2 * len(names)} values left empty: " + "; ".join(
        [f"1 of {name} {reasons[0]} (first at line 1 of wide.jsonl)" for name in names]
        + [f"1 of {name} {reasons[1]} (first at line 2 of wide.jsonl)" for name in names]
    )
    assert read_children.reads() == ["discovery.json_lines"], "no child read the file's lines"


def test_a_json_lines_files_parts_are_read_in_readers_processes(read_children, monkeypatch):
    """With isolation on, each Parquet part of a JSON Lines file's rows is
    read in a child of its own, into the parts made with isolation off: this
    process reads none of the file's lines."""
    from utk_curio.backend.app.discovery.application import json_lines
    from utk_curio.sandbox.reads import json_lines as json_lines_read
    from utk_curio.sandbox.tests.test_confined_reads import _the_backend_asks_this_sandbox

    monkeypatch.setattr(json_lines, "ROWS_PER_PART", 2)
    folder = read_children.folder / "source"
    folder.mkdir()
    path = folder / "log.jsonl"
    path.write_text('{"n": 1}\n{"n": 2}\n{"n":\n{"n": 3, "tag": "x"}\n', encoding="utf-8")

    def read(name):
        work = read_children.folder / name
        work.mkdir()
        skipped = json_lines.Skipped()
        parts = json_lines.read(path, "logs/log.jsonl", {}, work, "part", skipped, account=None)
        return [(part.name, part.read_bytes()) for part in parts], skipped.note(), skipped.rows

    made_here = _made_with_isolation_off(monkeypatch, lambda: read("off"))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = _the_backend_asks_this_sandbox(monkeypatch)
    read_here = _calls_of(json_lines_read, "part", monkeypatch)

    made = read("on")

    assert read_here == [], "this process read the file's lines"
    assert [name for name, _bytes in made[0]] == ["part-00001.parquet", "part-00002.parquet"]
    assert made[1:] == ("1 of 4 lines skipped: 1 not JSON (first at line 3 of logs/log.jsonl)", 3)
    assert made == made_here
    assert asked == ["discovery.json_lines"] * 2, f"the backend asked the sandbox for {asked}"
    assert read_children.reads() == ["discovery.json_lines"] * 2, "each part was not read in a child of its own"


def test_a_remote_geoparquet_files_footer_and_rows_are_read_in_readers_processes(read_children, monkeypatch):
    """With isolation on, the footer of a remote GeoParquet file an area is
    read from, and the rows of its row groups that meet the area, are read
    in a child each from the bytes fetched, with the same requests, into the
    file made with isolation off: this process opens none of the file's
    bytes as Parquet."""
    import pyarrow.parquet as pq

    from utk_curio.backend.app.discovery.infrastructure import parquet_area
    from utk_curio.backend.app.discovery.infrastructure.remote_parquet import RemoteParquet
    from utk_curio.backend.tests.test_discovery import remote_parquet_fixture as F
    from utk_curio.sandbox.tests.test_confined_reads import _the_backend_asks_this_sandbox

    path = F.FIXTURES / "remote_parquet" / "files" / "blocks.parquet"

    def read(name):
        fetched = F._LocalFiles(path)
        remote = RemoteParquet(fetched, "https://portal.test/blocks.parquet", path.stat().st_size,
                               max_footer_bytes=1 << 20)
        dest = read_children.folder / name / "blocks.parquet"
        dest.parent.mkdir()
        parts = parquet_area.plan([remote], F.TEST_BOX, bound=1 << 30, what="blocks", account=None)
        kept = parquet_area.write(parts, dest, account=None)
        return kept.rows, kept.geo, dest.read_bytes(), fetched.asked

    made_here = _made_with_isolation_off(monkeypatch, lambda: read("off"))
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = _the_backend_asks_this_sandbox(monkeypatch)
    opened_here = _calls_of(pq, "ParquetFile", monkeypatch)

    made = read("on")

    assert opened_here == [], "this process opened the file's bytes as Parquet"
    assert made[0] == len(F.INSIDE_BLOCKS)
    assert made == made_here
    assert asked == ["discovery.parquet_footer", "discovery.parquet_rows"], f"the backend asked the sandbox for {asked}"
    assert read_children.reads() == ["discovery.parquet_footer", "discovery.parquet_rows"], (
        "the footer and the rows were not read in a child each"
    )
