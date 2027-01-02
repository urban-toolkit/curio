"""A raster a page shows is read in a process of its own, as a node run
reads its inputs: with the rights a node run has, within a memory budget of
its own, and several at once. So are a geo table and the JSON of a node's
list or dict output, which the sandbox keeps as the node's process wrote it
and parses only in a read's process.

Each test takes a sandbox whose isolation is on (``read_children`` in
conftest.py), whose zygote notes what each child it forks reads. Nothing this
change adds is imported before a test reads, so a checkout without it fails
each test on its own.

The tests after them test the reader itself (``sandbox/reads``): a read runs
its kind's function in a child and in the server's own process alike, a
sandbox whose isolation is on opens no raster itself, nor lets a route open
one, a raster GDAL cannot open is refused alike with isolation off, a file a
read made that cannot be opened is answered as a failed read, a read's
folder goes as soon as the file a route streams from it is open, the
backend's read is made only of a file in the folders reads come from, at the
path its check passed, a sandbox whose isolation is on reads no vector file
itself, a layer's coordinate system is built from its authority code alone,
a JavaScript node's inputs as a read prepared them reach Node only as plain
JSON, a node's JSON a run reads is staged for its process with none of it
parsed here, a sandbox whose isolation is on reads no stored list or dict
itself, a read takes its file open without following a link, and a read of
a file it names by its path that cannot be staged now is refused 503, one
that cannot be opened for a reason of its own 404, while a node run's is
left out of its mapping; with isolation off, such a read whose open of its
file cannot be made now is refused 503, while any other error of that open
keeps its answer, and a read whose kind cannot write a file or a folder of
its own is refused 503, a table DuckDB opens to write, writes or syncs to
the disk, a Discovery job's or a JavaScript node's, and the folder its
DuckDB spills in, in the read's own, and its files, among them, while an
error of a zip's part's read, of the open of a GeoTIFF it copies, or of
DuckDB's open of a file a combine reads, keeps the answer of its file, and
any other write made inside GDAL or DuckDB the answer its error gives; a
read whose bytes it was handed cannot be written is refused
503, with isolation on or off, and so is one whose process cannot write its
result. The tests from
test_a_route_that_would_open_a_raster_itself_answers_an_error to
test_a_read_whose_process_cannot_write_its_result_is_refused_503 need no
zygote.

The last tests take each route that reads a node's list or dict output: with
isolation on, none parses any of it in the server's own process, and each
answers as it does with isolation off; and a JavaScript node's result past
the most Curio keeps fails in words, none of it parsed here. A result line
in its wrapper's layout whose list value closes a bracket it never opened
fails as one that is no JSON, a list of objects written with white space
after its bracket is saved as a dataset, a line is read as the wrapper's
only when its value's brackets close at its end, and not when its error is
no string; these need no zygote.
"""
from __future__ import annotations

import json
import os
import threading
from xml.sax.saxutils import escape

import pytest

#: The value of every cell of a fixture's raster.
CELL = 173

#: A layer whose cells come from another GeoTIFF, as a mosaic's layer is made.
LAYER = """<VRTDataset rasterXSize="4" rasterYSize="3">
  <SRS>EPSG:32618</SRS>
  <GeoTransform>580000.0, 10.0, 0.0, 4520000.0, 0.0, -10.0</GeoTransform>
  <VRTRasterBand dataType="Byte" band="1">
    <SimpleSource>
      <SourceFilename relativeToVRT="0">{source}</SourceFilename>
      <SourceBand>1</SourceBand>
      <SrcRect xOff="0" yOff="0" xSize="4" ySize="3"/>
      <DstRect xOff="0" yOff="0" xSize="4" ySize="3"/>
    </SimpleSource>
  </VRTRasterBand>
</VRTDataset>
"""


def _cells_tif(path):
    """A GeoTIFF of one band, 4 cells by 3, every cell :data:`CELL`."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(
        path, "w", driver="GTiff", width=4, height=3, count=1, dtype="uint8",
        crs="EPSG:32618", transform=from_origin(580000.0, 4520000.0, 10.0, 10.0),
    ) as target:
        target.write(np.full((1, 3, 4), CELL, dtype="uint8"))
    os.chmod(path, 0o644)
    return path


def _stored(path):
    """The raster at *path* stored as a Python node's output: its id."""
    import rasterio

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    dataset = rasterio.open(str(path))
    try:
        return save_to_duckdb(dataset)
    finally:
        dataset.close()


def _raster(art_id, **params):
    """What ``/raster`` answers for *art_id*: its status, its body."""
    from utk_curio.sandbox.app import app

    response = app.test_client().get("/raster", query_string={"fileName": art_id, **params})
    try:
        return response.status_code, response.get_data()
    finally:
        response.close()


def _cells(payload):
    """The cells of the GeoTIFF *payload*, a list of rows."""
    from rasterio.io import MemoryFile

    with MemoryFile(payload) as memory, memory.open() as dataset:
        return dataset.read(1).tolist()


@pytest.mark.parametrize(
    "sources_mode", [0o755, 0o700], ids=["sources-a-node-run-may-read", "sources-a-node-run-may-not-read"],
)
def test_a_raster_layer_reads_its_sources_with_a_node_runs_rights(
    read_children_as_no_account, sources_mode,
):
    """A layer whose cells come from another file reads that file with the
    rights a node run has: a source a node run may read is served, and one it
    may not is answered as a raster that could not be read."""
    folder = read_children_as_no_account.folder
    sources = folder / "sources"
    sources.mkdir()
    source = _cells_tif(sources / "cells.tif")
    os.chmod(sources, sources_mode)
    layers = folder / "layers"
    layers.mkdir()
    os.chmod(layers, 0o755)
    layer = layers / "layer.vrt"
    layer.write_text(LAYER.format(source=escape(str(source))), encoding="utf-8")
    os.chmod(layer, 0o644)
    art_id = _stored(layer)

    status, payload = _raster(art_id)

    if sources_mode == 0o755:
        assert status == 200, payload[:500]
        assert _cells(payload) == [[CELL] * 4] * 3
        return
    assert status == 422, (
        f"served cells {sorted({cell for row in _cells(payload) for cell in row})}" if status == 200 else payload[:500]
    )
    assert json.loads(payload)["error"] == "unreadable", payload[:500]


def _the_backend_asks_this_sandbox(monkeypatch):
    """The backend's calls of the sandbox (``sandbox_client.sandbox_request``)
    answered by this sandbox's own routes, its isolation as it is: the kind
    of each read the backend asked for, in order."""
    import requests

    from utk_curio.backend.app.execution import sandbox_auth, sandbox_client
    from utk_curio.sandbox.app import api

    asked = []

    def answer(method, path, *, label=None, timeout=None, **kwargs):
        body = kwargs.get("json")
        asked.append(body.get("kind") if isinstance(body, dict) else path)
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
    return asked


def _zipped_cells(made):
    """The cells of the one GeoTIFF the zip *made* (``bundle_export``'s
    answer) holds, a list of rows."""
    import zipfile

    with zipfile.ZipFile(made["path"]) as archive:
        [name] = [name for name in archive.namelist() if name.endswith(".tif")]
        return _cells(archive.read(name))


@pytest.mark.parametrize(
    "sources_mode", [0o755, 0o700], ids=["sources-a-node-run-may-read", "sources-a-node-run-may-not-read"],
)
def test_the_backends_reads_are_made_in_children(read_children_as_no_account, monkeypatch, sources_mode):
    """With isolation on, the backend's Export of a saved bundle whose one
    part is a layer whose cells come from another file is made in a child
    with the rights a node run has: a source a node run may read is zipped,
    and one it may not is refused, 422, as a raster that could not be read.
    The extent of that file is read in a child too, the box it has with
    isolation off. Each read is one child of its own."""
    import shutil

    from utk_curio.backend.app.datasets.application.bundle_export import saved_bundle_zip
    from utk_curio.backend.app.datasets.application.extent import dataset_extent
    from utk_curio.backend.app.datasets.domain.errors import DatasetCatalogError
    from utk_curio.sandbox.app import api

    children = read_children_as_no_account
    datasets = children.folder / "datasets"
    sources = datasets / "sources"
    data = datasets / "layer@1" / "data"
    data.mkdir(parents=True)
    sources.mkdir()
    for folder in (datasets, data.parent, data):
        os.chmod(folder, 0o755)
    source = _cells_tif(sources / "cells.tif")
    os.chmod(sources, sources_mode)
    (data / "layer.vrt").write_text(LAYER.format(source=escape(str(source))), encoding="utf-8")
    (data / "bundle.json").write_text(json.dumps({"parts": [
        {"index": 0, "label": "Layer", "kind": "raster", "format": "geotiff", "file": "data/layer.vrt"},
    ]}), encoding="utf-8")
    for name in ("layer.vrt", "bundle.json"):
        os.chmod(data / name, 0o644)
    with monkeypatch.context() as off:
        off.setenv("CURIO_ISOLATION", "off")
        off.setattr(api, "_isolation_state", False)
        box_with_isolation_off = dataset_extent(source, "geotiff")
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    asked = _the_backend_asks_this_sandbox(monkeypatch)

    made, refused = None, None
    try:
        made = saved_bundle_zip("Layer", str(data / "bundle.json"))
    except DatasetCatalogError as error:
        refused = error
    try:
        cells = _zipped_cells(made) if made else None
    finally:
        if made:
            shutil.rmtree(made["cleanup"], ignore_errors=True)
    box = dataset_extent(source, "geotiff")

    if sources_mode == 0o755:
        assert refused is None, f"{refused.status}: {refused}"
        assert cells == [[CELL] * 4] * 3
    else:
        assert made is None, f"the zip holds the cells {sorted({cell for row in cells for cell in row})}"
        assert refused.status == 422, f"{refused.status}: {refused}"
        assert "could not be read" in str(refused), str(refused)
    assert box_with_isolation_off is not None
    assert box == box_with_isolation_off
    assert asked == ["bundle.zip", "dataset.extent"], f"the backend asked the sandbox for {asked}"
    assert children.reads() == ["bundle.zip", "dataset.extent"], "each read was not made in a child of its own"


def test_a_raster_layer_is_read_in_a_child(read_children):
    """``/raster`` serves a stored GeoTIFF's cells, read by one child."""
    art_id = _stored(_cells_tif(read_children.folder / "cells.tif"))

    status, payload = _raster(art_id)

    assert status == 200, payload[:500]
    assert _cells(payload) == [[CELL] * 4] * 3
    assert read_children.reads() == ["artifact.raster"], "no child read the raster"


