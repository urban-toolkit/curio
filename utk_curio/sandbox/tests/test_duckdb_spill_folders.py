"""Where DuckDB spills.

DuckDB spills what its memory cannot hold into files of a folder, by default,
for a database in memory, ``.tmp`` under the working folder of the process: a
folder the writes of the process share, where two writes that spilled at
once failed or crashed (measured on macOS, DuckDB 1.5.3), and one the account
a node runs as may not write. So each connection the backend and the sandbox
make that can write or spill names the folder it spills in as it opens, one
its account can write and no other write spills in at once, and the scan here
keeps it so.

Each use of DuckDB in a module of the package, its tests left out, is counted
by the function it is made in. Each connection that names the folder it spills
in as it opens, ``temp_directory`` in a dict it is given as its configuration,
is made in a function :data:`SPILL_FOLDERS` lists, as many times as it lists,
with the folder it names:

- ``sandbox/util/codec.py``'s ``_write_dataframe_parquet``, each table DuckDB
  writes from a frame, in the folder its caller names, which it refuses to go
  without: a run's own scratch directory, a read's folder, or beside the
  table's file in the store;
- ``sandbox/reads/combine.py``'s ``duckdb_for_a_read``, a Discovery job's
  read, in the read's own folder;
- ``sandbox/util/db.py``'s ``_connect_with_retry``, the store's database,
  beside its file.

Any other use, a connection that names no folder or one whose configuration
the scan cannot read among them, is made in a function :data:`NO_SPILL_FOLDER`
lists, as many times as it lists, with why it may. A function either lists
that is gone, or holds another count, fails the scan, as does a use in a
function neither lists. A use counts called or only named, through the module,
an alias of it, and an import of a name of it by itself, by another or by a
star, in a function or at the top of its module; the name ``duckdb`` stands for
the module wherever it is used, bound by an import or not. Each name of the
module is a use but its errors, types and constants, whose names start with a
capital, and its own ``__`` names. Code held in a string is no use, nor is the
module handed on as a value, as the namespace node code runs in holds it. It
does not follow a function reached through ``importlib``, ``__import__``,
``sys.modules`` or ``getattr``, nor code that ``eval`` or ``exec`` runs.

Each place a node's table is written is tested here too: the folder its
DuckDB spills in, and what a spill there that fails out of room or for an
input or output error answers (``codec.TableNotWritten``): a node's run fails
in its words, and a route that keeps the rows a page made answers 503 in
them, and 500 for a write refused its folder's permissions. A node's geo
table, which Arrow writes, answers alike when Arrow's write of it fails so
(``codec._write_geo_parquet``). A table saved into the shared data folder
(``parsers.save_dataset_parquet``) is not saved, and is said in those words,
whether DuckDB or, for a geo table, Arrow writes it. A save there that fails
after it wrote part of a file, for that or another error, keeps nothing of it.
Nor does a table the store is to keep (``parsers.save_to_duckdb``) whose
write fails after it wrote part of a file, or whose row's write fails once
its file is whole; a route that keeps the rows a page made answers as above.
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

from .test_confined_reads import _a_geo_table, _codecs_duckdb, _duckdbs_error
from .test_decompress_guard import _differ, _exported, _modules
from .test_raster_and_crs_readers import _bindings

PACKAGE = Path(__file__).resolve().parents[2]

#: The module whose connections spill, which its name stands for even where
#: no import binds it.
MODULE = "duckdb"

#: What a use of DuckDB is: a connection that names the folder it spills in
#: as it opens, and any other use.
NAMES, NAMES_NONE = "names its spill folder", "names none"

#: Each function whose DuckDB connection names the folder it spills in as it
#: opens, by its module and its name in it, with the number of connections it
#: opens and the folder it names.
SPILL_FOLDERS = {
    ("sandbox/util/codec.py", "_write_dataframe_parquet"): (
        1, "the folder its caller names, refused when it names none: a run's own scratch directory, a read's "
        "folder, or beside the table's file in the store (codec.spill_folder_beside)",
    ),
    ("sandbox/reads/combine.py", "duckdb_for_a_read"): (1, "the read's own folder (combine.spill_folder)"),
    ("sandbox/util/db.py", "_connect_with_retry"): (
        1, "beside the store's database file, curio_data.duckdb.tmp (db.SPILL_SUFFIX)",
    ),
}

#: Each function that uses DuckDB otherwise, by its module and its name in
#: it, with the number of uses and why it may.
NO_SPILL_FOLDER = {
    ("sandbox/util/duckdb_threads.py", "release_default_connection"): (
        1, "asks for the default connection only to close it, its allocator's threads turned off first: it runs no "
        "query that reads or writes a table, so it does not spill",
    ),
    ("common/node_code_environment.py", "_NodeDuckDB.__init__"): (
        3, "holds DuckDB's own connect, default_connection and set_default_connection for node code's DuckDB, which "
        "calls them in their stead: each connection it opens names a folder of its own, named for its database, "
        "as its temp_directory unless the code names one, and the default connection, which DuckDB opens, is given "
        "one through a cursor while it spills where DuckDB spills and has not spilled yet "
        "(node_code_environment.duckdb_spills_in)",
    ),
}

#: Each form of a use the scan finds, in a function ``f``, with what it is.
FORMS = {
    "module-name": (NAMES_NONE, "import duckdb\n\ndef f():\n    return duckdb.connect()\n"),
    "import-as": (NAMES_NONE, "import duckdb as db\n\ndef f(path):\n    return db.connect(path, read_only=True)\n"),
    "from-import": (NAMES_NONE, "from duckdb import connect\n\ndef f():\n    return connect(':memory:')\n"),
    "from-import-as": (NAMES_NONE, "from duckdb import connect as opened\n\ndef f(path):\n    return opened(path)\n"),
    "lazy-import": (NAMES_NONE, "def f():\n    import duckdb\n\n    return duckdb.connect()\n"),
    "star-import": (NAMES_NONE, "from duckdb import *\n\ndef f():\n    return connect()\n"),
    "unbound-module-name": (
        NAMES_NONE, "import sys\n\ndef f():\n    duckdb = sys.modules['duckdb']\n    return duckdb.connect()\n",
    ),
    "not-called": (
        NAMES_NONE, "import functools\nimport duckdb\n\ndef f():\n    return functools.partial(duckdb.connect, ':memory:')\n",
    ),
    "default-connection": (NAMES_NONE, "import duckdb\n\ndef f():\n    return duckdb.default_connection()\n"),
    "function-on-the-default-connection": (
        NAMES_NONE, "import duckdb\n\ndef f(frame):\n    return duckdb.sql('SELECT * FROM frame ORDER BY 1').df()\n",
    ),
    "another-setting": (
        NAMES_NONE, "import duckdb\n\ndef f():\n    return duckdb.connect(config={'memory_limit': '64MB'})\n",
    ),
    "configuration-by-name": (
        NAMES_NONE, "import duckdb\n\ndef f(config):\n    return duckdb.connect(config=config)\n",
    ),
    "spill-folder-set-after-it-opens": (
        NAMES_NONE,
        "import duckdb\n\ndef f(folder):\n    con = duckdb.connect()\n"
        "    con.execute('SET temp_directory=?', [folder])\n    return con\n",
    ),
    "spill-folder": (
        NAMES, "import duckdb\n\ndef f(folder):\n    return duckdb.connect(config={'temp_directory': folder})\n",
    ),
    "spill-folder-among-settings": (
        NAMES,
        "import duckdb\n\ndef f(settings, folder):\n"
        "    return duckdb.connect(database=':memory:', config={**settings, 'temp_directory': folder})\n",
    ),
    "spill-folder-third": (
        NAMES, "import duckdb\n\ndef f(path, folder):\n    return duckdb.connect(path, False, {'temp_directory': folder})\n",
    ),
}


def _a_use(qualified):
    """Whether *qualified*, a name of DuckDB's module after the module's, as
    ``duckdb.connect``, is a use of a connection: any but its errors, types
    and constants, whose names start with a capital, and its own ``__``
    names."""
    module, _, name = qualified.partition(".")
    return (
        module == MODULE and bool(name) and "." not in name
        and not name[:1].isupper() and not name.startswith("__")
    )


def _bound(tree):
    """What each name in *tree* may stand for, by every import that binds it
    (``test_raster_and_crs_readers._bindings``), a star import of DuckDB
    binding each name it exports."""
    bound = _bindings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == MODULE and any(a.name == "*" for a in node.names):
            for name in _exported(MODULE):
                bound.setdefault(name, set()).add(f"{MODULE}.{name}")
    return bound


def _names(node, bound):
    """The qualified names *node*, a name or an attribute of one, may stand for."""
    if isinstance(node, ast.Name):
        return bound.get(node.id, set()) | ({node.id} & {MODULE})
    if isinstance(node, ast.Attribute):
        return {f"{name}.{node.attr}" for name in _names(node.value, bound)}
    return set()


def _names_its_spill_folder(call):
    """Whether *call*, of DuckDB's ``connect``, names the folder it spills in
    as it opens: a dict it is given as its configuration, by name or as its
    third argument, that holds ``temp_directory``."""
    given = [keyword.value for keyword in call.keywords if keyword.arg == "config"] + call.args[2:3]
    return any(
        isinstance(config, ast.Dict)
        and any(isinstance(key, ast.Constant) and key.value == "temp_directory" for key in config.keys)
        for config in given
    )


def _uses(source, module):
    """The uses of DuckDB (:func:`_a_use`) *source*, the module *module*,
    makes, by ``(module, function, what)``: the function named with those it
    is nested in, ``<module>`` outside any, and :data:`NAMES` for a call of
    its ``connect`` that names the folder it spills in, else
    :data:`NAMES_NONE`."""
    tree = ast.parse(source)
    bound = _bound(tree)
    found = Counter()

    def visit(node, scope):
        where = (module, ".".join(scope) or "<module>")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = [*scope, node.name]
        elif isinstance(node, ast.Call) and f"{MODULE}.connect" in _names(node.func, bound):
            found[(*where, NAMES if _names_its_spill_folder(node) else NAMES_NONE)] += 1
            for child in [*node.args, *node.keywords]:
                visit(child, scope)
            return
        elif isinstance(node, (ast.Name, ast.Attribute)) and any(map(_a_use, _names(node, bound))):
            found[(*where, NAMES_NONE)] += 1
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, [])
    return found


@functools.lru_cache(maxsize=None)
def _found():
    """:func:`_uses` of every module of the package but its tests."""
    found = Counter()
    for module in _modules():
        found.update(_uses((PACKAGE / module).read_text(encoding="utf-8"), module))
    return found


def _listed(listing, what):
    """The uses *listing* lists, by ``(module, function, what)``."""
    return {(module, function, what): entry[0] for (module, function), entry in listing.items()}


def test_each_duckdb_connection_names_the_folder_it_spills_in_or_is_listed_with_why():
    listed = {**_listed(SPILL_FOLDERS, NAMES), **_listed(NO_SPILL_FOLDER, NAMES_NONE)}

    assert _differ(_found(), listed) == [], "((module, function, what), uses found, uses listed)"


@pytest.mark.parametrize("form", list(FORMS))
def test_the_guard_finds_every_form_of_a_use(form):
    what, source = FORMS[form]

    assert _uses(source, "form.py") == Counter({("form.py", "f", what): 1})


def test_a_connection_that_names_no_spill_folder_fails_the_scan_unless_it_is_listed():
    source = (
        "import duckdb\n\n"
        "def spills_in(folder):\n    return duckdb.connect(config={'temp_directory': folder})\n\n"
        "def spills_where_it_runs():\n    return duckdb.connect()\n"
    )
    found = _uses(source, "sandbox/form.py")
    named = {("sandbox/form.py", "spills_in", NAMES): 1}
    unnamed = {("sandbox/form.py", "spills_where_it_runs", NAMES_NONE): 1}

    assert (_differ(found, named), _differ(found, {**named, **unnamed})) == (
        [(("sandbox/form.py", "spills_where_it_runs", NAMES_NONE), 1, 0)], [],
    )


def test_duckdbs_errors_types_and_version_code_in_a_string_and_the_module_as_a_value_are_no_use():
    source = (
        "import duckdb\n\n"
        "LOADER = 'import duckdb\\ncon = duckdb.connect()\\n'\n\n"
        "def namespace():\n    return {'duckdb': duckdb, 'version': duckdb.__version__}\n\n"
        "def told(error):\n"
        "    try:\n"
        "        raise error\n"
        "    except (duckdb.IOException, duckdb.FatalException, duckdb.Error):\n"
        "        return isinstance(error, duckdb.DuckDBPyConnection)\n"
    )

    assert _uses(source, "form.py") == Counter()


def test_the_scan_reads_the_backend_and_the_sandbox_but_their_tests():
    scanned = set(_modules())

    assert (
        {"backend/app/__init__.py", "sandbox/util/codec.py", "sandbox/util/db.py"} <= scanned,
        any("tests" in Path(module).parts for module in scanned),
    ) == (True, False)


# ---------------------------------------------------------------------------
# Each place a node's table is written: where it spills, and a failed spill
# ---------------------------------------------------------------------------

#: A file DuckDB 1.5.3 spills in, as its words name one.
SPILL_FILE = "duckdb_temp_storage_S160K-0.tmp"

#: Each failure of a spill a table's write is tested with: DuckDB's making of
#: the folder it spills in, its open of a file there and its write of one,
#: each out of room and for an input or output error, in DuckDB's words
#: (``test_confined_reads._duckdbs_error``).
SPILL_FAILURES = [
    pytest.param(says, error, id=f"{says}-{error}")
    for says in ("spill-folder", "spill-open", "spill-write")
    for error in ("ENOSPC", "EIO")
]

#: Each failure of a run's own write of its table: DuckDB's write of the
#: table's file and each failure of a spill (:data:`SPILL_FAILURES`), for
#: each error the store's keep says in words (``codec.NOT_KEPT_NOW``): out
#: of room, past a quota, an input or output error and past the largest file
#: the process may write.
RUN_WRITE_FAILURES = [
    pytest.param(says, error, id=f"{says}-{error}")
    for says in ("table-write", "spill-folder", "spill-open", "spill-write")
    for error in ("ENOSPC", "EDQUOT", "EIO", "EFBIG")
]

#: What a node's code returns in these tests: a table DuckDB writes.
RETURNS_A_TABLE = "    return pd.DataFrame({'a': [1, 2]})\n"


def _codecs_copies(monkeypatch, fails=None):
    """``codec``'s DuckDB, the one each table a frame is written as is
    written with (``codec._write_dataframe_parquet``), whose connections note
    the folder each spills in as it opens, then, at a ``COPY`` of a table to
    a file, the file and that folder, and copy, or with *fails*, ``(says,
    number)``, raise what DuckDB raises when what *says* names fails for the
    error *number*: ``table-write``, its write of the table's file, or a
    spill (:data:`SPILL_FAILURES`). Returns the two lists of what they
    noted."""
    from utk_curio.sandbox.util import codec

    opened, copied = [], []

    class Copying:
        def __init__(self, con):
            self._con = con
            opened.append(self._spills_in())

        def __getattr__(self, attribute):
            return getattr(self._con, attribute)

        def _spills_in(self):
            return self._con.execute("SELECT current_setting('temp_directory')").fetchall()[0][0]

        def execute(self, sql, *args, **kwargs):
            target = re.match(r"COPY \w+ TO '((?:[^']|'')*)'", sql)
            if target:
                spills_in = self._spills_in()
                copied.append((target.group(1).replace("''", "'"), spills_in))
                if fails:
                    says, number = fails
                    if says == "table-write":
                        raise _duckdbs_error("write", copied[-1][0], number)
                    raise _duckdbs_error(
                        "write" if says == "spill-write" else says, os.path.join(spills_in, SPILL_FILE), number,
                        spills_in,
                    )
            return self._con.execute(sql, *args, **kwargs)

    monkeypatch.setattr(codec, "duckdb", _codecs_duckdb(Copying))
    return opened, copied


def _isolated_run(code, scratch):
    """*code* run as a node's in the isolated child, minus its confinement,
    its scratch directory *scratch*."""
    import pandas as pd

    from utk_curio.sandbox.isolation import child

    return child.run_node({"code": code, "scratch_dir": str(scratch), "input": {"kind": "none"}}, lambda: {"pd": pd})


def _in_process_run(code):
    """*code* run as a node's in this process, its output stored."""
    from utk_curio.sandbox.app import worker

    worker._worker_init()
    return worker.execute_code(code, "", "PYTHON_COMPUTATION", "", save_dataset=False)


