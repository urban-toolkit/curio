"""What the backend's process reads of a dataset's file for the Data
Catalog's views and a Solve's first rows, and what each shows past it.

- A CSV page reads the file's first 64 MiB (``preview.MAX_CSV_PAGE_BYTES``);
  its total is the row count the dataset's import recorded, and a file with
  none, a bundle's CSV part among them, counts the rows of those bytes, the
  least it holds when it holds more (``totalAtLeast``). A file in another
  encoding than UTF-8 that holds more is read in its own, and a byte that
  encoding has no character for says so, wherever it lies.
- A CSV file's first rows are read from its first MiB
  (``preview.MAX_CSV_FIRST_ROWS_BYTES``).
- A bundle's preview reads the first page of each of its first 1,000 parts
  (``preview.MAX_PREVIEWED_PARTS``); a part past them shows words, unread.
- A file named ``bundle.json``, a bundle's or any JSON file a person named
  so, lists its parts when it takes at most 16 MiB
  (``protocol.MAX_MANIFEST_BYTES``, ``catalog_helpers.read_bundle_json``);
  past it, it lists none, unparsed, a bundle's preview says why, and a JSON
  dataset of that name is read as the JSON it is. One nested deeper than
  Python's parser goes lists none either, and its preview says why.
- A page a read wrote, of a Parquet file or its first rows, is parsed only
  when it holds at most 16 MiB of JSON (``preview.MAX_PAGE_BYTES``).
- A GeoJSON file's page is made by the read ``geojson.preview``: a file cut
  short shows why in words.
- A bundle zip's ``bundle.json`` is read when it holds at most 16 MiB
  (``protocol.MAX_MANIFEST_BYTES``) and 1,000 parts
  (``bundle_zip.MAX_BUNDLE_PARTS``), and a node's output of several parts
  is kept as a bundle when its ``bundle.json`` takes at most 16 MiB, as a
  zip's bundle is imported when the ``bundle.json`` Curio keeps of it does,
  each written in the bytes whose size was held so. A value a zip's
  ``bundle.json`` holds is kept as compact JSON, when that takes at most
  16 MiB.
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path

import pytest

from utk_curio.backend.app.datasets.application import preview
from utk_curio.backend.app.datasets.application.preview import DatasetPreviewService
from utk_curio.common import json_text

MIB = 1024 * 1024

#: The name of the one column of the files of 1 KiB rows below: with its
#: line break, the header is 1 KiB too.
CELL = "cell" + "_" * 1019


def _rows_of_1_kib(count: int, start: int = 0) -> bytes:
    """*count* CSV rows of 1 KiB each, line break included, each starting
    with its number, from *start*, in nine digits."""
    return b"".join(b"%09d" % index + b"x" * 1014 + b"\n" for index in range(start, start + count))


def _numbers(page) -> list[str]:
    """The number each row of *page* starts with."""
    return [row[CELL][:9] for row in page["rows"]]


def test_a_csv_page_reads_the_files_first_64_mib(tmp_path):
    """A page of a CSV file of 64 MiB shows its last row. Once the file
    holds one row more, past those 64 MiB, whose cell is longer than the
    csv module's field limit, its first page still shows, with the total
    its import recorded, and the page of that row says it lies past the
    first 64 MiB of the file: the bytes past them are not read."""
    rows = preview.MAX_CSV_PAGE_BYTES // 1024 - 1
    path = tmp_path / "cells.csv"
    path.write_bytes((CELL + "\n").encode("ascii") + _rows_of_1_kib(rows))
    assert path.stat().st_size == preview.MAX_CSV_PAGE_BYTES == 64 * MIB
    service = DatasetPreviewService()

    last = service.preview({"path": str(path), "format": "csv", "rowCount": rows}, row_limit=6, offset=rows - 1)
    with path.open("ab") as handle:
        handle.write(b"%09d" % rows + b"x" * 200_000 + b"\n")
    grown = {"path": str(path), "format": "csv", "rowCount": rows + 1}
    first = service.preview(grown, row_limit=6, offset=0)
    past = service.preview(grown, row_limit=6, offset=rows)

    assert last.get("unsupported") is not True, last.get("message")
    assert (_numbers(last), last["totalRows"]) == ([f"{rows - 1:09d}"], rows)
    assert first.get("unsupported") is not True, first.get("message")
    assert (_numbers(first), first["totalRows"]) == ([f"{index:09d}" for index in range(6)], rows + 1)
    assert (past["unsupported"], past["rows"]) == (True, [])
    assert past["message"] == "This page lies past the first 64 MiB of the file, as far as a preview reads."


def test_a_csv_cell_longer_than_the_csv_modules_field_limit_shows_why_in_words(tmp_path):
    """A CSV file with a cell of more than 131,072 characters, the csv
    module's field limit, shows no rows on its page and says why."""
    path = tmp_path / "notes.csv"
    path.write_text("name,note\nalpha," + "x" * 131_073 + "\nbeta,short\n", encoding="utf-8")

    page = DatasetPreviewService().preview({"path": str(path), "format": "csv"}, row_limit=6)

    assert (page["unsupported"], page["rows"]) == (True, [])
    assert page["message"] == "Could not read CSV preview: field larger than field limit (131072)"


def _stops_csv(tmp_path) -> Path:
    path = tmp_path / "stops.csv"
    path.write_text("name,riders\nalpha,1\nbeta,2\ngamma,3\n", encoding="utf-8")
    return path


