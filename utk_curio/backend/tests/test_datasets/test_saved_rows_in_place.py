"""What the backend reads of a saved output's rows itself, and what it asks
the sandbox's reads for: the media URLs the rows hold, which the record
beside its data file keeps (``media_records.named_in_file``), and the paths
of a copy's table (``carry.point_paths_at``).

With isolation on, each read the backend asks for is answered by the
sandbox's own route in this process (``sandbox_reads.answered_here``), so a
parse of the rows, or a read of a Parquet file's rows, on a thread that is
not answering a read is the backend's own. The rows lie in the launch
folder's ``datasets/``, a folder those reads come from. Names main lacks are
looked up inside the tests, so the module imports there and each test fails
on its own.
"""
from __future__ import annotations

import json

import pytest

from utk_curio.backend.tests._support import sandbox_reads

#: A run's own folder (``media_dirs.kept_media_name``), and a collection and
#: the id of one of its files.
RUN = "k" + "0123456789abcdef" * 2
COLLECTION = "imported.x0123456789ab"
FILE_ID = "0123456789abcdef"

#: A media URL of FILE_ID's frame derived in the run's folder RUN.
URL = f"/api/datasets/{COLLECTION}/media/{FILE_ID}?variant=original&kept={RUN}"

#: A text the rows hold that no answer of a read holds.
MARKER = "marker-5e0c71b9d2a34f68"


def _isolation_on(monkeypatch) -> list:
    """The backend's isolation on, each read it asks for answered by the
    sandbox's own route in this process; the kind of each read asked."""
    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    return sandbox_reads.answered_here(monkeypatch)


def _parsed_here(monkeypatch) -> list:
    """The length of each JSON text holding :data:`MARKER` that this process
    parses from now on, on a thread that is not answering a read, in a list
    that grows as it parses one."""
    real_decode = json.JSONDecoder.decode
    parsed = []

    def decode(self, text, *args, **kwargs):
        if isinstance(text, str) and MARKER in text and not sandbox_reads.answering_a_read():
            parsed.append(len(text))
        return real_decode(self, text, *args, **kwargs)

    monkeypatch.setattr(json.JSONDecoder, "decode", decode)
    return parsed


def _rows_read_here(monkeypatch) -> list:
    """The name of each read of a Parquet file's rows this process makes
    from now on, on a thread that is not answering a read (``read_table``,
    and ``ParquetFile``'s ``read``, ``read_row_group``, ``read_row_groups``
    and ``iter_batches``), in a list that grows as it makes one. A read of
    a file's footer alone is not among them."""
    import pyarrow.parquet as pq

    read_here = []

    def recorded(name, real):
        def read(*args, **kwargs):
            if not sandbox_reads.answering_a_read():
                read_here.append(name)
            return real(*args, **kwargs)
        return read

    monkeypatch.setattr(pq, "read_table", recorded("read_table", pq.read_table))
    for name in ("read", "read_row_group", "read_row_groups", "iter_batches"):
        monkeypatch.setattr(pq.ParquetFile, name, recorded(name, getattr(pq.ParquetFile, name)))
    return read_here


def _output(tmp_path, name):
    """The path of the data file *name* of a saved output in the launch
    folder's ``datasets/``, its folder made."""
    folder = tmp_path / "datasets" / "computed.flow.node@1" / "data"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / name


#: A saved output's JSON rows that name :data:`URL`, by how JSON writes the
#: characters of its start: as they are, each slash after a backslash, and
#: each slash by its code; and rows whose bytes name no media URL. Each: the
#: text, and the runs' folders its record names.
JSON_ROWS = {
    "as-they-are": (json.dumps([{"image": URL, "note": MARKER}]), {RUN}),
    "a-slash-after-a-backslash": (json.dumps([{"image": URL, "note": MARKER}]).replace("/", "\\/"), {RUN}),
    "a-slash-by-its-code": (json.dumps([{"image": URL, "note": MARKER}]).replace("/", "\\u002f"), {RUN}),
    "no-media-url": (json.dumps([{"image": "/elsewhere/0.jpg", "note": MARKER}]), set()),
}


