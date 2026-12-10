"""Adding a JSON Lines table (``"format": "jsonl"``) from a storage source:
each file read a line at a time into Parquet parts, combined in line order
with one type per column, the lines it skipped counted and said, and its
size bounded as every bucket table's is.

The real lines are cut, byte for byte, from SAGE-IDOT's detections on
data.urbantk.org (``data/sage-idot-lines.jsonl``): three lines of
detections, an error report, an upload and a line cut short."""

from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import pytest

from utk_curio.backend.app.discovery.application import combine_tables, json_lines
from utk_curio.backend.app.discovery.domain.errors import DownloadTooLarge
from utk_curio.backend.app.discovery.domain.manifest import load_source_manifest
from utk_curio.backend.tests.test_discovery.conftest import a_storage_manifest, write_files, write_source

SOURCE = "source.example.folder@1"
FIXTURE = (Path(__file__).resolve().parent / "data" / "sage-idot-lines.jsonl").read_bytes()
RELPATH = "W042/data/W042_2025_07.jsonl"

DETECTIONS = {
    "id": "detections", "name": "Detections", "kind": "table", "format": "jsonl",
    "path": "{crossing}/data/*_{year:int}_{month:int}.jsonl",
    "options": {
        "parse": ["value"],
        "columns": {"timestamp": {"path": "timestamp", "type": "timestamp"},
                    "image_timestamp_ns": "value.image_timestamp_ns"},
        "unpack": [
            {"path": "value.models_results", "key": "model",
             "columns": {"inference_time_seconds": "inference_time_seconds"}},
            {"path": "detections",
             "columns": {"class": "class", "confidence": "confidence",
                         "x0": "bbox.0", "y0": "bbox.1", "x1": "bbox.2", "y1": "bbox.3"}},
        ],
    },
}

SKIPPED = (
    "3 of 6 lines skipped: "
    f"1 no list or object at value.models_results (first at line 4 of {RELPATH}); "
    f"1 value is not JSON text (first at line 5 of {RELPATH}); "
    f"1 not JSON (first at line 6 of {RELPATH})"
)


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


def a_source(discovery_dir, root, resources, **overrides):
    write_source(discovery_dir, SOURCE, a_storage_manifest(root, resources, **overrides))


def start(client, auth, resource_id, **body):
    return client.post(
        f"/api/discovery/sources/{SOURCE}/resources/{quote(resource_id, safe='')}/acquire",
        headers=auth, json=body,
    )


def finish(client, auth, res, timeout=30.0):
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


def added(client, auth, resource_id, **body):
    job = finish(client, auth, start(client, auth, resource_id, **body))
    assert job.get("status") == "completed", job.get("error")
    return job


def a_log(discovery_dir, tmp_path, files: dict[str, str | bytes], **resource):
    """A folder of JSON Lines files under ``log/``, one per day, as one table."""
    root = write_files(tmp_path / "f", {f"log/{name}": data for name, data in files.items()})
    a_source(discovery_dir, root, [{
        "id": "log", "name": "Log", "kind": "table", "format": "jsonl", "path": "log/{day:date}.jsonl",
        **resource,
    }])


def jsonl(*records) -> str:
    return "".join(json.dumps(record) + "\n" for record in records)