def test_a_csv_pages_total_is_the_row_count_its_import_recorded(tmp_path):
    """A CSV page's total is the row count the dataset's import recorded
    (``rowCount``): the file is not counted again."""
    path = _stops_csv(tmp_path)

    page = DatasetPreviewService().preview({"path": str(path), "format": "csv", "rowCount": 1000}, row_limit=2)

    assert ([row["name"] for row in page["rows"]], page["totalRows"], page["truncated"]) == (
        ["alpha", "beta"], 1000, True,
    )


def test_a_csv_page_of_a_file_with_no_recorded_count_counts_its_rows(tmp_path):
    """A CSV page of a file whose dataset records no row count counts the
    rows the file holds."""
    path = _stops_csv(tmp_path)

    page = DatasetPreviewService().preview({"path": str(path), "format": "csv"}, row_limit=2, offset=1)

    assert ([row["name"] for row in page["rows"]], page["totalRows"], page["truncated"]) == (
        ["beta", "gamma"], 3, False,
    )


def test_a_csv_page_of_a_file_past_its_cap_with_no_recorded_count_says_its_total_is_the_least(tmp_path, monkeypatch):
    """A CSV file that holds more than a page reads of it, whose dataset
    records no row count, totals the rows those bytes hold, and its page
    says the file holds at least that many (``totalAtLeast``). A file whose
    import recorded its count, or that a page reads whole, has its total
    as it is."""
    path = _stops_csv(tmp_path)
    service = DatasetPreviewService()
    # The page reads up to the middle of "gamma,3", which it leaves out.
    monkeypatch.setattr(preview, "MAX_CSV_PAGE_BYTES", len("name,riders\nalpha,1\nbeta,2\nga"))

    cut = service.preview({"path": str(path), "format": "csv"}, row_limit=6)
    recorded = service.preview({"path": str(path), "format": "csv", "rowCount": 3}, row_limit=6)
    monkeypatch.setattr(preview, "MAX_CSV_PAGE_BYTES", 64 * MIB)
    whole = service.preview({"path": str(path), "format": "csv"}, row_limit=6)

    assert ([row["name"] for row in cut["rows"]], cut["totalRows"], cut.get("totalAtLeast"), cut["truncated"]) == (
        ["alpha", "beta"], 2, True, True,
    )
    assert (recorded["totalRows"], recorded.get("totalAtLeast")) == (3, None)
    assert (whole["totalRows"], whole.get("totalAtLeast"), whole["truncated"]) == (3, None, False)


def _bundle_of_stops(tmp_path) -> Path:
    """The ``bundle.json`` of a bundle of one CSV part, three stops."""
    folder = tmp_path / "computed.stops@1"
    (folder / "data" / "parts").mkdir(parents=True)
    (folder / "data" / "parts" / "00_dataframe.csv").write_text("name\nalpha\nbeta\ngamma\n", encoding="utf-8")
    bundle = folder / "data" / "bundle.json"
    bundle.write_text(json.dumps({"version": 1, "parts": [
        {"index": 0, "label": "Stops", "kind": "dataframe", "format": "csv", "file": "data/parts/00_dataframe.csv"},
    ]}), encoding="utf-8")
    return bundle


def test_a_bundles_csv_part_counts_its_own_rows(tmp_path):
    """A bundle's CSV part counts its own rows: the row count the bundle's
    item records is not the part's."""
    bundle = _bundle_of_stops(tmp_path)

    overview = DatasetPreviewService().preview({"path": str(bundle), "format": "bundle", "rowCount": 99}, row_limit=6)

    assert ([row["name"] for row in overview["parts"][0]["rows"]], overview["parts"][0]["totalRows"]) == (
        ["alpha", "beta", "gamma"], 3,
    )


def test_a_bundles_csv_part_past_its_cap_says_its_total_is_the_least(tmp_path, monkeypatch):
    """A bundle's CSV part that holds more than a page reads of it totals
    the rows those bytes hold, and says the part holds at least that many
    (``totalAtLeast``): a bundle records no part's row count."""
    bundle = _bundle_of_stops(tmp_path)
    # The page reads up to the middle of "gamma", which it leaves out.
    monkeypatch.setattr(preview, "MAX_CSV_PAGE_BYTES", len("name\nalpha\nbeta\nga"))

    part = DatasetPreviewService().preview(
        {"path": str(bundle), "format": "bundle", "rowCount": 99}, row_limit=6,
    )["parts"][0]

    assert ([row["name"] for row in part["rows"]], part["totalRows"], part.get("totalAtLeast"), part["truncated"]) == (
        ["alpha", "beta"], 2, True, True,
    )


def _bundle_of_named_parts(tmp_path, count: int) -> Path:
    """The ``bundle.json`` of a node's output of *count* CSV parts, part *n*
    one row, ``part<n>``."""
    folder = tmp_path / "computed.many@1"
    (folder / "data" / "parts").mkdir(parents=True)
    listed = []
    for index in range(count):
        name = f"{index:04d}_dataframe.csv"
        (folder / "data" / "parts" / name).write_text(f"name\npart{index}\n", encoding="utf-8")
        listed.append({
            "index": index, "label": f"Part {index}", "kind": "dataframe", "format": "csv",
            "file": f"data/parts/{name}",
        })
    bundle = folder / "data" / "bundle.json"
    bundle.write_text(json.dumps({"version": 1, "parts": listed}), encoding="utf-8")
    return bundle


