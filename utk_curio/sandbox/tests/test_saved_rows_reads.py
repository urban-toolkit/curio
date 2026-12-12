"""The reads of a dataset's rows the backend asks the sandbox for as it
imports, publishes, installs and copies one, each made in a process of its
own while isolation is on: a CSV or GeoJSON dataset's count
(``dataset.count``), the media URLs a saved output's rows hold
(``media.refs``), and a copy's paths pointed at the account it goes into
(``carry.paths``). The backend's process parses none of the rows, and each
read answers as the same function answers with isolation off. A saved
output's media URLs are read, and a copy's paths pointed, at the run's
memory budget, and a read of the media URLs whose answer is past the cap of a
read's answer fails their record.

Each test takes a sandbox whose isolation is on (``read_children`` in
conftest.py), whose zygote notes what each child it forks reads. Names main
lacks are looked up inside the tests, so the module imports there and each
test fails on its own.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.sandbox.tests.test_confined_reads import (
    EMPTY_DICTS,
    MARKER,
    _parses_holding,
    _the_backend_asks_this_sandbox,
)

#: A run's own folder (``media_dirs.kept_media_name``), and a collection and
#: the id of one of its files.
RUN = "k" + "0123456789abcdef" * 2
COLLECTION = "imported.x0123456789ab"
FILE_ID = "0123456789abcdef"

#: A media URL of FILE_ID's frame derived in the run's folder RUN.
URL = f"/api/datasets/{COLLECTION}/media/{FILE_ID}?variant=original&kept={RUN}"

#: How many rows the datasets of these tests hold.
ROWS = 5_000


def _the_backends_isolation_on(monkeypatch) -> list:
    """The backend's isolation on, its reads made by this sandbox's
    ``/read``: what the backend asked the sandbox for, in order."""
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    return _the_backend_asks_this_sandbox(monkeypatch)


def _isolation_off(monkeypatch) -> None:
    """The sandbox's isolation off, and the backend's, so a read is made in
    this process."""
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setenv("CURIO_ISOLATION", "off")


def _csv_readers_made_here(monkeypatch) -> list:
    """A line for each CSV reader this process makes from now on, in a list
    that grows as it makes one."""
    import csv

    real = csv.reader
    made = []

    def reader(*args, **kwargs):
        made.append("csv.reader")
        return real(*args, **kwargs)

    monkeypatch.setattr(csv, "reader", reader)
    return made


def _parquet_rows_read_here(monkeypatch) -> list:
    """The name of each read of a Parquet file's rows this process makes
    from now on (``read_table``, and ``ParquetFile``'s ``read``,
    ``read_row_group``, ``read_row_groups`` and ``iter_batches``), in a list
    that grows as it makes one. A read of a file's footer alone is not among
    them."""
    import pyarrow.parquet as pq

    read_here = []

    def recorded(name, real):
        def read(*args, **kwargs):
            read_here.append(name)
            return real(*args, **kwargs)
        return read

    monkeypatch.setattr(pq, "read_table", recorded("read_table", pq.read_table))
    for name in ("read", "read_row_group", "read_row_groups", "iter_batches"):
        monkeypatch.setattr(pq.ParquetFile, name, recorded(name, getattr(pq.ParquetFile, name)))
    return read_here


def _a_dataset(folder, fmt):
    """A CSV or a GeoJSON dataset of :data:`ROWS` rows in *folder*'s
    ``datasets/``, the last naming :data:`MARKER`: its data file."""
    data = folder / "datasets" / "stops@1" / "data"
    data.mkdir(parents=True, exist_ok=True)
    stops = [f"{index:07d}" for index in range(ROWS - 1)] + [MARKER]
    if fmt == "csv":
        path = data / "stops.csv"
        path.write_text("stop,riders\n" + "".join(f"{stop},{at}\n" for at, stop in enumerate(stops)), encoding="utf-8")
        return path
    path = data / "stops.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"stop": stop}, "geometry": {"type": "Point", "coordinates": [-87.62, 41.88]}}
        for stop in stops
    ]}), encoding="utf-8")
    return path


@pytest.mark.parametrize("fmt", ["csv", "geojson"])
def test_the_backends_count_of_a_csv_or_geojson_dataset_is_made_in_a_child(read_children, monkeypatch, fmt):
    """With isolation on, the backend's count of a CSV dataset's rows or of
    a GeoJSON dataset's features (``file_meta.count_file``) is made in one
    child, and this process parses none of the file; the count is the one
    it gives with isolation off."""
    from utk_curio.backend.app.datasets.infrastructure.file_meta import count_file

    path = _a_dataset(read_children.folder, fmt)
    asked = _the_backends_isolation_on(monkeypatch)
    parsed = _parses_holding(MARKER, monkeypatch)
    readers = _csv_readers_made_here(monkeypatch)

    isolated = count_file(path, fmt, account=None)
    parsed_here, read_here = list(parsed), list(readers)
    _isolation_off(monkeypatch)
    in_process = count_file(path, fmt, account=None)

    assert parsed_here == [], f"this process parsed the dataset, as JSON texts of {parsed_here} characters"
    assert read_here == [], "this process read the dataset's CSV"
    assert asked == ["dataset.count"], asked
    assert read_children.reads() == ["dataset.count"], "no child counted the dataset"
    assert isolated == in_process == ((ROWS, None) if fmt == "csv" else (None, ROWS))


def _a_saved_output(folder, name):
    """The path of the data file *name* of a saved output in *folder*'s
    ``datasets/``, its folder made."""
    data = folder / "datasets" / "computed.flow.node@1" / "data"
    data.mkdir(parents=True, exist_ok=True)
    return data / name


@pytest.mark.parametrize("fmt", ["json", "parquet-past-its-caps"])
def test_a_saved_outputs_media_urls_are_read_in_a_child(read_children, monkeypatch, fmt):
    """With isolation on, the media URLs of a saved output's JSON rows, and
    of its Parquet rows past the caps the backend reads them in place within
    (``saved_rows``), are read by the read ``media.refs`` in one child: this
    process parses none of the JSON and reads none of the Parquet rows. What
    the rows name is what they name with isolation off."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.sandbox.util import saved_rows

    rows = [{"image": URL, "note": MARKER}] + [{"image": None, "note": f"{at:07d}"} for at in range(ROWS - 1)]
    if fmt == "json":
        data = _a_saved_output(read_children.folder, "rows.json")
        data.write_text(json.dumps(rows), encoding="utf-8")
    else:
        data = _a_saved_output(read_children.folder, "rows.parquet")
        pq.write_table(pa.Table.from_pylist(rows), data)
        monkeypatch.setattr(saved_rows, "MAX_TEXT_GROUP_BYTES", 0)
    asked = _the_backends_isolation_on(monkeypatch)
    parsed = _parses_holding(MARKER, monkeypatch)
    read_here = _parquet_rows_read_here(monkeypatch)

    isolated = media_records.named_in_file(data, account=None)
    parsed_here, rows_here = list(parsed), list(read_here)
    _isolation_off(monkeypatch)
    in_process = media_records.named_in_file(data, account=None)

    assert parsed_here == [], f"this process parsed the rows, as JSON texts of {parsed_here} characters"
    assert rows_here == [], f"this process read the rows: {rows_here}"
    assert asked == ["media.refs"], asked
    assert read_children.reads() == ["media.refs"], "no child read the rows"
    assert isolated == in_process == media_records.Named(frozenset({RUN}), {COLLECTION: {FILE_ID}})


