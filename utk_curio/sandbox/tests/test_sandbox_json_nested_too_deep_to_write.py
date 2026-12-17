"""A value nested too deep to write as JSON is refused in words, and one that
Python's own writer and parser take goes as deep as they do.

Every list or dict a node hands on is written as JSON through one walk
(``codec._json_safe_value``), which goes about 1,000 levels deep (Python's
recursion limit), though Python's parser reads JSON about 10,000 levels
deep. A node whose value nests deeper fails with one sentence as the last
line of its error, which its outcome strip shows, and no output, not with
Python's ``RecursionError``: a Python node in process and in the isolated
child alike, and a JavaScript node whose result line Python parses, one in
another layout than its wrapper's. So does a Python node whose geo table's
``metadata`` nests deeper than the walk of it (``codec._json_numbers``), in
words that name it, in process and isolated alike, and a table whose
metadata the walk takes is kept with it whole.

The isolated child writes a list or dict with Python's writer of a file
(``json.dump``), which stops a level or two before the walk does: it writes
each value that writer takes whole, and refuses each other one in the walk's
words, leaving no file.

What a dashboard viewer's page made of a step only a browser runs, kept by
the sandbox's ``/artifact-sessions/store``, is refused with 400 when it
nests too deep to write, in JSON in the same words, and nothing of it is
kept.

Where Python's compact writer and its parser take a value, about 10,000
levels deep, it is taken as deep: an isolated run's input that the request
holds itself reaches the node's code whole, as it does in process, and
``/get`` serves a stored value that holds NaN as deep as one that holds
none. A wide one ``/get`` copies, each NaN as null, in a few times the
memory of the copy at most, so it serves it within the sandbox's memory
cap.

Every test imports what it needs itself, so the module imports on a
checkout without the walk's refusal and each test fails on its own.
"""
from __future__ import annotations

import gc
import json
import sys
import tracemalloc

import pytest

#: Why a value nested too deep is not written.
WORDS = "the value is nested too deep to write as JSON"

#: The last line of the error of a node whose value nests too deep.
REFUSED = f"ValueError: {WORDS}"

#: Why a geo table whose ``metadata`` nests too deep is not kept.
METADATA_WORDS = "the geo table's metadata is nested too deep to write as JSON"

#: How deep the values nest: well past the walk, well within the parser.
DEEP = 5_000

PYTHON_NODE = "curio.builtin/python-computation"
JS_NODE = "curio.builtin/js-computation"

#: A Python node that returns a list nested DEEP levels, built by a loop.
PYTHON = (
    "    value = []\n"
    f"    for _ in range({DEEP - 1}):\n"
    "        value = [value]\n"
    "    return value\n"
)

#: A JavaScript node that writes its own result line, its value first, in
#: another layout than its wrapper's, so Python parses it: a list nested
#: DEEP levels, built by a loop as text, which Node never parses.
JAVASCRIPT = (
    "let value = '[]';\n"
    f"for (let level = 1; level < {DEEP}; level++) value = '[' + value + ']';\n"
    "process.stdout.write('__CURIO_JSON_RESULT__' + '{\"value\":' + value + ',\"success\":true}' + '\\n',\n"
    "    () => process.exit(0));\n"
    "await new Promise(() => {});"
)

#: A Python node that returns how many lists deep the first element of its
#: one input nests along its first items, counted by a loop.
DEPTH_OF_ITS_INPUT = (
    "    value, depth = input_0[0], 0\n"
    "    while isinstance(value, list):\n"
    "        depth += 1\n"
    "        value = value[0] if value else None\n"
    "    return depth\n"
)


def _javascript_holding(inner: str) -> str:
    """A JavaScript node that writes its own result line, in another layout
    than its wrapper's and padded with white space past 1 MiB, so the
    sandbox keeps its value as the text it is (the read ``js.result``):
    ``{"values": <a list nested DEEP levels whose innermost list holds
    inner>}``, built by a loop as text, which Node never parses."""
    return (
        f"let value = '[{inner}]';\n"
        f"for (let level = 1; level < {DEEP}; level++) value = '[' + value + ']';\n"
        "value = '{\"values\":' + value + '}';\n"
        "const pad = ' '.repeat(1100000);\n"
        "process.stdout.write('__CURIO_JSON_RESULT__' + '{\"value\":' + value + pad + ',\"success\":true}' + '\\n',\n"
        "    () => process.exit(0));\n"
        "await new Promise(() => {});"
    )


