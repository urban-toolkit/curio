"""A call of a tool a node package defines for Curio's agents: the route ``/tool``.

Each call here is of a function of a module this file writes, as a package
ships one, and most are made twice: in this process, as a sandbox whose
isolation is off makes them, and in a process of their own.

- **What the function is handed**: a node's output as a node below it gets it,
  and a layer of lines with the edits its Map Editor holds, whose ids and
  names it finds the lines by.
- **What it answers**: the rows numbered, in pages and by kind, and their
  places for a selection (``util/tool_answers.py``).
- **A function that fails**: it raises, ends its process, prints, runs too
  long, uses too much memory, answers too much or what is no answer, or writes
  its result itself.
- **Where a call runs**: beside every node run and read, a hosted guest's
  beside the accounts', with a read's memory and a node run's time, as the
  account it is made for, and leaving this process as it found it.
"""
from __future__ import annotations

import json
import os
import textwrap

import pytest

from .conftest import _raster
from .test_isolation_accounts import CANARY, _cached_object, _sandbox_of, two_accounts  # noqa: F401 - a fixture
from .test_networks import CHIP, _editor, _line, _pieces, _shape, _stored, _streets, _table

MODULE = '''\
"""Functions of a package's tools, each of them odd in a way of its own."""
import json
import os
import signal
import sys
import time


def described(value):
    """What kind of thing *value* is, and what it holds."""
    kind = type(value).__name__
    if hasattr(value, "columns"):
        return {"type": kind, "columns": [str(name) for name in value.columns], "crs": str(getattr(value, "crs", None)),
                "rows": [[str(cell) for cell in row] for row in value.itertuples(index=False)]}
    if hasattr(value, "read"):
        return {"type": "raster", "cells": value.read(1).tolist(), "crs": str(value.crs)}
    if isinstance(value, (list, tuple)):
        return {"type": kind, "items": [described(one) for one in value]}
    return {"type": kind, "value": repr(value)}


def told(value):
    return {"summary": "Told.", "facts": {"value": described(value)}}


def seen(lines, **asked):
    table = lines.table
    return {"summary": "Seen.", "facts": {
        "columns": [str(name) for name in table.columns], "crs": table.crs.to_string(), "index": table.index.tolist(),
        "lengths": [round(length, 1) for length in table.to_crs("EPSG:32616").length], "named by": lines.key,
        "ids": lines.ids, "names": lines.names, "map": lines.node, "of": lines.editor, "asked": asked,
        "found": [lines.find(one) for one in ("s2", 12, "12", 12.0, "none")], "cut": lines.cut("a word " * 40, 20)}}


def counted(value, rows=0, long=0, once=0):
    """*rows* rows, the odd ones ``odd``, and what each tells, which fails past
    the *once*-th."""
    def tell(number):
        if once and number > once:
            raise RuntimeError("asked of a row the answer does not list")
        return {"at": number, "text": "x" * long}
    return {"summary": f"{rows} rows.", "rows": [
        {"kind": "odd" if n % 2 else "even", "places": [n % 4], "tell": lambda n=n: tell(n)} for n in range(1, rows + 1)]}


def picks(lines):
    """A row for each line, by its place in the table it is handed."""
    return {"summary": "Picked.", "rows": [{"kind": "odd" if n % 2 else "even", "places": [n]} for n in range(len(lines.ids))]}


def returns(value, text):
    """What the Python *text* says."""
    return eval(text, {"nan": float("nan"), "deep": deep, "value": value})


def deep(levels=5000):
    held = []
    for _ in range(levels):
        held = [held]
    return held


def does(value, code):
    """Runs *code*, then answers."""
    exec(code, {"os": os, "sys": sys, "time": time, "signal": signal, "value": value})
    return {"summary": "Done."}


def writes(value, text=None, link=None, pipe=False):
    """Leaves *text*, a link to the file *link* or a pipe as this process's
    result, and ends it."""
    result = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "result.json")
    if link:
        os.symlink(link, result)
    elif pipe:
        os.mkfifo(result)
    else:
        with open(result, "w", encoding="utf-8") as handle:
            handle.write(text)
    os._exit(0)


def runs_as(value, libraries, files):
    """Whom this process runs as, which of *libraries* it imports and which of
    *files* it reads."""
    import importlib

    def answers(ask, one):
        try:
            return bool(ask(one))
        except (ImportError, OSError):
            return False
    return {"summary": "Run.", "facts": {
        "uid": os.getuid(), "groups": sorted(os.getgroups()),
        "libraries": [name for name in libraries if answers(importlib.import_module, name)],
        "files": [at for at, name in enumerate(files) if answers(lambda one: open(one).read(), name)]}}
'''