def test_a_bundles_preview_reads_the_pages_of_its_first_1000_parts_and_no_other(tmp_path, monkeypatch):
    """A bundle's preview reads the first page of each of its first 1,000
    parts (``preview.MAX_PREVIEWED_PARTS``, as many as a bundle zip may
    list), and no other: a part past them, which a node's output may hold,
    shows its label and the words of ``preview.PART_NOT_PREVIEWED``, unread.
    A request for that part's page reads it."""
    assert (preview.MAX_PREVIEWED_PARTS, preview.PART_NOT_PREVIEWED) == (
        1000, "The preview shows the rows of a bundle's first 1,000 parts.",
    )
    bundle = _bundle_of_named_parts(tmp_path, 1001)
    item = {"path": str(bundle), "format": "bundle"}
    read = []
    page_of = DatasetPreviewService._preview_csv

    def counted(self, path, *args, **kwargs):
        read.append(Path(path).name)
        return page_of(self, path, *args, **kwargs)

    monkeypatch.setattr(DatasetPreviewService, "_preview_csv", counted)

    parts = DatasetPreviewService().preview(item, row_limit=6)["parts"]

    assert (len(read), "1000_dataframe.csv" in read) == (1000, False)
    assert [row["name"] for row in parts[999]["rows"]] == ["part999"]
    past = parts[1000]
    assert (past["label"], past["format"], past["rows"], past.get("unsupported"), past.get("message")) == (
        "Part 1000", "csv", [], True, preview.PART_NOT_PREVIEWED,
    )
    one = DatasetPreviewService().preview(item, row_limit=6, offset=0, part_index=1000)
    assert ([row["name"] for row in one["rows"]], read[-1]) == (["part1000"], "1000_dataframe.csv")


def _padded_to(path: Path, size: int) -> Path:
    """The JSON file *path*, its text followed by spaces to *size* bytes."""
    text = path.read_bytes().rstrip(b" ")
    path.write_bytes(text + b" " * (size - len(text)))
    return path


class _Parses:
    """``json_text`` as the module it stands in for sees it, with the length
    of each text its ``loads`` parses kept in ``lengths``."""

    def __init__(self) -> None:
        self.lengths: list[int] = []

    def __getattr__(self, name):
        return getattr(json_text, name)

    def loads(self, text, *args, **kwargs):
        self.lengths.append(len(text))
        return json_text.loads(text, *args, **kwargs)


def test_a_file_named_bundle_json_lists_its_parts_up_to_16_mib_and_past_it_none_unparsed(tmp_path, monkeypatch):
    """A file named ``bundle.json`` lists its parts when it takes 16 MiB
    (``protocol.MAX_MANIFEST_BYTES``), the most Curio writes of one. One
    byte more and it lists none, unparsed: its size says so before it is
    read. A file that grew past 16 MiB after its size was read lists none
    either, and only 16 MiB and one byte of it are read
    (``catalog_helpers.read_bundle_json``)."""
    from types import SimpleNamespace

    from utk_curio.sandbox.isolation.protocol import MAX_MANIFEST_BYTES
    from utk_curio.sandbox.util import catalog_helpers

    bundle = _bundle_of_stops(tmp_path)
    parses = _Parses()
    monkeypatch.setattr(catalog_helpers, "json_text", parses)

    at = catalog_helpers.listed_bundle_parts(_padded_to(bundle, MAX_MANIFEST_BYTES))
    past = catalog_helpers.listed_bundle_parts(_padded_to(bundle, MAX_MANIFEST_BYTES + 1))

    class SizeReadBeforeItGrew:
        """``os`` as ``catalog_helpers`` sees it, whose ``fstat`` gives the
        file's size as 16 MiB, as it was before it grew."""

        def __getattr__(self, name):
            return getattr(os, name)

        def fstat(self, fd):
            return SimpleNamespace(st_size=MAX_MANIFEST_BYTES)

    monkeypatch.setattr(catalog_helpers, "os", SizeReadBeforeItGrew())
    grown = catalog_helpers.listed_bundle_parts(bundle)

    assert MAX_MANIFEST_BYTES == 16 * MIB
    assert [(part["label"], file.name) for part, file in at] == [("Stops", "00_dataframe.csv")]
    assert (past, grown) == ([], [])
    assert parses.lengths == [MAX_MANIFEST_BYTES]