def _python_geo(depth: int) -> str:
    """A Python node that returns a geo table of one point whose
    ``metadata`` holds a list nested *depth* levels, built by a loop."""
    return (
        "    import geopandas as gpd\n"
        "    from shapely.geometry import Point\n"
        "    deep = []\n"
        f"    for _ in range({depth - 1}):\n"
        "        deep = [deep]\n"
        "    table = gpd.GeoDataFrame({'n': [1]}, geometry=[Point(0, 0)], crs='EPSG:4326')\n"
        "    table.metadata = {'name': 'roads', 'deep': deep}\n"
        "    return table\n"
    )


def _last_line(stderr: str) -> str:
    return [line for line in stderr.splitlines() if line.strip()][-1]


def _nested(depth: int) -> list:
    """A list nested *depth* levels deep, built by a loop."""
    value: list = []
    for _ in range(depth - 1):
        value = [value]
    return value


def _depth_and_innermost(value) -> tuple[int, object]:
    """How many lists deep *value*, a list, nests along its first items,
    counted by a loop, and its innermost list."""
    depth = 1
    while value and isinstance(value[0], list):
        depth += 1
        value = value[0]
    return depth, value


@pytest.fixture
def here(workspace, monkeypatch):
    """A store of the test's own, its nodes run in this process."""
    from utk_curio.sandbox.app import api

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setattr(api, "_isolation_state", False)
    return workspace


class _ChildHere:
    """An isolated run's zygote, whose child runs in this process rather than
    in a fork: the request as the zygote's socket carries it, run as the
    child runs it (``child.run_node``), its result left where the parent
    reads it (``child.write_result``)."""

    def __init__(self, socket_path):
        self.socket_path = socket_path

    def run(self, request, wall_timeout=None):
        from utk_curio.sandbox.isolation import child, protocol, zygote

        received = protocol.decode_request(protocol.encode_request(request))
        child.write_result(child.run_node(received, zygote.build_namespace_template), received["scratch_dir"])
        return 0, None, False


def _posted(path: str, body: dict) -> tuple[int, object]:
    """What the sandbox's route *path* answers *body* with: its status, and
    its JSON, or None where it answers no JSON."""
    from utk_curio.sandbox.app import app

    response = app.test_client().post(path, json=body)
    try:
        status, text = response.status_code, response.get_data(as_text=True)
    finally:
        response.close()
    try:
        return status, json.loads(text)
    except ValueError:
        return status, None


def _route(path: str, code: str, node_type: str) -> tuple[bool, str]:
    """Whether a node of *node_type* whose code is *code*, run by *path*
    (``/exec`` or ``/execJs``), kept an output, and its error."""
    from utk_curio.sandbox.app import app

    response = app.test_client().post(path, json={
        "code": code, "file_path": "", "nodeType": node_type, "dataType": "",
        "session_id": "mine", "save_dataset": False, "input_slots": [], "saved_paths": {},
    })
    try:
        assert response.status_code == 200
        answer = json.loads(response.get_data(as_text=True))
    finally:
        response.close()
    return bool((answer.get("output") or {}).get("path")), answer.get("stderr") or ""


def _in_the_isolated_child(code: str, scratch) -> tuple[bool, str]:
    """Whether a Python node whose code is *code*, run as the isolated child
    runs it (``child.run_node``), kept an output, and its error."""
    import pandas as pd

    from utk_curio.sandbox.isolation import child

    result = child.run_node({
        "code": code, "node_type": PYTHON_NODE, "data_type": "",
        "scratch_dir": str(scratch), "input": {"kind": "none"}, "dataset_paths": {},
        "session_imports": [], "limits": {},
    }, lambda: {"pd": pd})
    return bool(result["ok"]) or result["output"] is not None, result["stderr"]


def _python_in_process(scratch) -> tuple[bool, str]:
    return _route("/exec", PYTHON, PYTHON_NODE)


def _python_in_the_isolated_child(scratch) -> tuple[bool, str]:
    return _in_the_isolated_child(PYTHON, scratch)


def _javascript(scratch) -> tuple[bool, str]:
    return _route("/execJs", JAVASCRIPT, JS_NODE)


@pytest.mark.parametrize("run", [
    pytest.param(_python_in_process, id="python-in-process"),
    pytest.param(_python_in_the_isolated_child, id="python-in-the-isolated-child"),
    pytest.param(_javascript, id="javascript"),
])
def test_a_value_nested_too_deep_to_write_fails_its_node_in_words(here, scratch, run):
    kept, stderr = run(scratch)

    assert not kept
    assert _last_line(stderr) == REFUSED
    assert "RecursionError" not in stderr