class TestTheDetectionsOfSageIdot:
    def test_each_detection_is_a_row_and_each_line_left_out_is_counted(
        self, client, auth, app, discovery_dir, tmp_path
    ):
        root = write_files(tmp_path / "idot", {RELPATH: FIXTURE})
        a_source(discovery_dir, root, [DETECTIONS])
        job = added(client, auth, "detections")
        frame = pd.read_parquet(job["dataset"]["path"])
        assert list(frame.columns) == [
            "timestamp", "image_timestamp_ns", "model", "inference_time_seconds", "class", "confidence",
            "x0", "y0", "x1", "y1", "crossing", "year", "month", "source_file",
        ]
        assert list(frame["model"]) == ["YOLOv5n", "YOLOv8n", "YOLOv10n", "YOLOv5n", "YOLOv8n"]
        assert list(frame["class"]) == ["car", "car", "car", "person", "car"]
        assert str(frame["image_timestamp_ns"].dtype) == "int64"
        assert list(frame["image_timestamp_ns"]) == [1752721216492384585] * 3 + [1752721225101747549] * 2
        # The line's time, a UTC time to the nanosecond: here the image's own.
        assert str(frame["timestamp"].dtype) == "datetime64[ns]"
        assert frame["timestamp"].iloc[0] == pd.Timestamp("2025-07-17 03:00:16.492384585")
        assert list(frame["timestamp"].astype("int64")) == list(frame["image_timestamp_ns"])
        assert frame.iloc[0][["x0", "y0", "x1", "y1"]].tolist() == [
            81.07574462890625, 861.7494506835938, 356.38250732421875, 977.5149536132812,
        ]
        assert frame.iloc[3]["inference_time_seconds"] == 1.8471455574035645
        assert set(frame["crossing"]) == {"W042"} and set(frame["year"]) == {2025} and set(frame["month"]) == {7}
        assert set(frame["source_file"]) == {RELPATH}
        assert job["dataset"]["rowCount"] == 5 and job["dataset"]["format"] == "parquet"
        assert job["note"] == SKIPPED
        assert job["stageMessage"] == f"Added to your Data Catalog; {SKIPPED}"
        assert job["dataset"]["description"] == f"Read from {RELPATH} of Example Folder; {SKIPPED}."

    def test_a_file_whose_lines_give_no_row_fails_saying_why(self, client, auth, app, discovery_dir, tmp_path):
        lines = FIXTURE.split(b"\n")
        root = write_files(tmp_path / "idot", {RELPATH: lines[3] + b"\n" + lines[4] + b"\n"})
        a_source(discovery_dir, root, [DETECTIONS])
        job = finish(client, auth, start(client, auth, "detections"))
        assert job["status"] == "failed"
        assert job["error"] == (
            "Detections: no line of its file gave a row; 2 of 2 lines skipped: "
            f"1 no list or object at value.models_results (first at line 1 of {RELPATH}); "
            f"1 value is not JSON text (first at line 2 of {RELPATH})"
        )

    def test_an_empty_file_fails_saying_so(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "idot", {RELPATH: b""})
        a_source(discovery_dir, root, [DETECTIONS])
        job = finish(client, auth, start(client, auth, "detections"))
        assert job["status"] == "failed"
        assert job["error"] == "Detections: no line of its file gave a row"

    def test_with_no_options_each_line_is_a_row_of_its_fields(self, client, auth, app, discovery_dir, tmp_path):
        root = write_files(tmp_path / "idot", {RELPATH: FIXTURE})
        a_source(discovery_dir, root, [{**DETECTIONS, "options": {}}])
        job = added(client, auth, "detections")
        frame = pd.read_parquet(job["dataset"]["path"])
        assert list(frame.columns)[:3] == ["timestamp", "name", "value"]
        assert list(frame["name"]) == [
            "object.detections.all", "object.detections.all", "object.detections.all", "plugin.error", "upload",
        ]
        # Four lines write NaN there, which reads as null; the upload names its file.
        assert frame["meta.filename"].isna().tolist() == [True, True, True, True, False]
        assert frame["meta.filename"].iloc[4] == "snapshot.jpg"
        assert frame.iloc[0]["value"].startswith('{"image_timestamp_ns": 1752721216492384585, ')
        assert job["note"] == f"1 of 6 lines skipped: 1 not JSON (first at line 6 of {RELPATH})"