def test_a_saved_outputs_media_urls_whose_answer_is_past_a_reads_cap_raise_and_keep_the_last_record(
    read_children, monkeypatch,
):
    """With isolation on, a saved output's rows whose answer of the read
    ``media.refs`` is past the cap of a read's answer
    (``protocol.MAX_MANIFEST_BYTES``, lowered here to 64 bytes) end without a
    result: the sandbox answers 500 ``read-failed``, and the record raises
    what the read raised, so the install, copy or publish that asked fails;
    the record beside the rows is left as it was. With the cap as it was,
    the same rows are recorded."""
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.sandbox.isolation import protocol
    from utk_curio.sandbox.reads import ReadRefused

    data = _a_saved_output(read_children.folder, "rows.json")
    data.write_text(json.dumps([{"image": URL}]), encoding="utf-8")
    record = media_records.record_path(data)
    record.write_text(json.dumps({"folders": ["k" + "f" * 32]}), encoding="utf-8")
    before = record.read_bytes()
    _the_backends_isolation_on(monkeypatch)
    cap = protocol.MAX_MANIFEST_BYTES
    monkeypatch.setattr(protocol, "MAX_MANIFEST_BYTES", 64)

    with pytest.raises(ReadRefused) as caught:
        media_records.write_record(data, account=None)
    kept = record.read_bytes()
    monkeypatch.setattr(protocol, "MAX_MANIFEST_BYTES", cap)

    assert (caught.value.status, caught.value.code) == (500, "read-failed"), caught.value
    assert kept == before
    assert media_records.write_record(data, account=None) == {RUN}
    assert read_children.reads() == ["media.refs", "media.refs"], "no child read the rows"


