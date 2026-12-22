"""The answer of a read beside the file it made, and a stored table's JSON
headers beside its Arrow rows, as the backend gets them.

The sandbox's ``/read`` sends the answer of a read that made a file as JSON
in one header line, ``X-Curio-Read``, beside the file, and ``/get`` sends a
stored table's column types, and a geo table's metadata, which node code
sets, as JSON in a header line each beside its Arrow rows. http.client, the
backend's reader of them, reads a line of at most 65,536 bytes
(``reads.HEADER_LINE_BYTES``). A value longer than its line holds beside
the header's name broke off on its way, and the backend said the sandbox
could not be reached. Here an answer that fills the line is answered, and
one a byte longer (``reads.MAX_ANSWER_BESIDE_A_FILE``) is refused in words,
400 ``too-large``, over the sandbox's own HTTP as in the backend's process
with isolation off; a geo table's metadata that fills its line is sent, and
a table whose metadata or column types pass theirs is refused in words over
HTTP, 415, as a table the Arrow route does not send is
(``reads.json_in_a_header``). So are the lists of a table's index levels
and of its columns the route sends encoded, each in a header line of its
own: one that fills its line is sent, and one past it is refused so. The
raster route's description of a raster beside its GeoTIFF, ``X-Curio-Raster``,
is held to its line too: one that fills it is sent, and one past it is
refused in words, 400 ``too-large``.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import os
import threading

import pytest

#: A kind of read of this test's own: it writes a file of four bytes and
#: answers ``{"pad": "x..."}``, whose JSON takes the bytes its options ask for.
KIND = "test.answer"
#: The most bytes of an answer one header line holds beside ``X-Curio-Read: ``.
FILLS_THE_LINE = 65_520
#: The most bytes of JSON one header line holds beside the Arrow route's
#: ``X-Curio-Frame-Metadata: `` and ``X-Curio-Schema: ``.
FILLS_THE_METADATA_LINE = 65_510
FILLS_THE_SCHEMA_LINE = 65_518


def _answer(_values, options, folder):
    with open(os.path.join(folder, "made.txt"), "w", encoding="utf-8") as handle:
        handle.write("made")
    pad = options["length"] - len(json.dumps({"pad": ""}))
    return {"pad": "x" * pad}, [("made.txt", "text/plain")]


@pytest.fixture
def a_kind_of_this_tests_own(workspace, monkeypatch):
    """The sandbox makes :data:`KIND` for the backend, in its own process."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.reads import kinds

    monkeypatch.setitem(kinds.KINDS, KIND, _answer)
    monkeypatch.setattr(api, "BACKEND_READS", api.BACKEND_READS | {KIND})
    monkeypatch.setattr(api, "_isolation_state", False)
    return workspace


@contextlib.contextmanager
def _served(monkeypatch):
    """The sandbox's routes over its own HTTP, at the address the backend's
    client asks (``sandbox_client``)."""
    from werkzeug.serving import make_server

    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.app import api

    server = make_server("127.0.0.1", 0, api.app, threaded=True)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    monkeypatch.setattr(sandbox_client, "api_address", "http://127.0.0.1")
    monkeypatch.setattr(sandbox_client, "api_port", server.server_port)
    try:
        yield
    finally:
        server.shutdown()
        serving.join(timeout=30)


@contextlib.contextmanager
def _asked(how, monkeypatch):
    """The backend's reads, made as *how* says: ``over-http``, by the
    sandbox's ``/read`` over its own HTTP; ``in-this-process``, with
    isolation off."""
    if how == "in-this-process":
        monkeypatch.setenv("CURIO_ISOLATION", "off")
        yield
        return
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    with _served(monkeypatch):
        yield


def test_an_answer_beside_a_file_takes_at_most_what_one_header_line_holds():
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api

    assert http.client._MAXLINE == 65_536
    assert reads.MAX_ANSWER_BESIDE_A_FILE == 65_536 - len(f"{api.READ_ANSWER_HEADER}: \r\n") == FILLS_THE_LINE


@pytest.mark.parametrize("how", ["over-http", "in-this-process"])
def test_an_answer_that_fills_its_header_line_is_answered(a_kind_of_this_tests_own, monkeypatch, how):
    from utk_curio.backend.app import reads as backend_reads

    into = a_kind_of_this_tests_own / "made.txt"
    with _asked(how, monkeypatch):
        answer = backend_reads.read(KIND, [], {"length": FILLS_THE_LINE}, into=into, account=None)

    assert len(json.dumps(answer)) == FILLS_THE_LINE
    assert into.read_text(encoding="utf-8") == "made"


@pytest.mark.parametrize("how", ["over-http", "in-this-process"])
def test_an_answer_past_its_header_line_is_refused_in_words(a_kind_of_this_tests_own, monkeypatch, how):
    from utk_curio.backend.app import reads as backend_reads
    from utk_curio.sandbox.reads import ReadRefused

    into = a_kind_of_this_tests_own / "made.txt"
    with _asked(how, monkeypatch), pytest.raises(ReadRefused) as refused:
        backend_reads.read(KIND, [], {"length": FILLS_THE_LINE + 1}, into=into, account=None)

    assert (refused.value.status, refused.value.code, str(refused.value)) == (
        400, "too-large",
        "This read's answer takes more than 65,520 bytes, more than the sandbox sends beside the file it made.",
    )
    assert not into.exists()