#: What the rows of the module's functions are called, and their kinds.
ROWS = {"name": "found", "kinds": ["odd", "even"]}
#: What a map draws from the one table of its input.
MAP = {"oneTable": [True], "editor": None, "layers": [CHIP]}


@pytest.fixture(params=["here", "in_a_child"])
def folder(request, monkeypatch):
    """The folder of a sandbox whose isolation is off, and of one that makes
    each call in a process of its own."""
    if request.param == "in_a_child":
        return request.getfixturevalue("read_children").folder
    from utk_curio.sandbox.app import api
    from utk_curio.sandbox.app.worker import _worker_init

    monkeypatch.setattr(api, "_isolation_state", False)
    _worker_init()
    return request.getfixturevalue("workspace")


def _modules(folder, text=MODULE, name="odd_tools"):
    """The module *name* of a package, as the backend names one to the sandbox."""
    sources = folder / "package" / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    (sources / f"{name}.py").write_text(text, encoding="utf-8")
    return {"root": str(sources), "names": [name]}


def _call(folder, name, function, *, takes="output", rows=None, client=None, tool=None, modules=None, **body):
    """What ``/tool`` answers a call of *function* on the stored output *name*."""
    from utk_curio.sandbox.app import app

    call = {"module": "odd_tools", "function": function, "takes": takes, "rows": rows, "taken": ["summary", "layer"],
            **({"map": MAP, "node": "Map", "editor": None} if takes == "lines" else {}), **(tool or {})}
    with (client or app.test_client()).post("/tool", json={
        "file_path": name, "dataType": "", "input_slots": [0], "session_id": "mine", "tool": call,
        "package_modules": _modules(folder) if modules is None else modules, **body,
    }) as response:
        assert response.status_code == 200
        return json.loads(response.get_data(as_text=True))


def _answer(*args, **kwargs):
    reply = _call(*args, **kwargs)
    assert "answer" in reply, reply
    return reply["answer"]


def _refusal(*args, **kwargs) -> tuple:
    """``(status, code, meta)`` of the call's refusal."""
    reply = _call(*args, **kwargs)
    assert "refused" in reply, reply
    return reply["refused"]["status"], reply["refused"]["code"], reply["refused"]["meta"]


# ── what the function is handed ──────────────────────────────────────────────

def _frame(columns):
    import pandas as pd

    return pd.DataFrame(columns)


OUTPUTS = {
    "a table": lambda folder: _frame({"name": ["oak", "ash"], "height": [12.5, 9.0]}),
    "a geo table": lambda folder: _table(_streets()[:2]),
    "a list": lambda folder: [1, "two", None],
    "a dict": lambda folder: {"a": {"b": 3}},
    "a number": lambda folder: 4.5,
    "a text": lambda folder: "oak",
    "several values": lambda folder: (3, _frame({"n": [1]}), "x"),
    "a raster": lambda folder: _raster(folder, "dem.tif", 4),
    "a layer an Autark node hands on": lambda folder: {
        "dataType": "geodataframe", "layerName": "roads", "data": json.loads(_table(_streets()[:1]).to_json())},
}


@pytest.mark.parametrize("kind", OUTPUTS)
def test_a_tool_on_an_output_is_handed_what_a_node_below_gets(folder, kind):
    """The same Python describes both: a node's ``input_0``, in its run, and
    the function's first argument."""
    from utk_curio.sandbox.app import app

    value = OUTPUTS[kind](folder)
    name = _stored(value)
    if hasattr(value, "close"):
        value.close()
    code = "import json\nfrom odd_tools import described\nprint(json.dumps(described(input_0)))\nreturn 1\n"
    with app.test_client().post("/exec", json={
        "code": textwrap.indent(code, "    "), "file_path": name, "nodeType": "test.tools/node", "dataType": "",
        "input_slots": [0], "session_id": "mine", "package_modules": _modules(folder),
    }) as response:
        ran = json.loads(response.get_data(as_text=True))
    assert ran["stderr"] == "", ran["stderr"]

    assert _answer(folder, name, "told")["facts"]["value"] == json.loads(ran["stdout"][0])


