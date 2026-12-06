"""A node's bundled input reaches each runner as the list the request carries.

A node with several inputs gets them as one bundled input (``dataType:
'outputs'``): the list of their references and inline values, which the
request carries as JSON. ``/exec`` and ``/execJs`` hand that list as it is to
the isolated parent (``runner._parse_outputs_refs``), the in-process worker
(``execute_code``) and the JavaScript path (``execute_js_code``), so none of
them parses its text (``stored_inputs.read_bundle``). Text, from a caller that
sends the bundle as text, is read as before.

Each test sends one bundle twice on one path: first as the text of the list,
which is parsed, so the spy on the parse is known to see it, then as the list,
which is not. The node's input is the same both times, and holds what the
bundle names. The bundles are one of each kind of value a bundle holds
(references as a dict and as a bare id, an inline envelope, dicts nesting
lists and dicts, numbers, None, True and False) and an empty one; on the
isolated path, two references and an empty one.

Nothing this change adds is imported here, so a checkout without it fails each
test on its own.
"""
from __future__ import annotations

import json
import textwrap

import pytest

SESSION = "a-bundle-as-a-list-session"
PYTHON_NODE = "curio.builtin/python-computation"
JS_NODE = "curio.builtin/js-computation"

#: The data of the inline envelope in :func:`_each_kind`, and a plain dict.
ENVELOPE_DATA = {"name": "roads", "sizes": [1, -2.5, None, True, False], "nested": {"k": [[1], []]}}
PLAIN = {"note": "it's \"quoted\", café", "list": [1, 2]}


def _stored(value):
    """*value* stored as an upstream node's output, under the runs' session."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, node_id="an-upstream-node", session_id=SESSION)


def _references():
    """A bundle of two references to stored outputs, one a dict and one a bare
    id, and what a node reads of it."""
    return [{"path": _stored("a"), "dataType": "str"}, _stored(5)], ["a", 5]


def _each_kind():
    """A bundle holding each kind of value one holds, and what a node reads
    of it: two references, an inline envelope, a dict nesting lists and
    dicts, numbers, None, True and False."""
    refs, read = _references()
    inline = [PLAIN, 7, -3.25, None, True, False]
    return (
        [*refs, {"dataType": "dict", "data": ENVELOPE_DATA}, *inline],
        [*read, ENVELOPE_DATA, *inline],
    )


def _empty():
    """An empty bundle, which a node reads as an empty list."""
    return [], []


#: The bundles the in-process and JavaScript tests send, by name.
BUNDLES = {"each_kind": _each_kind, "empty": _empty}

#: The bundles the isolated test sends, by name.
ISOLATED_BUNDLES = {"references": _references, "empty": _empty}


def _post(route, code, node_type, file_path):
    """What *route* answers for a run of *code* whose one input circle gets
    the bundled input *file_path*: the list, or its text."""
    from utk_curio.sandbox.app import app

    response = app.test_client().post(route, json={
        "code": code, "file_path": file_path, "nodeType": node_type, "dataType": "outputs",
        "session_id": SESSION, "save_dataset": False, "input_slots": [0],
    })
    try:
        assert response.status_code == 200, response.get_data(as_text=True)
        return json.loads(response.get_data(as_text=True))
    finally:
        response.close()


def _output(result):
    """The output a run stored."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    assert result["output"]["path"], result
    return load_from_duckdb(result["output"]["path"], session_id=SESSION)


