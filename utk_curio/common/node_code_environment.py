"""The environment of every process node code runs in: what it starts with
(:data:`NODE_CODE_ENVIRONMENT`), what it may not hold
(:data:`NOT_FOR_NODE_CODE` and ``llm_endpoint.BACKEND_ONLY_VARIABLES``), and
the folder node code's own DuckDB spills in (:func:`duckdb_spills_in`).

Shared by the launcher (``cli/services.py``), which starts the sandbox server
with :data:`NODE_CODE_ENVIRONMENT`, and the sandbox, whose server sets it in
its own environment as it starts when run as its entry point (``python -m``,
by the launcher or by hand; ``sandbox/server.py``), and which starts the
zygote, whose environment every isolated child inherits, and each JavaScript
run's Node in the environment :func:`for_node_code` makes of its own.

DuckDB spills what its memory cannot hold into files of a folder: by default
``.tmp`` in the working folder for a database in memory and the module's
default connection, and ``<file>.tmp`` beside a file database. That is a
folder the runs of one process share, where two spills at once failed or
crashed (measured on macOS, DuckDB 1.5.3), and one the account an isolated
run is made as may not write, where a spill failed. No variable of the
environment moves it. So each DuckDB database node code opens names a folder
of its own to spill in, in a folder of its run's own, unless the code names
one itself: under isolation the run's scratch directory, which the child
names before node code runs (``isolation/child.py``), and with isolation off
a folder of the run's own, made as the run starts and removed as it ends
(``app/worker.py``). Node code's working folder is unchanged. A JavaScript
node's DuckDB runs in WebAssembly, which never spills to a folder.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import itertools
import os
import sys
import threading
from typing import Mapping

from utk_curio.common.llm_endpoint import BACKEND_ONLY_VARIABLES

#: What the sandbox server holds and node code may not: the token every
#: sandbox route asks for. With it, node code could call the sandbox as the
#: backend does, and ``/exec`` stages any absolute path it is sent.
NOT_FOR_NODE_CODE = ("CURIO_SANDBOX_TOKEN",)

#: What every process node code runs in starts with, whatever the environment
#: it starts from held: the sandbox server, which the launcher starts with it
#: (``cli/services.py``) and which sets it as it starts, started by hand too
#: (``sandbox/server.py``), and through :func:`for_node_code` the zygote, which
#: every isolated child inherits its environment from, and a JavaScript run's
#: Node. Not a setting.
#:
#: ``USE_HUB_KERNELS=NO``: Transformers loads a model with no kernels fetched
#: from the Hugging Face Hub. From 5.25 it kernelizes a model as it loads it
#: unless this says not to: for a model on a GPU it fetches compiled kernels
#: from the Hub, such as ``kernels-community/activation`` for a GELU, and runs
#: them, which fails with no internet access and runs code Curio never
#: checked. With it off the model keeps Transformers' own layers. 5.25 and
#: later read it at each load and before each kernel they look up by name,
#: earlier versions once, as Transformers is imported. It does not reach the
#: few lookups that fetch a kernel without asking it, such as SAM 3's video
#: model's for cv-utils. Node code that wants the Hub's kernels sets it to
#: ``YES`` before it loads a model. With isolation off the sandbox puts the
#: variable back after the run, though a kernel Transformers looked up by name
#: meanwhile stays loaded for the nodes after it; an isolated node, which has
#: no network, cannot fetch one.
NODE_CODE_ENVIRONMENT = {"USE_HUB_KERNELS": "NO"}


def for_node_code(environ: Mapping[str, str]) -> dict:
    """*environ* without :data:`BACKEND_ONLY_VARIABLES` or
    :data:`NOT_FOR_NODE_CODE`, and with :data:`NODE_CODE_ENVIRONMENT`, for a
    process node code runs in: the zygote, which every isolated child
    inherits its environment from (``sandbox/isolation/lifecycle.py``), and a
    JavaScript run's Node (``sandbox/util/node_runtime.py``)."""
    withheld = (*BACKEND_ONLY_VARIABLES, *NOT_FOR_NODE_CODE)
    kept = {name: value for name, value in environ.items() if name not in withheld}
    return {**kept, **NODE_CODE_ENVIRONMENT}