def test_a_json_header_takes_at_most_what_one_header_line_holds():
    from utk_curio.sandbox import reads

    assert reads.HEADER_LINE_BYTES == http.client._MAXLINE == 65_536
    assert [reads.most_in_a_header(name) for name in ("X-Curio-Frame-Metadata", "X-Curio-Schema")] == [
        65_536 - len("X-Curio-Frame-Metadata: \r\n"), 65_536 - len("X-Curio-Schema: \r\n"),
    ] == [FILLS_THE_METADATA_LINE, FILLS_THE_SCHEMA_LINE]


def _geo_table(metadata_length: int):
    """A geo table of one point whose metadata, which node code sets, takes
    *metadata_length* bytes of JSON."""
    import geopandas as gpd
    from shapely.geometry import Point

    frame = gpd.GeoDataFrame({"n": [1]}, geometry=[Point(0, 0)], crs="EPSG:4326")
    frame.__dict__["metadata"] = {"name": "x" * (metadata_length - len(json.dumps({"name": ""})))}
    return frame


def _wide_table():
    """A table of one row and 1,000 columns, whose names and types take 77
    bytes of JSON each, 77,000 together, more than one header line holds."""
    import pandas as pd

    return pd.DataFrame({f"{index:04d}" + "c" * 60: [index] for index in range(1_000)})


def _arrow_read(art_id):
    """The Arrow read of the stored table *art_id* the backend makes for a
    page (``api/routes.relay_artifact``), over the sandbox's own HTTP."""
    from utk_curio.backend.app.execution import sandbox_client
    from utk_curio.sandbox.app.api import ARROW_IPC_MIME

    return sandbox_client.sandbox_request(
        "get", "/get", label="/get arrow", timeout=60, stream=True, params={"fileName": art_id},
        headers={"Accept": ARROW_IPC_MIME, "X-Curio-Accept-Geometry": "wkb"},
    )


def test_a_geo_tables_metadata_that_fills_its_header_line_is_sent_beside_its_arrow_rows(workspace, monkeypatch):
    import pyarrow as pa

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    frame = _geo_table(FILLS_THE_METADATA_LINE)
    art_id = save_to_duckdb(frame, node_id="n")
    with _served(monkeypatch):
        answered = _arrow_read(art_id)
        sent = answered.headers.get("X-Curio-Frame-Metadata", "")
        rows = pa.ipc.open_stream(answered.content).read_all().num_rows

    assert (answered.status_code, len(sent), rows) == (200, FILLS_THE_METADATA_LINE, 1)
    assert json.loads(sent) == frame.__dict__["metadata"]


#: A stored table whose JSON header passes its line, the header, and the
#: words the Arrow route refuses it in.
PAST_ITS_LINE = {
    "a-geo-tables-metadata": (
        lambda: _geo_table(FILLS_THE_METADATA_LINE + 1),
        "This table's X-Curio-Frame-Metadata header takes more than 65,510 bytes, more than the sandbox "
        "sends beside its Arrow rows; re-request without the Arrow Accept header.",
    ),
    "a-tables-column-types": (
        _wide_table,
        "This table's X-Curio-Schema header takes more than 65,518 bytes, more than the sandbox sends "
        "beside its Arrow rows; re-request without the Arrow Accept header.",
    ),
}


@pytest.mark.parametrize("made, words", list(PAST_ITS_LINE.values()), ids=list(PAST_ITS_LINE))
def test_a_tables_json_header_past_its_line_is_refused_in_words(workspace, monkeypatch, made, words):
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    art_id = save_to_duckdb(made(), node_id="n")
    with _served(monkeypatch):
        answered = _arrow_read(art_id)
        body = answered.json()

    assert (answered.status_code, body["error"], body["message"]) == (415, "not_acceptable", words)


#: The Arrow route's headers that list a table's index levels and its
#: columns it sends encoded, with the most bytes of JSON one header line
#: holds beside each name.
LIST_LINES = {
    "X-Curio-Index-Columns": 65_511,
    "X-Curio-Resettable-Index-Columns": 65_500,
    "X-Curio-Encoded-Object-Columns": 65_502,
}


def _listing(monkeypatch, header: str, length: int) -> list[str]:
    """Make the Arrow route's *header* list one name whose JSON takes
    *length* bytes, in place of what it reads of the stored file: its index
    levels (``codec.stored_index_levels``) or its columns it sends encoded
    (``parsers.open_tabular_arrow_from_duckdb``). A stored table names each
    of them among its column types too, a header the route holds to its
    line before them."""
    from utk_curio.sandbox.app import api

    listed = ["x" * (length - len(json.dumps([""])))]
    if header == "X-Curio-Encoded-Object-Columns":
        opened = api.open_tabular_arrow_from_duckdb

        def with_encoded(*args, **kwargs):
            parquet_file, kind, metadata, _encoded, crs = opened(*args, **kwargs)
            return parquet_file, kind, metadata, listed, crs

        monkeypatch.setattr(api, "open_tabular_arrow_from_duckdb", with_encoded)
    else:
        resettable = listed if header == "X-Curio-Resettable-Index-Columns" else []
        monkeypatch.setattr(api, "stored_index_levels", lambda *_args, **_kwargs: (listed, resettable))
    return listed