def _exact(value):
    """*value* as JSON, its keys sorted: the same only for values of the same
    JSON types (True is not 1), whatever order a dict's keys came in. The test
    client sends a list's dicts with their keys sorted, its text as written."""
    return json.dumps(value, sort_keys=True)


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A sandbox on a data folder of its own, the worker's namespace loaded:
    the folder it is launched from."""
    from utk_curio.sandbox.app.worker import _worker_init
    from utk_curio.sandbox.util.db import init_db, release_connection

    monkeypatch.setenv("CURIO_LAUNCH_CWD", str(tmp_path))
    monkeypatch.setenv("CURIO_SHARED_DATA", "./.curio/data/")
    (tmp_path / ".curio" / "data").mkdir(parents=True)
    release_connection()
    init_db()
    _worker_init()
    yield tmp_path
    release_connection()


@pytest.fixture
def parsed(monkeypatch):
    """Each text a runner parses as a bundled input, in order: a spy on
    ``read_bundle`` under the name the isolated parent and the worker call."""
    from utk_curio.sandbox.app import worker
    from utk_curio.sandbox.isolation import runner
    from utk_curio.sandbox.util.stored_inputs import read_bundle

    texts = []

    def recorded(text):
        texts.append(text)
        return read_bundle(text)

    monkeypatch.setattr(worker, "read_bundle", recorded)
    monkeypatch.setattr(runner, "read_bundle", recorded)
    return texts


@pytest.mark.parametrize("bundle", list(ISOLATED_BUNDLES))
def test_an_isolated_run_stages_a_bundle_sent_as_a_list_without_parsing_text(bundle, store, parsed, monkeypatch):
    """``/exec`` under isolation (``runner._parse_outputs_refs``), its zygote
    a fake that reads the input its child would, from what the parent staged,
    and runs nothing: the text of the list is parsed, the list is not, and the
    child's input is the same from both."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import child, runner, supervisor

    inputs = []

    class Zygote:
        """The zygote's half of an isolated run: the child's input, read as
        the child reads it, and nothing run."""

        def __init__(self, socket_path):
            self.socket_path = socket_path

        def run(self, request, wall_timeout=None):
            inputs.append(child.rebuild_input(request["input"], request["scratch_dir"]))
            return 0, None, False

    config = runner.IsolationConfig.from_environment({
        "CURIO_EXEC_PARALLELISM": "1",
        "CURIO_EXEC_SOCKET": str(store / "exec-zygote.sock"),
        "CURIO_LAUNCH_CWD": str(store),
    })
    monkeypatch.setattr(api, "_isolation_state", (runner.execute_isolated, config))
    monkeypatch.setattr(supervisor, "ZygoteClient", Zygote)
    monkeypatch.setattr(
        supervisor, "read_child_manifest",
        lambda scratch_dir: {"ok": False, "stdout": ["the child ran"], "stderr": ""},
    )
    value, read = ISOLATED_BUNDLES[bundle]()
    code = textwrap.indent("return input_0\n", "    ")

    as_text = _post("/exec", code, PYTHON_NODE, str(value))
    assert parsed == [str(value)], "the text of the list was not parsed"
    as_list = _post("/exec", code, PYTHON_NODE, value)

    assert parsed == [str(value)], "the list was parsed as text"
    ran = {"stdout": ["the child ran"], "stderr": "", "output": {"path": "", "dataType": "str"}}
    assert as_text == ran and as_list == ran, (as_text, as_list)
    assert len(inputs) == 2 and inputs[1] == inputs[0], inputs
    assert list(inputs[1]) == read


@pytest.mark.parametrize("bundle", list(BUNDLES))
def test_in_process_a_bundle_sent_as_a_list_is_read_without_parsing_text(bundle, store, parsed, monkeypatch):
    """``/exec`` in process (``execute_code``): the text of the list is
    parsed, the list is not, and the node's input is the same from both."""
    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)
    value, read = BUNDLES[bundle]()
    code = textwrap.indent("return json.dumps(input_0, sort_keys=True)\n", "    ")

    as_text = _post("/exec", code, PYTHON_NODE, str(value))
    assert parsed == [str(value)], "the text of the list was not parsed"
    as_list = _post("/exec", code, PYTHON_NODE, value)

    assert parsed == [str(value)], "the list was parsed as text"
    assert (as_text["stderr"], as_list["stderr"]) == ("", "")
    assert _output(as_list) == _output(as_text) == _exact(read)


@pytest.mark.parametrize("bundle", list(BUNDLES))
def test_javascript_reads_a_bundle_sent_as_a_list_without_parsing_text(bundle, store, parsed):
    """``/execJs`` (``execute_js_code``): the text of the list is parsed, the
    list is not, an empty one included, and the node's input is the same from
    both."""
    value, read = BUNDLES[bundle]()
    code = "return input_0;"

    as_text = _post("/execJs", code, JS_NODE, str(value))
    assert parsed == [str(value)], "the text of the list was not parsed"
    as_list = _post("/execJs", code, JS_NODE, value)

    assert parsed == [str(value)], "the list was parsed as text"
    assert (as_text["stderr"], as_list["stderr"]) == ("", "")
    assert _exact(_output(as_list)) == _exact(_output(as_text)) == _exact(read)