def test_a_tool_on_lines_is_handed_the_lines_with_the_edits_the_map_editor_holds(folder):
    """A row a line that has a length, every column, the ids and the names
    they are found by, an id's text among them; and the answer says which layer
    was read, by which key, with how many edits."""
    lines = [*_streets(), _line((5, 5), (5, 5)), _line((0, 300), (30, 300))]
    table = _table(lines, ids=["s0", "s1", "s2", "s3", "point", 12], width=[1, 2, 3, 4, 5, 6])
    editor = _editor(
        {"op": "remove", "ids": ["s1"]}, {"op": "remove", "ids": ["s0"], "enabled": False},
        {"op": "add", "id": "new-1", "geometry": _shape(_line((0, 400), (10, 400))), "values": {"width": 9}, "crs": "EPSG:4326"},
    )

    reply = _call(folder, _stored(table), "seen", takes="lines",
                  tool={"map": {**MAP, "editor": editor}, "editor": "Edits", "parameters": {"tolerance": 3, "kinds": ["a"]}})

    ids = ["s0", "s2", "s3", 12, "new-1"]
    assert reply["read"] == {"layer": "input_0", "key": "segment_id", "edits": 2, "editsUnmatched": 0, "sharedIds": 0}
    assert reply["answer"] == {"summary": "Seen.", "facts": {
        "columns": ["segment_id", "note", "width", "geometry"], "crs": "EPSG:4326", "index": [0, 1, 2, 3, 4],
        "lengths": [200.0, 200.0, 100.0, 30.0, 10.0], "named by": "segment_id", "ids": ids,
        "names": ["s0", "s2", "s3", "12", "new-1"], "map": "Map", "of": "Edits",
        "asked": {"tolerance": 3, "kinds": ["a"]}, "found": [[1], [3], [3], [3], []], "cut": "a word a word a …"}}


@pytest.mark.parametrize("tool, code, meta", [
    ({"layer": "Roads"}, "no-layer", {"layer": "Roads", "layers": ["Sidewalks"]}),
    ({"key": "note"}, "key-shared", {"key": "note", "columns": ["segment_id"], "more": 0, "count": 4, "lines": 4}),
    ({"map": {**MAP, "layers": [{"table": "other"}]}}, "no-lines", None),
])
def test_a_layer_the_call_cannot_mean_is_refused_before_the_package_is_imported(folder, tool, code, meta):
    """In the words of every call that names a layer of lines, whatever the
    package's module does."""
    modules = _modules(folder, "raise SystemExit('imported')\n")

    assert _refusal(folder, _stored(_table()), "seen", takes="lines", tool=tool, modules=modules)[1:] == (code, meta)


def test_lines_past_the_most_a_call_takes_are_refused_with_their_count(folder, monkeypatch):
    from utk_curio.sandbox.util import map_layers

    many = _table([_line((k, 0), (k, 1)) for k in range(map_layers.MOST_LINES + 1)])

    assert _refusal(folder, _stored(many), "seen", takes="lines") == (422, "too-large", {
        "lines": 10_001, "corners": 20_002, "mostLines": 10_000, "mostCorners": 185_000})


def test_an_output_that_is_not_there_is_refused(folder):
    assert _refusal(folder, "1700000000000_9e0d0b1f", "told")[:2] == (404, "not-found")


def test_a_saved_output_is_read_as_its_file_says(folder):
    name, saved = "1700000000000_9e0d0b1f", folder / "saved.parquet"
    _table().to_parquet(saved)

    reply = _call(folder, name, "seen", takes="lines", saved_paths={name: {"path": str(saved), "dataType": "dict"}})

    assert reply["answer"]["facts"]["ids"] == ["s0", "s1", "s2", "s3"], reply


# ── what it answers ──────────────────────────────────────────────────────────

def test_rows_are_numbered_over_all_of_them_and_listed_a_page_at_a_time(folder):
    """A hundred of them, or as many as 28,000 characters hold; the next
    answer goes on from the number this one gives. What a row tells is asked
    for the rows an answer lists alone."""
    name = _stored(_table())

    def asked(rows, **tool):
        answer = _answer(folder, name, "counted", rows=ROWS, tool=tool)
        return [row["n"] for row in answer["rows"]], answer["next"], answer["rows"]

    first, further, rows = asked(250, parameters={"rows": 250, "once": 100})
    assert (first, further) == (list(range(1, 101)), 101)
    assert rows[:2] == [{"n": 1, "kind": "odd", "at": 1, "text": ""}, {"n": 2, "kind": "even", "at": 2, "text": ""}]
    assert asked(250, parameters={"rows": 250}, **{"from": 201})[:2] == (list(range(201, 251)), None)
    assert asked(250, parameters={"rows": 250}, kind="even")[:2] == (list(range(2, 201, 2)), 202)
    assert asked(250, parameters={"rows": 250}, **{"from": 251})[:2] == ([], None)
    listed, further, rows = asked(30, parameters={"rows": 30, "long": 1_000})
    assert (listed, further) == (list(range(1, 27)), 27)
    assert 27_000 < len(json.dumps(rows)) < 28_000