def test_reads_of_rasters_run_side_by_side(read_children):
    """Four ``/raster`` requests at once are read in four children at once:
    each child, held before it reads, saw the four in."""
    art_id = _stored(_cells_tif(read_children.folder / "cells.tif"))
    read_children.hold_reads_until(4)
    answers = [None] * 4

    def read(index):
        answers[index] = _raster(art_id)[0]

    threads = [threading.Thread(target=read, args=(index,), daemon=True) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert answers == [200] * 4
    assert read_children.seen() == [4, 4, 4, 4], (
        "the reads were not in their children at once: each held child saw this many in "
        f"{read_children.seen()}"
    )


def test_a_views_read_is_served_while_adds_reads_hold_the_slots_they_may_take(read_children, monkeypatch):
    """With two read slots, the reads that describe a collection's files
    (``collection.probe``), which an add makes several at once, take at
    most one of them however many there are: a raster's ``/raster`` is
    served while two such reads, each held before its child starts, wait."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner, supervisor

    config = read_children.config
    two_slots = runner.IsolationConfig(
        socket_path=config.socket_path, limits=config.limits, wall_timeout=config.wall_timeout,
        exec_uid=config.exec_uid, parallelism=config.parallelism, read_parallelism=2,
    )
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, two_slots))
    tif = _cells_tif(read_children.folder / "cells.tif")
    art_id = _stored(tif)
    entered, release = threading.Semaphore(0), threading.Event()
    real_run = supervisor.ZygoteClient.run

    def run(self, request, *args, **kwargs):
        if (request.get("read") or {}).get("kind") == "collection.probe":
            entered.release()
            release.wait(60)
        return real_run(self, request, *args, **kwargs)

    monkeypatch.setattr(supervisor.ZygoteClient, "run", run)
    answers = {}

    def probe(index):
        response = api.app.test_client().post("/read", json={
            "kind": "collection.probe", "files": [{"path": str(tif), "beneath": str(read_children.folder)}],
            "options": {"kinds": ["raster"]},
        })
        try:
            answers[f"probe {index}"] = response.status_code
        finally:
            response.close()

    def view():
        answers["view"] = _raster(art_id)[0]

    probes = [threading.Thread(target=probe, args=(index,), daemon=True) for index in range(2)]
    viewing = threading.Thread(target=view, daemon=True)
    try:
        for thread in probes:
            thread.start()
        assert entered.acquire(timeout=60), "no read of a collection's files reached its child"
        # The second, where the slots let it start.
        second_started = entered.acquire(timeout=2)
        viewing.start()
        viewing.join(timeout=30)
        served_while_held = answers.get("view")
    finally:
        release.set()
        for thread in (*probes, viewing):
            if thread.ident is not None:
                thread.join(timeout=60)

    assert served_while_held == 200, f"the view was not served while the adds' reads waited: {answers}"
    assert not second_started, "both reads of a collection's files took one of the two read slots"
    assert (answers.get("probe 0"), answers.get("probe 1")) == (200, 200), answers


def test_a_read_over_its_budget_says_what_stopped_it(read_children, monkeypatch):
    """A read held to 64 MB that needs more is stopped there, and ``/raster``
    answers 500 with the budget it went over, while a small raster is served
    whole at that budget. The large raster is one strip of 128 MiB, every
    cell filled, so serving it holds the whole strip at once."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    from utk_curio.sandbox.isolation import node_cgroups, runner

    if read_children.memory_limit != node_cgroups.CGROUP:
        pytest.fail("the zygote's children have no cgroup here; CI's containers give them one")
    monkeypatch.setattr(runner, "READ_MEMORY_MB", 64, raising=False)

    small_status, small_payload = _raster(_stored(_cells_tif(read_children.folder / "cells.tif")))

    assert small_status == 200, f"a small raster was not served at the same budget: {small_payload[:500]!r}"
    assert _cells(small_payload) == [[CELL] * 4] * 3

    path = read_children.folder / "large.tif"
    with rasterio.open(
        path, "w", driver="GTiff", width=4096, height=4096, count=1, dtype="float64",
        crs="EPSG:32618", transform=from_origin(580000.0, 4520000.0, 1.0, 1.0),
        tiled=False, blockysize=4096, compress="deflate",
    ) as target:
        target.write(np.full((1, 4096, 4096), 1.5, dtype="float64"))
    art_id = _stored(path)

    status, payload = _raster(art_id)

    assert status == 500, f"served {len(payload)} bytes of a raster read past its budget"
    assert "64 MB" in json.loads(payload)["message"], payload[:500]


def test_get_describes_a_raster_from_a_child(read_children):
    """``/get`` of a stored raster answers the envelope it always did, its
    file's name and what its header says, made in one child."""
    from utk_curio.sandbox.app import app

    path = _cells_tif(read_children.folder / "cells.tif")
    art_id = _stored(path)

    response = app.test_client().get("/get", query_string={"fileName": art_id})
    try:
        status, body = response.status_code, response.get_data(as_text=True)
    finally:
        response.close()

    assert status == 200, body[:500]
    assert json.loads(body) == {
        "data": str(path),
        "dataType": "raster",
        "filename": art_id,
        "meta": {
            "width": 4, "height": 3, "count": 1, "crs": "EPSG:32618", "crsWkt": None,
            "transform": [10.0, 0.0, 580000.0, 0.0, -10.0, 4520000.0], "nodata": None,
            "dtype": "uint8", "bands": [None],
        },
    }
    assert read_children.reads() == ["artifact.envelope"], "no child described the raster"


def _get(art_id, **params):
    """What ``/get`` answers for *art_id* as JSON: its status, its body."""
    from utk_curio.sandbox.app import app

    response = app.test_client().get("/get", query_string={"fileName": art_id, **params})
    try:
        return response.status_code, response.get_data(as_text=True)
    finally:
        response.close()


@pytest.mark.parametrize("kept", ["in-the-store", "a-saved-output"])
def test_get_reads_a_geo_table_in_a_child(read_children, monkeypatch, kept):
    """``/get`` of a geo table, stored or a dataflow's saved output, answers
    the envelope it answers with isolation off, made in one child."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    params = {}
    if kept == "in-the-store":
        art_id = save_to_duckdb(_a_geo_table())
    else:
        art_id = "1700000000000_9e0d0b1e"
        saved = read_children.folder / "saved" / f"{art_id}.parquet"
        saved.parent.mkdir()
        _a_geo_table().to_parquet(saved)
        params["savedPath"] = str(saved)

    isolated = _get(art_id, **params)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _get(art_id, **params)

    assert isolated[0] == 200, isolated[1][:500]
    assert in_process[0] == 200, in_process[1][:500]
    assert read_children.reads() == ["artifact.envelope"], "no child read the geo table"
    assert json.loads(isolated[1]) == json.loads(in_process[1])


def test_a_read_without_rows_takes_the_words_beside_a_table_and_none_of_its_rows(read_children, monkeypatch):
    """``/get`` with ``withoutRows``, as a menu's list is read beside the tables
    of the node that hands it on: each table beside it is its columns alone, and
    one that is the whole output is as it was, with isolation on and off alike."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    table = _a_geo_table()
    outputs = [save_to_duckdb(value) for value in ({"places": table, "names": ["elm", "oak"]}, table)]
    whole = [json.loads(_get(output)[1]) for output in outputs]
    isolated = [_get(output, withoutRows=1) for output in outputs]
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = [_get(output, withoutRows=1) for output in outputs]

    assert [status for status, _body in isolated + in_process] == [200] * 4, isolated
    held, alone = (json.loads(body) for _status, body in isolated)
    assert [held, alone] == [json.loads(body) for _status, body in in_process]
    assert held["data"]["names"] == whole[0]["data"]["names"]
    assert len(whole[0]["data"]["places"]["data"]["features"]) == len(table) > 0 and held["data"]["places"]["data"]["features"] == []
    assert alone == whole[1]


def test_a_read_of_some_keys_takes_what_a_dict_holds_under_them_and_nothing_beside_it(read_children, monkeypatch):
    """``/get`` with ``only``, as the backend reads a few words of a node's input
    before the node runs: none of what is beside them comes, and no table they
    name does, with isolation on and off alike."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    words = {"server": "localhost", "ensemble": {"hours": 1.0, "runs": [{"name": "né", "rain": 1e-05}], "none": []}}
    beside = {"files": {"a.txt": "not to be sent"}, "runs": _a_geo_table()}
    outputs = [save_to_duckdb(value) for value in (
        {**words, **beside}, words, {**words, "ensemble": _a_geo_table()}, _a_geo_table(), [1, 2], "a text",
    )]

    isolated = [_get(output, only="server,ensemble", maxRows=1) for output in outputs]
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = [_get(output, only="server,ensemble", maxRows=1) for output in outputs]

    assert [status for status, _body in isolated + in_process] == [200] * 12, isolated
    assert all("not to be sent" not in str(body) for _status, body in isolated + in_process)
    for answers in (isolated, in_process):
        bodies = [json.loads(body) for _status, body in answers]
        assert [(body["dataType"], body["data"]) for body in bodies] == [
            ("dict", words), ("dict", words), ("dict", {"server": "localhost"}), *[("dict", {})] * 3,
        ]


def test_a_geo_tables_preview_reads_only_its_first_rows(read_children, monkeypatch):
    """With reads held to 128 MB, ``/get`` of a geo table's first 100 rows
    is served from a child, as a page of it, while the whole table, whose
    envelope needs more, is stopped there and answered with the budget it
    went over. Each of its 20,000 rows holds 4 KB of text, about 80 MB in
    all."""
    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.sandbox.isolation import node_cgroups, runner
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    if read_children.memory_limit != node_cgroups.CGROUP:
        pytest.fail("the zygote's children have no cgroup here; CI gives them one")
    monkeypatch.setattr(runner, "READ_MEMORY_MB", 128, raising=False)
    rows = 20_000
    art_id = save_to_duckdb(gpd.GeoDataFrame(
        {"note": [f"{index:08d}" + "x" * 4088 for index in range(rows)]},
        geometry=[Point(index % 360 - 180, index % 170 - 85) for index in range(rows)], crs="EPSG:4326",
    ))

    first_status, first_body = _get(art_id, maxRows=100)
    whole_status, whole_body = _get(art_id)

    assert first_status == 200, f"the first rows were not served at that budget: {first_body[:500]}"
    first = json.loads(first_body)
    assert (first.get("preview"), first.get("previewRows"), first.get("totalRows")) == (True, 100, rows)
    assert [feature["properties"]["note"][:8] for feature in first["data"]["features"]] == [
        f"{index:08d}" for index in range(100)
    ]
    assert whole_status == 500, f"served {len(whole_body)} bytes of a geo table read past its budget"
    assert "128 MB" in json.loads(whole_body)["message"], whole_body[:500]


def _parses_of(value, monkeypatch):
    """The length of each JSON text this process parses into *value* from
    now on, in a list that grows as it parses one."""
    real_decode = json.JSONDecoder.decode
    parsed = []

    def decode(self, text, *args, **kwargs):
        decoded = real_decode(self, text, *args, **kwargs)
        if decoded == value:
            parsed.append(len(text))
        return decoded

    monkeypatch.setattr(json.JSONDecoder, "decode", decode)
    return parsed


def _kept_from_a_run(folder, text):
    """The id of the list a run in a process of its own handed back as
    *text*, the JSON its process wrote in *folder*, once the sandbox kept it
    (``staging.persist_output``)."""
    from utk_curio.sandbox.util import staging

    folder.mkdir(parents=True, exist_ok=True)
    handed = folder / "output.json"
    handed.write_text(text, encoding="utf-8")
    return staging.persist_output({"kind": "list", "path": str(handed)})


def test_a_nodes_json_output_is_parsed_in_a_readers_process(read_children, monkeypatch):
    """A list a node's run hands back is kept as the JSON its process
    wrote, and ``/get`` of it answers the envelope it answers with isolation
    off, made in one child: this process parses none of it, as it keeps it
    or as it reads it."""
    from utk_curio.sandbox.app import api

    value = [{"stop": f"{index:05d}", "riders": index} for index in range(1000)]
    parsed = _parses_of(value, monkeypatch)

    art_id = _kept_from_a_run(read_children.folder / "run", json.dumps(value))
    isolated = _get(art_id)
    parsed_while_isolated = list(parsed)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _get(art_id)

    assert isolated[0] == 200, isolated[1][:500]
    assert in_process[0] == 200, in_process[1][:500]
    assert parsed_while_isolated == [], "this process parsed the node's JSON to keep it or to read it"
    assert read_children.reads() == ["artifact.envelope"], "no child read the node's JSON"
    assert json.loads(isolated[1])["data"][0] == {"data": {"stop": "00000", "riders": 0}, "dataType": "dict"}
    assert json.loads(isolated[1]) == json.loads(in_process[1])


#: How many empty dicts the large list of a budget's test holds: 6 MB of
#: JSON, far below what Curio keeps, and about 150 MB once parsed.
EMPTY_DICTS = 2_000_000


def test_a_nodes_json_parsed_past_its_readers_budget_says_what_stopped_it(read_children, monkeypatch):
    """A read held to 64 MB whose parse of a node's JSON needs more is
    stopped there, and ``/get`` answers 500 with the budget it went over,
    while a small list is served whole at that budget, in the envelope
    ``/get`` answers. The large list is :data:`EMPTY_DICTS` empty dicts."""
    from utk_curio.sandbox.isolation import node_cgroups, runner

    if read_children.memory_limit != node_cgroups.CGROUP:
        pytest.fail("the zygote's children have no cgroup here; CI gives them one")
    monkeypatch.setattr(runner, "READ_MEMORY_MB", 64, raising=False)

    small_status, small_body = _get(_kept_from_a_run(read_children.folder / "small", '[{"stop": "alpha"}]'))

    assert small_status == 200, f"a small list was not served at the same budget: {small_body[:500]!r}"
    small = json.loads(small_body)
    assert (small["dataType"], small["data"]) == ("list", [{"data": {"stop": "alpha"}, "dataType": "dict"}]), (
        small_body[:500]
    )

    count = EMPTY_DICTS
    status, body = _get(_kept_from_a_run(read_children.folder / "large", "[" + "{}," * (count - 1) + "{}]"))

    assert status == 500, f"served {len(body)} bytes of a list parsed past its budget"
    assert "64 MB" in json.loads(body)["message"], body[:500]


def test_the_backend_relays_a_read_stopped_over_its_budget_in_its_words(read_children, monkeypatch):
    """A node's JSON whose read, held to 64 MB, is stopped over its budget
    reaches the page in the words that name that budget: the backend's
    ``/get`` relays the sandbox's 500 as ``Error loading artifact: <the
    words>``, not as a status alone. The list is :data:`EMPTY_DICTS` empty
    dicts."""
    import requests

    from utk_curio.backend.app.api import routes
    from utk_curio.sandbox.isolation import node_cgroups, runner

    if read_children.memory_limit != node_cgroups.CGROUP:
        pytest.fail("the zygote's children have no cgroup here; CI gives them one")
    monkeypatch.setattr(runner, "READ_MEMORY_MB", 64, raising=False)
    art_id = _kept_from_a_run(read_children.folder / "large", "[" + "{}," * (EMPTY_DICTS - 1) + "{}]")
    status, body = _get(art_id)
    answered = requests.models.Response()
    answered.status_code = status
    answered.headers["Content-Type"] = "application/json"
    answered._content = body.encode("utf-8")
    answered._content_consumed = True

    relayed = routes._relay_sandbox_reply(
        answered, label="/get", file_name=art_id, t0=0.0, error_prefix="Error loading artifact",
    )

    assert isinstance(relayed, tuple), f"the backend relayed the sandbox's {status} as it came"
    text, relayed_status = relayed
    assert relayed_status == 500, relayed
    assert text.startswith("Error loading artifact: ") and "memory budget of 64 MB" in text, text


def test_a_python_nodes_input_that_names_outputs_is_read_at_the_runs_budget(read_children, monkeypatch):
    """A Python node's one input, a dict of more than 1 MiB of JSON that
    spells ``outputs``, is read for its run (``json.wrapper``) at the run's
    memory budget (``--exec-memory-mb``), not at a read's: with reads held to
    64 MB and runs to 512 MB, a node whose input holds :data:`EMPTY_DICTS`
    empty dicts beside the two outputs it names, about 150 MB once parsed,
    runs and is handed all of it."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import node_cgroups, runner
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    if read_children.memory_limit != node_cgroups.CGROUP:
        pytest.fail("the zygote's children have no cgroup here; CI gives them one")
    monkeypatch.setattr(runner, "READ_MEMORY_MB", 64, raising=False)
    config = read_children.config
    runs_at_512 = runner.IsolationConfig(
        socket_path=config.socket_path, limits={**config.limits, "memory_mb": 512}, wall_timeout=config.wall_timeout,
        exec_uid=config.exec_uid, parallelism=config.parallelism, read_parallelism=config.read_parallelism,
    )
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, runs_at_512))
    named = [save_to_duckdb(7, session_id=MINE), save_to_duckdb("seven", session_id=MINE)]
    art_id = save_to_duckdb(
        {"dataType": "outputs", "data": [{"path": named[0]}, {"path": named[1]}, {"rows": [{}] * EMPTY_DICTS}]},
        session_id=MINE,
    )

    assert _python_run(PYTHON_READS_THE_WRAPPER, art_id, "dict") == f"7|seven|{EMPTY_DICTS}"


def _js_run(file_path, input_slots, *, data_type="outputs", saved_paths=None):
    """What ``/execJs`` answers for a JavaScript node whose circles get the
    outputs *file_path* lists, or whose one circle gets the output it names
    when *data_type* is another, with the dataflow's saved outputs
    *saved_paths*."""
    from utk_curio.sandbox.app import app

    response = app.test_client().post("/execJs", json={
        "code": "return 1;", "file_path": file_path, "nodeType": "curio.builtin/js-computation",
        "dataType": data_type, "session_id": "mine", "save_dataset": False, "input_slots": input_slots,
        "saved_paths": saved_paths or {},
    })
    try:
        assert response.status_code == 200, response.get_data(as_text=True)
        return json.loads(response.get_data(as_text=True))
    finally:
        response.close()


def test_a_javascript_node_is_handed_the_same_inputs_with_isolation_on_and_off(read_children, monkeypatch):
    """A JavaScript node whose first circle holds a table and whose second
    holds a raster is handed the same inputs with isolation on as with it
    off. With it on, its whole input is read once, in one child: the sandbox
    reads no table itself."""
    import pandas as pd

    from utk_curio.sandbox.app import api, worker
    from utk_curio.sandbox.util import js_inputs
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    from .conftest import _raster, _stored_with_rasters

    worker._worker_init()
    table_id = save_to_duckdb(pd.DataFrame({"a": [1, 2]}), session_id="mine")
    dem = _raster(read_children.folder, "dem.tif", 4)
    raster_id = _stored_with_rasters(dem, "mine", dem)
    handed, tables_read_here = [], []
    real_run, real_read_parquet = worker.run_js_script, pd.read_parquet

    def recorded_run(code, inputs, **kwargs):
        handed.append(kwargs.get("inputs_json") or js_inputs.inputs_json(inputs))
        return real_run(code, inputs, **kwargs)

    def recorded_read_parquet(*args, **kwargs):
        tables_read_here.append(args)
        return real_read_parquet(*args, **kwargs)

    monkeypatch.setattr(worker, "run_js_script", recorded_run)
    monkeypatch.setattr(pd, "read_parquet", recorded_read_parquet)
    circles = [{"path": table_id}, {"path": raster_id}]

    isolated = _js_run(circles, [0, 1])
    read_here_while_isolated = list(tables_read_here)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _js_run(circles, [0, 1])

    assert isolated["stderr"] == "", isolated
    assert in_process["stderr"] == "", in_process
    assert read_here_while_isolated == [], "with isolation on, the sandbox read the table itself"
    assert len(handed) == 2, handed
    assert handed[0] == handed[1], "the node was handed other inputs with isolation on"
    assert read_children.reads() == ["js.inputs"], "no one child prepared the node's inputs"


def _recorded_js_runs(monkeypatch):
    """``(handed, read)``: the JSON of the inputs each JavaScript run is
    handed, and the id of each output this process reads from the store, in
    order, as they happen."""
    from utk_curio.sandbox.app import worker
    from utk_curio.sandbox.util import js_inputs, parsers

    handed, read = [], []
    real_run, real_load = worker.run_js_script, parsers.load_from_duckdb

    def recorded_run(code, inputs, **kwargs):
        handed.append(kwargs.get("inputs_json") or js_inputs.inputs_json(inputs))
        return real_run(code, inputs, **kwargs)

    def recorded_load(art_id, *args, **kwargs):
        read.append(art_id)
        return real_load(art_id, *args, **kwargs)

    monkeypatch.setattr(worker, "run_js_script", recorded_run)
    monkeypatch.setattr(parsers, "load_from_duckdb", recorded_load)
    return handed, read


def _a_table():
    import pandas as pd

    return pd.DataFrame({"a": [1, 2]})


def _a_geo_table():
    import geopandas as gpd
    from shapely.geometry import Point

    return gpd.GeoDataFrame({"a": [1, 2]}, geometry=[Point(0, 0), Point(1, 1)], crs="EPSG:4326")


def _a_json_value():
    return {"a": [1, 2], "name": "rows"}


@pytest.mark.parametrize("made", [_a_table], ids=["a-table"])
def test_a_javascript_node_whose_input_holds_no_raster_has_it_read_here_once(read_children, monkeypatch, made):
    """With isolation on, a JavaScript node whose input is a plain table
    has it read here, once, as with isolation off: no child is started, and
    the node is handed what it is handed with isolation off."""
    from utk_curio.sandbox.app import api, worker
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    worker._worker_init()
    art_id = save_to_duckdb(made(), session_id="mine")
    handed, read = _recorded_js_runs(monkeypatch)

    isolated = _js_run([{"path": art_id}], [0])
    read_while_isolated = list(read)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _js_run([{"path": art_id}], [0])

    assert isolated["stderr"] == "", isolated
    assert in_process["stderr"] == "", in_process
    assert read_children.reads() == [], "a child read an input that holds no raster"
    assert read_while_isolated == [art_id], f"with isolation on, the input was read here as {read_while_isolated}"
    assert len(handed) == 2, handed
    assert handed[0] == handed[1], "the node was handed other inputs with isolation on"


@pytest.mark.parametrize("made", [_a_geo_table, _a_json_value], ids=["a-geo-table", "a-json-value"])
def test_a_javascript_node_whose_input_is_a_geo_table_or_a_json_value_has_it_read_in_one_child(
    read_children, monkeypatch, made,
):
    """With isolation on, a JavaScript node whose input is a geo table or a
    node's JSON value has it read once, in one child, none of it here, and
    is handed what it is handed with isolation off."""
    from utk_curio.sandbox.app import api, worker
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    worker._worker_init()
    art_id = save_to_duckdb(made(), session_id="mine")
    handed, read = _recorded_js_runs(monkeypatch)

    isolated = _js_run([{"path": art_id}], [0])
    read_while_isolated = list(read)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _js_run([{"path": art_id}], [0])

    assert isolated["stderr"] == "", isolated
    assert in_process["stderr"] == "", in_process
    assert read_children.reads() == ["js.inputs"], "no one child read the node's input"
    assert read_while_isolated == [], f"with isolation on, the input was read here as {read_while_isolated}"
    assert len(handed) == 2, handed
    assert handed[0] == handed[1], "the node was handed other inputs with isolation on"