@pytest.mark.parametrize("written", list(JSON_ROWS))
def test_a_json_outputs_rows_are_parsed_by_a_read_only_when_their_bytes_can_name_media(
    app, tmp_path, monkeypatch, written,
):
    """With isolation on, a saved output's JSON rows whose bytes can name a
    media URL (``saved_rows.may_name_media``), in each form JSON writes its
    characters in, are parsed by the read ``media.refs``, and the record
    beside them names the run's folder; rows whose bytes cannot name one ask
    no read, and no record is kept for them. The backend parses neither."""
    from utk_curio.backend.app.datasets.install import media_records

    text, folders = JSON_ROWS[written]
    data = _output(tmp_path, "rows.json")
    data.write_text(text, encoding="utf-8")
    asked = _isolation_on(monkeypatch)
    parsed = _parsed_here(monkeypatch)

    recorded = media_records.write_record(data, account=None)

    assert parsed == [], f"the backend parsed the rows, as JSON texts of {parsed} characters"
    assert asked == (["media.refs"] if folders else []), asked
    assert recorded == folders
    record = media_records.record_path(data)
    kept = json.loads(record.read_text(encoding="utf-8")) if record.exists() else None
    assert kept == ({"folders": sorted(folders)} if folders else None), kept


def _a_parquet_output(data):
    """Write the saved output's Parquet file *data*, whose rows name
    :data:`URL` in a text column and, as JSON text, in a column its decode
    sidecar names as an object column; *data*."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pq.write_table(pa.table({
        "frame": [URL, URL, "/elsewhere/0.jpg"],
        "cell": [json.dumps({"image": URL}), "{}", "{}"],
        "riders": [1, 2, 3],
    }), data)
    data.with_name(data.name + ".decode.json").write_text(
        json.dumps({"encoded_object_columns": ["cell"]}), encoding="utf-8",
    )
    return data


def _footer_bytes(data):
    """How many bytes the footer of the Parquet file *data* holds."""
    from utk_curio.sandbox.util import saved_rows

    with open(data, "rb") as handle:
        return saved_rows.footer_length(handle)


def _text_group_bytes(data):
    """The most bytes of text a row group of the Parquet file *data* holds
    once read, as its footer tells it."""
    import pyarrow.parquet as pq

    from utk_curio.sandbox.util import saved_rows

    return saved_rows.text_group_bytes(pq.read_metadata(data), {"frame", "cell"})


def _sidecar_bytes(data):
    """How many bytes the decode sidecar of the Parquet file *data* holds."""
    return len(data.with_name(data.name + ".decode.json").read_bytes())


#: Each cap the backend reads a saved output's Parquet file in place within
#: (``saved_rows``), and what of the file it holds to it.
CAPS = {
    "MAX_FOOTER_BYTES": _footer_bytes,
    "MAX_TEXT_GROUP_BYTES": _text_group_bytes,
    "MAX_SIDECAR_BYTES": _sidecar_bytes,
}


@pytest.mark.parametrize("cap", list(CAPS))
def test_a_parquet_output_at_a_cap_is_read_here_and_past_it_by_a_read(app, tmp_path, monkeypatch, cap):
    """With isolation on, a saved output's Parquet file whose footer, row
    group's text or decode sidecar is at its cap has its rows read in place,
    and no read is asked; one past it has them read by the read
    ``media.refs``, and the backend reads none of its rows. Both name the
    same run's folder and the same collection's file."""
    from utk_curio.backend.app.datasets.install import media_records
    from utk_curio.sandbox.util import saved_rows

    data = _a_parquet_output(_output(tmp_path, "rows.parquet"))
    at = CAPS[cap](data)
    asked = _isolation_on(monkeypatch)
    read_here = _rows_read_here(monkeypatch)

    monkeypatch.setattr(saved_rows, cap, at)
    in_place = media_records.named_in_file(data, account=None)
    asked_in_place, read_in_place = list(asked), list(read_here)
    monkeypatch.setattr(saved_rows, cap, at - 1)
    by_a_read = media_records.named_in_file(data, account=None)

    assert asked_in_place == [], f"a file at the cap asked {asked_in_place}"
    assert read_in_place, "a file at the cap was not read in place"
    assert asked == ["media.refs"], asked
    assert read_here == read_in_place, f"the backend read the rows of a file past the cap: {read_here}"
    assert in_place == by_a_read == media_records.Named(frozenset({RUN}), {COLLECTION: {FILE_ID}})


def test_a_parquet_output_whose_text_lies_in_lists_is_read_by_a_read(app, tmp_path, monkeypatch):
    """With isolation on, a saved output's Parquet file with a column of
    lists of text has its rows read by the read ``media.refs``, whatever its
    size, and the backend reads none of them; the record names the run's
    folder a URL in a list names."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.install import media_records

    data = _output(tmp_path, "rows.parquet")
    pq.write_table(pa.table({"frames": [[URL, "/elsewhere/0.jpg"], []], "riders": [1, 2]}), data)
    asked = _isolation_on(monkeypatch)
    read_here = _rows_read_here(monkeypatch)

    recorded = media_records.write_record(data, account=None)

    assert read_here == [], f"the backend read the rows: {read_here}"
    assert asked == ["media.refs"], asked
    assert recorded == {RUN}


