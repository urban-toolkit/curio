"""The one place that keeps an artifact in the store.

Every output the sandbox keeps in its store is kept by ``parsers.ArtifactKeep``
alone: the file the store writes or moves into its artifacts folder for it,
when it has one, and its rows, each with a kept table's reader tag in the
one statement that adds it, in one transaction, so a keep that fails at any
step leaves nothing of the output. The scan here keeps it so. Each write of
the artifacts table in a string of a module of the package, its tests left
out (an ``INSERT`` into it or an ``UPDATE`` of it), each naming of the
artifacts folder in a path, and each naming of a file in it for a write (a
call of the functions that name one or make its folder, or a use of the one
that hands the folder to a write) is made in the keep, or in a function
:data:`ELSEWHERE` lists, as many times as it lists, with why it may. A
function it lists that is gone, or holds another count, fails the scan, as
does a write in a function it does not list. A docstring is no write, nor is
a route named after the folder. The scan reads code as it is written: a
statement or a path built of pieces it does not see is no write it finds.

What a run of an account's dataflow makes, the keep puts in a folder of that
account instead, through ``util/results.py``, the one module that writes there.
So each naming of such a folder, and each call of the functions that make one,
add to it, copy one or give a file a second name in one, is made in that module,
in the keep, or in a function :data:`ELSEWHERE` lists. What the folders hold is
``test_results_folders.py``'s.

Each place that keeps an output is tested here too, a step of its keep
failing: a table's write, a dict's or a list's JSON, a bundle's part, and the
rows' commit, through a run in this process, a run in a process of its own,
a JavaScript run, a route that keeps what a page made, and the move of what a
run in a process of its own wrote. Each keeps no file and no row, and a
failure out of room, past a quota, for an input or output error or past the
largest file the process may write is said in the words of an output not
written now (``codec.TableNotWritten``), DuckDB's fatal error at the commit
among them, after which the store opens again. A store that fails after a
row's statement leaves no row another reader can read. A keep stopped by what
is no error, Ctrl-C's ``KeyboardInterrupt`` or ``SystemExit``, as it opens
the store or in its rows' write, keeps no file and no row and holds the
store's connection no longer, and the stop goes on. A geo table keeps its own
metadata, its numpy numbers as numbers, and never a column named metadata in
its place: that column stays a column where the table holds it, in the
store, from a run in a process of its own and in the shared data folder.
What a Map Editor says of the table is kept beside that metadata, and read
back apart from it.
"""
from __future__ import annotations

import ast
import errno
import functools
import os
import re
from collections import Counter
from pathlib import Path

import pytest

from .test_confined_reads import _a_geo_table
from .test_decompress_guard import _differ, _modules

PACKAGE = Path(__file__).resolve().parents[2]

#: What the scan finds: a statement that writes the artifacts table, the
#: artifacts folder named in a path, a file in it named for a write, and the
#: folder of an account's result named or written.
ROW, FOLDER, FILE = "writes the table", "names the folder", "names a file to write"
RESULT = "names an account's result"

#: A statement that writes the artifacts table: an INSERT into it, or an
#: UPDATE of it.
WRITES_THE_TABLE = re.compile(r"\b(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE)\s+artifacts\b", re.IGNORECASE)

#: The functions that name the file that keeps an artifact in the folder.
NAMES_A_FILE = ("_stored_artifact_rel_path", "_json_artifact_rel_path")

#: The function that resolves an artifact's file, and makes its folder for a
#: write when asked to (``create_parent``).
RESOLVES_A_FILE = "_resolve_stored_artifact_path"

#: The function that hands the folder itself to a write, made: each use of
#: it, called or handed on, names a file in it for a write.
HANDS_THE_FOLDER = "python_raster_dir"

#: The functions that name the folder of an account's result
#: (``common/kept_sessions.py``), and those of ``util/results.py``, called
#: through it, that make one, add to it, copy one, or give a file a second name.
NAMES_A_RESULT = ("results_folder", "accounts_folder")
WRITES_A_RESULT = ("make", "add", "copy", "second_name")

#: The one place, by its module and its class: what the scan finds in it is
#: its own.
ONE_PLACE = ("sandbox/util/parsers.py", "ArtifactKeep")

#: The one module that writes the accounts' results, whose naming of them is
#: its own.
THE_RESULTS = "sandbox/util/results.py"