def test_a_javascript_node_whose_one_input_names_a_raster_has_what_it_names_read_in_one_child(
    read_children, monkeypatch,
):
    """With isolation on, a JavaScript node whose one input is a stored
    bundle that names a table and a raster has the outputs it names read in
    one child, neither of them here, and is handed what it is handed with
    isolation off."""
    from utk_curio.sandbox.app import api, worker

    from .conftest import _raster, _stored_bundle, _stored_with_rasters

    worker._worker_init()
    dem = _raster(read_children.folder, "dem.tif", 4)
    bundle_id = _stored_bundle({"path": _stored_with_rasters(dem, "mine", dem)})
    handed, read = _recorded_js_runs(monkeypatch)

    isolated = _js_run(bundle_id, [0], data_type="")
    read_while_isolated = list(read)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _js_run(bundle_id, [0], data_type="")

    assert isolated["stderr"] == "", isolated
    assert in_process["stderr"] == "", in_process
    assert set(read_while_isolated) <= {bundle_id}, (
        f"with isolation on, an output the bundle names was read here: {read_while_isolated}"
    )
    assert read_children.reads() == ["js.inputs"], "no one child read the outputs the bundle names"
    assert len(handed) == 2, handed
    assert handed[0] == handed[1], "the node was handed other inputs with isolation on"


def _saved_bundle(folder, name):
    """A dataflow's saved bundle *name* in *folder*, as an install leaves
    one: two parts that are whole numbers, 7 and 8, and its ``bundle.json``,
    whose path it returns."""
    data = folder / "data"
    (data / "parts").mkdir(parents=True)
    parts = []
    for index, value in enumerate((7, 8)):
        (data / "parts" / f"0{index}_int.json").write_text(json.dumps({"value": value}), encoding="utf-8")
        parts.append({"index": index, "kind": "int", "format": "json", "file": f"data/parts/0{index}_int.json"})
    bundle = data / "bundle.json"
    bundle.write_text(json.dumps({
        "version": 1, "parentArtifactId": name, "container": "tuple", "parts": parts,
    }), encoding="utf-8")
    return bundle


def test_a_javascript_node_whose_inputs_hold_a_saved_bundle_has_them_read_in_one_child(read_children, monkeypatch):
    """With isolation on, a JavaScript node whose circles get a table and a
    dataflow's saved bundle, though no part of it is a raster, has both read
    in one child, the table not here, as this sandbox reads a bundle in a
    process of its own; the node is handed what it is handed with isolation
    off."""
    from utk_curio.sandbox.app import api, worker
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    worker._worker_init()
    table_id = save_to_duckdb(_a_table(), session_id="mine")
    name = "1700000000000_5a7ed0b1"
    bundle = _saved_bundle(read_children.folder / ".curio" / "users" / "1" / "datasets" / "computed.node@1", name)
    saved = {name: {"path": str(bundle), "dataType": "outputs"}}
    handed, read = _recorded_js_runs(monkeypatch)

    isolated = _js_run([{"path": table_id}, {"path": name}], [0, 1], saved_paths=saved)
    read_while_isolated = list(read)
    monkeypatch.setattr(api, "_isolation_state", False)
    in_process = _js_run([{"path": table_id}, {"path": name}], [0, 1], saved_paths=saved)

    assert isolated["stderr"] == "", isolated
    assert in_process["stderr"] == "", in_process
    assert table_id not in read_while_isolated, "with isolation on, the table was read here"
    assert read_children.reads() == ["js.inputs"], "no one child read the node's inputs"
    assert len(handed) == 2, handed
    assert handed[0] == handed[1], "the node was handed other inputs with isolation on"
    assert json.loads(handed[0])["input_1"] == [7, 8], handed[0]


def test_every_read_kind_runs_the_same_function_in_a_child_and_in_process(read_children, monkeypatch):
    """A read runs the function ``kinds.KINDS`` names for its kind both
    ways: in a child the zygote forks when it is given the isolation, and in
    this process when it is not. The kind ``probe`` answers the process it
    ran in; the suite's zygote knows it too (conftest.py)."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads import kinds

    monkeypatch.setitem(kinds.KINDS, "probe", lambda values, options, folder: ({"pid": os.getpid()}, []))

    in_a_child = reads.read("probe", [], isolation=read_children.config)
    here = reads.read("probe", [])
    try:
        assert read_children.reads() == ["probe"], "no child made the read"
        assert isinstance(in_a_child.json.get("pid"), int), in_a_child.json
        assert in_a_child.json["pid"] != os.getpid(), "the read was made in this process"
        assert here.json == {"pid": os.getpid()}
        assert in_a_child.files == here.files == []
    finally:
        in_a_child.close()
        here.close()


def test_a_server_with_isolation_on_opens_no_raster_itself(read_children):
    """With its isolation on, the sandbox's own opening of a raster is
    refused (``geo_open.ReadInAChild``), while the read ``artifact.raster``
    serves the raster's cells from a child."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads import geo_open

    path = _cells_tif(read_children.folder / "cells.tif")
    art_id = _stored(path)

    with pytest.raises(geo_open.ReadInAChild):
        geo_open.raster(str(path))
    result = reads.read(
        "artifact.raster", [reads.artifact(art_id)], {"name": art_id}, isolation=read_children.config,
    )
    try:
        with result.open(reads.RASTER_FILE) as handle:
            payload = handle.read()
    finally:
        result.close()

    assert _cells(payload) == [[CELL] * 4] * 3
    assert read_children.reads() == ["artifact.raster"], "no child read the raster"


def test_a_route_that_would_open_a_raster_itself_answers_an_error(monkeypatch, tmp_path):
    """Every route of the sandbox answers 500 ``read-in-a-child``, and opens
    nothing, when it reaches a raster's opening outside ``reads.read`` while
    the sandbox's isolation is on."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import geo_open

    answering = api._no_read_made_here(lambda: None).__code__
    routes = {
        endpoint: view for endpoint, view in api.app.view_functions.items()
        if getattr(view, "__module__", None) == api.__name__
    }
    assert {"get_artifact", "get_raster"} <= set(routes), sorted(routes)
    unanswered = sorted(endpoint for endpoint, view in routes.items() if view.__code__ is not answering)
    assert unanswered == [], f"routes that would open a raster themselves: {unanswered}"

    path = _cells_tif(tmp_path / "cells.tif")
    monkeypatch.setattr(api, "_isolation_state", ("isolation", "on"))
    opened = []
    view = api._no_read_made_here(lambda: opened.append(geo_open.raster(str(path))))
    with api.app.test_request_context("/a-route"):
        response, status = view()

    assert status == 500
    assert response.get_json()["error"] == "read-in-a-child"
    assert opened == []


def test_a_stored_raster_gdal_cannot_open_answers_422_with_isolation_off_too(workspace, monkeypatch):
    """With isolation off, ``/raster`` of a stored raster whose file holds no
    raster any more answers 422 ``unreadable`` with GDAL's words, as a read
    in a child answers it."""
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)
    path = _cells_tif(workspace / "cells.tif")
    art_id = _stored(path)
    path.write_bytes(b"no cells here")

    status, payload = _raster(art_id)

    assert status == 422, payload[:500]
    assert json.loads(payload)["error"] == "unreadable", payload[:500]


@pytest.mark.parametrize("made", ["no-file", "a-link"])
def test_a_reads_file_that_cannot_be_opened_answers_read_failed(tmp_path, made):
    """A route's answer of a file its read did not make, or made as a link,
    is 500 ``read-failed``, and the read's folder goes at once."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api

    folder = tmp_path / "read"
    folder.mkdir()
    files = []
    if made == "a-link":
        (tmp_path / "elsewhere.tif").write_bytes(b"cells")
        os.symlink(tmp_path / "elsewhere.tif", folder / reads.RASTER_FILE)
        files = [{"name": reads.RASTER_FILE, "size": 5, "media_type": "image/tiff"}]
    result = reads.ReadResult(str(folder), None, files)

    with api.app.test_request_context("/raster"):
        response, status = api._streamed(result, reads.RASTER_FILE, mimetype="image/tiff")

    assert status == 500
    assert response.get_json()["error"] == "read-failed"
    assert not folder.exists(), "the read's folder is still there"


@pytest.mark.parametrize("error", ["EMFILE", "ENFILE", "ENOMEM", "ENOTCONN"])
def test_a_reads_file_that_cannot_be_opened_now_answers_503(monkeypatch, tmp_path, error):
    """A route's answer of a file its read made that cannot be opened now,
    out of open files or of memory, or a bucket's mount gone, is 503
    ``runner-unavailable``, as a read that cannot be made now is, in words
    that say why, and the read's folder goes at once. The open is this
    server's own, so an ``ENOMEM`` there is not marked as a read that ran out
    of memory: its ``meta`` is empty."""
    import errno

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util import output_files

    number = getattr(errno, error)
    folder = tmp_path / "read"
    folder.mkdir()
    (folder / reads.RASTER_FILE).write_bytes(b"cells")
    result = reads.ReadResult(str(folder), None, [{"name": reads.RASTER_FILE, "size": 5, "media_type": "image/tiff"}])

    def unopened(*_args, **_kwargs):
        raise OSError(number, os.strerror(number))

    monkeypatch.setattr(output_files, "open_regular_file", unopened)
    with api.app.test_request_context("/raster"):
        response, status = api._streamed(result, reads.RASTER_FILE, mimetype="image/tiff")

    assert (status, response.get_json()["error"]) == (503, "runner-unavailable"), response.get_json()
    assert response.get_json()["message"] == f"What this read made could not be opened now: {os.strerror(number)}"
    assert response.get_json()["meta"] is None, response.get_json()
    assert not folder.exists(), "the read's folder is still there"


def test_a_streamed_reads_folder_is_gone_once_its_response_exists(tmp_path):
    """A route's answer of a file its read made is streamed from that file,
    open, and the read's folder is gone once the response exists, before
    any of it is sent: a response that ends early leaves nothing behind. The
    response still sends the whole file."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api

    folder = tmp_path / "read"
    folder.mkdir()
    # Three chunks of a streamed read.
    cells = bytes(range(256)) * (2 * reads.CHUNK_BYTES // 256 + 1)
    (folder / reads.RASTER_FILE).write_bytes(cells)
    result = reads.ReadResult(
        str(folder), None, [{"name": reads.RASTER_FILE, "size": len(cells), "media_type": "image/tiff"}],
    )

    with api.app.test_request_context("/raster"):
        response = api._streamed(result, reads.RASTER_FILE, mimetype="image/tiff")
    try:
        assert not folder.exists(), "the read's folder is still there once its response exists"
        assert response.mimetype == "image/tiff"
        assert b"".join(response.response) == cells
    finally:
        response.close()


def _recorded_extents(monkeypatch):
    """The values each ``dataset.extent`` read is made of, in order, with
    this sandbox's isolation off and no state, catalog or test folder named
    in its environment."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import kinds

    for name in ("CURIO_STATE_DIR", "CURIO_CATALOG_ROOT", "CURIO_TESTING"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(api, "_isolation_state", False)
    made, real_extent = [], kinds.KINDS["dataset.extent"]

    def recorded(values, options, folder):
        made.append(values)
        return real_extent(values, options, folder)

    monkeypatch.setitem(kinds.KINDS, "dataset.extent", recorded)
    return made


def _backends_extent(path):
    """What ``/read`` answers the backend's ``dataset.extent`` of the file at
    *path*: its status, its body."""
    from utk_curio.sandbox.app import api

    response = api.app.test_client().post("/read", json={
        "kind": "dataset.extent", "files": [{"path": str(path)}], "options": {"format": "geotiff"},
    })
    try:
        return response.status_code, response.get_json()
    finally:
        response.close()


@pytest.mark.parametrize("named", ["in-the-catalog", "in-workspace-data", "outside-the-read-folders", "a-link"])
def test_the_backends_read_is_made_only_of_a_file_in_the_folders_reads_come_from(workspace, monkeypatch, named):
    """``/read`` makes the backend's read of a file in the Data Catalog's
    folder or in Workspace data (``data/`` in the launch folder, with the
    store elsewhere), and refuses, 403, reading nothing, a file outside the
    folders reads come from, and a link, even one there to a file there."""
    made = _recorded_extents(monkeypatch)
    catalog = workspace / "datasets"
    catalog.mkdir()
    source = _cells_tif(catalog / "cells.tif")
    if named == "in-workspace-data":
        monkeypatch.setenv("CURIO_SHARED_DATA", str(workspace / "store"))
        (workspace / "data").mkdir(exist_ok=True)
        source = _cells_tif(workspace / "data" / "cells.tif")
    elif named == "outside-the-read-folders":
        elsewhere = workspace / "elsewhere"
        elsewhere.mkdir()
        source = _cells_tif(elsewhere / "cells.tif")
    elif named == "a-link":
        os.symlink(source, catalog / "link.tif")
        source = catalog / "link.tif"

    status, body = _backends_extent(source)

    if named in ("in-the-catalog", "in-workspace-data"):
        assert status == 200, body
        assert len(body["json"]) == 4, body
        assert len(made) == 1
        return
    assert status == 403, body
    assert body["error"] == named, body
    assert made == [], "the file was read"


def test_the_backends_read_stages_the_file_its_check_passed(workspace, monkeypatch):
    """The file ``/read`` reads is the one its check passed: named through a
    linked folder and ``..``, it is read at its real path, each link on the
    way followed once, by the check, and not again as the read is made."""
    made = _recorded_extents(monkeypatch)
    catalog = workspace / "datasets"
    (catalog / "real" / "inner").mkdir(parents=True)
    source = _cells_tif(catalog / "real" / "cells.tif")
    os.symlink(catalog / "real" / "inner", catalog / "hop")
    named = os.path.join(str(catalog / "hop"), os.pardir, "cells.tif")

    status, body = _backends_extent(named)

    assert status == 200, body
    assert len(made) == 1, made
    read_at = made[0][0]
    assert read_at == os.path.realpath(source), f"the read was made at {read_at}, not at the path its check passed"
    assert os.path.realpath(read_at) == read_at, f"{read_at} holds a link or a step up"


def _named_collection(name):
    """A FeatureCollection of one point in Web Mercator that names its
    coordinate system *name*."""
    return {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": name}},
        "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [-9754000.0, 5143000.0]},
                      "properties": {"stop": "alpha"}}],
    }


def test_a_server_with_isolation_on_reads_no_vector_file_itself(monkeypatch, tmp_path):
    """With its isolation on, the sandbox's own reading of a GeoJSON file,
    node code's read of a catalog's among them, and its turning of a frame
    into another coordinate system are refused (``geo_open.ReadInAChild``),
    as its opening of a raster is, and so are its reads of a GeoParquet
    file, a catalog's Parquet, a dataset's and a collection's index, and its
    naming of the EPSG code of a layer's coordinate system; rows kept from a
    page still take the coordinate system their authority code names."""
    import geopandas as gpd
    from shapely.geometry import Point

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import catalog_helpers, feature_edits, parsers
    from utk_curio.sandbox.util.collections import make_collection_helpers

    path = tmp_path / "stops.geojson"
    geoparquet = tmp_path / "stops.parquet"
    frame = gpd.GeoDataFrame({"stop": ["alpha"]}, geometry=[Point(-87.63, 41.88)], crs="EPSG:4326")
    frame.to_file(path, driver="GeoJSON")
    frame.to_parquet(geoparquet)
    load_collection = make_collection_helpers(
        lambda _id: str(geoparquet), {"stops": {"objects": str(tmp_path), "kind": "image"}}, None,
    )["curio_load_collection"]
    monkeypatch.setattr(api, "_isolation_state", ("isolation", "on"))

    with pytest.raises(geo_open.ReadInAChild):
        geo_open.vector(str(path))
    with pytest.raises(geo_open.ReadInAChild):
        catalog_helpers.read_dataset(str(path), "geojson")
    with pytest.raises(geo_open.ReadInAChild):
        geo_open.in_crs(frame, 3857)
    with pytest.raises(geo_open.ReadInAChild):
        catalog_helpers._read_parquet(str(geoparquet))
    with pytest.raises(geo_open.ReadInAChild):
        parsers.load_dataset_parquet(str(geoparquet))
    with pytest.raises(geo_open.ReadInAChild):
        load_collection("stops")
    with pytest.raises(geo_open.ReadInAChild):
        feature_edits._geojson_crs("EPSG:3857")
    kept = api.stored_frame({"dataType": "geodataframe", "data": _named_collection("EPSG:3857")})

    assert kept.crs is not None and kept.crs.to_epsg() == 3857, kept.crs