def test_a_selections_rows_are_their_places_in_the_table_the_function_was_handed(folder):
    """A line of no length before them is none of its rows: what they are in
    the layer, the ask ``rows`` tells (``test_line_edits.py``)."""
    lines = [_line((0, 0), (0, 0)), *_streets()]
    name = _stored(_table(lines))

    def picked(kinds):
        answer = _answer(folder, name, "picks", takes="lines", rows=ROWS, tool={"picks": kinds})
        return answer["places"], answer["picked"], "rows" in answer

    assert picked([]) == ([0, 1, 2, 3], 4, False)
    assert picked(["odd"]) == ([1, 3], 2, False)
    assert picked(["even", "odd"]) == ([0, 1, 2, 3], 4, False)


ANSWER = "{'summary': 'S', %s}"
CARD = "'card': {'title': 'T', 'rows': [%s]}"


@pytest.mark.parametrize("returned, answer", [
    ("{'summary': ' S '}", {"summary": "S", "facts": {}}),
    (ANSWER % "'facts': {'x': nan, 'y': (1, 2)}, 'later': 'L'",
     {"summary": "S", "facts": {"x": None, "y": [1, 2]}, "later": "L"}),
    ("{'summary': 'half \\ud83d'}", {"summary": "half \ufffd", "facts": {}}),
    (ANSWER % (CARD % "{'name': 'n', 'text': 't', 'value': 3}, {'name': 'm', 'value': '2 h 30 min'}"),
     {"summary": "S", "facts": {}, "card": {"title": "T", "rows": [
         {"name": "n", "text": "t", "value": 3}, {"name": "m", "value": "2 h 30 min"}]}}),
    ("{'refused': 'No such widget.', 'parameters': True}", {"refused": "No such widget.", "parameters": True}),
    ("{'refused': 'Not now.'}", {"refused": "Not now.", "parameters": False}),
    ("{'summary': 'S', 'facts': {'n': __import__('numpy').int64(3), 'all': __import__('numpy').arange(2)}}",
     {"summary": "S", "facts": {"n": 3, "all": [0, 1]}}),
], ids=["a-summary", "facts-and-a-line", "half-a-character", "a-card", "a-refusal-of-its-parameters", "a-refusal", "numpy"])
def test_an_answer_is_what_the_function_returned_as_json(folder, returned, answer):
    assert _answer(folder, _stored(1), "returns", tool={"parameters": {"text": returned}}) == answer


@pytest.mark.parametrize("returned, why", [
    ("None", "its type is NoneType, not dict"),
    ("[1]", "its type is list, not dict"),
    ("{}", "its summary is no text"),
    ("{'summary': ''}", "its summary is no text"),
    ("{'summary': 'x' * 2001}", "its summary takes 2,001 characters, more than 2,000"),
    (ANSWER % "'fact': 1", "it holds fact, where it may hold summary, facts, rows, later, card"),
    (ANSWER % "'facts': {'x': {1, 2}}", "it holds a value of the type set, which JSON has none for"),
    (ANSWER % "'facts': {1: 2}", "it holds a name of the type int, not a text"),
    (ANSWER % "'facts': {'x': deep()}", "it is nested too deep"),
    (ANSWER % "'facts': {'layer': 1}", "its facts hold layer, which Curio's own answer says"),
    (ANSWER % "'facts': {'x': 'y' * 30_000}", "its facts take 30,009 characters, more than the 28,000 of an answer"),
    (ANSWER % "'rows': []", "it lists rows, which the tool's manifest does not name"),
    (ANSWER % "'later': 'x' * 501", "what a later turn reads of it takes 501 characters, more than 500"),
    (ANSWER % "'card': {'rows': []}", "its card's title is no text"),
    (ANSWER % (CARD % "{'name': 'n', 'value': True}"), "the value of row 1 of its card is neither a number nor a text"),
    (ANSWER % (CARD % ("{'name': 'n', 'value': 1}, " * 9)), "its card's rows are no list of at most 8"),
    (ANSWER % (CARD % "{'name': 'n', 'value': 1, 'html': '<b>'}"), "row 1 of its card holds html, where it may hold name, text, value"),
    ("{'refused': ''}", "why it refused is no text"),
])
def test_what_is_no_answer_is_refused_and_told(folder, returned, why):
    """Nothing of it is answered, whether the process that ran the function
    tells or the server does."""
    refused = _refusal(folder, _stored(1), "returns", tool={"parameters": {"text": returned}})

    assert refused == (422, "tool-answer", {"why": why})