#: Each other function the scan finds a write in, by its module, its name and
#: what it is, with how many and why it may.
ELSEWHERE = {
    ("backend/app/datasets/infrastructure/output_paths.py", "_resolve_duckdb_artifact_path", FOLDER): (
        3, "finds the file that keeps a table, a dict or a list by its id, for the Data Catalog to read; it "
        "writes nothing",
    ),
    ("backend/app/datasets/infrastructure/output_paths.py", "resolve_shared_output_path", FOLDER): (
        1, "finds the file that keeps a table by its id, for a read of a node's output; it writes nothing",
    ),
    ("backend/app/datasets/install/bundle.py", "_resolve_artifact_source", FOLDER): (
        3, "finds the file that keeps a part of an output, which a save into the Data Catalog links or "
        "copies; it writes nothing",
    ),
    ("sandbox/util/parsers.py", "_stored_artifact_rel_path", FOLDER): (
        1, "the name of the file that keeps an artifact, after its id, which the keep names each of its "
        "files by; it writes nothing",
    ),
    ("sandbox/util/parsers.py", "_json_artifact_rel_path", FILE): (
        1, "the name of the file that keeps a dict or list output's JSON, by which a test finds it; the keep "
        "names that file itself as it writes it",
    ),
    ("sandbox/util/parsers.py", "_stored_file", FOLDER): (
        1, "finds the file a row names in the folder, to measure it or remove it; it writes nothing",
    ),
    ("sandbox/util/parsers.py", "_kept_raster_file", FOLDER): (
        1, "finds the file that keeps an isolated run's raster in the folder, to measure it or to remove it with "
        "its row; it writes nothing",
    ),
    ("sandbox/util/parsers.py", "forget_made_before", FOLDER): (
        1, "the store's sweep, which removes the files in the folder no remaining row names and nothing has "
        "used for days; it writes none",
    ),
    ("sandbox/util/rasters.py", "python_raster_dir", FOLDER): (
        1, "hands the folder to a run in this process for the rasters it rebuilds and the windows it reads, "
        "files no keep makes, each named after its content, written whole under another name, then moved in",
    ),
    ("sandbox/app/worker.py", "execute_code", FILE): (
        1, "a run in this process rebuilds each Autark raster of its input there, one file for each content, "
        "of which the keep of an output that returns it makes a second name, and which the sweep removes once "
        "nothing uses it",
    ),
    ("sandbox/util/catalog_helpers.py", "install_catalog_helpers.raster_output_file", FILE): (
        1, "a window of a raster a run in this process reads, with no folder of its own to write it in, is "
        "written there, one file for each content, which the sweep removes once nothing uses it",
    ),
    ("common/kept_sessions.py", "results_folder", RESULT): (
        1, "the folder of the result a session names, from the session alone; it makes none and writes nothing",
    ),
    ("backend/app/datasets/infrastructure/output_paths.py", "resolve_shared_output_path", RESULT): (
        1, "holds the file a result's row names to the folder of that result, for the Data Catalog to read; it "
        "writes nothing",
    ),
    ("sandbox/util/output_files.py", "run_output_dir", RESULT): (
        1, "names the folder in a result for the files a run writes for its output, which its code makes and "
        "writes itself, as it does the store's",
    ),
    ("sandbox/util/output_files.py", "keep_named_file", RESULT): (
        1, "makes a result's folder for the file the output of a run in a process of its own names, moved in "
        "before the keep of that output",
    ),
    ("backend/app/common/user_storage.py", "clear_test_stores", RESULT): (
        1, "the reset of a test rig, which removes the results of the one account whose folder it leaves, Curio's own; "
        "it writes none",
    ),
    ("sandbox/app/api.py", "artifact_sessions_copy", RESULT): (
        1, "the route a copy of a dataflow gets its results by, each kept whole or not at all by results.copy",
    ),
}

#: Each form of a write the scan finds, in a function ``f``, with what it is.
FORMS = {
    "insert": (ROW, "def f(con, row):\n    con.execute('INSERT INTO artifacts (id, kind) VALUES (?, ?)', row)\n"),
    "insert-in-pieces": (
        ROW, "def f(con, row):\n    con.execute('INSERT INTO artifacts '\n                '(id, kind) VALUES (?, ?)', row)\n",
    ),
    "insert-in-lower-case": (ROW, "def f(con, row):\n    con.execute('insert into artifacts values (?)', row)\n"),
    "insert-or-replace": (ROW, "def f(con, row):\n    con.execute('INSERT OR REPLACE INTO artifacts VALUES (?)', row)\n"),
    "insert-in-an-f-string": (
        ROW, "def f(con, columns, row):\n    con.execute(f'INSERT INTO artifacts ({columns}) VALUES (?)', row)\n",
    ),
    "update": (ROW, "def f(con, node, art_id):\n    con.execute('UPDATE artifacts SET node_id = ? WHERE id = ?', [node, art_id])\n"),
    "folder-joined": (FOLDER, "def f(data, name):\n    return data / 'artifacts' / name\n"),
    "folder-in-a-join": (FOLDER, "import os\n\ndef f(data, name):\n    return os.path.join(data, 'artifacts', name)\n"),
    "path-in-the-folder": (FOLDER, "def f(name):\n    return 'artifacts/' + name\n"),
    "path-in-an-f-string": (FOLDER, "def f(art_id):\n    return f'artifacts/{art_id}.parquet'\n"),
    "folder-after-a-value": (FOLDER, "def f(data, art_id):\n    return f'{data}/artifacts/{art_id}.parquet'\n"),
    "folder-added-to-a-value": (FOLDER, "def f(data, name):\n    return str(data) + '/artifacts/' + name\n"),
    "file-named": (FILE, "def f(art_id):\n    return _stored_artifact_rel_path(art_id)\n"),
    "file-named-through-its-module": (
        FILE, "from utk_curio.sandbox.util import parsers\n\ndef f(art_id):\n    return parsers._json_artifact_rel_path(art_id)\n",
    ),
    "folder-made-for-a-file": (FILE, "def f(name):\n    return _resolve_stored_artifact_path(name, create_parent=True)\n"),
    "folder-handed": (FILE, "def f(name):\n    return python_raster_dir() / name\n"),
    "folder-handed-on": (FILE, "def f(value):\n    return rasters_for_python(value, python_raster_dir)\n"),
    "folder-handed-through-its-module": (
        FILE, "from utk_curio.sandbox.util import rasters\n\ndef f(name):\n    return rasters.python_raster_dir() / name\n",
    ),
    "result-named": (RESULT, "def f(session, name):\n    return results_folder(session) / name\n"),
    "result-named-through-its-module": (
        RESULT, "from utk_curio.common import kept_sessions\n\ndef f(session):\n    return kept_sessions.results_folder(session)\n",
    ),
    "result-named-from-the-accounts": (RESULT, "def f(key):\n    return accounts_folder() / key\n"),
    "result-named-in-a-path": (RESULT, "def f(users, key, name):\n    return users / key / 'results' / name\n"),
    "result-made": (RESULT, "def f(session):\n    return results.make(session)\n"),
    "result-added-to": (RESULT, "def f(session, rows):\n    results.add(session, rows)\n"),
    "result-copied": (RESULT, "def f(ids, session, to):\n    return results.copy(ids, session, to)\n"),
    "second-name-in-a-result": (RESULT, "def f(path, name):\n    results.second_name(path, name)\n"),
}