class TestReadingAFileInParts:
    def test_rows_keep_their_line_order_across_parts_and_files(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(json_lines, "ROWS_PER_PART", 3)
        parts: list[int] = []
        real = json_lines.read

        def counting(*args, **kwargs):
            written = real(*args, **kwargs)
            parts.append(len(written))
            return written

        monkeypatch.setattr(json_lines, "read", counting)
        a_log(discovery_dir, tmp_path, {
            "2024-01-01.jsonl": jsonl(*({"n": n} for n in range(10))),
            "2024-01-02.jsonl": jsonl(*({"n": n} for n in range(10, 17))),
        })
        frame = pd.read_parquet(added(client, auth, "log")["dataset"]["path"])
        assert parts == [4, 3]
        assert list(frame["n"]) == list(range(17))
        assert list(frame["day"].astype(str)) == ["2024-01-01"] * 10 + ["2024-01-02"] * 7

    def test_a_column_takes_one_type_whatever_each_part_held(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(json_lines, "ROWS_PER_PART", 2)
        a_log(discovery_dir, tmp_path, {"2024-01-01.jsonl": jsonl(
            {"v": None, "t": 1, "big": 1, "flag": True, "score": 0.5},
            {"v": None, "t": 2, "big": 2, "flag": False, "score": 0.25},
            {"v": 1, "t": 3, "big": 2 ** 64, "flag": None, "score": 1.5},
            {"v": 2, "t": "x", "big": 3, "flag": True, "score": False},
            {"v": 2.5, "t": 4, "big": 4, "flag": 1, "score": 2.0},
            {"v": 3, "t": 5, "big": 5, "flag": False, "score": 3.5},
        )})
        frame = pd.read_parquet(added(client, auth, "log")["dataset"]["path"])
        assert str(frame["v"].dtype) == "float64"
        assert frame["v"].tolist()[2:] == [1.0, 2.0, 2.5, 3.0] and frame["v"].isna().tolist()[:2] == [True, True]
        assert frame["t"].tolist() == ["1", "2", "3", "x", "4", "5"]
        assert frame["big"].tolist() == ["1", "2", "18446744073709551616", "3", "4", "5"]
        # pandas 3 reads a missing text as NaN, older pandas as None.
        assert frame["flag"].isna().tolist() == [False, False, True, False, False, False]
        assert frame["flag"].dropna().tolist() == ["true", "false", "true", "1", "false"]
        # Arrow alone would read [1.5, false] as [1.5, 0.0].
        assert frame["score"].tolist() == ["0.5", "0.25", "1.5", "false", "2.0", "3.5"]

    def test_a_value_its_type_cannot_read_is_left_empty_and_counted_by_column(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        import pyarrow as pa
        import pyarrow.parquet as pq

        # A part a row, so one part's typed column holds only an empty value.
        monkeypatch.setattr(json_lines, "ROWS_PER_PART", 1)
        a_log(discovery_dir, tmp_path, {"2024-01-01.jsonl": jsonl(
            {"t": "2024-01-01T00:00:00Z", "n": "1"},
            {"t": "yesterday", "n": 2},
            {"t": "2024-01-01T06:00:00+06:00", "n": 2.5},
        ) + '{"t":'}, options={"columns": {
            "t": {"path": "t", "type": "timestamp"}, "n": {"path": "n", "type": "int"},
        }})
        job = added(client, auth, "log")
        table = pq.read_table(job["dataset"]["path"])
        assert table.schema.field("t").type == pa.timestamp("ns")
        assert table.schema.field("n").type == pa.int64()
        assert table.column("t").cast(pa.int64()).to_pylist() == [1704067200000000000, None, 1704067200000000000]
        assert table.column("n").to_pylist() == [1, 2, None]
        note = (
            "1 of 4 lines skipped: 1 not JSON (first at line 4 of log/2024-01-01.jsonl). "
            "2 values left empty: 1 of t not an ISO 8601 time with an offset (first at line 2 of log/2024-01-01.jsonl); "
            "1 of n not a whole number (first at line 3 of log/2024-01-01.jsonl)"
        )
        assert job["note"] == note
        assert job["dataset"]["description"] == f"Read from log/2024-01-01.jsonl of Example Folder; {note}."

    def test_a_line_over_the_bound_is_skipped_and_the_rest_read(
        self, client, auth, app, discovery_dir, tmp_path, monkeypatch
    ):
        monkeypatch.setattr(json_lines, "MAX_LINE_BYTES", 64)
        a_log(discovery_dir, tmp_path, {"2024-01-01.jsonl": jsonl({"n": 1}, {"n": "x" * 200}, {"n": 3})})
        job = added(client, auth, "log")
        assert list(pd.read_parquet(job["dataset"]["path"])["n"]) == [1, 3]
        assert job["note"] == "1 of 3 lines skipped: 1 longer than 64 bytes (first at line 2 of log/2024-01-01.jsonl)"

    def test_blank_lines_and_line_ends_are_not_lines_that_were_skipped(
        self, client, auth, app, discovery_dir, tmp_path
    ):
        a_log(discovery_dir, tmp_path, {"2024-01-01.jsonl": b'{"n": 1}\r\n\r\n  \n{"n": 2}\r\n\n{"n": 3}'})
        job = added(client, auth, "log")
        assert list(pd.read_parquet(job["dataset"]["path"])["n"]) == [1, 2, 3]
        assert job.get("note") is None
        assert job["dataset"]["description"] == "Read from log/2024-01-01.jsonl of Example Folder."

    def test_a_cancelled_add_stops_reading(self, tmp_path, monkeypatch):
        from utk_curio.backend.app.discovery.application.storage_acquire import Cancelled

        asked = []
        monkeypatch.setattr(json_lines.reads, "read", lambda *args, **kwargs: asked.append(args))
        path = tmp_path / "a.jsonl"
        path.write_text(jsonl(*({"n": n} for n in range(5))), encoding="utf-8")
        with pytest.raises(Cancelled):
            json_lines.read(path, "a.jsonl", {}, tmp_path, "part", json_lines.Skipped(), account=None,
                            cancelled=lambda: True)
        assert asked == [] and not list(tmp_path.glob("part*")), "the cancelled add read the file"

    def test_an_add_cancelled_after_a_part_reads_no_further_part(self, tmp_path, monkeypatch):
        from utk_curio.backend.app.discovery.application.storage_acquire import Cancelled

        monkeypatch.setattr(json_lines, "ROWS_PER_PART", 2)
        asked = []
        real = json_lines.reads.read

        def recording(kind, *args, **kwargs):
            asked.append(kind)
            return real(kind, *args, **kwargs)

        monkeypatch.setattr(json_lines.reads, "read", recording)
        looks = iter([False, True])
        path = tmp_path / "a.jsonl"
        path.write_text(jsonl(*({"n": n} for n in range(5))), encoding="utf-8")
        with pytest.raises(Cancelled):
            json_lines.read(path, "a.jsonl", {}, tmp_path, "part", json_lines.Skipped(), account=None,
                            cancelled=lambda: next(looks))
        assert asked == ["discovery.json_lines"]
        assert [part.name for part in tmp_path.glob("part*")] == ["part-00001.parquet"]
        assert pd.read_parquet(tmp_path / "part-00001.parquet")["n"].tolist() == [0, 1]

    def test_a_parts_answer_names_each_first_line_by_its_number_alone(self, tmp_path, monkeypatch):
        """What a part's read answers of the lines it skipped and the values
        it left empty names each reason's first line by its number, not the
        file's path, which the backend adds back: its answer does not grow
        with the path, and the add says where each reason first happened."""
        answers = []
        real = json_lines.reads.read

        def recording(kind, *args, **kwargs):
            answer = real(kind, *args, **kwargs)
            answers.append(answer)
            return answer

        monkeypatch.setattr(json_lines.reads, "read", recording)
        relpath = "logs/" + "a_folder_whose_name_runs_long/" * 40 + "a.jsonl"
        path = tmp_path / "a.jsonl"
        path.write_text(jsonl({"n": "1"}, {"n": "x"}) + '{"n":\n', encoding="utf-8")
        skipped = json_lines.Skipped()

        json_lines.read(path, relpath, {"columns": {"n": {"path": "n", "type": "int"}}}, tmp_path, "part", skipped,
                        account=None)

        assert len(answers) == 1 and relpath not in json.dumps(answers[0])
        assert skipped.note() == (
            f"1 of 3 lines skipped: 1 not JSON (first at line 3 of {relpath}). "
            f"1 value left empty: 1 of n not a whole number (first at line 2 of {relpath})"
        )

    def test_a_parts_answer_names_each_reason_and_column_by_its_place(self, tmp_path, monkeypatch):
        """What a part's read answers names each reason a line was skipped
        for and each column a value was left empty in by its place among
        those the table's options give, not by the options' paths and names,
        and the add says each in words: a line too long, not UTF-8 text, not
        JSON or not a JSON object, a ``parse`` field that is not JSON text and
        an ``unpack`` path that holds no list or object."""
        monkeypatch.setattr(json_lines, "MAX_LINE_BYTES", 64)
        answers = []
        real = json_lines.reads.read

        def recording(kind, *args, **kwargs):
            answer = real(kind, *args, **kwargs)
            answers.append(answer)
            return answer

        monkeypatch.setattr(json_lines.reads, "read", recording)
        column = "a_column_whose_name_runs_long_" * 4
        options = {
            "parse": ["value"],
            "columns": {column: {"path": "n", "type": "int"}},
            "unpack": [{"path": "items", "columns": {"m": "m"}}],
        }
        path = tmp_path / "a.jsonl"
        path.write_bytes(
            b'{"n": "x", "items": [{"m": 1}]}\n'
            b'{"value": "{", "items": []}\n'
            b'{"items": 3}\n'
            b'[1]\n'
            b'{"n":\n'
            b'{"s": "\xff"}\n'
            b'{"n": "' + b"9" * 80 + b'"}\n'
        )
        skipped = json_lines.Skipped()

        json_lines.read(path, "a.jsonl", options, tmp_path, "part", skipped, account=None)

        assert len(answers) == 1
        named = answers[0]["skipped"]
        assert [type(reason) for reason, _count, _first in named["reasons"]] == [int] * 6, named["reasons"]
        assert [type(place) for place, _reason, _count, _first in named["empties"]] == [int], named["empties"]
        assert column not in json.dumps(answers[0]) and "items" not in json.dumps(answers[0])
        assert skipped.note() == (
            "6 of 7 lines skipped: 1 value is not JSON text (first at line 2 of a.jsonl); "
            "1 no list or object at items (first at line 3 of a.jsonl); "
            "1 not a JSON object (first at line 4 of a.jsonl); 1 not JSON (first at line 5 of a.jsonl); "
            "1 not UTF-8 text (first at line 6 of a.jsonl); 1 longer than 64 bytes (first at line 7 of a.jsonl). "
            f"1 value left empty: 1 of {column} not a whole number (first at line 1 of a.jsonl)"
        )


class TestFromABucket:
    """A bucket's file is copied under the download limit, as every bucket
    table's is, read from the copy, and the copy removed once its rows are
    in parts."""

    def bucket_manifest(self, discovery_dir, tmp_path, files, **capabilities):
        from utk_curio.backend.tests.test_discovery.test_storage_add_path import MemoryBucket

        write_source(discovery_dir, SOURCE, a_storage_manifest(
            tmp_path, [DETECTIONS],
            provider={"type": "s3", "baseUrl": "https://bucket.example", "options": {}},
            **({"capabilities": capabilities} if capabilities else {}),
        ))
        return load_source_manifest(discovery_dir / SOURCE), MemoryBucket(files)

    def an_acquire(self, bucket, installed: list):
        from utk_curio.backend.app.discovery.application.storage_acquire import StorageAcquire

        def install_path(path, filename, fmt, **kwargs):
            installed.append({"filename": filename, "format": fmt, "frame": pd.read_parquet(path), **kwargs})
            return {"id": f"d{len(installed)}", "format": fmt}

        return StorageAcquire(
            user_key="guest", storage_for=lambda _manifest: bucket, install_path=install_path,
            import_layers=lambda *a, **k: {}, find_held=lambda *a: None,
        )

    def test_its_copy_is_read_into_parts_then_removed(self, app, discovery_dir, tmp_path, monkeypatch):
        manifest, bucket = self.bucket_manifest(discovery_dir, tmp_path, {RELPATH: FIXTURE})
        seen: dict = {}
        real = combine_tables.combine

        def watching(spec, files, *, stage, tmp, **kwargs):
            def staging(found, into, index):
                parts = stage(found, into, index)
                seen["copy left"] = (into / f"part-{index:06d}.jsonl").exists()
                seen["parts"] = [part.exists() for part in parts]
                return parts

            return real(spec, files, stage=staging, tmp=tmp, **kwargs)

        monkeypatch.setattr(combine_tables, "combine", watching)
        installed: list = []
        result = self.an_acquire(bucket, installed).acquire(manifest, "detections")
        assert seen == {"copy left": False, "parts": [True]}
        assert len(installed[0]["frame"]) == 5
        assert result["note"] == SKIPPED

    def test_a_file_over_the_download_limit_is_refused_before_it_is_read(self, app, discovery_dir, tmp_path):
        from utk_curio.backend.app.discovery.application import scan
        from utk_curio.backend.app.discovery.application.storage_acquire import add_refusal

        manifest, bucket = self.bucket_manifest(
            discovery_dir, tmp_path, {RELPATH: FIXTURE}, maxDownloadBytes=len(FIXTURE) - 1,
        )
        words = f"{RELPATH} is {len(FIXTURE):,} bytes; the limit here is {len(FIXTURE) - 1:,}"
        files = [f for group in scan.scan(manifest, bucket).groups for f in group.files]
        assert add_refusal(manifest, manifest.resources[0], files) == words
        with pytest.raises(DownloadTooLarge, match=words):
            self.an_acquire(bucket, []).acquire(manifest, "detections")

    def test_files_over_what_one_add_reads_from_a_bucket_are_refused(
        self, app, discovery_dir, tmp_path, monkeypatch
    ):
        manifest, bucket = self.bucket_manifest(discovery_dir, tmp_path, {
            RELPATH: FIXTURE, "W042/data/W042_2025_08.jsonl": FIXTURE,
        })
        monkeypatch.setattr(combine_tables, "MAX_COMBINED_REMOTE_BYTES", 2 * len(FIXTURE) - 1)
        with pytest.raises(DownloadTooLarge, match=(
            f"these files total {2 * len(FIXTURE):,} bytes; one combined table is limited to {2 * len(FIXTURE) - 1:,}"
        )):
            self.an_acquire(bucket, []).acquire(manifest, "detections")