@pytest.mark.parametrize("rows, why", [
    ("3", "the type of its rows is int, not list"),
    ("[3]", "the type of row 1 is int, not dict"),
    ("[{'kind': 'odd', 'place': []}]", "row 1 holds place, where it may hold kind, places, tell"),
    ("[{'kind': 'red'}]", "the kind of row 1 is 'red', none of odd, even"),
    ("[{'kind': 'odd', 'tell': 3}]", "the type of what row 1 tells is int, not dict"),
    ("[{'kind': 'odd', 'tell': {'n': 3}}]", "what row 1 tells holds n, which Curio gives a row itself"),
    ("[{'kind': 'odd', 'places': [4]}]", "the places of row 1 are no rows of the table it was handed"),
    ("[{'kind': 'odd', 'places': [-1]}]", "the places of row 1 are no rows of the table it was handed"),
    ("[{'kind': 'odd', 'tell': {'x': 'y' * 30_000}}]",
     "its facts and its rows take 30,036 characters, more than the 28,000 of an answer"),
])
def test_rows_that_are_none_are_refused_and_told(folder, rows, why):
    refused = _refusal(folder, _stored(_table()), "returns", takes="lines", rows=ROWS,
                       tool={"parameters": {"text": ANSWER % f"'rows': {rows}"}})

    assert refused == (422, "tool-answer", {"why": why})


def test_facts_and_rows_take_no_more_together_than_an_answer_holds(folder):
    """As many rows as the facts leave room for, and the first of them always:
    one there is no room for is refused, since the agent would read half of it."""
    def asked(long) -> dict:
        text = ANSWER % f"'facts': {{'x': 'y' * 20_000}}, 'rows': [{{'kind': 'odd', 'tell': {{'z': 'z' * {long}}}}}] * 3"
        return _call(folder, _stored(_table()), "returns", takes="lines", rows=ROWS, tool={"parameters": {"text": text}})

    answer = asked(3_000)["answer"]
    assert ([row["n"] for row in answer["rows"]], answer["next"]) == ([1, 2], 3)
    assert asked(9_000)["refused"]["meta"] == {
        "why": "its facts and its rows take 29,043 characters, more than the 28,000 of an answer"}


# ── a function that fails ────────────────────────────────────────────────────

LINE = next(number for number, line in enumerate(MODULE.splitlines(), start=1) if line.strip().startswith("exec("))


@pytest.mark.parametrize("code, why", [
    ("{}['height']", f"KeyError in odd_tools.py, line {LINE}: 'height'"),
    ("sys.exit(3)", f"SystemExit in odd_tools.py, line {LINE}: 3"),
    ("raise ValueError(sys.modules['odd_tools'].__file__)", f"ValueError in odd_tools.py, line {LINE}: package_modules/odd_tools.py"),
])
def test_a_function_that_raises_refuses_its_call_in_the_errors_words(folder, code, why):
    """With the line of the package's module it came through, and no folder of
    the call's."""
    assert _refusal(folder, _stored(1), "does", tool={"parameters": {"code": code}}) == (422, "tool-raised", {"why": why})


def test_a_long_error_is_cut_where_white_space_stands(folder):
    """At 500 characters at most, with the mark of the cut."""
    _status, _code, meta = _refusal(
        folder, _stored(1), "does", tool={"parameters": {"code": "raise RuntimeError('word ' * 200)"}})

    assert meta["why"].endswith("word word …") and 490 < len(meta["why"]) <= 500


def test_a_function_that_runs_out_of_memory_says_so(folder):
    assert _refusal(folder, _stored(1), "does", tool={"parameters": {"code": "raise MemoryError()"}})[:2] == (422, "tool-memory")


@pytest.mark.parametrize("text, function, said", [
    ("def told(value:\n", "told", "SyntaxError"),
    ("import no_such_library\n", "told", "ModuleNotFoundError in odd_tools.py, line 1: No module named 'no_such_library'"),
    ("x = 1\n", "told", "AttributeError: module 'odd_tools' has no attribute 'told'"),
])
def test_a_module_that_does_not_import_refuses_its_call(folder, text, function, said):
    _status, code, meta = _refusal(folder, _stored(1), function, modules=_modules(folder, text))

    assert code == "tool-raised" and meta["why"].startswith(said), meta


def test_what_a_function_prints_is_in_no_answer_and_no_log(folder, capfd):
    code = "print('OAK' * 3); print('ASH' * 3, file=sys.stderr)"

    reply = _call(folder, _stored(1), "does", tool={"parameters": {"code": code}})

    assert reply == {"answer": {"summary": "Done.", "facts": {}}, "read": {}}
    out, err = capfd.readouterr()
    assert "OAKOAK" not in out + err and "ASHASH" not in out + err