def _raises_and_keeps_the_last_record(tmp_path, monkeypatch, raised):
    """With isolation on and each read raising *raised*, the record of a
    saved output's JSON rows that name :data:`URL`, beside which an earlier
    record lies, raises *raised* itself, and the earlier record is left as
    it was."""
    from utk_curio.backend.app import reads
    from utk_curio.backend.app.datasets.install import media_records

    data = _output(tmp_path, "rows.json")
    data.write_text(json.dumps([{"image": URL}]), encoding="utf-8")
    record = media_records.record_path(data)
    record.write_text(json.dumps({"folders": ["k" + "f" * 32]}), encoding="utf-8")
    before = record.read_bytes()

    def not_answered(*_args, **_kwargs):
        raise raised

    monkeypatch.setenv("CURIO_ISOLATION", "fork")
    monkeypatch.setattr(reads, "read", not_answered)

    with pytest.raises(type(raised)) as caught:
        media_records.write_record(data, account=None)

    assert caught.value is raised
    assert record.read_bytes() == before


@pytest.mark.parametrize("failure", ["the-sandbox-not-asked", "not-made-now"])
def test_a_media_record_whose_read_cannot_be_made_now_raises_and_keeps_the_last_record(
    app, tmp_path, monkeypatch, failure,
):
    """With isolation on, a saved output's rows whose read the sandbox could
    not be asked for, or refused as a read that cannot be made now, 503,
    raise what the read raised, so the install, copy or publish that asked
    fails and can be made again; the record beside the rows is left as it
    was."""
    from utk_curio.backend.app.execution.sandbox_client import SandboxTransportError
    from utk_curio.sandbox.reads import ReadRefused

    if failure == "the-sandbox-not-asked":
        raised = SandboxTransportError({"error": "unreachable", "message": "The sandbox could not be reached."}, 503)
    else:
        raised = ReadRefused(503, "runner-unavailable", "No read slot is free now.")
    _raises_and_keeps_the_last_record(tmp_path, monkeypatch, raised)


@pytest.mark.parametrize("ended", ["read-stopped", "read-failed", "in-this-process"])
def test_a_media_record_whose_read_ends_without_a_result_raises_and_keeps_the_last_record(
    app, tmp_path, monkeypatch, ended,
):
    """With isolation on, a saved output's rows whose read ended without a
    result (``reads.ended_without_a_result``), as the sandbox answers one
    whose process it stopped past its time or memory budget, 500
    ``read-stopped``, or whose answer it refused, 500 ``read-failed``, or
    as this process raises one (``reads.ReadFailed``), raise what the read
    raised, so the install, copy or publish that asked fails; the record
    beside the rows is left as it was."""
    from utk_curio.sandbox.reads import ReadFailed, ReadRefused

    if ended == "in-this-process":
        raised = ReadFailed("This read ended without a result.")
    else:
        raised = ReadRefused(500, ended, "This read ended without a result.")
    _raises_and_keeps_the_last_record(tmp_path, monkeypatch, raised)


#: The refusals of a read that say nothing of the rows it was to read, by
#: their code, as the sandbox's ``/read`` answers them: a file outside the
#: folders it reads from, a link, a file it does not find, and a read it
#: does not make. Each: its status and its words.
REFUSED_FOR_NO_REASON_OF_THE_ROWS = {
    "outside-the-read-folders": (403, "rows.json is not in a folder this sandbox reads from."),
    "a-link": (403, "rows.json is a link, which a read does not follow."),
    "not-found": (404, "rows.json is not there."),
    "bad-read": (400, "a read of a saved output's media names its format"),
}