def test_a_json_file_named_bundle_json_past_16_mib_is_previewed_as_json_unparsed(tmp_path, monkeypatch):
    """A JSON file a person names ``bundle.json`` is taken for a bundle by
    its name where Curio finds the path a preview reads, as a run, an extent
    and an Export find theirs (``PathResolver._resolve_item_path``): within
    16 MiB its parts are listed, and one outside the folders the catalog
    reads makes it not available. Past 16 MiB it lists none, unparsed, and
    the path its preview reads is the file's, read as the JSON it is."""
    from utk_curio.backend.app.datasets.application.paths import PathResolver
    from utk_curio.sandbox.isolation.protocol import MAX_MANIFEST_BYTES
    from utk_curio.sandbox.util import catalog_helpers

    (tmp_path / "catalog").mkdir()
    monkeypatch.setenv("CURIO_CATALOG_ROOT", str(tmp_path / "catalog"))
    launch = tmp_path / "launch"
    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(launch))
    monkeypatch.setenv("CURIO_SHARED_DATA", str(launch / "data" / "state" / "data"))
    (launch / "outside").mkdir(parents=True)
    (launch / "outside" / "x.csv").write_text("name\nalpha\n", encoding="utf-8")
    (launch / "data").mkdir()
    bundle = launch / "data" / "bundle.json"
    bundle.write_text(json.dumps({"version": 1, "parts": [
        {"index": 0, "label": "x", "format": "csv", "file": "outside/x.csv"},
    ]}), encoding="utf-8")
    item = {"format": "json", "path": str(bundle)}
    paths = PathResolver(user=None, registry=None, installed=None)
    parses = _Parses()
    monkeypatch.setattr(catalog_helpers, "json_text", parses)

    _padded_to(bundle, MAX_MANIFEST_BYTES)
    at = paths._resolve_item_path(item)
    _padded_to(bundle, MAX_MANIFEST_BYTES + 1)
    past = paths._resolve_item_path(item)

    assert (at, past) == (None, bundle.resolve().as_posix())
    assert parses.lengths == [MAX_MANIFEST_BYTES]


def test_a_bundles_preview_reads_its_bundle_json_up_to_16_mib(tmp_path, monkeypatch):
    """A bundle whose ``bundle.json`` takes 16 MiB shows its parts' rows.
    One byte more and its preview, and the page of one of its parts, show
    no part and say why, and no part's file is read: its parts are those
    ``listed_bundle_parts`` gives, none past 16 MiB."""
    from utk_curio.sandbox.isolation.protocol import MAX_MANIFEST_BYTES

    bundle = _bundle_of_stops(tmp_path)
    item = {"path": str(bundle), "format": "bundle"}
    read = []
    page_of = DatasetPreviewService._preview_csv

    def counted(self, path, *args, **kwargs):
        read.append(Path(path).name)
        return page_of(self, path, *args, **kwargs)

    monkeypatch.setattr(DatasetPreviewService, "_preview_csv", counted)

    _padded_to(bundle, MAX_MANIFEST_BYTES)
    at = DatasetPreviewService().preview(item, row_limit=6)
    _padded_to(bundle, MAX_MANIFEST_BYTES + 1)
    past = DatasetPreviewService().preview(item, row_limit=6)
    part = DatasetPreviewService().preview(item, row_limit=6, offset=0, part_index=0)

    words = "Could not read bundle manifest: bundle.json takes more than 16 MiB, more than Curio reads"
    assert [row["name"] for row in at["parts"][0]["rows"]] == ["alpha", "beta", "gamma"]
    assert (past["parts"], past["unsupported"], past["message"]) == ([], True, words)
    assert (part["rows"], part["unsupported"], part["message"]) == ([], True, words)
    assert read == ["00_dataframe.csv"]


def test_a_bundle_json_nested_deeper_than_json_parses_lists_no_part_and_says_why(tmp_path):
    """A ``bundle.json`` within 16 MiB whose JSON nests deeper than Python's
    parser goes is JSON that does not parse: it lists no part, and a bundle's
    preview, and the page of one of its parts, show none and say why in
    words (``catalog_helpers.read_bundle_json``)."""
    from utk_curio.sandbox.util import catalog_helpers

    bundle = _bundle_of_stops(tmp_path)
    depth = 200_000
    bundle.write_text('{"version": 1, "parts": ' + "[" * depth + "]" * depth + "}", encoding="utf-8")
    item = {"path": str(bundle), "format": "bundle"}

    with pytest.raises(ValueError) as refused:
        catalog_helpers.read_bundle_json(bundle)
    listed = catalog_helpers.listed_bundle_parts(bundle)
    overview = DatasetPreviewService().preview(item, row_limit=6)
    part = DatasetPreviewService().preview(item, row_limit=6, offset=0, part_index=0)

    words = "Could not read bundle manifest: bundle.json is nested too deep to read"
    assert bundle.stat().st_size < 16 * MIB
    assert str(refused.value) == "bundle.json is nested too deep to read"
    assert listed == []
    assert (overview["parts"], overview["unsupported"], overview["message"]) == ([], True, words)
    assert (part["rows"], part["unsupported"], part["message"]) == ([], True, words)


def test_a_legacy_csv_page_guesses_its_encoding_from_the_bytes_around_its_first_byte_that_is_not_utf8(
    tmp_path, monkeypatch,
):
    """A CSV file in cp1252 whose first byte that is not UTF-8 lies past its
    first 256 KiB shows that row in its own characters, its encoding guessed
    from the bytes around that byte, read from disk, not from the whole file
    read at once (``Path.read_bytes``)."""
    city = "S" + chr(0xE3) + "o Paulo"
    path = tmp_path / "cities.csv"
    path.write_bytes(("name,city\n" + "alpha,Chicago\n" * 20_000 + f"beta,{city}\n").encode("cp1252"))
    real_read_bytes = Path.read_bytes

    def read_bytes(self):
        assert self != path, "the whole file was read"
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)

    page = DatasetPreviewService().preview(
        {"path": str(path), "format": "csv", "rowCount": 20_001}, row_limit=6, offset=20_000,
    )

    assert page.get("unsupported") is not True, page.get("message")
    assert page["rows"] == [{"name": "beta", "city": city}]


