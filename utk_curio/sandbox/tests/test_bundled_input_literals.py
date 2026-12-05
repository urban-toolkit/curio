"""A node's bundled input is read as a literal, never as an expression.

A node with several inputs gets them as one bundled input (``dataType:
'outputs'``): the list of their references and inline values, which reaches
the sandbox as text, ``str()`` of that list. The isolated parent
(``runner._parse_outputs_refs``), the in-process worker (``execute_code``) and
the JavaScript path (``/execJs``) read that text as the Python literal it is.
Text that is not a literal is refused: the node fails with one clear message,
and nothing the text holds is read.

Each test first sends attribute access on a number, ``[(1).real]``, which an
expression would read as ``[1]``. It then sends a normal list on the same
path, which must read as it always has: references as a dict and as a bare id,
an inline envelope, nested dicts and lists, numbers, None, True and False.

Nothing this change adds is imported here, so a checkout without it fails each
test on its own: the message is written out below.
"""
from __future__ import annotations

import json
import textwrap

import pytest

SESSION = "a-bundled-input-session"
PYTHON_NODE = "curio.builtin/python-computation"
JS_NODE = "curio.builtin/js-computation"

#: Attribute access on a number: ``[1]``, read as an expression.
EXPRESSION = "[(1).real]"

#: What a node whose bundled input is not a literal fails with, on every path.
REFUSED = (
    "This node's input could not be loaded: the text of its bundled input is "
    "not a Python literal, so it was not read."
)

#: The output of a run that stored none.
NO_OUTPUT = {"path": "", "dataType": "str"}

#: The data of the inline envelope in :func:`_bundle`, and a plain dict.
ENVELOPE_DATA = {"name": "roads", "sizes": [1, -2.5, None, True, False], "nested": {"k": [[1], []]}}
PLAIN = {"note": "it's \"quoted\", café", "list": [1, 2]}


def _bundle(first, second):
    """A bundled input holding each kind of value one holds: a reference as a
    dict (*first*) and as a bare id (*second*), an inline envelope, a dict
    nesting lists and dicts, numbers, None, True and False."""
    return [
        {"path": first, "dataType": "str"},
        second,
        {"dataType": "dict", "data": ENVELOPE_DATA},
        PLAIN,
        7, -3.25, None, True, False,
    ]


def _read_as(first, second):
    """What a node reads of :func:`_bundle` whose references hold *first* and
    *second*."""
    return [first, second, ENVELOPE_DATA, PLAIN, 7, -3.25, None, True, False]


def _stored(value):
    """*value* stored as an upstream node's output, under the runs' session."""
    from utk_curio.sandbox.util.parsers import save_to_duckdb

    return save_to_duckdb(value, node_id="an-upstream-node", session_id=SESSION)


def _post(route, code, node_type, file_path):
    """What *route* answers for a run of *code* whose one input circle gets
    the bundled input *file_path*, sent as the backend sends it."""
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
def elements_read(monkeypatch):
    """Each element of a bundled input the worker reads, in order."""
    from utk_curio.sandbox.app import worker

    read = []
    resolve = worker._resolve_outputs_elem

    def recorded(elem, **kwargs):
        read.append(elem)
        return resolve(elem, **kwargs)

    monkeypatch.setattr(worker, "_resolve_outputs_elem", recorded)
    return read


def test_the_isolated_parent_refuses_what_is_not_a_literal_and_reads_a_list_as_before():
    """``runner._parse_outputs_refs``: attribute access on a number, a sum
    and a list that is never closed are each refused with the message. A
    normal list then reads as the literal it is."""
    from utk_curio.sandbox.isolation import runner

    for text in (EXPRESSION, "[1 + 1]", "[(1).real"):
        with pytest.raises(ValueError) as refused:
            runner._parse_outputs_refs(text)
        assert str(refused.value) == REFUSED, text

    bundle = _bundle("1787698132616_820e772c", "1787698132617_0a1b2c3d")
    assert runner._parse_outputs_refs(str(bundle)) == bundle