@pytest.mark.parametrize("named, refused", [
    pytest.param({}, TypeError, id="no-folder"),
    pytest.param({"spill_folder": None}, ValueError, id="none"),
    pytest.param({"spill_folder": ""}, ValueError, id="empty"),
])
def test_a_tables_write_that_names_no_spill_folder_is_refused_before_duckdb_opens(
    tmp_path, monkeypatch, named, refused,
):
    import pandas as pd

    from utk_curio.sandbox.util import codec

    opened, copied = _codecs_copies(monkeypatch)
    path = tmp_path / "out.parquet"

    with pytest.raises(refused):
        codec._write_dataframe_parquet(pd.DataFrame({"a": [1]}), path, **named)

    assert (opened, copied, path.exists()) == ([], [], False)


def test_an_isolated_runs_table_spills_in_the_runs_own_folder(tmp_path, monkeypatch):
    """With isolation on, the DuckDB a node's table is written with spills in
    the run's own scratch directory (``combine.spill_folder``), not in its
    default, ``.tmp`` under the working folder, which for the child is the
    launch folder."""
    import pandas as pd

    from utk_curio.sandbox.reads import combine

    _, copied = _codecs_copies(monkeypatch)
    result = _isolated_run(RETURNS_A_TABLE, tmp_path)

    assert result["ok"], result["stderr"]
    assert copied == [(str(tmp_path / "out.parquet"), combine.spill_folder(str(tmp_path)))]
    assert pd.read_parquet(tmp_path / result["output"]["file"])["a"].tolist() == [1, 2]


@pytest.mark.parametrize("says, error", RUN_WRITE_FAILURES)
def test_an_isolated_run_whose_table_could_not_be_written_or_spill_fails_in_words(
    tmp_path, monkeypatch, says, error,
):
    """With isolation on, a node's table, which DuckDB writes in the run's
    own scratch directory, whose write or spill fails out of room, past a
    quota, for an input or output error or past the largest file the process
    may write, fails the run in the words the store says an output it could
    not keep in (``codec.NOT_KEPT_NOW``), as a run with isolation off does
    (:func:`test_an_in_process_run_whose_table_could_not_be_written_or_spill_fails_in_words`),
    not in DuckDB's."""
    number = getattr(errno, error)
    _codecs_copies(monkeypatch, fails=(says, number))

    result = _isolated_run(RETURNS_A_TABLE, tmp_path)

    assert (result["ok"], result["stderr"], result["output"]) == (
        False, f"This node's output could not be written now: {os.strerror(number)}", None,
    )


def test_a_table_an_in_process_run_stores_spills_beside_its_file(workspace, monkeypatch):
    """With isolation off, the DuckDB a node's table is written into the
    store with spills beside the table's file, in a folder named after it,
    not in its default, ``.tmp`` under the working folder of the sandbox's
    process, which the runs in it share."""
    from utk_curio.sandbox.util import parsers

    _, copied = _codecs_copies(monkeypatch)
    result = _in_process_run(RETURNS_A_TABLE)

    stored = str(parsers._resolve_stored_artifact_path(parsers._stored_artifact_rel_path(result["output"]["path"])))
    assert (result["output"]["dataType"], copied) == ("dataframe", [(stored, f"{stored}.spill")]), result["stderr"]