def test_a_layers_named_system_is_built_from_its_authority_code_only(monkeypatch, tmp_path):
    """Rows kept from a page whose FeatureCollection names its coordinate
    system by an authority code (``EPSG:3857``) are in that system, and rows
    that name it by a PROJ string are in none, as before. Each place that
    sets a layer's coordinate system from what its value names builds it
    through ``geo_open.authority_crs``: rows kept from a page, an input's
    stored layer, a layer record, a scenario's layer and an Autark raster's
    grid. The first four read in a sandbox whose isolation is on, as with
    it off; the grid is written to a file, which such a sandbox opens only
    in a read's own process, so it is written here with isolation off."""
    import copy

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import input_layers, rasters, scenario_stack, stored_inputs

    from .test_rasters import cases

    built = []
    real = getattr(geo_open, "authority_crs", None)

    def authority_crs(name):
        built.append(name)
        return real(name)

    monkeypatch.setattr(geo_open, "authority_crs", authority_crs, raising=False)
    monkeypatch.setattr(api, "_isolation_state", ("isolation", "on"))
    mercator, proj_string = "EPSG:3857", "+proj=merc +datum=WGS84 +units=m +no_defs"

    kept = {
        name: api.stored_frame({"dataType": "geodataframe", "data": _named_collection(name)}).crs
        for name in (mercator, proj_string)
    }
    assert kept[mercator] is not None and kept[mercator].to_epsg() == 3857, kept
    assert kept[proj_string] is None, kept
    assert built == [mercator], "rows kept from a page took their system other than through geo_open.authority_crs"

    envelope = {"dataType": "geodataframe", "data": _named_collection(mercator)}
    grid = copy.deepcopy(cases()[0]["envelope"])
    grid["data"]["grid"]["crs"] = "EPSG:32616"
    places = {
        "an input's stored layer": lambda: stored_inputs.read_element(envelope),
        "a layer record": lambda: input_layers._frame_of_record({"geojson": _named_collection(mercator)}),
        "a scenario's layer": lambda: scenario_stack._unwrap(envelope),
        "an Autark raster's grid": lambda: rasters.raster_from_envelope(grid, tmp_path / "grids"),
    }
    named = {}
    for place, read in places.items():
        built.clear()
        if place == "an Autark raster's grid":
            monkeypatch.setattr(api, "_isolation_state", False)
        value = read()
        try:
            named[place] = (value.crs.to_epsg() if value.crs is not None else None, list(built))
        finally:
            if hasattr(value, "close"):
                value.close()

    assert named == {
        "an input's stored layer": (3857, [mercator]),
        "a layer record": (3857, [mercator]),
        "a scenario's layer": (3857, [mercator]),
        "an Autark raster's grid": (32616, ["EPSG:32616"]),
    }


@pytest.mark.parametrize("text,handed", [
    ('{"input_0": [1, 2.5e+3, NaN, -Infinity, "a\\"b\\u2028"], "input_1": null}', True),
    ('{"input_0": 1}; process.exit(7)', False),
    ('{"input_0": `${process.pid}`}', False),
    ('{"input_0": 1}\n// a comment', False),
    ('{"input_0": truefalse}', False),
    ('{"input_0": 1true}', False),
], ids=["json", "a-statement", "a-template", "a-comment", "two-words-as-one", "a-number-and-a-word-as-one"])
def test_a_javascript_nodes_inputs_as_a_read_prepared_them_reach_node_only_as_plain_json(
    monkeypatch, tmp_path, text, handed,
):
    """The text a read prepared of a JavaScript node's inputs is handed to
    Node only when it holds nothing but JSON's parts (strings, numbers, NaN
    and Infinity among them, literals, punctuation and white space), with
    each input that holds a value told from one that holds none; text that
    holds anything else fails the node before Node starts."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import worker
    from utk_curio.sandbox.util.stored_inputs import InputNotLoaded

    folder = tmp_path / "read"
    folder.mkdir()
    (folder / reads.INPUTS_FILE).write_text(text, encoding="utf-8")
    made = reads.ReadResult(str(folder), {"held": {"input_0": True, "input_1": False}}, [
        {"name": reads.INPUTS_FILE, "size": len(text.encode("utf-8")), "media_type": "application/json"},
    ])
    monkeypatch.setattr(reads, "read", lambda *args, **kwargs: made)

    try:
        inputs, prepared = worker._js_inputs_in_a_child("1700000000000_5a7ed0b1", "", None, None, None, object())
    except InputNotLoaded as refused:
        outcome = str(refused)
    else:
        outcome = (sorted(inputs), inputs["input_0"] is not None, inputs["input_1"], prepared)

    if handed:
        assert outcome == (["input_0", "input_1"], True, None, text), outcome
    else:
        assert isinstance(outcome, str) and outcome.startswith("This node's input could not be loaded: "), outcome


@pytest.mark.parametrize("kept", ["in-the-store", "a-saved-output"])
def test_a_nodes_json_input_is_staged_for_its_run_with_none_of_it_parsed_here(workspace, scratch, monkeypatch, kept):
    """A list a run reads as its one input, a stored output or a dataflow's
    saved output kept compressed, is staged for the run's own process as the
    JSON it holds, which that process parses: none of it is parsed here."""
    import zlib

    from utk_curio.sandbox.util import staging
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    value = [{"stop": f"{index:05d}", "riders": index} for index in range(1000)]
    saved_paths = None
    if kept == "in-the-store":
        art_id = save_to_duckdb(value)
    else:
        art_id = "1700000000000_5a7ed0b2"
        saved = workspace / "saved" / f"{art_id}.json.zlib"
        saved.parent.mkdir()
        saved.write_bytes(zlib.compress(json.dumps(value).encode("utf-8")))
        saved_paths = {art_id: {"path": str(saved), "dataType": "list"}}
    parsed = _parses_of(value, monkeypatch)

    spec = staging.stage_input(art_id, scratch, saved_paths=saved_paths)
    parsed_here = list(parsed)

    assert parsed_here == [], "the run's input was parsed here to stage it"
    assert spec == {"kind": "json", "file": "in.json", "stored": True}, spec
    assert json.loads((scratch / spec["file"]).read_text(encoding="utf-8")) == value


def test_a_server_with_isolation_on_reads_no_stored_list_or_dict_itself(workspace, monkeypatch, tmp_path):
    """With its isolation on, the sandbox's own parse of the JSON of a
    node's list or dict, stored, kept in its row as rows kept it before the
    store kept it in a file, or a dataflow's saved output, whatever its
    file's name, is refused (``geo_open.ReadInAChild``), as its opening of
    a raster is, while a plain table is still read here. The backend's
    isolation alone refuses no such parse."""
    import pandas as pd

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.db import get_connection

    listed = parsers.save_to_duckdb([1, 2])
    table = parsers.save_to_duckdb(pd.DataFrame({"a": [1, 2]}))
    in_its_row = "1700000000000_5a7ed0b4"
    get_connection().execute(
        "INSERT INTO artifacts (id, kind, value_json) VALUES (?, 'list', ?)", [in_its_row, "[1, 2]"],
    )
    saved = tmp_path / "1700000000000_5a7ed0b3.json"
    saved.write_text("[1, 2]", encoding="utf-8")
    named_otherwise = tmp_path / "rows.data"
    named_otherwise.write_text("[1, 2]", encoding="utf-8")
    monkeypatch.setitem(geo_open._servers, "backend", lambda: True)
    monkeypatch.setattr(api, "_isolation_state", False)
    read_under_the_backends_isolation = parsers.load_from_duckdb(listed)
    monkeypatch.setattr(api, "_isolation_state", ("isolation", "on"))

    with pytest.raises(geo_open.ReadInAChild):
        parsers.load_from_duckdb(listed)
    with pytest.raises(geo_open.ReadInAChild):
        parsers.load_saved_output(str(saved), "1700000000000_5a7ed0b3")
    with pytest.raises(geo_open.ReadInAChild):
        parsers.load_from_duckdb(in_its_row)
    with pytest.raises(geo_open.ReadInAChild):
        parsers.load_saved_output(str(named_otherwise), "1700000000000_5a7ed0b5")
    assert list(parsers.load_from_duckdb(table)["a"]) == [1, 2]
    assert read_under_the_backends_isolation == [1, 2]


def test_a_read_takes_its_file_without_following_links(tmp_path, monkeypatch):
    """A thumbnail the backend asks ``/read`` for, of a file of an account's
    media folder that is a link, answers 422 ``unreadable``: the read takes
    its file open below the folder it names without following a link, and
    draws nothing, neither the picture the link leads to nor any other."""
    from PIL import Image

    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.app.api import HELD_READS
    from utk_curio.sandbox.reads import kinds

    assert "media.thumbnail" in HELD_READS
    monkeypatch.setattr(api, "_isolation_state", False)
    drawn = []

    def draw(values, options, folder):
        drawn.append(values)
        return {}, []

    monkeypatch.setitem(kinds.KINDS, "media.thumbnail", draw)
    beneath = tmp_path / "exec-scratch"
    media = beneath / "users" / "7" / "media"
    media.mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    Image.new("RGB", (8, 8), (200, 30, 30)).save(elsewhere / "picture.jpg", "JPEG")
    os.symlink(elsewhere / "picture.jpg", media / "picture.jpg")

    response = api.app.test_client().post("/read", json={
        "kind": "media.thumbnail", "files": [{"path": str(media / "picture.jpg"), "beneath": str(beneath)}],
        "options": {"kind": "image"},
    })
    try:
        status, body = response.status_code, response.get_json()
    finally:
        response.close()

    assert status == 422, body
    assert body["error"] == "unreadable", body
    assert drawn == [], "a picture was drawn"


def _a_file_staged_by_a_copy_that_meets(workspace, monkeypatch, where, number):
    """``cells.tif`` in the Data Catalog's folder, whose link into a read's
    or a run's folder is refused as one across file systems, so it is
    staged by a copy (``staging._link_or_copy``), which meets the error
    *number* where *where* says: ``its-file``, the open of ``cells.tif``;
    ``its-copy``, the open of its copy in that folder; ``its-write``, a
    write of that copy. Every other open is made as it was. Returns the
    file's path."""
    import builtins
    import errno
    import io
    import shutil

    from utk_curio.sandbox.util import staging

    catalog = workspace / "datasets"
    catalog.mkdir()
    source = _cells_tif(catalog / "cells.tif")
    named = os.path.realpath(source)

    class Unwritten(io.BytesIO):
        def write(self, _data):
            raise OSError(number, os.strerror(number))

    def no_link(*_args, **_kwargs):
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

    def opened(path, mode="r", *args, **kwargs):
        if isinstance(path, (str, os.PathLike)):
            real = os.path.realpath(path)
            if where == "its-file" and real == named and "r" in mode:
                raise OSError(number, os.strerror(number), os.fspath(path))
            if real != named and os.path.basename(real) == "cells.tif" and "w" in mode:
                if where == "its-copy":
                    raise OSError(number, os.strerror(number), os.fspath(path))
                if where == "its-write":
                    return Unwritten()
        return builtins.open(path, mode, *args, **kwargs)

    monkeypatch.setattr(os, "link", no_link)
    # Each module's own name is looked up before the builtin: the copy a
    # read makes here, and the one shutil makes for a node run.
    monkeypatch.setattr(staging, "open", opened, raising=False)
    monkeypatch.setattr(shutil, "open", opened, raising=False)
    return source


def _a_read_of(workspace, source):
    """The read ``dataset.extent`` of the file *source*, named by its path,
    made with isolation on, its file staged for its process
    (``reads._staged``): what it raised."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import runner

    config = runner.IsolationConfig(socket_path=str(workspace / "exec.sock"), limits={}, wall_timeout=5)
    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("dataset.extent", [reads.file(source)], {"format": "geotiff"}, isolation=config)
    return refused.value


@pytest.mark.parametrize("where, error", [
    ("its-file", "EMFILE"), ("its-file", "ENFILE"), ("its-file", "ENOMEM"), ("its-file", "ENOTCONN"),
    ("its-copy", "ENOSPC"), ("its-copy", "EACCES"), ("its-write", "ENOSPC"), ("its-write", "EIO"),
])
def test_a_reads_file_that_cannot_be_staged_now_refuses_it_503(workspace, monkeypatch, where, error):
    """With isolation on, a read of a file it names by its path, staged for
    its process by a copy, is refused as a read that cannot be made now, 503
    ``runner-unavailable``, in words that say why, when the file cannot be
    opened now, out of open files or memory, or a bucket's mount gone, and
    when its copy, the server's own, cannot be made or written, an
    ``OSError`` whatever its number: neither says anything of the file, and
    asking again can read it. Both opens are this server's own, so an
    ``ENOMEM`` there is not marked as a read that ran out of memory: the
    refusal's ``meta`` is empty."""
    import errno

    number = getattr(errno, error)
    source = _a_file_staged_by_a_copy_that_meets(workspace, monkeypatch, where, number)

    refused = _a_read_of(workspace, source)

    assert (refused.status, refused.code) == (503, "runner-unavailable"), str(refused)
    said = "cells.tif could not be opened now" if where == "its-file" else (
        "Could not make a copy of cells.tif for this read"
    )
    assert str(refused) == f"{said}: {os.strerror(number)}"
    assert refused.meta is None, refused.meta


@pytest.mark.parametrize("error", ["EACCES", "EIO"])
def test_a_reads_file_that_cannot_be_opened_for_a_reason_of_its_own_is_not_there(workspace, monkeypatch, error):
    """With isolation on, a read of a file it names by its path, whose open
    for its copy fails for a reason of its own, a permission or an input or
    output error, is refused 404, as a file that is not there: only an open
    that cannot be made now, or a failure of the copy, refuses it 503."""
    import errno

    number = getattr(errno, error)
    source = _a_file_staged_by_a_copy_that_meets(workspace, monkeypatch, "its-file", number)

    refused = _a_read_of(workspace, source)

    assert (refused.status, refused.code, str(refused)) == (404, "not-found", "cells.tif is not there.")


@pytest.mark.parametrize("where, error", [("its-file", "EMFILE"), ("its-copy", "ENOSPC"), ("its-write", "EIO")])
def test_a_node_runs_file_that_cannot_be_staged_is_left_out_of_its_mapping(workspace, monkeypatch, where, error):
    """A node run's file that cannot be staged by its copy, whatever the
    error, is left out of the mapping its run receives, whose
    ``curio_data_path`` then says it is not there: only a read is refused
    503."""
    import errno

    from utk_curio.sandbox.util import staging

    number = getattr(errno, error)
    source = _a_file_staged_by_a_copy_that_meets(workspace, monkeypatch, where, number)
    run = workspace / "run"
    run.mkdir()

    assert staging.stage_dataset_paths({"cells": str(source)}, run) == {}


#: The file each read below names by its path, and the read's options.
READS_BY_PATH = {"json.preview": ("rows.json", {"rowLimit": 50}), "geo.geojson": ("cells.parquet", {})}


def _a_read_here_whose_open_meets(workspace, monkeypatch, kind, number):
    """The read *kind* of a file it names by its path, made with isolation
    off, so in this process, whose open of that file meets the error
    *number*: a JSON dataset's preview opens it with Python, which names the
    file in its error, and Export's GeoJSON with Arrow, which names it in
    its words alone (``geo_open.geoframe``). Every other file is opened as
    it was. Returns the status, code and words of the refusal it raised,
    else its answer."""
    import pathlib

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import geo_open

    monkeypatch.setattr(api, "_isolation_state", False)
    name, options = READS_BY_PATH[kind]
    source = workspace / name
    if kind == "geo.geojson":
        _a_geo_table().to_parquet(source)

        def as_arrow_raises(path, **_options):
            detail = f"[errno {number}] {os.strerror(number)}"
            raise OSError(number, f"Failed to open local file '{path}'. Detail: {detail}")

        monkeypatch.setattr(geo_open, "geoframe", as_arrow_raises)
    else:
        source.write_text('[{"stop": "alpha"}]', encoding="utf-8")
        real_open = pathlib.Path.open

        def opened(self, *args, **kwargs):
            if self.name == name:
                raise OSError(number, os.strerror(number), str(self))
            return real_open(self, *args, **kwargs)

        # The store's reader of a list or dict opens the file first.
        monkeypatch.setattr(pathlib.Path, "open", opened)
    try:
        result = reads.read(kind, [reads.file(source)], options)
    except reads.ReadRefused as refused:
        return refused.status, refused.code, str(refused)
    try:
        return result.json
    finally:
        result.close()


@pytest.mark.parametrize("error", ["EMFILE", "ENFILE", "ENOMEM", "ENOTCONN"])
@pytest.mark.parametrize("kind", list(READS_BY_PATH))
def test_a_read_by_path_whose_file_cannot_be_opened_now_is_refused_503_with_isolation_off(
    workspace, monkeypatch, kind, error,
):
    """With isolation off, a read of a file it names by its path opens the
    file in this process. An open that cannot be made now, out of open
    files or memory, or a bucket's mount gone, is refused as a read that
    cannot be made now, 503 ``runner-unavailable``, as it is with isolation
    on, in words that say why and name no folder: Export's read of a
    GeoParquet file it could not open now does not answer it as a file
    geopandas does not read, which Export sends as CSV."""
    import errno

    number = getattr(errno, error)

    answered = _a_read_here_whose_open_meets(workspace, monkeypatch, kind, number)

    said = "rows.json could not be opened now: " if kind == "json.preview" else (
        "A file of this read could not be opened now: "
        f"Failed to open local file 'cells.parquet'. Detail: [errno {number}] "
    )
    assert answered == (503, "runner-unavailable", said + os.strerror(number))


@pytest.mark.parametrize("error", ["EIO", "EACCES"])
@pytest.mark.parametrize("kind", list(READS_BY_PATH))
def test_a_read_by_path_whose_open_fails_for_a_reason_of_its_own_keeps_its_answer_with_isolation_off(
    workspace, monkeypatch, kind, error,
):
    """With isolation off, a read of a file it names by its path whose open
    fails for a reason of its own, an input or output error or a
    permission, keeps its answer: a JSON dataset's preview 500 with the
    error, naming no folder, and Export's GeoJSON a file geopandas does not
    read. Only an open that cannot be made now is refused 503."""
    import errno

    number = getattr(errno, error)

    answered = _a_read_here_whose_open_meets(workspace, monkeypatch, kind, number)

    if kind == "geo.geojson":
        assert answered == {"geo": False}
    else:
        failed = OSError(number, os.strerror(number), "rows.json")
        assert answered == (500, type(failed).__name__, str(failed))