def test_a_legacy_csv_page_cut_at_its_cap_is_read_in_its_encoding(tmp_path, monkeypatch):
    """A CSV file in cp1252 that holds more than a page reads of it shows
    its rows in their own characters. Read as UTF-8 first, the bytes a page
    reads end on a whole character, so a byte among them that is not UTF-8
    is not taken for a character the cap cut in two. Its é reads the same in
    cp1252 and cp1250, either of which a guess from so few bytes may give."""
    city = "Montr" + chr(0xE9) + "al"
    path = tmp_path / "cities.csv"
    path.write_bytes(f"name,city\nalpha,Chicago\nbeta,{city}\ngamma,Lima\n".encode("cp1252"))
    # The page reads up to the middle of "gamma,Lima", which it leaves out.
    monkeypatch.setattr(preview, "MAX_CSV_PAGE_BYTES", len(f"name,city\nalpha,Chicago\nbeta,{city}\nga"))

    page = DatasetPreviewService().preview({"path": str(path), "format": "csv", "rowCount": 3}, row_limit=6)

    assert page.get("unsupported") is not True, page.get("message")
    assert page["rows"] == [{"name": "alpha", "city": "Chicago"}, {"name": "beta", "city": city}]


def test_a_legacy_csv_page_with_a_byte_its_encoding_has_no_character_for_says_so(tmp_path, monkeypatch):
    """A CSV file read as cp1252 that holds more than a page reads of it,
    with a byte cp1252 has no character for (0x81) among the bytes the page
    reads, says that byte does not decode, wherever it lies: no character of
    a single-byte encoding is cut in two at the end of those bytes. The
    guess is cp1252 here (``text_encoding.detect_encoding`` stands in)."""
    from utk_curio.backend.app.datasets.infrastructure import text_encoding

    path = tmp_path / "cities.csv"
    path.write_bytes(b"name,city\nalpha,Chicago\nbeta,Montr\xe9al\ndelta,X\x81Y\ngamma,Lima\n")
    # The page reads up to the middle of "gamma,Lima", 0x81 seven bytes before.
    monkeypatch.setattr(preview, "MAX_CSV_PAGE_BYTES", len(b"name,city\nalpha,Chicago\nbeta,Montr\xe9al\ndelta,X\x81Y\nga"))
    monkeypatch.setattr(text_encoding, "detect_encoding", lambda window: "cp1252")

    page = DatasetPreviewService().preview({"path": str(path), "format": "csv", "rowCount": 4}, row_limit=6)

    assert (page["rows"], page["unsupported"]) == ([], True)
    assert page["message"].startswith(
        "Could not read CSV preview: 'charmap' codec can't decode byte 0x81 in position "
    ), page["message"]


def test_a_csv_files_first_rows_are_read_from_its_first_mib(tmp_path):
    """A Solve's first rows of a CSV file are read from its first MiB: a
    file of 1 MiB whose third row ends with its last byte gives three rows,
    and one whose third row ends a byte past it gives the two before."""
    header = b"name\n"
    size, left_over = divmod(preview.MAX_CSV_FIRST_ROWS_BYTES - len(header), 3)
    rows = [b"%09d" % index + b"x" * (size - 10 + (left_over if index == 2 else 0)) + b"\n" for index in range(3)]
    at = tmp_path / "at.csv"
    at.write_bytes(header + b"".join(rows))
    past = tmp_path / "past.csv"
    past.write_bytes(header + rows[0] + rows[1] + rows[2][:-1] + b"x\n")
    assert at.stat().st_size == preview.MAX_CSV_FIRST_ROWS_BYTES == MIB
    assert past.stat().st_size == MIB + 1
    service = DatasetPreviewService()

    whole = service.first_rows(at, "csv", limit=3, account=None)
    cut = service.first_rows(past, "csv", limit=3, account=None)

    assert [row["name"][:9] for row in whole] == ["000000000", "000000001", "000000002"]
    assert [row["name"][:9] for row in cut] == ["000000000", "000000001"]


def _cut_short_geojson(tmp_path) -> Path:
    text = json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"stop": "alpha"}, "geometry": {"type": "Point", "coordinates": [0, 0]}},
    ]})
    path = tmp_path / "stops.geojson"
    path.write_text(text[:-20], encoding="utf-8")
    return path


def test_a_geojson_file_cut_short_shows_why_in_words(tmp_path):
    """The page of a GeoJSON file cut short shows no rows and says why, in
    the words of its read."""
    path = _cut_short_geojson(tmp_path)

    page = DatasetPreviewService().preview({"path": str(path), "format": "geojson"}, row_limit=6)

    assert (page["unsupported"], page["rows"]) == (True, [])
    assert page["message"].startswith("Could not read GeoJSON preview: Unterminated string"), page["message"]


def test_the_first_rows_of_a_geojson_file_cut_short_raise_its_reads_refusal(tmp_path):
    """The first rows of a GeoJSON file cut short raise the refusal of its
    read, as a JSON file's do: a Solve reads none of its rows and logs why."""
    from utk_curio.sandbox.reads import ReadRefused

    path = _cut_short_geojson(tmp_path)

    with pytest.raises(ReadRefused) as caught:
        DatasetPreviewService().first_rows(path, "geojson", limit=3, account=None)

    assert (caught.value.status, caught.value.code) == (500, "JSONDecodeError")