@pytest.mark.parametrize("says, error", RUN_WRITE_FAILURES)
def test_an_in_process_run_whose_table_could_not_be_written_or_spill_fails_in_words(
    workspace, monkeypatch, says, error,
):
    number = getattr(errno, error)
    _codecs_copies(monkeypatch, fails=(says, number))

    result = _in_process_run(RETURNS_A_TABLE)

    assert (result["stderr"], result["output"]) == (
        f"This node's output could not be written now: {os.strerror(number)}", {"path": "", "dataType": "str"},
    )


def test_a_table_saved_into_the_shared_data_folder_spills_beside_its_file(workspace, monkeypatch):
    import pandas as pd

    from utk_curio.sandbox.util import parsers

    _, copied = _codecs_copies(monkeypatch)
    name = parsers.save_dataset_parquet(pd.DataFrame({"a": [1, 2]}), "dataframe")

    written = str(parsers._shared_data_dir() / name)
    assert copied == [(written, f"{written}.spill")]


@pytest.mark.parametrize("says, error", SPILL_FAILURES)
def test_a_table_that_could_not_spill_beside_its_file_in_the_shared_data_folder_is_not_saved_and_said_in_words(
    workspace, monkeypatch, capsys, says, error,
):
    import pandas as pd

    from utk_curio.sandbox.util import parsers

    number = getattr(errno, error)
    _codecs_copies(monkeypatch, fails=(says, number))
    capsys.readouterr()

    name = parsers.save_dataset_parquet(pd.DataFrame({"a": [1, 2]}), "dataframe")

    assert (name, capsys.readouterr().err) == (
        None,
        "[save_dataset_parquet] Could not save dataset file: "
        f"This node's output could not be written now: {os.strerror(number)}\n",
    )


#: Each route that keeps the rows a page made as a table of the store, and
#: whether it keeps them for a kept run.
STORE_ROUTES = [
    pytest.param("/artifacts/store", False, id="artifacts-store"),
    pytest.param("/artifact-sessions/store", True, id="kept-runs-store"),
]


#: Rows a page made: a table with no geometry, which DuckDB writes, and a geo
#: table, a FeatureCollection, which Arrow writes.
TABLE_ROWS = {"dataType": "dataframe", "data": {"a": [1, 2]}}
GEO_ROWS = {"dataType": "geodataframe", "data": {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [1.0, 2.0]}, "properties": {"a": 1}},
]}}


def _rows_kept_by(route, kept, rows=TABLE_ROWS):
    """*route*'s answer to *rows* a page made, kept for its sign-in, or with
    *kept* for a kept run."""
    from utk_curio.common.kept_sessions import new_session_id
    from utk_curio.sandbox.app import app

    kept_for = new_session_id() if kept else "a-sign-in"
    return app.test_client().post(route, json={"sessionId": kept_for, "value": rows})


def _stored_rows():
    from utk_curio.sandbox.util.db import get_connection

    return get_connection().execute("SELECT count(*) FROM artifacts").fetchone()[0]


@pytest.mark.parametrize("route, kept", STORE_ROUTES)
@pytest.mark.parametrize("says, error", SPILL_FAILURES)
def test_a_store_route_whose_table_could_not_be_written_now_answers_503_in_words(
    workspace, monkeypatch, route, kept, says, error,
):
    """A route that keeps the rows a page made as a table of the store,
    whose write of it DuckDB says failed out of room or for an input or
    output error as it spilled (``codec.TableNotWritten``), answers 503 in
    those words, as a read whose own write failed so is refused, and keeps
    no row."""
    number = getattr(errno, error)
    _codecs_copies(monkeypatch, fails=(says, number))

    response = _rows_kept_by(route, kept)

    assert (response.status_code, response.get_json(), _stored_rows()) == (
        503, {"error": f"This node's output could not be written now: {os.strerror(number)}"}, 0,
    )


@pytest.mark.parametrize("route, kept", STORE_ROUTES)
def test_a_store_route_whose_table_fails_for_another_error_answers_500(workspace, monkeypatch, route, kept):
    """DuckDB's making of the folder it spills in, refused for its
    permissions, is another error than out of room or an input or output
    error: the route answers 500 and keeps no row."""
    _codecs_copies(monkeypatch, fails=("spill-folder", errno.EACCES))

    response = _rows_kept_by(route, kept)

    assert (response.status_code, _stored_rows()) == (500, 0)


#: What a node's code returns in these tests: a geo table, which Arrow writes
#: (``codec._write_geo_parquet``).
RETURNS_A_GEO_TABLE = (
    "    import geopandas as gpd\n"
    "    return gpd.GeoDataFrame({'a': [1, 2]}, geometry=gpd.points_from_xy([0, 1], [0, 1]), crs='EPSG:4326')\n"
)


def _arrows_write_fails(monkeypatch, number):
    """Arrow's write of each table GeoPandas hands it
    (``pyarrow.parquet.write_table``) fails for the error *number*, raised
    as Arrow raises it, with its number and Arrow's words. Returns the list
    of the paths it was to write."""
    import pyarrow.parquet as pq

    tried = []

    def write_table(table, where, *args, **kwargs):
        tried.append(os.fspath(where))
        raise OSError(number, f"Error writing bytes to file. Detail: [errno {number}] {os.strerror(number)}")

    monkeypatch.setattr(pq, "write_table", write_table)
    return tried


@pytest.mark.parametrize("error", ["ENOSPC", "EDQUOT", "EIO", "EFBIG"])
def test_an_isolated_run_whose_geo_table_could_not_be_written_fails_in_words(tmp_path, monkeypatch, error):
    """With isolation on, a node's geo table, which Arrow writes in the run's
    own scratch directory, whose write fails out of room, past a quota, for
    an input or output error or past the largest file the process may write
    fails the run in the words of a table DuckDB could not write now
    (``codec.TableNotWritten``), as with isolation off."""
    number = getattr(errno, error)
    tried = _arrows_write_fails(monkeypatch, number)

    result = _isolated_run(RETURNS_A_GEO_TABLE, tmp_path)

    assert (result["ok"], result["stderr"], result["output"], tried) == (
        False, f"This node's output could not be written now: {os.strerror(number)}", None,
        [str(tmp_path / "out.parquet")],
    )


@pytest.mark.parametrize("error", ["ENOSPC", "EDQUOT", "EIO", "EFBIG"])
def test_an_in_process_run_whose_geo_table_could_not_be_written_fails_in_words(workspace, monkeypatch, error):
    """With isolation off, a node's geo table, which Arrow writes into the
    store, whose write fails out of room, past a quota, for an input or
    output error or past the largest file the process may write fails the
    run in the same words, and the store keeps no row."""
    number = getattr(errno, error)
    tried = _arrows_write_fails(monkeypatch, number)

    result = _in_process_run(RETURNS_A_GEO_TABLE)

    assert (result["stderr"], result["output"], len(tried), _stored_rows()) == (
        f"This node's output could not be written now: {os.strerror(number)}", {"path": "", "dataType": "str"},
        1, 0,
    )


#: What a node's code returns in these tests: a list and a dict, whose JSON
#: an isolated run writes in its own scratch directory
#: (``child.serialize_output``).
RETURNS_JSON = {
    "list": "    return [1, 2, 3]\n",
    "dict": "    return {'a': [1, 2]}\n",
}