def _a_stored_geo_table(folder):
    """A geo table in the store, read as ``/get`` reads it: the read's
    inputs and options."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(_a_geo_table())
    return [reads.artifact(art_id)], {"filename": art_id}


def _a_javascript_nodes_input(folder):
    """A JavaScript node's one input, a table in the store: the read's
    inputs and options."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    table_id = save_to_duckdb(_a_table(), session_id="mine")
    return [reads.node_input([{"path": table_id}], "outputs", session_id="mine")], {
        "slots": [0], "dataType": "outputs",
    }


def _a_javascript_nodes_features(folder):
    """A JavaScript node's stored dict, a FeatureCollection, which it saves
    as a geo table of its own, written by Arrow: the read's inputs and
    options."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(json.loads(_a_geo_table().to_json()), session_id="mine")
    return [reads.artifact(art_id, session_id="mine")], {}


def _a_javascript_nodes_list_of_objects(folder):
    """A JavaScript node's stored list of objects, which it saves as a
    table of its own, written by DuckDB: the read's inputs and options."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb([{"stop": "alpha"}, {"stop": "beta"}], session_id="mine")
    return [reads.artifact(art_id, session_id="mine")], {}


def _a_javascript_nodes_result_line(folder):
    """A JavaScript node's result line of another layout than its wrapper
    writes, which holds a value: the read's inputs and options."""
    from utk_curio.sandbox import reads

    return [reads.bytes_file(b'{"value": [1, 2], "success": true, "logs": []}')], {}


def _a_geoparquet_file(folder):
    """A GeoParquet file of two points: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "stops.parquet"
    _a_geo_table().to_parquet(path)
    return [reads.file(path)], {}


def _a_parquet_file(folder):
    """A Parquet file of a table that is no geo table, whose Export is its
    CSV: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "trees.parquet"
    _a_table().to_parquet(path)
    return [reads.file(path)], {}


def _a_parquet_files_first_rows(folder):
    """The first row of a Parquet file of a table, as the agents read it:
    the read's inputs and options."""
    inputs, _options = _a_parquet_file(folder)
    return inputs, {"limit": 1}


def _a_stored_tables_match(folder):
    """The key values of a stored table's rows a condition holds, as an
    agent's selection asks for them: the read's inputs and options."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(_a_table())
    return [reads.artifact(art_id)], {"field": "a", "where": {"column": "a", "op": ">", "value": 0}}


def _a_stored_tables_checks(folder):
    """What a check of a stored table's values answers, as an agent's
    ``node.check`` asks for it: the read's inputs and options."""
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(_a_table())
    return [reads.artifact(art_id)], {"checks": [{"check": "range", "column": "a", "min": 0}]}


def _a_maps_network(folder):
    """Where the lines a map draws from a node's stored input do not join, as
    an agent's ``network.check`` asks for it: the read's inputs and options."""
    import geopandas as gpd
    from shapely.geometry import LineString

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    lines = [LineString([(-87.63, 41.87), (-87.62, 41.87)]), LineString([(-87.625, 41.871), (-87.625, 41.88)])]
    art_id = save_to_duckdb(gpd.GeoDataFrame({"line": ["a", "b"]}, geometry=lines, crs=4326), session_id="mine")
    return [reads.node_input(art_id, "geodataframe", session_id="mine")], {
        "slots": [0], "dataType": "geodataframe", "oneTable": [True], "layers": [{"table": "input_0", "selects": "line"}],
        "check": {},
    }


def _a_json_file(folder):
    """A JSON dataset of two rows: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "rows.json"
    path.write_text('[{"stop": "alpha"}, {"stop": "beta"}]', encoding="utf-8")
    return [reads.file(path)], {}


def _a_layer_group_of_a_table(folder):
    """A layer group of one layer, a CSV table, ``trees.csv``, whose Export
    is a zip: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "trees.csv"
    _a_table().to_csv(path, index=False)
    return [reads.file(path)], {"of": "layers", "layers": [{"name": "trees", "format": "csv"}]}


def _a_geopackage(folder):
    """A GeoPackage of one layer of two points: the read's inputs and
    options."""
    from utk_curio.sandbox import reads

    path = folder / "stops.gpkg"
    _a_geo_table().to_file(path, driver="GPKG", layer="stops")
    return [reads.file(path)], {}


def _an_openstreetmap_extract(folder):
    """The OpenStreetMap extract the examples read, ``back_bay.osm.pbf``:
    the read's inputs and options."""
    import pathlib

    from utk_curio.sandbox import reads

    data = pathlib.Path(__file__).resolve().parents[3] / "docs" / "examples" / "data"
    return [reads.file(data / "back_bay.osm.pbf")], {}


def _a_shapefile(folder):
    """A shapefile of two points, with the files beside it: the read's
    inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "stops.shp"
    _a_geo_table().to_file(path)
    return [reads.file(path)], {}


def _a_discovery_sources_geo_file(folder):
    """A Discovery source's one geo file, a GeoJSON of two points, to
    combine: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "stops.geojson"
    _a_geo_table().to_file(path, driver="GeoJSON")
    return [reads.file(path)], {
        "name": "stops", "captures": [], "files": [{"relpath": "stops.geojson", "values": {}}],
    }


def _a_carried_table(folder):
    """A copy's Parquet table whose one ``path`` lies in a run's own folder,
    to point at the folder of runs' folders of the account it goes into:
    the read's inputs and options."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.sandbox import reads

    path = folder / "carried.parquet"
    frame = os.path.join(str(folder), "media", "kept", "k" + "0" * 32, "frames", "0.jpg")
    pq.write_table(pa.table({"path": [frame]}), path)
    return [reads.file(path)], {"keptFolder": os.path.join(str(folder), "into", "kept")}


def _an_openstreetmap_layer(folder):
    """A layer Autark's loader wrote for a Discovery add, a GeoJSON of one
    road in its workspace's World Mercator: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "roads.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"highway": "primary", "maxspeed": "45 mph"},
        "geometry": {"type": "LineString", "coordinates": [[-9754000.0, 5113000.0], [-9755000.0, 5114000.0]]},
    }]}), encoding="utf-8")
    return [reads.file(path)], {"wgs84": False}


def _a_gtfs_feeds_stops(folder):
    """A GTFS feed's ``stops.txt`` of two stops, which its read writes as
    points: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "stops.txt"
    path.write_text("stop_id,stop_lat,stop_lon\n0042,41.885737,-87.630886\n0043,41.8857,-87.629\n", encoding="utf-8")
    return [reads.file(path)], {"name": "stops"}


def _a_gtfs_feeds_routes(folder):
    """A GTFS feed's ``routes.txt`` of two routes, which its read writes as
    a table: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "routes.txt"
    path.write_text("route_id,route_short_name\n0042,Red\n0043,Blue\n", encoding="utf-8")
    return [reads.file(path)], {"name": "routes"}


def _a_gtfs_feeds_shapes(folder):
    """A GTFS feed's ``shapes.txt`` of one shape of two points, which its
    read writes as a line: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "shapes.txt"
    path.write_text(
        "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n0042,41.885737,-87.630886,1\n0042,41.8857,-87.629,2\n",
        encoding="utf-8",
    )
    return [reads.file(path)], {"name": "shapes"}


def _a_discovery_sources_csv_file(folder):
    """A Discovery source's one CSV file of two rows, to combine into a
    table: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "rides.csv"
    path.write_text("stop,riders\n0042,3\n0043,5\n", encoding="utf-8")
    return [reads.file(path)], {
        "name": "rides", "format": "csv", "captures": [], "files": [{"relpath": "rides.csv", "values": {}}],
    }


def _a_collections_index_and_its_table(folder):
    """A collection's index of two frames before its join, and its metadata
    table, which says where each was, so its read writes the index as
    GeoParquet: the read's inputs and options."""
    import pandas as pd

    from utk_curio.sandbox import reads

    index = folder / "unjoined.parquet"
    pd.DataFrame({
        "name": ["f_1.jpg", "f_2.jpg"], "kind": ["image", "image"], "bytes": [3, 3], "probe_error": [None, None],
    }).to_parquet(index, index=False)
    table = folder / "telemetry.csv"
    table.write_text("file_name,lat,lon\nf_1.jpg,41.88,-87.63\nf_2.jpg,41.89,-87.62\n", encoding="utf-8")
    return [reads.file(index), reads.file(table)], {
        "name": "Frames", "on": "file_name", "captures": [], "tables": [{"relpath": "telemetry.csv", "values": {}}],
        "columns": ["name", "kind", "bytes", "probe_error"], "kind": "frames", "maxTableBytes": 1 << 20,
    }


def _a_json_lines_file(folder):
    """A Discovery source's JSON Lines file of two lines, whose read writes
    their rows as one Parquet part: the read's inputs and options."""
    from utk_curio.sandbox import reads

    path = folder / "log.jsonl"
    path.write_text('{"n": 1}\n{"n": 2}\n', encoding="utf-8")
    return [reads.file(path)], {
        "relpath": "log.jsonl", "options": {}, "offset": 0, "line": 0,
        "rowsPerPart": 100, "bytesPerPart": 1 << 20, "maxLineBytes": 1 << 10,
    }


def _a_remote_geoparquet_files_bytes(folder):
    """The bytes an area fetched of a remote GeoParquet file of two points
    in one row group: its end, which holds its footer and, the file being
    smaller than the end the reader reads first, all of it, and its row
    group's span. Its read writes the rows in the area as GeoParquet: the
    read's inputs and options."""
    import pyarrow.parquet as pq

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.reads.remote_parquet import row_group_span

    path = folder / "stops.parquet"
    _a_geo_table().to_parquet(path)
    blob = path.read_bytes()
    start, stop = row_group_span(pq.ParquetFile(path).metadata, 0)
    group = folder / "group.bin"
    group.write_bytes(blob[start:stop])
    return [reads.file(path), reads.file(group)], {"parts": [{
        "size": len(blob), "start": 0, "footer": 0, "groups": [[0, 1, start]], "box": [-180.0, -90.0, 180.0, 90.0],
    }]}


def _duckdbs_error(says, path, number, spills_in=None):
    """What DuckDB 1.5.3 raises when it could not do what *says* names to
    the file at *path*, for the error *number* (its ``LocalFileSystem``):
    for ``open``, ``write`` or ``fsync``, an ``IOException`` whose words
    name the file and end with the C library's for the error; for
    ``fsync-fatal``, the ``FatalException`` it raises for a sync's input or
    output error alone, whose words name neither; and as it writes it, for
    ``spill-folder`` and ``spill-open``, the ``IOException`` of its making
    of the folder it spills in, *spills_in*, or of its open of a file there
    to spill in, measured on macOS."""
    import duckdb

    if says == "fsync-fatal":
        return duckdb.FatalException("FATAL Error: fsync failed!")
    if says == "spill-folder":
        return duckdb.IOException(f'IO Error: Failed to create directory "{spills_in}": {os.strerror(number)}')
    if says == "spill-open":
        path = os.path.join(spills_in, "duckdb_temp_storage_S160K-0.tmp")
        says = "open"
    if says == "open":
        return duckdb.IOException(f'IO Error: Cannot open file "{path}": {os.strerror(number)}')
    return duckdb.IOException(f'IO Error: Could not {says} file "{path}": {os.strerror(number)}')


def _codecs_duckdb(wrapped):
    """DuckDB as ``codec`` names it, each connection it makes, the one a
    table with no geometry is written with among them
    (``codec._write_dataframe_parquet``), a JavaScript node's in the read
    ``js.dataset``, handed to *wrapped*, whose return stands in for it."""
    import duckdb

    class CodecsDuckDB:
        def __getattr__(self, attribute):
            return getattr(duckdb, attribute)

        @staticmethod
        def connect(*args, **kwargs):
            return wrapped(duckdb.connect(*args, **kwargs))

    return CodecsDuckDB()


def _a_read_whose_write_meets(workspace, monkeypatch, kind, made, name, number, *, duckdb_says="write"):
    """The read *kind* of what *made* makes in *workspace*, made with
    isolation off, so in this process, whose write of a file or a folder
    of its own named *name* (a pattern) meets the error *number*: a file
    Python writes as its bytes are written, a folder as it is made, a
    Parquet file as Arrow writes its bytes, in Arrow's words, and a table
    DuckDB writes as it is copied, a ``COPY`` of a Discovery job's DuckDB
    or the one a JavaScript node's table is written with
    (``codec._write_dataframe_parquet``), as DuckDB raises it, with no
    number: a write that failed, or with *duckdb_says* ``open``, an open of
    the table that failed, with ``fsync`` or ``fsync-fatal``, a sync of the
    table to the disk that failed, or with ``spill-folder`` or
    ``spill-open``, as DuckDB writes the table, its making of the folder it
    spills in, the one its connection names, or its open of a file there,
    that failed (:func:`_duckdbs_error`). Every other file
    and folder is written as it was. Returns the status, code and words of
    the refusal it raised, else its answer."""
    import builtins
    import fnmatch
    import io
    import re
    import tempfile

    import geopandas as gpd
    import pyarrow.parquet as pq

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import combine, imports, kinds
    from utk_curio.sandbox.util import codec

    monkeypatch.setattr(api, "_isolation_state", False)
    inputs, options = made(workspace)

    def named(path):
        return isinstance(path, (str, os.PathLike)) and fnmatch.fnmatch(os.path.basename(os.fspath(path)), name)

    class Unwritten(io.BytesIO):
        def write(self, _data):
            raise OSError(number, os.strerror(number))

    def opened(path, mode="r", *args, **kwargs):
        if named(path) and "w" in mode:
            return Unwritten()
        return builtins.open(path, mode, *args, **kwargs)

    real_mkdtemp, real_to_parquet, real_write_table = tempfile.mkdtemp, gpd.GeoDataFrame.to_parquet, pq.write_table
    real_writer = pq.ParquetWriter

    def mkdtemp(*args, **kwargs):
        prefix = kwargs.get("prefix", args[1] if len(args) > 1 else None)
        if isinstance(prefix, str) and fnmatch.fnmatch(prefix, name):
            raise OSError(number, os.strerror(number))
        return real_mkdtemp(*args, **kwargs)

    def to_parquet(self, path, *args, **kwargs):
        if named(path):
            raise OSError(number, f"Error writing bytes to file. Detail: [errno {number}] {os.strerror(number)}")
        return real_to_parquet(self, path, *args, **kwargs)

    def write_table(table, where, *args, **kwargs):
        if named(where):
            raise OSError(number, f"Error writing bytes to file. Detail: [errno {number}] {os.strerror(number)}")
        return real_write_table(table, where, *args, **kwargs)

    def parquet_writer(where, *args, **kwargs):
        if named(where):
            raise OSError(number, f"Error writing bytes to file. Detail: [errno {number}] {os.strerror(number)}")
        return real_writer(where, *args, **kwargs)

    real_connection = combine.duckdb_for_a_read

    class Copying:
        """A DuckDB connection a table is written with, a Discovery job's or
        the one a JavaScript node's table is written with, whose ``COPY`` of
        a table to a file named *name*, with the options either gives it,
        fails as DuckDB's write of it would, a spill's failure naming the
        folder the connection spills in."""

        def __init__(self, con):
            self._con = con

        def __getattr__(self, attribute):
            return getattr(self._con, attribute)

        def execute(self, sql, *args, **kwargs):
            target = re.search(r" TO '((?:[^']|'')*)' \(FORMAT (?:parquet|PARQUET)[,)]", sql)
            path = target.group(1).replace("''", "'") if target and sql.startswith("COPY") else None
            if named(path):
                spills_in = self._con.execute("SELECT current_setting('temp_directory')").fetchall()[0][0]
                raise _duckdbs_error(duckdb_says, path, number, spills_in)
            return self._con.execute(sql, *args, **kwargs)

    def duckdb_for_a_read(folder):
        return Copying(real_connection(folder))

    # Each module's own name is looked up before the builtin.
    monkeypatch.setattr(kinds, "open", opened, raising=False)
    monkeypatch.setattr(imports, "open", opened, raising=False)
    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)
    monkeypatch.setattr(gpd.GeoDataFrame, "to_parquet", to_parquet)
    monkeypatch.setattr(pq, "write_table", write_table)
    monkeypatch.setattr(pq, "ParquetWriter", parquet_writer)
    monkeypatch.setattr(combine, "duckdb_for_a_read", duckdb_for_a_read)
    monkeypatch.setattr(codec, "duckdb", _codecs_duckdb(Copying))
    try:
        result = reads.read(kind, inputs, options)
    except reads.ReadRefused as refused:
        return refused.status, refused.code, str(refused)
    try:
        return result.json
    finally:
        result.close()