def test_an_answer_past_the_most_a_call_writes_is_refused(folder):
    returned = ANSWER % "'facts': {'x': 'y' * (3 << 20)}"

    assert _refusal(folder, _stored(1), "returns", tool={"parameters": {"text": returned}}) == (
        422, "tool-too-much", {"megabytes": 2})


@pytest.mark.parametrize("code, refused, reason", [
    ("time.sleep(30)", "tool-time", "timeout"),
    ("held = [bytearray(1 << 24) for _ in range(64)]", "tool-memory", None),
    ("os._exit(7)", "tool-ended", "exit"),
    ("os.kill(os.getpid(), signal.SIGUSR2)", "tool-ended", "signal"),
])
def test_a_call_whose_process_ends_says_why(read_children, monkeypatch, code, refused, reason):
    """Past a node run's time, past its memory budget, or ended by its own
    code. The monitor counts it as any child's death."""
    from utk_curio.sandbox import metrics
    from utk_curio.sandbox.isolation import runner

    deaths = []
    monkeypatch.setattr(metrics, "record_child_death", lambda reason, **more: deaths.append((reason, more["context"])))
    monkeypatch.setattr(runner, "READ_MEMORY_MB", 128)
    read_children.config.wall_timeout = 2 if refused == "tool-time" else 60

    status, told, meta = _refusal(read_children.folder, _stored(1), "does", tool={"parameters": {"code": code}})

    assert (status, told) == (422, refused)
    if reason is not None:
        assert meta == {"seconds": read_children.config.wall_timeout, "megabytes": 128}
        assert deaths == [(reason, {"tool": "odd_tools:does"})]


@pytest.mark.parametrize("written, code", [
    ({"text": "\u0080\u0004K\u0001."}, "tool-answer"),
    ({"text": "[1]"}, "tool-answer"),
    ({"text": "{\"ok\": true, \"answer\": " + "[" * 200_000}, "tool-answer"),
    ({"text": "{\"ok\": true, \"answer\": {\"summary\": \"S\", \"facts\": {\"x\": " + "9" * 5_000 + "}}, \"read\": {}}"}, "tool-answer"),
    ({"text": "{\"ok\": true, \"answer\": {\"summary\": \"S\", \"rows\": [{\"n\": 2, \"kind\": \"odd\"}, {\"n\": 1, \"kind\": \"odd\"}]}}"},
     "tool-answer"),
    ({"text": "{\"ok\": true, \"answer\": {\"summary\": \"S\", \"rows\": [{\"n\": 1, \"kind\": \"red\"}]}}"}, "tool-answer"),
    ({"text": "{\"ok\": true, \"answer\": {\"summary\": \"S\", \"rows\": [], \"next\": -1}}"}, "tool-answer"),
    ({"text": "{\"ok\": false, \"refused\": {\"status\": 200, \"code\": \"x\", \"message\": \"m\"}}"}, "tool-answer"),
    ({"text": " " * (3 << 20)}, "tool-too-much"),
    ({"link": "elsewhere.json"}, "tool-ended"),
    ({"pipe": True}, "tool-ended"),
], ids=["no-text", "no-object", "nested", "a-long-number", "rows-out-of-order", "a-kind-of-its-own", "goes-on-from-none",
        "a-refusal-of-no-status", "too-much", "a-link", "a-pipe"])
def test_a_result_the_package_wrote_itself_is_checked_as_any(read_children, written, code):
    """The function runs in the process that writes the result, so the server
    takes nothing of it for granted."""
    (read_children.folder / "elsewhere.json").write_text('{"ok": true, "answer": {"summary": "S"}, "read": {}}', encoding="utf-8")
    if "link" in written:
        written = {"link": str(read_children.folder / written["link"])}

    refused = _refusal(read_children.folder, _stored(1), "writes", rows=ROWS, tool={"parameters": written})

    assert refused[1] == code, refused


def test_a_layer_the_result_does_not_name_is_no_answer(read_children):
    """What a tool on lines says it read is checked too."""
    text = '{"ok": true, "answer": {"summary": "S"}, "read": {"layer": "roads", "key": "id", "edits": "many"}}'

    assert _refusal(read_children.folder, _stored(_table()), "writes", takes="lines", tool={"parameters": {"text": text}}) == (
        422, "tool-answer", {"why": "it does not count the edits it read"})


# ── where a call runs ────────────────────────────────────────────────────────