def _runs_json_writes_cut_short(monkeypatch, number):
    """Each write of the JSON of an isolated run's list or dict output, in
    the run's own scratch directory (``<slot>.json``), writes half of what it
    is handed, then fails for the error *number*, as a write out of room
    does, opened through ``open`` as ``child`` names it. Returns the list of
    the files it cut short."""
    import builtins

    from utk_curio.sandbox.isolation import child

    real = builtins.open
    cut = []

    class CutShort:
        def __init__(self, handle):
            self._handle = handle

        def write(self, text):
            if not text:
                return 0
            self._handle.write(text[: max(1, len(text) // 2)])
            self._handle.flush()
            raise OSError(number, os.strerror(number))

        def __enter__(self):
            return self

        def __exit__(self, *_raised):
            self._handle.close()
            return False

    def opened(path, mode="r", *args, **kwargs):
        handle = real(path, mode, *args, **kwargs)
        if isinstance(path, (str, os.PathLike)) and "w" in mode and os.fspath(path).endswith(".json"):
            cut.append(Path(path))
            return CutShort(handle)
        return handle

    monkeypatch.setattr(child, "open", opened, raising=False)
    return cut


@pytest.mark.parametrize("error", ["ENOSPC", "EDQUOT", "EIO", "EFBIG"])
@pytest.mark.parametrize("value", list(RETURNS_JSON))
def test_an_isolated_run_whose_json_could_not_be_written_fails_in_words(tmp_path, monkeypatch, value, error):
    """With isolation on, a node's list or dict output, whose JSON the run
    writes in its own scratch directory, whose write fails out of room, past
    a quota, for an input or output error or past the largest file the
    process may write, fails the run in the words the store says an output
    it could not keep in (``codec.TableNotWritten``), as with isolation off
    (``test_artifact_keep.py``), not with a traceback."""
    number = getattr(errno, error)
    cut = _runs_json_writes_cut_short(monkeypatch, number)

    result = _isolated_run(RETURNS_JSON[value], tmp_path)

    assert (result["ok"], result["stderr"], result["output"], cut) == (
        False, f"This node's output could not be written now: {os.strerror(number)}", None, [tmp_path / "out.json"],
    )


@pytest.mark.parametrize("returns", ["table", "geo-table", "json"])
def test_an_isolated_run_whose_output_is_refused_for_another_error_fails_with_its_traceback(
    tmp_path, monkeypatch, returns,
):
    """With isolation on, a node's output whose write in the run's own
    scratch directory is refused for its folder's permissions, its table's
    by DuckDB, its geo table's by Arrow or its JSON's, is another error than
    those the store says in words: the run fails with its traceback, which
    names the error."""
    number = errno.EACCES
    if returns == "table":
        _codecs_copies(monkeypatch, fails=("table-write", number))
        code = RETURNS_A_TABLE
    elif returns == "geo-table":
        _arrows_write_fails(monkeypatch, number)
        code = RETURNS_A_GEO_TABLE
    else:
        _runs_json_writes_cut_short(monkeypatch, number)
        code = RETURNS_JSON["list"]

    result = _isolated_run(code, tmp_path)

    assert (
        result["ok"], result["stderr"].startswith("Traceback (most recent call last):"),
        os.strerror(number) in result["stderr"], result["output"],
    ) == (False, True, True, None)


@pytest.mark.parametrize("route, kept", STORE_ROUTES)
@pytest.mark.parametrize("error", ["ENOSPC", "EIO"])
def test_a_store_route_whose_geo_table_could_not_be_written_now_answers_503_in_words(
    workspace, monkeypatch, route, kept, error,
):
    """A route that keeps the rows a page made as a geo table of the store,
    whose write Arrow says failed out of room or for an input or output
    error, answers 503 in the words of a table not written now, and keeps no
    row."""
    number = getattr(errno, error)
    tried = _arrows_write_fails(monkeypatch, number)

    response = _rows_kept_by(route, kept, GEO_ROWS)

    assert (response.status_code, response.get_json(), len(tried), _stored_rows()) == (
        503, {"error": f"This node's output could not be written now: {os.strerror(number)}"}, 1, 0,
    )


@pytest.mark.parametrize("route, kept", STORE_ROUTES)
def test_a_store_route_whose_geo_table_fails_for_another_error_answers_500(workspace, monkeypatch, route, kept):
    """Arrow's write of a geo table refused for its folder's permissions is
    another error than out of room or an input or output error: it is raised
    as it is, and the route answers 500 and keeps no row."""
    _arrows_write_fails(monkeypatch, errno.EACCES)

    response = _rows_kept_by(route, kept, GEO_ROWS)

    assert (response.status_code, _stored_rows()) == (500, 0)


@pytest.mark.parametrize("error", ["ENOSPC", "EIO"])
def test_a_geo_table_that_could_not_be_written_into_the_shared_data_folder_is_not_saved_and_said_in_words(
    workspace, monkeypatch, capsys, error,
):
    """A geo table saved into the shared data folder, which Arrow writes,
    whose write fails out of room or for an input or output error is not
    saved, and is said in the words of a table not written now
    (``codec.TableNotWritten``), as a table DuckDB could not write there."""
    from utk_curio.sandbox.util import parsers

    number = getattr(errno, error)
    tried = _arrows_write_fails(monkeypatch, number)
    capsys.readouterr()

    name = parsers.save_dataset_parquet(_a_geo_table(), "geodataframe")

    assert (name, capsys.readouterr().err, len(tried)) == (
        None,
        "[save_dataset_parquet] Could not save dataset file: "
        f"This node's output could not be written now: {os.strerror(number)}\n",
        1,
    )


def test_a_geo_table_the_shared_data_folder_refuses_for_another_error_is_said_in_arrows_words(
    workspace, monkeypatch, capsys,
):
    """Arrow's write of a geo table into the shared data folder refused for
    its folder's permissions is another error than out of room or an input
    or output error: the table is not saved, and is said in Arrow's words."""
    from utk_curio.sandbox.util import parsers

    number = errno.EACCES
    _arrows_write_fails(monkeypatch, number)
    capsys.readouterr()

    name = parsers.save_dataset_parquet(_a_geo_table(), "geodataframe")

    assert (name, capsys.readouterr().err) == (
        None,
        "[save_dataset_parquet] Could not save dataset file: "
        f"[Errno {number}] Error writing bytes to file. Detail: [errno {number}] {os.strerror(number)}\n",
    )


#: Each write of a save into the shared data folder that fails after it wrote
#: part of its file (``parsers.save_dataset_parquet``): DuckDB's of a table,
#: Arrow's of a geo table, and the write of the sidecar that decodes a
#: table's object columns, each out of room and for another error, a file
#: grown past the largest size it may have.
PARTIAL_SAVES = [
    pytest.param(where, error, id=f"{where}-{error}")
    for where in ("table", "geo-table", "sidecar")
    for error in ("ENOSPC", "EFBIG")
]


def _a_save_fails_after_part_of(monkeypatch, where, number):
    """The write *where* names fails for the error *number* after it wrote
    part of its file, raised as its writer raises it: DuckDB's ``COPY`` of a
    table (``codec._write_dataframe_parquet``) in DuckDB's words, as it
    writes the table's file or, for ``spill``, once it also spilled part of
    the table in the folder it spills in, its write of the file there
    failing; Arrow's write of a geo table (``codec._write_geo_parquet``) in
    Arrow's; and Python's write of the decode sidecar in the C library's.
    Each leaves what it wrote, as a writer that does not take back its own
    part would. Returns the list of the files it wrote part of."""
    import pyarrow.parquet as pq

    from utk_curio.sandbox.util import codec

    parts = []

    def part_of(path, data):
        Path(path).write_bytes(data)
        parts.append(Path(path))

    if where in ("table", "spill"):
        class Copying:
            def __init__(self, con):
                self._con = con

            def __getattr__(self, attribute):
                return getattr(self._con, attribute)

            def execute(self, sql, *args, **kwargs):
                target = re.match(r"COPY \w+ TO '((?:[^']|'')*)'", sql)
                if not target:
                    return self._con.execute(sql, *args, **kwargs)
                path = target.group(1).replace("''", "'")
                part_of(path, b"PAR1")
                if where == "spill":
                    spills_in = Path(self._con.execute("SELECT current_setting('temp_directory')").fetchall()[0][0])
                    spills_in.mkdir(exist_ok=True)
                    path = spills_in / SPILL_FILE
                    part_of(path, bytes(1024))
                raise _duckdbs_error("write", path, number)

        monkeypatch.setattr(codec, "duckdb", _codecs_duckdb(Copying))
    elif where == "geo-table":
        def write_table(table, path, *args, **kwargs):
            part_of(path, b"PAR1")
            raise OSError(number, f"Error writing bytes to file. Detail: [errno {number}] {os.strerror(number)}")

        monkeypatch.setattr(pq, "write_table", write_table)
    else:
        write_text = Path.write_text

        def sidecars_write(path, text, *args, **kwargs):
            if not path.name.endswith(codec.PARQUET_DECODE_SIDECAR_SUFFIX):
                return write_text(path, text, *args, **kwargs)
            part_of(path, text[: len(text) // 2].encode("utf-8"))
            raise OSError(number, os.strerror(number))

        monkeypatch.setattr(Path, "write_text", sidecars_write)
    return parts


@pytest.mark.parametrize("where, error", PARTIAL_SAVES)
def test_a_save_into_the_shared_data_folder_that_fails_after_part_of_a_file_keeps_nothing(
    workspace, monkeypatch, capsys, where, error,
):
    """A table saved into the shared data folder whose write fails after it
    wrote part of a file, its table's, its geo table's or its sidecar's, out
    of room or for another error, is not saved and keeps nothing: what it
    wrote goes as it fails, not at the store's sweep."""
    import pandas as pd

    from utk_curio.sandbox.util import parsers

    saved = {
        "table": (pd.DataFrame({"a": [1, 2]}), "dataframe"),
        "geo-table": (_a_geo_table(), "geodataframe"),
        "sidecar": (pd.DataFrame({"a": [1, 2], "tags": [{"b": 1}, {"c": 2}]}), "dataframe"),
    }[where]
    parts = _a_save_fails_after_part_of(monkeypatch, where, getattr(errno, error))
    data = parsers._shared_data_dir()
    capsys.readouterr()

    name = parsers.save_dataset_parquet(*saved)

    left = sorted(path.name for path in data.iterdir() if path.is_file() and "_output.parquet" in path.name)
    assert (name, left, [part.parent for part in parts]) == (None, [], [data])
    assert capsys.readouterr().err.startswith("[save_dataset_parquet] Could not save dataset file: ")


#: Each write of a table into the store (``parsers.save_to_duckdb``) that
#: fails after it wrote part of a file (:func:`_a_save_fails_after_part_of`),
#: with the files it wrote part of under ``artifacts/``: DuckDB's of a table,
#: DuckDB's of a table it spilled part of beside its file, and Arrow's of a
#: geo table.
PARTIAL_STORES = {
    "table": ["<id>.parquet"],
    "spill": ["<id>.parquet", f"<id>.parquet.spill/{SPILL_FILE}"],
    "geo-table": ["<id>.parquet"],
}


@pytest.mark.parametrize("route, kept", STORE_ROUTES)
@pytest.mark.parametrize("where", list(PARTIAL_STORES))
@pytest.mark.parametrize("error", ["ENOSPC", "EDQUOT", "EIO", "EFBIG"])
def test_a_store_route_whose_table_fails_after_part_of_a_file_keeps_nothing(
    workspace, monkeypatch, route, kept, where, error,
):
    """A route that keeps the rows a page made as a table of the store,
    whose write fails after it wrote part of a file, the table's or one
    DuckDB spilled part of it in, out of room, past a quota, for an input or
    output error or past the largest file the process may write, answers 503
    in words (``codec.NOT_KEPT_NOW``). It keeps no row and nothing of the
    table: what the write left goes as it fails, whether its writer takes it
    back or not, not at the store's sweep."""
    from utk_curio.sandbox.util import parsers

    number = getattr(errno, error)
    parts = _a_save_fails_after_part_of(monkeypatch, where, number)
    artifacts = parsers._shared_data_dir() / "artifacts"

    response = _rows_kept_by(route, kept, GEO_ROWS if where == "geo-table" else TABLE_ROWS)

    said = {"error": f"This node's output could not be written now: {os.strerror(number)}"}
    stem = parts[0].name.split(".")[0] if parts else None
    written = [part.relative_to(artifacts).as_posix().replace(stem, "<id>") for part in parts]
    left = sorted(path.name for path in artifacts.iterdir())
    assert ((response.status_code, response.get_json()), _stored_rows(), written, left) == (
        (503, said), 0, PARTIAL_STORES[where], [],
    )


def _a_rows_write_fails(monkeypatch, number):
    """The store's commit of the row that names a table it wrote
    (``parsers.save_to_duckdb``) fails for the error *number*, raised as
    DuckDB raises it when its commit cannot write the store's log (measured
    on macOS, DuckDB 1.5.3, with a file grown past the largest size the
    process may write): at the ``COMMIT`` of a transaction, which then has
    ended, or, with none open, at the ``INSERT`` DuckDB commits on its own,
    which then adds no row. Returns the list of the rows each table's file
    held as its row was asked."""
    import duckdb
    import pyarrow.parquet as pq

    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.db import STORE_FILE

    asked, begun = [], []
    connection = parsers.get_connection

    def refused():
        log = parsers._shared_data_dir() / f"{STORE_FILE}.wal"
        return duckdb.TransactionException(
            f'TransactionContext Error: Failed to commit: Could not write file "{log}": {os.strerror(number)}'
        )

    class Refusing:
        def __init__(self, con):
            self._con = con

        def __getattr__(self, attribute):
            return getattr(self._con, attribute)

        def execute(self, sql, *args, **kwargs):
            statement = sql.strip().upper()
            if statement.startswith("BEGIN"):
                begun.append(sql)
            elif statement == "COMMIT" and begun:
                begun.clear()
                self._con.execute("ROLLBACK")
                raise refused()
            elif statement.startswith("INSERT INTO ARTIFACTS"):
                tables = [value for value in args[0] if isinstance(value, str) and value.endswith(".parquet")]
                asked.extend(pq.read_metadata(parsers._resolve_stored_artifact_path(name)).num_rows for name in tables)
                if not begun:
                    raise refused()
            return self._con.execute(sql, *args, **kwargs)

    monkeypatch.setattr(parsers, "get_connection", lambda: Refusing(connection()))
    return asked


@pytest.mark.parametrize("error", ["ENOSPC", "EDQUOT", "EIO", "EFBIG"])
@pytest.mark.parametrize("table", ["table", "geo-table"])
def test_a_table_the_store_wrote_whole_whose_row_could_not_be_written_keeps_nothing(
    workspace, monkeypatch, table, error,
):
    """A table the store wrote whole, a table DuckDB writes or a geo table
    Arrow writes, whose row's write then fails, as DuckDB's commit of it
    fails out of room, past a quota, for an input or output error or past
    the largest file the process may write, is not kept, and nothing of it
    stays: its file goes as the save fails, not at the store's sweep, as no
    row names it. The save raises ``codec.TableNotWritten``, in whose words a
    route answers 503 and a run fails."""
    import pandas as pd

    from utk_curio.sandbox.util import parsers
    from utk_curio.sandbox.util.codec import TableNotWritten

    number = getattr(errno, error)
    asked = _a_rows_write_fails(monkeypatch, number)
    artifacts = parsers._shared_data_dir() / "artifacts"

    with pytest.raises(TableNotWritten) as unkept:
        parsers.save_to_duckdb(_a_geo_table() if table == "geo-table" else pd.DataFrame({"a": [1, 2]}))

    assert (str(unkept.value), asked, _stored_rows(), sorted(path.name for path in artifacts.iterdir())) == (
        f"This node's output could not be written now: {os.strerror(number)}", [2], 0, [],
    )


# ---------------------------------------------------------------------------
# Where node code's own DuckDB spills (node_code_environment.duckdb_spills_in),
# and, with isolation off, the folders processes that ended left, which the
# sandbox's start removes (account_folders.remove_spill_leftovers); under
# isolation, test_isolation_linux.py
# ---------------------------------------------------------------------------

#: The rows of a table bigger than the memory a DuckDB database of a node's
#: code may hold in these tests, 32 MB and one thread, which DuckDB keeps in
#: spill files while the database is open: 32 MB of them, measured on macOS
#: (DuckDB 1.5.3 and 2.0.1).
SPILLED_ROWS = 1_500_000

#: A node's code whose DuckDB databases spill: one it opens and the module's
#: default connection, each holding such a table. It returns the spill files
#: of each, as DuckDB lists them, the rows of a sort of the table, which
#: spills too, the folder a connection of its own names to spill in, the rows
#: of a frame its query names, and its working folder, then closes what it
#: opened and drops the default's table.
SPILLS_IN_TWO_DATABASES = r'''
    frame = pd.DataFrame({'a': [1, 2, 3]})
    table = "CREATE OR REPLACE TABLE big AS SELECT i, md5(i::VARCHAR) AS h FROM range(ROWS) t(i)"
    files = "SELECT path FROM duckdb_temporary_files()"
    own = duckdb.connect(config={'memory_limit': '32MB', 'threads': 1})
    own.execute(table)
    duckdb.execute("SET memory_limit = '32MB'")
    duckdb.execute("SET threads = 1")
    duckdb.execute(table)
    named = duckdb.connect(config={'temp_directory': os.path.join(os.getcwd(), 'its-own-folder')})
    said = {
        'own': [path for (path,) in own.execute(files).fetchall()],
        'default': [path for (path,) in duckdb.sql(files).fetchall()],
        'sorted': own.execute('SELECT count(*) FROM (SELECT * FROM big ORDER BY h)').fetchall()[0][0],
        'named': named.execute("SELECT current_setting('temp_directory')").fetchall()[0][0],
        'by name': duckdb.sql('SELECT count(*) FROM frame').fetchall()[0][0],
        'cwd': os.getcwd(),
    }
    own.close()
    named.close()
    duckdb.execute('DROP TABLE big')
    return said
'''.replace("ROWS", str(SPILLED_ROWS))


def spill_folders(files):
    """The folders DuckDB's spill files *files* are in, each once."""
    return sorted({os.path.dirname(path) for path in files})


def named_as_node_codes(folder):
    """Whether *folder* is named as the folder a database of node code's
    spills in is (``node_code_environment.NODE_SPILL_FOLDER``)."""
    from utk_curio.common.node_code_environment import NODE_SPILL_FOLDER

    return os.path.basename(folder).startswith(NODE_SPILL_FOLDER)


def node_spill_folders(said):
    """The folder that holds the spill folders of the two databases *said*
    lists (:data:`SPILLS_IN_TWO_DATABASES`), or None when no one folder holds
    both, and whether each database spilled in one folder of its own, named
    as node code's are (:func:`named_as_node_codes`)."""
    own, default = spill_folders(said["own"]), spill_folders(said["default"])
    apart = len(own) == len(default) == 1 and own != default and all(map(named_as_node_codes, own + default))
    holders = {os.path.realpath(os.path.dirname(folder)) for folder in own + default}
    return (holders.pop() if len(holders) == 1 else None), apart


#: A node's code that keeps a table in DuckDB's default connection, which
#: lives from run to run in the sandbox's process with isolation off.
KEEPS_A_TABLE = '''
    duckdb.execute("CREATE TABLE kept AS SELECT 7 AS a")
    return 1
'''

#: :data:`SPILLS_IN_TWO_DATABASES`, which also says what the table
#: :data:`KEEPS_A_TABLE` kept holds.
SPILLS_AND_READS_THE_KEPT_TABLE = SPILLS_IN_TWO_DATABASES.replace(
    "    return said\n", "    said['kept'] = duckdb.sql('SELECT a FROM kept').fetchall()[0][0]\n    return said\n",
)

#: A node's code whose default connection spills: a table bigger than its
#: memory made at a small ``memory_limit``, then dropped. It returns the
#: folders of its spill files, as DuckDB lists them, and the folder its
#: ``temp_directory`` names.
SPILLS_THE_DEFAULT = r'''
    duckdb.execute("SET memory_limit = '32MB'")
    duckdb.execute("SET threads = 1")
    duckdb.execute("CREATE OR REPLACE TABLE big AS SELECT i, md5(i::VARCHAR) AS h FROM range(ROWS) t(i)")
    files = [path for (path,) in duckdb.sql("SELECT path FROM duckdb_temporary_files()").fetchall()]
    duckdb.execute("DROP TABLE big")
    return {
        'folders': sorted({os.path.dirname(path) for path in files}),
        'spills in': duckdb.sql("SELECT current_setting('temp_directory')").fetchall()[0][0],
    }
'''.replace("ROWS", str(SPILLED_ROWS))

#: :data:`SPILLS_THE_DEFAULT`, which also says what the table
#: :data:`KEEPS_A_TABLE` kept holds.
SPILLS_THE_DEFAULT_AND_READS_THE_KEPT_TABLE = SPILLS_THE_DEFAULT.replace(
    "    return {\n", "    return {\n        'kept': duckdb.sql('SELECT a FROM kept').fetchall()[0][0],\n",
)

#: A node's code that reads the table an earlier node kept in the default
#: connection, and says the folder the default's ``temp_directory`` names.
READS_THE_KEPT_TABLE = '''
    return {
        'kept': duckdb.sql("SELECT a FROM kept").fetchall()[0][0],
        'spills in': duckdb.sql("SELECT current_setting('temp_directory')").fetchall()[0][0],
    }
'''

#: A node's code that closes DuckDB's default connection.
CLOSES_THE_DEFAULT = '''
    duckdb.close()
    return 1
'''

#: A node's code that keeps a table in the default connection, then locks
#: the connection's configuration, which DuckDB then changes no more.
KEEPS_A_TABLE_AND_LOCKS_ITS_CONFIGURATION = '''
    duckdb.execute("CREATE TABLE kept AS SELECT 7 AS a")
    duckdb.execute("SET lock_configuration = true")
    return 1
'''

#: A node's code that imports DuckDB's ``sql`` by name, which the later
#: nodes of its dataflow find as it imported it, then has the default
#: connection spill (:data:`SPILLS_THE_DEFAULT`).
IMPORTS_SQL_AND_SPILLS_THE_DEFAULT = "    from duckdb import sql\n" + SPILLS_THE_DEFAULT

#: A node's code that imports DuckDB's ``sql`` by name, then closes the
#: default connection.
IMPORTS_SQL_AND_CLOSES_THE_DEFAULT = '''
    from duckdb import sql
    duckdb.close()
    return 1
'''

#: A node's code that keeps a table through the ``sql`` an earlier node of
#: its dataflow imported.
KEEPS_A_TABLE_THROUGH_THE_IMPORTED_SQL = '''
    sql("CREATE TABLE kept AS SELECT 8 AS a")
    return 1
'''

#: A node's code that opens a DuckDB connection and keeps it in a module of
#: its own, as a library keeps one for its later calls, from run to run.
KEEPS_A_CONNECTION = '''
    import sys
    import types
    cache = sys.modules.setdefault('a_librarys_cache', types.ModuleType('a_librarys_cache'))
    cache.con = duckdb.connect()
    return 1
'''

#: :data:`KEEPS_A_CONNECTION`, whose connection spills as it is opened: it
#: returns the rows of its table and the folders of its spill files, then
#: drops the table, so DuckDB removes those files and a later spill writes
#: new ones.
KEEPS_A_CONNECTION_THAT_SPILLED = r'''
    import sys
    import types
    cache = sys.modules.setdefault('a_librarys_cache', types.ModuleType('a_librarys_cache'))
    cache.con = duckdb.connect(config={'memory_limit': '32MB', 'threads': 1})
    cache.con.execute("CREATE TABLE big AS SELECT i, md5(i::VARCHAR) AS h FROM range(ROWS) t(i)")
    files = [path for (path,) in cache.con.execute("SELECT path FROM duckdb_temporary_files()").fetchall()]
    rows = cache.con.execute("SELECT count(*) FROM big").fetchall()[0][0]
    cache.con.execute("DROP TABLE big")
    return {'rows': rows, 'folders': sorted({os.path.dirname(path) for path in files})}
'''.replace("ROWS", str(SPILLED_ROWS))

#: A node's code whose query spills in the connection an earlier node kept
#: (:data:`KEEPS_A_CONNECTION`): it returns the rows of the table it made and
#: the folders of its spill files.
SPILLS_IN_THE_KEPT_CONNECTION = r'''
    import sys
    con = sys.modules['a_librarys_cache'].con
    con.execute("SET memory_limit = '32MB'")
    con.execute("SET threads = 1")
    con.execute("CREATE TABLE later AS SELECT i, md5(i::VARCHAR) AS h FROM range(ROWS) t(i)")
    files = [path for (path,) in con.execute("SELECT path FROM duckdb_temporary_files()").fetchall()]
    return {
        'rows': con.execute("SELECT count(*) FROM later").fetchall()[0][0],
        'folders': sorted({os.path.dirname(path) for path in files}),
    }
'''.replace("ROWS", str(SPILLED_ROWS))

#: A node's code that keeps the file database ``PATH`` open in a module of
#: its own, as a library does, and returns what its table holds.
KEEPS_A_FILE_DATABASE_OPEN = '''
    import sys
    import types
    cache = sys.modules.setdefault('a_librarys_cache', types.ModuleType('a_librarys_cache'))
    cache.con = duckdb.connect(PATH)
    return cache.con.execute("SELECT a FROM t").fetchall()[0][0]
'''

#: A node's code that opens two connections to the file database ``PATH``,
#: closes them, and returns what its table holds, as each read it.
OPENS_THE_FILE_DATABASE_TWICE = '''
    con, other = duckdb.connect(PATH), duckdb.connect(PATH)
    said = [con.execute("SELECT a FROM t").fetchall()[0][0], other.execute("SELECT a FROM t").fetchall()[0][0]]
    con.close()
    other.close()
    return said
'''

#: A node's code that closes the connection an earlier node kept, and the
#: default connection.
CLOSES_THE_KEPT_CONNECTION = '''
    import sys
    sys.modules.pop('a_librarys_cache').con.close()
    duckdb.close()
    return 1
'''

#: The sandbox's process with isolation off, as a script: it runs each
#: node's code of the JSON list ``argv[1]`` in turn, in the launch folder
#: ``argv[2]``, as ``/exec`` runs the nodes of one dataflow
#: (``worker.execute_code``), each run's top-level imports found by the runs
#: after it, and prints what each run said, what the folder that holds the
#: runs' scratch folders held once it ended, and whether the launch folder
#: then held ``.tmp``, where DuckDB spills by default. A process of its own,
#: so no DuckDB database of a test's is open in the suite's process, nor
#: another test's in this one.
RUNS_IN_ITS_PROCESS = """
import json
import os
import sys

from utk_curio.sandbox.app import worker
from utk_curio.sandbox.isolation import exec_folders
from utk_curio.sandbox.util.db import init_db
from utk_curio.sandbox.util.parsers import _shared_data_dir, load_from_duckdb

init_db()
worker._worker_init()
scratch = exec_folders.scratch_base(str(_shared_data_dir()))
runs = []
for code in json.loads(sys.argv[1]):
    result = worker.execute_code(
        code, "", "PYTHON_COMPUTATION", "", launch_dir=sys.argv[2], save_dataset=False, imports_session="a dataflow",
    )
    said = load_from_duckdb(result["output"]["path"]) if result["output"]["path"] else None
    left = sorted(os.listdir(scratch)) if os.path.isdir(scratch) else []
    tmp = os.path.exists(os.path.join(sys.argv[2], ".tmp"))
    runs.append({"stderr": result["stderr"], "said": said, "left": left, "tmp": tmp})
print(json.dumps(runs))
"""


def runs_in_its_process(tmp_path, *codes, env=None):
    """Each node's code of *codes* run in turn in a sandbox's process with
    isolation off (:data:`RUNS_IN_ITS_PROCESS`), launched from ``launch`` in
    *tmp_path*, its shared data folder ``data`` there, the variables *env*
    holds set in its environment: a list of what each run wrote to stderr,
    what it returned, what the folder that holds the runs' scratch folders
    held once it ended and whether the launch folder then held ``.tmp``;
    then the launch folder and that folder, each as a real path."""
    import json
    import subprocess
    import sys

    from utk_curio.sandbox.isolation import exec_folders

    launch = tmp_path / "launch"
    launch.mkdir()
    checkout = str(PACKAGE.parent)
    environment = dict(
        os.environ, CURIO_LAUNCH_CWD=str(launch), CURIO_SHARED_DATA=str(tmp_path / "data"),
        PYTHONPATH=os.pathsep.join(path for path in (checkout, os.environ.get("PYTHONPATH")) if path),
        **(env or {}),
    )
    ran = subprocess.run(
        [sys.executable, "-c", RUNS_IN_ITS_PROCESS, json.dumps(codes), str(launch)],
        env=environment, capture_output=True, text=True, timeout=600,
    )
    assert ran.returncode == 0, ran.stderr[-3000:]
    runs = json.loads(ran.stdout.strip().splitlines()[-1])
    return runs, os.path.realpath(launch), os.path.realpath(exec_folders.scratch_base(str(tmp_path / "data")))


def said_of(run, what):
    """What *run* returned under *what*, or None when it returned no dict."""
    return run["said"].get(what) if isinstance(run["said"], dict) else None


def a_folder_of_its_own_in(folder, base):
    """Whether *folder* is named as node code's are and is in *base*."""
    return (os.path.dirname(os.path.realpath(folder)), named_as_node_codes(folder)) == (base, True)


def test_with_isolation_off_each_duckdb_database_a_nodes_code_opens_spills_in_a_folder_of_its_own_while_it_is_open(
    tmp_path,
):
    """With isolation off, a node's code runs in the sandbox's process, and
    each DuckDB database it opened spilled, by DuckDB's default, in ``.tmp``
    under the working folder, which every run in the process shares. Each
    now spills in a folder of its own, named for it, in the folder that holds
    the runs' scratch folders, which DuckDB makes at its first spill and
    removes as it closes: a connection the run closed leaves no folder. The
    default connection lives on from run to run, its tables with it, as
    before, and spills in the same folder in the next run, until it closes.
    A folder the code names is kept, the working folder is the same, and
    DuckDB still finds a frame a query names in the code's variables."""
    runs, launch, base = runs_in_its_process(
        tmp_path, KEEPS_A_TABLE, SPILLS_AND_READS_THE_KEPT_TABLE, SPILLS_THE_DEFAULT_AND_READS_THE_KEPT_TABLE,
        CLOSES_THE_DEFAULT,
    )

    kept, spilled, again, closed = runs
    assert [run["stderr"] for run in runs] == ["", "", "", ""], [run["stderr"][-2000:] for run in runs]
    assert (kept["said"], kept["left"]) == (1, []), kept
    said = spilled["said"]
    assert node_spill_folders(said) == (base, True), said
    assert (said["sorted"], said["named"], said["by name"], said["cwd"], said["kept"]) == (
        SPILLED_ROWS, os.path.join(launch, "its-own-folder"), 3, launch, 7,
    )
    default = spill_folders(said["default"])[0]
    # The connection the run closed left no folder; the default's is there
    # while the default is open.
    assert spilled["left"] == [os.path.basename(default)], (spilled["left"], said)
    # The next run's default is the same, its table still there, and it
    # spills in the same folder.
    assert (again["said"], again["left"]) == (
        {"kept": 7, "folders": [default], "spills in": default}, [os.path.basename(default)],
    )
    # Once the default closes its folder is gone, and no run spilled in the
    # launch folder.
    assert (closed["said"], closed["left"]) == (1, []), closed
    assert [run["tmp"] for run in runs] == [False] * 4, runs


def test_a_table_the_default_connection_keeps_is_there_for_a_later_node_after_another_spilled_in_it(tmp_path):
    """With isolation off, DuckDB's default connection lives from run to run
    in the sandbox's process, and so do its tables, as before: a table one
    node keeps there is still there for a third node after a second node's
    query spilled in it. It spilled in a folder of its own, named for it, in
    the folder that holds the runs' scratch folders, which is there as long
    as the default is open."""
    runs, launch, base = runs_in_its_process(
        tmp_path, KEEPS_A_TABLE, SPILLS_THE_DEFAULT, READS_THE_KEPT_TABLE, CLOSES_THE_DEFAULT,
    )

    kept, spilled, read, closed = runs
    assert (read["stderr"][-2000:], said_of(read, "kept")) == ("", 7)
    assert [run["stderr"] for run in runs] == ["", "", "", ""], [run["stderr"][-2000:] for run in runs]
    folders = spilled["said"]["folders"]
    assert [a_folder_of_its_own_in(folder, base) for folder in folders] == [True], folders
    assert (spilled["said"]["spills in"], read["said"]["spills in"]) == (folders[0], folders[0])
    assert [run["left"] for run in runs] == [[], [os.path.basename(folders[0])], [os.path.basename(folders[0])], []]


def test_a_table_kept_in_a_default_connection_whose_configuration_the_code_locked_is_there_for_the_next_node(
    tmp_path,
):
    """With isolation off, a table a node keeps in DuckDB's default
    connection is there for the next node, as before, after the node locked
    the connection's configuration (``lock_configuration``): the connection
    is the same in the next run, with the folder of its own it was given."""
    runs, launch, base = runs_in_its_process(
        tmp_path, KEEPS_A_TABLE_AND_LOCKS_ITS_CONFIGURATION, READS_THE_KEPT_TABLE, CLOSES_THE_DEFAULT,
    )

    locked, read, closed = runs
    assert (read["stderr"][-2000:], said_of(read, "kept")) == ("", 7)
    assert [run["stderr"] for run in runs] == ["", "", ""], [run["stderr"][-2000:] for run in runs]
    assert a_folder_of_its_own_in(read["said"]["spills in"], base), read["said"]
    assert [run["left"] for run in runs] == [[], [], []]


def test_a_table_kept_through_an_imported_sql_after_the_default_spilled_is_there_for_a_later_node(tmp_path):
    """With isolation off, the nodes of a dataflow find DuckDB's ``sql`` as
    an earlier node imported it by name, which reaches the default
    connection. A table a node keeps through it, after another node had the
    default spill, is there for a later node's ``duckdb.sql``, as before:
    the default is the same one throughout, in the same folder of its own."""
    runs, launch, base = runs_in_its_process(
        tmp_path, IMPORTS_SQL_AND_SPILLS_THE_DEFAULT, KEEPS_A_TABLE_THROUGH_THE_IMPORTED_SQL, READS_THE_KEPT_TABLE,
        CLOSES_THE_DEFAULT,
    )

    spilled, kept, read, closed = runs
    assert (read["stderr"][-2000:], said_of(read, "kept")) == ("", 8)
    assert [run["stderr"] for run in runs] == ["", "", "", ""], [run["stderr"][-2000:] for run in runs]
    folders = spilled["said"]["folders"]
    assert [a_folder_of_its_own_in(folder, base) for folder in folders] == [True], folders
    assert read["said"]["spills in"] == folders[0], read["said"]
    assert [run["left"] for run in runs] == [[os.path.basename(folders[0])]] * 3 + [[]]


def test_a_table_kept_through_an_imported_sql_after_the_code_closed_the_default_is_there_for_a_later_node(
    tmp_path,
):
    """With isolation off, a node imports DuckDB's ``sql`` by name and closes
    the default connection; the next node keeps a table through that
    ``sql``, which reaches the default DuckDB opens again. The table is
    there for a later node's ``duckdb.sql``, as before, which finds that
    default given a folder of its own."""
    runs, launch, base = runs_in_its_process(
        tmp_path, IMPORTS_SQL_AND_CLOSES_THE_DEFAULT, KEEPS_A_TABLE_THROUGH_THE_IMPORTED_SQL, READS_THE_KEPT_TABLE,
        CLOSES_THE_DEFAULT,
    )

    closed_first, kept, read, closed = runs
    assert (read["stderr"][-2000:], said_of(read, "kept")) == ("", 8)
    assert [run["stderr"] for run in runs] == ["", "", "", ""], [run["stderr"][-2000:] for run in runs]
    assert a_folder_of_its_own_in(read["said"]["spills in"], base), read["said"]
    assert [run["left"] for run in runs] == [[], [], [], []]


def test_a_connection_a_library_keeps_from_an_earlier_run_spills_in_a_later_one(tmp_path):
    """With isolation off, a connection a node's code opens can outlive its
    run, kept by a library for its later calls. A later run's query that
    spills in it returns its rows, as before: it spills in the folder of its
    own it was given, which outlives the run, and goes as it closes."""
    runs, launch, base = runs_in_its_process(
        tmp_path, KEEPS_A_CONNECTION, SPILLS_IN_THE_KEPT_CONNECTION, CLOSES_THE_KEPT_CONNECTION,
    )

    kept, spilled, closed = runs
    assert (spilled["stderr"][-2000:], said_of(spilled, "rows")) == ("", SPILLED_ROWS)
    assert [run["stderr"] for run in runs] == ["", "", ""], [run["stderr"][-2000:] for run in runs]
    folders = spilled["said"]["folders"]
    assert [a_folder_of_its_own_in(folder, base) for folder in folders] == [True], folders
    assert [run["left"] for run in runs] == [[], [os.path.basename(folders[0])], []]


def test_a_connection_a_library_keeps_after_it_spilled_spills_again_in_a_later_run(tmp_path):
    """With isolation off, a connection a library keeps from a run in which
    it spilled spills again in a later run, and returns its rows, as before:
    both runs spill in the one folder of its own it was given, which is
    there while it is open."""
    runs, launch, base = runs_in_its_process(
        tmp_path, KEEPS_A_CONNECTION_THAT_SPILLED, SPILLS_IN_THE_KEPT_CONNECTION, CLOSES_THE_KEPT_CONNECTION,
    )

    first, spilled, closed = runs
    assert (spilled["stderr"][-2000:], said_of(spilled, "rows")) == ("", SPILLED_ROWS)
    assert [run["stderr"] for run in runs] == ["", "", ""], [run["stderr"][-2000:] for run in runs]
    folders = first["said"]["folders"]
    assert [a_folder_of_its_own_in(folder, base) for folder in folders] == [True], folders
    assert (first["said"]["rows"], spilled["said"]["folders"]) == (SPILLED_ROWS, folders)
    assert [run["left"] for run in runs] == [[os.path.basename(folders[0])]] * 2 + [[]]


def test_a_file_database_a_library_keeps_open_from_an_earlier_run_opens_again_in_a_later_one(tmp_path):
    """With isolation off, a library can keep a file database a node's code
    opened from one run to the next. A later run's code opens the same file,
    twice at once, and reads it, as before: each connection to it names the
    same folder to spill in, which DuckDB asks of every connection to one
    database."""
    import duckdb

    database = tmp_path / "kept.duckdb"
    made = duckdb.connect(str(database))
    made.execute("CREATE TABLE t AS SELECT 5 AS a")
    made.close()
    path = repr(str(database))

    runs, launch, base = runs_in_its_process(
        tmp_path, KEEPS_A_FILE_DATABASE_OPEN.replace("PATH", path), OPENS_THE_FILE_DATABASE_TWICE.replace("PATH", path),
        CLOSES_THE_KEPT_CONNECTION,
    )

    kept, opened, closed = runs
    assert (opened["stderr"][-2000:], opened["said"]) == ("", [5, 5])
    assert [(run["stderr"], run["said"]) for run in runs] == [("", 5), ("", [5, 5]), ("", 1)], runs
    assert [run["left"] for run in runs] == [[], [], []]


#: A node's code that opens the file database ``NAME`` of its home folder
#: twice at once, spelled from the home folder, ``~/NAME``, and in full,
#: closes both, and returns what its table holds, as each read it.
OPENS_THE_FILE_DATABASE_FROM_HOME_AND_IN_FULL = '''
    spelled = duckdb.connect('~/NAME')
    full = duckdb.connect(os.path.join(os.environ['HOME'], 'NAME'))
    said = [spelled.execute("SELECT a FROM t").fetchall()[0][0], full.execute("SELECT a FROM t").fetchall()[0][0]]
    spelled.close()
    full.close()
    return said
'''


def test_a_file_database_spelled_from_the_home_folder_and_in_full_opens_twice_at_once(tmp_path):
    """With isolation off, a node's code opens one file database twice at
    once, spelled from the home folder, ``~/<name>``, and in full, and reads
    it through both, as it did before each database had a folder of its own
    to spill in: DuckDB takes a second connection to an open file only with
    the first's configuration, and both name the one folder of that file,
    its path read as DuckDB reads a leading ``~``, from ``HOME``."""
    import duckdb

    home = tmp_path / "home"
    home.mkdir()
    made = duckdb.connect(str(home / "spelled.duckdb"))
    made.execute("CREATE TABLE t AS SELECT 6 AS a")
    made.close()

    runs, launch, base = runs_in_its_process(
        tmp_path, OPENS_THE_FILE_DATABASE_FROM_HOME_AND_IN_FULL.replace("NAME", "spelled.duckdb"),
        # USERPROFILE too, which DuckDB reads in HOME's stead on Windows, so
        # the run opens nothing in a real home folder there either.
        env={"HOME": str(home), "USERPROFILE": str(home)},
    )

    (opened,) = runs
    assert (opened["stderr"][-2000:], opened["said"], opened["left"]) == ("", [6, 6], [])


#: A node's code that opens the file database ``PATH`` twice at once,
#: spelled ``SPELLED`` and plainly, closes both, and returns what its table
#: holds, as each read it.
OPENS_THE_FILE_DATABASE_SPELLED_AND_PLAINLY = '''
    spelled = duckdb.connect(SPELLED)
    plain = duckdb.connect(PATH)
    said = [spelled.execute("SELECT a FROM t").fetchall()[0][0], plain.execute("SELECT a FROM t").fetchall()[0][0]]
    spelled.close()
    plain.close()
    return said
'''


def test_a_file_database_spelled_with_two_leading_slashes_and_plainly_opens_twice_at_once(tmp_path):
    """With isolation off, a node's code opens one file database twice at
    once, spelled with two leading slashes, ``//<path>``, and plainly, and
    reads it through both, as it did before each database had a folder of
    its own to spill in: DuckDB reads the two slashes as one and takes the
    second connection for the first's database, which it takes only with
    the first's configuration, and both name the one folder of that file."""
    import duckdb

    database = tmp_path / "slashes.duckdb"
    made = duckdb.connect(str(database))
    made.execute("CREATE TABLE t AS SELECT 6 AS a")
    made.close()
    code = OPENS_THE_FILE_DATABASE_SPELLED_AND_PLAINLY.replace("SPELLED", repr("/" + str(database)))

    runs, launch, base = runs_in_its_process(tmp_path, code.replace("PATH", repr(str(database))))

    (opened,) = runs
    assert (opened["stderr"][-2000:], opened["said"], opened["left"]) == ("", [6, 6], [])


def test_a_file_database_spelled_through_a_link_and_plainly_opens_twice_at_once(tmp_path):
    """With isolation off, a node's code opens one file database twice at
    once, spelled through a link to its folder and plainly, and reads it
    through both, as it did before each database had a folder of its own to
    spill in: DuckDB follows the link and takes the second connection for
    the first's database, which it takes only with the first's
    configuration, and both name the one folder of that file."""
    import duckdb

    files = tmp_path / "files"
    files.mkdir()
    (tmp_path / "link").symlink_to(files, target_is_directory=True)
    database = files / "linked.duckdb"
    made = duckdb.connect(str(database))
    made.execute("CREATE TABLE t AS SELECT 6 AS a")
    made.close()
    spelled = tmp_path / "link" / "linked.duckdb"
    code = OPENS_THE_FILE_DATABASE_SPELLED_AND_PLAINLY.replace("SPELLED", repr(str(spelled)))

    runs, launch, base = runs_in_its_process(tmp_path, code.replace("PATH", repr(str(database))))

    (opened,) = runs
    assert (opened["stderr"][-2000:], opened["said"], opened["left"]) == ("", [6, 6], [])


#: The sandbox's start with isolation off, as a script run in its launch
#: folder. It makes, in the folder that holds the runs' scratch folders
#: (``exec-scratch``, beside its shared data folder), a folder of each name
#: of the JSON list ``argv[1]``, with a file in it: in each name, ``{pid}``
#: is this process's id, ``{parent}`` the id of the process that started
#: it, ``{ended}`` the id of a process that ended, ``{own}`` the mark this
#: process names its databases' folders with, as a database its code opens
#: names one, and ``{other}`` another mark. Then it starts as ``python -m
#: utk_curio.sandbox.server`` does, with ``Flask.run`` standing in for
#: serving, and prints as JSON the names it made and those the folder held
#: when the sandbox would serve.
STARTS_BESIDE_SPILL_FOLDERS = """
import json
import os
import runpy
import subprocess
import sys

import duckdb
import flask

from utk_curio.common import node_code_environment
from utk_curio.sandbox.isolation import exec_folders
from utk_curio.sandbox.util.parsers import _shared_data_dir

scratch = exec_folders.scratch_base(str(_shared_data_dir()))
os.makedirs(scratch, exist_ok=True)
node_code_environment.duckdb_spills_in(scratch)
opened = duckdb.connect()
own = os.path.basename(opened.execute("SELECT current_setting('temp_directory')").fetchone()[0]).split("-")[-2]
node_code_environment.duckdb_spills_in(None)
# Held until the script ends, so its id stays free while the start reads it:
# Windows gives an ended process's id to another soon, but not while a handle
# of it is open, and psutil reads such a process as ended.
ended = subprocess.Popen([sys.executable, "-c", "pass"])
ended.wait()
values = {
    "pid": os.getpid(), "parent": os.getppid(), "ended": ended.pid, "own": own,
    "other": "00000000" if own != "00000000" else "11111111",
}
made = [name.format(**values) for name in json.loads(sys.argv[1])]
for name in made:
    os.makedirs(os.path.join(scratch, name))
    with open(os.path.join(scratch, name, "duckdb_temp_storage_S32K-0.tmp"), "wb") as spilled:
        spilled.write(b"spilled")
seen = {}


def serve(self, *args, **kwargs):
    seen["left"] = sorted(os.listdir(scratch))


flask.Flask.run = serve
runpy.run_module("utk_curio.sandbox.server", run_name="__main__", alter_sys=True)
print("RESULT " + json.dumps({"made": made, "left": seen.get("left")}))
"""


def test_with_isolation_off_the_sandboxs_start_removes_the_spill_folders_processes_that_ended_left(tmp_path):
    """With isolation off, a stop ends the sandbox on its signal before
    DuckDB closes, which left the folders its databases spilled in, the
    default connection's among them, in the folder that holds the runs'
    scratch folders, and no later start removed them. The sandbox's start
    now removes, before it serves, each such folder that a process which
    ended named: one of an id no running process has, and one of its own id
    with another mark, as a process often has the same id at each start. It
    keeps its own folders, those of a running process, which may be another
    sandbox's or a process's that runs node code with the same folder, and
    anything else there."""
    import json

    from utk_curio.common.node_code_environment import NODE_SPILL_FOLDER

    launch = tmp_path / "launch"
    launch.mkdir()
    # Each folder the start finds, and whether it is still there as the
    # sandbox serves.
    folders = {
        f"{NODE_SPILL_FOLDER}{{ended}}-{{other}}-1": False,
        f"{NODE_SPILL_FOLDER}{{ended}}-{{other}}-0123456789abcdef": False,
        f"{NODE_SPILL_FOLDER}{{pid}}-{{other}}-1": False,
        f"{NODE_SPILL_FOLDER}{{pid}}-{{own}}-1": True,
        f"{NODE_SPILL_FOLDER}{{parent}}-{{other}}-2": True,
        "exec-0123abcd": True,
        "users": True,
    }
    started, result = _started_with_isolation_off(
        launch, tmp_path / "data", STARTS_BESIDE_SPILL_FOLDERS, json.dumps(list(folders)),
    )

    kept = {template: name in (result["left"] or []) for template, name in zip(folders, result["made"])}
    assert kept == folders, (result, started.stderr[-2000:])


def _started_with_isolation_off(launch, shared_data, script, *arguments):
    """The sandbox's start with isolation off, *script* run as a process of
    its own in the launch folder *launch*, with *arguments*, its shared data
    folder *shared_data*, and no variable of Curio's, Flask's or Werkzeug's
    from this one's environment: the finished process, which must have exited
    0 and printed its ``RESULT`` line, and that line's JSON."""
    import json
    import subprocess
    import sys

    checkout = str(PACKAGE.parent)
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith(("CURIO_", "FLASK_", "WERKZEUG_"))
    }
    environment.update(
        CURIO_ISOLATION="off", CURIO_NO_AUTH="1", FLASK_USE_RELOADER="0", CURIO_LAUNCH_CWD=str(launch),
        CURIO_SHARED_DATA=str(shared_data),
        PYTHONPATH=os.pathsep.join(path for path in (checkout, os.environ.get("PYTHONPATH")) if path),
    )

    started = subprocess.run(
        [sys.executable, "-c", script, *arguments],
        cwd=launch, env=environment, capture_output=True, text=True, timeout=300,
    )

    lines = [line for line in started.stdout.splitlines() if line.startswith("RESULT ")]
    assert started.returncode == 0 and lines, started.stderr[-3000:]
    return started, json.loads(lines[-1][len("RESULT "):])


#: The sandbox's start with isolation off, as a script run in its launch
#: folder, with ``Flask.run`` standing in for serving: as the sandbox would
#: serve, it asks it for ``/health``, and prints as JSON the answer's status.
STARTS_AND_SERVES = """
import json
import runpy

import flask

seen = {}


def serve(self, *args, **kwargs):
    seen["health"] = self.test_client().get("/health").status_code


flask.Flask.run = serve
runpy.run_module("utk_curio.sandbox.server", run_name="__main__", alter_sys=True)
print("RESULT " + json.dumps(seen))
"""


def test_with_isolation_off_the_sandbox_serves_where_its_data_folder_cannot_be_made(tmp_path):
    """With isolation off, the sandbox's start looks beside the shared data
    folder for the folders node code's DuckDB spilled in, and it made that
    folder only to name it: a shared data folder that could not be made, a
    regular file where a folder above it belongs, stopped the start before
    it served (``NotADirectoryError``, on Windows ``FileExistsError``,
    whoever runs it). The start now only
    names the folder, finds nothing beside it to remove, and serves."""
    launch = tmp_path / "launch"
    launch.mkdir()
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where a folder belongs", encoding="utf-8")

    started, result = _started_with_isolation_off(launch, blocker / "data", STARTS_AND_SERVES)

    assert result == {"health": 200}, started.stderr[-2000:]
    assert blocker.is_file()