def test_a_geojson_file_past_the_json_a_preview_reads_shows_why_in_words(tmp_path, monkeypatch):
    """The page of a GeoJSON file that holds more JSON than a preview reads,
    256 MiB (``file_meta.MAX_PARSED_COUNT_BYTES``), here a byte less than
    the file, shows no rows and says so in words that name that limit. At
    the limit it shows its page."""
    from utk_curio.backend.app.datasets.infrastructure import file_meta
    from utk_curio.common.json_zlib import MAX_JSON_BYTES

    path = tmp_path / "stops.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"stop": "alpha"}, "geometry": {"type": "Point", "coordinates": [0, 0]}},
    ]}), encoding="utf-8")
    size = path.stat().st_size
    assert file_meta.MAX_PARSED_COUNT_BYTES == MAX_JSON_BYTES == 256 * MIB
    service = DatasetPreviewService()

    monkeypatch.setattr(file_meta, "MAX_PARSED_COUNT_BYTES", size)
    at = service.preview({"path": str(path), "format": "geojson"}, row_limit=6)
    monkeypatch.setattr(file_meta, "MAX_PARSED_COUNT_BYTES", size - 1)
    past = service.preview({"path": str(path), "format": "geojson"}, row_limit=6)

    assert at.get("unsupported") is not True, at.get("message")
    assert [row["stop"] for row in at["rows"]] == ["alpha"]
    assert (past["unsupported"], past["rows"]) == (True, [])
    assert past["message"] == f"This dataset holds more than {size - 1} bytes of JSON, more than a preview reads."


def _a_read_that_writes(monkeypatch, size: int, page: dict) -> None:
    """Each read the backend asks for writes *page* as JSON of *size* bytes,
    padded with a key of its own, where it is asked to."""
    from utk_curio.backend.app import reads

    def read(kind, files, options=None, *, into, account, owners=()):
        pad = size - len(json.dumps({**page, "pad": ""}).encode("utf-8"))
        Path(into).write_text(json.dumps({**page, "pad": "x" * pad}), encoding="utf-8")
        assert Path(into).stat().st_size == size

    monkeypatch.setattr(reads, "read", read)


def test_a_parquet_page_is_parsed_up_to_16_mib_of_json(tmp_path, monkeypatch):
    """A Parquet file's page a read wrote shows when it holds 16 MiB of JSON;
    one byte more and it shows no rows, in the words a JSON dataset's page
    that holds more is refused in, unparsed."""
    path = tmp_path / "trips.parquet"
    path.write_bytes(b"PAR1")
    page = {"rows": [{"borough": "Bronx"}], "totalRows": 1, "schema": {}, "nullCounts": None}
    item = {"path": str(path), "format": "parquet"}

    _a_read_that_writes(monkeypatch, preview.MAX_PAGE_BYTES, page)
    at = DatasetPreviewService().preview(item, row_limit=6)
    _a_read_that_writes(monkeypatch, preview.MAX_PAGE_BYTES + 1, page)
    past = DatasetPreviewService().preview(item, row_limit=6)

    assert preview.MAX_PAGE_BYTES == 16 * MIB
    assert at.get("unsupported") is not True, at.get("message")
    assert (at["rows"], at["totalRows"]) == ([{"borough": "Bronx"}], 1)
    assert (past["unsupported"], past["rows"]) == (True, [])
    assert past["message"] == "A page of this dataset holds more than 16 MiB of JSON, more than a preview shows."


def test_a_parquet_files_first_rows_are_parsed_up_to_16_mib_of_json(tmp_path, monkeypatch):
    """A Parquet file's first rows a read wrote are read when they hold 16
    MiB of JSON; one byte more and their read is refused, 400, unparsed."""
    from utk_curio.sandbox.reads import ReadRefused

    path = tmp_path / "trips.parquet"
    path.write_bytes(b"PAR1")
    rows = {"rows": [{"borough": "Bronx"}]}

    _a_read_that_writes(monkeypatch, preview.MAX_PAGE_BYTES, rows)
    at = DatasetPreviewService().first_rows(path, "parquet", limit=3, account=None)
    _a_read_that_writes(monkeypatch, preview.MAX_PAGE_BYTES + 1, rows)
    with pytest.raises(ReadRefused) as caught:
        DatasetPreviewService().first_rows(path, "parquet", limit=3, account=None)

    assert at == [{"borough": "Bronx"}]
    assert (caught.value.status, caught.value.code) == (400, "too-large")