def test_an_isolated_run_refuses_what_is_not_a_literal_and_stages_a_list_as_before(store, monkeypatch):
    """``/exec`` under isolation, its zygote a fake that keeps what it is
    handed: text that is not a literal is staged for no child and starts
    none, and the node fails with the message alone. A list of references,
    sent as the backend sends it, is then staged as it always was, and its
    child starts."""
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.isolation import runner, supervisor
    from utk_curio.sandbox.util import staging

    handed, staged = [], []

    class Zygote:
        """The zygote's half of an isolated run: keeps the request it is handed."""

        def __init__(self, socket_path):
            self.socket_path = socket_path

        def run(self, request, wall_timeout=None):
            handed.append(request)
            return 0, None, False

    stage = staging.stage_outputs_list

    def recorded(refs, *args, **kwargs):
        staged.append(refs)
        return stage(refs, *args, **kwargs)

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
    monkeypatch.setattr(staging, "stage_outputs_list", recorded)
    code = textwrap.indent("return input_0\n", "    ")

    refused = _post("/exec", code, PYTHON_NODE, EXPRESSION)

    assert staged == [], "the isolated parent staged a value read out of text that is not a literal"
    assert handed == [], "a child started on text that is not a literal"
    assert refused == {"stdout": [], "stderr": REFUSED, "output": NO_OUTPUT}

    refs = [{"path": _stored("a"), "dataType": "str"}, _stored(5)]
    ran = _post("/exec", code, PYTHON_NODE, refs)

    assert ran["stdout"] == ["the child ran"], ran
    assert staged == [refs]
    assert len(handed) == 1


def test_in_process_what_is_not_a_literal_is_refused_and_a_list_reads_as_before(store, elements_read):
    """``execute_code``: text that is not a literal reaches no element read,
    the node's code never runs, and the node fails with the message alone. A
    normal list then reads as it always has."""
    from utk_curio.sandbox.app.worker import execute_code
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    code = textwrap.indent('print("the node ran")\nreturn json.dumps(input_0)\n', "    ")

    refused = execute_code(code, EXPRESSION, PYTHON_NODE, "outputs", session_id=SESSION,
                           save_dataset=False, input_slots=[0])

    assert elements_read == [], "the worker read a value out of text that is not a literal"
    assert refused == {"stdout": [], "stderr": REFUSED, "output": NO_OUTPUT}

    bundle = _bundle(_stored("a"), _stored(5))
    result = execute_code(code, str(bundle), PYTHON_NODE, "outputs", session_id=SESSION,
                          save_dataset=False, input_slots=[0])

    assert result["stderr"] == "", result["stderr"]
    assert result["stdout"] == ["the node ran"]
    assert elements_read == bundle
    assert json.loads(load_from_duckdb(result["output"]["path"], session_id=SESSION)) == _read_as("a", 5)


def test_javascript_what_is_not_a_literal_is_refused_and_a_list_reads_as_before(store, elements_read):
    """``/execJs``: text that is not a literal reaches no element read, Node
    never runs the node's code, and the node fails with the message alone. A
    normal list, sent as the backend sends it, then reads as it always has."""
    from utk_curio.sandbox.util.parsers import load_from_duckdb

    code = 'console.log("the node ran");\nreturn input_0;'

    refused = _post("/execJs", code, JS_NODE, EXPRESSION)

    assert elements_read == [], "the worker read a value out of text that is not a literal"
    assert refused == {"stdout": [], "stderr": REFUSED, "output": NO_OUTPUT}

    bundle = _bundle(_stored("a"), _stored(5))
    result = _post("/execJs", code, JS_NODE, bundle)

    assert result["stderr"] == "", result["stderr"]
    assert elements_read == bundle
    assert load_from_duckdb(result["output"]["path"], session_id=SESSION) == _read_as("a", 5)
