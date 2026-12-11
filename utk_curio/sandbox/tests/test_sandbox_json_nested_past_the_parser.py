"""JSON nested deeper than Python's parser takes is read in the sandbox as
JSON that does not parse.

``json.loads`` raises ``RecursionError``, not ``JSONDecodeError``, for JSON
nested past about 10,000 levels (Python 3.12). Each read below takes it as it
takes JSON that does not parse: a JavaScript node's result line and a stored
wrapper read in a read of their own answer None, a result line of up to 1 MiB
parsed in the server is no JSON object, a staged saved bundle is a
missing output, a model's manifest is one that cannot be read, in words, and
a geo key, a decode sidecar and a cell of JSON text name nothing. The zygote
answers a request line nested so as a malformed request and keeps serving
(``test_isolation_linux.py``), and the server a request's JSON body nested
so as one that does not parse, 400.

A value as deep as the parser takes is written whole where it is written
again: the read of a JavaScript node's result line writes the line's value
compact, with ``json_text.dumps``, whose C encoder takes a level as the
parser does.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

#: JSON nested 200,000 deep, past what Python's parser takes.
PAST_THE_PARSER = "[" * 200_000 + "]" * 200_000

#: A run's own folder (``media_dirs.kept_media_name``), a collection, and
#: two of its files' ids.
RUN = "k" + "0123456789abcdef" * 2
COLLECTION = "imported.x0123456789ab"
FILE_ID = "0123456789abcdef"
OTHER_FILE_ID = "fedcba9876543210"


def _url(file_id: str) -> str:
    """A media URL of the frame *file_id* derived in the run's folder RUN."""
    return f"/api/datasets/{COLLECTION}/media/{file_id}?variant=original&kept={RUN}"


@pytest.fixture
def here(workspace, monkeypatch):
    """A store of the test's own, its reads made in this process."""
    from utk_curio.sandbox.app import api

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setattr(api, "_isolation_state", False)
    return workspace


@pytest.mark.parametrize("kind", ["js.result", "json.wrapper"])
def test_a_read_of_json_nested_deeper_than_it_parses_answers_none(here, kind):
    from utk_curio.sandbox import reads

    result = reads.read(kind, [reads.bytes_file(('{"value": ' + PAST_THE_PARSER + "}").encode("utf-8"))])
    try:
        assert result.json is None
        assert result.files == []
    finally:
        result.close()


def test_a_javascript_result_line_up_to_1_mib_nested_deeper_than_json_parses_is_no_json_object():
    """A result line of another layout than its wrapper's, of up to 1 MiB,
    is parsed in the server (``worker.RESULT_PARSED_HERE``): nested past the
    parser, it is a line that is no JSON object, a ``ValueError``, as the
    read of a longer line answers it (``kinds.js_result``)."""
    from utk_curio.sandbox.app import worker

    line = '{"value": ' + PAST_THE_PARSER + ', "success": true}'
    assert len(line) <= worker.RESULT_PARSED_HERE

    with pytest.raises(ValueError):
        worker._js_result(line)


def test_a_request_body_nested_deeper_than_json_parses_is_answered_as_one_that_does_not_parse():
    """The server parses a request's JSON body by ``json_text.loads``: a body
    nested past the parser is answered 400, as a body that does not parse
    is, where it raised RecursionError."""
    from utk_curio.sandbox.app import app

    client = app.test_client()
    deep = client.post("/exec", data=PAST_THE_PARSER, content_type="application/json")
    broken = client.post("/exec", data="[", content_type="application/json")

    assert broken.status_code == 400
    assert (deep.status_code, deep.get_data()) == (broken.status_code, broken.get_data())


#: The compact JSON of a value nested *depth* deep, by its shape: lists in
#: lists, and dicts in dicts.
NESTED_VALUES = {
    "lists": lambda depth: "[" * depth + "]" * depth,
    "dicts": lambda depth: '{"a":' * depth + "1" + "}" * depth,
}


def _deepest_whose_line_parses_here(nested) -> int:
    """The deepest value *nested* makes whose result line, ``{"value": ...}``,
    Python's parser reads from this test's frame."""
    low, high = 1, 1_000_000
    while low < high:
        middle = (low + high + 1) // 2
        try:
            json.loads('{"value":' + nested(middle) + "}")
            low = middle
        except RecursionError:
            high = middle - 1
    return low