def _bundle_zip(path: Path, spec: dict, pad: int = 0) -> Path:
    """A zip at *path* of one ``bundle.json``, *spec* with a key of its own
    of *pad* characters. Stored, not compressed: 16 MiB of one letter
    deflates to more than ``archives.MAX_COMPRESSION_RATIO`` times less,
    which the unpacking refuses."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as packed:
        packed.writestr("bundle.json", json.dumps({**spec, "pad": "x" * pad}))
    return path


def _value_parts(count: int) -> dict:
    return {"version": 1, "parts": [{"index": index, "label": f"n{index}", "kind": "int", "value": index}
                                    for index in range(count)]}


def test_a_bundle_zips_bundle_json_is_read_up_to_16_mib(tmp_path):
    """A bundle zip whose ``bundle.json`` holds 16 MiB is unpacked; one that
    holds a byte more is refused, as its size in the zip's directory says,
    in words that name 16 MiB."""
    from utk_curio.backend.app.datasets.install import bundle_zip

    spec = _value_parts(1)
    pad = 16 * MIB - len(json.dumps({**spec, "pad": ""}).encode("utf-8"))
    at = _bundle_zip(tmp_path / "at.zip", spec, pad)
    past = _bundle_zip(tmp_path / "past.zip", spec, pad + 1)

    made = bundle_zip.unpack(at, tmp_path / "at")
    with pytest.raises(bundle_zip.BundleZipRefused) as caught:
        bundle_zip.unpack(past, tmp_path / "past")

    with zipfile.ZipFile(at) as packed:
        assert packed.getinfo("bundle.json").file_size == 16 * MIB
    assert [part["label"] for part in made["parts"]] == ["n0"]
    assert str(caught.value) == "its bundle.json is larger than 16 MiB"
    assert not (tmp_path / "past" / "bundle.json").exists()


def test_a_bundle_zips_bundle_json_lists_at_most_1000_parts(tmp_path):
    """A bundle zip whose ``bundle.json`` lists 1,000 parts is unpacked; one
    that lists 1,001 is refused in words that say so."""
    from utk_curio.backend.app.datasets.install import bundle_zip

    at = _bundle_zip(tmp_path / "at.zip", _value_parts(bundle_zip.MAX_BUNDLE_PARTS))
    past = _bundle_zip(tmp_path / "past.zip", _value_parts(bundle_zip.MAX_BUNDLE_PARTS + 1))

    made = bundle_zip.unpack(at, tmp_path / "at")
    with pytest.raises(bundle_zip.BundleZipRefused) as caught:
        bundle_zip.unpack(past, tmp_path / "past")

    assert bundle_zip.MAX_BUNDLE_PARTS == 1_000
    assert len(made["parts"]) == 1_000
    assert str(caught.value) == "its bundle.json lists 1,001 parts, more than the 1,000 Curio imports"


def _nested(value, depth: int):
    """*value* inside *depth* lists, each in the next."""
    for _ in range(depth):
        value = [value]
    return value


def test_a_bundle_zips_value_is_kept_as_compact_json(tmp_path):
    """A value a bundle zip's ``bundle.json`` holds is kept as compact JSON:
    a list nested 100 deep around 90,000 zeros, which takes more than 16 MiB
    indented, is kept in the text it takes compact, and reads back as it
    was."""
    from utk_curio.backend.app.datasets.install import bundle_zip

    value = _nested([0] * 90_000, 99)
    archive = _bundle_zip(tmp_path / "nested.zip", {"version": 1, "parts": [
        {"index": 0, "label": "deep", "kind": "list", "value": value},
    ]})

    made = bundle_zip.unpack(archive, tmp_path / "work")

    kept = (tmp_path / "work" / "parts" / "00_list.json").read_text(encoding="utf-8")
    assert len(json.dumps(value, indent=2)) > 16 * MIB
    assert made["parts"][0]["file"] == "data/parts/00_list.json"
    assert kept == json.dumps(value, separators=(",", ":"))
    assert json.loads(kept) == value


def test_a_bundle_zips_value_is_kept_when_its_compact_json_takes_at_most_16_mib(tmp_path):
    """A value whose compact JSON takes 16 MiB is kept; one whose compact
    JSON would take a byte more is refused in words that say so, and its
    file is not written, though ``bundle.json`` holds it in less: a number
    it writes short, ``1e15``, is kept as Python writes it,
    ``1000000000000000.0``."""
    from utk_curio.backend.app.datasets.install import bundle_zip

    def numbers(last: str) -> Path:
        """A zip whose one value is a list of 883,011 times ``1e15``, then
        *last*: its compact JSON takes 19 bytes a number, and the brackets
        and *last* the rest."""
        path = tmp_path / f"numbers-{len(last)}.zip"
        text = (
            '{"version": 1, "parts": [{"index": 0, "label": "big", "kind": "list", "value": ['
            + "1e15," * 883_011 + last + "]}]}"
        )
        with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as packed:
            packed.writestr("bundle.json", text)
        return path

    at = bundle_zip.unpack(numbers("12345"), tmp_path / "at")
    with pytest.raises(bundle_zip.BundleZipRefused) as caught:
        bundle_zip.unpack(numbers("123456"), tmp_path / "past")

    assert at["parts"][0]["file"] == "data/parts/00_list.json"
    assert (tmp_path / "at" / "parts" / "00_list.json").stat().st_size == 16 * MIB
    assert str(caught.value) == "its part 'big', as Curio keeps it, would be larger than 16 MiB"
    assert not (tmp_path / "past" / "parts" / "00_list.json").exists()


def _import_zip(client, token, archive: Path):
    """The Data Catalog's import of the zip *archive*, under its own name."""
    return client.post(
        "/api/datasets/import",
        headers={"Authorization": f"Bearer {token}"},
        data={"file": (io.BytesIO(archive.read_bytes()), archive.name)},
        content_type="multipart/form-data",
    )


