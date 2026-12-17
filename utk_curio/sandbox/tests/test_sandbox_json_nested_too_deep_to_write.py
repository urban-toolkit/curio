"""A list or dict nested too deep to write as JSON fails its node in words.

Every list or dict a node hands on is written as JSON through one walk
(``codec._json_safe_value``), which goes about 1,000 levels deep (Python's
recursion limit), though Python's parser reads JSON about 10,000 levels
deep. A node whose value nests deeper fails with one sentence as the last
line of its error, which its outcome strip shows, and no output, not with
Python's ``RecursionError``: a Python node in process and in the isolated
child alike, and a JavaScript node whose result line Python parses, one in
another layout than its wrapper's.

The isolated child writes a list or dict with Python's writer of a file
(``json.dump``), which stops a level or two before the walk does: each value
the walk takes is written whole there, and each other one is refused in the
same words.
"""
from __future__ import annotations

import json
import sys

import pytest

#: Why a value nested too deep is not written.
WORDS = "the value is nested too deep to write as JSON"

#: The last line of the error of a node whose value nests too deep.
REFUSED = f"ValueError: {WORDS}"

#: How deep the nodes' values nest: well past the walk, well within the parser.
DEEP = 5_000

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


def _last_line(stderr: str) -> str:
    return [line for line in stderr.splitlines() if line.strip()][-1]


def _nested(depth: int) -> list:
    """A list nested *depth* levels deep, built by a loop."""
    value: list = []
    for _ in range(depth - 1):
        value = [value]
    return value


@pytest.fixture
def here(workspace, monkeypatch):
    """A store of the test's own, its nodes run in this process."""
    from utk_curio.sandbox.app import api

    monkeypatch.setenv("CURIO_ISOLATION", "off")
    monkeypatch.setattr(api, "_isolation_state", False)
    return workspace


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


def _python_in_process(scratch) -> tuple[bool, str]:
    return _route("/exec", PYTHON, "curio.builtin/python-computation")


def _python_in_the_isolated_child(scratch) -> tuple[bool, str]:
    import pandas as pd

    from utk_curio.sandbox.isolation import child

    result = child.run_node({
        "code": PYTHON, "node_type": "curio.builtin/python-computation", "data_type": "",
        "scratch_dir": str(scratch), "input": {"kind": "none"}, "dataset_paths": {},
        "session_imports": [], "limits": {},
    }, lambda: {"pd": pd})
    return bool(result["ok"]) or result["output"] is not None, result["stderr"]


def _javascript(scratch) -> tuple[bool, str]:
    return _route("/execJs", JAVASCRIPT, "curio.builtin/js-computation")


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


def test_the_isolated_child_writes_each_value_the_walk_takes_and_refuses_the_others_in_words(scratch):
    """From half the recursion limit to past it, a list the isolated child
    writes (``child.serialize_output``) is written whole, or refused in the
    walk's words: never Python's own error, where its writer of a file stops
    before the walk does."""
    from utk_curio.sandbox.isolation import child

    limit = sys.getrecursionlimit()
    written = refused = 0
    for depth in range(limit // 2, limit + 10):
        try:
            described = child.serialize_output(_nested(depth), str(scratch))
        except ValueError as error:
            assert str(error) == WORDS, f"a list {depth} deep"
            refused += 1
            continue
        text = (scratch / "out.json").read_text(encoding="utf-8")
        whole = described == {"kind": "list", "file": "out.json"} and text == "[" * depth + "]" * depth
        assert whole, f"a list {depth} deep is not written whole"
        written += 1

    assert written and refused, (written, refused)