def _folder_in(text, after_a_value):
    """Whether *text*, a string or a piece of one, names the artifacts folder
    in a path: the folder, or a path that starts in it, or, joined after a
    value, a path that goes into it."""
    if text == "artifacts" or text.startswith("artifacts/"):
        return True
    return after_a_value and (text == "/artifacts" or text.startswith("/artifacts/"))


def _callee(call):
    """The name *call* calls a function by, alone or as an attribute."""
    if isinstance(call.func, ast.Name):
        return call.func.id
    return call.func.attr if isinstance(call.func, ast.Attribute) else None


def _names_a_result(call):
    """Whether *call* names the folder of an account's result, or makes one,
    adds to it or copies one through ``results``."""
    callee = _callee(call)
    through = call.func.value.id if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) else None
    return callee in NAMES_A_RESULT or (through == "results" and callee in WRITES_A_RESULT)


def _makes_its_folder(call):
    """Whether *call*, of :data:`RESOLVES_A_FILE`, asks it to make the
    file's folder: ``create_parent`` given as anything but a false constant."""
    return any(
        keyword.arg == "create_parent" and not (isinstance(keyword.value, ast.Constant) and not keyword.value.value)
        for keyword in call.keywords
    )


def _writes(source, module):
    """The writes *source*, the module *module*, makes, by ``(module,
    function, what)``: the function named with those it is nested in,
    ``<module>`` outside any."""
    tree = ast.parse(source)
    found = Counter()

    def visit(node, scope):
        where = (module, ".".join(scope) or "<module>")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = [*scope, node.name]
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found[(*where, ROW)] += bool(WRITES_THE_TABLE.search(node.value))
            found[(*where, FOLDER)] += _folder_in(node.value, False)
        elif isinstance(node, ast.JoinedStr):
            parts = node.values
            pieces = [
                (part.value, index > 0 and isinstance(parts[index - 1], ast.FormattedValue))
                for index, part in enumerate(parts) if isinstance(part, ast.Constant)
            ]
            found[(*where, ROW)] += any(WRITES_THE_TABLE.search(piece) for piece, _after in pieces)
            found[(*where, FOLDER)] += any(_folder_in(piece, after) for piece, after in pieces)
            for part in parts:
                if isinstance(part, ast.FormattedValue):
                    visit(part, scope)
            return
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            right = node.right
            if isinstance(right, ast.Constant) and isinstance(right.value, str):
                found[(*where, FOLDER)] += _folder_in(right.value, True) and not _folder_in(right.value, False)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            found[(*where, RESULT)] += isinstance(node.right, ast.Constant) and node.right.value == "results"
        elif isinstance(node, ast.Call):
            callee = _callee(node)
            found[(*where, FILE)] += callee in NAMES_A_FILE or (callee == RESOLVES_A_FILE and _makes_its_folder(node))
            found[(*where, RESULT)] += _names_a_result(node)
        elif isinstance(node, (ast.Name, ast.Attribute)):
            found[(*where, FILE)] += (node.id if isinstance(node, ast.Name) else node.attr) == HANDS_THE_FOLDER
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, [])
    return Counter({where: count for where, count in found.items() if count})


@functools.lru_cache(maxsize=None)
def _found():
    """:func:`_writes` of every module of the package but its tests."""
    found = Counter()
    for module in _modules():
        found.update(_writes((PACKAGE / module).read_text(encoding="utf-8"), module))
    return found


def _the_keeps(where):
    """Whether *where*, ``(module, function, what)``, is in the one place."""
    module, function, _what = where
    return (module, function.split(".")[0]) == ONE_PLACE


def _outside(found):
    """What *found* holds outside the one place, and outside the module that
    writes the accounts' results, of those."""
    return Counter({
        where: count for where, count in found.items()
        if not _the_keeps(where) and (where[0], where[2]) != (THE_RESULTS, RESULT)
    })


def test_every_write_of_the_artifacts_folder_or_table_is_the_keeps_or_listed_with_why():
    listed = {where: entry[0] for where, entry in ELSEWHERE.items()}

    assert _differ(_outside(_found()), listed) == [], "((module, function, what), found, listed)"


def test_each_write_listed_elsewhere_says_why():
    assert [where for where, (count, why) in ELSEWHERE.items() if count < 1 or len(why.split()) < 5] == []


def test_the_keep_is_where_the_table_is_written_and_its_files_named():
    """And where an account's result is made and added to, through the module
    that writes them."""
    assert {where[2] for where in _found() if _the_keeps(where)} == {ROW, FILE, RESULT}
    assert any((where[0], where[2]) == (THE_RESULTS, RESULT) for where in _found())


@pytest.mark.parametrize("form", list(FORMS))
def test_the_guard_finds_every_form_of_a_write(form):
    what, source = FORMS[form]

    assert _writes(source, "form.py") == Counter({("form.py", "f", what): 1})


def test_a_docstring_a_route_a_read_and_a_removal_are_no_write():
    source = (
        "def f(con, client):\n"
        "    '''INSERT INTO artifacts names the table, artifacts/ the folder.'''\n"
        "    client.post('/artifacts/store', label='/artifacts/store')\n"
        "    con.execute('SELECT value_str FROM artifacts WHERE id = ?', ['x'])\n"
        "    con.execute('DELETE FROM artifacts WHERE id = ?', ['x'])\n"
        "    held = results.row('x', 'a session') or results.describe('a session')\n"
        "    seen = set()\n"
        "    seen.add(results.forget('a session'))\n"
        "    return _resolve_stored_artifact_path('artifacts-old/x', create_parent=False)\n"
    )

    assert _writes(source, "form.py") == Counter()