def test_a_bundle_zip_is_imported_when_the_bundle_json_kept_of_it_takes_at_most_16_mib(
    client, user_and_token, tmp_path,
):
    """A bundle zip whose ``bundle.json`` takes less than 16 MiB, which its
    unpacking reads, is kept with the ``bundle.json`` Curio writes of it,
    indented and naming its parts as they are stored. One whose kept
    ``bundle.json`` takes 16 MiB is imported; one whose kept one would take a
    byte more is refused in words that say so, as a node's bundle is
    (``bundle._refuse_a_large_bundle_json``), and the catalog keeps no bundle
    of it."""
    from utk_curio.backend.app.datasets.install import bundle_zip

    _user, token = user_and_token

    def labelled(name: str, length: int) -> Path:
        """A zip of one value whose label takes *length* characters."""
        part = {"index": 0, "label": "x" * length, "kind": "int", "value": 0}
        return _bundle_zip(tmp_path / name, {"version": 1, "parts": [part]})

    kept = bundle_zip.unpack(labelled("bare.zip", 0), tmp_path / "bare")
    bare = len(json.dumps(kept, indent=2, ensure_ascii=False).encode("utf-8"))
    at, past = labelled("at.zip", 16 * MIB - bare), labelled("past.zip", 16 * MIB - bare + 1)

    imported = _import_zip(client, token, at)
    refused = _import_zip(client, token, past)
    items = client.get("/api/datasets/catalog", headers={"Authorization": f"Bearer {token}"}).get_json()["items"]

    with zipfile.ZipFile(past) as packed:
        assert packed.getinfo("bundle.json").file_size < 16 * MIB
    assert imported.status_code == 201, imported.get_data(as_text=True)[:500]
    assert (refused.status_code, refused.get_json()["error"]) == (
        400, "past.zip cannot be imported as a bundle: its bundle.json, as Curio keeps it, would be larger than 16 MiB.",
    )
    assert len([item for item in items if item.get("format") == "bundle" and item.get("origin") == "imported"]) == 1


def test_a_bundle_output_is_kept_when_its_bundle_json_takes_at_most_16_mib(app, tmp_path, monkeypatch):
    """A node's output of several parts is kept as a bundle when its
    ``bundle.json`` takes 16 MiB; one whose ``bundle.json`` would take a
    byte more is refused in words that say so, and none of it is written."""
    from utk_curio.backend.app.datasets.infrastructure.storage import dataset_dir
    from utk_curio.backend.app.datasets.install.bundle import BundlePart, install_computed_bundle_for_node
    from utk_curio.backend.app.datasets.install.installer import InstallerError, computed_dataset_id

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    source = tmp_path / "part0.json"
    source.write_text(json.dumps({"k": "v"}), encoding="utf-8")

    def install(node_id: str, label: str):
        part = BundlePart(index=0, artifact_id="a1", kind="dict", format="json", label=label, source_path=source)
        return install_computed_bundle_for_node(
            "1", [part], node_id=node_id, parent_artifact_id="parent-1", dataflow_id="flow-a",
        )

    small = install("n-small", "")
    pad = 16 * MIB - (small.dest / "data" / "bundle.json").stat().st_size
    at = install("n-at", "x" * pad)
    with pytest.raises(InstallerError) as caught:
        install("n-past", "x" * (pad + 1))

    assert (at.dest / "data" / "bundle.json").stat().st_size == 16 * MIB
    assert str(caught.value) == (
        "This output's parts take more than 16 MiB to list in its bundle.json, more than a bundle keeps."
    )
    past = dataset_dir("1", f"{computed_dataset_id('n-past', 'flow-a')}@1")
    assert not past.exists()


def _text_written_as_on_windows(monkeypatch) -> None:
    """``Path.write_text`` as it writes on Windows, where a text file whose
    *newline* leaves line breaks to the platform takes two bytes a line
    break (``\\r\\n``)."""
    written = Path.write_text

    def write_text(self, data, encoding=None, errors=None, newline=None):
        if newline is None:
            data, newline = data.replace("\n", "\r\n"), ""
        return written(self, data, encoding=encoding, errors=errors, newline=newline)

    monkeypatch.setattr(Path, "write_text", write_text)


def test_a_bundles_bundle_json_is_written_in_the_bytes_whose_size_was_held_to_16_mib(app, tmp_path, monkeypatch):
    """A bundle's ``bundle.json``, a node's output's and an imported zip's,
    is written in the bytes whose size was held to 16 MiB: its indented JSON
    with a byte a line break, also where a text file's line break takes two,
    as on Windows, which ``Path.write_text`` stands in for here."""
    from utk_curio.backend.app.datasets.install import bundle_zip
    from utk_curio.backend.app.datasets.install.bundle import BundlePart, install_computed_bundle_for_node

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    source = tmp_path / "part0.json"
    source.write_text(json.dumps({"k": "v"}), encoding="utf-8")
    archive = _bundle_zip(tmp_path / "values.zip", _value_parts(2))
    _text_written_as_on_windows(monkeypatch)

    output = install_computed_bundle_for_node(
        "1", [BundlePart(index=0, artifact_id="a1", kind="dict", format="json", label="Stops", source_path=source)],
        node_id="n-bytes", parent_artifact_id="parent-1", dataflow_id="flow-a",
    )
    imported = bundle_zip.install("1", archive, title="Values")

    kept = (output.dest / "data" / "bundle.json").read_bytes()
    unpacked = (imported.dest / "data" / "bundle.json").read_bytes()
    assert kept == json.dumps(json.loads(kept), indent=2).encode("utf-8")
    assert unpacked == json.dumps(json.loads(unpacked), indent=2, ensure_ascii=False).encode("utf-8")