@pytest.mark.parametrize("code", list(REFUSED_FOR_NO_REASON_OF_THE_ROWS))
def test_a_media_record_whose_read_is_refused_for_no_reason_of_the_rows_raises_and_keeps_the_last_record(
    app, tmp_path, monkeypatch, code,
):
    """With isolation on, a saved output's rows whose read the sandbox
    refuses with a status other than 422, which says nothing of them (a
    file outside the folders it reads from, a link, a file it does not
    find, a read it does not make), raise what the read raised, so the
    install, copy or publish that asked fails; the record beside the rows
    is left as it was."""
    from utk_curio.sandbox.reads import ReadRefused

    status, words = REFUSED_FOR_NO_REASON_OF_THE_ROWS[code]
    _raises_and_keeps_the_last_record(tmp_path, monkeypatch, ReadRefused(status, code, words))


def test_a_media_record_whose_rows_the_read_cannot_read_names_nothing_and_the_log_says_so(
    app, tmp_path, monkeypatch, caplog,
):
    """With isolation on, a saved output's JSON rows whose bytes can name
    :data:`URL` but that are not JSON, cut short, are refused by the read
    ``media.refs`` for a reason of the file's own, 422 ``unreadable``: their
    record raises nothing and names no runs' folder, none is kept beside
    them, and the log says which rows' files could not be read. So the
    install, copy or publish that asked goes on."""
    import logging

    from utk_curio.backend.app.datasets.install import media_records

    data = _output(tmp_path, "rows.json")
    data.write_text(json.dumps([{"image": URL}])[:-2], encoding="utf-8")
    asked = _isolation_on(monkeypatch)

    with caplog.at_level(logging.WARNING, logger=media_records.logger.name):
        recorded = media_records.write_record(data, account=None)

    assert asked == ["media.refs"], asked
    assert recorded == set()
    assert not media_records.record_path(data).exists()
    assert any(
        record.getMessage() == f"Could not read which files the rows of {data} name" for record in caplog.records
    ), caplog.text


#: Each copy's table, by its case: its columns, given the path of a frame in
#: a run's own folder of the account it is copied from.
TABLES = {
    "a-path-in-a-runs-folder": lambda frame: {"path": [frame], "riders": [1]},
    "a-path-elsewhere": lambda frame: {"path": ["/elsewhere/0.jpg"], "riders": [1]},
    "no-path-column": lambda frame: {"image": [frame], "riders": [1]},
    "a-path-column-of-numbers": lambda frame: {"path": [7], "riders": [1]},
}


@pytest.mark.parametrize("table", list(TABLES))
def test_a_copys_paths_are_pointed_by_a_read_and_its_rows_are_not_read_here(app, tmp_path, monkeypatch, table):
    """With isolation on, a copy's Parquet table whose schema has a ``path``
    column of text has its paths pointed at the account it goes into by the
    read ``carry.paths``: a path in a run's own folder at the same file of
    that account's copy of the folder, a path elsewhere left as it was. A table
    with no such column asks no read and is left as it is. The backend reads
    none of the rows."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.backend.app.datasets.install import carry
    from utk_curio.backend.app.discovery.infrastructure import media_dirs

    frame = str(media_dirs.derived_root("8", kept=RUN) / "frames" / COLLECTION / "0.jpg")
    data = tmp_path / "datasets" / "copy" / "rows.parquet"
    data.parent.mkdir(parents=True)
    columns = TABLES[table](frame)
    pq.write_table(pa.table(columns), data)
    written = data.read_bytes()
    asked = _isolation_on(monkeypatch)
    read_here = _rows_read_here(monkeypatch)

    changed = carry.point_paths_at(data, "9", account=None)

    assert read_here == [], f"the backend read the table's rows: {read_here}"
    assert asked == (["carry.paths"] if table in ("a-path-in-a-runs-folder", "a-path-elsewhere") else []), asked
    if table == "a-path-in-a-runs-folder":
        copy = str(media_dirs.derived_root("9", kept=RUN) / "frames" / COLLECTION / "0.jpg")
        assert changed is True
        assert pq.read_table(data).to_pydict() == {"path": [copy], "riders": [1]}
    else:
        assert changed is False
        assert data.read_bytes() == written