#: Each read that writes a file or a folder of its own: its kind, what it
#: reads, the name of what it writes, and whether its refusal says why in
#: Arrow's words, as a file Arrow writes does. A JavaScript node's geo table,
#: which Arrow writes as a node's (``codec._write_geo_parquet``), says why in
#: the C library's words.
READS_THAT_WRITE = [
    pytest.param("artifact.envelope", _a_stored_geo_table, "envelope.json", False, id="artifact.envelope"),
    pytest.param("js.inputs", _a_javascript_nodes_input, "inputs.json", False, id="js.inputs"),
    pytest.param("js.dataset", _a_javascript_nodes_features, "out.parquet", False, id="js.dataset"),
    pytest.param(
        "js.dataset", _a_javascript_nodes_list_of_objects, "out.parquet", False, id="js.dataset-a-table",
    ),
    pytest.param("js.result", _a_javascript_nodes_result_line, "value.json", False, id="js.result"),
    pytest.param("geo.preview", _a_geoparquet_file, "preview.json", False, id="geo.preview"),
    pytest.param("json.preview", _a_json_file, "preview.json", False, id="json.preview"),
    pytest.param("geo.geojson", _a_geoparquet_file, "export.geojson", False, id="geo.geojson"),
    pytest.param("geo.geojson", _a_parquet_file, "export.csv", False, id="geo.geojson-a-table"),
    pytest.param("parquet.first_rows", _a_parquet_files_first_rows, "first_rows.json", False, id="parquet.first_rows"),
    pytest.param("output.match", _a_stored_tables_match, "match.json", False, id="output.match"),
    pytest.param("output.check", _a_stored_tables_checks, "check.json", False, id="output.check"),
    pytest.param("map.network", _a_maps_network, "network.json", False, id="map.network"),
    pytest.param("bundle.zip", _a_layer_group_of_a_table, ".bundle-", False, id="bundle.zip"),
    pytest.param("import.gpkg", _a_geopackage, "layer-*.parquet", True, id="import.gpkg-a-layer"),
    pytest.param("import.gpkg", _a_geopackage, "layers", False, id="import.gpkg-its-layers"),
    pytest.param("import.osm_pbf", _an_openstreetmap_extract, "layer-*.parquet", True, id="import.osm_pbf"),
    pytest.param("import.shapefile", _a_shapefile, "import.parquet", True, id="import.shapefile"),
    pytest.param(
        "discovery.combine", _a_discovery_sources_geo_file, "combined.parquet", True, id="discovery.combine",
    ),
    pytest.param(
        "discovery.combine", _a_discovery_sources_csv_file, "combined.parquet", False,
        id="discovery.combine-a-table",
    ),
    pytest.param("carry.paths", _a_carried_table, "paths.parquet", False, id="carry.paths"),
    pytest.param("discovery.osm_layer", _an_openstreetmap_layer, "layer.geojson", False, id="discovery.osm_layer"),
    pytest.param("discovery.gtfs", _a_gtfs_feeds_stops, "table.parquet", True, id="discovery.gtfs"),
    pytest.param(
        "discovery.gtfs", _a_gtfs_feeds_stops, "stops.table.parquet", False, id="discovery.gtfs-the-stops-table",
    ),
    pytest.param("discovery.gtfs", _a_gtfs_feeds_routes, "table.parquet", False, id="discovery.gtfs-a-table"),
    pytest.param(
        "discovery.metadata", _a_collections_index_and_its_table, "index.parquet", True, id="discovery.metadata",
    ),
    pytest.param("discovery.json_lines", _a_json_lines_file, "part.parquet", True, id="discovery.json_lines"),
    pytest.param(
        "discovery.parquet_rows", _a_remote_geoparquet_files_bytes, "area.parquet", True,
        id="discovery.parquet_rows",
    ),
]


@pytest.mark.parametrize("error", ["ENOSPC", "EIO"])
@pytest.mark.parametrize("kind, made, name, in_arrows_words", READS_THAT_WRITE)
def test_a_read_whose_own_file_cannot_be_written_is_refused_503_with_isolation_off(
    workspace, monkeypatch, kind, made, name, in_arrows_words, error,
):
    """With isolation off, a read whose kind cannot write a file of its own
    in the read's folder, or make a folder there, the file it answers with
    or one it makes on the way, out of room or for an input or output
    error, is refused as a read that cannot be made now, 503
    ``runner-unavailable``, in words that say so and why: what the read
    writes is its own, and its failure says nothing of the files the read
    was to read, which asking again can read."""
    import errno

    number = getattr(errno, error)

    answered = _a_read_whose_write_meets(workspace, monkeypatch, kind, made, name, number)

    why = os.strerror(number)
    if in_arrows_words:
        why = f"Error writing bytes to file. Detail: [errno {number}] {why}"
    assert answered == (503, "runner-unavailable", f"What this read made could not be written now: {why}")


#: Each read whose table DuckDB writes: its kind, what it reads, and the name
#: of the table it writes.
READS_DUCKDB_WRITES = [
    pytest.param(
        "discovery.combine", _a_discovery_sources_csv_file, "combined.parquet", id="discovery.combine-a-table",
    ),
    pytest.param(
        "discovery.gtfs", _a_gtfs_feeds_stops, "stops.table.parquet", id="discovery.gtfs-the-stops-table",
    ),
    pytest.param("discovery.gtfs", _a_gtfs_feeds_routes, "table.parquet", id="discovery.gtfs-a-table"),
    pytest.param("js.dataset", _a_javascript_nodes_list_of_objects, "out.parquet", id="js.dataset-a-table"),
]


#: How DuckDB says it could not open a table it is to write, or sync one it
#: wrote to the disk, by the error: in words that end with the C library's
#: for it, and, for a sync's input or output error, in the fatal error
#: DuckDB 1.5.3 raises for it alone (:func:`_duckdbs_error`).
DUCKDB_OPEN_OR_SYNC_FAILURES = [
    pytest.param("open", "ENOSPC", id="its-open-ENOSPC"),
    pytest.param("open", "EIO", id="its-open-EIO"),
    pytest.param("fsync", "ENOSPC", id="its-sync-ENOSPC"),
    pytest.param("fsync", "EIO", id="its-sync-EIO"),
    pytest.param("fsync-fatal", "EIO", id="its-sync-EIO-in-a-fatal-error"),
]

#: How DuckDB says, as it writes a table, that it could not make the folder
#: it spills in or open a file there to spill in, by the error, in words
#: that end with the C library's for it (:func:`_duckdbs_error`): each read
#: that has DuckDB write its table has it spill in the read's own folder
#: (``combine.spill_folder``).
DUCKDB_SPILL_FAILURES = [
    pytest.param("spill-folder", "ENOSPC", id="its-spill-folder-ENOSPC"),
    pytest.param("spill-folder", "EIO", id="its-spill-folder-EIO"),
    pytest.param("spill-open", "ENOSPC", id="its-spill-file-ENOSPC"),
    pytest.param("spill-open", "EIO", id="its-spill-file-EIO"),
]


def _each_read_with_each_failure(reads, failures):
    """Each read of *reads* with each failure of *failures*, named as two
    ``parametrize`` marks name them: ``<read>-<failure>``."""
    return [
        pytest.param(*read.values, *failure.values, id=f"{read.id}-{failure.id}")
        for failure in failures for read in reads
    ]


@pytest.mark.parametrize("kind, made, name, says, error", [
    *_each_read_with_each_failure(READS_DUCKDB_WRITES, DUCKDB_OPEN_OR_SYNC_FAILURES),
    *_each_read_with_each_failure(READS_DUCKDB_WRITES, DUCKDB_SPILL_FAILURES),
])
def test_a_read_whose_table_duckdb_could_not_open_or_sync_is_refused_503_with_isolation_off(
    workspace, monkeypatch, kind, made, name, says, error,
):
    """With isolation off, a read whose table DuckDB could not open to
    write it, no space or no inode left or for an input or output error, or
    wrote but could not sync to the disk, out of room or for an input or
    output error, as DuckDB says it, with no number: in words that end with
    the C library's for that error, or, for a sync's input or output error,
    in the fatal error DuckDB 1.5.3 raises for it alone, ``FATAL Error:
    fsync failed!``, is refused as one whose table DuckDB could not write,
    503 ``runner-unavailable``, in words that say so and why
    (``combine.duckdb_write_error``). So is a read whose DuckDB, a Discovery
    job's or a JavaScript node's, as it writes its table, could not make the
    folder it spills in, or open a file there to spill in, for those errors:
    what DuckDB spills is the read's own write."""
    import errno

    number = getattr(errno, error)

    answered = _a_read_whose_write_meets(workspace, monkeypatch, kind, made, name, number, duckdb_says=says)

    assert answered == (
        503, "runner-unavailable", f"What this read made could not be written now: {os.strerror(number)}",
    )


def test_the_duckdb_a_javascript_nodes_table_is_written_with_spills_in_the_reads_own_folder_with_isolation_off(
    workspace, monkeypatch,
):
    """With isolation off, the DuckDB a JavaScript node's table with no
    geometry is written with (``codec._write_dataframe_parquet``) spills
    where a Discovery job's does, in the read's own folder
    (``combine.spill_folder``), not in its default, ``.tmp`` under the
    working folder of the process: so a spill there that fails out of room
    or for an input or output error is the read's own write
    (test_a_read_whose_table_duckdb_could_not_open_or_sync_is_refused_503_with_isolation_off).
    The read still answers with the table."""
    import pandas as pd

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import combine
    from utk_curio.sandbox.util import codec

    monkeypatch.setattr(api, "_isolation_state", False)
    inputs, options = _a_javascript_nodes_list_of_objects(workspace)
    spilled_in = []

    class Noting:
        """A connection of ``codec``'s whose ``COPY`` notes the folder the
        connection spills in, then copies."""

        def __init__(self, con):
            self._con = con

        def __getattr__(self, attribute):
            return getattr(self._con, attribute)

        def execute(self, sql, *args, **kwargs):
            if sql.startswith("COPY "):
                spilled_in.append(self._con.execute("SELECT current_setting('temp_directory')").fetchall()[0][0])
            return self._con.execute(sql, *args, **kwargs)

    monkeypatch.setattr(codec, "duckdb", _codecs_duckdb(Noting))
    result = reads.read("js.dataset", inputs, options)
    try:
        assert spilled_in == [combine.spill_folder(result.folder)]
        assert result.files == ["out.parquet"]
        assert pd.read_parquet(os.path.join(result.folder, "out.parquet"))["stop"].tolist() == ["alpha", "beta"]
    finally:
        result.close()


def test_a_combine_whose_file_duckdb_could_not_open_keeps_the_answer_of_its_files_with_isolation_off(
    workspace, monkeypatch,
):
    """With isolation off, a combine whose file DuckDB could not open as it
    read it to combine, for an input or output error, in DuckDB's words,
    keeps the answer of the files it reads, 422 ``not-combined`` in those
    words: only DuckDB's open of the table it is to write, or of a file it
    spills in, refuses the read 503
    (test_a_read_whose_table_duckdb_could_not_open_or_sync_is_refused_503_with_isolation_off)."""
    import errno

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import combine

    monkeypatch.setattr(api, "_isolation_state", False)
    inputs, options = _a_discovery_sources_csv_file(workspace)
    unopened = _duckdbs_error("open", workspace / "rides.csv", errno.EIO)
    real_connection = combine.duckdb_for_a_read

    class Opening:
        """A Discovery job's DuckDB connection, whose ``COPY`` fails as
        DuckDB's open of the file it reads would."""

        def __init__(self, con):
            self._con = con

        def __getattr__(self, attribute):
            return getattr(self._con, attribute)

        def execute(self, sql, *args, **kwargs):
            if sql.startswith("COPY"):
                raise unopened
            return self._con.execute(sql, *args, **kwargs)

    monkeypatch.setattr(combine, "duckdb_for_a_read", lambda folder: Opening(real_connection(folder)))

    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("discovery.combine", inputs, options)

    assert (refused.value.status, refused.value.code, str(refused.value)) == (
        422, "not-combined",
        f'rides: the files could not be combined (IO Error: Cannot open file "rides.csv": {os.strerror(errno.EIO)})',
    )


#: A fatal error DuckDB raises as a GTFS feed's shapes are read into their
#: points, by its words: a sync's input or output error, and another.
GTFS_SHAPES_FATAL_ERRORS = [
    pytest.param("FATAL Error: fsync failed!", id="its-sync-EIO-in-a-fatal-error"),
    pytest.param("FATAL Error: Failed: the read's own fatal error", id="another-fatal-error"),
]


@pytest.mark.parametrize("said", GTFS_SHAPES_FATAL_ERRORS)
def test_a_gtfs_feeds_shapes_whose_duckdb_fails_fatally_answer_as_that_error_says_with_isolation_off(
    workspace, monkeypatch, said,
):
    """With isolation off, a GTFS feed's shapes whose DuckDB raises a fatal
    error as it reads them into their points answer as that error says, not
    as the error DuckDB raises after it, on the database that error ended,
    for the drop of their points' table: a sync's input or output error
    503 ``runner-unavailable``, as a write of the read's own
    (``combine.duckdb_write_error``), any other 422 ``not-converted`` in its
    words (``gtfs._shapes``)."""
    import errno

    import duckdb

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import combine

    monkeypatch.setattr(api, "_isolation_state", False)
    inputs, options = _a_gtfs_feeds_shapes(workspace)
    real_connection = combine.duckdb_for_a_read
    ended = duckdb.FatalException(
        "FATAL Error: Failed: database has been invalidated because of a previous fatal error. "
        "The database must be restarted prior to being used again."
    )

    class Ending:
        """A Discovery job's DuckDB connection whose delete of the shapes'
        points with no place raises the fatal error *said*, after which
        every statement raises what DuckDB raises on a database a fatal
        error ended, a drop among them."""

        def __init__(self, con):
            self._con = con
            self._ended = False

        def __getattr__(self, attribute):
            return getattr(self._con, attribute)

        def execute(self, sql, *args, **kwargs):
            if self._ended:
                raise ended
            if sql.startswith("DELETE FROM _shape_points"):
                self._ended = True
                raise duckdb.FatalException(said)
            return self._con.execute(sql, *args, **kwargs)

    monkeypatch.setattr(combine, "duckdb_for_a_read", lambda folder: Ending(real_connection(folder)))

    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("discovery.gtfs", inputs, options)

    if said.endswith("fsync failed!"):
        assert (refused.value.status, refused.value.code, str(refused.value)) == (
            503, "runner-unavailable", f"What this read made could not be written now: {os.strerror(errno.EIO)}",
        )
    else:
        assert (refused.value.status, refused.value.code, str(refused.value)) == (
            422, "not-converted", f"the GTFS feed's shapes.txt could not be converted ({said})",
        )


@pytest.mark.parametrize("error", ["EIO", "EMFILE"])
def test_a_zip_whose_part_cannot_be_read_keeps_the_answer_of_its_file_with_isolation_off(
    workspace, monkeypatch, error,
):
    """With isolation off, a zip whose part's file cannot be read as the
    zip is written keeps the answer of that file, not of the zip's own
    write: 500 with the error for an input or output error, and 503 only
    for an open that cannot be made now, each in words that name no
    folder."""
    import errno

    import pandas as pd

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api

    number = getattr(errno, error)
    monkeypatch.setattr(api, "_isolation_state", False)
    inputs, options = _a_layer_group_of_a_table(workspace)

    def read_csv(path, *_args, **_kwargs):
        raise OSError(number, os.strerror(number), str(path))

    monkeypatch.setattr(pd, "read_csv", read_csv)
    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("bundle.zip", inputs, options)

    answered = (refused.value.status, refused.value.code, str(refused.value))
    if error == "EIO":
        assert answered == (500, "OSError", f"[Errno {number}] {os.strerror(number)}: 'trees.csv'")
    else:
        assert answered == (503, "runner-unavailable", f"trees.csv could not be opened now: {os.strerror(number)}")


def _a_layer_group_of_a_geotiff(folder):
    """A layer group of one layer, a GeoTIFF, ``cells.tif``, which its zip
    holds as it is, copied from its file: the read's inputs and options."""
    from utk_curio.sandbox import reads

    return [reads.file(_cells_tif(folder / "cells.tif"))], {
        "of": "layers", "layers": [{"name": "cells", "format": "geotiff"}],
    }