def test_a_write_outside_the_keep_fails_the_scan_unless_it_is_listed():
    module, place = ONE_PLACE
    source = (
        f"class {place}:\n"
        "    ADDS = 'INSERT INTO artifacts (id) VALUES (?)'\n\n"
        "def elsewhere(con, art_id):\n"
        "    con.execute('INSERT INTO artifacts (id) VALUES (?)', [art_id])\n"
    )
    outside = _outside(_writes(source, module))
    listed = {(module, "elsewhere", ROW): 1}

    assert (_differ(outside, {}), _differ(outside, listed)) == ([((module, "elsewhere", ROW), 1, 0)], [])


# ---------------------------------------------------------------------------
# Each place that keeps an output, a step of its keep failing
# ---------------------------------------------------------------------------

#: Each error that leaves an output unkept now (``codec.NOT_KEPT_NOW``).
NOT_KEPT_NOW = ["ENOSPC", "EDQUOT", "EIO", "EFBIG"]


def _unkept(number):
    """The words of an output the store could not keep now for the error
    *number* (``codec.TableNotWritten``)."""
    return f"This node's output could not be written now: {os.strerror(number)}"


def _rows():
    from utk_curio.sandbox.util.db import get_connection

    return get_connection().execute("SELECT count(*) FROM artifacts").fetchone()[0]


def _left(workspace):
    """What the store's artifacts folder holds, files and folders, by their
    paths in it."""
    folder = workspace / "data" / "artifacts"
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*")) if folder.is_dir() else []