def _rows_unlike(path, expected) -> list:
    """What of the Parquet file at *path* is unlike *expected*, its columns
    by name: its columns' names or its row count when they differ, else its
    first three rows that differ, each ``(row, what it holds, what was
    expected)``; [] when it holds *expected* exactly. A few lines at most,
    since pytest's full diff of two tables of :data:`ROWS` paths that all
    differ (``difflib.ndiff``) ran past the unit job's timeout."""
    import pyarrow.parquet as pq

    held = pq.read_table(path).to_pydict()
    if list(held) != list(expected):
        return [("columns", list(held), list(expected))]
    rows = list(zip(*held.values()))
    wanted = list(zip(*expected.values()))
    if len(rows) != len(wanted):
        return [("rows", len(rows), len(wanted))]
    return [(at, row, want) for at, (row, want) in enumerate(zip(rows, wanted)) if row != want][:3]


def test_a_copys_paths_are_pointed_in_a_child(read_children, monkeypatch):
    """With isolation on, a copy's Parquet table (``carry.point_paths_at``)
    has its paths pointed at the account it goes into by the read
    ``carry.paths`` in one child, and this process reads none of its rows.
    The table it leaves holds every row as it was, each path in a run's own
    folder pointed at the same file of that folder in the account's media
    folder as the backend names it with isolation on
    (``media_dirs.derived_root``). With isolation off, the same table is
    pointed in this process, and holds the same rows, its paths pointed at
    the media folder named with isolation off, another folder. Each table is
    compared with the rows it should hold (:func:`_rows_unlike`)."""
    import shutil

    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    def frames(key):
        return [str(media_dirs.derived_root(key, kept=RUN) / "frames" / COLLECTION / f"{at}.jpg") for at in range(ROWS)]

    data = read_children.folder / "datasets" / "copy" / "rows.parquet"
    data.parent.mkdir(parents=True)
    pq.write_table(pa.table({"path": frames("8"), "riders": list(range(ROWS))}), data)
    again = data.with_name("again.parquet")
    shutil.copyfile(data, again)
    asked = _the_backends_isolation_on(monkeypatch)
    read_here = _parquet_rows_read_here(monkeypatch)

    isolated = carry.point_paths_at(data, "9", account=None)
    rows_here = list(read_here)
    pointed_in_a_child = {"path": frames("9"), "riders": list(range(ROWS))}
    _isolation_off(monkeypatch)
    in_process = carry.point_paths_at(again, "9", account=None)
    pointed_here = {"path": frames("9"), "riders": list(range(ROWS))}

    assert rows_here == [], f"this process read the table's rows: {rows_here}"
    assert asked == ["carry.paths"], asked
    assert read_children.reads() == ["carry.paths"], "no child pointed the table's paths"
    assert isolated is True and in_process is True
    assert _rows_unlike(data, pointed_in_a_child) == []
    assert _rows_unlike(again, pointed_here) == []


