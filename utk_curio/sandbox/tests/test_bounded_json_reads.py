"""A dict or list output is kept compressed, as ``<id>.json.zlib``. Each read
of one in the sandbox server's process decompresses at most the shared limit
of its JSON (``parsers.MAX_JSON_BYTES``, which takes its value from
``json_zlib.MAX_JSON_BYTES``):

- ``/get`` of a stored output, and of a dataflow's saved output read in place;
- the staging of a run's input, a wrapper of outputs among them;
- a node's input read in the server's process;
- the zip of an output's parts when the request names no limit, and the zip
  of a layer group's JSON layers.

One that holds more is refused in words that name the limit, and one whose
compressed JSON is cut short or is not zlib's in words that say it could not
be decompressed. Below the limit a file reads as before, and node code's own
read of a dataset (``curio_load_data``) reads it whole wherever node code
runs, as before.

A node whose input is refused fails in those words before its code runs, in
the server's process or in a process of its own, and a wrapper of outputs
that is refused is one the sandbox cannot describe. A saved dict or list
output kept compressed is staged for a run as the JSON it holds, up to the
limit, and a list or dict output a run in a process of its own hands back is
kept up to it.

The tests set the limit to 1 MiB, and their large output holds more JSON.
"""
from __future__ import annotations

import json
import textwrap
import zlib
from pathlib import Path

import pytest

#: The limit the tests read with, and the words a refusal names it in.
LIMIT = 1024 * 1024
LIMIT_WORDS = "1 MiB"

#: A list whose JSON is about 2 MB, more than :data:`LIMIT`.
LARGE = list(range(300_000))

#: A dict output's value.
VALUE = {"zone": "North", "pm25": 12.1}

#: The id the tests' outputs are stored and read under.
READER = "s"

#: A saved output's name, the artifact it was installed from.
NAME = "1700000000010_cafe0010"

#: An output a wrapper of outputs names.
OTHER = "1700000000011_cafe0011"

#: The words a read refuses JSON past the limit in.
TOO_MUCH = f"This output holds more than {LIMIT_WORDS} of JSON, more than Curio reads."

#: The words a node whose input could not be loaded fails in, before them.
NOT_LOADED = "This node's input could not be loaded: "


@pytest.fixture
def store(workspace, monkeypatch):
    """A store of the test's own, read in this process."""
    monkeypatch.setenv("CURIO_ISOLATION", "off")
    return workspace


@pytest.fixture
def small_limit(monkeypatch):
    """The sandbox reads at most :data:`LIMIT` of a dict or list output's JSON."""
    from utk_curio.sandbox.util import parsers

    monkeypatch.setattr(parsers, "MAX_JSON_BYTES", LIMIT, raising=False)


def _raised(call):
    """What *call* raised, or None when it returned."""
    try:
        call()
    except Exception as exc:  # noqa: BLE001 - what it raised is what a test reads
        return exc
    return None


def _stored(value):
    """The output *value*, stored as a node run stores it."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, node_id="n", session_id=READER)


def _stored_file(art_id):
    """The ``.json.zlib`` file the store keeps the dict or list output *art_id* in."""
    from utk_curio.sandbox.util import parsers

    return parsers._resolve_stored_artifact_path(parsers._json_artifact_rel_path(art_id))


def _compressed(path, value):
    """*value*'s JSON, compressed as the store keeps it, written at *path*."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(zlib.compress(json.dumps(value).encode("utf-8")))
    return path


def _saved(folder, value):
    """A dataflow's saved output, kept as compressed JSON in its dataset folder."""
    return _compressed(folder / "users" / "1" / "datasets" / "computed.df.n@1" / "data" / f"{NAME}.json.zlib", value)


def _cut(path):
    """The compressed JSON at *path*, cut short."""
    path.write_bytes(path.read_bytes()[:-8])


def _not_zlib(path):
    """Bytes that are not zlib's in place of the compressed JSON at *path*."""
    path.write_bytes(json.dumps(VALUE).encode("utf-8"))


#: The two ways a kept ``.json.zlib`` cannot be read.
DAMAGES = [pytest.param(_cut, id="cut_short"), pytest.param(_not_zlib, id="not_zlib")]


def _get(art_id, **params):
    """``/get``'s answer for *art_id*, read as :data:`READER`."""
    from utk_curio.sandbox.app import app

    response = app.test_client().get("/get", query_string={"fileName": art_id, "sessionId": READER, **params})
    return response.get_json() or {}