def _json_writes_cut_short(monkeypatch, number):
    """Each write of a file that keeps a dict or list output's JSON
    (``<id>.json.zlib``) writes half of what it is handed, then fails for the
    error *number*, as a write out of room does, opened through ``open`` as
    ``parsers`` names it or as ``pathlib`` opens a file. Returns the list of
    the files it cut short."""
    import builtins
    import io

    from utk_curio.sandbox.util import parsers

    real = builtins.open
    cut = []

    class CutShort:
        def __init__(self, handle):
            self._handle = handle

        def write(self, data):
            data = bytes(data)
            if not data:
                return 0
            self._handle.write(data[: max(1, len(data) // 2)])
            self._handle.flush()
            raise OSError(number, os.strerror(number))

        def close(self):
            self._handle.close()

        def __enter__(self):
            return self

        def __exit__(self, *_raised):
            self._handle.close()
            return False

    def opened(path, mode="r", *args, **kwargs):
        handle = real(path, mode, *args, **kwargs)
        if isinstance(path, (str, os.PathLike)) and "w" in mode and os.fspath(path).endswith(".json.zlib"):
            cut.append(Path(path))
            return CutShort(handle)
        return handle

    monkeypatch.setattr(parsers, "open", opened, raising=False)
    monkeypatch.setattr(io, "open", opened)
    return cut


class _Wrapped:
    """A connection to the store whose statements go through *execute*."""

    def __init__(self, con, execute):
        self._con = con
        self._execute = execute

    def __getattr__(self, attribute):
        return getattr(self._con, attribute)

    def execute(self, sql, *args, **kwargs):
        return self._execute(self._con, sql, *args, **kwargs)


def _on_the_stores_connection(monkeypatch, execute):
    """The store's connection, as each module that writes its rows takes it,
    its statements going through *execute*, ``(con, sql, *args)``."""
    from utk_curio.sandbox.util import db, parsers, staging

    connection = db.get_connection
    for module in (parsers, staging):
        monkeypatch.setattr(module, "get_connection", lambda: _Wrapped(connection(), execute), raising=False)


def _commits_fail(monkeypatch, number):
    """The store's commit of the rows a keep adds fails for the error
    *number*, raised as DuckDB raises it when its commit cannot write the
    store's log (measured on macOS, DuckDB 1.5.3, with a file grown past the
    largest size the process may write): at the ``COMMIT`` of a transaction,
    which then has ended, or, with none open, at an ``INSERT``, which DuckDB
    commits on its own and which then adds no row."""
    import duckdb

    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.db import STORE_FILE

    begun = []

    def refused():
        log = parsers._shared_data_dir() / f"{STORE_FILE}.wal"
        return duckdb.TransactionException(
            f'TransactionContext Error: Failed to commit: Could not write file "{log}": {os.strerror(number)}'
        )

    def execute(con, sql, *args, **kwargs):
        statement = sql.strip().upper()
        if statement.startswith("BEGIN"):
            begun.append(sql)
        elif statement == "COMMIT" and begun:
            begun.clear()
            con.execute("ROLLBACK")
            raise refused()
        elif statement.startswith("INSERT INTO ARTIFACTS") and not begun:
            raise refused()
        return con.execute(sql, *args, **kwargs)

    _on_the_stores_connection(monkeypatch, execute)


@pytest.mark.parametrize("error", NOT_KEPT_NOW)
@pytest.mark.parametrize("value", [[1, 2, 3], {"a": [1, 2]}], ids=["list", "dict"])
def test_a_list_or_dict_whose_json_could_not_be_written_now_is_not_kept_and_said_in_words(
    workspace, monkeypatch, value, error,
):
    """A list or dict output whose JSON's write fails after part of its file
    is not kept: what was written of the file goes, no row names it, and the
    save raises ``codec.TableNotWritten``."""
    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.codec import TableNotWritten

    number = getattr(errno, error)
    cut = _json_writes_cut_short(monkeypatch, number)

    with pytest.raises(TableNotWritten) as unkept:
        parsers.save_to_duckdb(value, session_id="reader-a")

    assert (str(unkept.value), len(cut), _rows(), _left(workspace)) == (_unkept(number), 1, 0, [])


def test_a_route_that_keeps_a_value_the_store_could_not_keep_now_answers_503_in_words(workspace, monkeypatch):
    """The route that keeps what a page made keeps a value that is no table
    as its JSON: one whose JSON's write fails for an input or output error
    answers 503 in words, and keeps nothing."""
    from .test_duckdb_spill_folders import _rows_kept_by

    cut = _json_writes_cut_short(monkeypatch, errno.EIO)

    response = _rows_kept_by("/artifact-sessions/store", True, {"dataType": "int", "data": 3})

    assert (response.status_code, response.get_json(), len(cut), _rows(), _left(workspace)) == (
        503, {"error": _unkept(errno.EIO)}, 1, 0, [],
    )


@pytest.mark.parametrize("bundle", ["tuple", "list", "dict"])
def test_a_bundle_whose_second_table_could_not_be_written_keeps_nothing_of_it(workspace, monkeypatch, bundle):
    """A tuple, list or dict output that holds tables, each kept as an
    artifact of its own, whose second table's write fails out of room once
    the first is whole, keeps nothing of the output: neither the first
    table's file nor its row."""
    import pandas as pd

    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.codec import TableNotWritten

    real = parsers._write_dataframe_parquet
    written = []

    def second_fails(frame, path, **kwargs):
        written.append(path)
        if len(written) == 2:
            raise TableNotWritten(errno.ENOSPC, os.strerror(errno.ENOSPC))
        return real(frame, path, **kwargs)

    monkeypatch.setattr(parsers, "_write_dataframe_parquet", second_fails)
    first, second = pd.DataFrame({"a": [1]}), pd.DataFrame({"a": [2]})
    value = {"tuple": (first, second), "list": [first, second], "dict": {"x": first, "y": second}}[bundle]

    with pytest.raises(TableNotWritten) as unkept:
        parsers.save_to_duckdb(value, session_id="reader-a")

    assert (str(unkept.value), len(written), _rows(), _left(workspace)) == (_unkept(errno.ENOSPC), 2, 0, [])


@pytest.mark.parametrize("output, fails", [
    pytest.param("    return {'a': 1}\n", "json", id="a-dict-whose-json-could-not-be-written"),
    pytest.param("    return pd.DataFrame({'a': [1, 2]})\n", "commit", id="a-table-whose-row-could-not-be-written"),
])
def test_a_run_in_this_process_whose_output_the_store_could_not_keep_fails_in_words(
    workspace, monkeypatch, output, fails,
):
    """With isolation off, a node's output the store could not keep now, a
    dict whose JSON's write fails past a quota or a table whose row's commit
    does, fails the run in words, and the store keeps nothing of it."""
    from .test_duckdb_spill_folders import _in_process_run

    if fails == "json":
        _json_writes_cut_short(monkeypatch, errno.EDQUOT)
    else:
        _commits_fail(monkeypatch, errno.EDQUOT)

    result = _in_process_run(output)

    assert (result["stderr"], result["output"], _rows(), _left(workspace)) == (
        _unkept(errno.EDQUOT), {"path": "", "dataType": "str"}, 0, [],
    )


def test_a_run_in_a_process_of_its_own_whose_output_the_store_could_not_keep_fails_in_words(workspace, monkeypatch):
    """With isolation on, a list a node's run handed back whose JSON's write
    into the store fails out of room fails the run in words, with what the
    node printed, and the store keeps nothing of it."""
    from utk_curio.sandbox.isolation import runner, supervisor

    cut = _json_writes_cut_short(monkeypatch, errno.ENOSPC)

    class Zygote:
        """The zygote's half of an isolated run whose child hands back a
        list as its output, and runs nothing."""

        def __init__(self, socket_path):
            self.socket_path = socket_path

        def run(self, request, wall_timeout=None):
            (Path(request["scratch_dir"]) / "output.json").write_text("[1, 2]", encoding="utf-8")
            return 0, None, False

    monkeypatch.setattr(supervisor, "ZygoteClient", Zygote)
    monkeypatch.setattr(supervisor, "read_child_manifest", lambda scratch_dir: {
        "ok": True, "stdout": ["made"], "stderr": "", "imports": [], "outputFiles": [],
        "output": {"kind": "list", "path": str(Path(scratch_dir) / "output.json")},
    })
    config = runner.IsolationConfig(socket_path=str(workspace / "exec.sock"), limits={}, wall_timeout=5)

    result = runner.execute_isolated(
        "    return [1, 2]\n", None, "curio.builtin/python-computation", "", session_id="reader-a", config=config,
    )

    assert (result["stdout"], result["stderr"], result["output"], len(cut), _rows(), _left(workspace)) == (
        ["made"], _unkept(errno.ENOSPC), {"path": "", "dataType": "str"}, 1, 0, [],
    )


@pytest.mark.parametrize("kind", ["dataframe", "raster", "list", "outputs"])
def test_what_a_run_wrote_whose_rows_could_not_be_written_is_not_kept(workspace, tmp_path, monkeypatch, kind):
    """What a run in a process of its own wrote, a table or a raster moved
    into the store, a list's JSON written there, or a bundle of the three,
    whose rows' commit then fails for an input or output error, is not kept:
    what was moved or written in goes, and no row names it. The persist
    raises ``codec.TableNotWritten``."""
    import pandas as pd

    from utk_curio.sandbox.util import staging
    from utk_curio.sandbox.util.codec import TableNotWritten

    wrote = tmp_path / "wrote"
    wrote.mkdir()
    pd.DataFrame({"a": [1]}).to_parquet(wrote / "out.parquet")
    (wrote / "out.tif").write_bytes(b"II*\x00")
    (wrote / "output.json").write_text("[1, 2]", encoding="utf-8")
    parts = {
        "dataframe": {"kind": "dataframe", "file": "out.parquet", "path": str(wrote / "out.parquet"), "meta": {}},
        "raster": {"kind": "raster", "file": "out.tif", "path": str(wrote / "out.tif")},
        "list": {"kind": "list", "path": str(wrote / "output.json")},
    }
    descriptor = parts.get(kind) or {"kind": "outputs", "items": list(parts.values())}
    _commits_fail(monkeypatch, errno.EIO)

    with pytest.raises(TableNotWritten) as unkept:
        staging.persist_output(descriptor, node_id="n", session_id="reader-a")

    assert (str(unkept.value), _rows(), _left(workspace)) == (_unkept(errno.EIO), 0, [])


def test_a_javascript_runs_list_the_store_could_not_keep_fails_the_run_in_words(workspace, monkeypatch):
    """A JavaScript node's list, which the store keeps as the JSON Node
    wrote, whose write fails out of room fails the run in words, with the
    lines it logged, and the store keeps nothing of it."""
    from utk_curio.sandbox.app import worker

    cut = _json_writes_cut_short(monkeypatch, errno.ENOSPC)

    result = worker.execute_js_code(
        'console.log("made"); return [1, 2, 3];', "", "JS_COMPUTATION", "", session_id="reader-a",
        save_dataset=False,
    )

    assert ("made" in result["stdout"], result["stderr"], result["output"], len(cut), _rows(), _left(workspace)) == (
        True, _unkept(errno.ENOSPC), {"path": "", "dataType": "str"}, 1, 0, [],
    )


#: Each fatal error DuckDB ends a commit of the store's rows with that a
#: keep says in words: its checkpoint of the store's file at the commit
#: failing for each error of ``codec.NOT_KEPT_NOW``, in DuckDB 1.5.3's words
#: and in 2.0.1's (measured on macOS, the file grown past the largest the
#: process may write, the rows not kept), and the sync of its log failing
#: for an input or output error.
FATAL_COMMITS = [
    pytest.param(said, error, id=f"{said}-{error}") for said in ("1.5.3", "2.0.1") for error in NOT_KEPT_NOW
] + [pytest.param("its-logs-sync", "EIO", id="its-logs-sync-EIO")]


def _fatal_commit_words(said, number, store):
    """DuckDB's words for the fatal error *said* names (:data:`FATAL_COMMITS`)
    for the error *number*, the store's file at *store*."""
    if said == "its-logs-sync":
        return "FATAL Error: fsync failed!"
    why = f'Could not write file "{store}": {os.strerror(number)}'
    if said == "1.5.3":
        return f"FATAL Error: Failed to create checkpoint because of error: FATAL Error: Failed to create checkpoint: IO Error: {why}"
    return f"FATAL Error: Failed to create checkpoint because of error: {why}"


@pytest.mark.parametrize("said, error", FATAL_COMMITS)
def test_a_keep_whose_commit_duckdb_ends_with_a_fatal_write_error_keeps_nothing_and_says_so_in_words(
    workspace, monkeypatch, said, error,
):
    """A keep whose rows' commit DuckDB ends with a fatal error, its
    checkpoint of the store's file failing out of room, past a quota, for an
    input or output error or past the largest file the process may write, or
    the sync of its log failing for an input or output error, keeps nothing
    and raises ``codec.TableNotWritten`` in that error's words, not DuckDB's
    (``combine.duckdb_write_error``)."""
    import duckdb
    import pandas as pd

    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.codec import TableNotWritten
    from utk_curio.sandbox.util.db import get_db_path

    number = getattr(errno, error)
    ended = duckdb.FatalException(_fatal_commit_words(said, number, get_db_path()))

    def execute(con, sql, *args, **kwargs):
        if sql.strip().upper() == "COMMIT":
            con.execute("ROLLBACK")
            raise ended
        return con.execute(sql, *args, **kwargs)

    _on_the_stores_connection(monkeypatch, execute)

    with pytest.raises(TableNotWritten) as unkept:
        parsers.save_to_duckdb(pd.DataFrame({"a": [1, 2]}), session_id="reader-a")

    assert (str(unkept.value), _rows(), _left(workspace)) == (_unkept(number), 0, [])


def test_the_store_keeps_the_next_output_after_a_keep_whose_commit_duckdb_ended_with_a_fatal_error(workspace):
    """A keep whose rows' commit DuckDB ends with a fatal error, a checkpoint
    of the store's file at the commit failing (here one DuckDB is told to
    stop before it writes its header, ``debug_checkpoint_abort``, whose words
    are no write error's and are raised as they are), keeps nothing, and the
    store opens again: DuckDB answers nothing on a database after a fatal
    error until it is opened again (measured on macOS, DuckDB 1.5.3 and
    2.0.1), and the next keep is kept and read."""
    import duckdb
    import pandas as pd

    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.db import get_connection

    con = get_connection()
    con.execute("SET checkpoint_threshold = '1B'")
    con.execute("SET debug_checkpoint_abort = 'before_header'")

    with pytest.raises(duckdb.FatalException):
        parsers.save_to_duckdb(pd.DataFrame({"a": [1, 2]}), session_id="reader-a")
    unkept = (_rows(), _left(workspace))

    art_id = parsers.save_to_duckdb(7, session_id="reader-a")

    assert (unkept, parsers.load_from_duckdb(art_id, session_id="reader-a"), _rows()) == ((0, []), 7, 1)


#: What stops Python and is no error: Ctrl-C's, raised in the main thread,
#: and ``sys.exit``'s, which the sandbox's handler of a stop signal falls
#: back on (``sandbox/server.py``).
STOPS = [KeyboardInterrupt, SystemExit]


@pytest.mark.parametrize("stop", STOPS, ids=lambda stop: stop.__name__)
def test_a_keep_whose_rows_write_is_stopped_keeps_nothing_and_the_stop_goes_on(workspace, monkeypatch, stop):
    """A keep whose rows' write is stopped by what is no error, at the
    statement that adds its row, keeps nothing: its rows are rolled back and
    the output's file goes at once, not at the store's sweep, and the stop
    goes on as it was raised."""
    import pandas as pd

    from utk_curio.sandbox.util import parsers

    def execute(con, sql, *args, **kwargs):
        if sql.strip().upper().startswith("INSERT INTO ARTIFACTS"):
            raise stop()
        return con.execute(sql, *args, **kwargs)

    _on_the_stores_connection(monkeypatch, execute)

    with pytest.raises(stop):
        parsers.save_to_duckdb(pd.DataFrame({"a": [1, 2]}), session_id="reader-a")

    assert (_rows(), _left(workspace)) == (0, [])


@pytest.mark.parametrize("stop", STOPS, ids=lambda stop: stop.__name__)
def test_a_keep_stopped_as_it_opens_the_store_holds_its_connection_no_longer(workspace, monkeypatch, stop):
    """A keep stopped by what is no error as it opens the store lets the
    store's connection go as the stop leaves it, not once nothing holds the
    stop any more: while the stop is held (here by the test, as a log or a
    later handler may hold it), another thread finds no one holds the
    connection (``db.held_by_another_thread``), so the store can close and
    its sweep remove the folders DuckDB spilled in. The stop goes on as it
    was raised."""
    import threading

    from utk_curio.sandbox.util import db, parsers

    def stopped():
        raise stop()

    monkeypatch.setattr(parsers, "init_db", stopped)

    with pytest.raises(stop) as raised:
        with parsers.ArtifactKeep("reader-a"):
            pass
    held = []
    other = threading.Thread(target=lambda: held.append(db.held_by_another_thread()))
    other.start()
    other.join()

    assert (raised.type, held) == (stop, [False])


# ---------------------------------------------------------------------------
# A kept table's reader tag
# ---------------------------------------------------------------------------

def _statements(monkeypatch):
    """Each statement the store is asked through the connection the modules
    that write rows take, with its values: the list they are added to."""
    seen = []

    def execute(con, sql, *args, **kwargs):
        seen.append((sql, list(args[0]) if args else []))
        return con.execute(sql, *args, **kwargs)

    _on_the_stores_connection(monkeypatch, execute)
    return seen


def test_each_row_a_keep_adds_carries_its_reader_tag_in_the_statement_that_adds_it(workspace, monkeypatch):
    """A tuple of a table, a list and a number is kept as four rows, each
    added by one statement that holds its reader tag, and no statement
    changes a row once it is added."""
    import pandas as pd

    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.db import get_connection

    seen = _statements(monkeypatch)

    parsers.save_to_duckdb((pd.DataFrame({"a": [1]}), [1, 2], 3), session_id="reader-a")

    adds = [values for sql, values in seen if sql.strip().upper().startswith("INSERT INTO ARTIFACTS")]
    changes = [sql for sql, _values in seen if sql.strip().upper().startswith("UPDATE")]
    tagged = get_connection().execute("SELECT count(*) FROM artifacts WHERE session_id = 'reader-a'").fetchone()[0]
    assert (len(adds), [values.count("reader-a") for values in adds], changes, tagged) == (4, [1] * 4, [], 4)


@pytest.mark.parametrize("failure", ["an-input-or-output-error", "another-error"])
def test_a_store_that_fails_after_a_rows_statement_leaves_no_row_another_reader_can_read(
    workspace, monkeypatch, failure,
):
    """A keep whose store fails at the statement after the one that adds
    its row, as a store that fails between a row and its reader tag would,
    keeps no row: no reader can read anything of it, one that names another
    tag among them. An input or output error is said in the words of an
    output not written now, and any other error is raised as it is."""
    import duckdb

    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.codec import TableNotWritten
    from utk_curio.sandbox.util.db import STORE_FILE

    log = parsers._shared_data_dir() / f"{STORE_FILE}.wal"
    error, raised = {
        "an-input-or-output-error": (
            duckdb.IOException(f'IO Error: Could not write file "{log}": {os.strerror(errno.EIO)}'), TableNotWritten,
        ),
        "another-error": (duckdb.InternalException("INTERNAL Error: the store stopped"), duckdb.InternalException),
    }[failure]
    added = []

    def execute(con, sql, *args, **kwargs):
        statement = sql.strip().upper()
        if added and statement != "ROLLBACK":
            raise error
        result = con.execute(sql, *args, **kwargs)
        if statement.startswith("INSERT INTO ARTIFACTS"):
            added.append(sql)
        return result

    _on_the_stores_connection(monkeypatch, execute)
    art_id = "1700000000000_5a7ed0d1"

    with pytest.raises(raised):
        parsers.save_to_duckdb(7, session_id="reader-a", art_id=art_id)

    assert (len(added), parsers.readable_artifacts({art_id: ["reader-a", "reader-b"]}), _rows()) == (1, [], 0)


# ---------------------------------------------------------------------------
# A geo table's metadata
# ---------------------------------------------------------------------------

def _value_json(art_id):
    from utk_curio.sandbox.util.db import get_connection

    return get_connection().execute("SELECT value_json FROM artifacts WHERE id = ?", [art_id]).fetchone()[0]


def test_a_geo_table_whose_metadata_holds_numpy_numbers_is_kept_with_them_as_numbers(workspace):
    import json

    import numpy as np

    from utk_curio.sandbox.util import parsers

    table = _a_geo_table()
    table.__dict__["metadata"] = {"name": "zones", "n": np.int64(3), "share": np.float32(0.5), "seen": [np.bool_(True)]}
    numbers = {"name": "zones", "n": 3, "share": 0.5, "seen": [True]}

    art_id = parsers.save_to_duckdb(table)

    read = parsers.load_from_duckdb(art_id).__dict__.get("metadata")
    assert (json.loads(_value_json(art_id))["frame_metadata"], read, type(read["n"])) == (numbers, numbers, int)


def test_a_geo_table_with_a_column_named_metadata_is_kept_with_its_column(workspace):
    """A geo table with a column named metadata is kept and read back with
    that column where the table holds it, after its geometry, which a new
    column of a GeoDataFrame follows, and with no metadata of its own: its
    row keeps the name of its coordinate system alone."""
    import json

    from utk_curio.sandbox.util import parsers

    table = _a_geo_table()
    table["metadata"] = ["north", "south"]
    own = list(table.columns)

    art_id = parsers.save_to_duckdb(table)

    read = parsers.load_from_duckdb(art_id)
    kept = json.loads(_value_json(art_id))
    assert (list(read["metadata"]), read.__dict__.get("metadata"), kept, list(read.columns)) == (
        ["north", "south"], None, {"encoded_object_columns": [], "crs": "EPSG:4326"}, own,
    )
    assert own == ["a", "geometry", "metadata"]


def test_a_geo_table_a_run_in_a_process_of_its_own_hands_back_keeps_its_metadatas_numbers_as_numbers(tmp_path):
    """With isolation on, the run hands back a geo table's own metadata, its
    numpy numbers as numbers, in the record the store reads as JSON."""
    import json

    from .test_duckdb_spill_folders import _isolated_run

    code = (
        "    import geopandas as gpd\n"
        "    import numpy as np\n"
        "    table = gpd.GeoDataFrame({'a': [1, 2]}, geometry=gpd.points_from_xy([0, 1], [0, 1]), crs='EPSG:4326')\n"
        "    table.__dict__['metadata'] = {'name': 'zones', 'n': np.int64(3)}\n"
        "    return table\n"
    )

    result = _isolated_run(code, tmp_path)

    assert result["ok"], result["stderr"]
    assert json.loads(json.dumps(result["output"]["meta"]))["frame_metadata"] == {"name": "zones", "n": 3}


def test_a_geo_table_with_a_column_named_metadata_a_run_in_a_process_of_its_own_hands_back_keeps_its_column(
    tmp_path,
):
    """With isolation on, the run hands back a geo table with a column named
    metadata with no metadata of its own in its record, and the file it
    writes holds that column where the table holds it, after its geometry."""
    import geopandas as gpd

    from .test_duckdb_spill_folders import _isolated_run

    code = (
        "    import geopandas as gpd\n"
        "    table = gpd.GeoDataFrame({'a': [1, 2]}, geometry=gpd.points_from_xy([0, 1], [0, 1]), crs='EPSG:4326')\n"
        "    table['metadata'] = ['north', 'south']\n"
        "    return table\n"
    )

    result = _isolated_run(code, tmp_path)

    assert result["ok"], result["stderr"]
    written = gpd.read_parquet(tmp_path / result["output"]["file"])
    assert ("frame_metadata" in result["output"]["meta"], list(written.columns), list(written["metadata"])) == (
        False, ["a", "geometry", "metadata"], ["north", "south"],
    )


@pytest.mark.parametrize("metadata", ["numpy-numbers", "a-column"])
def test_a_geo_table_saved_into_the_shared_data_folder_keeps_its_own_metadata(workspace, metadata):
    """A geo table saved at the top of the shared data folder keeps its own
    metadata in its sidecar, its numpy numbers as numbers, and a column
    named metadata as a column, where the table holds it: after its
    geometry, which a new column of a GeoDataFrame follows. The file holds
    the table's own columns in their order."""
    import json

    import geopandas as gpd
    import numpy as np

    from utk_curio.sandbox.util import codec, parsers

    table = _a_geo_table()
    if metadata == "a-column":
        table["metadata"] = ["north", "south"]
    else:
        table.__dict__["metadata"] = {"name": "zones", "n": np.int64(3)}
    own = list(table.columns)

    name = parsers.save_dataset_parquet(table, "geodataframe")

    saved = parsers._shared_data_dir() / str(name)
    sidecar = Path(f"{saved}{codec.PARQUET_DECODE_SIDECAR_SUFFIX}")
    kept = json.loads(sidecar.read_text(encoding="utf-8"))
    assert (kept, list(gpd.read_parquet(saved).columns)) == ({
        **({"frame_metadata": {"name": "zones", "n": 3}} if metadata == "numpy-numbers" else {}),
        "encoded_object_columns": [], "crs": "EPSG:4326",
    }, own)
    assert own == (["a", "geometry"] if metadata == "numpy-numbers" else ["a", "geometry", "metadata"])


def test_what_a_map_editor_says_of_a_geo_table_is_read_back_apart_from_its_metadata(workspace):
    """From the store and from the shared data folder. The page is sent it
    with the metadata, and a node's output that holds the table it read keeps
    the metadata alone."""
    from utk_curio.sandbox.util import parsers

    table = _a_geo_table()
    table.__dict__["metadata"] = said = {"name": "zones", "curioMapEditor": {"name": "districts"}}
    saved = parsers._shared_data_dir() / str(parsers.save_dataset_parquet(table, "geodataframe"))

    for read in (parsers.load_from_duckdb(parsers.save_to_duckdb(table)), parsers.load_dataset_parquet(saved)):
        assert (vars(read)["metadata"], parsers.parseOutput(read)["data"]["metadata"]) == ({"name": "zones"}, said)
        again = parsers.load_from_duckdb(parsers.save_to_duckdb(read))
        assert parsers.parseOutput(again)["data"]["metadata"] == {"name": "zones"}