#: The start of the name of the folder each DuckDB database node code opens
#: spills in, in the folder :func:`duckdb_spills_in` names:
#: ``node-duckdb-<n>`` for one in memory, numbered as they open, the
#: module's default connection among them, and ``node-duckdb-`` and 16 hex
#: digits of the SHA-256 of its absolute path for a file, so two connections
#: to one file, which share its database, name one folder. One folder for
#: each database, as two databases spilling in one folder at once crashed
#: (measured on macOS, DuckDB 1.5.3). DuckDB makes it at the database's first
#: spill and removes it when the database closes.
NODE_SPILL_FOLDER = "node-duckdb-"

#: DuckDB's module functions that build an expression or read no database,
#: and ``close``, which closes the default connection: looking one up opens
#: no default connection (:class:`_NodeDuckDB`).
OPENS_NO_DEFAULT = frozenset({
    "CaseExpression", "CoalesceOperator", "ColumnExpression", "ConstantExpression", "DefaultExpression",
    "FunctionExpression", "LambdaExpression", "SQLExpression", "StarExpression", "build_info", "close", "coalesce",
    "col", "count_all", "dense_rank", "first_value", "fn", "lag", "last_value", "lead", "lit", "ntile", "rank",
    "row_number", "sql_expr", "star", "tokenize", "version", "when",
})

#: DuckDB's ``connect``'s arguments, in their order.
_CONNECT_ARGUMENTS = ("database", "read_only", "config")

#: Where DuckDB spills by default, as its ``temp_directory`` says it:
#: ``.tmp`` under the working folder.
WHERE_DUCKDB_SPILLS = ".tmp"