def test_a_call_has_a_process_of_its_own_with_a_reads_memory_and_a_node_runs_time(read_children, monkeypatch):
    """What its process is handed, field for field: the call, the node's
    input, the package's modules, the account's folders and the limits."""
    from utk_curio.sandbox.isolation import runner, supervisor

    handed, run = [], supervisor.ZygoteClient.run
    monkeypatch.setattr(supervisor.ZygoteClient, "run", lambda self, request, **kwargs: (
        handed.append(request), run(self, request, **kwargs))[1])

    _answer(read_children.folder, _stored(1), "told", user_key="7", library_keys=["8"], files_of=["9"])

    (request,) = handed
    assert read_children.tools() == ["told"] and read_children.reads() == []
    assert set(request) == {
        "tool", "input", "data_type", "input_slots", "package_modules", "accounts", "scratch_dir", "work_dir",
        "overlay_dir", "limits", "wall_timeout"}
    assert request["limits"] == {**read_children.config.limits, "memory_mb": runner.READ_MEMORY_MB}
    assert request["wall_timeout"] == read_children.config.wall_timeout
    assert request["accounts"] == ["7", "8", "9"]
    assert request["package_modules"] == {"root": "package_modules", "names": ["odd_tools"]}
    shared = os.environ["CURIO_SHARED_DATA"]
    assert request["overlay_dir"] == [supervisor.user_overlay_dir(shared, key) for key in ("7", "8")]
    assert not os.path.exists(request["scratch_dir"]), "the call left its folder behind"


def test_a_call_waits_for_no_node_run_and_no_read(read_children):
    """With every place of a node run and of a read taken, and every place of
    a hosted guest's call, an account's call is answered; and a guest's, with
    every account's taken."""
    from utk_curio.common import exec_pool

    config, name = read_children.config, _stored(1)
    accounts, guests = exec_pool.tool_places(config.read_parallelism)
    others = [config.slot] * config.parallelism + [config.read_slot] * config.read_parallelism

    def answered(*, visitors, **body):
        taken = [each() for each in others] + [config.tool_place(visitors) for _ in range(guests if visitors else accounts)]
        for place in taken:
            place.__enter__()
        try:
            return _answer(read_children.folder, name, "told", **body)["summary"]
        finally:
            for place in reversed(taken):
                place.__exit__(None, None, None)

    assert answered(visitors=True, user_key="7") == "Told."
    assert answered(visitors=False, user_key="guest", visitor=True) == "Told."


def test_an_account_holds_one_place_at_a_time(read_children, monkeypatch):
    """Its second call waits for its first, while another account's is
    answered."""
    import threading

    from utk_curio.sandbox.isolation import supervisor

    entered, release, run = threading.Semaphore(0), threading.Event(), supervisor.ZygoteClient.run

    def held(self, request, **kwargs):
        if request["accounts"] == ["7"]:
            entered.release()
            release.wait(60)
        return run(self, request, **kwargs)

    monkeypatch.setattr(supervisor.ZygoteClient, "run", held)
    name, modules, answers = _stored(1), _modules(read_children.folder), {}

    def calls(which, user_key) -> None:
        answers[which] = _call(read_children.folder, name, "told", modules=modules, user_key=user_key)

    its = [threading.Thread(target=calls, args=(which, "7"), daemon=True) for which in ("first", "second")]
    another = threading.Thread(target=calls, args=("another", "8"), daemon=True)
    try:
        for thread in its:
            thread.start()
        assert entered.acquire(timeout=60), "no call of the account began"
        both = entered.acquire(timeout=2)
        another.start()
        another.join(timeout=30)
        answered = list(answers)
    finally:
        release.set()
        for thread in (*its, another):
            if thread.ident is not None:
                thread.join(timeout=60)

    assert not both, "two calls of one account ran at once"
    assert answered == ["another"], answers
    assert [answers[which]["answer"]["summary"] for which in ("first", "second", "another")] == ["Told."] * 3


@pytest.mark.parametrize("read_slots, places", [(1, (2, 1)), (4, (2, 1)), (8, (4, 2)), (32, (4, 2))])
def test_an_account_always_has_two_places_and_hosted_guests_one(read_slots, places):
    from utk_curio.common import exec_pool

    assert exec_pool.tool_places(read_slots) == places