@pytest.mark.parametrize("where, error", [("its-open", "EIO"), ("its-copy", "ENOSPC")])
def test_a_zips_geotiff_keeps_the_answer_of_its_file_at_its_open_and_is_the_zips_write_as_it_is_copied_with_isolation_off(
    workspace, monkeypatch, where, error,
):
    """With isolation off, a zip that holds a GeoTIFF as it is copies it from
    its file as the zip is written. An error of that file's open keeps the
    answer of the file, 500 with the error for an input or output error;
    one of the copy, once the file is open, is the zip's own write, 503
    ``runner-unavailable``, as each of its writes is."""
    import builtins
    import errno
    import io
    import shutil

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import kinds
    from utk_curio.sandbox.util import exports

    number = getattr(errno, error)
    monkeypatch.setattr(api, "_isolation_state", False)
    inputs, options = _a_layer_group_of_a_geotiff(workspace)
    named = os.path.realpath(workspace / "cells.tif")

    class Unwritten(io.BytesIO):
        def write(self, _data):
            raise OSError(number, os.strerror(number))

    def opened(path, mode="r", *args, **kwargs):
        if isinstance(path, (str, os.PathLike)):
            real = os.path.realpath(path)
            if where == "its-open" and real == named and "r" in mode:
                raise OSError(number, os.strerror(number), os.fspath(path))
            if where == "its-copy" and real != named and os.path.basename(real) == "cells.tif" and "w" in mode:
                return Unwritten()
        return builtins.open(path, mode, *args, **kwargs)

    # Each module's own name is looked up before the builtin: the GeoTIFF's
    # open and its copy's, made by the read or by shutil.
    monkeypatch.setattr(kinds, "open", opened, raising=False)
    monkeypatch.setattr(exports, "open", opened, raising=False)
    monkeypatch.setattr(shutil, "open", opened, raising=False)
    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("bundle.zip", inputs, options)

    answered = (refused.value.status, refused.value.code, str(refused.value))
    if where == "its-open":
        assert answered == (500, "OSError", f"[Errno {number}] {os.strerror(number)}: 'cells.tif'")
    else:
        assert answered == (
            503, "runner-unavailable", f"What this read made could not be written now: {os.strerror(number)}",
        )


def _a_layer_group_of_a_raster(folder):
    """A layer group of one layer, a raster whose cells come from another
    GeoTIFF (:data:`LAYER`), which its zip holds as a GeoTIFF GDAL writes:
    the read's inputs and options."""
    from utk_curio.sandbox import reads

    source = _cells_tif(folder / "cells.tif")
    layer = folder / "layer.vrt"
    layer.write_text(LAYER.format(source=escape(str(source))), encoding="utf-8")
    return [reads.file(layer)], {"of": "layers", "layers": [{"name": "cells", "format": "geotiff"}]}


@pytest.mark.parametrize("by", ["gdal", "duckdb", "duckdb-another-error", "duckdb-another-fatal-error"])
def test_a_write_made_inside_gdal_or_duckdb_keeps_the_answer_its_error_gives_with_isolation_off(
    workspace, monkeypatch, by,
):
    """With isolation off, a read's write made inside GDAL or DuckDB, whose
    errors carry no number, keeps the answer its error gives, as its words
    say: a raster a zip holds that GDAL could not write, 422 with GDAL's
    words, whatever they say; a JavaScript node's table DuckDB could not
    write out of room, 503 in words that say why, as DuckDB's words end with
    the C library's for that error (``combine.written_by_duckdb_now``); and
    one DuckDB could not write for another error, or for a fatal error other
    than the one it raises for a sync's input or output error, 500 with its
    error. Only
    an error that carries its number, as Python's and Arrow's do, and a
    write, an open of the table it is to write or of a file it spills in,
    its making of the folder it spills in, or a sync of what it wrote to
    the disk, DuckDB says failed out of room or for an input or output
    error, in its words or, for a sync's input or output error, its fatal
    error, refuse the read 503
    (test_a_read_whose_own_file_cannot_be_written_is_refused_503_with_isolation_off,
    test_a_read_whose_table_duckdb_could_not_open_or_sync_is_refused_503_with_isolation_off)."""
    import duckdb
    import rasterio.errors

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import geo_open
    from utk_curio.sandbox.util import codec

    monkeypatch.setattr(api, "_isolation_state", False)
    if by == "gdal":
        kind, (inputs, options) = "bundle.zip", _a_layer_group_of_a_raster(workspace)
        said = "Free disk space available is 0 bytes, whereas 1024 are at least necessary."

        def copy_raster(*_args, **_kwargs):
            raise rasterio.errors.RasterioIOError(said)

        monkeypatch.setattr(geo_open, "copy_raster", copy_raster)
        expected = (422, "unreadable", f"This raster could not be read: {said}")
    else:
        kind, (inputs, options) = "js.dataset", _a_javascript_nodes_list_of_objects(workspace)
        why = "No space left on device" if by == "duckdb" else "File too large"
        said = f'IO Error: Could not write file "out.parquet": {why}'
        raised = duckdb.IOException(said)
        if by == "duckdb-another-fatal-error":
            said = (
                "FATAL Error: Failed: database has been invalidated because of a previous fatal error. "
                "The database must be restarted prior to being used again."
            )
            raised = duckdb.FatalException(said)

        def write_dataframe_parquet(*_args, **_kwargs):
            raise raised

        monkeypatch.setattr(codec, "_write_dataframe_parquet", write_dataframe_parquet)
        if by == "duckdb":
            expected = (503, "runner-unavailable", f"What this read made could not be written now: {why}")
        else:
            expected = (500, type(raised).__name__, said)

    with pytest.raises(reads.ReadRefused) as refused:
        reads.read(kind, inputs, options)

    assert (refused.value.status, refused.value.code, str(refused.value)) == expected


@pytest.mark.parametrize("error", ["ENOSPC", "EIO"])
@pytest.mark.parametrize("isolation", ["off", "on"])
def test_the_bytes_a_read_is_handed_that_cannot_be_written_refuse_it_503(workspace, monkeypatch, isolation, error):
    """The bytes a read is handed, which no file holds, are written into the
    read's own folder as a file of their own, with isolation on before its
    process is made, as with it off. A write of theirs that fails, out of
    room or for an input or output error, refuses the read as one that
    cannot be made now, 503 ``runner-unavailable``, in words that say so and
    why: the file is the read's own, and asking again can write it."""
    import builtins
    import errno

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner

    number = getattr(errno, error)
    monkeypatch.setattr(api, "_isolation_state", False)

    def opened(path, mode="r", *args, **kwargs):
        if isinstance(path, (str, os.PathLike)) and os.fspath(path).endswith(".bytes") and "x" in mode:
            raise OSError(number, os.strerror(number), os.fspath(path))
        return builtins.open(path, mode, *args, **kwargs)

    monkeypatch.setattr(reads, "open", opened, raising=False)
    config = None if isolation == "off" else runner.IsolationConfig(
        socket_path=str(workspace / "exec.sock"), limits={}, wall_timeout=5,
    )
    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("js.result", *_a_javascript_nodes_result_line(workspace), isolation=config)

    assert (refused.value.status, refused.value.code, str(refused.value)) == (
        503, "runner-unavailable", f"The bytes this read was handed could not be written now: {os.strerror(number)}",
    )


@pytest.mark.parametrize("error", ["ENOSPC", "EIO"])
def test_a_read_whose_process_cannot_write_its_result_is_refused_503(workspace, monkeypatch, error):
    """With isolation on, a read whose process cannot write its result, out
    of room or for an input or output error, is refused as a read that
    cannot be made now, 503 ``runner-unavailable``, in words that say so:
    the result is the read's own, and asking again later can make it. The
    read's process runs here, as the zygote's child does once confined, and
    the status it exits with is the one the zygote reports."""
    import builtins
    import errno

    from utk_curio.sandbox import reads
    from utk_curio.sandbox.isolation import child, runner, supervisor

    number = getattr(errno, error)
    statuses = []

    def exited(status):
        statuses.append(status)
        raise SystemExit(status)

    def opened(path, mode="r", *args, **kwargs):
        named = isinstance(path, (str, os.PathLike)) and os.path.basename(os.fspath(path))
        if named and named.startswith(child.RESULT_FILENAME) and "w" in mode:
            raise OSError(number, os.strerror(number), os.fspath(path))
        return builtins.open(path, mode, *args, **kwargs)

    def run(self, request, *, wall_timeout, descriptors=()):
        with pytest.raises(SystemExit):
            child.main(request, dict)
        return statuses[0], None, False

    monkeypatch.setattr(child, "confine", lambda **_kwargs: None)
    monkeypatch.setattr(child, "point_numba_at_scratch", lambda _folder: None)
    monkeypatch.setattr(child, "run_read", lambda _read, _folder: {"ok": True, "json": {}, "files": []})
    monkeypatch.setattr(child, "open", opened, raising=False)
    monkeypatch.setattr(os, "_exit", exited)
    monkeypatch.setattr(supervisor.ZygoteClient, "run", run)
    config = runner.IsolationConfig(socket_path=str(workspace / "exec.sock"), limits={}, wall_timeout=5)

    with pytest.raises(reads.ReadRefused) as refused:
        reads.read("js.result", *_a_javascript_nodes_result_line(workspace), isolation=config)

    assert (refused.value.status, refused.value.code, str(refused.value)) == (
        503, "runner-unavailable", "This read's result could not be written now.",
    )


# ---------------------------------------------------------------------------
# Every route that reads a node's list or dict output
# ---------------------------------------------------------------------------

#: A text no value holds by chance. Each value the routes below read holds it
#: once, so a parse of the value's JSON is told by it.
MARKER = "marker-7f3c9a5e1b2d4c8f"

#: How many rows the routes' list holds: about 1.5 MB of JSON, more than
#: the most of a wrapper's JSON the sandbox parses itself (1 MiB).
ROWS = 40_000

#: The ``session_id`` the routes' runs run under.
MINE = "mine"

#: The last of the routes' rows, the one that names :data:`MARKER`.
LAST_ROW = {"stop": MARKER, "riders": -1}


def _parses_holding(marker, monkeypatch):
    """The length of each JSON text holding *marker* that this process
    parses from now on, in a list that grows as it parses one."""
    real_decode = json.JSONDecoder.decode
    parsed = []

    def decode(self, text, *args, **kwargs):
        if isinstance(text, str) and marker in text:
            parsed.append(len(text))
        return real_decode(self, text, *args, **kwargs)

    monkeypatch.setattr(json.JSONDecoder, "decode", decode)
    return parsed


def _rows():
    """A node's list of :data:`ROWS` rows, the last :data:`LAST_ROW`."""
    return [{"stop": f"{index:07d}", "riders": index} for index in range(ROWS - 1)] + [dict(LAST_ROW)]


def _a_wrapper():
    """``(wrapper, named)``: a dict that spells ``outputs`` as a Data Pool's
    wrapper does, naming two outputs stored under :data:`MINE`, 7 and
    "seven", whose ids *named* lists, then holding :func:`_rows` itself."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    named = [save_to_duckdb(7, session_id=MINE), save_to_duckdb("seven", session_id=MINE)]
    return {"dataType": "outputs", "data": [{"path": named[0]}, {"path": named[1]}, {"rows": _rows()}]}, named


#: The code of a Python node and of a JavaScript node whose one input is
#: :func:`_a_wrapper`, and what each returns.
PYTHON_READS_THE_WRAPPER = "    return f\"{input_0[0]}|{input_0[1]}|{len(input_0[2]['rows'])}\"\n"
JAVASCRIPT_READS_THE_WRAPPER = "return input_0[0] + '|' + input_0[1] + '|' + input_0[2].rows.length;"
THE_WRAPPER_READ = f"7|seven|{ROWS}"

#: :data:`MARKER` as JavaScript code builds it as it runs, from its two
#: halves, so the code, and the request that carries it, never spell it:
#: a JSON text that holds it is the node's value.
MARKER_IN_JAVASCRIPT = "[" + ", ".join(f"'{half}'" for half in MARKER.split("-", 1)) + "].join('-')"

#: :func:`_rows` as JavaScript code makes them.
JAVASCRIPT_ROWS = (
    f"Array.from({{length: {ROWS - 1}}}, (_, index) => "
    "({stop: String(index).padStart(7, '0'), riders: index}))"
    f".concat([{{stop: {MARKER_IN_JAVASCRIPT}, riders: -1}}])"
)

#: The code of a JavaScript node that returns :func:`_rows`.
JAVASCRIPT_RETURNS_THE_ROWS = f"return {JAVASCRIPT_ROWS};"


def _javascript_writing_its_result(line):
    """The code of a JavaScript node that writes its own result line, *line*
    the JavaScript code that makes it of ``rows`` (:data:`JAVASCRIPT_ROWS`),
    and ends before Curio's wrapper writes one."""
    return (
        f"const rows = {JAVASCRIPT_ROWS};\n"
        f"process.stdout.write('__CURIO_JSON_RESULT__' + {line} + '\\n', () => process.exit(0));\n"
        "await new Promise(() => {});"
    )


#: The code of a JavaScript node that writes its result line for
#: :func:`_rows` in another layout than its wrapper's, its value first.
JAVASCRIPT_OF_ANOTHER_LAYOUT = _javascript_writing_its_result("JSON.stringify({value: rows, success: true, logs: []})")

#: The code of a JavaScript node that writes its result line for
#: :func:`_rows` as its wrapper writes one, but with white space before
#: its value.
JAVASCRIPT_WITH_WHITE_SPACE_BEFORE_THE_VALUE = _javascript_writing_its_result(
    "'{\"success\":true,\"logs\":[],\"value\": ' + JSON.stringify(rows) + '}'"
)

#: The code of a JavaScript node that writes its result line for
#: :func:`_rows` as its wrapper writes one, but with logs that are no list
#: of strings: the count of its rows.
JAVASCRIPT_WITH_LOGS_THAT_ARE_NO_STRINGS = _javascript_writing_its_result(
    "'{\"success\":true,\"logs\":[' + rows.length + '],\"value\":' + JSON.stringify(rows) + '}'"
)

#: The code of a JavaScript node that writes its result line for
#: :func:`_rows` as its wrapper writes one, but with a key after its value.
JAVASCRIPT_WITH_A_KEY_AFTER_THE_VALUE = _javascript_writing_its_result(
    "'{\"success\":true,\"logs\":[],\"value\":' + JSON.stringify(rows) + ',\"note\":2}'"
)


def _python_run(code, file_path, data_type, saved_paths=None):
    """The value a Python node whose one circle gets *file_path* returns,
    run by ``/exec`` under :data:`MINE`, as the store holds it; the words it
    failed with when it returned none."""
    from utk_curio.sandbox.app import app
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    response = app.test_client().post("/exec", json={
        "code": code, "file_path": file_path, "nodeType": "curio.builtin/python-computation",
        "dataType": data_type, "session_id": MINE, "save_dataset": False, "input_slots": [0],
        "saved_paths": saved_paths or {},
    })
    try:
        assert response.status_code == 200, response.get_data(as_text=True)
        ran = json.loads(response.get_data(as_text=True))
    finally:
        response.close()
    if not (ran.get("output") or {}).get("path"):
        return "failed", ran.get("stderr")
    return load_from_duckdb(ran["output"]["path"], session_id=MINE)


def _javascript_run(code, file_path="", data_type="", *, save_dataset=False):
    """What ``/execJs`` answers for a JavaScript node whose one circle gets
    *file_path*, run under :data:`MINE`. Its *code* never spells
    :data:`MARKER` (:data:`MARKER_IN_JAVASCRIPT`)."""
    from utk_curio.sandbox.app import app

    assert MARKER not in code, "the node's code spells the marker, so the request that carries it holds it"
    response = app.test_client().post("/execJs", json={
        "code": code, "file_path": file_path, "nodeType": "curio.builtin/js-computation",
        "dataType": data_type, "session_id": MINE, "save_dataset": save_dataset,
        "input_slots": [0] if file_path else [], "saved_paths": {},
    })
    try:
        assert response.status_code == 200, response.get_data(as_text=True)
        return json.loads(response.get_data(as_text=True))
    finally:
        response.close()


def _the_value_it_made(answer):
    """The value of the output a run's *answer* names, as the store holds
    it; the words it failed with when it names none."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    output = answer.get("output") or {}
    if not output.get("path"):
        return "failed", answer.get("stderr")
    return load_from_duckdb(output["path"], session_id=MINE)


def _what_it_kept(answer):
    """What a JavaScript run that returned :func:`_rows` kept: its output's
    kind, its rows and its last row, and the table it saved as its dataset,
    by its rows, columns and last stop; for a run that kept no output,
    ``"failed"`` and the words it failed with in their place."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    output = answer.get("output") or {}
    if not output.get("path"):
        return "failed", answer.get("stderr"), None, None
    value = load_from_duckdb(output["path"], session_id=MINE)
    frame = load_from_duckdb(output["dataset"], session_id=MINE) if output.get("dataset") else None
    table = None if frame is None else (len(frame), list(frame.columns), frame["stop"].iloc[-1])
    return output.get("dataType"), len(value), value[-1], table


def _envelope(answer):
    """``/get``'s *answer*, ``(status, body)``, as its status, kind, rows and
    last row when it served the list; else its status and words in their
    place."""
    status, body = answer
    if status != 200:
        return status, body[:500], None, None
    envelope = json.loads(body)
    return status, envelope.get("dataType"), len(envelope.get("data") or []), (envelope.get("data") or [None])[-1]


#: What ``/get`` answers for :func:`_rows`, as :func:`_envelope` reads it.
THE_ROWS_SERVED = (200, "list", ROWS, {"data": LAST_ROW, "dataType": "dict"})


def _the_backends_isolation_on(monkeypatch):
    """The backend's isolation on (``media_dirs.isolation_on``), its reads
    made by this sandbox's ``/read``."""
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    _the_backend_asks_this_sandbox(monkeypatch)


def _a_dataset_of_rows(folder, *, compressed=True, value=None):
    """:func:`_rows`, or *value* when given, saved from a node as a dataset
    of the Data Catalog under *folder*, compressed as a dict or list output
    is kept, or plain: its data file."""
    import zlib

    data = folder / "datasets" / "rows@1" / "data"
    data.mkdir(parents=True, exist_ok=True)
    text = json.dumps(_rows() if value is None else value).encode("utf-8")
    path = data / ("rows.json.zlib" if compressed else "rows.json")
    path.write_bytes(zlib.compress(text) if compressed else text)
    return path