def _a_stored_table() -> str:
    import pandas as pd

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(pd.DataFrame({"n": [1]}), node_id="n")


@pytest.mark.parametrize("header", list(LIST_LINES))
def test_a_tables_list_header_that_fills_its_line_is_sent_beside_its_arrow_rows(workspace, monkeypatch, header):
    import pyarrow as pa

    from utk_curio.sandbox import reads

    art_id = _a_stored_table()
    listed = _listing(monkeypatch, header, LIST_LINES[header])
    with _served(monkeypatch):
        answered = _arrow_read(art_id)
        sent = answered.headers.get(header, "")
        rows = pa.ipc.open_stream(answered.content).read_all().num_rows

    assert reads.most_in_a_header(header) == LIST_LINES[header]
    assert (answered.status_code, len(sent), rows) == (200, LIST_LINES[header], 1)
    assert json.loads(sent) == listed


@pytest.mark.parametrize("header", list(LIST_LINES))
def test_a_tables_list_header_past_its_line_is_refused_in_words(workspace, monkeypatch, header):
    art_id = _a_stored_table()
    _listing(monkeypatch, header, LIST_LINES[header] + 1)
    with _served(monkeypatch):
        answered = _arrow_read(art_id)
        body = answered.json()

    assert (answered.status_code, body["error"], body["message"]) == (415, "not_acceptable", (
        f"This table's {header} header takes more than {LIST_LINES[header]:,} bytes, more than the sandbox "
        "sends beside its Arrow rows; re-request without the Arrow Accept header."
    ))


#: The most bytes of JSON one header line holds beside the raster route's
#: ``X-Curio-Raster: ``.
FILLS_THE_RASTER_LINE = 65_518


def _a_stored_raster(folder) -> str:
    """A raster of 2 by 2 cells a Python node returned, stored: its id."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    from utk_curio.sandbox.util.parsers import save_to_duckdb

    path = str(folder / "cells.tif")
    with rasterio.open(path, "w", driver="GTiff", width=2, height=2, count=1, dtype="float32",
                       crs="EPSG:3395", transform=from_origin(0, 20, 10, 10)) as target:
        target.write(np.ones((1, 2, 2), dtype="float32"))
    with rasterio.open(path) as dataset:
        return save_to_duckdb(dataset, node_id="n")


def _described_in(monkeypatch, length: int) -> dict:
    """Make the raster route describe a raster in JSON of *length* bytes:
    what it reads of the raster (``rasters.checked_meta``) with a WKT that
    long, which a raster's own never is (``rasters.raster_meta`` keeps 256
    characters of one). The read is made in the server's process."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.util import rasters

    checked = rasters.checked_meta
    described = {}

    def at_its_length(dataset, **kwargs):
        meta = checked(dataset, **kwargs)
        described.update(meta, crsWkt="x" * (length - len(json.dumps({**meta, "crsWkt": ""}))))
        return dict(described)

    monkeypatch.setattr(rasters, "checked_meta", at_its_length)
    monkeypatch.setattr(api, "_isolation_state", False)
    return described


def _raster_read(art_id):
    """The read of the raster *art_id* the backend makes for a page
    (``api/routes``), over the sandbox's own HTTP."""
    from utk_curio.backend.app.execution import sandbox_client

    return sandbox_client.sandbox_request(
        "get", "/raster", label="/raster", timeout=60, stream=True, params={"fileName": art_id},
    )


def test_a_rasters_description_that_fills_its_header_line_is_sent_beside_its_geotiff(workspace, monkeypatch):
    from rasterio.io import MemoryFile

    from utk_curio.sandbox import reads

    art_id = _a_stored_raster(workspace)
    described = _described_in(monkeypatch, FILLS_THE_RASTER_LINE)
    with _served(monkeypatch):
        answered = _raster_read(art_id)
        sent = answered.headers.get("X-Curio-Raster", "")
        geotiff = answered.content

    assert reads.most_in_a_header("X-Curio-Raster") == FILLS_THE_RASTER_LINE
    assert (answered.status_code, len(sent)) == (200, FILLS_THE_RASTER_LINE)
    assert json.loads(sent) == described
    with MemoryFile(geotiff) as memory, memory.open() as served:
        assert (served.width, served.height) == (2, 2)


def test_a_rasters_description_past_its_header_line_is_refused_in_words(workspace, monkeypatch):
    art_id = _a_stored_raster(workspace)
    _described_in(monkeypatch, FILLS_THE_RASTER_LINE + 1)
    with _served(monkeypatch):
        answered = _raster_read(art_id)
        body = answered.json()

    assert (answered.status_code, body["error"], body["message"]) == (400, "too-large", (
        "This raster's X-Curio-Raster header takes more than 65,518 bytes, more than the sandbox sends "
        "beside its GeoTIFF."
    ))