def _zip(folder, values, options):
    """The read ``bundle.zip`` of *values* with *options*, into *folder*."""
    from utk_curio.sandbox.reads import kinds

    folder.mkdir(exist_ok=True)
    return kinds.bundle_zip([str(value) for value in values], options, str(folder))


def _live_part():
    """The options of the zip of a tuple output whose one part is a list or
    dict, read from its file, naming no limit."""
    return {"of": "live", "container": "tuple", "parts": [{"label": "values", "read_as": "json", "input": 0}]}


#: The options of the zip of a layer group whose one layer is a JSON dataset.
JSON_LAYER = {"of": "layers", "layers": [{"name": "values", "format": "json"}]}


def test_get_of_a_stored_output_holding_more_json_than_the_limit_is_refused_naming_it(store, small_limit):
    art_id = _stored(LARGE)

    body = _get(art_id)

    assert (LIMIT_WORDS in str(body.get("message")), "data" in body) == (True, False), str(body)[:300]


@pytest.mark.parametrize("damage", DAMAGES)
def test_get_of_a_stored_output_whose_compressed_json_cannot_be_read_is_refused_in_words(store, damage):
    art_id = _stored(VALUE)
    damage(_stored_file(art_id))

    body = _get(art_id)

    assert str(body.get("message")).startswith("Could not decompress"), str(body)[:300]


def test_get_of_a_saved_output_holding_more_json_than_the_limit_is_refused_naming_it(store, small_limit):
    saved = _saved(store, LARGE)

    body = _get(NAME, savedPath=str(saved))

    assert (LIMIT_WORDS in str(body.get("message")), "data" in body) == (True, False), str(body)[:300]


@pytest.mark.parametrize("damage", DAMAGES)
def test_get_of_a_saved_output_whose_compressed_json_cannot_be_read_is_refused_in_words(store, damage):
    saved = _saved(store, VALUE)
    damage(saved)

    body = _get(NAME, savedPath=str(saved))

    assert str(body.get("message")).startswith("Could not decompress"), str(body)[:300]


def test_get_of_outputs_below_the_limit_reads_them_as_before(store, small_limit):
    art_id = _stored(VALUE)
    saved = _saved(store, {"zone": "South"})

    stored, read_in_place = _get(art_id), _get(NAME, savedPath=str(saved))

    assert (stored.get("data"), read_in_place.get("data")) == (VALUE, {"zone": "South"})


def test_staging_an_input_holding_more_json_than_the_limit_is_refused_naming_it(store, scratch, small_limit):
    from utk_curio.sandbox.util import staging

    art_id = _stored(LARGE)

    raised = _raised(lambda: staging.stage_input(art_id, scratch, session_id=READER))

    assert (type(raised).__name__, LIMIT_WORDS in str(raised)) == ("ReadRefused", True), repr(raised)


@pytest.mark.parametrize("damage", DAMAGES)
def test_staging_an_input_whose_compressed_json_cannot_be_read_is_refused_in_words(store, scratch, damage):
    from utk_curio.sandbox.util import staging

    art_id = _stored(VALUE)
    damage(_stored_file(art_id))

    raised = _raised(lambda: staging.stage_input(art_id, scratch, session_id=READER))

    assert (type(raised).__name__, str(raised).startswith("Could not decompress")) == ("ReadRefused", True), (
        repr(raised)
    )


def test_staging_an_input_named_as_a_wrapper_of_outputs_holding_more_json_than_the_limit_is_refused_naming_it(
    store, scratch, small_limit,
):
    from utk_curio.sandbox.isolation import runner

    art_id = _stored(LARGE)

    raised = _raised(lambda: runner._build_input_spec(art_id, "outputs", scratch, READER))

    assert (type(raised).__name__, LIMIT_WORDS in str(raised)) == ("ReadRefused", True), repr(raised)


def _staged(call, scratch):
    """The input spec *call* staged into *scratch* with the JSON its file
    holds, or what it raised, in words."""
    try:
        spec = call()
    except Exception as exc:  # noqa: BLE001 - what it raised is what a test reads
        return repr(exc)
    return spec, json.loads((scratch / spec["file"]).read_text(encoding="utf-8"))


def test_staging_a_saved_output_kept_compressed_stages_the_json_it_holds(store, scratch):
    from utk_curio.sandbox.util import staging

    saved = {"path": str(_saved(store, VALUE)), "dataType": "dict"}

    staged = _staged(lambda: staging.stage_saved_output(saved, scratch, name=NAME), scratch)

    assert staged == ({"kind": "json", "file": "in.json"}, VALUE), staged