class _NodeDuckDB:
    """DuckDB as node code finds it in this process (:func:`duckdb_spills_in`).

    Its ``connect`` adds ``temp_directory``, the database's folder in
    :attr:`folder`, to a connection's configuration that names none, and its
    ``set_default_connection`` keeps the connection the code makes the
    module's default. Each other function of the module that reaches the
    default connection, ``sql``, ``query`` and ``execute`` among them, is
    DuckDB's own, found through the module's ``__getattr__``, which first
    makes the default connection one opened with a folder of its own in
    :attr:`folder`: so it is called from node code's own line, and finds the
    frames named in its query in node code's variables, as DuckDB looks for
    them in the frame it is called from. With :attr:`folder` None every call
    is DuckDB's own.

    The default connection lives from run to run where one process runs
    several, as the sandbox's does with isolation off, and so do its tables.
    One that spills in a run's folder spills where DuckDB spills once the run
    ends, and in a folder of its own in the next run's folder once that run
    starts, unless it spilled already, as DuckDB moves no folder it spilled
    in: it then closes as its run ends (:meth:`run_ends`, :meth:`run_starts`).
    """

    def __init__(self, duckdb):
        #: The folder of the run that runs now, where each database opened from now on spills in a folder of its own;
        #: None: where DuckDB spills.
        self.folder = None
        self.numbers = itertools.count(1)
        #: The module's default connection as this last opened it or the code set it.
        self.default = None
        #: The folder the default connection spills in when this named it: its own in a run's folder, or
        #: WHERE_DUCKDB_SPILLS between runs; None for a folder the code named, or one DuckDB kept.
        self.spills_in = None
        self.lock = threading.RLock()
        self.duckdbs_connect = duckdb.connect
        self.duckdbs_default_connection = duckdb.default_connection
        self.duckdbs_set_default_connection = duckdb.set_default_connection

    def folder_of(self, folder, database):
        """The folder in *folder* the database ``connect`` is given as *database* spills in."""
        if database is None or (isinstance(database, str) and database in ("", ":memory:")):
            name = str(next(self.numbers))
        else:
            text = os.fsdecode(os.fspath(database)) if isinstance(database, (str, os.PathLike)) else repr(database)
            key = text if text.startswith(":memory:") else os.path.abspath(text)
            name = hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:16]
        return os.path.join(folder, NODE_SPILL_FOLDER + name)

    def connect(self, *args, **kwargs):
        """DuckDB's ``connect``, its database given a folder of its own to
        spill in when its configuration names none. Arguments it cannot read
        as ``connect``'s go to DuckDB as they are."""
        folder = self.folder
        if folder is None or len(args) > len(_CONNECT_ARGUMENTS):
            return self.duckdbs_connect(*args, **kwargs)
        given = dict(zip(_CONNECT_ARGUMENTS, args))
        if given.keys() & kwargs.keys():
            return self.duckdbs_connect(*args, **kwargs)
        given.update(kwargs)
        database = given.get("database", ":memory:")
        if isinstance(database, str) and database == ":default:":
            self.give_the_default_a_folder()
            return self.duckdbs_connect(*args, **kwargs)
        try:
            config = dict(given.get("config") or {})
        except (TypeError, ValueError):
            return self.duckdbs_connect(*args, **kwargs)
        if any(str(key).lower() == "temp_directory" for key in config):
            return self.duckdbs_connect(*args, **kwargs)
        config["temp_directory"] = self.folder_of(folder, database)
        if len(args) == len(_CONNECT_ARGUMENTS):
            return self.duckdbs_connect(*args[:-1], config, **kwargs)
        return self.duckdbs_connect(*args, **{**kwargs, "config": config})

    def give_the_default_a_folder(self):
        """Make the module's default connection one opened with a folder of
        its own in :attr:`folder`, unless it is one already or the code set
        it. One DuckDB opened itself, as it does after the code closes the
        default, is replaced so before it runs a query."""
        with self.lock:
            folder, default, spills_in = self.folder, self.default, self.spills_in
            if folder is None:
                return
            kept = default is not None and (spills_in is None or os.path.dirname(spills_in) == folder)
            if kept and self.duckdbs_default_connection() is default:
                return
            spills_in = self.folder_of(folder, ":memory:")
            connection = self.duckdbs_connect(":memory:", config={"temp_directory": spills_in})
            self.duckdbs_set_default_connection(connection)
            self.default, self.spills_in = connection, spills_in

    def set_default_connection(self, connection, *args, **kwargs):
        """DuckDB's ``set_default_connection``, the connection kept as the
        default: one opened with a folder of its own in :attr:`folder` as one
        this opened, any other as the code's."""
        with self.lock:
            answer = self.duckdbs_set_default_connection(connection, *args, **kwargs)
            self.default, self.spills_in = connection, None
            if self.folder is not None:
                with contextlib.suppress(Exception):
                    spills_in = self.its_folder(connection)
                    if (
                        os.path.dirname(spills_in) == self.folder
                        and os.path.basename(spills_in).startswith(NODE_SPILL_FOLDER)
                    ):
                        self.spills_in = spills_in
            return answer

    @staticmethod
    def its_folder(connection):
        """The folder *connection*'s database spills in, read through a
        cursor of its own, so no result the code has yet to fetch is lost."""
        cursor = connection.cursor()
        try:
            return cursor.execute("SELECT current_setting('temp_directory')").fetchone()[0]
        finally:
            cursor.close()

    @staticmethod
    def move(connection, folder):
        """Have *connection*'s database spill in *folder* from now on, through
        a cursor of its own; DuckDB refuses it once the database spilled."""
        cursor = connection.cursor()
        try:
            cursor.execute("SET temp_directory = '" + folder.replace("'", "''") + "'")
        finally:
            cursor.close()

    def run_ends(self):
        """No run's folder from now on. A default connection that spills in
        the folder of the run that ends spills where DuckDB spills, its tables
        kept, unless it spilled there already: it then closes, as the run's
        folder goes with the run. One whose folder the code named since is the
        code's from now on."""
        with self.lock:
            folder, default, spills_in = self.folder, self.default, self.spills_in
            self.folder = None
            if folder is None or default is None or spills_in is None or os.path.dirname(spills_in) != folder:
                return
            try:
                named_since = self.its_folder(default) != spills_in
            except Exception:  # noqa: BLE001 - closed by the code
                self.default = self.spills_in = None
                return
            if named_since:
                self.spills_in = None
                return
            try:
                self.move(default, WHERE_DUCKDB_SPILLS)
            except Exception:  # noqa: BLE001 - it spilled in the run's folder
                with contextlib.suppress(Exception):
                    default.close()
                self.default = self.spills_in = None
                return
            self.spills_in = WHERE_DUCKDB_SPILLS

    def run_starts(self, folder):
        """*folder*, the folder of the run that starts, from now on, the run
        before it ended (:meth:`run_ends`). A default connection this opened
        in an earlier run's folder spills in a folder of its own in it, unless
        it spilled where DuckDB spills since: it is then DuckDB's."""
        with self.lock:
            self.run_ends()
            self.folder = folder
            default = self.default
            if default is None or self.spills_in is None:
                return
            spills_in = self.folder_of(folder, ":memory:")
            try:
                self.move(default, spills_in)
            except Exception:  # noqa: BLE001 - it spilled where DuckDB spills, or was closed
                self.spills_in = None
                return
            self.spills_in = spills_in