def test_a_call_in_this_process_leaves_it_as_it_found_it(workspace, monkeypatch):
    """The next node's code finds the environment, the folder and the modules
    there were, whether the function returns or raises, and its own package's
    module of the same name."""
    import sys

    from utk_curio.sandbox.app import api

    monkeypatch.setattr(api, "_isolation_state", False)
    monkeypatch.setenv("CURIO_TEST_TOOL", "as it was")
    before = os.getcwd(), list(sys.path)
    for ending in ("", "; raise ValueError('late')"):
        code = f"os.environ['CURIO_TEST_TOOL'] = 'changed'; os.environ['CURIO_TEST_ADDED'] = '1'; os.chdir('/'){ending}"
        reply = _call(workspace, _stored(1), "does", tool={"parameters": {"code": code}})
        assert ("refused" in reply) == bool(ending), reply
        assert (os.environ["CURIO_TEST_TOOL"], os.environ.get("CURIO_TEST_ADDED")) == ("as it was", None)
        assert (os.getcwd(), list(sys.path)) == before and "odd_tools" not in sys.modules
    other = _modules(workspace, "def told(value):\n    return {'summary': 'Another.'}\n")
    assert _answer(workspace, _stored(1), "told", modules=other)["summary"] == "Another."


def test_a_call_runs_as_the_account_it_is_made_for(two_accounts, monkeypatch):  # noqa: F811 - the fixture
    """An editor's call runs as the editor, imports the editor's libraries and
    those of the dataflow's owner, and opens the files of the account whose
    run made what it reads. The owner's call runs as the owner, with the
    owner's libraries and files."""
    from utk_curio.sandbox.isolation import supervisor

    client = _sandbox_of(two_accounts, monkeypatch)
    files = [_cached_object(key) for key in ("41", "42", "43")]
    for key in ("41", "42", "43"):
        libraries = supervisor.prepare_user_overlay_dir(supervisor.user_overlay_dir(two_accounts.shared, key))
        with open(os.path.join(libraries, f"library_of_{key}.py"), "w", encoding="utf-8") as handle:
            handle.write("held = True\n")
        os.chmod(os.path.join(libraries, f"library_of_{key}.py"), 0o644)
    # As ``mktemp`` makes the folder, node code reads the package only as staged.
    name, modules = _stored(1), _modules(two_accounts.base)
    asked = {"parameters": {"libraries": ["library_of_41", "library_of_42", "library_of_43"], "files": files}}

    def ran(**body):
        facts = _answer(two_accounts.base, name, "runs_as", client=client, tool=asked, modules=modules, **body)["facts"]
        return facts["uid"], facts["groups"], facts["libraries"], facts["files"]

    group = two_accounts.execution.pw_gid
    assert open(files[0], encoding="utf-8").read() == CANARY
    assert ran(user_key="42", library_keys=["41"], files_of=["43"]) == (
        2_000_042, sorted([group, 2_000_041, 2_000_043]), ["library_of_41", "library_of_42"], [0, 1, 2])
    assert ran(user_key="41") == (2_000_041, [group], ["library_of_41"], [0])


def test_a_hosted_guests_call_runs_as_the_hosted_guests(two_accounts, monkeypatch):  # noqa: F811 - the fixture
    from utk_curio.sandbox.isolation import accounts

    client = _sandbox_of(two_accounts, monkeypatch)
    name, modules = _stored(1), _modules(two_accounts.base)

    def ran(**body):
        return _answer(two_accounts.base, name, "runs_as", client=client, modules=modules,
                       tool={"parameters": {"libraries": [], "files": []}}, **body)["facts"]["uid"]

    assert ran(user_key="guest", visitor=True) == accounts.VISITORS
    assert ran(user_key="guest") == accounts.BASE
    assert _refusal(two_accounts.base, name, "told", client=client, modules=modules)[:2] == (503, "runner-unavailable")


def test_a_sandbox_whose_runner_does_not_start_refuses_a_call(workspace, monkeypatch):
    from utk_curio.sandbox import reads
    from utk_curio.sandbox.app import api

    def no_runner():
        raise reads.ReadRefused(503, "runner-unavailable", api.RUNNER_UNAVAILABLE)

    monkeypatch.setattr(api, "_read_isolation", no_runner)

    assert _refusal(workspace, _stored(1), "told") == (503, "runner-unavailable", None)


@pytest.mark.parametrize("body", [{}, {"tool": {}}, {"file_path": "x"}, {"file_path": "x", "tool": {"module": "m"}}, []])
def test_a_request_that_names_no_call_is_refused(workspace, body):
    from utk_curio.sandbox.app import app

    with app.test_client().post("/tool", json=body) as response:
        assert response.status_code == 400


def test_lines_of_several_pieces_are_one_row_each(folder):
    table = _table([_pieces([(0, 0), (10, 0)], [(20, 0), (30, 0)]), _line((0, 50), (40, 50))])

    facts = _answer(folder, _stored(table), "seen", takes="lines")["facts"]

    assert (facts["ids"], facts["lengths"]) == (["s0", "s1"], [20.0, 40.0])