def test_staging_a_saved_output_kept_compressed_holding_more_json_than_the_limit_is_refused_naming_it(
    store, scratch, small_limit,
):
    from utk_curio.sandbox.util import staging

    saved = {"path": str(_saved(store, LARGE)), "dataType": "list"}

    raised = _raised(lambda: staging.stage_saved_output(saved, scratch, name=NAME))

    assert (type(raised).__name__, LIMIT_WORDS in str(raised)) == ("ReadRefused", True), repr(raised)


#: The words a run in a process of its own fails in when its list or dict
#: output holds more JSON than the limit.
KEPT_TOO_MUCH = f"This node's output holds more than {LIMIT_WORDS} of JSON, more than Curio keeps."


def _handed_back(folder, value):
    """The descriptor of a list or dict output a run in a process of its own
    hands back: *value*'s JSON, written in *folder* as its child writes it."""
    handed = folder / "output.json"
    handed.write_text(json.dumps(value), encoding="utf-8")
    return {"kind": "list" if isinstance(value, list) else "dict", "path": str(handed)}


def _kept(art_id):
    """Whether the store holds a row for *art_id*."""
    from utk_curio.sandbox.util import staging

    return _raised(lambda: staging._read_row(art_id, READER)) is None


def test_a_list_output_handed_back_holding_more_json_than_the_limit_is_refused_naming_it_and_not_kept(
    store, small_limit,
):
    from utk_curio.sandbox.util import staging

    descriptor = _handed_back(store, LARGE)

    raised = _raised(lambda: staging.persist_output(descriptor, node_id="n", session_id=READER, art_id=OTHER))
    kept = _kept(OTHER)

    assert (str(raised), kept) == (KEPT_TOO_MUCH, False), repr(raised)


def test_a_dict_output_handed_back_below_the_limit_is_kept_as_before(store, small_limit):
    from utk_curio.sandbox.util import staging

    art_id = staging.persist_output(_handed_back(store, VALUE), node_id="n", session_id=READER, art_id=OTHER)
    body = _get(art_id)

    assert (art_id, body.get("data")) == (OTHER, VALUE), str(body)[:300]


def test_a_run_in_a_process_of_its_own_whose_list_output_holds_more_json_than_the_limit_fails_in_words_naming_it(
    store, small_limit, monkeypatch,
):
    from utk_curio.sandbox.isolation import runner, supervisor

    class Zygote:
        """The zygote's half of an isolated run whose child hands back
        :data:`LARGE` as its output, and runs nothing."""

        def __init__(self, socket_path):
            self.socket_path = socket_path

        def run(self, request, wall_timeout=None):
            _handed_back(Path(request["scratch_dir"]), LARGE)
            return 0, None, False

    monkeypatch.setattr(supervisor, "ZygoteClient", Zygote)
    monkeypatch.setattr(supervisor, "read_child_manifest", lambda scratch_dir: {
        "ok": True, "stdout": [], "stderr": "", "imports": [], "outputFiles": [],
        "output": {"kind": "list", "path": str(Path(scratch_dir) / "output.json")},
    })
    config = runner.IsolationConfig(socket_path=str(store / "exec.sock"), limits={}, wall_timeout=5)

    result = runner.execute_isolated(
        "    return list(range(300_000))\n", None, "curio.builtin/python-computation", "",
        session_id=READER, config=config,
    )

    assert (result["stderr"], result["output"]["path"]) == (KEPT_TOO_MUCH, ""), result["stderr"][-300:]


def test_a_run_in_this_process_whose_input_holds_more_json_than_the_limit_fails_in_words_naming_it(
    store, small_limit,
):
    from utk_curio.sandbox.app import app

    art_id = _stored(LARGE)

    body = app.test_client().post("/exec", json={
        "code": textwrap.indent("return len(input_0)\n", "    "),
        "file_path": art_id,
        "nodeType": "PYTHON_COMPUTATION",
        "dataType": "list",
        "session_id": READER,
    }).get_json()

    stderr = body["stderr"]
    refused_in_words = stderr.startswith("This node's input could not be loaded: ")
    assert (body["output"]["path"], refused_in_words, LIMIT_WORDS in stderr) == ("", True, True), stderr[-300:]


def test_a_run_in_a_process_of_its_own_whose_input_holds_more_json_than_the_limit_fails_in_words_before_it_starts(
    store, small_limit, monkeypatch,
):
    from utk_curio.sandbox.isolation import runner, supervisor

    started = []
    monkeypatch.setattr(supervisor, "ZygoteClient", lambda socket_path: started.append(socket_path))
    config = runner.IsolationConfig(socket_path=str(store / "exec.sock"), limits={}, wall_timeout=5)
    art_id = _stored(LARGE)

    result = runner.execute_isolated(
        "    return len(input_0)\n", art_id, "curio.builtin/python-computation", "list",
        session_id=READER, config=config,
    )

    assert (result["stderr"], result["output"]["path"], started) == (NOT_LOADED + TOO_MUCH, "", []), (
        result["stderr"][-300:]
    )