def _rows_held(text):
    """How many rows the JSON *text* of :func:`_rows` holds, and its last."""
    rows = json.loads(text)
    return len(rows), rows[-1]


def _get_case(children, monkeypatch):
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(_rows())
    return (lambda: _get(art_id)), _envelope, THE_ROWS_SERVED


def _python_input_stored_case(children, monkeypatch):
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(_a_wrapper()[0], session_id=MINE)
    return (lambda: _python_run(PYTHON_READS_THE_WRAPPER, art_id, "dict")), (lambda value: value), THE_WRAPPER_READ


def _python_input_saved_case(children, monkeypatch):
    import zlib

    art_id = "1700000000000_5a7ed0c1"
    saved = children.folder / "saved" / f"{art_id}.json.zlib"
    saved.parent.mkdir(exist_ok=True)
    saved.write_bytes(zlib.compress(json.dumps(_a_wrapper()[0]).encode("utf-8")))
    saved_paths = {art_id: {"path": str(saved), "dataType": "dict"}}
    return (
        (lambda: _python_run(PYTHON_READS_THE_WRAPPER, art_id, "dict", saved_paths)),
        (lambda value: value), THE_WRAPPER_READ,
    )


def _javascript_input_case(children, monkeypatch):
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(_a_wrapper()[0], session_id=MINE)
    return (lambda: _javascript_run(JAVASCRIPT_READS_THE_WRAPPER, art_id, "dict")), _the_value_it_made, THE_WRAPPER_READ


def _wraps_of(wrapper):
    """``(call, read)`` of ``/artifacts/wraps`` for *wrapper*, stored under
    :data:`MINE`: what is compared of its answer is its status and its JSON."""
    from utk_curio.sandbox.app import app
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(wrapper, session_id=MINE)

    def wraps():
        response = app.test_client().get("/artifacts/wraps", query_string={"fileName": art_id})
        try:
            return response.status_code, response.get_data(as_text=True)
        finally:
            response.close()

    return wraps, (lambda answer: (answer[0], json.loads(answer[1]) if answer[0] == 200 else answer[1]))


def _outputs_it_names_case(children, monkeypatch):
    wrapper, named = _a_wrapper()
    return *_wraps_of(wrapper), (200, {"wraps": named, "rasters": []})


def _rasters_it_holds_case(children, monkeypatch):
    python_output = "1700000000000_5a7ed0c4"
    raster = {"dataType": "raster", "data": ".curio/data/artifacts/photo.tif", "artifact": python_output, "part": 1}
    wrapper = {"dataType": "outputs", "data": [{"rows": _rows()}, raster]}
    return *_wraps_of(wrapper), (200, {"wraps": [], "rasters": [[python_output, 1]]})


def _a_saved_scalar_case(children, monkeypatch):
    art_id = "1700000000000_5a7ed0c2"
    saved = children.folder / "saved" / f"{art_id}.json"
    saved.parent.mkdir(exist_ok=True)
    saved.write_text(json.dumps(_rows()), encoding="utf-8")
    saved_paths = {art_id: {"path": str(saved), "dataType": "str"}}
    return (lambda: _python_run("    return len(input_0)\n", art_id, "str", saved_paths)), (lambda value: value), ROWS


def _a_saved_file_not_named_json_case(children, monkeypatch):
    art_id = "1700000000000_5a7ed0c3"
    saved = children.folder / "saved" / "rows.data"
    saved.parent.mkdir(exist_ok=True)
    saved.write_text(json.dumps(_rows()), encoding="utf-8")
    return (lambda: _get(art_id, savedPath=str(saved))), _envelope, THE_ROWS_SERVED


def _a_legacy_row():
    """:func:`_rows` in a store row that keeps it inline, in ``value_json``,
    as rows did before the store kept a list in a file: its id."""
    from utk_curio.sandbox.util.db import get_connection

    art_id = "1700000000000_5a7ed0c4"
    get_connection().execute(
        "INSERT INTO artifacts (id, kind, value_json) VALUES (?, 'list', ?)", [art_id, json.dumps(_rows())],
    )
    return art_id


def _a_legacy_inline_row_case(children, monkeypatch):
    art_id = _a_legacy_row()
    return (lambda: _get(art_id)), _envelope, THE_ROWS_SERVED


def _a_legacy_inline_row_as_an_input_case(children, monkeypatch):
    art_id = _a_legacy_row()
    return (lambda: _python_run("    return len(input_0)\n", art_id, "list")), (lambda value: value), ROWS


#: What a JavaScript node that returned :func:`_rows` keeps, as
#: :func:`_what_it_kept` reads it.
THE_ROWS_KEPT = ("list", ROWS, LAST_ROW, (ROWS, ["stop", "riders"], MARKER))


def _a_javascript_result_case(children, monkeypatch):
    return (lambda: _javascript_run(JAVASCRIPT_RETURNS_THE_ROWS, save_dataset=True)), _what_it_kept, THE_ROWS_KEPT


def _a_javascript_result_of_another_layout_case(children, monkeypatch):
    return (lambda: _javascript_run(JAVASCRIPT_OF_ANOTHER_LAYOUT, save_dataset=True)), _what_it_kept, THE_ROWS_KEPT


def _a_javascript_result_with_white_space_case(children, monkeypatch):
    return (
        (lambda: _javascript_run(JAVASCRIPT_WITH_WHITE_SPACE_BEFORE_THE_VALUE, save_dataset=True)), _what_it_kept,
        THE_ROWS_KEPT,
    )


def _a_javascript_result_with_logs_that_are_no_strings_case(children, monkeypatch):
    return (
        (lambda: _javascript_run(JAVASCRIPT_WITH_LOGS_THAT_ARE_NO_STRINGS, save_dataset=True)), _what_it_kept,
        THE_ROWS_KEPT,
    )


def _a_javascript_result_with_a_key_after_its_value_case(children, monkeypatch):
    return (
        (lambda: _javascript_run(JAVASCRIPT_WITH_A_KEY_AFTER_THE_VALUE, save_dataset=True)), _what_it_kept,
        THE_ROWS_KEPT,
    )


def _the_backends_preview_case(children, monkeypatch):
    from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService

    path = _a_dataset_of_rows(children.folder)
    _the_backends_isolation_on(monkeypatch)
    return (
        (lambda: DatasetPreviewService().preview({"path": str(path), "format": "json"}, row_limit=50)),
        (lambda page: (len(page.get("rows") or []), page.get("totalRows"), (page.get("rows") or [None])[0])),
        (50, ROWS, {"stop": "0000000", "riders": 0}),
    )


def _the_backends_preview_of_one_dict_case(children, monkeypatch):
    from utk_curio.backend.app.datasets.application import preview

    path = _a_dataset_of_rows(children.folder, value={"rows": _rows()})
    _the_backends_isolation_on(monkeypatch)
    # The most JSON a page of a preview holds, 16 MiB, is 1 MiB here, less
    # than the dict's one row.
    monkeypatch.setattr(preview, "MAX_PAGE_BYTES", 1 << 20, raising=False)
    return (
        (lambda: preview.DatasetPreviewService().preview({"path": str(path), "format": "json"}, row_limit=50)),
        (lambda page: (page.get("rows"), page.get("message"))),
        ([], "A page of this dataset holds more than 1 MiB of JSON, more than a preview shows."),
    )


def _the_backends_row_count_case(children, monkeypatch):
    from utk_curio.backend.app.datasets.infrastructure.file_meta import count_file

    path = _a_dataset_of_rows(children.folder)
    _the_backends_isolation_on(monkeypatch)
    return (lambda: count_file(path, "json", account=None)), (lambda counted: counted), (ROWS, None)


def _the_backends_export_case(children, monkeypatch):
    import shutil
    import zipfile

    from utk_curio.backend.app.datasets.application.bundle_export import saved_bundle_zip

    path = _a_dataset_of_rows(children.folder, compressed=False)
    (path.parent / "bundle.json").write_text(json.dumps({"parts": [
        {"index": 0, "label": "Rows", "kind": "list", "format": "json", "file": f"data/{path.name}"},
    ]}), encoding="utf-8")
    _the_backends_isolation_on(monkeypatch)

    def zipped():
        made = saved_bundle_zip("Rows", str(path.parent / "bundle.json"))
        try:
            with zipfile.ZipFile(made["path"]) as archive:
                return archive.namelist(), archive.read("bundle.json")
        finally:
            shutil.rmtree(made["cleanup"], ignore_errors=True)

    return zipped, _parts_zipped, (["bundle.json"], [("Rows", "list", ROWS, LAST_ROW)])


def _parts_zipped(zipped):
    """What an Export's zip holds, ``(names, bundle)``, its members' names
    and its ``bundle.json``, which keeps a part that is JSON as its value:
    the names, and each part's label, kind, rows and last row."""
    names, bundle = zipped
    return names, [
        (part["label"], part["kind"], len(part["value"]), part["value"][-1])
        for part in json.loads(bundle)["parts"]
    ]


def _the_backends_install_case(children, monkeypatch):
    from utk_curio.backend.app.datasets.install import bundle

    path = _a_dataset_of_rows(children.folder)
    _the_backends_isolation_on(monkeypatch)
    return (lambda: bundle._held_json(path, "this output")), _rows_held, (ROWS, LAST_ROW)


#: Each route that reads a node's list or dict output, by its case: what
#: makes the output, and ``(call, read, expected)``: the route's call, what
#: of its answer is compared, and what that is.
ROUTES = {
    "get": _get_case,
    "a-python-input-stored": _python_input_stored_case,
    "a-python-input-saved": _python_input_saved_case,
    "a-javascript-input": _javascript_input_case,
    "the-outputs-a-wrapper-names": _outputs_it_names_case,
    "the-rasters-a-wrapper-holds": _rasters_it_holds_case,
    "a-saved-scalar": _a_saved_scalar_case,
    "a-saved-file-not-named-json": _a_saved_file_not_named_json_case,
    "a-legacy-inline-row": _a_legacy_inline_row_case,
    "a-legacy-inline-row-as-an-input": _a_legacy_inline_row_as_an_input_case,
    "a-javascript-result": _a_javascript_result_case,
    "a-javascript-result-of-another-layout": _a_javascript_result_of_another_layout_case,
    "a-javascript-result-with-white-space-before-its-value": _a_javascript_result_with_white_space_case,
    "a-javascript-result-whose-logs-are-no-strings": _a_javascript_result_with_logs_that_are_no_strings_case,
    "a-javascript-result-with-a-key-after-its-value": _a_javascript_result_with_a_key_after_its_value_case,
    "the-backends-preview": _the_backends_preview_case,
    "the-backends-preview-of-one-dict": _the_backends_preview_of_one_dict_case,
    "the-backends-row-count": _the_backends_row_count_case,
    "the-backends-export": _the_backends_export_case,
    "the-backends-install": _the_backends_install_case,
}


@pytest.mark.parametrize("route", list(ROUTES))
def test_no_route_parses_a_nodes_list_or_dict_output_in_the_servers_process(read_children, monkeypatch, route):
    """With isolation on, no route that reads a node's list or dict output
    parses any of it in the server's own process, and each answers as it
    does with isolation off, where the same functions read it here:
    ``/get``; a Python node's input, a stored output or a dataflow's saved
    one, and a JavaScript node's, each a dict that spells ``outputs`` and
    names two outputs, past 1 MiB of JSON; the outputs such a wrapper names,
    and where each Python node's raster it holds was read from
    (``/artifacts/wraps``); a saved ``.json`` whose record names a scalar,
    a saved file not named ``.json``, and a store row that keeps its list
    inline; a JavaScript node's result, kept with the table it saves, in
    the line its wrapper writes, in that line with white space before the
    value, with logs that are no list of strings or with a key after the
    value, and in a line of another layout the node writes itself; and
    the backend's preview, row count, Export and install of a dataset saved
    from a node's JSON, with the preview of one that is a dict, whose one
    row holds more JSON than a page of a preview holds."""
    from utk_curio.sandbox.app import api

    call, read, expected = ROUTES[route](read_children, monkeypatch)
    parsed = _parses_holding(MARKER, monkeypatch)

    isolated = call()
    parsed_here = list(parsed)
    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    in_process = call()

    assert parsed_here == [], f"this process parsed the node's value, as JSON texts of {parsed_here} characters"
    assert read(in_process) == expected
    assert read(isolated) == expected


def test_a_javascript_nodes_result_past_the_most_curio_keeps_fails_in_words(workspace, monkeypatch):
    """A JavaScript node whose result holds more JSON than Curio keeps of a
    node's output fails in the words a Python node's output of that size
    fails with, and this process parses none of it; a result within the
    bound is kept as before. The bound, 256 MiB, is 1 MiB here."""
    from utk_curio.sandbox.app import worker

    monkeypatch.setattr(worker, "MAX_RESULT_LINE", 1 << 20, raising=False)
    parsed = _parses_holding(MARKER, monkeypatch)

    large = _javascript_run(JAVASCRIPT_RETURNS_THE_ROWS)
    parsed_here = list(parsed)
    small = _javascript_run("return [1, 2, 3];")

    assert (large["output"]["path"], large["stderr"]) == (
        "", "This node's output holds more than 1 MiB of JSON, more than Curio keeps.",
    )
    assert parsed_here == [], f"this process parsed the node's result, as JSON texts of {parsed_here} characters"
    assert _the_value_it_made(small) == [1, 2, 3]


def test_a_javascript_result_line_whose_value_closes_a_bracket_it_never_opened_fails_as_malformed(workspace):
    """A JavaScript node that writes its own result line in its wrapper's
    layout, whose list value closes one bracket more than it opens
    (``"value":[1]]}``), fails in the words of a result line that is no
    JSON, as on main, and keeps no output."""
    answer = _javascript_run(_javascript_writing_its_result("'{\"success\":true,\"logs\":[],\"value\":[1]]}'"))

    assert (answer["output"]["path"], answer["stderr"]) == ("", "Node.js returned malformed result JSON.")


def test_a_javascript_result_line_nested_deeper_than_json_parses_fails_as_malformed(workspace):
    """A JavaScript node that writes its own result line in another layout
    than its wrapper's, of up to 1 MiB, its value nested 200,000 deep, past
    what Python's parser reads (about 10,000 levels), fails in the words of
    a result line that is no JSON, and keeps no output."""
    answer = _javascript_run(_javascript_writing_its_result(
        "'{\"value\":' + '['.repeat(200000) + ']'.repeat(200000) + ',\"success\":true}'"
    ))

    assert (answer["output"]["path"], answer["stderr"]) == ("", "Node.js returned malformed result JSON.")


def test_a_javascript_list_of_objects_written_with_white_space_after_its_bracket_is_saved_as_a_dataset(workspace):
    """A JavaScript node that writes its own result line in its wrapper's
    layout, its list of objects with white space after the bracket
    (``[ \\t{``), has that list saved as a dataset too, as on main."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    answer = _javascript_run(
        _javascript_writing_its_result("'{\"success\":true,\"logs\":[],\"value\":[ \\t{\"a\":1},{\"a\":2}]}'"),
        save_dataset=True,
    )

    dataset = answer["output"].get("dataset")
    assert dataset, f"no dataset was saved: {answer}"
    frame = load_from_duckdb(dataset, session_id=MINE)
    assert (len(frame), list(frame.columns)) == (2, ["a"])


@pytest.mark.parametrize("line,read", [
    ('{"success":true,"logs":[],"value":[1]}', ({"success": True, "logs": []}, ("list", "[1]"))),
    ('{"success":true,"logs":["a"],"value":{"a":"]}"}}', ({"success": True, "logs": ["a"]}, ("dict", '{"a":"]}"}'))),
    ('{"success":true,"logs":[],"value":[1],"note":2}', None),
    ('{"success":true,"logs":[],"value":[1]]}', None),
    ('{"success":true,"logs":[],"value":{"a":1}}}', None),
    ('{"success":true,"logs":[],"value":["a]"}', None),
], ids=["a-list", "a-dict-holding-brackets-in-a-string", "a-key-after-the-value", "a-bracket-closed-twice",
        "a-brace-closed-twice", "a-bracket-closed-only-in-a-string"])
def test_a_result_line_is_read_as_its_wrappers_only_when_its_value_closes_at_its_end(line, read):
    """A result line in its wrapper's layout is read as the wrapper's
    (``worker._wrapper_result``), its list or dict kept as its text, only
    when that value's brackets, those outside its strings, close in turn and
    the first closes at its end; any other line is read as a line of another
    layout (None)."""
    from utk_curio.sandbox.app import worker

    assert worker._wrapper_result(line) == read


def test_a_result_line_whose_error_is_no_string_is_not_read_as_its_wrappers():
    """A result line in its wrapper's layout whose error is no string is not
    read as the wrapper's (``worker._wrapper_result`` gives None), so it is
    read as a line of another layout."""
    from utk_curio.sandbox.app import worker

    assert worker._wrapper_result('{"success":false,"logs":[],"error":[1]}') is None