def _in_its_stead(function, method):
    """*method*, named and documented as DuckDB's *function*."""

    @functools.wraps(function)
    def in_its_stead(*args, **kwargs):
        return method(*args, **kwargs)

    return in_its_stead


def _install(duckdb):
    """Make the DuckDB module *duckdb* node code's (:class:`_NodeDuckDB`):
    ``connect`` and ``set_default_connection`` replaced, and each other
    function that reaches the default connection taken out of the module's
    names into its ``__getattr__``, which ``dir`` still lists."""
    node_duckdb = _NodeDuckDB(duckdb)
    names = vars(duckdb)
    replaced, found_on_lookup = {}, {}
    for name, value in names.items():
        if name.startswith("_") or name in OPENS_NO_DEFAULT or isinstance(value, type) or not callable(value):
            continue
        if name in ("connect", "set_default_connection"):
            replaced[name] = _in_its_stead(value, getattr(node_duckdb, name))
        else:
            found_on_lookup[name] = value
    modules_own = names.get("__getattr__")
    added = {"__getattr__", "__dir__"} - set(names)

    def __getattr__(name):
        function = found_on_lookup.get(name)
        if function is None:
            if modules_own is not None:
                return modules_own(name)
            raise AttributeError(f"module 'duckdb' has no attribute {name!r}")
        node_duckdb.give_the_default_a_folder()
        return function

    def __dir__():
        return sorted(({*names} - added) | set(found_on_lookup))

    names.update(replaced, __getattr__=__getattr__, __dir__=__dir__)
    for name in found_on_lookup:
        del names[name]
    return node_duckdb


_NODE_DUCKDB = None
_INSTALLING = threading.Lock()


def _node_duckdb():
    """This process's :class:`_NodeDuckDB`, installed once; None without
    DuckDB, or with one it cannot be installed on, which then spills where
    DuckDB spills, as the sandbox log says."""
    global _NODE_DUCKDB
    with _INSTALLING:
        if _NODE_DUCKDB is None:
            try:
                import duckdb
            except ImportError:
                _NODE_DUCKDB = False
            else:
                try:
                    _NODE_DUCKDB = _install(duckdb)
                except Exception as error:  # noqa: BLE001 - a run with DuckDB as it is, not a failed start
                    print(f"[sandbox] node code's DuckDB spills where DuckDB spills: {error!r}",
                          file=sys.stderr, flush=True)
                    _NODE_DUCKDB = False
        return _NODE_DUCKDB or None


def ready_node_duckdb():
    """Make DuckDB node code's in this process (:func:`duckdb_spills_in`),
    spilling where DuckDB spills until a folder is named. Opens no database
    and starts no thread, so the zygote does it before its first fork and no
    child pays for it."""
    _node_duckdb()


def duckdb_spills_in(folder):
    """From now on in this process, each DuckDB database node code opens
    with no ``temp_directory`` of its own spills in a folder of its own in
    *folder*, the folder of the run that runs now (:data:`NODE_SPILL_FOLDER`):
    ``duckdb.connect()``, with any database, and the module's default
    connection, which ``duckdb.sql``, ``duckdb.query``, ``duckdb.execute`` and
    the module's other functions reach, opened when the first of them is
    looked up, or moved into *folder* when one opened so in an earlier run
    lives on. A configuration that names ``temp_directory`` keeps it, as does
    a connection the code makes the default with a folder of its own.
    *folder* None: the run ends, and from now on each spills where DuckDB
    spills (``_NodeDuckDB.run_ends``). Another database open already keeps
    its folder. Nothing without DuckDB."""
    node_duckdb = _node_duckdb()
    if node_duckdb is None:
        return
    if folder is None:
        node_duckdb.run_ends()
    else:
        node_duckdb.run_starts(os.fspath(folder))


@contextlib.contextmanager
def duckdb_spilling_in(folder):
    """:func:`duckdb_spills_in` *folder* while the block runs, a run's code,
    then where DuckDB spills again, the run ended."""
    duckdb_spills_in(folder)
    try:
        yield
    finally:
        duckdb_spills_in(None)