def test_a_javascript_run_in_this_process_whose_input_holds_more_json_than_the_limit_fails_in_words_naming_it(
    store, small_limit, monkeypatch,
):
    from utk_curio.sandbox import run_place
    from utk_curio.sandbox.app import app, worker

    started = []
    monkeypatch.setattr(worker, "run_js_script", lambda *args, **kwargs: started.append(args))
    art_id = _stored(LARGE)

    response = app.test_client().post("/execJs", json={
        "code": "return input_0.length;", "file_path": art_id, "nodeType": "curio.builtin/js-computation",
        "dataType": "list", "session_id": READER, "save_dataset": False,
    })
    try:
        body = response.get_json()
    finally:
        response.close()

    stderr = body["stderr"]
    assert (stderr.startswith(NOT_LOADED), LIMIT_WORDS in stderr, run_place.REFUSED in body, started) == (
        True, True, False, [],
    ), stderr[-300:]


def _wrapper(count):
    """A wrapper of outputs that names :data:`OTHER` *count* times."""
    return {"dataType": "outputs", "data": [OTHER] * count}


def _named(place, value, folder):
    """The outputs the wrapper *value* names, kept in *place*, as the sandbox
    tells the backend (``staging.outputs_wrapper_names``): ``stored``, a row
    of the store, or ``saved``, a dataflow's saved output in *folder*, which
    the store has no row for."""
    from utk_curio.sandbox.util import staging

    if place == "stored":
        return staging.outputs_wrapper_names(_stored(value))
    return staging.outputs_wrapper_names(NAME, str(_saved(folder, value)))


#: Where a wrapper of outputs is kept: a row of the store, or a saved output's file.
PLACES = ["stored", "saved"]


@pytest.mark.parametrize("place", PLACES)
def test_a_wrapper_of_outputs_holding_more_json_than_the_limit_is_one_the_sandbox_cannot_describe(
    store, small_limit, place,
):
    named = _named(place, _wrapper(60_000), store)

    assert named is None, named[:3]


@pytest.mark.parametrize("place", PLACES)
def test_a_wrapper_of_outputs_below_the_limit_names_its_outputs_as_before(store, small_limit, place):
    named = _named(place, _wrapper(2), store)

    assert named == [OTHER]


def test_a_zip_of_an_outputs_part_naming_no_limit_is_refused_past_the_shared_one(store, small_limit):
    part = _compressed(store / "part.json.zlib", LARGE)

    raised = _raised(lambda: _zip(store / "zip", [part], _live_part()))

    assert (type(raised).__name__, LIMIT_WORDS in str(raised)) == ("ReadRefused", True), repr(raised)


def test_a_zip_of_an_outputs_part_naming_no_limit_reads_one_below_it(store, small_limit):
    import zipfile

    part = _compressed(store / "part.json.zlib", VALUE)

    _zip(store / "zip", [part], _live_part())

    with zipfile.ZipFile(store / "zip" / "bundle.zip") as written:
        spec = json.loads(written.read("bundle.json"))
    assert spec["parts"][0]["value"] == VALUE


def test_a_zip_of_a_layer_group_whose_json_layer_holds_more_than_the_limit_is_refused_naming_it(store, small_limit):
    layer = _compressed(store / "layer.json.zlib", LARGE)

    raised = _raised(lambda: _zip(store / "zip", [layer], JSON_LAYER))

    assert (type(raised).__name__, LIMIT_WORDS in str(raised)) == ("ReadRefused", True), repr(raised)


def test_a_zip_of_a_layer_group_whose_json_layer_is_cut_short_is_refused_in_words(store):
    layer = _compressed(store / "layer.json.zlib", VALUE)
    _cut(layer)

    raised = _raised(lambda: _zip(store / "zip", [layer], JSON_LAYER))

    assert (type(raised).__name__, str(raised).startswith("Could not decompress a part of this dataset")) == (
        "ReadRefused", True,
    ), repr(raised)


def test_node_codes_read_of_the_same_file_reads_it_whole(store, small_limit):
    from utk_curio.sandbox.util.catalog_helpers import read_dataset

    layer = _compressed(store / "layer.json.zlib", LARGE)

    assert read_dataset(str(layer), "json") == LARGE