def test_a_saved_outputs_media_urls_are_read_at_the_runs_budget(read_children, monkeypatch):
    """A saved output's JSON rows are read for their media URLs
    (``media.refs``) at the run's memory budget (``--exec-memory-mb``), not
    at a read's: with reads held to 64 MB and runs to 512 MB, rows that hold
    :data:`EMPTY_DICTS` empty dicts beside a media URL, about 150 MB once
    parsed, are read in one child, and their record names the run's
    folder."""
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import node_cgroups, runner

    if read_children.memory_limit != node_cgroups.CGROUP:
        pytest.fail("the zygote's children have no cgroup here; CI gives them one")
    monkeypatch.setattr(runner, "READ_MEMORY_MB", 64, raising=False)
    config = read_children.config
    runs_at_512 = runner.IsolationConfig(
        socket_path=config.socket_path, limits={**config.limits, "memory_mb": 512}, wall_timeout=config.wall_timeout,
        exec_uid=config.exec_uid, parallelism=config.parallelism, read_parallelism=config.read_parallelism,
    )
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, runs_at_512))
    data = _a_saved_output(read_children.folder, "rows.json")
    data.write_text(json.dumps([{"image": URL}] + [{}] * EMPTY_DICTS), encoding="utf-8")
    _the_backends_isolation_on(monkeypatch)

    assert media_records.write_record(data, account=None) == {RUN}
    assert read_children.reads() == ["media.refs"], "no child read the output's rows"


#: How many rows the table of
#: :func:`test_a_copys_paths_are_pointed_at_the_runs_budget` holds, in one
#: row group: each the same path of about 150 bytes, so the file is small,
#: and the read that points them holds the row group, its paths as Python
#: text and its pointed paths at once, about 140 MB.
BUDGET_ROWS = 200_000


def test_a_copys_paths_are_pointed_at_the_runs_budget(read_children, monkeypatch):
    """A copy's Parquet table has its paths pointed at the account it goes
    into (``carry.paths``) at the run's memory budget
    (``--exec-memory-mb``), not at a read's, as a saved output's media URLs
    are read: with reads held to 64 MB and runs to 512 MB, a table of
    :data:`BUDGET_ROWS` paths in a run's own folder, in one row group, which
    the read holds whole as it points it, is pointed in one child, every row
    of it."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.discovery.infrastructure import media_dirs
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import node_cgroups, runner

    if read_children.memory_limit != node_cgroups.CGROUP:
        pytest.fail("the zygote's children have no cgroup here; CI gives them one")
    monkeypatch.setattr(runner, "READ_MEMORY_MB", 64, raising=False)
    config = read_children.config
    runs_at_512 = runner.IsolationConfig(
        socket_path=config.socket_path, limits={**config.limits, "memory_mb": 512}, wall_timeout=config.wall_timeout,
        exec_uid=config.exec_uid, parallelism=config.parallelism, read_parallelism=config.read_parallelism,
    )
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, runs_at_512))
    _the_backends_isolation_on(monkeypatch)

    def frame(key):
        return str(media_dirs.derived_root(key, kept=RUN) / "frames" / COLLECTION / "0.jpg")

    data = read_children.folder / "datasets" / "copy" / "rows.parquet"
    data.parent.mkdir(parents=True)
    pq.write_table(pa.table({"path": [frame("8")] * BUDGET_ROWS}), data, row_group_size=BUDGET_ROWS)

    assert pq.ParquetFile(data).metadata.num_row_groups == 1
    assert carry.point_paths_at(data, "9", account=None) is True
    assert read_children.reads() == ["carry.paths"], "no child pointed the table's paths"
    assert _rows_unlike(data, {"path": [frame("9")] * BUDGET_ROWS}) == []