@pytest.mark.parametrize("shape", list(NESTED_VALUES))
def test_a_javascript_results_value_as_deep_as_its_line_parses_is_written_whole(here, shape):
    """The read of a result line of another layout than its wrapper's writes
    the line's value with an encoder that takes a level of nesting as the
    parser does (``json.dumps``): the deepest line the read parses, about
    10,000 levels (Python 3.12), has its value written whole, as compact
    JSON, past the depth Python's own encoder (``json.dump``) writes, which
    stops at its recursion limit."""
    import sys

    from utk_curio.sandbox import reads

    nested = NESTED_VALUES[shape]
    deepest = _deepest_whose_line_parses_here(nested)
    for depth in range(deepest + 2, deepest - 100, -1):
        value = nested(depth)
        result = reads.read("js.result", [reads.bytes_file(('{"value":' + value + ',"success":true}').encode("utf-8"))])
        try:
            if result.json is None:
                # A line nested past the parser from the read's own frames.
                continue
            assert result.json == {"success": True}
            with result.open(reads.RESULT_VALUE_FILE) as handle:
                assert handle.read() == value.encode("utf-8")
        finally:
            result.close()
        break
    else:
        pytest.fail(f"the read parsed no line of {shape} from {deepest - 99} to {deepest + 2} deep")
    assert depth > sys.getrecursionlimit(), f"a value {depth} deep is one Python's own encoder writes"


def test_a_saved_bundle_json_nested_deeper_than_json_parses_is_a_missing_output(tmp_path):
    from utk_curio.sandbox.util.staging import _stage_saved_bundle

    bundle = tmp_path / "bundle.json"
    bundle.write_text(PAST_THE_PARSER, encoding="utf-8")
    scratch = tmp_path / "scratch"
    scratch.mkdir()

    with pytest.raises(KeyError) as missing:
        _stage_saved_bundle(bundle, str(scratch), name="1700000000010_cafe0010", slot="input_0")

    assert missing.value.args == ("No artifact with id 1700000000010_cafe0010",)


def test_a_stored_wrapper_nested_deeper_than_json_parses_is_no_wrapper():
    """It may name outputs as its bytes tell, so it is parsed here."""
    from utk_curio.sandbox.util.staging import WRAPPER_PARSED_HERE, _wrapper_in, _wrapper_refs

    held = ('{"outputs": ' + PAST_THE_PARSER + "}").encode("utf-8")
    assert len(held) <= WRAPPER_PARSED_HERE

    assert _wrapper_in(held) is None
    assert _wrapper_refs(held=held) is None


def test_a_models_manifest_nested_deeper_than_json_parses_is_refused_in_words(tmp_path):
    from utk_curio.sandbox.util.catalog_helpers import CurioModel

    (tmp_path / "manifest.json").write_text(PAST_THE_PARSER, encoding="utf-8")

    with pytest.raises(RuntimeError) as refused:
        CurioModel("model.test.deep", str(tmp_path))

    assert type(refused.value) is RuntimeError
    assert str(refused.value).startswith("Model 'model.test.deep' has no readable manifest: ")


def test_a_remote_files_geo_key_nested_deeper_than_json_parses_is_no_geo_key():
    from utk_curio.sandbox.reads.remote_parquet import geo_of

    assert geo_of(SimpleNamespace(metadata={b"geo": PAST_THE_PARSER.encode("utf-8")})) == {}


def test_a_parquet_file_whose_geo_key_is_nested_deeper_than_json_parses_is_a_plain_table(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    from utk_curio.sandbox.util.tabular_preview import is_geoparquet

    path = tmp_path / "rows.parquet"
    table = pa.table({"geometry": [b"\x01"]})
    pq.write_table(table.replace_schema_metadata({b"geo": PAST_THE_PARSER.encode("utf-8")}), path)

    assert is_geoparquet(pq.ParquetFile(path)) is False


def test_a_decode_sidecar_nested_deeper_than_json_parses_names_no_column(tmp_path):
    from utk_curio.sandbox.util.saved_rows import DECODE_SIDECAR_SUFFIX, _encoded_columns

    path = tmp_path / "rows.parquet"
    (tmp_path / f"rows.parquet{DECODE_SIDECAR_SUFFIX}").write_text(PAST_THE_PARSER, encoding="utf-8")

    assert _encoded_columns(path, capped=True) == set()
    assert _encoded_columns(path, capped=False) == set()


def test_a_cell_nested_deeper_than_json_parses_names_no_media_and_the_others_are_read():
    """The cell is read as one URL, as a cell that does not parse is."""
    import pyarrow as pa

    from utk_curio.sandbox.util.saved_rows import _refs_in_column

    deep = "[" * 200_000 + json.dumps(_url(OTHER_FILE_ID)) + "]" * 200_000
    column = pa.array([deep, json.dumps([_url(FILE_ID)])])

    assert _refs_in_column(column, encoded=True) == {(COLLECTION, FILE_ID, RUN)}