def test_the_isolated_child_writes_each_value_json_dump_can_and_refuses_the_rest_in_the_walks_words(scratch):
    """From half the recursion limit to past it, a list the isolated child
    writes (``child.serialize_output``) is written whole by its writer of a
    file (``json.dump``), or refused in the walk's words, leaving no file:
    never Python's own error, where that writer stops before the walk
    does."""
    from utk_curio.sandbox.isolation import child

    limit = sys.getrecursionlimit()
    written = refused = 0
    for depth in range(limit // 2, limit + 10):
        try:
            described = child.serialize_output(_nested(depth), str(scratch))
        except ValueError as error:
            assert str(error) == WORDS, f"a list {depth} deep"
            assert not (scratch / "out.json").exists(), f"a list {depth} deep, refused, left its file"
            refused += 1
            continue
        text = (scratch / "out.json").read_text(encoding="utf-8")
        whole = described == {"kind": "list", "file": "out.json"} and text == "[" * depth + "]" * depth
        assert whole, f"a list {depth} deep is not written whole"
        written += 1

    assert written and refused, (written, refused)


@pytest.mark.parametrize("value, words", [
    pytest.param({"dataType": "outputs", "data": [{"dataType": "list", "data": _nested(DEEP)}]}, WORDS,
                 id="a-list-past-the-walk"),
    pytest.param({"dataType": "geodataframe", "data": {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": {"n": 1}, "geometry": {"type": "Point", "coordinates": [0, 0]}}],
        "metadata": {"name": _nested(DEEP)},
    }}, METADATA_WORDS, id="a-geo-tables-metadata"),
])
def test_a_pages_result_nested_too_deep_to_keep_is_refused_400_in_words_and_nothing_is_kept(workspace, value, words):
    """``/artifact-sessions/store``, which keeps what a dashboard viewer's
    page made of a step only a browser runs, refuses a result that nests
    too deep to write, a layer's list past the walk or the ``metadata`` of
    rows it keeps as a geo table, with 400, in JSON in words that say so,
    not with Python's error, and keeps nothing of it for the session."""
    from utk_curio.common.kept_sessions import new_session_id

    session = new_session_id()

    answer = _posted("/artifact-sessions/store", {"sessionId": session, "value": value})

    assert answer == (400, {"error": words})
    described = _posted("/artifact-sessions/describe", {"sessionIds": [session]})
    assert described == (200, {"sessions": {session: {"bytes": 0, "ids": []}}})
    artifacts = workspace / "data" / "artifacts"
    assert (sorted(path.name for path in artifacts.iterdir()) if artifacts.is_dir() else []) == []


def test_an_isolated_runs_input_the_request_holds_reaches_its_code_whole_as_in_process(here, monkeypatch):
    """A node's bundled input whose one element the request holds itself, a
    list nested past the walk, reaches the node's code whole when ``/exec``
    runs it in the isolated child (staged by ``runner.execute_isolated``, its
    child run here as the forked one runs it), as it does in process."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner, supervisor
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    monkeypatch.setattr(supervisor, "ZygoteClient", _ChildHere)
    isolated = (runner.execute_isolated, runner.IsolationConfig.from_environment({
        "CURIO_EXEC_PARALLELISM": "1",
        "CURIO_EXEC_SOCKET": str(here / "exec-zygote.sock"),
        "CURIO_LAUNCH_CWD": str(here),
    }))
    got = {}
    for name, state in (("in process", False), ("isolated", isolated)):
        monkeypatch.setattr(api, "_isolation_state", state)
        status, answer = _posted("/exec", {
            "code": DEPTH_OF_ITS_INPUT, "file_path": [_nested(DEEP)], "nodeType": PYTHON_NODE,
            "dataType": "outputs", "session_id": "mine", "save_dataset": False, "input_slots": [0],
        })
        answer = answer if isinstance(answer, dict) else {}
        path = (answer.get("output") or {}).get("path")
        stderr = answer.get("stderr") or ""
        got[name] = (
            status, load_from_duckdb(path, session_id="mine") if path else None,
            _last_line(stderr) if stderr.strip() else "",
        )

    assert got == {"in process": (200, DEEP, ""), "isolated": (200, DEEP, "")}


def test_get_serves_a_stored_value_that_holds_nan_as_deep_as_one_that_holds_none(here):
    """A JavaScript node's result value on a line of more than 1 MiB is kept
    as its text, NaN and all (the read ``js.result``): ``/get`` serves its
    dict, which holds a list nested past the walk, whole, each NaN as null,
    in JSON a page reads, as it serves the same dict without NaN, not with
    a server error."""
    from utk_curio.sandbox.app import app

    def no_bare(word):
        raise ValueError(f"a bare {word}")

    served = {}
    for inner in ("NaN", "1"):
        _status, answer = _posted("/execJs", {
            "code": _javascript_holding(inner), "file_path": "", "nodeType": JS_NODE, "dataType": "",
            "session_id": "mine", "save_dataset": False, "input_slots": [], "saved_paths": {},
        })
        path = ((answer if isinstance(answer, dict) else {}).get("output") or {}).get("path")
        assert path, f"the dict holding {inner} was not kept"
        response = app.test_client().get("/get", query_string={"fileName": path},
                                         headers={"X-Curio-Session": "mine"})
        try:
            status, text = response.status_code, response.get_data(as_text=True)
        finally:
            response.close()
        try:
            values = json.loads(text, parse_constant=no_bare)["data"]["values"]
        except (ValueError, KeyError, TypeError):
            values = None
        served[inner] = (status, _depth_and_innermost(values) if isinstance(values, list) else None)

    assert served == {"NaN": (200, (DEEP, [None])), "1": (200, (DEEP, [1]))}


def test_get_copies_a_wide_value_that_holds_nan_in_a_few_times_the_memory_of_its_copy():
    """``/get`` copies a stored value whose JSON holds NaN once more, each
    NaN as null (``envelopes.finite_envelope``), in a few times the memory
    of the copy at most: a list of 200,000 numbers that holds one NaN peaks
    below five times its copy's list, so a wide value is served within the
    sandbox's memory cap as one that holds no NaN is."""
    from utk_curio.sandbox.util.envelopes import finite_envelope

    wide = 200_000
    values = [float(number) for number in range(wide)]
    values[wide // 2] = float("nan")
    value = {"data": {"values": values}}
    gc.collect()
    started = not tracemalloc.is_tracing()
    if started:
        tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        before = tracemalloc.get_traced_memory()[0]
        copied = finite_envelope(value)
        peak = tracemalloc.get_traced_memory()[1] - before
    finally:
        if started:
            tracemalloc.stop()

    copy = copied["data"]["values"]
    assert (len(copy), copy[wide // 2], copy[-1]) == (wide, None, float(wide - 1))
    size = sys.getsizeof(copy)
    ratio = peak / size
    assert ratio < 5, f"the copy peaked at {peak:,} bytes, {ratio:.1f} times its list's {size:,}"


@pytest.mark.parametrize("isolated", [
    pytest.param(False, id="in-process"),
    pytest.param(True, id="isolated"),
])
def test_a_geo_table_whose_metadata_nests_too_deep_fails_its_node_in_words(here, monkeypatch, isolated):
    """A Python node's geo table whose ``metadata`` nests past the walk of it
    (``codec._json_numbers``), run by ``/exec`` in process or isolated (its
    child run here as the forked one runs it), fails in words that say so,
    with no output, not with Python's error: well past the walk, and at the
    first depth whose table is not kept, found by halving, where the table
    one level less deep is kept with its metadata whole."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner, supervisor
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    if isolated:
        monkeypatch.setattr(supervisor, "ZygoteClient", _ChildHere)
        monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, runner.IsolationConfig.from_environment({
            "CURIO_EXEC_PARALLELISM": "1",
            "CURIO_EXEC_SOCKET": str(here / "exec-zygote.sock"),
            "CURIO_LAUNCH_CWD": str(here),
        })))

    def run(depth: int) -> tuple[object, tuple[str, bool]]:
        """The output a geo table whose metadata nests *depth* deep is kept
        as, and the last line of its node's error, with whether that error
        holds Python's own."""
        _status, answer = _posted("/exec", {
            "code": _python_geo(depth), "file_path": "", "nodeType": PYTHON_NODE, "dataType": "",
            "session_id": "mine", "save_dataset": False, "input_slots": [],
        })
        answer = answer if isinstance(answer, dict) else {}
        stderr = answer.get("stderr") or ""
        said = (_last_line(stderr) if stderr.strip() else "", "RecursionError" in stderr)
        # A run that keeps nothing answers with an empty path.
        return (answer.get("output") or {}).get("path") or None, said

    refused = (None, (f"ValueError: {METADATA_WORDS}", False))
    assert run(DEEP) == refused
    kept, not_kept = 2, DEEP
    while not_kept - kept > 1:
        middle = (kept + not_kept) // 2
        if run(middle)[0]:
            kept = middle
        else:
            not_kept = middle
    assert run(not_kept) == refused
    path, _said = run(kept)
    # Read back in this process, which reads a geo table itself only while
    # its isolation is off.
    monkeypatch.setattr(api, "_isolation_state", False)
    metadata = getattr(load_from_duckdb(path, session_id="mine"), "metadata", None) if path else None
    assert isinstance(metadata, dict), f"the table {kept} deep was kept with no metadata"
    assert (metadata.get("name"), _depth_and_innermost(metadata.get("deep"))) == ("roads", (kept, []))
